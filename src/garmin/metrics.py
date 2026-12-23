from __future__ import annotations

import json
import math
import os
from datetime import date, datetime, timedelta
from typing import Any

from .client import GarminClient, ts_to_str
from .config import OTHERS_DIR, DETAIL_DIR, GEAR_LINKS_FILE, RUN_NOTES_FILE, RUNS_DIR, ZONE_DIR
from . import run_notes
from . import track


RUN_TYPES = {"running", "trail_running", "treadmill_running", "track_running", "indoor_running"}



DETAIL_DAYS = 14


FRAG_KM = 2.0


SB_LOOKBACK = 200



SB_PACE_TOL = 30



SB_DIST = {
    "1500": (1500.0, 0.06),
    "5000": (5000.0, 0.02),
    "10000": (10000.0, 0.02),
    "half": (21097.5, 0.02),
    "full": (42195.0, 0.03),
}



MERGE_GAP_MIN = 15

TYPE_CN = {
    "running": "跑步", "trail_running": "越野跑", "treadmill_running": "跑步机",
    "track_running": "场地跑", "indoor_running": "室内跑",
    "cycling": "骑行", "road_biking": "公路骑行", "indoor_cycling": "室内骑行",
    "strength_training": "力量训练", "cardio": "有氧", "walking": "步行",
    "hiking": "徒步", "swimming": "游泳", "lap_swimming": "泳池游泳",
    "yoga": "瑜伽", "other": "其他",
}





def dig(obj: Any, *keys: str, default: Any = None) -> Any:
    cur = obj
    for k in keys:
        if isinstance(cur, dict):
            cur = cur.get(k)
        elif isinstance(cur, list) and isinstance(k, int):
            cur = cur[k] if 0 <= k < len(cur) else None
        else:
            return default
        if cur is None:
            return default
    return cur


def num(v: Any) -> float | int | None:

    try:
        f = float(v)
        if math.isnan(f) or math.isinf(f):
            return None
        return int(f) if f.is_integer() else f
    except (TypeError, ValueError):
        return None


def rnd(v: Any, nd: int = 1) -> float | int | None:
    f = num(v)
    if f is None:
        return None
    r = round(f, nd)
    return int(r) if float(r).is_integer() else r


def mean(vals: list[float]) -> float | None:
    vals = [v for v in vals if v is not None]
    return sum(vals) / len(vals) if vals else None


def std(vals: list[float]) -> float | None:
    vals = [v for v in vals if v is not None]
    if len(vals) < 2:
        return None
    m = sum(vals) / len(vals)
    return math.sqrt(sum((v - m) ** 2 for v in vals) / (len(vals) - 1))


def parse_local(dt_str: str | None) -> date | None:
    if not dt_str:
        return None
    try:
        return date.fromisoformat(str(dt_str)[:10])
    except ValueError:
        return None










def parse_time_str(s: Any) -> int | None:

    if s is None or str(s).strip() == "":
        return None
    parts = str(s).strip().split(":")
    try:
        nums = [int(float(x)) for x in parts]
    except ValueError:
        return None
    if len(nums) == 2:
        return nums[0] * 60 + nums[1]
    if len(nums) == 3:
        return nums[0] * 3600 + nums[1] * 60 + nums[2]
    if len(nums) == 1:
        return nums[0]
    return None


def fmt_time_sec(sec: float | None) -> str | None:

    if not sec:
        return None
    s = int(round(sec))
    h, rem = divmod(s, 3600)
    m, ss = divmod(rem, 60)
    return f"{h}:{m:02d}:{ss:02d}" if h else f"{m}:{ss:02d}"


def fmt_pace(sec_per_km: float | None) -> str | None:
    if not sec_per_km:
        return None
    s = int(round(sec_per_km))
    return f"{s // 60}:{s % 60:02d}"













LTHR_ZONES = ((85, "Z1"), (90, "Z2"), (95, "Z3"), (100, "Z4"), (999, "Z5"))


def zone_idx(hr: float | None, lthr: float | None) -> int:

    if not hr or not lthr:
        return -1
    pct = hr / lthr * 100
    for i, (hi, _) in enumerate(LTHR_ZONES):
        if pct < hi:
            return i
    return 4


def fetch_lthr(client: GarminClient) -> int | None:

    raw = client.try_get("/userprofile-service/userprofile/user-settings") or {}
    ud = raw.get("userData") or {}
    v = num(ud.get("lactateThresholdHeartRate"))
    return int(v) if v else None


def _read_json(path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write_json(path, obj: Any) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1, default=str),
                       encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


def zone_minutes(client: GarminClient, run: dict, lthr: float | None,
                 verbose: bool = False) -> dict[str, Any]:






    aid = run.get("id")
    if not aid or not lthr:
        return {}
    path = ZONE_DIR / f"{aid}.json"
    cached = _read_json(path)
    if isinstance(cached, dict) and cached.get("lthr") == lthr and cached.get("zone45_min") is not None:
        return cached



    detail = _read_json(DETAIL_DIR / f"{aid}.json")
    if (isinstance(detail, dict) and detail.get("lthr_used") == lthr
            and isinstance(detail.get("zone_min_lthr"), dict)):
        zones = {str(k).lower(): v for k, v in detail["zone_min_lthr"].items()}
        out = {"id": aid, "date": run.get("date"), "lthr": lthr, "source": "lthr",
               "hr_zone_min": zones,
               "zone45_min": detail.get("z45_min_lthr"),
               "total_min": detail.get("zone_total_min")}
        _write_json(path, out)
        return out

    raw = client.try_get(f"/activity-service/activity/{aid}/details",
                         {"maxChartSize": 2000, "maxPolylineSize": 2000})
    if not isinstance(raw, dict):
        return {}
    desc = {m.get("key"): m.get("metricsIndex") for m in (raw.get("metricDescriptors") or [])}
    rows = raw.get("activityDetailMetrics") or []
    i_t, i_hr = desc.get("directTimestamp"), desc.get("directHeartRate")
    if i_t is None or i_hr is None or not rows:
        return {}

    zone_sec = [0.0] * 5
    prev_t: float | None = None
    prev_hr: float | None = None
    for r in rows:
        m = r.get("metrics") or []
        if len(m) <= i_t:
            continue
        t = num(m[i_t])
        hr = num(m[i_hr]) if len(m) > i_hr else None
        if t and prev_t and hr and prev_hr:
            dt = (t - prev_t) / 1000.0
            if 0 < dt <= 10:
                zi = zone_idx(prev_hr, lthr)
                if zi >= 0:
                    zone_sec[zi] += dt
        if t:
            prev_t, prev_hr = t, hr

    total = sum(zone_sec)
    if total <= 0:
        return {}
    out = {
        "id": aid,
        "date": run.get("date"),
        "lthr": lthr,
        "source": "lthr",
        "hr_zone_min": {LTHR_ZONES[i][1].lower(): round(v / 60, 1)
                        for i, v in enumerate(zone_sec)},
        "zone45_min": round((zone_sec[3] + zone_sec[4]) / 60, 1),
        "total_min": round(total / 60, 1),
    }
    _write_json(path, out)
    if verbose:
        print(f"   划区 {run.get('date')} {run.get('name')}：Z4+Z5 {out['zone45_min']} min"
              f"（LTHR {lthr}）")
    return out










def _gear_name_of(item: Any) -> tuple[str | None, str | None]:

    if isinstance(item, list):
        for x in item:
            name, model = _gear_name_of(x)
            if name:
                return name, model
        return None, None
    if not isinstance(item, dict):
        return None, None
    for key in ("gear", "gearList", "gearItems", "gearDTO", "gearInfo"):
        if key in item:
            name, model = _gear_name_of(item[key])
            if name:
                return name, model
    name = (item.get("displayName") or item.get("gearName") or item.get("name")
            or item.get("customMakeModel"))
    if name:
        model = item.get("customMakeModel") or item.get("gearModelName") or item.get("model")
        return str(name).strip() or None, (str(model).strip() if model else None)
    return None, None


