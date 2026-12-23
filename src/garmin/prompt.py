from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from . import extras as extras_mod
from . import gear_meta
from . import profile as profile_store
from .prompt_lib import (WEEKDAY_CN, cn, norm_shoes, norm_soreness,
                         upcoming_races)
from . import metrics as gm
from .vdot import pace_reference
from .render import (_run_rows, _splits_block, _strength_rows, fmt_constraints,
                     render_template, table, weekly_plan_rule)


MAX_SHOES = 4

QUALITY_CALIBRATION = (
    "质量课先定目的，再用近期相近段长的实跑快圈推导配速，并用 5000 米 SB 校核。"
    "若有效快段约 5 km、组间原地恢复，快段应明显快于 5000 米 SB 均配；"
    "快段较慢时，结合更大的有效段量或较长的慢跑恢复判断刺激。"
    "阈值、快间歇和连续稳态分开归类；按当日体感选择课型。"
)
WEEKLY_KEY_SESSIONS = (
    "先排一堂以近期快圈为锚的快间歇、一堂可控阈值或变速，以及连续稳态长跑。"
    "快间歇和阈值各写明有效距离与组间恢复。以执行当天热身正常为基准，"
    "把质量课排在间隔充分的日期。本次 DOMS 只说明当前状态；"
    "如果只是轻中度酸痛，优先延后快课或减少有效段，保留另一堂质量课。"
    "只有持续症状、步态异常或明确课表冲突才取消关键课，并说明具体原因及复排时间。"
)
DAILY_PACE_CALIBRATION = (
    "平路有氧主段以 E 慢端为最低速度，稳态按目的取 E 内较快段或可比实跑。"
    "DOMS <6 且热身及步态正常，主段不可比 E 慢端更慢；需要控负荷先缩时长。"
    "DOMS ≥6、加重的局部疼痛或步态异常时才考虑慢跑或休息。"
    "热身、冷身和组间恢复可慢于 E。单项手表指标不触发降级。"
)
HISTORICAL_INTERVAL = ""




PERSONAL_COACHING_RULES = ""







def _interval_evidence(runs: list[dict[str, Any]]) -> list[str]:

    lines = []
    for run in runs:
        name = run.get("name") or ""
        if not re.search(r"间歇|变速|\d\s*[*×xX]\s*\d", name):
            continue
        splits = [s for s in run.get("splits") or [] if s.get("km") and s.get("sec")]
        if not any(s["km"] < 0.9 for s in splits):
            continue
        laps = "、".join(f"{s['km'] * 1000:.0f}m/{s['sec']:.0f}秒" for s in splits[:30])
        omitted = "（后续圈省略）" if len(splits) > 30 else ""
        lines.append(f"- {run.get('date')} {name}：{laps}{omitted}")
        if len(lines) == 2:
            break
    return lines


def _shoe_bit(it: dict[str, Any], with_note: bool = False) -> str:





    name = str(it.get("name") or "").strip()
    bits = []
    pct = it.get("used_pct")
    if pct is not None:
        bits.append(f"已用 {pct}%")
    pos = str(it.get("position") or "").strip()
    if pos:
        bits.append(pos)
    tail = "·".join(bits)
    if it.get("retired"):
        tail = f"{tail}·已退役" if tail else "已退役"
    if with_note:
        note = str(it.get("note") or "").strip()
        if note:
            if len(note) > gear_meta.NOTE_MAX:
                note = note[:gear_meta.NOTE_MAX] + "…"
            tail = f"{tail}，{note}" if tail else note
    warn = "⚠️" if (pct or 0) >= 80 else ""
    return f"{name}（{tail}）{warn}" if tail else name


def _shoes_line(s: dict[str, Any], m: dict[str, Any]) -> str:







    items = ((m.get("extras") or {}).get("gear") or {}).get("items") or []
    by = {str(it.get("name") or "").strip(): it for it in items if isinstance(it, dict)}
    names = norm_shoes(s.get("shoes"))

    if names:
        picked = [by.get(n) or {"name": n} for n in names]
        picked.sort(key=lambda it: -(it.get("used_pct") or 0))
        shown = picked[:MAX_SHOES]
        extra = f"，共 {len(picked)} 双" if len(picked) > len(shown) else ""
        return ("- 鞋款（今天想穿）："
                + "、".join(_shoe_bit(it, with_note=True) for it in shown) + extra)


    main = [it for it in items if it.get("main")]
    if not main:
        main = [it for it in items
                if it.get("in_hand", True) and not it.get("retired")
                and (it.get("used_pct") or 0) < 80]
    if not main:
        main = [it for it in items
                if not it.get("retired") and (it.get("used_pct") or 0) < 80]
    if not main:
        return "- 鞋款：未指定（鞋柜里没有可用主力鞋，按实际情况判断）"
    main.sort(key=lambda it: (it.get("used_pct") or 0))
    return "- 鞋款：未指定；手头主力 " + "、".join(_shoe_bit(it) for it in main[:3])


