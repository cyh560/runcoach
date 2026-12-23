from datetime import date, timedelta
import json
import re
from garmin.config import OUTPUT_DIR, STATE_DIR
from garmin.coach import atomic_text
from garmin.dashboard import read_json, load_status, parse_week, read_text

TYPES = [
    "有氧跑",
    "恢复跑",
    "长距离有氧",
    "间歇跑",
    "节奏跑",
    "力量训练",
    "比赛",
    "其他",
]
STATES = ["已完成", "跳过", "待调整", "计划中"]
FILE = STATE_DIR / "training_edits.json"
PREFS = STATE_DIR / "desktop.json"
LIMITS = OUTPUT_DIR / "plans" / "availability.json"


def load(path):
    if not path.exists():
        return {}
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"{path.name} 格式错误，已停止写入")
    return value


def save(path, data):
    atomic_text(path, json.dumps(data, ensure_ascii=False, indent=2))


def update(key, changes):
    db = load(FILE)
    db[key] = {**db.get(key, {}), **changes}
    save(FILE, db)


def category(row, run):
    name = row.get("name") or ""
    if not run:
        return "力量训练" if "力量" in name + str(row.get("type_cn")) else "其他"
    for pattern, kind in [
        ("比赛|竞赛|马拉松", 6),
        ("间歇|重复|变速", 3),
        ("节奏|阈值", 4),
        ("恢复|慢跑", 1),
        ("LSD|长距离|长跑", 2),
    ]:
        if re.search(pattern, name, re.I):
            return TYPES[kind]
    return TYPES[2 if (row.get("km") or 0) >= 18 else 0]


def records(metrics):
    db = load(FILE)
    rows = {}
    for field in ("recent_runs", "other_activities_14d"):
        for item in metrics.get(field) or []:
            key = str(
                item.get("id")
                or (item["date"] + "-" + str(item.get("start") or item["name"]))
            )
            kind = category(item, field == "recent_runs")
            rows[key] = dict(
                date=item["date"],
                name=item.get("name") or kind,
                kind=kind,
                km=item.get("km"),
                pace=item.get("pace"),
                hr=item.get("hr_avg"),
                duration=item.get("duration_min"),
                status=STATES[0],
            )
    for key, item in db.items():
        if key in rows or item.get("local"):
            rows[key] = {**rows.get(key, {}), **item}
    return [
        (key, r)
        for key, r in sorted(rows.items(), key=lambda x: x[1]["date"], reverse=True)
        if not r.get("deleted")
    ]


def week_draft(today):
    for i in range(8):
        folder = OUTPUT_DIR / str(today - timedelta(days=i))
        for f in [
            folder / "coach" / "05_weekly_plan.md",
            folder / "deepseek_week_plan.md",
        ]:
            text = read_text(f)
            plan = parse_week(text)
            if len(plan) == 7 and max(plan) >= str(today):
                return plan, text
    return {}, ""


def week(today):
    return week_draft(today)[0]


def daily_volume(metrics, end):


    days = {str(end - timedelta(days=i)): 0.0 for i in range(27, -1, -1)}
    detail = metrics.get("recent_runs") or []
    covered = {r.get("date") for r in detail}
    older = [
        r for r in metrics.get("runs_28d_brief") or [] if r.get("date") not in covered
    ]
    for r in detail + older:
        stamp = r.get("date")
        if stamp in days and r.get("km") is not None:
            days[stamp] += float(r["km"])
    return [(d, round(v, 2)) for d, v in days.items()]


def plan_copy(r, day):
    return dict(
        local=True,
        date=day,
        kind=r["kind"],
        name=r["name"],
        status="计划中",
        plan_km=r.get("plan_km") or r.get("km"),
        plan_pace=r.get("plan_pace") or r.get("pace"),
    )


def post_input(key, r):
    parts = [
        f"{label} {r[k]}"
        for k, label in [
            ("fatigue", "疲劳"),
            ("pain", "伤痛"),
            ("feel", "配速感受"),
            ("tags", "标签"),
            ("notes", "备注"),
        ]
        if r.get(k) not in ("", None)
    ]
    return dict(
        date=r["date"],
        activity_id="" if r.get("local") else key,
        rpe=r.get("rpe", ""),
        completion=f"{r['kind']} · {r['status']}",
        symptoms="；".join(parts),
    )