def load_gear_links() -> dict[str, Any]:
    raw = _read_json(GEAR_LINKS_FILE)
    return raw if isinstance(raw, dict) else {}


def activity_gear(client: GarminClient, aid: Any, links: dict[str, Any],
                  verbose: bool = False) -> dict[str, Any]:






    if not aid:
        return {}
    key = str(aid)
    hit = links.get(key)
    if isinstance(hit, dict):
        return hit
    if (links.get("_meta") or {}).get("skip"):
        return {}

    name, model = _gear_name_of(client.try_get("/gear-service/gear/filterGear",
                                               {"activityId": aid}))
    if name:
        links[key] = {"name": name, "model": model}
        if verbose:
            print(f"   跑鞋 {aid} → {name}")
        return links[key]
    return {}





def _front_km_time(laps: list[dict], target_m: float) -> dict[str, Any] | None:






    if not laps:
        return None
    acc_m = 0.0
    acc_sec = 0.0
    hr = []
    for lap in laps:
        km = (lap.get("km") or 0) * 1000
        sec = lap.get("sec") or 0
        if km <= 0 or sec <= 0:
            continue
        if acc_m + km >= target_m:
            need = target_m - acc_m
            acc_sec += sec * (need / km)
            acc_m = target_m
            hr.append(lap.get("hr_avg"))
            break
        acc_sec += sec
        acc_m += km
        hr.append(lap.get("hr_avg"))
    if acc_m < target_m * 0.98:
        return None
    pace = acc_sec / (target_m / 1000)
    hrs = [h for h in hr if h]
    return {
        "time_sec": int(round(acc_sec)),
        "pace_sec": int(round(pace)),
        "hr": round(sum(hrs) / len(hrs)) if hrs else None,
    }


def season_bests(runs: list[dict], pbs: dict[str, str] | None = None,
                 window: int = SB_LOOKBACK,
                 tol_sec: int = SB_PACE_TOL,
                 annots: dict[str, dict] | None = None) -> dict[str, Any]:










    pbs = pbs or {}
    since = date.today() - timedelta(days=window)
    out: dict[str, Any] = {
        "window_days": window,
        "since": since.isoformat(),
        "tolerance_sec_per_km": tol_sec,
        "manual_pbs": {},
        "items": {},
    }
    manual_pbs: dict[str, str] = out["manual_pbs"]



    extra_manual: dict[str, list[tuple[float, dict[str, Any]]]] = {}
    if annots:
        known_days = {str(r.get("date") or "")[:10] for r in runs}
        known_ids = {str(r.get("id") or "") for r in runs}
        for key, meta in annots.items():
            if key in known_days or key in known_ids:
                continue
            for dk, mk in (meta.get("marks") or {}).items():
                if dk not in SB_DIST or not parse_time_str(mk.get("time")):
                    continue
                ts = parse_time_str(mk["time"])
                km_used = SB_DIST[dk][0] / 1000
                p = ts / km_used
                cand = {
                    "id": None, "date": mk.get("date") or key, "name": "人工标注",
                    "km": km_used, "time": fmt_time_sec(ts), "time_sec": int(round(ts)),
                    "pace": fmt_pace(p), "pace_sec": int(round(p)),
                    "manual": True, "tentative": True,
                }
                extra_manual.setdefault(dk, []).append((p, cand))
                if "PB" in (mk.get("kinds") or []):
                    manual_pbs[dk] = cand["time"]

    for key, (dist_m, rel) in SB_DIST.items():
        item: dict[str, Any] = {"dist_m": dist_m, "pb": str(pbs.get(key) or "").strip()}



        manual: list[tuple[float, dict[str, Any]]] = []
        for r in runs:
            mk = (r.get("best_marks") or {}).get(key) or {}
            kinds = mk.get("kinds") or []
            if not (set(kinds) & {"PB", "SB"}):
                continue
            ts = parse_time_str(mk.get("time")) if mk.get("time") else None
            if ts:
                km_used = dist_m / 1000
                p = ts / km_used
            elif (r.get("duration_min") or 0) > 0 and (r.get("km") or 0) > 0:
                ts = r["duration_min"] * 60
                km_used = r["km"]
                p = ts / km_used
            else:
                continue
            cand = {
                "id": r.get("id"), "date": mk.get("date") or r.get("date"),
                "name": r.get("name"), "km": km_used,
                "time": fmt_time_sec(ts), "time_sec": int(round(ts)),
                "pace": fmt_pace(p), "pace_sec": int(round(p)),
                "hr": r.get("hr_avg"), "manual": True, "tentative": True,
            }
            manual.append((p, cand))
            if "PB" in kinds:
                manual_pbs[key] = cand["time"]
        manual.extend(extra_manual.get(key, []))
        manual.sort(key=lambda x: x[0])

        lo, hi = dist_m * (1 - rel), dist_m * (1 + rel)
        pool = [r for r in runs
                if (r.get("km") or 0) * 1000 >= lo
                and (r.get("km") or 0) * 1000 <= hi
                and (r.get("duration_min") or 0) > 0
                and (r.get("age_days") is None or r["age_days"] <= window)]





        for r in pool:
            r["_sb_pace"] = r["duration_min"] * 60 / r["km"] + \
                (r.get("gps_drift_sec") or 0)
        n_drift = sum(1 for r in pool if r.get("gps_drift_sec"))
        best = min(pool, key=lambda r: r["_sb_pace"]) if pool else None
        auto: dict[str, Any] | None = None
        if best:
            psec = best["_sb_pace"]
            tsec = best["duration_min"] * 60
            auto = {
                "id": best.get("id"), "date": best.get("date"), "name": best.get("name"),
                "km": best.get("km"), "time": fmt_time_sec(tsec),
                "time_sec": int(round(tsec)), "pace": fmt_pace(psec),
                "pace_sec": int(round(psec)), "hr": best.get("hr_avg"),
            }
            if best.get("gps_drift_sec"):

                auto["gps_drift_sec"] = best["gps_drift_sec"]
                auto["pace_raw"] = fmt_pace(tsec / best["km"])
            if n_drift:
                auto["drift_corrected"] = n_drift





        for r in runs:
            rkm = (r.get("km") or 0) * 1000
            if rkm <= hi:
                continue
            if (r.get("age_days") is not None and r["age_days"] > window):
                continue
            f = _front_km_time(r.get("splits") or [], dist_m)
            if not f:
                continue
            drift = r.get("gps_drift_sec") or 0
            f_pace = f["pace_sec"] + drift
            if auto is None or f_pace < auto["pace_sec"]:
                auto = {
                    "id": r.get("id"), "date": r.get("date"), "name": r.get("name"),
                    "km": round(dist_m / 1000, 2),
                    "time": fmt_time_sec(f["time_sec"]), "time_sec": f["time_sec"],
                    "pace": fmt_pace(f_pace), "pace_sec": int(round(f_pace)),
                    "hr": f["hr"], "front_km": True,
                    "full_km": round(rkm / 1000, 2),
                }
                if drift:
                    auto["gps_drift_sec"] = drift
                    auto["pace_raw"] = fmt_pace(f["pace_sec"])

        if manual:
            item.update(manual[0][1])
            item["valid"] = True
            item["note"] = "人工标注（暂定）"
            if auto and auto["pace_sec"] < item["pace_sec"]:
                item["beat_by"] = {k: auto[k] for k in ("time", "date", "id")
                                   if auto.get(k)}
            out["items"][key] = item
            continue

        if not auto:
            item["skip"] = "近半年没有该距离的跑步记录"
            out["items"][key] = item
            continue

        psec = auto["pace_sec"]
        pb_ref = manual_pbs.get(key) or pbs.get(key)
        pb_t = parse_time_str(pb_ref)
        pb_pace = pb_t / (dist_m / 1000) if pb_t else None
        if pb_pace is None:
            item.update(auto)
            item["valid"] = True
            item["note"] = "未填该距离 PB，按最快记录计"
        elif psec - pb_pace > tol_sec:
            item.update({"valid": False, "closest": auto})
            item["skip"] = (f"近半年最快 {auto['time']}（{auto['pace']}/km），"
                            f"配速比 PB 慢 {int(round(psec - pb_pace))} s/km，不算好好跑")
        else:
            item.update(auto)
            item["valid"] = True
            item["gap_sec"] = int(round(psec - pb_pace))
        out["items"][key] = item

    return out





