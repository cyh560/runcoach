from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from .client import (GarminClient, find_cookie_file, g, km_float, log,
                     parse_cookie_text, round_or_none, ts_to_str)


PR_LABELS = {
    "pr.label.1k.run": "1公里",
    "pr.label.1mile.run": "1英里",
    "pr.label.5k.run": "5公里",
    "pr.label.10k.run": "10公里",
    "pr.label.half.marathon": "半程马拉松",
    "pr.label.full.marathon": "马拉松",
    "pr.label.farthest.run": "最长跑步纪录",
    "pr.label.farthest.cycle": "最长骑行纪录",
    "pr.label.max.elev": "最大累计爬升",
    "pr.label.max.power": "最大功率",
    "pr.label.40k.cycle": "40公里骑行",
    "pr.label.steps.best.day": "单日最多步数",
    "pr.label.steps.best.week": "单周最多步数",
    "pr.label.steps.best.month": "单月最多步数",
    "pr.label.steps.longest.streak": "最长连续达标天数",
    "pr.label.steps.current.streak": "当前连续达标天数",
    "pr.label.longest.poolswim": "最长泳池游泳",
    "pr.label.farthest.swim": "最长游泳纪录",
    "pr.label.farthest.poolswim": "最长泳池游泳纪录",
    "pr.label.longest.ride": "最长骑行",
    "pr.label.longest.run": "最长跑步",
    "pr.label.max.rep.weight.deadlift": "最大重量（硬拉）",
    "pr.label.max.rep.weight.bench.press": "最大重量（卧推）",
    "pr.label.max.rep.weight.squat": "最大重量（深蹲）",
    "pr.label.max.rep.weight.dumbbell.row": "最大重量（哑铃划船）",
    "pr.label.max.rep.weight.pull.up": "最大重量（引体向上）",
}


STRENGTH_CN = {
    "max rep weight deadlift": "最大重量（硬拉）",
    "max rep weight squat": "最大重量（深蹲）",
    "max rep weight bench press": "最大重量（卧推）",
    "max rep weight overhead press": "最大重量（过头推举）",
    "max rep weight row": "最大重量（杠铃划船）",
    "max rep weight barbell biceps curl": "最大重量（杠铃弯举）",
    "max rep weight dumbbell squat": "最大重量（哑铃深蹲）",
    "max rep weight dumbbell row": "最大重量（哑铃划船）",
    "max rep weight dumbbell deadlift": "最大重量（哑铃硬拉）",
    "max rep weight dumbbell biceps curl": "最大重量（哑铃弯举）",
    "max rep weight dumbbell bench press": "最大重量（哑铃卧推）",
    "max rep weight overhead dumbbell press": "最大重量（哑铃过头推举）",
    "max rep weight pull up": "最大重量（引体向上）",
    "max rep weight chin up": "最大重量（反手引体）",
    "max rep weight leg press": "最大重量（腿举）",
}


ACTIVITY_CN = {
    "running": "跑步", "trail_running": "越野跑", "treadmill_running": "跑步机",
    "cycling": "骑行", "road_biking": "公路骑行", "mountain_biking": "山地骑行",
    "indoor_cycling": "室内骑行", "gravel_cycling": "砾石路骑行", "cyclocross": "公路越野",
    "e_bike_fitness": "电动自行车", "e_bike_mountain": "电动山地车",
    "walking": "步行", "hiking": "徒步", "swimming": "游泳",
    "lap_swimming": "泳池游泳", "open_water_swimming": "公开水域游泳",
    "strength_training": "力量训练", "cardio": "有氧", "yoga": "瑜伽",
    "other": "其他", "uncategorized": "未分类",
}


SPORT_ORDER = {"running": 0, "cycling": 1, "swimming": 2, "steps": 3, "strength": 4}


PR_DISTANCE_LABELS = {"最长跑步纪录", "最长骑行纪录", "最长游泳纪录", "最长泳池游泳纪录",
                      "最长游泳", "最长泳池游泳", "最长骑行", "最长跑步"}

PR_TIME_LABELS = {"1公里", "1英里", "5公里", "10公里", "半程马拉松", "马拉松", "40公里骑行"}

PR_COUNT_LABELS = {"单日最多步数", "单周最多步数", "单月最多步数",
                   "最长连续达标天数", "当前连续达标天数"}





def fetch_daily(client: GarminClient, day: date) -> dict[str, Any]:
    dn, d = client.display_name, day.isoformat()
    summary = client.get(f"/usersummary-service/usersummary/daily/{dn}", {"calendarDate": d})
    sleep = client.get(f"/wellness-service/wellness/dailySleepData/{dn}",
                       {"date": d, "nonSleepBufferMinutes": 60})
    return {"date": d, "summary": summary or {}, "sleep": sleep or {}}


