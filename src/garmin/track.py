from __future__ import annotations

import math
from typing import Any

from .client import GarminClient


MIN_LAPS = 3


FULL_TURN_DEG = 360.0


def _turn_deg(p1: tuple[float, float], p2: tuple[float, float],
              p3: tuple[float, float]) -> float:






    a = (p1[1], p1[0])
    b = (p2[1], p2[0])
    c = (p3[1], p3[0])
    v1 = (b[0] - a[0], b[1] - a[1])
    v2 = (c[0] - b[0], c[1] - b[1])
    if not (v1[0] or v1[1]) or not (v2[0] or v2[1]):
        return 0.0
    cross = v1[0] * v2[1] - v1[1] * v2[0]
    dot = v1[0] * v2[0] + v1[1] * v2[1]
    return math.degrees(math.atan2(cross, dot))


def detect_laps(points: list[dict], min_laps: int = MIN_LAPS) -> dict[str, Any] | None:





    pts: list[tuple[float, float]] = []
    for p in points:
        lat = p.get("latitude")
        lon = p.get("longitude")
        if lat is None or lon is None:
            continue
        pt = (float(lat), float(lon))

        if pts:
            dlat = pt[0] - pts[-1][0]
            dlon = pt[1] - pts[-1][1]
            if dlat * dlat + dlon * dlon < 4e-10:
                continue
        pts.append(pt)
    if len(pts) < 3:
        return None

    total = 0.0
    for i in range(1, len(pts) - 1):
        total += _turn_deg(pts[i - 1], pts[i], pts[i + 1])

    laps = total / FULL_TURN_DEG
    if abs(laps) < min_laps:
        return None
    return {
        "laps": round(abs(laps)),
        "direction": "逆时针" if laps > 0 else "顺时针",
        "turn_deg": round(total, 0),
    }


def fetch_geo(client: GarminClient, activity_id: int) -> list[dict]:

    try:
        raw = client.try_get(f"/activity-service/activity/{activity_id}/details",
                             {"maxChartSize": 1, "maxPolylineSize": 4000}) or {}
    except Exception:
        return []
    geo = raw.get("geoPolylineDTO") if isinstance(raw, dict) else None
    if not isinstance(geo, dict):
        return []
    pts = geo.get("polyline")
    return pts if isinstance(pts, list) else []


def annotate_laps(client: GarminClient, run: dict[str, Any],
                  verbose: bool = False) -> dict[str, Any] | None:








    aid = run.get("id")
    if not aid:
        return None
    t = run.get("type")
    if t in ("treadmill_running", "indoor_running"):
        return None

    if "track_laps" in run:
        info = run.get("track_laps")
        if info:
            if verbose:
                print(f"   绕圈 {aid} → 复用缓存（{info.get('laps')} 圈）")
        return info
    pts = fetch_geo(client, aid)
    info = detect_laps(pts)
    run["track_laps"] = info
    if info and verbose:
        print(f"   绕圈 {aid} → {info['laps']} 圈（{info['direction']}）")
    return info