def _start_dt(r: dict) -> datetime | None:
    s = r.get("start") or ""
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        return None


def _group_gap_min(prev: dict, cur: dict) -> float:

    a, b = _start_dt(prev), _start_dt(cur)
    if not a or not b:
        return 1e9
    end = a + timedelta(minutes=prev.get("duration_min") or 0)
    return max(0.0, (b - end).total_seconds() / 60)


def _wmean(pairs: list[tuple[float, float]], nd: int = 1) -> float | None:

    pairs = [(v, w) for v, w in pairs if v is not None and w]
    if not pairs:
        return None
    tw = sum(w for _, w in pairs)
    return round(sum(v * w for v, w in pairs) / tw, nd) if tw else None


def _sum_or_none(group: list[dict], key: str) -> float | None:
    vals = [r.get(key) for r in group if r.get(key) is not None]
    return round(sum(vals), 2) if vals else None


def _max_or_none(group: list[dict], key: str) -> float | None:
    vals = [r.get(key) for r in group if r.get(key) is not None]
    return max(vals) if vals else None


def _nested(r: dict, *keys: str) -> Any:
    cur: Any = r
    for k in keys:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(k)
    return cur


def _merge_group(group: list[dict]) -> dict:














    if len(group) == 1:
        return group[0]

    first = group[0]

    main = max(group, key=lambda r: ((r.get("training_load") or 0), (r.get("km") or 0)))
    km = sum(r.get("km") or 0 for r in group)
    dur = sum(r.get("duration_min") or 0 for r in group)
    mov = sum(r.get("moving_min") or 0 for r in group)
    pace_sec = dur * 60 / km if km else None

    def by_km(key: str, nd: int = 1) -> float | None:
        return _wmean([(r.get(key), r.get("km") or 0) for r in group], nd)

    def by_time(key: str) -> float | None:
        return _wmean([(r.get(key), r.get("moving_min") or r.get("duration_min") or 0)
                       for r in group])

    def nested_by_time(key: str) -> float | None:
        return _wmean([(_nested(r, "power", key),
                        r.get("moving_min") or r.get("duration_min") or 0) for r in group])

    zone_sum: dict[str, float] = {}
    for r in group:
        for k, v in (r.get("hr_zone_min") or {}).items():
            if v:
                zone_sum[k] = zone_sum.get(k, 0) + v


    srcs = [r.get("zone_source") or "garmin" for r in group]
    zone_src = srcs[0] if len(set(srcs)) == 1 else "mixed"

    inten: dict[str, float | None] = {}
    for k in ("moderate", "vigorous"):
        vals = [(_nested(r, "intensity_min", k) if isinstance(r.get("intensity_min"), dict)
                 else None) for r in group]
        vals = [v for v in vals if v is not None]
        inten[k] = round(sum(vals), 1) if vals else None

    temps = [r.get("temp") for r in group if isinstance(r.get("temp"), dict)]
    temp = None
    if temps:
        temp = {
            "avg": _wmean([(r["temp"].get("avg"), r.get("duration_min") or 0)
                           for r in group if isinstance(r.get("temp"), dict)]),
            "min": min([t.get("min") for t in temps if t.get("min") is not None], default=None),
            "max": max([t.get("max") for t in temps if t.get("max") is not None], default=None),
        }

    laps: list[dict] = []
    for si, r in enumerate(group, 1):
        for lap in (r.get("splits") or []):
            laps.append({**lap, "idx": len(laps) + 1, "seg": si})

    strap = [r for r in group if (r.get("sensor") or {}).get("hr_strap")]
    sensors = dict(group[0].get("sensor") or {})
    sensors.update({
        "has_hr": any((r.get("sensor") or {}).get("has_hr") for r in group),
        "has_running_dynamics": any((r.get("sensor") or {}).get("has_running_dynamics") for r in group),
        "has_power": any((r.get("sensor") or {}).get("has_power") for r in group),
        "has_gct_balance": bool(strap),
        "hr_strap": bool(strap),
        "hr_source": "胸带" if strap else sensors.get("hr_source"),
        "reliability": max((str((r.get("sensor") or {}).get("reliability") or "none")
                            for r in group),
                           key=lambda x: {"high": 3, "medium": 2, "low": 1}.get(x, 0)),
    })


    drifts = [r.get("gps_drift_sec") or 0 for r in group]
    drift = max(drifts) if any(drifts) else 0
    notes: list[str] = []
    for r in group:
        t = str(r.get("note") or "").strip()
        if t and t not in notes:
            notes.append(t)
    marks: dict[str, dict] = {}
    for r in group:
        for dk, dv in (r.get("best_marks") or {}).items():
            cur = marks.setdefault(dk, {"kinds": []})
            for kind in (dv.get("kinds") or []):
                if kind not in cur["kinds"]:
                    cur["kinds"].append(kind)
            for field in ("time", "date"):
                if dv.get(field) and not cur.get(field):
                    cur[field] = dv[field]

    merged = {

        "id": f"merge-{first.get('date')}-{len(group)}",
        "date": first.get("date"),
        "start": first.get("start"),
        "age_days": min(_age(r) for r in group),
        "name": f"{main.get('name')} 等 {len(group)} 段",
        "type": main.get("type") or first.get("type"),
        "type_cn": main.get("type_cn") or first.get("type_cn"),
        "location": first.get("location") or main.get("location"),
        "km": rnd(km, 2),
        "duration_min": rnd(dur, 1),
        "moving_min": rnd(mov, 1),
        "pace": fmt_pace(pace_sec),
        "pace_sec": rnd(pace_sec, 0),
        "gap_pace": fmt_pace(1000 / by_km("gap_speed", 4)) if by_km("gap_speed", 4) else None,
        "gap_speed": by_km("gap_speed", 4),
        "speed_mps": rnd(by_time("speed_mps"), 2),
        "hr_avg": rnd(by_time("hr_avg"), 0),
        "hr_max": _max_or_none(group, "hr_max"),
        "hr_zone_min": {k: rnd(v, 1) for k, v in sorted(zone_sum.items())},
        "zone45_min": rnd(sum((r.get("zone45_min") or 0) for r in group), 1),
        "zone45_garmin": rnd(sum((r.get("zone45_garmin") or r.get("zone45_min") or 0)
                                 for r in group), 1),
        "zone_source": zone_src,
        "cadence": rnd(by_km("cadence"), 0),
        "cadence_max": _max_or_none(group, "cadence_max"),
        "gct_ms": rnd(by_km("gct_ms"), 1),
        "gct_balance_pct": rnd(by_km("gct_balance_pct"), 1),
        "osc_cm": rnd(by_km("osc_cm"), 1),
        "ratio_pct": rnd(by_km("ratio_pct"), 1),
        "stride_m": rnd(by_km("stride_m"), 2),
        "elev_gain": _sum_or_none(group, "elev_gain"),
        "elev_loss": _sum_or_none(group, "elev_loss"),
        "elev_avg": rnd(by_km("elev_avg"), 1),
        "calories": _sum_or_none(group, "calories"),
        "water_ml": _sum_or_none(group, "water_ml"),
        "steps": _sum_or_none(group, "steps"),
        "body_battery_delta": _sum_or_none(group, "body_battery_delta"),
        "training_load": rnd(sum((r.get("training_load") or 0) for r in group), 0),
        "aerobic_te": _max_or_none(group, "aerobic_te"),
        "anaerobic_te": _max_or_none(group, "anaerobic_te"),
        "te_label": main.get("te_label"),
        "intensity_min": inten,
        "temp": temp,
        "power": {
            "avg": rnd(nested_by_time("avg"), 0),
            "norm": rnd(nested_by_time("norm"), 0),
            "max": _max_or_none([r.get("power") or {} for r in group], "max"),
        },
        "gear_name": main.get("gear_name") or first.get("gear_name"),
        "sensor": sensors,
        "splits": laps,
        "splits_summary": _splits_summary(laps, km) if laps else {"n": 0},
        "merged_from": [r.get("id") for r in group],

        **({"gps_drift_sec": drift, "data_quality": "gps_drift",
            "pace_adj": fmt_pace(pace_sec + drift)} if drift else {}),
        **({"note": "；".join(notes)} if notes else {}),
        **({"best_marks": marks} if marks else {}),
        "segments": [{"id": r.get("id"), "name": r.get("name"), "km": r.get("km"),
                      "pace": r.get("pace"), "start": (r.get("start") or "")[11:16],
                      "load": r.get("training_load"), "te": r.get("aerobic_te"),
                      "te_label": r.get("te_label")}
                     for r in group],
    }
    return merged