def fetch_weight(client: GarminClient, start: date, end: date) -> dict[str, Any]:

    data = client.get(f"/weight-service/weight/range/{start.isoformat()}/{end.isoformat()}")
    return data or {}


def fetch_favorites(client: GarminClient, limit: int = 50, max_pages: int = 40) -> list[dict]:
    out: list[dict] = []
    seen: set[int] = set()
    for page in range(max_pages):
        data = client.get("/activitylist-service/activities/favorite",
                          {"start": page * limit, "limit": limit})
        if not data:
            break
        items = data.get("activityList") or []
        if not items:
            break
        for it in items:
            aid = it.get("activityId")
            if aid in seen:
                continue
            seen.add(aid)
            out.append(it)
        log(f"   收藏活动：已取 {len(out)} 条")
        if len(items) < limit:
            break
    return out


def fetch_personal_records(client: GarminClient) -> tuple[list[dict], dict[int, str]]:
    dn = client.display_name
    prs = client.get(f"/personalrecord-service/personalrecord/prs/{dn}",
                     {"includeHistory": "true"}) or []
    types = client.get(f"/personalrecord-service/personalrecordtype/prtypes/{dn}") or []
    label_map: dict[int, str] = {}
    for t in types:
        key = t.get("key", "")
        norm = _norm_key(key)
        label_map[t.get("id")] = PR_LABELS.get(key) or STRENGTH_CN.get(norm) or norm
    return (prs if isinstance(prs, list) else []), label_map


def _norm_key(key: str) -> str:
    import re
    return re.sub(r"[._]+", " ", key.lower().replace("pr.label.", "")).strip()





def build_daily_rows(days_data: list[dict], weight: dict) -> list[dict]:
    weight_by_day: dict[str, dict] = {}
    for s in (weight or {}).get("dailyWeightSummaries") or []:
        latest = s.get("latestWeight") or {}
        if s.get("summaryDate"):
            weight_by_day[s["summaryDate"]] = latest

    rows = []
    for item in days_data:
        d = item["date"]
        s = item.get("summary") or {}
        sl = g(item, "sleep", "dailySleepDTO", default={}) or {}
        w = weight_by_day.get(d, {})

        sleep_h = lambda sec: round_or_none((sec or 0) / 3600, 2) if sec else None
        rows.append({
            "日期": d,
            "步数": s.get("totalSteps"),
            "距离_公里": round_or_none((s.get("totalDistanceMeters") or 0) / 1000, 2),
            "总消耗_千卡": round_or_none(s.get("totalKilocalories")),
            "活动消耗_千卡": round_or_none(s.get("activeKilocalories")),
            "基础代谢_千卡": round_or_none(s.get("bmrKilocalories")),
            "爬楼层数": s.get("floorsAscended"),
            "中高强度_分钟": ((s.get("moderateIntensityMinutes") or 0) + (s.get("vigorousIntensityMinutes") or 0)
                          if any(s.get(k) is not None for k in ("moderateIntensityMinutes", "vigorousIntensityMinutes"))
                          else None),
            "静息心率": s.get("restingHeartRate"),
            "最低心率": s.get("minHeartRate"),
            "最高心率": s.get("maxHeartRate"),
            "平均压力": s.get("averageStressLevel"),
            "最高压力": s.get("maxStressLevel"),
            "压力等级": s.get("stressQualifier"),
            "身体电量最高": s.get("bodyBatteryHighestValue"),
            "身体电量最低": s.get("bodyBatteryLowestValue"),
            "身体电量_醒来": s.get("bodyBatteryAtWakeTime"),
            "血氧_平均": round_or_none(s.get("averageSpo2"), 0),
            "呼吸_平均": round_or_none(s.get("avgWakingRespirationValue"), 1),
            "睡眠_总时长_h": sleep_h(sl.get("sleepTimeSeconds")),
            "睡眠_深睡_h": sleep_h(sl.get("deepSleepSeconds")),
            "睡眠_浅睡_h": sleep_h(sl.get("lightSleepSeconds")),
            "睡眠_REM_h": sleep_h(sl.get("remSleepSeconds")),
            "睡眠_清醒_h": sleep_h(sl.get("awakeSleepSeconds")),
            "睡眠评分": g(sl, "sleepScores", "overall", "value"),
            "睡眠_平均心率": sl.get("avgHeartRate"),
            "睡眠_平均压力": sl.get("avgSleepStress"),
            "睡眠_平均呼吸": round_or_none(sl.get("averageRespirationValue"), 1),
            "入睡时间": ts_to_str(sl.get("sleepStartTimestampLocal")),
            "起床时间": ts_to_str(sl.get("sleepEndTimestampLocal")),
            "体重_公斤": km_float(w.get("weight")) or None,
            "BMI": round_or_none(w.get("bmi")),
            "体脂率_%": round_or_none(w.get("bodyFat")),
            "肌肉量_公斤": km_float(w.get("muscleMass")),
        })
    return rows