def _weather_line(m: dict[str, Any], s: dict[str, Any]) -> str:
    from .weather import describe

    wx = m.get("weather") or {}
    txt = describe(wx)
    if wx.get("used_fallback"):
        txt += "（地点按最近一次跑步的城市回填）"
    return f"- 天气：{txt}"


def _trend_block(m: dict[str, Any], today: str | None = None) -> list[str]:





    items = m.get("subjective_trend") or []
    if today:
        items = [it for it in items if (it.get("date") or "")[:10] != today]
    if len(items) < 2:
        return []
    from .history import trend_line

    rows = ["", "### 历史主观趋势（不含今日录入）",
            "| 录入日期 | 前日训练日期 | 前日训练 RPE | 当日精力 | 当日肌肉 / 关节 |",
            "|---|---|---|---|---|"]
    for it in items:
        recorded = (it.get("date") or "")[:10]
        rpe = it.get("rpe")
        try:
            rpe_day = (date.fromisoformat(recorded) - timedelta(days=1)).isoformat()[5:] if rpe is not None else "—"
        except ValueError:
            rpe_day = "—"
        rows.append(f"| {recorded[5:]} | {rpe_day} | {rpe if rpe is not None else '—'} "
                    f"| {it.get('energy') or '—'} | {trend_line(it)} |")
    return rows


def _soreness_line(sores):
    return "；".join(
        f"{x.get('part')} {x.get('type')} {x.get('score')}/10"
        + (f"（{x['note']}）" if x.get("note") else "")
        for x in sores
    )


def _post_run(m, s, day):
    stamp = day.isoformat()
    runs = [r for r in m.get("recent_runs", []) if r.get("date") == stamp]
    others = [r for r in m.get("other_activities_14d", []) if r.get("date") == stamp]
    post = (s or {}).get("post_run") or {}
    post = post if isinstance(post, dict) and post.get("date") == stamp else {}
    selected = str(post.get("activity_id") or "").strip()

    def matches(run):
        ids = [run.get("id"), *(part.get("id") for part in run.get("segments") or [])]
        return any(str(aid) == selected for aid in ids if aid is not None)

    activity_lines = []
    for r in runs + others:
        ids = [str(part["id"]) for part in r.get("segments") or [] if part.get("id") is not None]
        identifier = " / ".join(ids) or str(r.get("id") or "—")
        fields = [r.get("name") or r.get("type_cn") or "活动", f"编号 {identifier}"]
        for key, unit in (("km", " km"), ("duration_min", " 分钟"), ("hr_avg", " bpm"),
                          ("training_load", " 负荷"), ("load", " 负荷")):
            if r.get(key) is not None:
                fields.append(f"{r[key]}{unit}")
        pace = r.get("pace_adj") or r.get("pace")
        if pace:
            fields.append(f"{pace}/km" + ("（GPS 校正）" if r.get("pace_adj") else ""))
        activity_lines.append("- " + "｜".join(fields))

    matched = [r for r in runs + others if not selected or matches(r)]
    if selected and len(matched) != 1:
        activity_lines.append(f"- 指定编号 {selected} 未唯一匹配当天记录，待确认。")
    for r in matched:
        if r not in runs:
            continue
        def value(key):
            return r[key] if r.get(key) is not None else "—"
        activity_lines.append(
            f"### {r.get('name') or r.get('id') or '跑步'}"
            f"\n动力学：步频 {value('cadence')}｜GCT {value('gct_ms')} ms｜垂直比 {value('ratio_pct')}%"
            f"｜心率来源 {(r.get('sensor') or {}).get('hr_source') or '缺失'}"
            f"\n{_splits_block(m, max_laps=14, run=r)}"
        )

    post_lines = []
    for key, label, unit in (("rpe", "本课 RPE", "/10"), ("completion", "完成情况", ""),
                             ("symptoms", "跑中或跑后补充", "")):
        v = post.get(key)
        if v is not None and str(v).strip():
            post_lines.append(f"- {label}：{v}{unit}")
    sores = norm_soreness(post.get("soreness"))
    if sores:
        post_lines.append("- 跑后肌肉 / 关节：" + _soreness_line(sores))
    elif post.get("soreness") == []:
        post_lines.append("- 跑后肌肉 / 关节：已检查，无不适")
    else:
        post_lines.append("- 跑后肌肉 / 关节：未录入")
    if len(runs + others) > 1 and (len(post_lines) > 1 or sores or post.get("soreness") == []):
        post_lines.insert(0, f"- 本课体感关联编号：{selected or '未指定，归属待确认'}")
    minutes = post.get("tomorrow_minutes")
    tomorrow_time = f"{minutes} 分钟" if minutes is not None and str(minutes).strip() else "未录入"
    return ("\n\n".join(activity_lines) or "（快照中暂无当日活动）",
            "\n".join(post_lines), tomorrow_time)


