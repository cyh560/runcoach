from __future__ import annotations

import hashlib
import json
import os
from datetime import date, datetime
from pathlib import Path
from typing import Any

from .config import RUN_NOTES_FILE, RUNS_DIR
from . import metrics as gm
from . import run_notes

RUNS_DIR = RUNS_DIR


VOLATILE = ("age_days",)



_FP_SKIP = ("name", "splits", "splits_summary") + tuple(run_notes.ANNOT_KEYS)


def _as_date(s: Any) -> date | None:
    try:
        return date.fromisoformat(str(s)[:10])
    except (TypeError, ValueError):
        return None


def _core_fp(rec: dict[str, Any]) -> str:
    core = {k: v for k, v in rec.items()
            if k not in _FP_SKIP and k not in VOLATILE}
    blob = json.dumps(core, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()


def _atomic_write(path: Path, obj: Any) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1, default=str),
                   encoding="utf-8")
    os.replace(tmp, path)


def _slim(rec: dict[str, Any]) -> dict[str, Any]:

    return {k: v for k, v in rec.items() if k not in VOLATILE}


def merge_runs(out_dir: Path, m: dict[str, Any] | None = None,
               src: Path | None = None) -> Path | None:






    if m is not None and m.get("recent_runs"):
        runs = list(m["recent_runs"])
    else:
        src = Path(src or RUNS_DIR)
        if not src.is_dir():
            return None
        recs = []
        for p in sorted(src.glob("*.json")):
            if p.name.startswith("_"):
                continue
            try:
                recs.append(json.loads(p.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue
        if not recs:
            return None
        newest = max((_as_date(r.get("date")) for r in recs), default=None)
        if newest is None:
            return None
        win = [r for r in recs
               if (newest - _as_date(r.get("date"))).days < gm.DETAIL_DAYS]


        run_notes.apply(win, run_notes.load(RUN_NOTES_FILE))
        runs = gm.cluster_runs(win)


    uniq: dict[Any, dict] = {}
    for r in runs:
        key = r.get("merged_from") and tuple(r["merged_from"]) or r.get("id")
        uniq[key] = r
    runs = list(uniq.values())


    run_notes.apply(runs, run_notes.load(RUN_NOTES_FILE))
    runs.sort(key=lambda r: r.get("start") or "", reverse=True)
    merged = {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "window_days": gm.DETAIL_DAYS,
        "note": "近 14 天全部跑步的原始记录（含 ≥2km 课的分段）；<2km 的热身/冷身无分段",
        "count": len(runs),
        "total_km": round(sum((r.get("km") or 0) for r in runs), 2),
        "runs": runs,
    }
    out = out_dir / "runs_merged.json"
    out.write_text(json.dumps(merged, ensure_ascii=False, indent=1, default=str),
                   encoding="utf-8")
    save_runs_slim(out_dir, merged)
    return out






SLIM_RUN_KEYS = (
    "date", "start", "name", "type", "type_cn", "location", "gear_name",
    "km", "duration_min", "moving_min", "pace", "pace_sec", "gap_pace", "gap_speed",
    "hr_avg", "hr_max", "hr_zone_min", "zone45_min", "zone_source",
    "training_load", "aerobic_te", "anaerobic_te", "te_label",
    "cadence", "cadence_max", "gct_ms", "gct_balance_pct", "osc_cm", "ratio_pct",
    "stride_m", "elev_gain", "elev_loss", "power", "sensor",

    "note", "gps_drift_sec", "data_quality", "pace_adj", "best_marks",

    "track_laps",
    "splits_summary", "merged_from", "segments",
)
SLIM_LAP_KEYS = ("idx", "km", "sec", "pace", "hr_avg", "cadence", "gct_ms")


def save_runs_slim(out_dir: Path, merged: dict[str, Any]) -> Path | None:





    runs = merged.get("runs") or []
    if not runs:
        return None
    slim = []
    for r in runs:
        item = {k: r.get(k) for k in SLIM_RUN_KEYS if k in r}
        item["splits"] = [{k: lap.get(k) for k in SLIM_LAP_KEYS if k in lap}
                          for lap in (r.get("splits") or [])]
        slim.append(item)
    payload = {
        "generated": merged.get("generated"),
        "window_days": merged.get("window_days"),
        "note": ("深度复盘版：只保留跑步本身（不含卡路里 / 步数 / 饮水 / 机身温度 / "
                 "Garmin 强度分钟 / 电量差），分段只留时间·配速·心率·步频·触地。"
                 "全量见 runs_merged.json。"),
        "count": len(slim),
        "total_km": round(sum((r.get("km") or 0) for r in slim), 2),
        "runs": slim,
    }
    out = out_dir / "runs_slim.json"
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1, default=str),
                   encoding="utf-8")
    return out


