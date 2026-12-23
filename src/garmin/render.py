from __future__ import annotations

import re
from typing import Any

from . import metrics as gm
from . import run_notes



_CITE_RE = re.compile(r"\[cite:\s*\d+(?::\d+)*\]", re.IGNORECASE)


def render_template(tpl: str, mapping: dict[str, str]) -> str:
    out = tpl
    for k, v in mapping.items():
        out = out.replace("{{" + k + "}}", v)
    return _CITE_RE.sub("", out)


def table(rows: list[tuple[str, Any]]) -> str:

    lines = ["| 项目 | 数值 |", "|---|---|"]
    for k, v in rows:
        val = "—" if v in (None, "", 0) else v
        lines.append(f"| {k} | {val} |")
    return "\n".join(lines)


def fmt_constraints(cons: dict[str, Any]) -> str:






    parts = []
    if cons.get("long_run_day") and cons["long_run_day"] != "不固定":
        parts.append(f"长距离固定在{cons['long_run_day']}")
    if cons.get("track_access"):
        parts.append(f"场地/时段：{cons['track_access']}")
    if cons.get("standing_rules"):
        parts.append(f"其他长期约束：{cons['standing_rules']}")
    return "；".join(parts) or "无"


def weekly_plan_rule(days: Any) -> str:





    try:
        n = int(str(days).strip())
    except (TypeError, ValueError):
        return "跑步与休息天数按当前负荷自行分配"
    if not 1 <= n <= 7:
        return "跑步与休息天数按当前负荷自行分配"
    if n == 7:
        return "7 天都安排跑步 + 力量训练（不留完整休息日）"
    if n == 1:
        return "1 天跑步 + 力量训练，其余 6 天休息或仅安排 10 分钟以内的训练"
    return (f"{n} 天跑步 + 力量训练，{7 - n} 天休息或仅安排 "
            f"10 分钟以内的训练")


def short(text: Any, n: int = 14) -> str:

    s = str(text or "").strip()
    return s if len(s) <= n else s[: n - 1] + "…"



REST_PACE_SEC = 360


def _lap_pace_sec(lap: dict[str, Any]) -> float | None:
    sec, km = lap.get("sec"), lap.get("km")
    if not sec or not km:
        return None
    return sec / km


def _is_interval(laps: list[dict], paces: list[float]) -> bool:

    if len(paces) < 3:
        return False
    fast_ref = min(paces) * 1.25
    slow_ref = min(paces) * 1.6
    return sum(1 for p in paces if p <= fast_ref) >= 2 and \
        sum(1 for p in paces if p > slow_ref) >= 1