def build_context(m, s, fl, profile, race, day) -> dict[str, str]:










    goals = profile.get("goals") or {}
    cons = profile.get("constraints") or {}
    sl, hv, rh = m["sleep"], m["hrv"], m["rhr"]
    ld, vo, dy, ef = m["load"], m["volume"], m["dynamics"], m["efficiency"]
    it, st = m["intensity"], m["status"]
    rd = m.get("readiness") or {}
    ea = ef.get("ef_aerobic") or {}

    def _wk(w: dict[str, Any]) -> str:
        return (f"{w.get('label')} {w.get('km')}km·{w.get('load') or '—'}"
                f"·{w.get('zone45_min') or 0}min")

    weekly_txt = "　→　".join(_wk(w) for w in (vo.get("weekly") or [])) or "—"
    weeks_up = vo.get("weeks_up") or 0
    if weeks_up >= 2:
        weekly_txt += f"（连续 {weeks_up} 周递增）"

    hp = it.get("high_pct")
    hp_txt = "—" if hp is None else f"{hp}%"
    zsrc = it.get("zone_source") or {}
    z_note = f"LTHR {m.get('extras', {}).get('facts', {}).get('lthr') or '—'} 划区"
    if zsrc.get("garmin") or zsrc.get("mixed"):
        z_note += f"；{zsrc.get('garmin', 0)} 次缺心率序列用 Garmin 原生（表里带 *）"

    objective = table([
        ("活动同步", m.get('activity_sync') or '旧快照，完整性未记录'),
        ("睡眠", f"{sl.get('hours')} h（评分 {sl.get('score')}）｜深睡 {sl.get('deep_h')} + "
                 f"REM {sl.get('rem_h')} h｜{str(sl.get('start') or '')[5:16]} → "
                 f"{str(sl.get('end') or '')[5:16]}"),
        ("夜间 HRV", f"{hv.get('last_night')} ms（基线 {hv.get('baseline_low')}-"
                     f"{hv.get('baseline_upper')}，{cn(hv.get('status'))}）"),
        ("静息心率", f"{rh.get('last_night')} bpm（28 天 {rh.get('baseline_28d')}，"
                     f"偏移 {rh.get('delta')} bpm / {rh.get('delta_sigma')}σ）"),
        ("训练准备度", f"{rd['score']}（{cn(rd.get('level'))}）" if rd.get("score") is not None else "未取得"),
        ("Garmin 恢复时间",
         f"{rd['recovery_time_h']} 小时" if rd.get("recovery_time_min") is not None
         else "旧快照无原始分钟值，请重新同步" if rd.get("recovery_time_h") is not None else "未取得"),
        ("ACWR", f"{ld.get('acwr')}（{cn(ld.get('status'))}，{ld.get('source')}）｜"
                 f"本地跑步负荷：7 天 {ld.get('acute_load_7d')}，周均 {ld.get('chronic_load_weekly')}"),
        ("跑量", f"7 天 {vo.get('km_7d')} km / {vo.get('runs_7d')} 次｜28 天 "
                 f"{vo.get('km_28d')} km（周均 {vo.get('km_week_avg')}）"),
        ("周负荷 4×7d", weekly_txt + "（km·负荷·Z4+5）"),
        ("强度", f"7 天 Z4+Z5 {it.get('zone45_min_7d') or 0} min ÷ 移动 "
                 f"{it.get('moving_min_7d') or 0} min = {hp_txt}（{z_note}）"),
        ("VO2max / 状态", f"{st.get('vo2max')} / {cn(st.get('training_status'))}"),
        ("动力学 28 天", f"GCT {dy.get('gct_ms')} ms｜步频 {dy.get('cadence_spm')}｜"
                         f"振幅 {dy.get('vert_osc_cm')} cm｜垂直比 {dy.get('vert_ratio_pct')}%｜"
                         f"步幅 {dy.get('stride_m')} m（{dy.get('samples')} 次课加权，"
                         f"已剔除 {dy.get('excluded_slow')} 次慢于 {dy.get('cutoff_pace')}/km）"),
        ("EF", f"前28天 → 近28天：全样本 {ef.get('ef_prev_28d')} → {ef.get('ef_28d')}"
               f"（{ef.get('delta_pct')}%，样本 {ef.get('samples_prev', '未记录')} → "
               f"{ef.get('samples_28d', '未记录')} 次）｜纯有氧 {ea.get('ef_prev_28d')} → "
               f"{ea.get('ef_28d')}（{ea.get('delta_pct')}%，样本 {ea.get('samples_prev')} → {ea.get('samples_28d')} 次"
               f" {ea.get('pace_avg')}/km @ HR {ea.get('hr_avg')}）"
               f"｜速度口径：{ef.get('speed_basis') or '旧快照，可能混合坡度修正与原始速度'}"),
    ])

    lrd = m.get("last_run_dynamics") or {}
    if lrd:
        def _d(x):
            return "—" if x is None else f"{x:+.1f}"

        dy2 = lrd.get("decay") or {}
        objective += (
            f"\n\n近 14 天跑课参考（{lrd.get('date')} {lrd.get('name')} {lrd.get('km')}km "
            f"@{lrd.get('pace')}，HR {lrd.get('hr')}，{lrd.get('hr_source') or '心率来源不明'}）："
            f"GCT {lrd.get('gct_ms')} ms、步频 {lrd.get('cadence_spm')}、"
            f"振幅 {lrd.get('vert_osc_cm')} cm、步幅 {lrd.get('stride_m')} m"
        )
        if dy2.get("delta_gct") is not None:
            objective += (
                f"\n疲劳衰减：后半程 GCT {_d(dy2.get('delta_gct'))} ms / "
                f"步频 {_d(dy2.get('delta_cadence'))} spm"
                f"（{dy2.get('n')} 段均分，前 {dy2.get('gct_first')} ms·"
                f"{dy2.get('cadence_first')} spm → 后 {dy2.get('gct_second')} ms·"
                f"{dy2.get('cadence_second')} spm；配速 {dy2.get('pace_first')} → "
                f"{dy2.get('pace_second')}）"
            )
        else:
            objective += "\n疲劳衰减：完整公里段不足 4 段，无法比较前后半程"


    runs14 = m.get("recent_runs") or []
    strap = [r for r in runs14 if (r.get("sensor") or {}).get("hr_strap")]
    watch = [r for r in runs14
             if not (r.get("sensor") or {}).get("hr_strap")
             and (r.get("sensor") or {}).get("has_hr")]
    if runs14 and (strap or watch):
        bits = []
        if strap:
            bits.append(f"{len(strap)}/{len(runs14)} 次戴心率带")
        if watch:
            bits.append(f"{len(watch)} 次仅腕表光学（间歇课心率会滞后/偏低）")
        objective += "\n传感器：近 14 天 " + "；".join(bits) + "。"


    drift = [r for r in runs14 if r.get("gps_drift_sec")]
    if drift:
        bits = "；".join(f"{(r.get('date') or '')[5:]} {r.get('pace')}→{r.get('pace_adj')}"
                         for r in drift[:3])
        more = f" 等 {len(drift)} 次" if len(drift) > 3 else ""
        objective += (f"\n数据质量：{bits}{more} 是人工标注的 GPS 漂移"
                      f"（箭头右侧为修正配速，记录偏快就补慢、偏慢就补快），"
                      f"评估能力与配速进步时用修正后的值。")

    others = m.get("other_activities_14d") or []


    others = [o for o in others if "力量" not in str(o.get("type_cn") or "")]
    if others:
        agg: dict[str, list[dict]] = {}
        for o in others:
            agg.setdefault(o.get("type_cn") or "其他", []).append(o)
        bits = []
        for tname, items in agg.items():
            dur = sum((x.get("duration_min") or 0) for x in items)
            ld_ = sum((x.get("load") or 0) for x in items)
            bits.append(f"{tname} {len(items)} 次（{dur:.0f}min，负荷 {ld_:.0f}）")
        objective += "\n其他活动 14 天：" + "；".join(bits)


    pbs = (profile.get("performance") or {}).get("pbs") or {}
    sb = m.get("season_bests") or {}

    manual_pbs = sb.get("manual_pbs") or {}
    pb_bits = []
    for k in profile_store.PB_KEYS:
        val = manual_pbs.get(k) or pbs.get(k)
        if str(val or "").strip():
            tail = "（标注·暂定）" if k in manual_pbs else ""
            pb_bits.append(f"{profile_store.PB_LABEL[k]} {val}{tail}")
    sb_bits = []
    for k in profile_store.PB_KEYS:
        item = (sb.get("items") or {}).get(k) or {}
        label = profile_store.PB_LABEL[k]
        if item.get("valid"):
            tags = []
            if item.get("manual"):
                tags.append("标注·暂定")


            if item.get("gps_drift_sec"):
                d = item["gps_drift_sec"]
                raw = item.get("pace_raw")
                tags.append(f"已按标注校正 {d:+d}s/km"
                            + (f"，原配速 {raw}" if raw else ""))

            if item.get("front_km"):
                tags.append(f"取自{item.get('full_km')}km前{round((item.get('km') or 0))}km")
            beat = item.get("beat_by") or {}
            if beat.get("time"):
                tags.append(f"已有更快 {beat['time']}（{(beat.get('date') or '')[5:]}）")
            tail = f"（{'；'.join(tags)}）" if tags else ""
            sb_bits.append(f"{label} {item.get('time')}（{(item.get('date') or '')[5:]}）{tail}")
        else:
            sb_bits.append(f"{label} —")
    sb_txt = "- SB（近半年）：" + "｜".join(sb_bits) + "（— = 无成绩）"


    races = sorted(upcoming_races(profile, day),
                   key=lambda r: (str(r.get("priority") or "Z"), r["days_left"]))
    if races:
        bits = []
        for r in races:

            d = str(r["date"])
            when = d[5:] if d[:4] == str(day.year) else d
            name = str(r.get("name") or "")
            distance = (42.195 if "全马" in name or "全程马拉松" in name else
                        21.0975 if "半马" in name or "半程马拉松" in name else None)
            match = re.search(r"(\d+(?:\.\d+)?)\s*(?:km|公里)", name, re.I)
            if distance is None and match:
                distance = float(match[1])
            target_seconds = gm.parse_time_str(r.get("target"))
            pace = gm.fmt_pace(target_seconds / distance) if target_seconds and distance else None
            event_detail = f"{distance:g} km，" if distance else "距离未注明，"
            if pace:
                event_detail += f"目标均配 {pace}/km，"
            bits.append(f"{name} {when}"
                        f"（{event_detail}{r['days_left']} 天，目标 {r.get('target') or '—'}，"
                        f"优先级 {r.get('priority') or '—'}）")
        profile_txt = ("- 目标赛事（按优先级排序，A 最高）："
                       + "｜".join(bits) + "\n")
    else:
        profile_txt = "- 目标赛事：暂无\n"
    phase = goals.get("phase", "未设置")
    note = goals.get("phase_note") or ""
    if not phase or phase in ("不确定", "未设置"):
        profile_txt += "- 周期：不确定" + (f"（{note}）" if note else "") + \
            "——请结合目标赛事倒推与近期负荷，判断当前最合理的训练周期，并在「课表预览」里按该周期排。\n"
    else:
        profile_txt += f"- 周期：{phase}{('（' + note + '）') if note else ''}\n"
    rn = profile.get("runner") or {}
    runner_bits = []
    sex = str(rn.get("sex") or "").strip()
    if sex in ("男", "女"):
        runner_bits.append(f"性别 {sex}")
    try:
        age = int(rn.get("age") or 0)
    except (TypeError, ValueError):
        age = 0
    if age > 0:
        runner_bits.append(f"年龄 {age} 岁")
    level = str(rn.get("level") or "").strip()
    if level and level not in ("未选", "未填"):
        runner_bits.append(f"目标水平 {level}")
    if runner_bits:
        profile_txt += ("- 跑者：" + "，".join(runner_bits)
                        + "。据此调整训练量、强度与恢复，并优先采用与性别、年龄和目标水平匹配的证据，"
                          "不要把其他水平或性别的结论直接套用。\n")
    profile_txt += f"- PB：{'｜'.join(pb_bits) or '未填'}\n"
    profile_txt += sb_txt + "\n"
    sb_laps = []
    for key, item in (m.get("_sb_splits") or {}).items():
        if key not in profile_store.PB_LABEL or not isinstance(item, dict):
            continue
        laps = [lap for lap in item.get("splits") or [] if lap.get("km") and lap.get("sec")]
        if not laps:
            continue
        shown = laps if len(laps) <= 4 else [*laps[:2], None, *laps[-2:]]
        sequence = "、".join(
            f"{lap['km'] * 1000:.0f}m/{lap['sec']:.0f}s" if lap else "…" for lap in shown
        )
        sb_laps.append(f"{profile_store.PB_LABEL[key]}（{len(laps)} 圈）{sequence}")
    if sb_laps:
        profile_txt += "- 本地 SB 分段（表记圈速）： " + "｜".join(sb_laps) + "\n"

    ex = m.get("extras") or {}
    fx = ex.get("facts") or {}
    line = ""
    if fx.get("lthr"):
        line += f"- 乳酸阈：{fx['lthr']} bpm / {fx.get('lt_pace')}/km"
    stx = ex.get("strength") or {}
    if stx.get("sessions"):
        line += ("｜" if line else "- ") + f"力量：{extras_mod.strength_line(stx, limit=3, unknown=False)}"
    if line:
        profile_txt += line + "\n"

    eq = profile.get("strength_equipment") or []
    wp = profile.get("weak_points") or []
    inj = profile.get("injury_history") or []
    body = []
    if wp:
        body.append("薄弱环节：" + "、".join(wp))
    if inj:
        body.append("伤病史：" + "；".join(inj))
    if eq:
        body.append("器械：" + "、".join(eq))
    if body:
        profile_txt += "- " + "｜".join(body) + "\n"
    if cons:
        profile_txt += f"- 约束：{fmt_constraints(cons)}\n"
    if m.get("objective_snapshot_date"):
        profile_txt += (f"- Garmin 客观快照截至 {m['objective_snapshot_date']}；"
                        f"排课以 {day} 为基准，旧快照中的恢复和负荷按采集日解读。\n")
    locked_targets = []
    if cons.get("target_weekly_km"):
        locked_targets.append(f"目标周跑量 {cons['target_weekly_km']} km")
    if cons.get("target_average_pace"):
        locked_targets.append(
            f"目标周平均配速 {cons['target_average_pace']}/km"
            "（全周训练总用时 ÷ 总距离，热身、冷身和组间恢复都计入。"
            "慢跑恢复计入时间和距离，原地休息只计时间。"
            "例如 1 km @ 3:00 加 1 km 恢复 @ 5:00，合计 4:00/km）"
        )
    if locked_targets:
        profile_txt += (
            f"- 锁定训练目标：{'；'.join(locked_targets)}。"
            "按这些数值验算周计划，单堂课按训练目的分配距离和配速。"
            "给出周计划时校验周总量和平均配速，给出单日计划时说明这堂课如何计入周目标。"
            "若与已确认课表、可用时间或当前状态发生冲突，列出差额和原因，"
            "把调整作为待确认选项，保留原目标。\n"
        )
        km = gm.num(cons.get("target_weekly_km"))
        pace = cons.get("target_average_pace") or ""
        if km and km > 0 and re.fullmatch(r"[0-9]{1,2}:[0-5][0-9]", pace):
            seconds = km * gm.parse_time_str(pace)
            profile_txt += f"- 锁定周用时预算：{gm.fmt_time_sec(seconds)}，含计划内组间恢复。\n"

    subjective_txt = "（本次未填写主观信息）"
    weekly_txt_input = ""
    if s:
        sores = norm_soreness(s.get("soreness"))
        head = (f"- 时间场地：{s.get('minutes') or '未填'} 分钟"
                + (f"（{s.get('time_slot')}）" if s.get("time_slot") else "")
                + f"｜{s.get('venue') or '未填'}")
        lines = [
            head,
            f"- 昨日 RPE {'0（昨日未训练）' if s.get('rpe_yesterday') == 0 else s.get('rpe_yesterday') or '未填'}/10｜精力 {s.get('energy') or '未填'}/5"
            f"｜异常信号 {('有' if s.get('abnormal_signal') else '无') if 'abnormal_signal' in s else '未填'}",
        ]
        if sores:
            lines.append("- 肌肉关节：" + _soreness_line(sores))
        else:
            lines.append("- 肌肉关节分部位记录：未填写")
        if s.get("doms") is not None:
            lines.append(f"- 跑前整体 DOMS：{s['doms']}/10")
        if s.get("joint_pain"):
            lines.append(f"- 跑前关节疼痛：{s['joint_pain']}")
        weekly_lines = lines[2:]
        if s.get("abnormal_signal"):
            weekly_lines.append("- 跑前有异常信号")
        if s.get("note"):
            weekly_lines.append("- 补充：" + str(s["note"]))
        weekly_txt_input = "\n".join(weekly_lines)
        if s.get("pre_note"):
            lines.append(f"- 跑前备注：{s['pre_note']}")
        lines += [
            _shoes_line(s, m),
            _weather_line(m, s),
        ]
        if s.get("note"):
            lines.append(f"- 补充：{s['note']}")
        lines += _trend_block(m, today=day.isoformat())
        subjective_txt = "\n".join(lines)

    flag_txt = "\n".join(
        f"{i}. [{'高' if f['level'] == 'high' else ('中' if f['level'] == 'mid' else '低')}] "
        f"{f['msg']}"
        for i, f in enumerate(fl, 1)
    ) or "无"

    post_run, post_subjective, tomorrow_time = _post_run(m, s, day)
    from .spacing import week_start
    start=week_start(day,m)
    tomorrow = day + timedelta(days=1)
    interval_evidence = _interval_evidence(runs14)
    if interval_evidence:
        profile_txt += "\n近期实跑圈序（含恢复段）：\n" + "\n".join(interval_evidence) + "\n"
    short_profile = profile_txt.strip()
    objective_lines = objective.splitlines()
    def metrics_for(*labels):
        prefixes = tuple(f"| {label} |" for label in labels)
        rows = [line for line in objective_lines if line.startswith(prefixes)]
        return "\n".join(objective_lines[:2] + rows)


    current_recovery = ["活动同步"]
    if not m.get("objective_snapshot_date"):
        if sl.get("date") == day.isoformat() and sl.get("hours") is not None:
            current_recovery.append("睡眠")
        if rh.get("date") == day.isoformat() and rh.get("last_night") is not None:
            current_recovery.append("静息心率")
        current_recovery.append("ACWR")
    cycle_recovery = current_recovery.copy()
    if not m.get("objective_snapshot_date") and rd.get("date", m.get("date")) == day.isoformat() and rd.get("recovery_time_min") is not None:
        cycle_recovery.append("Garmin 恢复时间")
    return {
        "daily_profile": short_profile,
        "daily_objective": metrics_for(*current_recovery, "跑量", "强度", "VO2max / 状态"),
        "daily_recent": "\n".join(_run_rows(m, max_rows=7) + _strength_rows(m, max_rows=4)),
        "post_objective": metrics_for(*current_recovery),
        "weekly_objective": metrics_for("活动同步", "跑量", "周负荷 4×7d", "强度", "VO2max / 状态"),
        "weekly_subjective": weekly_txt_input,
        "cycle_objective": metrics_for(*cycle_recovery, "跑量", "周负荷 4×7d", "强度",
                                      "动力学 28 天", "EF", "VO2max / 状态"),
        "post_run": post_run,
        "post_run_subjective": post_subjective,
        "tomorrow_date": f"{tomorrow} {WEEKDAY_CN[tomorrow.weekday()]}",
        "tomorrow_time": tomorrow_time,
        "tomorrow_confirmed_plan": m.get("tomorrow_confirmed_plan") or "未保存确认课表。",
        "date": f"{day} {WEEKDAY_CN[day.weekday()]}",
        "profile": profile_txt.strip(),
        "objective": objective,
        "recent": "\n".join(_run_rows(m) + _strength_rows(m)),
        "splits": _splits_block(m),
        "subjective": subjective_txt,
        "flags": flag_txt,
        "plan_review": m.get('plan_review') or '近七天未保存确认课表。',


        "preview_rule": weekly_plan_rule(cons.get("weekly_days")),
        "quality_calibration": QUALITY_CALIBRATION,
        "weekly_key_sessions": WEEKLY_KEY_SESSIONS,
        "daily_pace_calibration": DAILY_PACE_CALIBRATION,
        "daniels_paces": pace_reference({**pbs, **manual_pbs}, sb, st.get("vo2max")),
        "historical_interval": HISTORICAL_INTERVAL,
        "week_dates": f"{start} 至 {start + timedelta(days=6)}",
        "week_calendar": "、".join(
            f"{stamp:%m-%d} {WEEKDAY_CN[stamp.weekday()]}"
            for stamp in (start + timedelta(days=i) for i in range(7))
        ),
        "week_running_days": str(cons.get("weekly_days") or 6),
    }




