from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

from .client import GarminClient
from .config import OUTPUT_DIR, ROOT

EXERCISE_DIR = OUTPUT_DIR / "exercises"
CATALOG_FILE = EXERCISE_DIR / "catalog.json"
DOC_FILE = ROOT / "docs" / "EXERCISES.md"

CATALOG_DAYS = 30

SRC_EXERCISES = "https://connect.garmin.cn/web-data/exercises/Exercises.json"
SRC_EQUIP = ("https://connect.garmin.cn/web-api/web-data/exercises/"
             "exerciseToEquipments.json")
SRC_TYPES_ZH = ("https://connect.garmin.cn/web-translations/exercise_types/"
                "exercise_types_zh_CN.properties")
SRC_EQUIP_ZH = ("https://connect.garmin.cn/web-translations/exercise_equipments/"
                "exercise_equipments_zh_CN.properties")


MUSCLE_CN = {
    "QUADS": "股四头肌", "GLUTES": "臀", "ABS": "腹直肌", "SHOULDERS": "肩",
    "TRAPS": "斜方肌", "CHEST": "胸", "OBLIQUES": "腹斜肌", "LATS": "背阔肌",
    "TRICEPS": "肱三头肌", "HAMSTRINGS": "腘绳肌", "CALVES": "小腿", "HIPS": "髋",
    "BICEPS": "肱二头肌", "LOWER_BACK": "下背", "ABDUCTORS": "髋外展肌",
    "FOREARM": "前臂", "ADDUCTORS": "髋内收肌",
}


MUSCLE_ORDER = ["GLUTES", "HAMSTRINGS", "QUADS", "CALVES", "HIPS", "ADDUCTORS",
                "ABDUCTORS", "LOWER_BACK", "ABS", "OBLIQUES", "LATS", "TRAPS",
                "SHOULDERS", "CHEST", "BICEPS", "TRICEPS", "FOREARM"]


