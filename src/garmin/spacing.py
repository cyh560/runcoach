import re
from datetime import date, timedelta

LONG_M = 16000
RULE = "间歇、阈值、节奏、比赛、长跑和单日累计达16公里的课均为重课。两次重课之间至少留一个完整日休息或轻松跑，禁止为凑周量把补足段放在相邻重课日。"


def load_kind(title, metres, parts=(), lt=None):
    if any(s["kind"] == "interval" for s in parts):
        return "间歇"
    if any(s["kind"] == "threshold" for s in parts):
        return "阈值"
    if sum(s["m"] * s["n"] for s in parts if s["kind"] == "speed") >= 1000:
        return "速度课"
    if (
        lt
        and sum(s["m"] * s["n"] for s in parts if s["pace"] and s["pace"] <= lt + 8)
        >= 2000
    ):
        return "阈值强度"
    if metres >= LONG_M:
        return f"长跑 {metres / 1000:g} km"
    title = re.sub("组间恢复|长跑运动员", "", title)
    match = re.search(
        "冲坡|高强度臀腿|重腿训练|长快间歇|间歇|阈值|乳酸阈|节奏|长跑|长距离|长有氧|比赛|竞赛|高强度|关键课|LSD|tempo|interval|threshold|long run",
        title,
        re.I,
    )
    return match[0] if match else ""


def conflicts(kinds):
    errors = []
    for day, kind in sorted(kinds.items()):
        prev = str(date.fromisoformat(day) - timedelta(days=1))
        if kind and kinds.get(prev):
            errors.append(
                f"{prev}（{kinds[prev]}）和 {day}（{kind}）连续重课。请在中间安排休息或轻松跑，并重新核算周量。"
            )
    return errors


def validate(days, lt=None, boundary=None):
    kinds = dict(boundary or {})
    for d in days:
        parts = d["segments"]
        metres = sum(s["m"] * s["n"] for s in parts)
        if parts:
            kind = load_kind(d["purpose"], metres, parts, lt)
            if kind:
                kinds[d["date"]] = kind
    errors = conflicts(kinds)
    if errors:
        raise ValueError(" ".join(errors))


def from_text(title, km="", parts=""):
    numbers = re.findall(r"(\d+(?:\.\d+)?)\s*(?:km|公里)", km or title, re.I)
    return load_kind(title + " " + parts, 1000 * max(map(float, numbers), default=0))


def review(plan, confirmed):
    kinds = {
        d: from_text(title, km, parts) for d, (title, km, _, parts) in plan.items()
    }
    for d, text in confirmed.items():
        if text:
            kinds[d] = from_text(text)
    return conflicts(kinds)

def week_start(day,metrics):

    active=any(r.get("date")==day.isoformat() for field in ("recent_runs","other_activities_14d","runs_28d_brief")
               for r in (metrics or {}).get(field) or [])
    return day+timedelta(days=int(active))