def cluster_runs(runs: list[dict], gap_min: int = MERGE_GAP_MIN) -> list[dict]:





    by_day: dict[str, list[dict]] = {}
    for r in runs:
        by_day.setdefault(r.get("date") or "", []).append(r)

    out: list[dict] = []
    for _, items in by_day.items():
        items.sort(key=lambda r: r.get("start") or "")
        group = [items[0]]
        for r in items[1:]:
            if _group_gap_min(group[-1], r) < gap_min:
                group.append(r)
            else:
                out.append(_merge_group(group))
                group = [r]
        out.append(_merge_group(group))
    return out






def fetch_sleep(client: GarminClient, day: date) -> dict[str, Any]:
    dn = client.display_name
    raw = client.get(f"/wellness-service/wellness/dailySleepData/{dn}",
                     {"date": day.isoformat(), "nonSleepBufferMinutes": 60}) or {}
    dto = raw.get("dailySleepDTO") or {}
    total = num(dto.get("sleepTimeSeconds"))
    start, end = dto.get("sleepStartTimestampLocal"), dto.get("sleepEndTimestampLocal")
    in_bed = None
    if start and end:
        in_bed = (float(end) - float(start)) / 1000
    return {
        "date": dto.get("calendarDate") or day.isoformat(),
        "hours": rnd(total / 3600, 2) if total else None,
        "deep_h": rnd(num(dto.get("deepSleepSeconds")) / 3600, 2) if dto.get("deepSleepSeconds") else None,
        "rem_h": rnd(num(dto.get("remSleepSeconds")) / 3600, 2) if dto.get("remSleepSeconds") else None,
        "light_h": rnd(num(dto.get("lightSleepSeconds")) / 3600, 2) if dto.get("lightSleepSeconds") else None,
        "awake_h": rnd(num(dto.get("awakeSleepSeconds")) / 3600, 2) if dto.get("awakeSleepSeconds") else None,
        "score": dig(dto, "sleepScores", "overall", "value"),
        "quality": dig(dto, "sleepScores", "overall", "qualifierKey"),
        "efficiency": rnd(total / in_bed * 100, 0) if total and in_bed else None,
        "start": ts_to_str(start),
        "end": ts_to_str(end),
        "avg_hr": rnd(dto.get("avgHeartRate"), 0),
        "avg_stress": rnd(dto.get("avgSleepStress"), 0),
        "avg_resp": rnd(dto.get("averageRespirationValue"), 1),
        "spo2": rnd(dto.get("averageSpO2Value"), 0),
        "_raw_hrv": raw.get("avgOvernightHrv"),
    }


def fetch_hrv(client: GarminClient, day: date) -> dict[str, Any]:
    raw = client.get(f"/hrv-service/hrv/{day.isoformat()}") or {}
    s = raw.get("hrvSummary") or {}
    last = num(s.get("lastNightAvg"))
    base = s.get("baseline") or {}
    lo, hi = num(base.get("balancedLow")), num(base.get("balancedUpper"))
    mid = (lo + hi) / 2 if lo and hi else None
    return {
        "date": s.get("calendarDate") or day.isoformat(),
        "last_night": last,
        "weekly_avg": num(s.get("weeklyAvg")),
        "last_night_high": num(s.get("lastNight5MinHigh")),
        "baseline_low": lo,
        "baseline_upper": hi,
        "status": s.get("status") or raw.get("status"),
        "delta_pct": round((last - mid) / mid * 100, 1) if last and mid else None,
    }


def fetch_training_status(client: GarminClient, day: date) -> dict[str, Any]:
    raw = client.get(f"/metrics-service/metrics/trainingstatus/aggregated/{day.isoformat()}") or {}
    vo2 = None
    for path in (("mostRecentVO2Max", "generic", "vo2MaxPreciseValue"),
                 ("mostRecentVO2Max", "generic", "vo2MaxValue")):
        vo2 = dig(raw, *path)
        if vo2:
            break
    status = dig(raw, "mostRecentTrainingStatus", "latestTrainingStatusData")
    phrase, load_balance, acute, chronic, acwr = None, None, None, None, None
    acwr_pct = None
    if isinstance(status, dict) and status:
        first = next(iter(status.values()))
        phrase = dig(first, "trainingStatusFeedbackPhrase") or dig(first, "trainingStatus")
        atl = dig(first, "acuteTrainingLoadDTO") or {}
        acute = num(atl.get("dailyTrainingLoadAcute") or atl.get("acuteTrainingLoad"))
        chronic = num(atl.get("dailyTrainingLoadChronic") or atl.get("chronicTrainingLoad"))


        acwr = num(atl.get("dailyAcuteChronicWorkloadRatio"))
        acwr_pct = num(atl.get("acwrPercent"))
        if acwr is None and acwr_pct is not None:
            acwr = None
        load_balance = atl.get("acwrStatus") or atl.get("dailyTrainingLoadBalanceStatus")
    return {
        "vo2max": rnd(vo2, 1),
        "training_status": phrase,
        "load_balance": load_balance,
        "acute_load": rnd(acute, 0),
        "chronic_load": rnd(chronic, 1),
        "acwr": rnd(acwr, 2),
        "acwr_percentile": rnd(acwr_pct, 0),
        "readiness": fetch_readiness(client, day),
    }


def fetch_readiness(client: GarminClient, day: date) -> dict[str, Any]:
    raw = client.get(f"/metrics-service/metrics/trainingreadiness/{day.isoformat()}") or []
    stamp = day.isoformat()
    ready = parse_readiness(raw, stamp)
    if ready["score"] is not None or ready["recovery_time_h"] is not None:
        _write_json(OTHERS_DIR / "readiness" / f"{stamp}.json", ready)
    return ready


def parse_readiness(raw, stamp: str) -> dict[str, Any]:
    snapshots = raw if isinstance(raw, list) else [raw]
    item = max((row for row in snapshots if isinstance(row, dict)
                and (row.get("calendarDate") or stamp) == stamp),
               key=lambda row: row.get("timestamp") or "", default={})
    recovery_minutes = num(item.get("recoveryTime"))
    if item.get("recoveryTimeChangePhrase") == "REACHED_ZERO":
        recovery_minutes = 0
    return {
        "date": stamp,
        "score": num(item.get("score")),
        "level": item.get("level"),
        "feedback": item.get("feedbackLong"),
        "sleep_score": num(dig(item, "sleepScore")),
        "hrv_factor": num(dig(item, "hrvFactorPercent")),
        "recovery_time_min": recovery_minutes,
        "recovery_time_h": rnd(recovery_minutes / 60, 1) if recovery_minutes is not None else None,
    }


def fetch_activities(client: GarminClient, since: date, limit: int = 120) -> list[dict]:

    out: list[dict] = []
    seen: set[int] = set()
    for page in range(6):
        data = client.get("/activitylist-service/activities/search/activities",
                          {"start": page * limit, "limit": limit})
        if not isinstance(data, list):
            raise RuntimeError(f'活动第 {page + 1} 页未取全，本次停止生成，保留已有快照。')
        if not data:
            break
        for a in data:
            aid = a.get("activityId")
            if aid in seen:
                continue
            seen.add(aid)
            if (parse_local(a.get("startTimeLocal")) or date.min) >= since:
                out.append(a)
        if len(data) < limit:
            break
        if (parse_local(data[-1].get("startTimeLocal")) or date.max) < since:
            break
    else:
        raise RuntimeError('活动分页达到上限，历史窗口覆盖未确认，本次停止生成。')
    return out