_FALLBACK = {
    "post_run": "该项缺失（待跑后补充）",
    "post_run_subjective": "该项缺失（待跑后补充）",
}


def weekly_context(m, s, fl, profile, race, day) -> str:

    data = build_context(m, s, fl, profile, race, day)
    sections = (
        data["profile"], data["weekly_objective"],
        data["historical_interval"], data["quality_calibration"],
        "\n".join(_run_rows(m, max_rows=7)),
        data["weekly_subjective"], data["post_run_subjective"], data["plan_review"], PERSONAL_COACHING_RULES,
    )
    return "\n\n".join(section for section in sections if section)


def _data_ref(tpl_name: str, out_dir) -> str:






    from pathlib import Path as _Path

    out_dir = _Path(out_dir)
    if tpl_name.startswith("01"):
        return ""
    refs: list[str] = []
    if tpl_name.startswith("02"):
        for fn in ("brief.json", "runs_merged.json", "sb_splits.json"):
            if (out_dir / fn).is_file():
                refs.append(str(out_dir / fn))
    elif tpl_name.startswith("03"):
        for fn in ("brief.json", "runs_slim.json", "runs_merged.json",
                   "others_28d.json", "sb_splits.json"):
            if (out_dir / fn).is_file():
                refs.append(str(out_dir / fn))
    else:
        for fn in ("brief.json", "runs_merged.json"):
            if (out_dir / fn).is_file():
                refs.append(str(out_dir / fn))
    if not refs:
        return ""
    return "## 数据来源文件（需要回查时参考）\n" + "\n".join(f"- {r}" for r in refs)