def save_runs(out_dir: Path, m: dict[str, Any]) -> None:

    runs = m.get("_runs_raw_14d") or m.get("recent_runs") or []
    if not runs:
        return
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    stat = {"new": 0, "renamed": 0, "enriched": 0, "changed": 0, "same": 0}

    for r in runs:
        rid = r.get("id")

        if not rid or str(rid).startswith("merge-"):
            continue
        new = _slim(r)
        path = RUNS_DIR / f"{rid}.json"
        old = None
        if path.is_file():
            try:
                old = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                old = None
        if old is None:
            _atomic_write(path, new)
            stat["new"] += 1
            continue

        if _core_fp(old) == _core_fp(new):
            had_volatile = any(k in old for k in VOLATILE)
            old = _slim(old)
            renamed = (old.get("name") or "") != (new.get("name") or "")
            if renamed:
                old["name"] = new.get("name")
                stat["renamed"] += 1
            enriched = not gm.has_lap_records(old.get("splits")) and \
                gm.has_lap_records(new.get("splits"))
            if enriched:
                old["splits"] = new.get("splits")
                old["splits_summary"] = new.get("splits_summary")
                stat["enriched"] += 1


            annot = False
            for k in run_notes.ANNOT_KEYS:
                if k in new:
                    if old.get(k) != new.get(k):
                        old[k] = new.get(k)
                        annot = True
                elif k in old:
                    old.pop(k)
                    annot = True
            if renamed or enriched or had_volatile or annot:
                _atomic_write(path, old)
                if not renamed and not enriched:
                    stat["same"] += 1
            else:
                stat["same"] += 1
            continue


        if gm.has_lap_records(old.get("splits")) and \
                not gm.has_lap_records(new.get("splits")):
            old.update({k: v for k, v in new.items()
                        if k not in ("splits", "splits_summary")})
            _atomic_write(path, _slim(old))
        else:
            _atomic_write(path, new)
        stat["changed"] += 1

    _write_runs_index(m, stat)
    out = merge_runs(out_dir, m)
    if out:
        slim = out_dir / "runs_slim.json"
        print(f"📦 合并明细：{out.name}（{out.stat().st_size / 1024:.0f} KB，"
              f"{len(m.get('recent_runs') or [])} 堂课）"
              + (f"｜复盘版 {slim.name}（{slim.stat().st_size / 1024:.0f} KB）"
                 if slim.is_file() else ""))
    print(f"🗂 活动存档：新增 {stat['new']}｜改名 {stat['renamed']}｜补分段 "
          f"{stat['enriched']}｜变化 {stat['changed']}｜复用 {stat['same']}"
          f"（共 {len(list(RUNS_DIR.glob('*.json'))) - 1} 份）")


def _write_runs_index(m: dict[str, Any], stat: dict[str, int]) -> None:

    today = date.today()
    items = []
    for p in sorted(RUNS_DIR.glob("*.json")):
        if p.name.startswith("_"):
            continue
        try:
            r = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        d = _as_date(r.get("date"))
        sp = r.get("splits") or []
        items.append({
            "id": r.get("id"), "date": r.get("date"), "name": r.get("name"),
            "type_cn": r.get("type_cn"), "km": r.get("km"), "pace": r.get("pace"),
            "hr_avg": r.get("hr_avg"), "training_load": r.get("training_load"),
            "elev_gain": r.get("elev_gain"), "cadence": r.get("cadence"),
            "gct_ms": r.get("gct_ms"), "zone45_min": r.get("zone45_min"),
            "laps": len(sp),
            "in_window": bool(d and (today - d).days < gm.DETAIL_DAYS),
        })
    items.sort(key=lambda x: (x.get("date") or "", x.get("id") or ""), reverse=True)
    _atomic_write(RUNS_DIR / "_index.json", {
        "updated": datetime.now().isoformat(timespec="seconds"),
        "note": "output/runs/ 是跨日累积的活动存档：一次活动一份，指标没变就不重写",
        "count": len(items),
        "last_run": stat,
        "items": items,
    })


