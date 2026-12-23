from __future__ import annotations

import json
import re
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from . import spacing
from .coach import Coach, atomic_text

from .metrics import fmt_pace, fmt_time_sec, num, parse_time_str
from .prompt_lib import norm_soreness


KINDS = {
    "easy": "放松",
    "steady": "稳态有氧",
    "threshold": "乳酸阈",
    "interval": "快间歇",
    "speed": "短加速",
    "recovery": "组间恢复",
}


def _score(subjective) -> str:
    scores = [
        item["score"]
        for item in norm_soreness((subjective or {}).get("soreness"))
        if "doms" in item["type"].lower() or "酸" in item["type"]
    ]
    if (subjective or {}).get("doms") is not None:
        scores.append(subjective["doms"])
    return str(max(map(int, scores))) if scores else "缺失"


def _speed_targets(calendar):
    targets = {}
    for match in re.finditer(
        r"目标日 ([\d-]+)：I 速度，预算 [\d.]+ km。(\d+)×(\d+) (m|km) (?:每组|@) ([\d:]+)–([\d:]+)(?: 秒)?，间走跑 (\d+) 分", calendar
    ):
        stamp, n, distance, unit, lo, hi, pause = match.groups()
        metres = int(distance) * (1000 if unit == "km" else 1)
        def seconds(t):
            return sum(int(v) * 60**i for i,v in enumerate(reversed(t.split(":"))))
        targets[stamp] = (int(n), metres, seconds(lo), seconds(hi), int(pause)*60)
    return targets


def _check_speed(days, targets):
    for day in days:
        target = targets.get(day["date"])
        if not target:
            continue
        count, m, low, high, pause = target
        work = [x for x in day["segments"] if x["kind"] in ("interval","speed")]
        if not work:
            continue
        reps = sum(x["n"] for x in work)
        if reps > count or any(x["m"] != m or not low <= x["pace"]*m/1000 <= high for x in work):
            raise ValueError(f"{day['date']} 快段最多{count}组，每组{m}米{low}–{high}秒，pace填{round((low+high)*500/m)}秒/km。恢复不足改轻松。")
        jog = [x for x in day["segments"] if x["kind"]=="recovery"]
        if sum(x["n"] for x in jog)!=reps-1 or any(
            x["rest"] or x["pace"] <= max(w["pace"] for w in work)
            or abs(x["m"]*x["pace"]/1000-pause)>1 for x in jog
        ):
            raise ValueError(f"组间走跑{reps-1}次，每次{pause}秒，用 recovery m={pause*2},pace=500,rest=0，不能站休。")