def build_favorite_rows(items: list[dict]) -> list[dict]:
    rows = []
    for a in items:
        dist_km = round_or_none((a.get("distance") or 0) / 1000, 2)
        dur_min = round_or_none((a.get("duration") or 0) / 60, 1)
        pace = None
        if a.get("distance") and a.get("duration"):
            sec_per_km = a["duration"] / (a["distance"] / 1000)
            pace = f"{int(sec_per_km // 60)}:{int(sec_per_km % 60):02d}"
        rows.append({
            "活动ID": a.get("activityId"),
            "名称": a.get("activityName"),
            "类型": ACTIVITY_CN.get(g(a, "activityType", "typeKey"), g(a, "activityType", "typeKey")),
            "开始时间": a.get("startTimeLocal"),
            "距离_公里": dist_km,
            "时长_分钟": dur_min,
            "配速_分秒每公里": pace,
            "平均心率": round_or_none(a.get("averageHR"), 0),
            "最大心率": round_or_none(a.get("maxHR"), 0),
            "卡路里": round_or_none(a.get("calories"), 0),
            "累计爬升_米": round_or_none(a.get("elevationGain")),
            "平均步频": round_or_none(a.get("averageRunningCadenceInStepsPerMinute"), 0),
            "训练效果": round_or_none(a.get("aerobicTrainingEffect"), 1),
        })
    return rows


def fmt_seconds(sec: Any) -> str:
    try:
        sec = float(sec)
    except (TypeError, ValueError):
        return "-"
    h, rem = divmod(int(round(sec)), 3600)
    m, s_ = divmod(rem, 60)
    return f"{h}:{m:02d}:{s_:02d}" if h else f"{m}:{s_:02d}"


def build_pr_rows(prs: list[dict], label_map: dict[int, str]) -> list[dict]:

    best: dict[Any, dict] = {}
    for p in prs:
        if str(p.get("status", "")).upper() != "ACCEPTED":
            continue
        tid = p.get("typeId")
        stamp = p.get("actStartDateTimeLocalFormatted") or p.get("activityStartDateTimeLocalFormatted") or ""
        cur = best.get(tid)
        if cur is None or str(stamp) > str(cur.get("actStartDateTimeLocalFormatted")
                                          or cur.get("activityStartDateTimeLocalFormatted") or ""):
            best[tid] = p

    def fmt_value(key: str, val: Any) -> str:
        if val is None:
            return "-"
        if key in PR_TIME_LABELS:
            return fmt_seconds(val)
        try:
            num = float(val)
        except (TypeError, ValueError):
            return str(val)
        if key in PR_DISTANCE_LABELS:
            return f"{num / 1000:.2f} 公里"
        if key in PR_COUNT_LABELS:
            return f"{int(round(num)):,}"
        if "爬升" in key or "下降" in key:
            return f"{num:.0f} 米"
        if "功率" in key:
            return f"{num:.0f} 瓦"
        if "重量" in key:
            return f"{num / 1000:.1f} 公斤"
        return f"{num:g}"

    rows = []
    for tid, p in best.items():
        key = label_map.get(tid, str(tid))
        rows.append({
            "类别": key,
            "typeId": tid,
            "纪录": fmt_value(key, p.get("value")),
            "活动类型": ACTIVITY_CN.get(p.get("activityType"), p.get("activityType")),
            "活动名称": p.get("activityName") or "-",
            "日期": (p.get("actStartDateTimeLocalFormatted")
                     or p.get("activityStartDateTimeLocalFormatted") or "-")[:10],
            "活动ID": p.get("activityId"),
        })
    rows.sort(key=lambda r: (SPORT_ORDER.get(str(r["活动类型"]), 9), r["typeId"] or 0))
    return rows





def write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        path.write_text("", encoding="utf-8-sig")
        return
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        for row in rows:
            w.writerow({key: "'" + value if isinstance(value, str) and
                        value.lstrip().startswith(("=", "+", "-", "@")) else value
                        for key, value in row.items()})


