from __future__ import annotations

import json
import os
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from .config import SUBJECTIVE_HISTORY
from .prompt_lib import norm_soreness


def _read(path: Path) -> dict[str, Any]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        return {}


def _entry(day: date, s: dict[str, Any]) -> dict[str, Any]:
    sores = [{"part": str(x.get("part") or "").strip(),
              "type": str(x.get("type") or "").strip(),
              "score": x.get("score")}
             for x in norm_soreness(s.get("soreness"))
             if str(x.get("part") or "").strip()]
    return {
        "date": day.isoformat(),
        "rpe": s.get("rpe_yesterday"),
        "energy": s.get("energy"),
        "abnormal": bool(s.get("abnormal_signal")),
        "soreness": sores,
        "doms": s.get("doms"),
        "joint_pain": s.get("joint_pain"),
        "minutes": s.get("minutes"),
        "venue": s.get("venue") or "",
        "shoes": list(s.get("shoes") or []),
    }


def save(day: date, s: dict[str, Any] | None,
         path: str | Path = SUBJECTIVE_HISTORY) -> None:

    if not s:
        return
    p = Path(path)
    data = _read(p)
    items = {str(it.get("date")): it for it in (data.get("items") or [])
             if isinstance(it, dict) and it.get("date")}
    items[day.isoformat()] = _entry(day, s)
    out = {"note": "每天一条主观状态；同日重跑覆盖。供 Prompt 的「近 7 天主观趋势」用。",
           "items": [items[k] for k in sorted(items)]}
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, p)
    except OSError:
        pass


def recent(days: int = 7, today: date | None = None,
           path: str | Path = SUBJECTIVE_HISTORY) -> list[dict[str, Any]]:

    today = today or date.today()
    since = today - timedelta(days=days - 1)
    items = [it for it in (_read(Path(path)).get("items") or [])
             if isinstance(it, dict) and it.get("date")]
    out = []
    for it in items:
        try:
            d = date.fromisoformat(str(it["date"])[:10])
        except (TypeError, ValueError):
            continue
        if since <= d <= today:
            out.append(it)
    out.sort(key=lambda x: x["date"])
    return out


def trend_line(it: dict[str, Any], limit: int | None = 3) -> str:

    sores = it.get("soreness") or []
    parts = []
    if it.get("doms") is not None:
        parts.append(f"整体 DOMS {it['doms']}/10")
    if it.get("joint_pain"):
        parts.append("关节疼痛：" + it["joint_pain"])
    details = "、".join(
        f"{x.get('part')}{('' if not x.get('type') else ' ' + str(x['type']))}"
        f"{('' if x.get('score') in (None, '') else ' ' + str(x['score']))}"
        for x in sores[:limit]
    ) + ("…" if limit is not None and len(sores) > limit else "")
    if details:
        parts.append(details)
    return "；".join(parts) or "未填"