def _props(text: str) -> dict[str, str]:

    out: dict[str, str] = {}
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def _atomic_write(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def fetch(client: GarminClient, verbose: bool = True) -> dict[str, Any]:

    if verbose:
        print("   动作目录：抓 Garmin 的 4 个静态数据文件 ...")
    raw = client.get(SRC_EXERCISES) or {}
    equip_raw = client.get(SRC_EQUIP) or []
    types_zh = _props(client.get(SRC_TYPES_ZH) or "")
    equip_zh = _props(client.get(SRC_EQUIP_ZH) or "")

    cats = (raw.get("categories") if isinstance(raw, dict) else None) or {}
    equip: dict[tuple[str, str], list[str]] = {}
    for c in equip_raw if isinstance(equip_raw, list) else []:
        cat = c.get("exerciseCategoryKey")
        for e in c.get("exercisesInCategory") or []:
            keys = [k for k in (e.get("equipmentKeys") or []) if k]
            if cat and e.get("exerciseKey"):
                equip[(cat, e["exerciseKey"])] = keys

    items: list[dict[str, Any]] = []
    for cat, body in cats.items():
        cat_cn = types_zh.get(f"{cat}_{cat}") or cat
        for ex, meta in (body.get("exercises") or {}).items():
            items.append({
                "category": cat,
                "category_cn": cat_cn,
                "exercise": ex,
                "exercise_cn": types_zh.get(f"{cat}_{ex}") or ex,
                "primary": meta.get("primaryMuscles") or [],
                "secondary": meta.get("secondaryMuscles") or [],
                "equipment": equip.get((cat, ex), []),

                "key": f"{cat}_{ex}",
            })
    items.sort(key=lambda x: (x["category_cn"], x["exercise_cn"]))
    missing_cn = sum(1 for i in items if i["exercise_cn"] == i["exercise"])
    if verbose:
        print(f"   动作目录：{len(cats)} 个分类 / {len(items)} 个动作"
              f"（{missing_cn} 个缺中文名，Garmin 自己也没有）")
    return {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "source": SRC_EXERCISES,
        "counts": {"categories": len(cats), "exercises": len(items),
                   "missing_cn": missing_cn},
        "muscles": MUSCLE_CN,
        "equipment_cn": {k.replace("exercise_equipment_", ""): v
                         for k, v in equip_zh.items()},
        "items": items,
    }


def load(refresh: bool = False, client: GarminClient | None = None,
         verbose: bool = True) -> dict[str, Any]:

    if not refresh and CATALOG_FILE.is_file():
        try:
            old = json.loads(CATALOG_FILE.read_text(encoding="utf-8"))
            if isinstance(old, dict) and old.get("items"):
                ts = datetime.fromisoformat(str(old.get("generated") or "")[:19])
                if (datetime.now() - ts).days < CATALOG_DAYS:
                    return old
                if client is None:
                    return old
        except (OSError, ValueError, TypeError):
            pass
    if client is None:
        return {"items": []}
    data = fetch(client, verbose=verbose)
    if not data.get("items"):

        if CATALOG_FILE.is_file():
            try:
                return json.loads(CATALOG_FILE.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
        return {"items": []}
    _atomic_write(CATALOG_FILE, data)
    write_doc(data)
    return data


def _fmt_muscles(keys: list[str]) -> str:
    return "、".join(MUSCLE_CN.get(k, k) for k in keys) or "—"


def write_doc(cat: dict[str, Any]) -> None:

    items = cat.get("items") or []
    eq_cn = cat.get("equipment_cn") or {}
    groups: dict[str, list[dict[str, Any]]] = {}
    for it in items:
        primary = it.get("primary") or []
        groups.setdefault(primary[0] if primary else "OTHER", []).append(it)

    order = [m for m in MUSCLE_ORDER if m in groups]
    order += [m for m in sorted(groups) if m not in order]

    out = [
        "# Garmin 力量动作目录",
        "",
        f"抓自 Garmin Connect 编辑页的数据文件（{cat.get('generated', '')[:10]}），"
        f"共 {len(items)} 个动作 / {len(groups)} 个主练部位。",
        "用途：在 Garmin 里改某组动作时，按「练哪儿」找替代动作，顺带看清要不要器械。",
        "",
        "> 由 `python bin/main.py exercises` 生成，手改会被覆盖。"
        "「器械」为空表示徒手；Garmin 里同一个动作可能挂在多个分类下，这里按分类各列一次。",
        "",
        "## 部位索引",
        "",
    ]
    for m in order:
        name = MUSCLE_CN.get(m, "其他" if m == "OTHER" else m)
        out.append(f"- [{name}](#{name})（{len(groups[m])}）")
    out.append("")

    for m in order:
        name = MUSCLE_CN.get(m, "其他" if m == "OTHER" else m)
        rows = sorted(groups[m], key=lambda x: (x["category_cn"], x["exercise_cn"]))
        out += [f"## {name}", "",
                "| 动作 | 分类 | 主练 | 辅练 | 器械 |",
                "|---|---|---|---|---|"]
        for it in rows:
            eq = "、".join(eq_cn.get(k, k) for k in (it.get("equipment") or [])) or "徒手"
            out.append(f"| {it['exercise_cn']} | {it['category_cn']} "
                       f"| {_fmt_muscles(it.get('primary') or [])} "
                       f"| {_fmt_muscles(it.get('secondary') or [])} | {eq} |")
        out.append("")

    DOC_FILE.parent.mkdir(parents=True, exist_ok=True)
    DOC_FILE.write_text("\n".join(out).rstrip() + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    import argparse

    from . import auth

    ap = argparse.ArgumentParser(prog="main.py exercises",
                                 description="抓 Garmin 动作目录（按肌群可查）")
    ap.add_argument("--refresh", action="store_true", help="忽略缓存，重新抓")
    ap.add_argument("--cookie-file", help="指定 Cookie 文件")
    a = ap.parse_args(argv or [])

    c = auth.ensure_client(cookie_file=a.cookie_file)
    cat = load(refresh=a.refresh, client=c)
    if not cat.get("items"):
        print("❌ 没抓到动作目录（接口变了？）")
        return 1
    print(f"✅ {cat['counts']['exercises']} 个动作 → {CATALOG_FILE}")
    print(f"   人读版 → {DOC_FILE}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