def _check(
    plan,
    dates,
    running_days,
    target_m,
    threshold_pace=None,
    sb_5k_pace=None,
    boundary=None,
    flexible=False,
):
    days = plan["days"]
    if [day["date"] for day in days] != dates:
        raise ValueError("周计划须包含指定的七个日期，且顺序一致。")
    count = sum(bool(day["segments"]) for day in days)
    if flexible and count > running_days:
        raise ValueError(f"当前最多 {running_days} 个跑步日。")
    if not flexible and count != running_days:
        raise ValueError(f"必须恰好安排 {running_days} 个跑步日。")
    fixed_m = 0
    remainder = []
    for day in days:
        if not isinstance(day["segments"], list):
            raise ValueError("每天的 segments 必须为数组。")
        purpose = day.get("purpose") or ("跑步" if day["segments"] else "休息")
        day["purpose"] = " ".join(str(purpose).replace("|", "｜").split())
        normalized = []
        for segment in day["segments"]:
            kind, n, metres, pace, rest = (
                segment[k] for k in ("kind", "n", "m", "pace", "rest")
            )
            if kind not in KINDS or any(
                type(v) is not int for v in (n, metres, pace, rest)
            ):
                raise ValueError("训练段类别、组数、米数和秒数格式不正确。")
            if not (1 <= n <= 40 and 0 <= metres <= 40000 and 0 <= rest <= 900):
                raise ValueError("训练段组数、距离或恢复时间超出可用范围。")
            if segment.get("fill") or (target_m and kind == "steady" and metres == 0):
                if kind != "steady" or n != 1 or rest:
                    raise ValueError("剩余里程段必须是单次稳态有氧。")
                remainder.append(segment)
                segment["fill"] = True
                segment["m"] = metres = 0
            elif metres == 0 and not (kind == "recovery" and rest > 0):
                raise ValueError(
                    f"{day['date']} 的 {kind} 段距离为 0。休息日请用空数组，"
                    "原地恢复用 recovery 且 rest > 0，其他跑段须填米数。"
                )
            if (metres or segment.get("fill")) and not 100 <= pace <= 900:
                raise ValueError("跑动段的 pace 必须填每公里秒数。")
            fixed_m += n * metres
            if rest and kind in {"threshold", "interval", "speed"} and n > 1:

                segment["rest"] = 0
                normalized.extend(
                    (
                        segment,
                        {
                            "kind": "recovery",
                            "n": n - 1,
                            "m": 0,
                            "pace": 0,
                            "rest": rest,
                        },
                    )
                )
            else:
                normalized.append(segment)
        day["segments"] = normalized
    if target_m:
        if len(remainder) != 1:
            raise ValueError("必须指定一个 fill=true 的稳态有氧段接收剩余里程。")
        missing_m = target_m - fixed_m
        if not 2000 <= missing_m <= min(18000, target_m * 0.4):
            raise ValueError(
                f"已排 {fixed_m / 1000:g} km，留给补足段 {missing_m / 1000:g} km；重新分配固定段。"
            )
        remainder[0]["m"] = missing_m
    elif remainder:
        raise ValueError("没有锁定周跑量时，各段须给出具体距离。")
    if any(
        day["segments"] and not any(seg["m"] for seg in day["segments"]) for day in days
    ):
        raise ValueError("跑步日须有实际跑动距离。")
    spacing.validate(days, threshold_pace, boundary)
    segments = [seg for day in days for seg in day["segments"]]
    intervals = [seg for seg in segments if seg["kind"] == "interval"]
    thresholds = [seg for seg in segments if seg["kind"] == "threshold"]
    interval_days = [
        day
        for day in days
        if any(
            s["kind"] == "interval" and s["n"] > 1 and 800 <= s["m"] <= 2400
            for s in day["segments"]
        )
    ]
    for day in interval_days:
        work = [s for s in day["segments"] if s["kind"] == "interval"]
        recovery = [s for s in day["segments"] if s["kind"] == "recovery"]
        reps = sum(s["n"] for s in work)
        work_m = sum(s["n"] * s["m"] for s in work)
        slowest = max(s["pace"] for s in work)
        if sum(s["n"] for s in recovery) != reps - 1:
            raise ValueError("快间歇必须写明每个组间恢复段。")

        continuous = all(
            s["m"] >= 800 and slowest < s["pace"] <= 330 and not s["rest"]
            for s in recovery
        )
        minimum_work_m = 4800 if max(s["m"] for s in work) >= 1200 else 4000
        if sb_5k_pace and work_m < minimum_work_m:
            raise ValueError("这堂主间歇的有效段总量偏少，请结合近期实跑校准。")
        if sb_5k_pace and work_m < 8000 and slowest > sb_5k_pace - (0 if flexible else 8):
            raise ValueError(
                f"{day['date']} 快段 {work_m / 1000:g} km @ {fmt_pace(slowest)}/km，"
                f"近期 5000 米 SB 配速为 {fmt_pace(sb_5k_pace)}/km。"
                "当前快段量与组间恢复组合下速度刺激偏弱；用近期相近段长的实跑圈速重新推导。"
            )
        if sb_5k_pace and work_m >= 8000 and slowest >= sb_5k_pace and not continuous:
            raise ValueError(
                "较慢的高容量方案需要连续慢跑恢复承担有氧负荷。"
                "若保留原地休息，请重新校准快段强度。"
            )
    if threshold_pace and any(abs(s["pace"] - threshold_pace) > 8 for s in thresholds):
        raise ValueError(
            f"阈值段须在个人锚点 {fmt_pace(threshold_pace)}/km 附近（±8 秒/km）；"
            "需要更快或更慢时请按实际训练目的归类。"
        )
    if (
        intervals
        and thresholds
        and min(s["pace"] for s in intervals) >= min(s["pace"] for s in thresholds)
    ):
        raise ValueError("快间歇快段未快于本周阈值段，请按实际目的重排。")
    if (
        not flexible
        and running_days >= 4
        and not any(s["kind"] == "steady" and s["m"] >= 5000 for s in segments)
    ):
        raise ValueError("缺少连续稳态有氧长段。")
    return days


def _seconds(segment):
    return segment["n"] * (segment["m"] * segment["pace"] / 1000 + segment["rest"])


