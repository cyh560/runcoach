from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


POSITIONS = ["慢跑", "薄底", "训练碳板", "竞速碳板", "钉鞋", "越野"]


LEGACY_POS = {"综训": "慢跑", "节奏": "训练碳板", "碳板竞速": "竞速碳板"}


NOTE_MAX = 26


_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("钉鞋", ("钉鞋", "spike", "蜻蜓", "田径钉", "cross country")),
    ("越野", ("越野", "trail", "御风", "speedgoat", "speedcross", "tecton", "cascadia")),
    ("竞速碳板", ("alphafly", "vaporfly", "next%", "adios pro", "metaspeed",
                  "endorphin pro", "飞电", "碳板竞速", "sky+", "rocket x")),
    ("训练碳板", ("训练碳板", "节奏", "tempo", "boston", "magic speed", "takumi",
                  "elite", "hyper speed", "streakfly")),
    ("薄底", ("薄底", "赤足", "barefoot", "vivobarefoot", "free rn", "free TR",
              "kinvara", "零落差", "zero drop")),
    ("慢跑", ("慢跑", "缓震", "cushion", "invincible", "nimbus", "甘油", "bondi",
              "1080", "ghost", "cumulus", "胜利")),
)


def guess_position_detail(name: str, model: str = "") -> tuple[str, bool]:

    blob = f"{name or ''} {model or ''}".lower()
    for pos, keys in _RULES:
        if any(k.lower() in blob for k in keys):
            return pos, True
    return "慢跑", False


def guess_position(name: str, model: str = "") -> str:

    return guess_position_detail(name, model)[0]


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
    for name, meta in (items or {}).items():
        if not isinstance(meta, dict):
            continue
        pos = str(meta.get("position") or "").strip()
        pos = LEGACY_POS.get(pos, pos)
        if pos not in POSITIONS:
            pos = ""
        out[str(name)] = {
            "position": pos,
            "in_hand": bool(meta.get("in_hand", True)),
            "note": str(meta.get("note") or "").strip(),
            "retired": bool(meta.get("retired", False)),
        }
    return out


def save(path: str | Path, items: dict[str, dict[str, Any]]) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = {"note": "鞋款人工标注：分类（慢跑/薄底/训练碳板/竞速碳板/钉鞋/越野）+ 在手 + 备注 + 退役。",
               "items": items}
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def annotate(items: list[dict], meta: dict[str, dict[str, Any]]) -> list[dict]:

    for it in items:
        name = str(it.get("name") or "").strip()
        m = meta.get(name) or {}
        manual_pos = str(m.get("position") or "").strip()
        if manual_pos:
            pos, matched = manual_pos, True
        else:
            pos, matched = guess_position_detail(name, str(it.get("model") or ""))
        it["position"] = pos
        it["in_hand"] = bool(m.get("in_hand", True))
        it["note"] = m.get("note") or ""
        it["retired"] = bool(m.get("retired", False))


        it["main"] = bool(it["in_hand"]
                          and not it["retired"]
                          and (it.get("used_pct") or 0) < 80
                          and (it["position"] != "慢跑" or not matched))
    return items