def render_all(m, s, fl, profile, race, day, prompts_dir=None, only=None,
               out_dir=None, data_dir=None) -> list[tuple[str, str]]:














    from pathlib import Path as _Path
    from .config import PROMPTS_DIR, OUTPUT_DIR

    prompts_dir = _Path(prompts_dir) if prompts_dir else PROMPTS_DIR
    data_dir = _Path(data_dir) if data_dir else (OUTPUT_DIR / day.isoformat())

    mapping = build_context(m, s, fl, profile, race, day)


    want: set[str] | None = None
    if only:
        want = set()
        for tok in only:
            tok = tok.strip()
            if not tok:
                continue
            base = tok[:-3] if tok.endswith(".md") else tok
            want.add(base)


    results: list[tuple[str, str]] = []
    tmpls = sorted(prompts_dir.glob("*.md"))
    for tpl_path in tmpls:
        stem = tpl_path.stem
        if want is not None and not any(
                stem == w or stem.startswith(w + "_") or stem.startswith(w)
                for w in want):
            continue
        tpl = tpl_path.read_text(encoding="utf-8")

        used = set(re.findall(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}", tpl))
        full = dict(mapping)
        for k in used:
            if k not in full:
                full[k] = _FALLBACK.get(k, "该项缺失（待跑后补充）")
        if "data_ref" in used:
            full["data_ref"] = _data_ref(tpl_path.name, data_dir)
        text = f"{render_template(tpl, full).rstrip()}\n\n{PERSONAL_COACHING_RULES}\n"
        from . import season
        results.append((tpl_path.name, season.apply(text, tpl_path.name, day, profile, m, s)))
    return results


def build_prompt(m, s, fl, profile, race, day) -> str:

    from .config import PROMPTS_DIR

    tpl_path = PROMPTS_DIR / "01_daily_plan.md"
    tpl = tpl_path.read_text(encoding="utf-8") if tpl_path.is_file() else \
        "{{profile}}\n\n{{daily_objective}}\n\n{{recent}}\n\n{{subjective}}\n"
    mapping = build_context(m, s, fl, profile, race, day)
    used = set(re.findall(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}", tpl))
    for k in used:
        if k not in mapping:
            mapping[k] = _FALLBACK.get(k, "该项缺失（待跑后补充）")
    from . import season
    text = f"{render_template(tpl, mapping).rstrip()}\n\n{PERSONAL_COACHING_RULES}\n"
    return season.apply(text, tpl_path.name, day, profile, m, s)
