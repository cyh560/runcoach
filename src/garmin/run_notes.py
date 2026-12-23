from __future__ import annotations

import json
import os
import re
from datetime import date
from pathlib import Path
from typing import Any


DRIFT_MIN, DRIFT_MAX = -180, 180



ANNOT_KEYS = ("note", "gps_drift_sec", "data_quality", "pace_adj", "best_marks")


DIST_ALIAS = {
    "1.5": "1500", "1.5k": "1500", "1.5km": "1500", "1500": "1500", "1500m": "1500",
    "5": "5000", "5k": "5000", "5km": "5000", "5000": "5000", "5000m": "5000",
    "10": "10000", "10k": "10000", "10km": "10000", "10000": "10000", "10000m": "10000",
    "21": "half", "21k": "half", "21.1": "half", "21.1k": "half",
    "half": "half", "半马": "half",
    "42": "full", "42.2": "full", "42.2k": "full", "42.195": "full",
    "full": "full", "全马": "full",
}
MARK_LABEL = {"1500": "1.5k", "5000": "5k", "10000": "10k",
              "half": "半马", "full": "全马"}
KINDS = ("PB", "SB")


def _fmt_pace(sec: float | None) -> str | None:
    if not sec or sec <= 0:
        return None
    s = int(round(sec))
    return f"{s // 60}:{s % 60:02d}"


def way(drift: int) -> str:

    return "虚快" if drift > 0 else "虚慢"


def _valid_time(t: str) -> bool:
    parts = t.split(":")
    if len(parts) not in (2, 3) or not all(p.isdigit() for p in parts):
        return False
    nums = [int(p) for p in parts]
    if len(nums) == 2:
        return nums[0] < 60 and nums[1] < 60
    return nums[0] < 10 and nums[1] < 60 and nums[2] < 60


def parse_marks(text: str) -> tuple[dict[str, dict[str, Any]], list[str]]:





    out: dict[str, dict[str, Any]] = {}
    bad: list[str] = []
    for chunk in re.split(r"[,;，；]+", str(text or "")):
        chunk = chunk.strip()
        if not chunk:
            continue
        kinds: list[str] = []
        dist_tok: str | None = None
        time_tok: str | None = None
        for tok in chunk.split():
            up = tok.upper().replace("＋", "+")
            if up in ("PB", "SB") or ("+" in up and set(up.replace("+", "")) <= {"P", "B", "S"}):
                found = (["PB", "SB"] if "+" in up else [up])
                for k in found:
                    if k not in kinds:
                        kinds.append(k)
            elif re.fullmatch(r"\d{1,2}:\d{2}(?::\d{2})?", tok):
                time_tok = tok
            elif dist_tok is None:
                dist_tok = tok
            else:
                bad.append(f"「{chunk}」有多余的词：{tok}")
                break
        if not kinds:
            bad.append(f"「{chunk}」没写 PB 或 SB")
            continue
        key = DIST_ALIAS.get((dist_tok or "").lower())
        if not key:
            bad.append(f"「{dist_tok or chunk}」不是认得的距离（5k / 10k / 半马 / 全马）")
            continue
        if time_tok and not _valid_time(time_tok):
            bad.append(f"「{time_tok}」不是成绩时间（写 21:30 或 1:28:30）")
            continue
        mark: dict[str, Any] = {"kinds": [k for k in KINDS if k in kinds]}
        if time_tok:
            mark["time"] = time_tok
        out[key] = mark
    return out, bad


def fmt_marks(marks: dict[str, dict[str, Any]] | None) -> str:

    bits = []
    for key, meta in (marks or {}).items():
        kinds = [k for k in KINDS if k in (meta.get("kinds") or [])]
        if not kinds:
            continue
        tail = f" {meta['time']}" if meta.get("time") else ""
        bits.append(f"{'+'.join(kinds)} {MARK_LABEL.get(key, key)}{tail}")
    return ", ".join(bits)


