from __future__ import annotations

import json
import os
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from .client import GarminClient
from .config import (DETAIL_DIR, GEAR_FILE, GEAR_META_FILE, OTHERS_DIR, PROFILE_FILE,
                     STRENGTH_DIR)
from . import gear_meta
from . import profile as profile_store
from .metrics import LTHR_ZONES, fmt_pace, mean, num, rnd, zone_idx








def _atomic_write(path: Path, obj: Any) -> None:






    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(obj, ensure_ascii=False, indent=1, default=str)
    tmp = path.with_suffix(path.suffix + ".tmp")
    for attempt in range(4):
        try:
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, path)
            return
        except OSError:
            if attempt == 3:
                try:
                    path.write_text(text, encoding="utf-8")
                except OSError:
                    pass
                return
            time.sleep(0.4 * (attempt + 1))


def _read(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _fresh(path: Path, hours: float) -> bool:
    try:
        age_h = (datetime.now().timestamp() - path.stat().st_mtime) / 3600
        return age_h < hours
    except OSError:
        return False


def _sec_to_hms(sec: float | None) -> str | None:
    if not sec:
        return None
    s = int(round(sec))
    h, rem = divmod(s, 3600)
    return f"{h}:{rem // 60:02d}:{rem % 60:02d}" if h else f"{rem // 60}:{rem % 60:02d}"





def _lt_speed_mps(raw: Any) -> float | None:







    v = num(raw)
    if not v:
        return None
    for cand in (v, v * 10, v / 10, v * 3.6, v / 3.6):
        if 2.4 <= cand <= 6.5:
            return cand
    return None


def profile_facts(client: GarminClient, verbose: bool = True) -> dict[str, Any]:

    raw = client.get("/userprofile-service/userprofile/user-settings") or {}
    ud = raw.get("userData") or {}
    lthr = num(ud.get("lactateThresholdHeartRate"))
    speed = _lt_speed_mps(ud.get("lactateThresholdSpeed"))

    lt_date = None
    try:
        lt = client.get("/biometric-service/biometric/latestLactateThreshold") or []
        for x in lt:
            if x.get("calendarDate"):
                lt_date = str(x["calendarDate"])[:10]
                lthr = lthr or num(x.get("hearRate") or x.get("heartRate"))
    except Exception:
        pass

    facts = {
        "pk": raw.get("id") or ud.get("userProfilePk"),
        "lthr": int(lthr) if lthr else None,
        "lt_pace_sec": int(round(1000 / speed)) if speed else None,
        "lt_pace": fmt_pace(1000 / speed) if speed else None,
        "lt_date": lt_date,
        "lt_auto": bool(ud.get("thresholdHeartRateAutoDetected")),


        "moderate_zone": num(ud.get("moderateIntensityMinutesHrZone")),
        "vigorous_zone": num(ud.get("vigorousIntensityMinutesHrZone")),
        "weight_kg": rnd((num(ud.get("weight")) or 0) / 1000, 1) or None,
        "height_cm": rnd(num(ud.get("height")), 0) or None,
        "birth_date": ud.get("birthDate"),
    }
    if verbose:
        print(f"   阈值 LTHR {facts['lthr']} bpm · {facts['lt_pace']}/km"
              f"（{'自动检测' if facts['lt_auto'] else '手动设置'}{('，' + lt_date) if lt_date else ''}）")
    return facts





PR_TYPE: dict[int, tuple[str, float | None]] = {
    1: ("1000m", 1.0),
    2: ("1mile", 1.609344),
    3: ("5000m", 5.0),
    4: ("10000m", 10.0),
    5: ("half", 21.0975),
    6: ("full", 42.195),
    7: ("ultra", None),
}

PR_TO_PROFILE = {"5000m": "5000", "10000m": "10000", "half": "half", "full": "full"}


def _parse_hms(s: str | None) -> int | None:
    if not s:
        return None
    parts = str(s).strip().split(":")
    try:
        nums = [int(float(x)) for x in parts]
    except (TypeError, ValueError):
        return None
    if len(nums) == 3:
        return nums[0] * 3600 + nums[1] * 60 + nums[2]
    if len(nums) == 2:
        return nums[0] * 60 + nums[1]
    return nums[0] if nums else None


def personal_records(client: GarminClient, dn: str, pbs: dict[str, str] | None = None,
                     verbose: bool = True) -> dict[str, Any]:




    raw = client.get(f"/personalrecord-service/personalrecord/prs/{dn}") or []
    items: dict[str, Any] = {}
    for p in raw if isinstance(raw, list) else []:
        t = p.get("typeId")
        if t not in PR_TYPE or (p.get("activityType") not in (None, "running")):
            continue
        key, dist = PR_TYPE[t]
        sec = num(p.get("value"))
        if not sec:
            continue
        pace = (sec / dist) if dist else None
        cand = {
            "time": _sec_to_hms(sec),
            "sec": rnd(sec, 1),
            "pace": fmt_pace(pace),
            "date": str(p.get("prStartTimeGmtFormatted")
                        or p.get("activityStartDateTimeInGMTFormatted") or "")[:10] or None,
            "name": p.get("activityName"),
            "activity_id": p.get("activityId"),
        }

        if key not in items or (cand["sec"] or 1e9) < (items[key]["sec"] or 1e9):
            items[key] = cand


    mile = items.get("1mile")
    if mile and mile.get("sec"):
        est = mile["sec"] * (1500 / 1609.344) ** 1.06
        items["1500m"] = {"time": _sec_to_hms(est), "sec": rnd(est, 1),
                          "pace": fmt_pace(est / 1.5), "date": mile.get("date"),
                          "name": f"由 1 mile {mile['time']} 反推", "est": True}


    diffs: dict[str, Any] = {}
    for gk, pk in PR_TO_PROFILE.items():
        g = items.get(gk)
        if not g:
            continue
        mine = _parse_hms((pbs or {}).get(pk))
        if mine is None:
            diffs[gk] = {"garmin": g["time"], "profile": None, "state": "未填"}
            continue
        d = round((g["sec"] or 0) - mine, 1)
        diffs[gk] = {
            "garmin": g["time"], "profile": (pbs or {}).get(pk), "diff_sec": d,
            "state": "一致" if abs(d) <= 5 else ("Garmin 更快" if d < 0 else "档案更快"),
        }

    if verbose:
        bits = [f"{k} {v['time']}" for k, v in items.items() if not v.get("est")]
        print(f"   PB：{'｜'.join(bits) or '无数据'}")
    return {"items": items, "vs_profile": diffs}






STRENGTH_CN = {
    "SQUAT": "深蹲", "GOBLET_SQUAT": "高脚杯深蹲", "BULGARIAN_SPLIT_SQUAT": "保加利亚分腿蹲",
    "DEADLIFT": "硬拉", "ROMANIAN_DEADLIFT": "罗马尼亚硬拉", "SINGLE_LEG_DEADLIFT": "单腿硬拉",
    "CALF_RAISE": "提踵", "SEATED_CALF_RAISE": "坐姿提踵",
    "LUNGE": "箭步蹲", "WALKING_LUNGE": "行走箭步蹲", "STEP_UP": "登台阶",
    "LEG_CURL": "腿弯举", "LEG_EXTENSION": "腿屈伸", "LEG_PRESS": "腿举",
    "HIP_RAISE": "臀桥/髋伸", "GLUTE_BRIDGE": "臀桥", "HIP_THRUST": "臀推",
    "HIP_ABDUCTION": "髋外展", "CLAM": "蚌式",
    "PLANK": "平板支撑", "SIDE_PLANK": "侧平板", "CORE": "核心",
    "PULL_UP": "引体向上", "CHIN_UP": "反手引体", "LAT_PULLDOWN": "高位下拉",
    "ROW": "划船", "BENT_OVER_ROW": "俯身划船",
    "BENCH_PRESS": "卧推", "PUSH_UP": "俯卧撑", "BENCH_DIP": "凳上臂屈伸",
    "SHOULDER_PRESS": "推举", "LATERAL_RAISE": "侧平举", "FRONT_RAISE": "前平举",
    "BICEP_CURL": "弯举", "TRICEPS_EXTENSION": "臂屈伸",
    "BACK_EXTENSION": "背伸", "HYPEREXTENSION": "山羊挺身",
    "BOX_JUMP": "箱跳", "JUMP_ROPE": "跳绳", "BURPEE": "波比",
    "SIT_UP": "仰卧起坐", "V_UP": "V 字起身", "CRUNCH": "卷腹",
    "BICYCLE_CRUNCH": "单车式卷腹", "LEG_RAISE": "举腿",
    "HANGING_LEG_RAISE": "悬垂举腿", "MOUNTAIN_CLIMBER": "登山跑",
    "RUSSIAN_TWIST": "俄罗斯转体", "DEADBUG": "死虫式", "BIRD_DOG": "鸟狗式",
    "WALL_SIT": "靠墙静蹲", "HIP_STABILITY": "髋稳定", "WARM_UP": "热身",
    "COOLDOWN": "放松", "STRETCH": "拉伸", "DIP": "双杠臂屈伸",
    "TOTAL_BODY": "全身", "UNKNOWN": "未识别动作",
}



ISO_HOLD = {"PLANK", "SIDE_PLANK", "CORE", "WALL_SIT", "HANG", "FARMER_CARRY",
            "TOTAL_BODY"}








_DEFAULT_RETRY_DAYS = 3
_retry_cache: tuple[float, int] | None = None


def retry_days() -> int:

    global _retry_cache
    try:
        mtime = PROFILE_FILE.stat().st_mtime
    except OSError:
        return _DEFAULT_RETRY_DAYS
    if _retry_cache and _retry_cache[0] == mtime:
        return _retry_cache[1]
    try:
        n = int(profile_store.load(PROFILE_FILE)["settings"]["strength_sets_retry_days"])
    except (KeyError, TypeError, ValueError):
        n = _DEFAULT_RETRY_DAYS
    _retry_cache = (mtime, n)
    return n


def _known_sets(rec: dict[str, Any]) -> int:

    return sum(1 for s in (rec.get("sets") or [])
               if (s.get("cat") or "UNKNOWN") != "UNKNOWN")


def _cache_usable(rec: dict[str, Any]) -> bool:







    days = retry_days()
    if days <= 0:
        return True
    try:
        d = date.fromisoformat(str(rec.get("date") or "")[:10])
    except ValueError:
        return True
    if (date.today() - d).days > days:
        return True
    ts = rec.get("fetched_at")
    if not ts:
        return False
    try:
        when = datetime.fromisoformat(str(ts))
    except (TypeError, ValueError):
        return False
    return datetime.now() - when < timedelta(days=1)


def _one_strength(client: GarminClient, act: dict[str, Any]) -> dict[str, Any] | None:

    aid = act.get("id")
    if not aid:
        return None
    path = STRENGTH_DIR / f"{aid}.json"
    cached = _read(path)
    if cached is not None and _cache_usable(cached):
        return cached
    try:
        raw = client.get(f"/activity-service/activity/{aid}/exerciseSets") or {}
    except Exception:
        return None
    sets = []
    for st in raw.get("exerciseSets") or []:
        if (st.get("setType") or "ACTIVE").upper() != "ACTIVE":
            continue
        ex = st.get("exercises") or []
        if not ex:
            continue

        best = max(ex, key=lambda x: num(x.get("probability")) or 0)
        cat = best.get("category") or best.get("name") or "UNKNOWN"
        sets.append({
            "cat": cat,
            "name": best.get("name") if best.get("name") != cat else None,
            "reps": int(num(st.get("repetitionCount")) or 0),
            "kg": rnd(num(st.get("weight")), 1),
            "sec": rnd(num(st.get("duration")), 0),
        })
    rec = {
        "id": aid,
        "date": act.get("date"),
        "start": act.get("start"),
        "title": act.get("name"),
        "duration_min": act.get("duration_min"),
        "sets": sets,
        "total_sets": len(sets),
        "total_reps": sum(s["reps"] for s in sets),

        "fetched_at": datetime.now().isoformat(timespec="seconds"),
    }
    _atomic_write(path, rec)
    return rec


def _set_brief(sets: list[dict[str, Any]]) -> str:





    agg: dict[str, dict[str, int]] = {}
    for s in sets:
        a = agg.setdefault(s["cat"], {"n": 0, "reps": 0, "sec": 0})
        a["n"] += 1
        a["reps"] += s.get("reps") or 0
        a["sec"] += s.get("sec") or 0
    bits = []
    for cat, a in sorted(agg.items(),
                         key=lambda kv: (kv[0] == "UNKNOWN", -kv[1]["n"])):
        cn = STRENGTH_CN.get(cat, cat)
        if cat in ISO_HOLD and a["sec"]:
            bits.append(f"{cn} {a['n']}组/{int(round(a['sec']))}s")
        elif a["reps"]:
            bits.append(f"{cn} {a['n']}组×{max(1, round(a['reps'] / a['n']))}")
        else:
            bits.append(f"{cn} {a['n']}组")
    return "；".join(bits)


def strength(client: GarminClient, acts: list[dict[str, Any]], days: int = 28,
             verbose: bool = True) -> dict[str, Any]:

    recs = [r for r in (_one_strength(client, a) for a in acts) if r]
    agg: dict[str, dict[str, Any]] = {}
    for r in recs:
        seen: set[str] = set()
        for s in r["sets"]:
            cat = s["cat"]
            a = agg.setdefault(cat, {"sets": 0, "reps": 0, "sec": 0, "max_kg": 0.0,
                                     "sessions": 0})
            a["sets"] += 1
            a["reps"] += s["reps"]
            a["sec"] += s["sec"] or 0
            a["max_kg"] = max(a["max_kg"], s["kg"] or 0)
            if cat not in seen:
                a["sessions"] += 1
                seen.add(cat)
    for a in agg.values():
        a["max_kg"] = round(a["max_kg"], 1) or None
        a["sec"] = int(round(a["sec"]))
    order = sorted(agg.items(), key=lambda kv: (-kv[1]["sets"], kv[0]))
    if verbose:
        print(f"   力量 {len(recs)} 堂 / {sum(r['total_sets'] for r in recs)} 组"
              f"（{sum(r['total_reps'] for r in recs)} 次）")
    return {
        "days": days,
        "sessions": len(recs),
        "total_sets": sum(r["total_sets"] for r in recs),
        "total_reps": sum(r["total_reps"] for r in recs),
        "by_category": {k: v for k, v in order},
        "recent": sorted(
            [{"date": r["date"], "title": r["title"], "duration_min": r["duration_min"],
              "sets": r["total_sets"], "reps": r["total_reps"]} for r in recs],
            key=lambda x: x.get("date") or "", reverse=True)[:6],

        "detail": sorted(
            [{"id": r["id"], "date": r["date"], "title": r["title"],
              "duration_min": r["duration_min"], "sets": r["total_sets"],
              "reps": r["total_reps"], "brief": _set_brief(r["sets"])} for r in recs],
            key=lambda x: (x.get("date") or "", x.get("id") or ""), reverse=True),
    }


def strength_line(st: dict[str, Any], limit: int = 5, unknown: bool = True) -> str:






    if not st or not st.get("sessions"):
        return "近 28 天无力量训练记录"
    bits: list[str] = []
    n_unknown = 0
    for cat, a in st["by_category"].items():
        if cat == "UNKNOWN":
            n_unknown = a["sets"]
            continue
        if len(bits) >= limit:
            break
        cn = STRENGTH_CN.get(cat, cat)
        if cat in ISO_HOLD and a.get("sec"):
            bits.append(f"{cn} {a['sets']}组/{a['sec']}s")
        elif a.get("reps"):
            per = max(1, round(a["reps"] / a["sets"]))
            kg = f"@{a['max_kg']:g}kg" if a.get("max_kg") else ""
            bits.append(f"{cn} {a['sets']}组×{per}{kg}")
        else:
            bits.append(f"{cn} {a['sets']}组")
    if unknown and n_unknown:
        bits.append(f"未识别 {n_unknown}组")
    return (f"近 {st['days']} 天 {st['sessions']} 堂 / {st['total_sets']} 组："
            + "；".join(bits))





def gear(client: GarminClient, pk: Any, hours: float = 24,
         verbose: bool = True) -> dict[str, Any]:




    meta = gear_meta.load(GEAR_META_FILE)
    cached = _read(GEAR_FILE) if _fresh(GEAR_FILE, hours) else None
    if cached:
        cached["items"] = gear_meta.annotate(cached.get("items") or [], meta)
        if verbose:
            print(f"   装备：复用缓存（{len(cached.get('items') or [])} 双在役）")
        return cached
    try:
        gears = client.get("/gear-service/gear/filterGear", {"userProfilePk": pk}) or []
    except Exception:
        return {}
    items = []
    for g in gears if isinstance(gears, list) else []:
        status = g.get("gearStatusName")
        if status != "active":
            continue
        uuid = g.get("uuid")
        km = acts = None
        if uuid:
            try:
                st = client.get(f"/gear-service/gear/stats/{uuid}") or {}
                km = rnd((num(st.get("totalDistance")) or 0) / 1000, 1)
                acts = num(st.get("totalActivities"))
            except Exception:
                pass
        limit = rnd((num(g.get("maximumMeters")) or 0) / 1000, 0) or None
        items.append({
            "name": g.get("displayName"),
            "model": g.get("customMakeModel") or g.get("gearModelName"),
            "km": km,
            "activities": acts,
            "limit_km": limit,
            "used_pct": rnd(km / limit * 100, 0) if (km is not None and limit) else None,
            "since": str(g.get("dateBegin") or "")[:10] or None,
        })
    items.sort(key=lambda x: (-(x["km"] or 0), x["name"] or ""))
    items = gear_meta.annotate(items, meta)
    payload = {
        "updated": datetime.now().isoformat(timespec="seconds"),
        "note": "在役鞋款；used_pct 超过 80% 就不该再建议用来上强度",
        "count": len(items),
        "items": items,
    }
    _atomic_write(GEAR_FILE, payload)
    if verbose:
        print(f"   装备：{len(items)} 双在役（已刷新里程）")
    return payload





def _hr_values(raw: dict[str, Any]) -> list[list[float]]:

    for key in ("heartRateValues", "heartRateValuesArray"):
        v = raw.get(key)
        if isinstance(v, list) and v and isinstance(v[0], list):
            return [[num(x[0]) or 0, num(x[1])] for x in v if isinstance(x, list) and len(x) >= 2]
    return []


def daily_hr(client: GarminClient, dn: str, d: date, recent: bool = False,
             verbose: bool = False) -> dict[str, Any]:

    path = OTHERS_DIR / f"{d.isoformat()}.json"
    row = _read(path) or {}
    if row.get("heart_rate") and not recent:
        return row["heart_rate"]
    try:
        raw = client.get(f"/wellness-service/wellness/dailyHeartRate/{dn}",
                         {"date": d.isoformat()}) or {}
    except Exception:
        return {}
    vals = _hr_values(raw)
    hr = {
        "max": num(raw.get("maxHeartRate")),
        "min": num(raw.get("minHeartRate")),
        "resting": num(raw.get("restingHeartRate")),
        "n": len(vals),
        "values": vals,
    }
    if hr["max"] or vals:


        base = _read(path)
        if base is None and path.is_file():
            return hr
        base = base or {}
        base["date"] = base.get("date") or d.isoformat()
        base["heart_rate"] = hr
        _atomic_write(path, base)
    return hr


def _hr_at(values: list[list[float]], ts_ms: float, tol_s: float = 120
           ) -> tuple[float, float, float] | None:





    best = None
    for t, v in values:
        if not v:
            continue
        dt = (t - ts_ms) / 1000.0
        if abs(dt) <= tol_s and (best is None or abs(dt) < abs(best[2])):
            best = (t, v, dt)
    return best


def hrr(client: GarminClient, dn: str, run: dict[str, Any], day: date,
        verbose: bool = True) -> dict[str, Any]:





    if not run or not run.get("start"):
        return {}
    try:
        start = datetime.strptime(run["start"][:19], "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return {}
    end = start + timedelta(minutes=float(run.get("duration_min") or 0))
    hr = daily_hr(client, dn, end.date(), recent=(end.date() >= day - timedelta(days=1)))
    vals = hr.get("values") or []
    if not vals:
        return {"note": "该日无全天心率序列"}

    end_ms = end.timestamp() * 1000
    at_end = _hr_at(vals, end_ms, tol_s=90)
    peak = run.get("hr_max")
    if not peak and not at_end:
        return {}


    base = (at_end[1] if at_end else None) or peak
    out: dict[str, Any] = {"peak_hr": peak, "end_hr": at_end[1] if at_end else None,
                           "base_hr": base}


    after = sorted(
        ((t, v, (t - end_ms) / 1000.0) for t, v in vals
         if v and (t - end_ms) / 1000.0 >= 45),
        key=lambda x: x[2])
    if after:
        _t, v, dt = after[0]
        out.update({"drop": round(base - v, 0), "window_s": int(round(dt)), "after_hr": v})
    if verbose and out.get("drop") is not None:
        print(f"   心率恢复：运动峰值 {peak} → {out['window_s']} s 后 {out['after_hr']}"
              f"（−{out['drop']:g} bpm）")
    return out









def run_details(client: GarminClient, run: dict[str, Any], lthr: float | None,
                verbose: bool = True) -> dict[str, Any]:





    aid = run.get("id")
    if not aid:
        return {}
    path = DETAIL_DIR / f"{aid}.json"
    cached = _read(path)
    if cached is not None:
        return cached
    try:
        raw = client.get(f"/activity-service/activity/{aid}/details",
                         {"maxChartSize": 2000, "maxPolylineSize": 2000}) or {}
    except Exception:
        return {}
    desc = {m.get("key"): m.get("metricsIndex") for m in (raw.get("metricDescriptors") or [])}
    rows = raw.get("activityDetailMetrics") or []
    if not rows or "directHeartRate" not in desc:
        return {}

    def col(key: str) -> int | None:
        return desc.get(key)

    i_hr, i_spd, i_gap = col("directHeartRate"), col("directSpeed"), col("directGradeAdjustedSpeed")
    i_cad, i_gct, i_dist, i_t = (col("directRunCadence"), col("directGroundContactTime"),
                                 col("sumDistance"), col("directTimestamp"))

    samples: list[dict[str, Any]] = []
    zone_sec = [0.0] * 5
    prev_t = prev_hr = None
    for r in rows:
        m = r.get("metrics") or []
        if i_t is None or len(m) <= i_t:
            continue
        t = num(m[i_t])
        hr = num(m[i_hr]) if i_hr is not None and len(m) > i_hr else None
        if t and prev_t and hr and prev_hr:
            dt = (t - prev_t) / 1000.0
            if 0 < dt <= 10:
                zi = zone_idx(prev_hr, lthr)
                if zi >= 0:
                    zone_sec[zi] += dt
        if t:
            prev_t, prev_hr = t, hr
        samples.append({
            "t": t,
            "hr": hr if hr is not None else None,
            "spd": num(m[i_spd]) if i_spd is not None and len(m) > i_spd else None,
            "gap": num(m[i_gap]) if i_gap is not None and len(m) > i_gap else None,


            "cad": (num(m[i_cad]) * 2) if i_cad is not None and len(m) > i_cad
                   and num(m[i_cad]) else None,
            "gct": num(m[i_gct]) if i_gct is not None and len(m) > i_gct else None,
            "dist": num(m[i_dist]) if i_dist is not None and len(m) > i_dist else None,
        })


    buckets: dict[int, list[dict[str, Any]]] = {}
    for s in samples:
        if s["dist"] is None:
            continue
        buckets.setdefault(int(s["dist"] // 400), []).append(s)
    splits = []
    for k in sorted(buckets):
        g = [x for x in buckets[k] if x.get("spd")]
        if len(g) < 5:
            continue
        spd = mean([x["spd"] for x in g])
        splits.append({
            "km_mark": round((k + 1) * 0.4, 1),
            "pace": fmt_pace(1000 / spd) if spd else None,
            "hr": rnd(mean([x["hr"] for x in g if x.get("hr")]), 0),
            "cad": rnd(mean([x["cad"] for x in g if x.get("cad")]), 0),
            "gct": rnd(mean([x["gct"] for x in g if x.get("gct")]), 1),
        })


    decoupling = None
    half = len(samples) // 2
    def _eff(part: list[dict[str, Any]]) -> float | None:
        spd = [x["spd"] for x in part if x.get("spd")]
        hrs = [x["hr"] for x in part if x.get("hr")]
        if not spd or not hrs:
            return None
        return mean(spd) / mean(hrs)
    a, b = _eff(samples[:half]), _eff(samples[half:])
    if a and b:
        decoupling = rnd((a - b) / a * 100, 1)

    total = sum(zone_sec)
    payload = {
        "id": aid,
        "date": run.get("date"),
        "name": run.get("name"),


        "km": run.get("km"),
        "n": len(samples),
        "zone_min_lthr": {LTHR_ZONES[i][1]: round(v / 60, 1) for i, v in enumerate(zone_sec)},
        "zone_total_min": round(total / 60, 1),
        "z45_min_lthr": round((zone_sec[3] + zone_sec[4]) / 60, 1),


        "garmin_zone45_min": run.get("zone45_min"),
        "decoupling_pct": decoupling,
        "lthr_used": lthr,
        "splits_400m": splits,
        "series": [
            {k: (round(v, 2) if isinstance(v, float) else v) for k, v in s.items()}
            for s in samples[::15]
        ],
    }
    _atomic_write(path, payload)
    if verbose:
        print(f"   逐秒：{len(samples)} 点 → Z4+Z5 {payload['z45_min_lthr']} min"
              f"（阈值口径），解耦 {decoupling}%")
    return payload





def collect(client: GarminClient, dn: str, today: date,
            strength_acts: list[dict[str, Any]] | None = None,
            main_run: dict[str, Any] | None = None,
            hrr_run: dict[str, Any] | None = None,
            pbs: dict[str, str] | None = None,
            days: int = 28, verbose: bool = True) -> dict[str, Any]:

    out: dict[str, Any] = {}
    if verbose:
        print("⑤ 补充数据（阈值 / PB / 力量 / 装备 / 心率恢复 / 逐秒）")

    try:
        out["facts"] = profile_facts(client, verbose=verbose)
    except Exception as e:
        out["facts"] = {}
        print(f"   ⚠️ 阈值读取失败：{type(e).__name__}")

    try:
        out["personal_records"] = personal_records(client, dn, pbs, verbose=verbose)
    except Exception as e:
        out["personal_records"] = {}
        print(f"   ⚠️ PB 读取失败：{type(e).__name__}")

    try:
        out["strength"] = strength(client, strength_acts or [], days, verbose=verbose)
    except Exception as e:
        out["strength"] = {}
        print(f"   ⚠️ 力量组次失败：{type(e).__name__}")

    try:
        pk = (out.get("facts") or {}).get("pk")
        out["gear"] = gear(client, pk, verbose=verbose) if pk else {}
    except Exception as e:
        out["gear"] = {}
        print(f"   ⚠️ 装备失败：{type(e).__name__}")

    lthr = (out.get("facts") or {}).get("lthr")
    try:
        out["hrr"] = hrr(client, dn, hrr_run or main_run or {}, today, verbose=verbose)
    except Exception as e:
        out["hrr"] = {}
        print(f"   ⚠️ 心率恢复失败：{type(e).__name__}")

    try:
        out["run_details"] = (run_details(client, main_run, lthr, verbose=verbose)
                              if main_run else {})
    except Exception as e:
        out["run_details"] = {}
        print(f"   ⚠️ 逐秒明细失败：{type(e).__name__}")

    return out