def _run_rows(m: dict[str, Any], min_km: float = 2.0, max_rows: int = 12) -> list[str]:





    runs = m.get("recent_runs") or []
    main = [r for r in runs if (r.get("km") or 0) >= min_km]
    frag = [r for r in runs if (r.get("km") or 0) < min_km]
    overflow = main[max_rows:]
    main = main[:max_rows]
    rows = ["| 日期 | 内容 | 距离 | 配速/GAP | HR | 负荷 | TE | Z4+5 | 分段 | 鞋 |",
            "|---|---|---|---|---|---|---|---|---|---|"]
    for r in main:
        sp = r.get("splits_summary") or {}
        seg = "—"
        if sp.get("n"):
            seg = f"{sp['n']}段"
            if sp.get("continuous") and sp.get("drift_pct") is not None:
                seg += f" 后{sp['drift_pct']:+.1f}%"
            elif sp.get("fastest"):
                seg += f" 最快{sp['fastest']}"
        hr = r.get("hr_avg")
        hr_txt = f"{hr}/{r.get('hr_max')}" if hr and r.get("hr_max") else (hr or "—")
        te = r.get("aerobic_te")
        te_txt = (f"{te}/{r.get('anaerobic_te')}"
                  if te is not None and r.get("anaerobic_te") is not None
                  else (te if te is not None else "—"))
        dist = f"{r.get('km')}km"
        eg = r.get("elev_gain") or 0
        if eg >= 40:
            dist += f"·{int(eg)}m↑"
        nseg = len(r.get("merged_from") or [])
        if nseg > 1:
            dist += f"·{nseg}段"
        pace = r.get("pace") or "—"
        gap = r.get("gap_pace")
        if gap and gap != pace:
            pace = f"{pace}（{gap}）"

        if r.get("gps_drift_sec"):
            adj = r.get("pace_adj")
            pace = f"{pace}→{adj}" if adj else f"{pace}⚠"
        z45 = r.get("zone45_min")

        z45_txt = "—" if not z45 else f"{z45}{'*' if r.get('zone_source') != 'lthr' else ''}"
        rows.append(
            f"| {(r.get('date') or '')[5:]} | {str(r.get('name') or r.get('type_cn') or '—').replace('|', '｜')} "
            f"| {dist} | {pace} | {hr_txt} | {r.get('training_load') or '—'} | {te_txt} "
            f"| {z45_txt} | {seg} | {short(r.get('gear_name') or '—', 8)} |"
        )
    if not main:
        rows.append("| — | 近 14 天无 ≥2km 训练课 | | | | | | | | |")
    if any(len(r.get("merged_from") or []) > 1 for r in (m.get("recent_runs") or [])):
        rows.append("")
        rows.append(f"注：同日间隔 <{gm.MERGE_GAP_MIN} 分钟的多段跑步已合并（距离 / 负荷 / "
                    f"分区累加，配速按距离、心率按时间加权，标「N段」）。")
    if any(r.get("zone_source") not in (None, "lthr") for r in (m.get("recent_runs") or [])):
        rows.append("Z4+5 带 * 的是缺逐秒心率、退回 Garmin 原生分区的课，别和 LTHR 口径直接相加。")
    drifts = [r for r in (m.get("recent_runs") or []) if r.get("gps_drift_sec")]
    if drifts:
        rows.append("（配速「原→修正」= 人工标注的 GPS 漂移：记录偏快就补慢，偏慢就补快）")
        for r in drifts[:4]:
            d = run_notes.describe(r)
            if d:
                rows.append(f"· {d}")
    if overflow:
        km = sum((r.get("km") or 0) for r in overflow)
        rows.append(f"…另有 {len(overflow)} 次 ≥{min_km:g}km 课未列出（合计 {km:.1f} km，"
                    f"见 runs_merged.json）")
    if frag:
        km = sum((r.get("km") or 0) for r in frag)
        rows.append(f"另有 {len(frag)} 次 <{min_km:g}km 热身/冷身，合计 {km:.2f} km（未列入）")
    return rows


def _strength_rows(m: dict[str, Any], max_rows: int = 10) -> list[str]:








    others = [o for o in (m.get("other_activities_14d") or [])
              if "力量" in str(o.get("type_cn") or "")]
    if not others:
        return []
    detail = {}
    for d in ((m.get("extras") or {}).get("strength") or {}).get("detail") or []:
        if d.get("id") is not None:
            detail[d["id"]] = d


    by_dur = {}
    for d in detail.values():
        mins = d.get("duration_min")
        if isinstance(mins, (int, float)):
            by_dur[(d.get("date"), round(float(mins), 1))] = d

    rows = ["", f"### 力量 14 天（{len(others)} 堂）",
            "| 日期 | 名称 | 负荷 | 组次 |",
            "|---|---|---|---|"]
    for o in others[:max_rows]:
        mins = o.get("duration_min")
        d = detail.get(o.get("id")) or {}
        if not d and isinstance(mins, (int, float)):
            d = by_dur.get((o.get("date"), round(float(mins), 1))) or {}
        name = str(o.get("name") or d.get("title") or o.get("type_cn") or "力量训练").replace("|", "｜")
        load = o.get("load")
        load_txt = f"{load:g}" if isinstance(load, (int, float)) and load else "—"
        rows.append(f"| {(o.get('date') or '')[5:]} | {name} | {load_txt} "
                    f"| {d.get('brief') or '—'} |")
    if len(others) > max_rows:
        rows.append(f"…另有 {len(others) - max_rows} 堂未列出（见 others_14d）")
    rows.append("组次为 Garmin 动作识别结果，UNKNOWN = 没识别出来。")
    return rows