def load(path: str | Path) -> dict[str, dict[str, Any]]:

    p = Path(path)
    if not p.is_file():
        return {}
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    items = raw.get("items") if isinstance(raw, dict) else None
    out: dict[str, dict[str, Any]] = {}
    for key, meta in (items or {}).items():
        if not isinstance(meta, dict):
            continue
        clean: dict[str, Any] = {}
        try:
            drift = int(meta.get("drift_sec") or 0)
        except (TypeError, ValueError):
            drift = 0
        if drift:
            clean["drift_sec"] = max(DRIFT_MIN, min(DRIFT_MAX, drift))
        note = str(meta.get("note") or "").strip()
        if note:
            clean["note"] = note
        raw_marks = meta.get("marks")
        if isinstance(raw_marks, dict):
            marks: dict[str, dict[str, Any]] = {}
            for dk, dv in raw_marks.items():
                if dk not in MARK_LABEL or not isinstance(dv, dict):
                    continue
                kinds = [k for k in KINDS if k in (dv.get("kinds") or [])]
                if not kinds:
                    continue
                mark: dict[str, Any] = {"kinds": kinds}
                t = str(dv.get("time") or "").strip()
                if t and _valid_time(t):
                    mark["time"] = t
                d = str(dv.get("date") or "").strip()
                if d:
                    mark["date"] = d
                marks[dk] = mark
            if marks:
                clean["marks"] = marks
        if clean:
            out[str(key)] = clean
    return out


def save(path: str | Path, items: dict[str, dict[str, Any]]) -> None:

    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    compact = {k: v for k, v in items.items() if v}
    payload = {
        "note": ("活动人工标注：drift_sec 为正表示记录配速比实际偏快（秒/公里），"
                 "为负表示偏慢，修正配速 = 原配速 + drift_sec；"
                 "marks 是手写的 SB/PB（距离键 → kinds/time/date），"
                 "键可以是 YYYY-MM-DD 或 activityId。"),
        "items": compact,
    }
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def lookup(items: dict[str, dict[str, Any]], rec: dict[str, Any]) -> dict[str, Any]:

    rid = str(rec.get("id") or "").strip()
    day = str(rec.get("date") or "")[:10]
    if rid and rid in items:
        return items[rid]
    if day and day in items:
        return items[day]
    return {}


def apply(records: list[dict], items: dict[str, dict[str, Any]]) -> int:





    n = 0
    for r in records:
        meta = lookup(items, r)
        if not meta:
            continue
        n += 1
        note = meta.get("note")
        drift = meta.get("drift_sec") or 0
        if note:
            r["note"] = note
        if meta.get("marks"):
            r["best_marks"] = meta["marks"]
        if drift:
            r["gps_drift_sec"] = drift
            r["data_quality"] = "gps_drift"
            pace = r.get("pace_sec")
            adj = _fmt_pace(pace + drift) if pace else None
            if adj:
                r["pace_adj"] = adj
            gap = r.get("gap_speed")
            if gap:
                r["gap_adj"] = _fmt_pace(1000 / gap + drift) if gap else None
    return n





def badge(rec: dict[str, Any]) -> str:

    d = rec.get("gps_drift_sec") or 0
    if not d:
        return ""
    return f"⚠漂{abs(d)}s"


def describe(rec: dict[str, Any]) -> str:

    d = rec.get("gps_drift_sec") or 0
    if not d:
        return ""
    when = str(rec.get("date") or "")[5:]
    txt = f"{when} {rec.get('name') or ''}：配速{way(d)} {abs(d)}s/km"
    if rec.get("pace_adj"):
        txt += f"（真实约 {rec['pace_adj']}）"
    note = str(rec.get("note") or "").strip()
    if note:
        txt += f" —— {note}"
    return txt


def stale(items: dict[str, dict[str, Any]], known_days: set[str],
          today: date | None = None, keep_days: int = 400) -> list[str]:




    today = today or date.today()
    out = []
    for key in items:
        try:
            d = date.fromisoformat(key[:10])
        except ValueError:
            continue
        if key in known_days:
            continue
        if (today - d).days > keep_days:
            out.append(key)
    return sorted(out)
