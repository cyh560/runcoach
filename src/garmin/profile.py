from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import yaml


PB_KEYS = ["1500", "5000", "10000", "half", "full"]
PB_LABEL = {"1500": "1500 m", "5000": "5000 m", "10000": "10000 m",
            "half": "半马", "full": "全马"}



PHASES = ["不确定", "有氧基础期", "乳酸阈强化期", "比赛专项期",
          "赛前减量期(Taper)", "赛间过渡期", "赛后恢复期"]


SEXES = ["未填", "男", "女"]
LEVELS = ["未选", "大众跑者", "进阶跑者", "精英运动员"]



SETTINGS_DEFAULTS = {



    "strength_sets_retry_days": 3,
}


def blank() -> dict[str, Any]:

    return {
        "runner": {"sex": "未填", "age": 0, "level": "未选"},
        "goals": {"phase": "有氧基础期", "phase_note": "", "races": []},
        "performance": {"pbs": {k: "" for k in PB_KEYS}, "pace_ref": {"E": "", "M": ""}},
        "constraints": {"weekly_days": 6, "long_run_day": "周日",
                        "track_access": "", "standing_rules": "", "target_weekly_km": "",
                        "target_average_pace": ""},
        "settings": dict(SETTINGS_DEFAULTS),
        "weak_points": [],
        "injury_history": [],
        "strength_equipment": [],
    }


def _int(v: Any, default: int, lo: int, hi: int) -> int:

    try:
        n = int(float(str(v).strip()))
    except (TypeError, ValueError):
        return default
    return min(hi, max(lo, n))


def _list(v: Any) -> list[str]:

    if isinstance(v, list):
        return [str(x).strip() for x in v if str(x).strip()]
    if isinstance(v, str) and v.strip():
        import re
        return [x.strip() for x in re.split(r"[\n、,，;；]+", v) if x.strip()]
    return []


def _s(v: Any) -> str:

    return "" if v is None else str(v).strip()


def _racelist(raw: Any) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for r in (raw or []):
        if not isinstance(r, dict):
            continue
        item = {
            "name": _s(r.get("name")),
            "date": _s(r.get("date")),
            "target": _s(r.get("target")),
            "priority": _s(r.get("priority")) or "B",
        }
        if item["name"] or item["date"]:
            out.append(item)
    out.sort(key=lambda x: x["date"] or "9999")
    return out


def load(path: str | Path) -> dict[str, Any]:

    p = Path(path)
    data: dict[str, Any] = {}
    if p.is_file():
        try:
            data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            data = {}
    if not isinstance(data, dict):
        data = {}

    base = blank()
    run_in = data.get("runner") or {}
    sex = _s(run_in.get("sex"))
    base["runner"]["sex"] = sex if sex in SEXES else "未填"
    base["runner"]["age"] = _int(run_in.get("age"), 0, 0, 120)
    level = _s(run_in.get("level"))
    base["runner"]["level"] = level if level in LEVELS else "未选"

    goals_in = data.get("goals") or {}
    perf_in = data.get("performance") or {}
    cons_in = data.get("constraints") or {}

    base["goals"]["phase"] = _s(goals_in.get("phase")) or base["goals"]["phase"]
    base["goals"]["phase_note"] = _s(goals_in.get("phase_note"))
    base["goals"]["races"] = _racelist(goals_in.get("races"))

    pbs_in = perf_in.get("pbs") or {}
    for k in PB_KEYS:

        v = pbs_in.get(k, pbs_in.get(int(k) if k.isdigit() else k, ""))
        base["performance"]["pbs"][k] = _s(v)

    ref_in = perf_in.get("pace_ref") or {}
    for z in ("E", "M"):
        base["performance"]["pace_ref"][z] = _s(ref_in.get(z))

    for k in ("weekly_days", "long_run_day", "track_access"):
        if cons_in.get(k) not in (None, ""):
            base["constraints"][k] = cons_in.get(k)
    for k in ("target_weekly_km", "target_average_pace", "standing_rules"):
        base["constraints"][k] = _s(cons_in.get(k))

    set_in = data.get("settings") or {}
    base["settings"]["strength_sets_retry_days"] = _int(
        set_in.get("strength_sets_retry_days"),
        SETTINGS_DEFAULTS["strength_sets_retry_days"], 0, 30)

    wp = data.get("weak_points")
    if isinstance(wp, list):
        base["weak_points"] = [str(x).strip() for x in wp if str(x).strip()]
    elif isinstance(wp, str) and wp.strip():
        base["weak_points"] = [x.strip() for x in wp.splitlines() if x.strip()]

    base["injury_history"] = _list(data.get("injury_history"))
    base["strength_equipment"] = _list(data.get("strength_equipment"))

    return base


def _q(v: Any) -> str:

    return json.dumps(_s(v), ensure_ascii=False)