def md_table(rows: list[dict], cols: list[str]) -> str:
    if not rows:
        return "（无数据）\n"
    out = ["| " + " | ".join(cols) + " |", "|" + "|".join(["---"] * len(cols)) + "|"]
    for r in rows:
        out.append("| " + " | ".join("-" if r.get(c) in (None, "") else str(r.get(c)) for c in cols) + " |")
    return "\n".join(out) + "\n"


def build_report(profile: dict, daily_rows: list[dict], fav_rows: list[dict],
                 pr_rows: list[dict], weight_note: str, out_dir: Path) -> str:
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = [
        "# Garmin 身体数据抓取报告",
        "",
        f"- 账号：{profile.get('fullName', '')}（{profile.get('userName', '')}）",
        f"- 抓取时间：{now}",
        f"- 数据区间：{daily_rows[0]['日期']} ~ {daily_rows[-1]['日期']}（{len(daily_rows)} 天）",
        "",
        "## 一、最近身体数据（每日概览）",
        "",
    ]
    cols = ["日期", "步数", "静息心率", "最高心率", "平均压力", "身体电量最高",
            "睡眠_总时长_h", "睡眠评分", "体重_公斤"]
    lines.append(md_table(daily_rows, cols))


    def total(key: str) -> float:
        return sum(r[key] for r in daily_rows if isinstance(r.get(key), (int, float)))

    def avg(key: str) -> str:
        vals = [r[key] for r in daily_rows if isinstance(r.get(key), (int, float))]
        return f"{sum(vals) / len(vals):.1f}" if vals else "-"

    lines += [
        "### 区间汇总",
        "",
        f"- 总步数：{int(total('步数')):,} 步，日均 {int(total('步数') / len(daily_rows)):,} 步",
        f"- 总距离：{total('距离_公里'):.1f} 公里",
        f"- 总消耗：{int(total('总消耗_千卡')):,} 千卡（活动消耗 {int(total('活动消耗_千卡')):,} 千卡）",
        f"- 平均静息心率：{avg('静息心率')} bpm｜平均压力：{avg('平均压力')}",
        f"- 平均睡眠：{avg('睡眠_总时长_h')} 小时｜平均睡眠评分：{avg('睡眠评分')}",
        f"- 体重：{weight_note}",
        "",
        "## 二、收藏的活动",
        "",
        f"共 {len(fav_rows)} 条。",
        "",
    ]
    lines.append(md_table(fav_rows, ["名称", "类型", "开始时间", "距离_公里", "时长_分钟",
                                     "配速_分秒每公里", "平均心率", "卡路里"]))

    lines += ["", "## 三、个人纪录", "", f"共 {len(pr_rows)} 条。", ""]
    lines.append(md_table(pr_rows, ["类别", "纪录", "活动类型", "活动名称", "日期"]))
    lines += ["", "---", "",
              f"原始 JSON：`{out_dir / 'raw'}`　明细 CSV：`{out_dir}`", ""]
    return "\n".join(lines)





