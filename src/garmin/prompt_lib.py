from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Any

from .config import PROFILE_FILE
from . import profile as profile_store

WEEKDAY_CN = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


STATUS_CN = {
    "PRODUCTIVE": "高效提升", "MAINTAINING": "维持", "RECOVERY": "恢复中",
    "UNPRODUCTIVE": "低效", "OVERREACHING": "过度负荷", "DETRAINING": "训练不足",
    "PEAKING": "巅峰期", "LOAD_FOCUS": "负荷聚焦", "NO_STATUS": "无状态",
    "STRAINED": "紧张", "BALANCED": "平衡", "HIGH": "偏高", "LOW": "偏低",
    "VERY_HIGH": "很高", "VERY_LOW": "很低", "OPTIMAL": "理想",
    "MODERATE": "中等", "PRIME": "最佳", "POOR": "差", "GOOD": "良好",
}


def cn(v: Any) -> Any:

    if isinstance(v, str):
        key = v.upper()
        if key in STATUS_CN:
            return STATUS_CN[key]
        base = re.sub(r"_\d+$", "", key)
        if base in STATUS_CN:
            return STATUS_CN[base]
        return v
    return v


def load_profile() -> dict[str, Any]:

    p = profile_store.load(PROFILE_FILE)
    if not PROFILE_FILE.is_file():
        print(f"⚠️ 没找到 {PROFILE_FILE}，使用空档案（PB / 目标赛事将为空）")
    return p


def pace_sec_of(p: Any) -> int | None:

    if p is None or p == "":
        return None
    s = str(p).strip()
    if ":" in s:
        try:
            mm, ss = s.split(":")[:2]
            return int(mm) * 60 + int(ss)
        except (TypeError, ValueError):
            return None
    try:
        return int(float(s))
    except (TypeError, ValueError):
        return None


def upcoming_races(profile: dict[str, Any], today: date | None = None) -> list[dict[str, Any]]:

    races = (profile.get("goals") or {}).get("races") or []
    today = today or date.today()
    out = []
    for r in races:
        try:
            d = date.fromisoformat(str(r.get("date")))
        except (ValueError, TypeError):
            continue
        if d >= today:
            out.append({**r, "date": d.isoformat(), "days_left": (d - today).days})
    out.sort(key=lambda r: r["days_left"])
    return out


def next_race(profile: dict[str, Any], today: date | None = None) -> dict[str, Any] | None:

    races = upcoming_races(profile, today)
    return races[0] if races else None


def norm_shoes(v) -> list[str]:

    if not v:
        return []
    if isinstance(v, (list, tuple, set)):
        return [str(x).strip() for x in v if str(x).strip()]
    return [p.strip() for p in re.split(r"[、,，/／|]+", str(v)) if p.strip()]


def shoes_txt(shoes) -> str:
    s = norm_shoes(shoes)
    return " / ".join(s) if s else "未标明"


def norm_soreness(s) -> list[dict[str, Any]]:

    if not s:
        return []
    if isinstance(s, dict):
        return [s] if s.get("part") and s.get("type") not in (None, "", "无") else []
    return [x for x in s if isinstance(x, dict)]