def save_sb_splits(out_dir: Path, m: dict[str, Any]) -> Path | None:











    items = m.get("_sb_splits") or {}
    if not items:
        return None
    payload = {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "window_days": (m.get("season_bests") or {}).get("window_days"),
        "note": "近半年五个距离赛季最佳的分段；未跑或配速比 PB 慢 30s/km 以上的距离不出现",
        "items": items,
    }
    out = out_dir / "sb_splits.json"
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1, default=str),
                   encoding="utf-8")

    _refresh_sb_archive(m, items)
    _save_sb_events(m, items)
    return out


def _events_file():
    from .config import PB_SB_DIR
    return PB_SB_DIR / "_events.json"


def _event_key(d: str, dist: str) -> str:
    return f"{d}|{dist}"


def _save_sb_events(m: dict[str, Any], items: dict[str, Any]) -> None:









    path = _events_file()
    events: dict[str, Any] = {}
    first_time = not path.is_file()
    if not first_time:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("events"), dict):
                events = raw["events"]
        except (OSError, ValueError):
            events = {}
    if first_time:


        for snap in sorted(path.parent.parent.glob("*/sb_splits.json")):
            try:
                raw = json.loads(snap.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            for key, it in ((raw or {}).get("items") or {}).items():
                d = str((it or {}).get("date") or "")[:10]
                if d and it.get("name"):
                    events.setdefault(_event_key(d, key), {
                        "date": d, "dist": key, "name": it.get("name"),
                        "km": it.get("km"), "pace": it.get("pace"),
                        "time": it.get("time"), "source": "旧快照回填",
                    })

    changed = False
    for key, it in items.items():
        d = str(it.get("date") or "")[:10]
        if not d or not it.get("name"):
            continue
        ek = _event_key(d, key)
        rec = {"date": d, "dist": key, "name": it.get("name"), "km": it.get("km"),
               "pace": it.get("pace"), "time": it.get("time")}
        old = events.get(ek) or {}
        if any(old.get(k) != v for k, v in rec.items()):
            events[ek] = rec
            changed = True
    if not changed and path.is_file():
        return
    _atomic_write(path, {
        "note": ("曾经当过 SB 的比赛台账（只增不减，不含分段）："
                 "键 = 日期|距离，用途是让「已经掉出 SB 的那场」在标注表里仍有名字和配速。"),
        "count": len(events),
        "events": dict(sorted(events.items(), reverse=True)),
    })


def _refresh_sb_archive(m: dict[str, Any], items: dict[str, Any]) -> None:











    from .config import PB_SB_DIR
    PB_SB_DIR.mkdir(parents=True, exist_ok=True)
    sb = m.get("season_bests") or {}
    sb_items = sb.get("items") or {}

    for key, item in items.items():



        core = {
            "distance": key,
            "active": True,
            "sb": {k: sb_items.get(key, {}).get(k)
                   for k in ("date", "name", "time", "pace", "valid", "manual")
                   if sb_items.get(key, {}).get(k) is not None},
            **item,
        }
        dst = PB_SB_DIR / f"{key}.json"
        new_blob = json.dumps(core, ensure_ascii=False, sort_keys=True, default=str)

        old_core = None
        if dst.is_file():
            try:
                old = json.loads(dst.read_text(encoding="utf-8"))
                if isinstance(old, dict):
                    old.pop("generated", None)
                    old_core = json.dumps(old, ensure_ascii=False, sort_keys=True,
                                          default=str)
            except (OSError, ValueError):
                old_core = None
        if old_core != new_blob:
            body = {"generated": datetime.now().isoformat(timespec="seconds"), **core}
            _atomic_write(dst, body)


    for p in PB_SB_DIR.glob("*.json"):
        key = p.stem
        if key.startswith("_") or key in items:
            continue
        try:
            old = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(old, dict):
            continue
        reason = (sb_items.get(key) or {}).get("skip") or "近半年没有该距离的有效成绩"
        if old.get("active") is False and old.get("inactive_reason") == reason:
            continue
        old.pop("generated", None)
        old["active"] = False
        old["inactive_reason"] = reason
        body = {"generated": datetime.now().isoformat(timespec="seconds"), **old}
        _atomic_write(p, body)
