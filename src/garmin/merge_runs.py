from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from .archive import merge_runs
from .config import RUNS_DIR

ROOT = RUNS_DIR.parent
DATE_DIR = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def archive_stats() -> tuple[int, str | None]:

    items = []
    for p in sorted(RUNS_DIR.glob("*.json")):
        if p.name.startswith("_"):
            continue
        try:
            items.append(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    if not items:
        return 0, None
    return len(items), max((str(r.get("date"))[:10] for r in items), default=None)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not RUNS_DIR.is_dir():
        print(f"❌ 还没建存档：{RUNS_DIR}（先跑一次 daily brief）")
        return 1
    n, latest = archive_stats()
    if not n:
        print("❌ 存档里没有活动")
        return 1

    out_root = ROOT
    if len(args) > 1:
        day_dir = out_root / args[1]
    else:
        days = sorted((p for p in out_root.glob("*")
                       if p.is_dir() and DATE_DIR.match(p.name)), reverse=True)
        if not days:
            print("❌ output/ 下没有日期目录")
            return 1
        day_dir = days[0]
    day_dir.mkdir(parents=True, exist_ok=True)

    out = merge_runs(day_dir)
    if not out:
        print("❌ 没有可合并的活动")
        return 1
    data = json.loads(out.read_text(encoding="utf-8"))
    print(f"🗂 存档 {n} 份活动（最新 {latest}）")
    print(f"✅ {out}（{out.stat().st_size / 1024:.0f} KB，{data['count']} 堂课 / "
          f"{data['total_km']} km）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