def _markdown(days, target_pace, model):
    lines = [
        f"# {model} 周训练草案",
        "",
        "基准课表按执行当天 DOMS ≤2、热身提速正常计算。"
        "DOMS 3–4 缩短或改轻松跑。"
        "DOMS ≥5 只做放松慢跑或休息。替代课执行后需重新核算。",
        "",
        "| 日期 | 课型 | 距离 | 用时 |",
        "|---|---|---:|---:|",
    ]
    actual_m = actual_sec = 0
    counts = Counter()
    details = []
    fill = None
    for day in days:
        metres = seconds = 0
        parts = []
        for segment in day["segments"]:
            n, m, pace, rest = (segment[k] for k in ("n", "m", "pace", "rest"))
            label = KINDS[segment["kind"]]
            metres += n * m
            seconds += _seconds(segment)
            counts[label] += n * m
            if segment.get("fill"):
                fill = segment
            rep = f"{n} × " if n > 1 else ""
            part = f"{m} m @ {fmt_pace(pace)}/km" if m else ""
            if segment["kind"] in ("interval","speed") and m:
                part += f"（每组 {m*pace/1000:g} 秒）"
            if rest:
                part += (" + " if m else "") + f"原地 {rest} 秒"
            parts.append(f"{label} {rep}{part}")
        if parts and all(seg["kind"]=="easy" for seg in day["segments"]) and day.get("purpose")=="稳态有氧":
            day["purpose"]="轻松有氧"
        actual_m += metres
        actual_sec += seconds
        lines.append(
            f"| {day['date']} | {day.get('purpose', '休息')} | {metres / 1000:g} km | {fmt_time_sec(seconds) or '0:00'} |"
        )
        if parts:
            details.extend([f"### {day['date']}", "", "；".join(parts), ""])
            kinds = {segment["kind"] for segment in day["segments"]}
            if kinds & {"interval", "speed"}:
                details.extend(
                    [
                        "当天 DOMS 3–4 或热身提速费力时，取消超高强度部分，"
                        "改为轻松跑；≥5 改放松慢跑或休息。",
                        "",
                    ]
                )
    if not actual_m:
        return "\n".join(lines + ["全周休跑 · 0 km"])
    pace = actual_sec * 1000 / actual_m
    lines.extend(
        [
            "",
            f"**复算合计 {actual_m / 1000:g} km · {fmt_time_sec(actual_sec)} · {fmt_pace(pace)}/km**",
            "",
            "距离占比："
            + "、".join(f"{k} {v / actual_m:.1%}" for k, v in counts.items() if v),
            "",
        ]
    )
    if target_pace:
        delta = actual_sec - target_pace * actual_m / 1000
        lines.extend(
            [
                f"目标 {fmt_pace(target_pace)}/km；实际差额 {pace - target_pace:+.1f} 秒/km，"
                f"全周 {round(delta):+d} 秒。",
                "",
            ]
        )
        if fill:
            needed = fill["pace"] - delta * 1000 / fill["m"]
            if abs(delta) >= 1:
                required = f"{fmt_pace(needed)}/km" if needed > 0 else "不可实现"
                lines.extend(
                    [
                        f"若其余分段固定，{fill['m'] / 1000:g} km 补足段的达标配速为 "
                        f"{required}；表中使用 {fmt_pace(fill['pace'])}/km。",
                        "",
                    ]
                )
    return "\n".join(lines + details)