def fetch_splits(client: GarminClient, activity_id: int) -> list[dict]:

    try:
        raw = client.get(f"/activity-service/activity/{activity_id}/splits") or {}
    except (SystemExit, Exception):
        return []
    return [lap for lap in (raw.get("lapDTOs") or []) if isinstance(lap, dict)]


def has_lap_records(laps: Any) -> bool:






    if not isinstance(laps, list) or not laps:
        return False
    return any(isinstance(l, dict) and (l.get("pace") or l.get("sec"))
               for l in laps)


def _load_run_archive_splits() -> dict[Any, list[dict]]:






    out: dict[Any, list[dict]] = {}
    if not RUNS_DIR.is_dir():
        return out
    for p in RUNS_DIR.glob("*.json"):
        if p.name.startswith("_"):
            continue
        try:
            r = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(r, dict):
            continue
        splits = r.get("splits")
        if has_lap_records(splits):
            out[r.get("id")] = splits
    return out


def _lap_record(lap: dict, idx: int) -> dict[str, Any]:
    km = (num(lap.get("distance")) or 0) / 1000
    sec = num(lap.get("duration")) or 0
    return {
        "idx": idx,
        "km": rnd(km, 2),
        "sec": rnd(sec, 0),
        "pace": fmt_pace(sec / km) if km else None,
        "gap_pace": fmt_pace(sec / km) if km else None,
        "hr_avg": num(lap.get("averageHR")),
        "hr_max": num(lap.get("maxHR")),
        "cadence": rnd(num(lap.get("averageRunCadence")), 0),
        "gct_ms": rnd(lap.get("groundContactTime"), 1),
        "osc_cm": rnd(lap.get("verticalOscillation"), 1),
        "ratio_pct": rnd(lap.get("verticalRatio"), 1),
        "stride_m": rnd(num(lap.get("strideLength")) / 100, 2) if lap.get("strideLength") else None,
        "elev_gain": num(lap.get("elevationGain")),
        "elev_loss": num(lap.get("elevationLoss")),
        "temp": num(lap.get("averageTemperature")),
        "power_avg": num(lap.get("averagePower")),
    }


def _age(r: dict) -> int:






    a = r.get("age_days")
    return 999 if a is None else a


def _lap_records(laps: list[dict] | None) -> list[dict[str, Any]]:









    out: list[dict[str, Any]] = []
    for i, lap in enumerate(laps or []):
        if not isinstance(lap, dict):
            continue
        processed = "distance" not in lap and ("sec" in lap or "pace" in lap)
        rec = dict(lap) if processed else _lap_record(lap, i + 1)
        rec["idx"] = i + 1
        out.append(rec)
    return out


def _splits_summary(laps: list[dict], total_km: float) -> dict[str, Any]:




    if not laps:
        return {"n": 0}
    km_laps = [l for l in laps if (l.get("km") or 0) >= 0.8 and (l.get("sec") or 0) > 0]
    summary: dict[str, Any] = {
        "n": len(laps),
        "km_laps": len(km_laps),
        "fastest": min(km_laps, key=lambda l: l["sec"])["pace"] if km_laps else None,
        "fastest_at": min(km_laps, key=lambda l: l["sec"])["idx"] if km_laps else None,
        "slowest": max(km_laps, key=lambda l: l["sec"])["pace"] if km_laps else None,
        "slowest_at": max(km_laps, key=lambda l: l["sec"])["idx"] if km_laps else None,
    }

    if total_km >= 4 and len(km_laps) >= 0.8 * len(laps) and len(km_laps) >= 4:
        half = len(km_laps) // 2
        first = sum(l["sec"] for l in km_laps[:half]) / half
        second = sum(l["sec"] for l in km_laps[-half:]) / half
        summary["drift_pct"] = round((second - first) / first * 100, 1)
        summary["continuous"] = True
    else:
        summary["continuous"] = False
    return summary


def split_decay(laps: list[dict], min_km: float = 0.8) -> dict[str, Any]:






    km_laps = [l for l in (laps or []) if (l.get("km") or 0) >= min_km]
    usable = [l for l in km_laps
              if l.get("gct_ms") is not None or l.get("cadence") is not None]
    n = len(usable)
    if n < 4:
        return {}
    half = n // 2
    first, second = usable[:half], usable[-half:]
    g1 = mean([l.get("gct_ms") for l in first])
    g2 = mean([l.get("gct_ms") for l in second])
    c1 = mean([l.get("cadence") for l in first])
    c2 = mean([l.get("cadence") for l in second])
    p1 = mean([l["sec"] / l["km"] for l in usable[:half] if l.get("km") and l.get("sec")])
    p2 = mean([l["sec"] / l["km"] for l in usable[-half:] if l.get("km") and l.get("sec")])
    return {
        "n": n,
        "half": half,
        "gct_first": rnd(g1, 1), "gct_second": rnd(g2, 1),
        "delta_gct": rnd(g2 - g1, 1) if g1 and g2 else None,
        "cadence_first": rnd(c1, 1), "cadence_second": rnd(c2, 1),
        "delta_cadence": rnd(c2 - c1, 1) if c1 and c2 else None,
        "pace_first": fmt_pace(p1), "pace_second": fmt_pace(p2),
    }


def build_run_record(a: dict, laps: list[dict] | None = None,
                     age: int | None = None) -> dict[str, Any]:







    km = (num(a.get("distance")) or 0) / 1000
    dur = num(a.get("duration")) or 0
    moving = num(a.get("movingDuration")) or dur
    hr_avg = num(a.get("averageHR"))
    gct = num(a.get("avgGroundContactTime"))
    bal = num(a.get("avgGroundContactBalance"))
    cad = num(a.get("averageRunningCadenceInStepsPerMinute")
              or a.get("averageRunCadence"))
    pw = num(a.get("avgPower") if a.get("avgPower") is not None else a.get("averagePower"))
    zones_s = {i: num(a.get(f"hrTimeInZone_{i}")) or 0 for i in range(1, 6)}
    lap_records = _lap_records(laps)

    if hr_avg and gct and bal is not None:
        reliability = "high"
    elif hr_avg and gct:
        reliability = "medium"
    elif hr_avg:
        reliability = "low"
    else:
        reliability = "none"

    return {
        "id": a.get("activityId"),
        "date": (a.get("startTimeLocal") or "")[:10],
        "start": (a.get("startTimeLocal") or "")[:19].replace("T", " "),
        "age_days": age,
        "name": a.get("activityName"),
        "type": dig(a, "activityType", "typeKey"),
        "type_cn": TYPE_CN.get(dig(a, "activityType", "typeKey") or "", dig(a, "activityType", "typeKey")),
        "location": a.get("locationName"),
        "km": rnd(km, 2),
        "duration_min": rnd(dur / 60, 1),
        "moving_min": rnd(moving / 60, 1),
        "pace": fmt_pace(dur / km) if km else None,

        "pace_sec": rnd(dur / km, 0) if km else None,
        "gap_pace": fmt_pace(1000 / num(a["avgGradeAdjustedSpeed"]))
        if a.get("avgGradeAdjustedSpeed") else None,
        "speed_mps": rnd(num(a.get("averageSpeed")), 2),
        "gap_speed": num(a.get("avgGradeAdjustedSpeed")),
        "hr_avg": hr_avg,
        "hr_max": num(a.get("maxHR")),
        "hr_zone_min": {f"z{i}": rnd(zones_s[i] / 60, 1) for i in range(1, 6)},
        "zone45_min": rnd((zones_s[4] + zones_s[5]) / 60, 1),


        "zone45_garmin": rnd((zones_s[4] + zones_s[5]) / 60, 1),
        "zone_source": "garmin",
        "cadence": rnd(cad, 0),
        "cadence_max": rnd(num(a.get("maxRunningCadenceInStepsPerMinute")), 0),
        "gct_ms": rnd(gct, 1),
        "gct_balance_pct": rnd(bal, 1),
        "osc_cm": rnd(a.get("avgVerticalOscillation"), 1),
        "ratio_pct": rnd(a.get("avgVerticalRatio"), 1),
        "stride_m": rnd(num(a.get("avgStrideLength")) / 100, 2) if a.get("avgStrideLength") else None,
        "elev_gain": num(a.get("elevationGain")),
        "elev_loss": num(a.get("elevationLoss")),
        "elev_avg": rnd(a.get("avgElevation"), 1),
        "calories": num(a.get("calories")),
        "water_ml": num(a.get("waterEstimated")),
        "body_battery_delta": num(a.get("differenceBodyBattery")),
        "training_load": rnd(a.get("activityTrainingLoad"), 0),
        "aerobic_te": rnd(a.get("aerobicTrainingEffect") if a.get("aerobicTrainingEffect") is not None else a.get("trainingEffect"), 1),
        "anaerobic_te": rnd(a.get("anaerobicTrainingEffect"), 1),
        "te_label": a.get("trainingEffectLabel"),
        "intensity_min": {
            "moderate": num(a.get("moderateIntensityMinutes")),
            "vigorous": num(a.get("vigorousIntensityMinutes")),
        },
        "temp": {
            "avg": num(a.get("averageTemperature")),
            "min": num(a.get("minTemperature")),
            "max": num(a.get("maxTemperature")),
        },
        "power": {
            "avg": pw,
            "norm": num(a.get("normPower") if a.get("normPower") is not None else a.get("normalizedPower")),
            "max": num(a.get("maxPower")),
        },
        "steps": num(a.get("steps")),

        "gear_name": None,
        "sensor": {
            "has_hr": hr_avg is not None,
            "has_running_dynamics": gct is not None,
            "has_power": pw is not None,

            "has_gct_balance": bal is not None,
            "hr_strap": bal is not None,
            "hr_source": "胸带" if bal is not None else ("腕表光学" if hr_avg else None),
            "reliability": reliability,
        },
        "splits": lap_records,
        "splits_summary": _splits_summary(lap_records, km),
    }