def _splits_block(m: dict[str, Any], max_laps: int = 10, *, run=None) -> str:

    cand = [r for r in m.get("recent_runs", [])
            if gm.has_lap_records(r.get("splits")) and (r.get("km") or 0) >= 2]
    r = run if run is not None else (cand[0] if cand else None)
    if not r or not gm.has_lap_records(r.get("splits")):
        return "（该课无分段数据）"
    laps = r["splits"]
    sp = r.get("splits_summary") or {}
    paces = [p for p in (_lap_pace_sec(l) for l in laps) if p]

    head = (f"分段：{r.get('date')} {r.get('name')}　{r.get('km')} km　{r.get('pace')}/km　"
            f"共 {len(laps)} 段")
    if sp.get("continuous") and sp.get("drift_pct") is not None:
        head += f"（连续跑，后半程 {sp['drift_pct']:+.1f}%）"
    if r.get("gps_drift_sec"):
        d = r["gps_drift_sec"]
        head += (f"　⚠️ 人工标注 GPS 漂移：记录配速{run_notes.way(d)} {abs(d)}s/km，"
                 f"真实约 {r.get('pace_adj') or '—'}/km，分段同样偏{run_notes.way(d)[1:]}")

    interval = _is_interval(laps, paces)
    work = laps
    hidden: list[dict] = []
    if interval:
        work, hidden = [], []
        for lap in laps:
            pace = _lap_pace_sec(lap) or 0
            if pace > REST_PACE_SEC:
                hidden.append(lap)
            elif (lap.get("km") or 0) >= 0.15:
                work.append(lap)
        if not work:
            work, hidden, interval = laps, [], False

    lines = [head]
    if interval:
        hid_km = sum((l.get("km") or 0) for l in hidden)
        rest_min = sum(lap.get("sec") or 0 for lap in hidden) / 60
        lines.append(f"（按配速推定为间歇：已隐藏 {len(hidden)} 段慢于 {gm.fmt_pace(REST_PACE_SEC)}/km 的"
                     f"恢复段，合计 {hid_km:.1f} km / {rest_min:.1f} 分钟，只列 {len(work)} 个快跑组）")
        dy = gm.split_decay(work)
        if dy.get("delta_gct") is not None:
            lines.append(f"快组衰减：GCT {dy['gct_first']} → {dy['gct_second']} ms"
                         f"（{dy['delta_gct']:+.1f}）｜步频 {dy['cadence_first']} → "
                         f"{dy['cadence_second']}（{dy['delta_cadence']:+.1f}）"
                         f"｜配速 {dy['pace_first']} → {dy['pace_second']}")

    shown = work if len(work) <= max_laps else (work[: max_laps // 2] + work[-max_laps // 2:])
    gap_at = None if len(shown) == len(work) else len(shown) // 2
    lines.append("#圈 距离(km)·时间(s)·配速｜HR均/最大·步频·GCT(ms)·垂直比(%)")
    for i, lap in enumerate(shown):
        if i == gap_at:
            lines.append(f"  … 略 #{shown[i - 1]['idx'] + 1}–#{lap['idx'] - 1}"
                         f"，全量见 runs_merged.json")
        seg = (f"  #{lap['idx']} {lap.get('km', '—')}·{lap.get('sec', '—')}·{lap.get('pace') or '—'}｜{lap.get('hr_avg') or '—'}/{lap.get('hr_max') or '—'}"
               f"·{lap.get('cadence') or '—'}·{lap.get('gct_ms') or '—'}·{lap.get('ratio_pct') or '—'}")
        eg = lap.get("elev_gain") or 0
        if eg >= 10:
            seg += f"·↑{int(eg)}m"
        lines.append(seg)
    return "\n".join(lines)
