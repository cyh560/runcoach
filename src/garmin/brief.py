from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from . import extras as extras_mod
from . import history
from . import others
from . import metrics as gm
from . import weather
from .archive import save_runs, save_sb_splits
from . import gear_meta, run_notes
from .config import GEAR_FILE, GEAR_META_FILE, RUN_NOTES_FILE, SUBJECTIVE_LOG
from .prompt import render_all, weekly_context
from .prompt_lib import (WEEKDAY_CN, load_profile, next_race, norm_shoes,
                         norm_soreness, pace_sec_of, shoes_txt)

LOG_FILE = SUBJECTIVE_LOG


SORE_TYPES = ["DOMS", "刺痛", "紧绷"]


def refresh_gear(m: dict[str, Any]) -> None:






    items: list[dict] = []
    try:
        raw = json.loads(GEAR_FILE.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            items = [it for it in (raw.get("items") or []) if isinstance(it, dict)]
    except (OSError, ValueError):
        items = []
    gear = (m.setdefault("extras", {}) or {}).setdefault("gear", {})
    if not isinstance(gear, dict):
        gear = {}
        m["extras"]["gear"] = gear
    if items:
        gear["items"] = items
    base = gear.get("items") or []
    if base:
        gear["items"] = gear_meta.annotate(base, gear_meta.load(GEAR_META_FILE))


def _saved_template_selection() -> list[str]:





    from .config import PROMPT_TEMPLATES_FILE, PROMPTS_DIR
    try:
        raw = json.loads(PROMPT_TEMPLATES_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    names = raw.get("templates") if isinstance(raw, dict) else None
    if not isinstance(names, list):
        return []
    try:
        alive = {p.stem for p in Path(PROMPTS_DIR).glob("*.md")}
    except OSError:
        alive = set()
    out: list[str] = []
    for n in names:
        stem = str(n).strip()
        stem = stem[:-3] if stem.endswith(".md") else stem
        if stem in alive and stem not in out:
            out.append(stem)
    return out


def _prune_stale_outputs(out_dir: Path, keep: set[str]) -> None:









    if not keep:
        return
    from .config import PROMPTS_DIR
    try:
        stems = {p.stem for p in Path(PROMPTS_DIR).glob("*.md")}
    except OSError:
        stems = set()
    gone: list[str] = []
    for p in sorted(out_dir.glob("*.md")):
        if p.name in keep:
            continue
        if p.name != "prompt.md" and p.stem not in stems:
            continue
        try:
            p.unlink()
            gone.append(p.name)
        except OSError:
            pass
    if gone:
        print(f"🧹 清掉没勾选/重复的旧产物：{'、'.join(gone)}")


def shoe_catalog() -> list[str]:

    try:
        raw = json.loads(GEAR_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    items = raw.get("items") if isinstance(raw, dict) else None
    return [str(it.get("name")).strip() for it in items or []
            if isinstance(it, dict) and str(it.get("name") or "").strip()]





_STOP = object()


def ask(prompt: str, default: str = "", cast=str, choices: list[str] | None = None,
        allow_free: bool = False, empty_ends: bool = False):

    hint = f" [{'/'.join(choices)}]" if choices else ""
    default_hint = f"({default})" if default != "" else ""
    while True:
        try:
            raw = input(f"  {prompt}{hint}{default_hint}: ").strip()
        except EOFError:
            return _STOP if empty_ends else (cast(default) if default != "" else None)
        if not raw:
            if empty_ends:
                return _STOP
            if default == "":
                return None
            raw = default
        if choices:
            if raw.isdigit() and 1 <= int(raw) <= len(choices):
                return choices[int(raw) - 1]
            if raw in choices:
                return raw
            if allow_free:
                return raw
            print(f"    ⚠️ 请输入 1-{len(choices)} 或选项原文（也可以直接写部位名）")
            continue
        try:
            return cast(raw)
        except (TypeError, ValueError):
            if allow_free:
                return raw
            print("    ⚠️ 输入格式不对，重试")


def ask_soreness() -> list[dict[str, Any]]:

    print("  肌肉 / 关节（可录多条，直接回车结束）")
    print("    类型：1 DOMS｜2 刺痛｜3 紧绷（也可直接写文字，如 酸胀）")
    out: list[dict[str, Any]] = []
    while True:
        n = len(out) + 1
        t = ask(f"  第 {n} 条 · 类型（回车结束）", choices=SORE_TYPES,
                allow_free=True, empty_ends=True)
        if t is _STOP:
            break
        part = ask(f"  第 {n} 条 · 部位（自由文本，如 左跟腱 / 大腿前侧）", "")
        if not part:
            print("    ⚠️ 部位必填，本条作废")
            continue
        score = ask(f"  第 {n} 条 · 分值 1-10", "3", int)
        if score is None:
            score = 3
        out.append({"type": t, "part": part, "score": max(1, min(10, score))})
    return out


def ask_subjective() -> dict[str, Any]:
    print("\n" + "─" * 58)
    print("主观状态补充（回车 = 用默认值 / 结束录入）")
    print("─" * 58)
    minutes = ask("今日可用时间（分钟）", "60", int)
    slot = ask("大致时间段（清早 / 下午4~6点 / 傍晚，可留空）", "", allow_free=True)
    venue = ask("场地", "操场", choices=["操场", "公路", "校园", "跑步机", "室内"],
                allow_free=True)
    rpe = ask("昨日训练 RPE（1-10）", "5", int)
    if rpe is not None:
        rpe = max(1, min(10, rpe))

    soreness = ask_soreness()

    energy = ask("今早精力（1-5）", "3", int)
    abnormal = ask("食欲下降 / 莫名烦躁（y/n）", "n", choices=["n", "y"])
    cat = shoe_catalog()
    if cat:
        print(f"  鞋柜（在役 {len(cat)} 双）：{'、'.join(cat)}")
    shoes = ask("今天手里有哪些鞋（写型号，顿号分隔）", "", allow_free=True)
    weather = ask("地点（城市 / 区，模型据此自己查天气预报）", "")
    note = ask("其他补充（伤病 / 状态 / 想练什么，可留空）", "", allow_free=True)

    return {
        "minutes": minutes,
        "time_slot": slot or "",
        "venue": venue,
        "rpe_yesterday": rpe,
        "soreness": soreness,
        "energy": energy,
        "abnormal_signal": abnormal == "y",
        "shoes": norm_shoes(shoes),
        "weather": weather or "",
        "note": note or "",
    }





def flags(m: dict[str, Any], s: dict[str, Any] | None) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []

    def add(level: str, msg: str, tag: str | None = None) -> None:
        item = {"level": level, "msg": msg}
        if tag:
            item["tag"] = tag
        out.append(item)

    load = m.get("load") or {}
    acwr = load.get("acwr")
    if acwr is not None:
        if acwr >= 1.5:
            add("high", f"ACWR {acwr} 偏高（>1.5），急性负荷远超慢性负荷，今天不宜加量或上强度")
        elif acwr >= 1.3:
            add("mid", f"ACWR {acwr} 处于警戒区（1.3-1.5），强度课可保留但不要再叠加距离")
        elif acwr <= 0.8:
            add("info", f"ACWR {acwr} 偏低（<0.8），记录采集时点并结合完整周判断，不单凭晨间值调整训练")

    rhr = m.get("rhr") or {}
    if rhr.get("delta") is not None:
        if rhr["delta"] >= 5 or (rhr.get("delta_sigma") or 0) >= 1.5:
            add("high", f"RHR 比 28 天基线高 {rhr['delta']} bpm（{rhr.get('delta_sigma')}σ），恢复不足或应激")
        elif rhr["delta"] >= 3:
            add("mid", f"RHR 比基线高 {rhr['delta']} bpm，留意隐性疲劳")

    hrv = m.get("hrv") or {}
    if hrv.get("last_night") and hrv.get("baseline_low"):
        if hrv["last_night"] < hrv["baseline_low"]:
            add("high", f"夜间 HRV {hrv['last_night']} 低于基线下限 {hrv['baseline_low']}，交感张力偏高")

    sleep = m.get("sleep") or {}
    score = sleep.get("score")
    if score is not None:
        if score < 60:
            add("high", f"睡眠评分 {score}，睡眠债明显，强度课建议推迟")
        elif score < 75:
            add("mid", f"睡眠评分 {score}，恢复一般")
    if (sleep.get("hours") or 99) < 6.5:
        add("mid", f"睡眠 {sleep.get('hours')} h，不足 6.5 h")

    if s:
        sores = norm_soreness(s.get("soreness"))
        if s.get("doms") is not None:
            sores = [*sores, {"part": "整体", "type": "DOMS", "score": s["doms"]}]
        veto: list[str] = []

        for so in sores:
            t = str(so.get("type") or "").strip()
            part = so.get("part") or "—"
            sc = so.get("score") or 0
            up = t.upper()
            is_sting = "刺痛" in t or "针扎" in t or "锐痛" in t or "sting" in up.lower()
            is_tight = "紧" in t or "张力" in t
            is_doms = "DOMS" in up or "酸" in t

            if is_sting:
                veto.append(f"{part} 刺痛 {sc}/10")
            elif is_tight and sc >= 3:
                veto.append(f"{part} 紧绷 {sc}/10")
            elif is_doms and sc >= 6:
                veto.append(f"{part} DOMS {sc}/10")
            elif is_doms and sc >= 3:
                add("info", f"{part}：DOMS {sc}/10，可做长距离有氧、稳态或可控阈值，暂缓超高强度")
            elif is_doms:
                add("info", f"{part}：DOMS {sc}/10，热身正常时可排超高强度")
            elif is_tight:
                add("info", f"{part}：紧绷 {sc}/10，注意热身")
            else:
                add("info", f"{part}：{t} {sc}/10")

        y_load = load.get("yesterday_load")
        if y_load is None:
            y_load = sum((r.get("training_load") or 0)
                         for r in (m.get("recent_runs") or [])
                         if r.get("age_days") == 1) or None
        rpe = s.get("rpe_yesterday") or 0

        if veto:
            msg = f"肌肉关节状态：{'、'.join(veto)}。当天安排放松慢跑或休息。"
            add("high", msg, tag="veto")

        if rpe >= 8:
            add("mid", f"昨日 RPE {rpe}，主观负荷高")
        if (y_load or 0) >= 150:


            add("mid", f"昨日负荷 {y_load}（≥150），今天不宜再叠加强度")
        if (s.get("energy") or 5) <= 2:
            add("mid", f"今早精力 {s.get('energy')}/5，偏低")
        if s.get("abnormal_signal"):
            add("high", "出现食欲下降/莫名烦躁，属过度训练早期信号，今天建议降级")
        if (s.get("minutes") or 60) < 30:
            add("info", f"仅 {s.get('minutes')} 分钟，课表需压到可执行范围内")

    return out


def append_log(day: date, s: dict[str, Any], m: dict[str, Any]) -> None:

    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    sore_txt = history.trend_line(s, limit=None)
    block = f"""## {day} {WEEKDAY_CN[day.weekday()]}

- 可用时间 {s.get('minutes')} min{('（' + s['time_slot'] + '）') if s.get('time_slot') else ''}｜场地 {s.get('venue')}｜鞋 {shoes_txt(s.get('shoes'))}
- 昨日 RPE {s.get('rpe_yesterday')}/10｜精力 {s.get('energy')}/5｜异常信号 {'有' if s.get('abnormal_signal') else '无'}
- 肌肉关节：{sore_txt}
- 客观：睡眠 {m['sleep'].get('hours')} h（{m['sleep'].get('score')}）｜RHR {m['rhr'].get('last_night')}（{m['rhr'].get('delta')}）｜HRV {m['hrv'].get('last_night')}｜ACWR {m['load'].get('acwr')}
- 地点：{s.get('weather') or '—'}{('｜补充：' + s['note']) if s.get('note') else ''}
"""
    head = "# 主观反馈日志\n\n"
    text = LOG_FILE.read_text(encoding="utf-8") if LOG_FILE.is_file() else ""
    if not text.strip():
        text = head
    marker = f"## {day} {WEEKDAY_CN[day.weekday()]}"
    if marker in text:
        text = re.sub(re.escape(marker) + r"\n.*?(?=\n## |\Z)", "", text, flags=re.S)
    text = text.rstrip() + "\n\n"
    LOG_FILE.write_text(text + block, encoding="utf-8")





def _restore_splits(m: dict[str, Any], src: Path) -> None:






    try:
        merged = json.loads(src.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    pool = [r for r in (merged.get("runs") or []) if r.get("splits")]
    if not pool:
        return
    for r in m.get("recent_runs") or []:
        if r.get("splits"):
            continue
        rid = r.get("id")
        known_ids = [x for x in pool if rid is not None and str(x.get("id")) == str(rid)]
        if len(known_ids) > 1:
            known_ids = [x for x in known_ids if x.get("start") == r.get("start")]
        full = known_ids[0] if len(known_ids) == 1 else None
        if full is None and r.get("start"):
            cand = [x for x in pool
                    if x.get("date") == r.get("date")
                    and x.get("start") == r.get("start")
                    and abs((x.get("km") or 0) - (r.get("km") or 0)) < 0.2]
            full = cand[0] if len(cand) == 1 else None
        if full:
            r["splits"] = full["splits"]
            r["splits_summary"] = r.get("splits_summary") or full.get("splits_summary")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Garmin 每日训练简报")
    ap.add_argument("--no-input", action="store_true", help="跳过交互提问（定时任务用）")
    ap.add_argument("--login", action="store_true", help="强制重新登录")
    ap.add_argument("--headed", action="store_true", help="登录时显示浏览器（排查验证码）")
    ap.add_argument("--days", type=int, default=28, help="负荷统计窗口，默认 28 天")
    ap.add_argument("--render-only", metavar="BRIEF_JSON", help="用已有 brief.json 重新渲染")
    ap.add_argument("--today", action="store_true", help="重渲染时用系统日期排课")
    models = ap.add_mutually_exclusive_group()
    models.add_argument("--sync-only", action="store_true", help="更新训练快照和指标")
    from .coach import PROVIDERS
    models.add_argument("--coach", choices=tuple(PROVIDERS), help="调用模型生成所选训练建议")
    models.add_argument("--deepseek-week", action="store_true", help="额外用 DeepSeek Flash 排下一周并复算")
    ap.add_argument("--input", metavar="ANSWER_JSON",
                    help="从 JSON 读主观数据（GUI 用），而不是终端提问")
    ap.add_argument("--no-clipboard", action="store_true", help="不写剪贴板")
    ap.add_argument("--templates", metavar="A,B",
                    help="只渲染指定模板（文件名/前缀，逗号分隔；如 01,03 或 "
                         "01_daily_plan）。缺省按 GUI 勾选（.state/prompt_templates.json），"
                         "没勾过则全部渲染")
    ap.add_argument("--out", default=str(Path.cwd().parent / "output"),
                    help="输出根目录（默认项目内 output/）")
    args = ap.parse_args(argv)

    from .config import OUTPUT_DIR
    if args.out == str(Path.cwd().parent / "output") or args.out == "output":
        args.out = str(OUTPUT_DIR)

    day = date.today()
    snapshot_day = day
    profile = load_profile()
    race = next_race(profile)
    pbs = (profile.get("performance") or {}).get("pbs") or {}
    ot_rows: list[dict[str, Any]] = []

    if args.render_only:





        src = Path(args.render_only)
        if args.render_only in ("latest", "auto"):
            src = OUTPUT_DIR
        if src.is_dir() and (src / "brief.json").is_file():
            src = src / "brief.json"
        if not src.exists():
            print("❌ 快照路径不存在，请核对 --render-only 参数。")
            return 2
        if src.is_dir():
            root = src
            cands = sorted(
                [d for d in root.iterdir() if d.is_dir()
                 and (d / "brief.json").is_file()],
                key=lambda d: d.name, reverse=True)
            if not cands:
                print("❌ 没找到任何 brief.json（output/ 下还没有生成过简报）")
                return 2
            src = cands[0] / "brief.json"
            print(f"📂 用最近一天：{cands[0].name}")
        try:
            data = json.loads(src.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            print("❌ 无法读取训练简报快照。")
            return 2
        required = {"sleep", "hrv", "rhr", "load", "volume", "dynamics", "efficiency", "intensity", "status"}
        if (not isinstance(data, dict) or not isinstance(data.get("objective"), dict)
                or not required.issubset(data["objective"])):
            print("❌ 快照缺少训练指标，请指定简报生成的 brief.json。")
            return 2
        m = data["objective"]



        if args.input:
            s = json.loads(Path(args.input).read_text(encoding="utf-8"))
            print(f"📝 主观数据用 --input 覆盖：{Path(args.input).name}")
        else:
            s = data.get("subjective")

        try:
            snapshot_day = date.fromisoformat(str(data.get("snapshot_date") or data.get("date") or ""))
            if not args.today:
                day = date.fromisoformat(str(data.get("date") or ""))
        except (ValueError, TypeError):
            day = date.today()
        race = next_race(profile, day)
        if args.input and "post_run" not in s:
            saved_subjective = data.get("subjective") or {}
            if saved_subjective.get("post_run"):
                s["post_run"] = saved_subjective["post_run"]
        data_dir = src.parent
        if not (data_dir / "runs_merged.json").is_file() and data_dir.name != snapshot_day.isoformat():
            data_dir = data_dir.parent / snapshot_day.isoformat()
        _restore_splits(m, data_dir / "runs_merged.json")
        for folder in dict.fromkeys((src.parent, data_dir, src.parent.parent / snapshot_day.isoformat())):
            path = folder / "sb_splits.json"
            if not path.is_file():
                continue
            try:
                cached = json.loads(path.read_text(encoding="utf-8")).get("items")
            except (OSError, ValueError, AttributeError):
                continue
            if isinstance(cached, dict) and cached:
                m["_sb_splits"] = cached
                print(f"🏅 本地赛季最佳分段：{len(cached)} 项（{path.parent.name}）")
                break


        run_notes.apply(m.get("recent_runs") or [],
                        run_notes.load(RUN_NOTES_FILE))
        if s:
            s["soreness"] = norm_soreness(s.get("soreness"))
            s["shoes"] = norm_shoes(s.get("shoes"))
        fl = flags(m, s)
    else:
        from . import auth
        try:
            client = auth.ensure_client(force_login=args.login, headed=args.headed)
        except auth.AuthError as e:
            print(f"\n❌ 登录没成功：{e}")
            return 2
        print()
        pref = (profile.get("performance") or {}).get("pace_ref") or {}
        e_sec = pace_sec_of(pref.get("E"))
        m_sec = pace_sec_of(pref.get("M"))
        m = gm.collect(client, lookback=args.days, e_pace_sec=e_sec, m_pace_sec=m_sec,
                       pbs=pbs)
        ot_rows, _ot_stat = others.collect(client, days=28, today=day, verbose=True)
        raw_runs = m.get("_runs_raw_14d") or []
        big = [r for r in raw_runs if (r.get("km") or 0) >= 2]
        main_run = max(big, key=lambda r: r["km"]) if big else None
        hrr_run = next((r for r in raw_runs if r.get("date") != day.isoformat()),
                       raw_runs[0] if raw_runs else None)
        try:
            m["extras"] = extras_mod.collect(
                client, client.display_name, day,
                strength_acts=m.get("_strength_acts_28d") or [],
                main_run=main_run, hrr_run=hrr_run, pbs=pbs, days=28, verbose=True)
        except Exception as e:
            m["extras"] = {}
            print(f"⚠️ 补充数据采集失败（不影响主流程）：{type(e).__name__} {e}")
        if args.no_input:
            s = None
        elif args.input:
            s = json.loads(Path(args.input).read_text(encoding="utf-8"))
            s["soreness"] = norm_soreness(s.get("soreness"))
            s["shoes"] = norm_shoes(s.get("shoes"))
        else:
            s = ask_subjective()
        fl = flags(m, s)

    out_dir = Path(args.out) / day.isoformat()
    out_dir.mkdir(parents=True, exist_ok=True)
    if snapshot_day != day:
        m["objective_snapshot_date"] = snapshot_day.isoformat()
        print(f"计划日期 {day}，Garmin 客观快照 {snapshot_day}。", flush=True)

    if ot_rows:
        ot_file = others.snapshot(ot_rows, out_dir)
        if ot_file:
            print(f"📄 参考数据：{ot_file.name}（{len(ot_rows)} 天，不进 Prompt）")
        m["others_digest"] = others.digest(ot_rows)



    place = (s or {}).get("weather") or ""
    used_fallback = False
    if not place:
        loc = next((str(r.get("location")) for r in (m.get("recent_runs") or [])
                    if r.get("location")), "")
        if loc:
            place, used_fallback = loc, True
    if place:
        slot = (s or {}).get("time_slot")
        wx = (weather.cached(place, day, slot) if args.render_only
              else weather.fetch(place, day, slot, verbose=True))
        wx = dict(wx or {})
        wx["used_fallback"] = used_fallback
        m["weather"] = wx


    if s and not args.render_only:
        history.save(day, s)
    m["subjective_trend"] = history.recent(7, day)




    if args.render_only:
        sb_file = None
    else:
        save_runs(out_dir, m)
        sb_file = save_sb_splits(out_dir, m)
    if sb_file:
        print(f"🏅 赛季最佳分段：{sb_file.name}")
    refresh_gear(m)
    m.pop("_runs_raw_14d", None)
    m.pop("_strength_acts_28d", None)




    only = [t for t in (args.templates or "").split(",") if t.strip()]
    if args.coach and not only:
        from .coach import TASKS
        only = list(TASKS)
    if only:
        src = "命令行 --templates"
    else:
        only = _saved_template_selection()
        src = "GUI 勾选"
    only = only or None
    if only and not args.deepseek_week and not args.sync_only:
        print(f"🎯 模板来源：{src}，生成 {len(only)} 份：{'、'.join(only)}")
    from .plans import review
    m['plan_review'] = review(out_dir.parent, day, m)
    tomorrow_plan = out_dir.parent / "plans" / f"{day + timedelta(days=1)}.md"
    m["tomorrow_confirmed_plan"] = (
        tomorrow_plan.read_text(encoding="utf-8").strip() if tomorrow_plan.is_file() else ""
    )
    if args.deepseek_week:
        from .weekly import generate
        week_prompt = weekly_context(m, s, fl, profile, race, day)
        try:
            lt_pace = ((m.get("extras") or {}).get("facts") or {}).get("lt_pace")
            sb_5k = ((m.get("season_bests") or {}).get("items") or {}).get("5000") or {}
            path = generate(week_prompt, profile, s, day, out_dir, metrics=m, lt_pace=lt_pace,
                            sb_5k_pace=sb_5k.get("pace_sec") if sb_5k.get("valid") else None)
        except (ValueError, OSError) as exc:
            print(f"DeepSeek 周计划生成失败：{exc}", flush=True)
            return 2
        print(f"DeepSeek 周计划：{path}", flush=True)
        return 0
    rendered = [] if args.sync_only else render_all(m, s, fl, profile, race, day, only=only,
                          data_dir=data_dir if args.render_only else out_dir)
    prompt = ""
    for name, text in rendered:
        out_file = out_dir / name
        out_file.write_text(text, encoding="utf-8")
        print(f"📄 生成 Prompt：{out_file.name}（{len(text)} 字）")
        if name == "01_daily_plan.md":
            prompt = text

    clip = prompt or (rendered[0][1] if rendered else "")
    if not args.coach and not args.sync_only:
        _prune_stale_outputs(out_dir, {name for name, _ in rendered})
    if len(prompt) > 5000:
        print(f"⚠️ Prompt {len(prompt)} 字符，超出 5000 预算——先看「补充」和分段块")

    ((m.get("extras") or {}).get("run_details") or {}).pop("series", None)



    thin = dict(m)
    thin.pop("_sb_splits", None)
    thin["recent_runs"] = [
        {**{k: v for k, v in r.items() if k != "splits"},
         "splits_n": len(r.get("splits") or [])}
        for r in (m.get("recent_runs") or [])
    ]
    (out_dir / "brief.json").write_text(json.dumps({
        "date": day.isoformat(),
        "snapshot_date": snapshot_day.isoformat(),
        "objective": thin,
        "subjective": s,
        "flags": fl,
        "profile_snapshot": {"phase": (profile.get("goals") or {}).get("phase"),
                             "race": race, "pbs": pbs},
        "prompt_chars": len(prompt),
    }, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


    if s and not args.render_only:
        append_log(day, s, m)

    if args.sync_only:
        print(f"✅ 已更新 {day} 训练简报")
        return 0
    if args.coach:
        from .coach import generate_answers
        try:
            return generate_answers(args.coach, rendered, day, snapshot_day, out_dir, profile, s, m)
        except (OSError, ValueError) as exc:
            print(f"❌ 教练生成失败：{exc}", flush=True)
            return 3

    if not args.no_clipboard:
        try:
            import pyperclip
            pyperclip.copy(clip)
            print(f"📋 Prompt 已复制到剪贴板（{len(clip)} 字）")
        except Exception as e:
            first = rendered[0][0] if rendered else "prompt.md"
            print(f"⚠️ 剪贴板写入失败（{e}），Prompt 已存到 {out_dir / first}")

    if rendered:
        names = "、".join(name for name, _ in rendered)
        print(f"\n✅ 已生成 {len(rendered)} 个文件：{names} → {out_dir}")
        source_dir = data_dir if args.render_only else out_dir
        print("📎 给 AI 的参考文件：")
        if any(name.startswith(("01_", "02_", "04_", "05_")) for name, _ in rendered):
            print("   今日／明日／周计划与跑后复盘：首次发送对应的 Prompt 即可。")
        if any(name.startswith("03_") for name, _ in rendered):
            print("   周期判断：建议首次同时给近 28 天跑量和恢复趋势文件。")
            for filename in ("runs_slim.json", "others_28d.json"):
                path = source_dir / filename
                print(f"     {path}" if path.is_file() else f"     缺少 {filename}，周期判断先用 Prompt 摘要。")
        for filename, purpose in (("runs_merged.json", "分段、路线或单课细节"),
                                  ("sb_splits.json", "比赛分段和配速校准")):
            path = source_dir / filename
            if path.is_file():
                print(f"   微调时按需补充（{purpose}）：{path}")
    else:
        print("\n⚠️ 没有匹配到任何模板，output 里什么都没写")
    if fl:
        print("⚑ 预警：")
        for f in fl:
            mark = {"high": "🔴", "mid": "🟡", "info": "🔵"}.get(f["level"], "·")
            print(f"   {mark} {f['msg']}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n已中断")
        sys.exit(130)