def _ef_candidate(run, e_pace_sec, m_pace_sec):
    pace = run.get("pace_sec")
    return (e_pace_sec is not None and m_pace_sec is not None and pace is not None
            and (run.get("duration_min") or 0) >= 25
            and m_pace_sec - 15 <= pace <= e_pace_sec + 40)


def collect(client: GarminClient, lookback: int = 28, save_runs: bool = True,
            verbose: bool = True, e_pace_sec: int | None = None,
            m_pace_sec: int | None = None,
            pbs: dict[str, str] | None = None) -> dict[str, Any]:









    today = date.today()
    start = today - timedelta(days=lookback - 1)

    def say(msg: str) -> None:
        if verbose:
            print(msg, flush=True)

    say(f"① 昨夜睡眠 / HRV / 训练准备度（{today}）")
    sleep = fetch_sleep(client, today)
    hrv = fetch_hrv(client, today)
    if hrv.get("last_night") is None and sleep["date"] == today.isoformat():
        hrv["last_night"] = num(sleep.get("_raw_hrv"))
        hrv["date"] = sleep["date"]
    status = fetch_training_status(client, today)
    ready = status["readiness"]
    if ready["score"] is None or ready["recovery_time_h"] is None:

        fetch_readiness(client, today - timedelta(days=1))

    say(f"② 近 {lookback} 天日汇总（静息心率基线 / 强度分钟）")
    daily: list[dict] = []
    for i in range(lookback):
        d = start + timedelta(days=i)
        s = client.get(f"/usersummary-service/usersummary/daily/{client.display_name}",
                       {"calendarDate": d.isoformat()}) or {}
        daily.append({
            "date": s.get("calendarDate") or d.isoformat(),
            "rhr": num(s.get("restingHeartRate")),
            "battery_wake": num(s.get("bodyBatteryAtWakeTime")),
            "moderate": num(s.get("moderateIntensityMinutes")) or 0,
            "vigorous": num(s.get("vigorousIntensityMinutes")) or 0,
            "steps": num(s.get("totalSteps")),
            "stress": num(s.get("averageStressLevel")),
        })

    say(f"③ 活动列表（近 {SB_LOOKBACK} 天，列表项本身已含动力学 / 分区 / 爬升）")
    acts = fetch_activities(client, today - timedelta(days=SB_LOOKBACK))

    def age_of(a) -> int:
        d = parse_local(a.get("startTimeLocal"))
        return (today - d).days if d else 999


    recent_acts = [a for a in acts if age_of(a) < DETAIL_DAYS]
    other_acts = [a for a in acts if age_of(a) >= DETAIL_DAYS]
    say(f"   近 {DETAIL_DAYS} 天 {len(recent_acts)} 次活动，"
        f"另 {len(other_acts)} 次仅用于赛季最佳 / 负荷基线")

    records: list[dict] = []
    n_split = 0



    archive_splits = _load_run_archive_splits()
    for a in recent_acts:
        is_run = dig(a, "activityType", "typeKey") in RUN_TYPES
        km = (num(a.get("distance")) or 0) / 1000




        laps: list[dict] = []
        aid = a.get("activityId")
        if is_run and km >= FRAG_KM:
            if aid in archive_splits:
                laps = archive_splits[aid]
            else:
                laps = fetch_splits(client, aid)
                if laps:
                    n_split += 1
                    if verbose:
                        say(f"   分段 {n_split} · {a.get('activityName')}")
        records.append(build_run_record(a, laps, age_of(a)))
    for a in other_acts:
        records.append(build_run_record(a, None, age_of(a)))




    lthr = fetch_lthr(client) if records else None
    if lthr:
        say(f"   实测 LTHR {lthr} bpm：近 {lookback} 天跑步按它重算分区")
    n_zone = n_miss = 0
    for r in records:
        if r.get("type") not in RUN_TYPES or _age(r) >= lookback:
            continue
        r["zone45_garmin"] = r.get("zone45_garmin", r.get("zone45_min"))
        z = zone_minutes(client, r, lthr, verbose=(n_zone % 8 == 0)) if (lthr and r.get("hr_avg")) else {}
        if z:
            r["hr_zone_min"] = z["hr_zone_min"]
            r["zone45_min"] = z["zone45_min"]
            r["zone_source"] = "lthr"
            n_zone += 1
        else:
            r["zone_source"] = "garmin"
            n_miss += 1
    if lthr and (n_zone or n_miss):
        say(f"   划区：{n_zone} 次按 LTHR 重算，{n_miss} 次缺逐秒心率沿用 Garmin 原生")


    links = load_gear_links()
    n_gear = 0
    for r in records:
        if r.get("type") not in RUN_TYPES or _age(r) >= DETAIL_DAYS:
            continue
        g = activity_gear(client, r.get("id"), links)
        if g.get("name"):
            r["gear_name"] = g["name"]
            n_gear += 1
    if n_gear:
        _write_json(GEAR_LINKS_FILE, links)
        say(f"   跑鞋：{n_gear} 次活动已绑定到鞋款")



    n_laps = 0
    for r in records:
        if r.get("type") not in RUN_TYPES or _age(r) >= DETAIL_DAYS:
            continue
        if track.annotate_laps(client, r, verbose=(n_laps == 0)):
            n_laps += 1
    if n_laps:
        say(f"   绕圈：{n_laps} 次活动在场地绕圈（见记录 track_laps）")

    runs = [r for r in records if r.get("type") in RUN_TYPES]




    annots = run_notes.load(RUN_NOTES_FILE)
    if annots:
        n_note = run_notes.apply(runs, annots)
        if n_note:
            say(f"   人工标注：{n_note} 次跑步命中（GPS 漂移 / 备注）")



    sb = season_bests(runs, pbs, annots=annots)
    sb_splits: dict[str, Any] = {}
    by_id = {r.get("id"): r for r in runs}
    for key, item in sb["items"].items():
        rid = item.get("id")
        if not rid or not item.get("valid"):
            continue
        rec = by_id.get(rid) or {}
        laps = rec.get("splits") or []
        if not laps:
            raw = fetch_splits(client, rid)
            laps = _lap_records(raw)
            if verbose and raw:
                say(f"   SB 分段 · {item.get('name')}")
        if laps:

            if item.get("front_km"):
                target_m = (item.get("km") or 0) * 1000
                kept, acc = [], 0.0
                for l in laps:
                    kept.append(l)
                    acc += (l.get("km") or 0) * 1000
                    if acc >= target_m:
                        break
                laps = kept
            sb_splits[key] = {"date": item.get("date"), "name": item.get("name"),
                              "km": item.get("km"), "pace": item.get("pace"),
                              "time": item.get("time"), "splits": laps,
                              "gps_drift_sec": item.get("gps_drift_sec"),
                              "pace_raw": item.get("pace_raw")}


    e_ref, m_ref, _ = _resolve_pace_ref(sb, pbs, e_pace_sec, m_pace_sec)
    ef_cache = RUNS_DIR / "_ef_splits"
    extra_splits = 0
    for run in runs:
        if not DETAIL_DAYS <= _age(run) < 56 or not _ef_candidate(run, e_ref, m_ref):
            continue
        aid = run.get("id")
        if not aid:
            continue
        path = ef_cache / f"{aid}.json"
        laps = archive_splits.get(aid) or _read_json(path)
        if not has_lap_records(laps):
            laps = _lap_records(fetch_splits(client, aid))
            if has_lap_records(laps):
                _write_json(path, laps)
                extra_splits += 1
        if has_lap_records(laps):
            run["splits_summary"] = _splits_summary(laps, run.get("km") or 0)
    if extra_splits:
        say(f"   有氧 EF：补抓 {extra_splits} 次候选跑课分段")

    result = compute(sleep, hrv, status, daily, acts, runs, records, today, lookback,
                   e_pace_sec=e_pace_sec, m_pace_sec=m_pace_sec,
                   sb=sb, sb_splits=sb_splits, pbs=pbs)
    result['activity_sync'] = f'{datetime.now():%Y-%m-%d %H:%M} 已取完活动列表；查询范围 {today - timedelta(days=SB_LOOKBACK)} 至 {today}'
    return result





