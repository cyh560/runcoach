"""保存用户确认的课表，用简报中的同日活动对照最近七天。"""
import argparse
from datetime import date, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile

from .config import OUTPUT_DIR


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("day", type=date.fromisoformat)
    parser.add_argument("session", help="确认的课型、目标时长或距离、强度")
    parser.add_argument("--key", action="store_true", help="关键课")
    parser.add_argument("--note", default="", help="实际完成情况或调整原因")
    parser.add_argument("--out", type=Path, default=OUTPUT_DIR, help="简报保存目录")
    args = parser.parse_args(argv)
    path = save(args.out, args.day, args.session, args.key, args.note)
    print(path)
    return 0


def save(root, day, session, key=False, note=""):
    session = session.strip()
    if not session:
        raise ValueError("请输入确认的课表")
    folder = root / "plans"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{day}.md"
    tmp_path = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=folder, delete=False) as tmp:
            tmp_path = Path(tmp.name)
            tmp.write(("关键课｜" if key else "") + session + "\n")
            if note.strip():
                tmp.write("执行备注：" + note.strip() + "\n")
        tmp_path.replace(path)
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
    return path


def review(root, day, objective):
    lines = []
    activities = (objective.get("recent_runs") or []) + (objective.get("other_activities_14d") or [])
    for ago in range(6, -1, -1):
        stamp = (day - timedelta(days=ago)).isoformat()
        path = root / "plans" / f"{stamp}.md"
        if not path.is_file():
            continue
        plan = "；".join(path.read_text(encoding="utf-8").strip().splitlines())
        actual = []
        for activity in activities:
            if activity.get("date") == stamp:
                fields = [activity.get("name") or activity.get("type_cn") or "活动"]
                for key, unit in (("km", "km"), ("duration_min", "min"), ("pace", "/km")):
                    if activity.get(key) is not None:
                        fields.append(f"{activity[key]}{unit}")
                actual.append(" ".join(fields))
        lines.append(f"- {stamp}｜计划：{plan}｜同日记录：{'；'.join(actual) or '暂无匹配记录，完成情况待确认'}")
    return "\n".join(lines) or "近七天未保存确认课表。"