def run(args) -> int:
    started = time.time()


    only = getattr(args, "only", "all")
    want_body = only in ("all", "body")
    want_fav = only in ("all", "favorites")
    want_pr = only in ("all", "records")

    from . import auth
    if args.cookie_file or auth.load_state() or auth.load_env().get("GARMIN_USERNAME"):
        try:
            client = auth.ensure_client(cookie_file=args.cookie_file)
        except auth.AuthError as exc:
            log(str(exc))
            return 1
        client.engine = args.engine
    else:
        cookie_file = find_cookie_file(None)
        client = GarminClient(parse_cookie_text(cookie_file.read_text(encoding="utf-8")),
                              engine=args.engine)
        client.bootstrap()

    today = date.today()
    days = [today - timedelta(days=i) for i in range(args.days - 1, -1, -1)] if want_body else []

    out_dir = Path(args.out) / today.isoformat()
    raw_dir = out_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)

    days_data = []
    weight = None
    weight_note = "本次未抓取"
    if want_body:
        log(f"\n① 抓取最近 {len(days)} 天身体数据（{days[0]} ~ {days[-1]}）")
        for i, d in enumerate(days, 1):
            item = fetch_daily(client, d)
            days_data.append(item)
            s = item.get("summary") or {}
            log(f"   [{i}/{len(days)}] {d}  步数={s.get('totalSteps')}  "
                f"静息心率={s.get('restingHeartRate')}  睡眠={g(item, 'sleep', 'dailySleepDTO', 'sleepTimeSeconds')}s")

        log("\n② 抓取体重/体成分（区间内可能无记录）")
        weight = fetch_weight(client, days[0], today)
        weight_note = "区间内无称重记录"

        def latest_weight(summaries: list[dict]) -> dict:

            return max(summaries, key=lambda s: str(s.get("summaryDate") or ""))

        summaries = [s for s in ((weight or {}).get("dailyWeightSummaries") or [])
                     if s.get("latestWeight")]
        if summaries:
            last = latest_weight(summaries)
            lw = last.get("latestWeight") or {}
            weight_note = (f"区间内 {len(summaries)} 次记录，"
                           f"最新 {km_float(lw.get('weight'))} 公斤（{last.get('summaryDate')}）")
        else:
            wide = fetch_weight(client, today - timedelta(days=730), today)
            wide_sum = [s for s in ((wide or {}).get("dailyWeightSummaries") or [])
                        if s.get("latestWeight")]
            if wide_sum:
                last = latest_weight(wide_sum)
                lw = last.get("latestWeight") or {}
                weight_note = (f"最近 {args.days} 天无称重；最近一次 {km_float(lw.get('weight'))}"
                               f" 公斤（{last.get('summaryDate')}）")

    favorites = {"favoriteActivities": []}
    if want_fav:
        log("\n③ 抓取收藏的活动")
        favorites = fetch_favorites(client)

    prs, label_map = [], {}
    if want_pr:
        log("\n④ 抓取个人纪录")
        prs, label_map = fetch_personal_records(client)
        log(f"   个人纪录 {len(prs)} 条")


    daily_rows = build_daily_rows(days_data, weight) if want_body else []
    fav_rows = build_favorite_rows(favorites) if want_fav else []
    pr_rows = build_pr_rows(prs, label_map) if want_pr else []



    if want_body:
        write_csv(out_dir / "daily_body_metrics.csv", daily_rows)
    if want_fav:
        write_csv(out_dir / "favorite_activities.csv", fav_rows)
    if want_pr:
        write_csv(out_dir / "personal_records.csv", pr_rows)

    if not args.no_raw:
        if want_body:
            (raw_dir / "daily.json").write_text(
                json.dumps(days_data, ensure_ascii=False, indent=1), encoding="utf-8")
            (raw_dir / "weight.json").write_text(
                json.dumps(weight, ensure_ascii=False, indent=1), encoding="utf-8")
        if want_fav:
            (raw_dir / "favorite_activities.json").write_text(
                json.dumps(favorites, ensure_ascii=False, indent=1), encoding="utf-8")
        if want_pr:
            (raw_dir / "personal_records.json").write_text(
                json.dumps({"prs": prs, "types": label_map}, ensure_ascii=False, indent=1),
                encoding="utf-8")
        (raw_dir / "profile.json").write_text(
            json.dumps(client.profile, ensure_ascii=False, indent=1), encoding="utf-8")


    if daily_rows:
        report = build_report(client.profile, daily_rows, fav_rows, pr_rows,
                              weight_note, out_dir)
        (out_dir / "report.md").write_text(report, encoding="utf-8")

    client.close()
    log(f"\n✅ 完成，用时 {time.time() - started:.1f}s")
    log(f"   目录：{out_dir.resolve()}")
    if want_body:
        log(f"   - daily_body_metrics.csv（{len(daily_rows)} 天）")
    if want_fav:
        log(f"   - favorite_activities.csv（{len(fav_rows)} 条）")
    if want_pr:
        log(f"   - personal_records.csv（{len(pr_rows)} 条）")
    if daily_rows:
        log("   - report.md")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="抓取 Garmin Connect（中国区）身体数据 / 收藏活动 / 个人纪录")
    ap.add_argument("--days", type=int, default=20, help="最近多少天的身体数据，默认 20")
    ap.add_argument("--cookie-file", help="Cookie 文件路径")
    ap.add_argument("--out", default="output", help="输出目录，默认 ./output")
    ap.add_argument("--engine", choices=["requests", "browser"], default="requests",
                    help="requests=直连（快）；browser=Playwright 页面内请求（被风控时用）")
    ap.add_argument("--no-raw", action="store_true", help="不保存原始 JSON")
    ap.add_argument("--only", choices=["all", "body", "favorites", "records"], default="all",
                    help="all=三类都抓（默认）；body=身体数据；favorites=只抓收藏活动；"
                         "records=只抓个人纪录")
    args = ap.parse_args(argv)
    if args.days < 1 or args.days > date.today().toordinal():
        ap.error("天数必须为正，且日期不能越界")
    return run(args)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n已中断")
        sys.exit(130)
