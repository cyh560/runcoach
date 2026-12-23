from __future__ import annotations

import json
import os
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from .client import GarminClient, ts_to_str
from .config import OTHERS_DIR
from .metrics import dig, mean, num, rnd

ARCHIVE = OTHERS_DIR


_HEAVY = {"sleepLevels", "sleepMovement", "hrvReadings", "activityLevel", "wellnessActivityLevel"}


def _strip(obj: Any) -> Any:

    if isinstance(obj, dict):
        return {k: _strip(v) for k, v in obj.items() if k not in _HEAVY}
    if isinstance(obj, list):
        return [_strip(x) for x in obj[:50]]
    return obj


def fetch_day(client: GarminClient, d: date) -> dict[str, Any]:

    dn = client.display_name
    daily = client.get(f"/usersummary-service/usersummary/daily/{dn}",
                       {"calendarDate": d.isoformat()}) or {}
    sleep = client.get(f"/wellness-service/wellness/dailySleepData/{dn}",
                       {"date": d.isoformat(), "nonSleepBufferMinutes": 60}) or {}
    hrv = client.get(f"/hrv-service/hrv/{d.isoformat()}") or {}
    return {
        "date": d.isoformat(),
        "fetched_at": datetime.now().isoformat(timespec="seconds"),
        "daily": _strip(daily),
        "sleep": _strip(sleep),
        "hrv": _strip(hrv),
    }


def normalize(row: dict[str, Any]) -> dict[str, Any]:

    day = row.get("daily") or {}
    dto = (row.get("sleep") or {}).get("dailySleepDTO") or {}
    hs = (row.get("hrv") or {}).get("hrvSummary") or {}
    base = hs.get("baseline") or {}
    total = num(dto.get("sleepTimeSeconds"))
    start, end = dto.get("sleepStartTimestampLocal"), dto.get("sleepEndTimestampLocal")
    in_bed = (float(end) - float(start)) / 1000 if start and end else None

    def h(sec: Any) -> float | None:
        n = num(sec)
        return rnd(n / 3600, 2) if n else None

    def mins(sec: Any) -> int | None:
        n = num(sec)
        return int(round(n / 60)) if n else None

    return {
        "date": row.get("date"),
        "sleep": {
            "h": h(total),
            "bed": ts_to_str(start),
            "wake": ts_to_str(end),
            "deep_h": h(dto.get("deepSleepSeconds")),
            "light_h": h(dto.get("lightSleepSeconds")),
            "rem_h": h(dto.get("remSleepSeconds")),
            "awake_h": h(dto.get("awakeSleepSeconds")),
            "score": num(dig(dto, "sleepScores", "overall", "value")),
            "efficiency": rnd(total / in_bed * 100, 0) if total and in_bed else None,
            "hr": rnd(dto.get("avgHeartRate"), 0),
            "stress": rnd(dto.get("avgSleepStress"), 0),
            "resp": rnd(dto.get("averageRespirationValue"), 1),
            "spo2": rnd(dto.get("averageSpO2Value"), 0),
        },
        "hrv": {
            "last_night": num(hs.get("lastNightAvg")),
            "weekly": num(hs.get("weeklyAvg")),
            "base_lo": num(base.get("balancedLow")),
            "base_hi": num(base.get("balancedUpper")),
            "status": hs.get("status") or (row.get("hrv") or {}).get("status"),
        },
        "day": {
            "rhr": num(day.get("restingHeartRate")),
            "hr_max": num(day.get("maxHeartRate")),
            "hr_min": num(day.get("minHeartRate")),
            "stress_avg": num(day.get("averageStressLevel")),
            "stress_max": num(day.get("maxStressLevel")),
            "stress_rest_min": mins(day.get("restStressDuration")),
            "stress_low_min": mins(day.get("lowStressDuration")),
            "stress_mid_min": mins(day.get("mediumStressDuration")),
            "stress_high_min": mins(day.get("highStressDuration")),
            "stress_activity_min": mins(day.get("activityStressDuration")),
            "bb_high": num(day.get("bodyBatteryHighestValue")),
            "bb_low": num(day.get("bodyBatteryLowestValue")),
            "bb_wake": num(day.get("bodyBatteryAtWakeTime")),
            "steps": num(day.get("totalSteps")),
            "distance_km": rnd((num(day.get("totalDistanceMeters")) or 0) / 1000, 1) or None,
            "floors": num(day.get("floorsAscended")),
            "kcal": num(day.get("totalKilocalories")),
            "active_kcal": num(day.get("activeKilocalories")),
            "intensity_mod": num(day.get("moderateIntensityMinutes")),
            "intensity_vig": num(day.get("vigorousIntensityMinutes")),
            "resp": rnd(day.get("avgWakingRespirationValue"), 1),
            "spo2": rnd(day.get("averageSpo2"), 0),
            "hydration_ml": num(day.get("hydrationInMl")),
        },
    }