def _resolve_pace_ref(season_bests: dict[str, Any], pbs: dict[str, str] | None,
                      e_pace_sec: int | None,
                      m_pace_sec: int | None) -> tuple[int | None, int | None, str]:






    if e_pace_sec and m_pace_sec:
        return e_pace_sec, m_pace_sec, "manual"

    half = (season_bests.get("items") or {}).get("half") or {}
    anchor = half.get("pace_sec") if half.get("valid") else None
    src = "est_from_sb"
    if not anchor:
        pb_t = parse_time_str((pbs or {}).get("half"))
        anchor = pb_t / 21.0975 if pb_t else None
        src = "est_from_pb"
    if not anchor:
        return e_pace_sec, m_pace_sec, "none"
    return (e_pace_sec or int(round(anchor * 1.22)),
            m_pace_sec or int(round(anchor * 1.10)), src)


def compute(sleep, hrv, status, daily, acts, runs, records, today, lookback,
            e_pace_sec: int | None = None,
            m_pace_sec: int | None = None,
            sb: dict[str, Any] | None = None,
            sb_splits: dict[str, Any] | None = None,
            pbs: dict[str, str] | None = None) -> dict[str, Any]:
    sb = sb or {"items": {}}
    sb_splits = sb_splits or {}
    e_pace_sec, m_pace_sec, pace_src = _resolve_pace_ref(sb, pbs, e_pace_sec, m_pace_sec)

    rhr_series = [d["rhr"] for d in daily if d["rhr"]]
    current = next((row for row in reversed(daily) if row["date"] == today.isoformat()), {})
    rhr_last = current.get("rhr")
    rhr_7 = mean(rhr_series[-7:])
    rhr_28 = mean(rhr_series)
    rhr_sigma = std(rhr_series)
    rhr = {
        "date": today.isoformat(),
        "last_night": rhr_last,
        "baseline_7d": rnd(rhr_7, 1),
        "baseline_28d": rnd(rhr_28, 1),
        "delta": rnd(rhr_last - rhr_28, 1) if rhr_last and rhr_28 else None,
        "delta_sigma": rnd((rhr_last - rhr_28) / rhr_sigma, 1)
        if rhr_last and rhr_28 and rhr_sigma else None,
        "source": "garmin",
    }


    def in_win(r, days) -> bool:
        a = r.get("age_days")
        return a is not None and a < days

    rec7 = [r for r in runs if in_win(r, 7)]
    rec14 = [r for r in runs if in_win(r, DETAIL_DAYS)]
    rec28 = [r for r in runs if in_win(r, lookback)]
    km7 = sum(r.get("km") or 0 for r in rec7)
    km28 = sum(r.get("km") or 0 for r in rec28)
    tl7 = sum(r.get("training_load") or 0 for r in rec7)
    tl28 = sum(r.get("training_load") or 0 for r in rec28)

    acwr_vol = round(km7 / (km28 / (lookback / 7)), 2) if km28 and lookback >= 7 else None
    acwr_load = round(tl7 / (tl28 / (lookback / 7)), 2) if tl28 and tl7 else None

    official_acwr = status.get("acwr")

    y_load = sum((r.get("training_load") or 0) for r in records if r.get("age_days") == 1)
    load = {
        "acwr": official_acwr if official_acwr is not None else (acwr_load or acwr_vol),
        "status": status.get("load_balance"),
        "acute_load_7d": rnd(tl7, 0) or None,
        "chronic_load_weekly": rnd(tl28 / (lookback / 7), 0) if tl28 else None,
        "yesterday_load": rnd(y_load, 0) or None,
        "source": "garmin" if official_acwr is not None else ("training_load" if acwr_load else "volume"),
        "acwr_volume": acwr_vol,
        "acwr_training_load": acwr_load,
    }
    volume = {
        "km_7d": rnd(km7, 1), "km_28d": rnd(km28, 1),
        "km_week_avg": rnd(km28 / (lookback / 7), 1) if km28 else None,
        "runs_7d": len(rec7), "runs_28d": len(rec28),
        "elev_7d": rnd(sum(r.get("elev_gain") or 0 for r in rec7), 0),
        "load_7d": rnd(tl7, 0) or None,
    }




    weekly: list[dict[str, Any]] = []
    for i in range(3, -1, -1):
        lo, hi = i * 7, i * 7 + 6
        pool = [r for r in rec28
                if lo <= (r.get("age_days") if r.get("age_days") is not None else 999) <= hi]
        d_to = today - timedelta(days=lo)
        d_from = today - timedelta(days=hi)
        weekly.append({
            "label": f"{d_from:%m-%d}~{d_to:%m-%d}",
            "from": d_from.isoformat(), "to": d_to.isoformat(),
            "km": rnd(sum(r.get("km") or 0 for r in pool), 1),
            "load": rnd(sum(r.get("training_load") or 0 for r in pool), 0) or None,
            "zone45_min": rnd(sum(r.get("zone45_min") or 0 for r in pool), 1) or None,
            "runs": len(pool),
        })
    for i in range(1, len(weekly)):
        prev_km = weekly[i - 1].get("km") or 0
        if prev_km:
            weekly[i]["km_wow_pct"] = round((weekly[i]["km"] - prev_km) / prev_km * 100, 1)
    weeks_up = 0
    for i in range(len(weekly) - 1, 0, -1):
        if (weekly[i].get("km") or 0) > (weekly[i - 1].get("km") or 0):
            weeks_up += 1
        else:
            break
    volume["weekly"] = weekly
    volume["weeks_up"] = weeks_up
    volume["km_4w"] = rnd(sum((w.get("km") or 0) for w in weekly), 1)






    mod7 = sum(d["moderate"] for d in daily[-7:])
    vig7 = sum(d["vigorous"] for d in daily[-7:])
    zone45 = sum(r.get("zone45_min") or 0 for r in rec7)

    zone45_g = sum(r.get("zone45_garmin") or 0 for r in rec7)
    moving7 = sum(r.get("moving_min") or 0 for r in rec7)
    zsrc = {"lthr": 0, "garmin": 0, "mixed": 0}
    for r in rec28:
        key = r.get("zone_source") or "garmin"
        zsrc[key] = zsrc.get(key, 0) + 1
    intensity = {
        "zone45_min_7d": rnd(zone45, 1) or None,
        "moving_min_7d": rnd(moving7, 0) or None,
        "high_pct": round(zone45 / moving7 * 100, 1) if moving7 else None,
        "easy_pct": round((moving7 - zone45) / moving7 * 100, 1) if moving7 else None,

        "zone45_garmin_min_7d": rnd(zone45_g, 1) or None,

        "zone_source": zsrc,

        "garmin_vigorous_min_7d": int(vig7),
        "garmin_moderate_min_7d": int(mod7),
        "garmin_high_ratio": round(vig7 / (mod7 + vig7), 2) if (mod7 + vig7) else None,
        "source": "hr_zone45(lthr)/moving_time",
    }




    def wavg(pool: list[dict], key: str) -> float | None:
        pairs = [(r[key], r.get("km") or 1) for r in pool if r.get(key) is not None]
        if not pairs:
            return None
        tw = sum(w for _, w in pairs)
        return round(sum(v * w for v, w in pairs) / tw, 1)

    dyn_cut = int(e_pace_sec) + 20 if e_pace_sec else None
    dyn_all = [r for r in rec28 if r.get("gct_ms") is not None or r.get("cadence") is not None]
    dyn_pool = [
        r for r in dyn_all
        if dyn_cut is None
        or r.get("pace_sec") is None
        or r["pace_sec"] <= dyn_cut
    ]
    dynamics = {
        "gct_ms": wavg(dyn_pool, "gct_ms"),
        "vert_osc_cm": wavg(dyn_pool, "osc_cm"),
        "vert_ratio_pct": wavg(dyn_pool, "ratio_pct"),
        "cadence_spm": wavg(dyn_pool, "cadence"),
        "stride_m": wavg(dyn_pool, "stride_m"),
        "samples": len(dyn_pool),
        "samples_all": len(dyn_all),
        "excluded_slow": len(dyn_all) - len(dyn_pool),
        "cutoff_pace": fmt_pace(dyn_cut),
        "e_pace": fmt_pace(e_pace_sec),
        "pace_ref_source": pace_src,
        "rule": (f"仅统计不慢于 E+20s（{fmt_pace(dyn_cut)}/km）的有效训练课"
                 if dyn_cut else "未设置 E 配速，未做慢跑剔除"),
    }





    rec14c = cluster_runs(rec14)
    main = None
    strong = [r for r in rec14c if (r.get("km") or 0) >= FRAG_KM and r.get("gct_ms") is not None]
    if strong:
        main = max(strong, key=lambda r: r.get("start") or r.get("date") or "")

    last_run_dyn: dict[str, Any] = {}
    if main:
        last_run_dyn = {
            "date": main.get("date"), "name": main.get("name"), "km": main.get("km"),
            "pace": main.get("pace"), "hr": main.get("hr_avg"),
            "gct_ms": main.get("gct_ms"), "cadence_spm": main.get("cadence"),
            "vert_osc_cm": main.get("osc_cm"), "ratio_pct": main.get("ratio_pct"),
            "stride_m": main.get("stride_m"),
            "hr_source": (main.get("sensor") or {}).get("hr_source"),

            "decay": split_decay(main.get("splits") or []),
        }


    def ef_of(items: list[dict]) -> tuple[float | None, int]:
        vals = []
        for r in items:
            sp = r.get("speed_mps")
            hr = r.get("hr_avg")
            if sp and hr and hr > 60:
                vals.append(sp * 60 / hr)
        return (round(mean(vals), 3), len(vals)) if vals else (None, 0)

    ef_recent, ef_recent_n = ef_of([r for r in runs if in_win(r, 28)])
    ef_prev, ef_prev_n = ef_of([r for r in runs if (r.get("age_days") or 999) >= 28
                     and (r.get("age_days") or 999) < 56])




    def aerobic_ok(r: dict) -> bool:
        return (_ef_candidate(r, e_pace_sec, m_pace_sec)
                and (r.get("splits_summary") or {}).get("continuous") is True)

    aer28 = [r for r in runs if in_win(r, 28) and aerobic_ok(r)]
    aer_prev = [r for r in runs
                if 28 <= (r.get("age_days") or 999) < 56 and aerobic_ok(r)]
    ef_aer, aer_n = ef_of(aer28)
    ef_aer_prev, aer_prev_n = ef_of(aer_prev)
    efficiency = {
        "ef_28d": ef_recent,
        "ef_prev_28d": ef_prev,
        "delta_pct": round((ef_recent - ef_prev) / ef_prev * 100, 1) if ef_recent and ef_prev else None,
        "definition": "原始速度(m/min) ÷ 平均心率",
        "speed_basis": "统一用原始速度；地形和天气差异会影响可比性",
        "samples_28d": ef_recent_n, "samples_prev": ef_prev_n,
        "ef_aerobic": {
            "ef_28d": ef_aer,
            "ef_prev_28d": ef_aer_prev,
            "delta_pct": round((ef_aer - ef_aer_prev) / ef_aer_prev * 100, 1)
            if ef_aer and ef_aer_prev else None,
            "samples_28d": aer_n,
            "samples_prev": aer_prev_n,
            "pace_avg": fmt_pace(mean([r["pace_sec"] for r in aer28 if r.get("pace_sec")])),
            "hr_avg": rnd(mean([r["hr_avg"] for r in aer28 if r.get("hr_avg")]), 0),
            "rule": "分段呈连续跑 · ≥25 min · 配速在 E–M 参考带",
        },
    }

    return {
        "date": today.isoformat(),
        "sleep": {k: v for k, v in sleep.items() if not k.startswith("_")},
        "hrv": hrv,
        "rhr": rhr,
        "status": {k: v for k, v in status.items() if k != "readiness"},
        "readiness": status.get("readiness"),
        "battery_wake": current.get("battery_wake"),
        "load": load,
        "volume": volume,
        "intensity": intensity,
        "dynamics": dynamics,
        "last_run_dynamics": last_run_dyn,
        "efficiency": efficiency,

        "season_bests": sb,

        "_sb_splits": sb_splits,
        "pace_ref": {"E": fmt_pace(e_pace_sec), "M": fmt_pace(m_pace_sec),
                     "source": pace_src},

        "recent_runs": sorted(rec14c, key=lambda r: r.get("start") or "", reverse=True),


        "_runs_raw_14d": sorted(rec14, key=lambda r: r.get("start") or "", reverse=True),


        "_strength_acts_28d": [
            {"id": r.get("id"), "date": r["date"], "start": r.get("start"),
             "name": r.get("name"), "duration_min": r.get("duration_min")}
            for r in sorted(records, key=lambda x: x.get("start") or "", reverse=True)
            if "strength" in (r.get("type") or "") and in_win(r, 28)
        ],



        "other_activities_14d": [
            {"id": r.get("id"), "date": r["date"], "name": r.get("name"),
             "type_cn": r["type_cn"], "duration_min": r["duration_min"],
             "load": r["training_load"], "calories": r["calories"], "hr_avg": r["hr_avg"]}
            for r in sorted(records, key=lambda x: x.get("start") or "", reverse=True)
            if r.get("type") not in RUN_TYPES and in_win(r, DETAIL_DAYS)
        ],

        "runs_28d_brief": [
            {"date": r["date"], "name": r.get("name"), "km": r["km"], "pace": r["pace"],
             "hr": r["hr_avg"], "load": r["training_load"],
             "zone45_min": r.get("zone45_min"), "te": r["aerobic_te"]}
            for r in sorted(rec28, key=lambda r: r.get("start") or "", reverse=True)
            if not in_win(r, DETAIL_DAYS)
        ],
    }