def draft(
    coach,
    prompt,
    profile,
    subjective,
    day: date,
    *,
    lt_pace=None,
    sb_5k_pace=None,
    prompt_path=None,
    limits=None,
    boundary=None,
    metrics=None,
) -> str:
    start = spacing.week_start(day, metrics)
    dates = [(start + timedelta(days=i)).isoformat() for i in range(7)]
    limits = dict(limits or {})
    if start == day and (subjective or {}).get("minutes") not in ("", None):
        cap = int(subjective["minutes"])
        limits[str(day)] = min(cap, limits.get(str(day), cap))
    constraints = profile.get("constraints") or {}
    running_days = int(constraints.get("weekly_days") or 6)
    limits = {d: limits[d] for d in dates if limits and d in limits}
    if any(type(v) is not int or not 0 <= v <= 600 for v in limits.values()):
        raise ValueError("每日可用时间应在 0–600 分钟内。")
    from . import season

    flex = season.budget(start, profile, metrics, subjective)
    if flex:
        for stamp in flex["blocked"]:
            limits[stamp]=0
        if len(flex["blocked"])==7:
            rows=[dict(date=d,purpose="休跑",segments=[]) for d in dates]
            return _markdown(rows,None,coach.model)+"\n\n"+flex["details"]
        if flex["ready"] and flex["cap"] > 80:
            running_days = max(running_days, 6)
        if flex["busy"]:
            running_days = min(running_days, 3)
        running_days = min(running_days, 7 - sum(v == 0 for v in limits.values()))
    if sum(v == 0 for v in limits.values()) > 7 - running_days:
        raise ValueError("休跑日过多，无法满足跑步天数，请调整每日时间或训练档案。")
    available = "，".join(f"{d} 最多 {v} 分钟" for d, v in limits.items())
    target_m = round((num(constraints.get("target_weekly_km")) or 0) * 1000)
    target_pace = parse_time_str(constraints.get("target_average_pace"))
    threshold_pace = parse_time_str(lt_pace)
    sb_pace = num(sb_5k_pace)
    long_note = (
        "按本周目的和近期实跑选择主课形式与段长。"
        "快间歇用近期相似段长的实际快圈秒数定速度，核对与 5000 米 SB 的速度差。"
        "有效段约 5 km 且有原地恢复时，应明显快于近期 5000 米连续成绩。"
        "若选长快间歇（kind=interval），可用历史长间歇有效圈作速度参照。"
        "若减少为少数组且保留充分原地恢复，快段应比那堂课更快，组数由当前状态决定；"
        "若快段接近近期 5000 米比赛配速，则需较大的快段总量；"
        "若快段慢于该比赛配速，用较长的连续慢跑串联，保留整堂的连续负荷。"
        "本周只选其中一种，另一堂以可控阈值为主。"
    )
    layout = ""
    if running_days == 6 and constraints.get("long_run_day") in (None, "", "不固定"):
        layout = (
            f"优先用此周结构：{dates[0]}放松、{dates[1]}质量课、{dates[2]}休息（空数组）、"
            f"{dates[3]}稳态、{dates[4]}第二堂质量课、{dates[5]}放松、{dates[6]}稳态长跑。"
            "需要移动关键课时保持 6 跑 1 休。"
        )
    task = f"""
只排 {dates[0]} 至 {dates[-1]}，{running_days} 跑步日。当前 DOMS {_score(subjective)}/10，未来按热身复核。
{layout}
每日时间限制（含全部恢复，0 分钟必须休跑）：{available or "未指定"}。
按近期实跑安排阈值、快间歇和连续稳态。阈值锚点 {fmt_pace(threshold_pace) or "缺失"}/km。
{long_note}
快间歇用相近段长和配速，热身与近期完成度支持时可适度增加快段总量，短加速另算。
放松跑从近期轻松完成的配速起算，稳态按可比连续段校准。
周目标 {target_m or "未设置"} 米、{target_pace or "未设置"} 秒/km。锁定距离时留一个稳态段给脚本填余量：
n=1,m=0,fill=true，其余段给实际距离，预留约周量两成。均配由脚本核算。
只回 JSON：{{"workout_basis":"用实跑圈速解释快段、组数与恢复的搭配","days":[{{"date":"{dates[0]}","purpose":"稳态有氧",
"segments":[{{"kind":"steady","n":1,"m":0,"pace":240,"rest":0,"fill":true}}]}}]}}
days 给齐七天，休息日 segments=[]。kind 取 {", ".join(KINDS)}，热身和冷身用 easy/steady。
n 为次数，m 为单次米数，pace 为秒/km，rest 为单次原地恢复秒数。纯原地恢复用 recovery 且 m=0,pace=0。
组间恢复单列，末组直接冷身时计 n−1 次。除原地恢复和补足段，其余 m 均为正数。
"""
    if flex:
        target_m = 0
        target_pace = None
        if "## 弹性七天" not in prompt:
            prompt = season.weekly_text(prompt, start, profile, metrics, subjective)
        schema = task[task.index("只回 JSON") :].replace(
            "除原地恢复和补足段", "除原地恢复"
        )
        schema = schema.replace(
            '"m":0,"pace":240,"rest":0,"fill":true', '"m":5000,"pace":265,"rest":0'
        ).replace("和补足段", "")
        task = (
            f"只排 {dates[0]} 至 {dates[-1]}，最多 {running_days} 跑步日。每日上限 {available or '未指定'}。不能用 fill。按日期逐项核对，不得强凑里程、均配或强度。解释取舍。\n"
            + schema
        )
        targets = _speed_targets(flex["calendar"])
        task += "purpose只写简短课型，不写数字和日期。workout_basis只写体感、依据、执行前提与替代条件，严禁复述数字、距离、配速、组数或用时（R编号除外），所有计算由程序展示，仅写未来七天。既往体感一律称为最近一次自评，不标星期，不推断膝部不适为DOMS。不要复述组间恢复，不写原地或站休。用星期几指明执行日，禁止今日、明天等相对日期，不得事后取消过去的训练。"
        for stamp,(n,m,lo,hi,pause) in targets.items():
            task += (f"{stamp}如通过恢复检查，interval n={n},m={m},pace={round((lo+hi)*500/m)},rest=0，"
                     f"recovery n={n-1},m={pause*2},pace=500,rest=0。热身和冷身用easy，尽量接近日历总量。恢复不足改轻松。")
    content = prompt + "\n" + task + "\n" + spacing.RULE
    if boundary:
        content += "\n邻近或已确认的重课日期：" + str(boundary)

    if prompt_path:
        atomic_text(prompt_path, content)
    messages = [{"role": "user", "content": content}]
    issues = []
    for attempt in range(1, 4):
        print(f"{coach.model} 第 {attempt} 轮，生成分段草案。", flush=True)
        raw = coach.complete(messages, structured=True)
        try:
            plan = json.loads(
                raw.removeprefix("```json")
                .removeprefix("```")
                .removesuffix("```")
                .strip()
            )
            days = _check(
                plan,
                dates,
                running_days,
                target_m,
                threshold_pace,
                sb_pace,
                boundary,
                flexible=bool(flex),
            )
            if flex:
                _check_speed(days, targets)
                if targets and re.search("原地|站休|静止恢复",plan.get("workout_basis") or ""):
                    raise ValueError("日历要求组间走跑，依据不要描述组间恢复，禁止写原地或站休。")
                if start != day and re.search("今[天日]|明[天日]|后天",plan.get("workout_basis") or ""):
                    raise ValueError("计划起点不是今天，排课依据须用星期几，禁止用今天、明天等相对日期。")
                total = sum(seg["m"] * seg["n"] for d in days for seg in d["segments"])
                if any(spacing.load_kind(d["purpose"],sum(x["m"]*x["n"] for x in d["segments"]),d["segments"],threshold_pace) for d in days if d["segments"] and (flex["protect"] or (flex["acute"] and d["date"]==str(day)))):
                    raise ValueError("恢复受限日期，只能安排短轻松或休息。")
                if flex["cap"] is not None and total > round(flex["cap"] * 1000):
                    raise ValueError(f"七天最多 {flex['cap']} km，只能缩减，不补足。")
                if not total and running_days and not plan.get("workout_basis"):
                    raise ValueError("全周休跑需说明原因。")
            for session in days:
                limit = limits.get(session["date"])
                seconds = sum(_seconds(seg) for seg in session["segments"])
                if limit is not None and seconds > limit * 60:
                    raise ValueError(
                        f"{session['date']} 课表超过 {limit} 分钟上限，请分配到其他跑步日。"
                    )
        except (ValueError, KeyError, TypeError, IndexError) as exc:
            message = str(exc) if type(exc) is ValueError else "分段 JSON 不完整。"
            if message in issues:
                issues.remove(message)
            issues.append(message)
            print(f"草案退回：{message}", flush=True)
            messages.extend(
                [
                    {"role": "assistant", "content": raw},
                    {
                        "role": "user",
                        "content": "修正后返回完整 JSON，不得重新引入前几轮的问题。"
                        + "；".join(issues),
                    },
                ]
            )
            continue
        body = _markdown(days, target_pace, coach.model)
        if flex:
            body += "\n\n" + flex["details"] + "\n"
        basis = plan.get("workout_basis")
        return body + (f"\n## 排课依据\n\n{basis}\n" if basis else "")
    raise ValueError(
        "三轮均未通过分段校验。末轮：" + issues[-1]
        if issues
        else "三轮均未通过分段校验。"
    )


def generate(
    prompt,
    profile,
    subjective,
    day: date,
    out_dir: Path,
    *,
    lt_pace=None,
    sb_5k_pace=None,
    metrics=None,
) -> Path:

    text = draft(
        Coach("deepseek"),
        prompt,
        profile,
        subjective,
        day,
        lt_pace=lt_pace,
        sb_5k_pace=sb_5k_pace,
        metrics=metrics,
        prompt_path=out_dir / "deepseek_week_prompt.md",
    )
    path = out_dir / "deepseek_week_plan.md"
    atomic_text(path, text)
    return path
