import json, re
from datetime import date, timedelta


def calendar(day, m, s):
    rows = [
        r
        for k in ("recent_runs", "runs_28d_brief", "other_activities_14d")
        for r in m.get(k) or []
        if r.get("date")
    ]
    last = max((r["date"] for r in rows if r["date"] < str(day)), default=None)
    result = f"今天 {day}，昨天 {day - timedelta(days=1)}，前天 {day - timedelta(days=2)}，明天 {day + timedelta(days=1)}。"
    today = [r for r in m.get("recent_runs") or m.get("runs_28d_brief") or [] if r.get("date") == str(day)]
    if today:
        result += f"今天已跑 {sum(float(r.get('km') or 0) for r in today):g} km，今日仅考虑剩余时间。"
    if last:
        result += f"最近一次此前活动 {last}，距今天 {(day - date.fromisoformat(last)).days} 天。"
    if s.get("rpe_yesterday") == 0:
        result += "用户明确昨日未训练。"
    return result


def check(obj, target, limit, refs):
    if obj["date"] != str(target):
        raise ValueError("计划日期错误")
    plans = obj["plans"]
    if not isinstance(plans, list) or not 1 <= len(plans) <= 3:
        raise ValueError("需 1–3 个方案")
    out = [
        f"## {target} 训练安排" + (f" · 最多 {limit} 分钟" if limit is not None else "")
    ]
    for i, plan in enumerate(plans):
        title = plan["title"]
        reason = plan["reason"]
        downgrade = plan["stop"]
        if not all(
            isinstance(v, str) and v.strip() for v in (title, reason, downgrade)
        ):
            raise ValueError("缺少依据或降级条件")
        prose = " ".join([title, reason, downgrade])


        clean = re.sub(r"(?<!\d)(?:10|[0-9])\s*/\s*(?:10|5)(?!\d)", "评分", prose)
        clean = re.sub(
            r"((?:精力|疲劳|疼痛|酸痛|体感|DOMS|RPE)[为约：: ]*)(?:10|\d)\s*分(?!钟)",
            r"\1评分",
            clean,
            flags=re.I,
        )
        hit = re.search(
            r"(?:\d{4}[-/])?\d{1,2}[-月/]\d{1,2}日?|\d+\s*天前|\d\s*(?:分钟|分(?!数|值|贝|级)|小时|min|km|公里|秒|米)|\d:\d",
            clean,
            re.I,
        )
        if hit:
            raise ValueError(
                f"方案 {i + 1} 说明中出现「{hit.group()}」，请去掉具体日期、距离或时长，只保留定性解释。评分请用低、中、高。"
            )
        if refs and not any(tag in reason for tag in refs):
            raise ValueError(
                f"方案 {i + 1} 的 reason 必须含至少一个所给编号（{refs}），说明适用局限，休息方案也要注明"
            )
        if any(tag not in refs for tag in re.findall(r"R\d+", prose)):
            raise ValueError("文献编号未提供")
        parts = plan["segments"]
        if not isinstance(parts, list) or (not parts and title != "休息"):
            raise ValueError("非休息方案必须有分段")
        if parts and title == "休息":
            raise ValueError("休息日不得安排训练")
        total = 0
        km = 0
        lines = []
        for seg in parts:
            kind = seg["kind"]
            n = seg["n"]
            seconds = seg["seconds"]
            pace = seg["pace"]
            if kind not in (
                "热身",
                "有氧",
                "稳态",
                "节奏",
                "间歇",
                "加速",
                "慢跑",
                "恢复",
                "步行",
                "冷身",
                "原地恢复",
                "力量",
                "拉伸",
            ):
                raise ValueError("未知分段")
            if not all(type(v) == int for v in (n, seconds, pace)) or not (
                1 <= n <= 100 and 1 <= seconds <= 36000
            ):
                raise ValueError("次数或单次秒数不合法")
            if kind in ("原地恢复", "力量", "拉伸"):
                if pace:
                    raise ValueError("非跑动分段配速应为零")
            elif not 100 <= pace <= 1800:
                raise ValueError("配速应为合理秒/km")
            total += n * seconds
            dist = n * seconds / pace if pace else 0
            km += dist
            detail = (
                f" · {pace // 60}:{pace % 60:02d}/km · 约 {dist:.2f} km" if pace else ""
            )
            lines.append(f"- {kind}  {n} × {seconds // 60}:{seconds % 60:02d}{detail}")
        if total > 36000 or limit is not None and total > limit * 60:
            raise ValueError(f"方案 {i + 1} 合计 {total} 秒超时，必须缩短")
        out.extend(
            [
                f"### {'推荐' if not i else '备选'} · {title}",
                reason,
                "分段时长（分:秒）\n" + "\n".join(lines) if lines else "休息",
                f"**复算合计 {total // 60} 分 {total % 60} 秒 · 约 {km:.2f} km**",
                "降级条件 · " + downgrade,
            ]
        )
    return "\n\n".join(out)


def draft(coach, text, target, limit, refs):
    if limit is not None and (type(limit) != int or not 0 <= limit <= 600):
        raise ValueError("无效可用时间")
    budget = (
        f"所有方案分别不超过 {limit * 60} 秒"
        if limit is not None
        else "未指定可用时间，保守安排"
    )
    schema = """仅返回 JSON，以下格式覆盖之前输出格式。{"date":"YYYY-MM-DD","plans":[{"title":"有氧","reason":"结合体感、实跑和文献编号说明依据及个体适用局限","stop":"触发条件，只能缩短或停止","segments":[{"kind":"热身","n":1,"seconds":300,"pace":270}]}]}
1–3 个方案，首项推荐。每段 n 次，seconds 单次整数秒，pace 秒/km。热身、有氧、稳态、节奏、间歇、加速、慢跑、恢复、步行、冷身均需配速，原地恢复、力量、拉伸配速为0。热身冷身与所有组间恢复逐项计入，恢复次数按实际。休息用 title=休息 且 segments=[]。文字只做定性说明，只用定性描述（例如精力偏低、近期长跑后），不要写日期、天数、时长、距离、配速或额外方案，所有数字由程序复算。"""
    if refs:
        schema += f"每一个方案含休息备选的 reason 均须直接写入至少一个编号 {refs} 及适用局限。"
    messages = [
        dict(
            role="user",
            content=f"{text}\n{schema}\n目标日期 {target}。{budget}。可用时间优先于周目标和时段跨度。",
        )
    ]
    for attempt in range(3):
        raw = coach.complete(messages, structured=True)
        try:
            return check(
                json.loads(
                    raw.strip()
                    .removeprefix(chr(96) * 3 + "json")
                    .removesuffix(chr(96) * 3)
                ),
                target,
                limit,
                refs,
            )
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            problem = str(exc) if type(exc) == ValueError else "JSON 结构不完整"
            print("退回草案 · " + problem)
            messages.extend(
                [
                    dict(role="assistant", content=raw),
                    dict(
                        role="user", content=f"{problem}。{budget}，重新输出完整 JSON。"
                    ),
                ]
            )
    raise ValueError("三轮校验未通过，未保存新计划。末轮原因：" + problem)