def render(p: dict[str, Any]) -> str:

    goals = p.get("goals") or {}
    runner = p.get("runner") or {}
    perf = p.get("performance") or {}
    cons = p.get("constraints") or {}
    setg = p.get("settings") or {}
    pbs = perf.get("pbs") or {}
    ref = perf.get("pace_ref") or {}

    out = [
        "# 训练档案 —— GUI 的「训练档案」卡直接改这里，也可以手改；改完立刻生效，不用动代码。",
        "# 时间类字段（目标成绩、PB）必须带引号：YAML 会把 20:00 当六十进制读成 930 秒。",
        "#",
        "# 配速区间不再由脚本推导：能力只给 PB / SB，E/M/T/I/R 由模型按当天状态自己判断。",
        "",
        "runner:",
        "  # 个性化设置：AI 据此选择更适用的文献，并调整训练量、强度与恢复。",
        "  # 性别：未填 / 男 / 女；目标水平：未选 / 大众跑者 / 进阶跑者 / 精英运动员",
        f"  sex: {_q(runner.get('sex') or '未填')}",
        f"  age: {int(runner.get('age') or 0)}",
        f"  level: {_q(runner.get('level') or '未选')}",
        "",
        "goals:",
        "  # 当前训练周期：不确定 / 有氧基础期 / 乳酸阈强化期 / 比赛专项期 /",
        "  # 赛前减量期(Taper) / 赛间过渡期 / 赛后恢复期",
        f"  phase: {_q(goals.get('phase'))}",
        "  # 别在这里写「距目标赛事 X 周」：天数由 races 的日期动态算，写死只会跟它打架。",
        f"  phase_note: {_q(goals.get('phase_note'))}",
        "  # 目标赛事：直接决定周期倒推。日期错了，排出来的整个周期都是错的。",
    ]
    races = goals.get("races") or []
    if races:
        out.append("  races:")
        for r in races:
            out.append(f"    - name: {_q(r.get('name'))}")
            out.append(f"      date: {_q(r.get('date'))}")
            out.append(f"      target: {_q(r.get('target'))}")
            out.append(f"      priority: {_q(r.get('priority') or 'B')}")
    else:
        out.append("  races: []")

    out += ["", "performance:", "  # 个人最好成绩：手填，用来判断赛季最佳是否「好好跑的」。"]
    out.append("  pbs:")
    for k in PB_KEYS:
        key = _q(k) if k.isdigit() else k
        out.append(f"    {key}: {_q(pbs.get(k))}")
    for k in pbs:
        if k not in PB_KEYS:
            out.append(f"    {_q(k)}: {_q(pbs[k])}")

    out += [
        "  # 赛季最佳（SB）由脚本从近半年活动里自动算，不要手填。",
        "  # 配速参考：只用于内部「剔除慢跑算动力学基线」和「划有氧带算 EF」，不写进 Prompt。",
        "  # 留空则脚本按半马 SB 配速估（×1.22 给 E、×1.10 给 M），并在简报里标明来源。",
        "  pace_ref:",
        f"    E: {_q(ref.get('E'))}",
        f"    M: {_q(ref.get('M'))}",
        "",
        "constraints:",
        f"  weekly_days: {cons.get('weekly_days') or 6}",
        f"  target_weekly_km: {_q(cons.get('target_weekly_km'))}",
        f"  target_average_pace: {_q(cons.get('target_average_pace'))}",
        f"  long_run_day: {_q(cons.get('long_run_day'))}",
        f"  track_access: {_q(cons.get('track_access'))}",
        f"  standing_rules: {_q(cons.get('standing_rules'))}",
        "",
        "# 运行参数：只影响抓数策略，不写进 Prompt，也不影响训练判断。",
        "settings:",
        "  # 力量课「动作识别」重抓窗口（天）。Garmin 的动作分类是服务端异步跑的：",
        "  # 刚练完抓回来常常整堂 UNKNOWN，过一两天同一批 set 才补上动作名。课龄在",
        "  # 这个天数内的存档每天允许重抓一次，超过就定型（历史数据不会再变）。",
        "  # 设 0 = 完全信第一次抓到的结果，不再重抓。默认 3。",
        f"  strength_sets_retry_days: {setg.get('strength_sets_retry_days', 3)}",
    ]
    out += ["", "# 身体薄弱环节 —— 会写进 Prompt，让建议绕开这些风险点", "weak_points:"]
    wps = p.get("weak_points") or []
    if wps:
        for w in wps:
            out.append(f"  - {_q(w)}")
    else:
        out.append("  []")

    out += ["", "# 伤病史 —— 只写「何时、什么伤、现在什么状态」，会写进 Prompt",
            "injury_history:"]
    inj = p.get("injury_history") or []
    if inj:
        for w in inj:
            out.append(f"  - {_q(w)}")
    else:
        out.append("  []")

    out += ["", "# 力量器械条件 —— 决定课表里的力量部分能不能落地（徒手 / 哑铃 / 健身房）",
            "strength_equipment:"]
    eq = p.get("strength_equipment") or []
    if eq:
        for w in eq:
            out.append(f"  - {_q(w)}")
    else:
        out.append("  []")

    return "\n".join(out).rstrip() + "\n"


def save(path: str | Path, prof: dict[str, Any]) -> None:

    dst = Path(path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(dst.suffix + ".tmp")
    tmp.write_text(render(prof), encoding="utf-8")
    os.replace(tmp, dst)


if __name__ == "__main__":
    import sys
    here = Path(__file__).resolve().parent
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else here.parents[1] / ".state" / "profile.yaml"
    print(render(load(src)))