def _atomic_write(path: Path, obj: Any) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1, default=str),
                   encoding="utf-8")
    os.replace(tmp, path)


def collect(client: GarminClient, days: int = 28, today: date | None = None,
            verbose: bool = True) -> tuple[list[dict[str, Any]], dict[str, int]]:

    today = today or date.today()
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    stat = {"new": 0, "reused": 0, "empty": 0}
    rows: list[dict[str, Any]] = []
    if verbose:
        print(f"④ 参考数据（睡眠 / HRV / 压力 / 身体电量，近 {days} 天 → output/others/）")

    for i in range(days - 1, -1, -1):
        d = today - timedelta(days=i)
        path = ARCHIVE / f"{d.isoformat()}.json"
        row = None

        if path.is_file() and i >= 2:
            try:
                row = json.loads(path.read_text(encoding="utf-8"))

                if (i < 7 and (row.get("daily") or {}).get("includesWellnessData") is False
                        and not row.get("hrv") and not ((row.get("sleep") or {}).get("dailySleepDTO") or {}).get("sleepTimeSeconds")):
                    row = None
                else:
                    stat["reused"] += 1
            except (OSError, ValueError):
                row = None
        if row is None:
            row = fetch_day(client, d)
            if row.get("daily") or row.get("sleep"):
                _atomic_write(path, row)
                stat["new"] += 1
            else:
                stat["empty"] += 1
            if verbose and i % 7 == 0:
                print(f"   {d} · 已有 {len(rows) + 1} 天")
        rows.append(row)

    if verbose:
        print(f"   新增 {stat['new']} 天，复用 {stat['reused']} 天"
              f"{('，空数据 ' + str(stat['empty']) + ' 天') if stat['empty'] else ''}")
    return rows, stat


def _avg(rows: list[dict[str, Any]], path: tuple[str, ...]) -> float | None:

    vals = []
    for r in rows:
        v: Any = r
        for k in path:
            v = (v or {}).get(k) if isinstance(v, dict) else None
        if isinstance(v, (int, float)):
            vals.append(float(v))
    return rnd(mean(vals), 1) if vals else None


def digest(rows: list[dict[str, Any]]) -> dict[str, Any]:

    norm = [normalize(r) for r in rows if (r.get("daily") or r.get("sleep"))]
    if not norm:
        return {}
    last7 = norm[-7:]

    def pair(path: tuple[str, ...]) -> tuple[float | None, float | None]:
        return _avg(last7, path), _avg(norm, path)

    metrics = {
        "sleep_h": pair(("sleep", "h")),
        "sleep_score": pair(("sleep", "score")),
        "sleep_eff": pair(("sleep", "efficiency")),
        "sleep_stress": pair(("sleep", "stress")),
        "rhr": pair(("day", "rhr")),
        "stress_avg": pair(("day", "stress_avg")),
        "stress_high_min": pair(("day", "stress_high_min")),
        "bb_high": pair(("day", "bb_high")),
        "bb_low": pair(("day", "bb_low")),
        "steps": pair(("day", "steps")),
        "resp": pair(("day", "resp")),
        "spo2": pair(("day", "spo2")),
        "hrv": pair(("hrv", "last_night")),
    }
    return {
        "days": len(norm),
        "window": [norm[0].get("date"), norm[-1].get("date")],
        "avg_7d_vs_28d": {k: {"7d": v[0], "28d": v[1]} for k, v in metrics.items()},
        "recent": last7,
    }


def snapshot(rows: list[dict[str, Any]], out_dir: Path, days: int = 28) -> Path | None:

    rows = [r for r in rows if (r.get("daily") or r.get("sleep"))]
    if not rows:
        return None
    payload = {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "window_days": days,
        "note": ("近 28 天睡眠 / HRV / 压力 / 身体电量 / 步数；原始响应在 output/others/。"
                 "这份不进 Prompt，只供人工回看。"),
        "count": len(rows),
        "days": [normalize(r) for r in rows],
    }
    out = out_dir / "others_28d.json"
    _atomic_write(out, payload)
    return out
