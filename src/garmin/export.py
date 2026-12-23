"""按日期导出 Garmin Connect 中国区数据，保留原始字段与逐项状态。"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import time
import zipfile
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import quote

import requests

from . import auth, catalog as cat
from .config import OUTPUT_DIR
from .collect import build_daily_rows, build_favorite_rows, write_csv

PAGE = 50
OK = {"ok", "empty", "cached"}


class StopExport(Exception):
    pass


def request(client, path, params, fmt=None):

    for attempt in range(3):
        try:
            r = client.s.get(client.api + path, params=params, timeout=(10, 60),
                             allow_redirects=False)
            code = r.status_code
        except requests.RequestException:
            code = 0
        time.sleep(client.pause)
        if code not in (0, 500, 502, 503, 504) or attempt == 2:
            break
        time.sleep(2 ** attempt)
    if not code:
        return "network_error", None
    if code == 204:
        return "empty", None
    if code != 200:
        return f"http_{code}", None
    start = r.content[:512].lstrip().lower()
    if b"<html" in start or start.startswith(b"<!doctype html"):
        return "login_page", None
    if not r.content:
        return "empty", None
    if fmt:
        if fmt == "original":
            if zipfile.is_zipfile(io.BytesIO(r.content)):
                return "ok", r.content
            if r.content[8:12] == b".FIT":
                return "ok", r.content
        elif fmt == "csv":
            if "csv" in r.headers.get("Content-Type", "").lower() and not start.startswith((b"{", b"[", b"<")):
                return "ok", r.content
        elif {"tcx": b"<trainingcenterdatabase", "gpx": b"<gpx", "kml": b"<kml"}[fmt] in start:
            return "ok", r.content
        return "invalid_file", None
    try:
        data = r.json()
    except ValueError:
        return "invalid_json", None
    if data is None or data == [] or data == {}:
        return "empty", data
    if not isinstance(data, (list, dict)):
        return "invalid_json", None
    return "ok", data


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    if isinstance(data, bytes):
        tmp.write_bytes(data)
    else:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def chunks(start, end, n=28):
    while start <= end:
        last = start + timedelta(days=min(n - 1, (end - start).days))
        yield start, last
        if last == end:
            break
        start = last + timedelta(days=1)


class Export:
    def __init__(self, client, root, start, end, groups, formats, resume=False):
        self.c = client
        self.root = root
        self.start, self.end = start, end
        self.groups, self.formats = groups, formats
        self.vars = dict(user=quote(client.display_name, safe=""), end=str(end))
        self.counts = Counter()
        self.activities = 0
        self.resume = resume
        self.reusable = set()
        self.incomplete = set()
        self.meta = dict(start=str(start), end=str(end), groups=sorted(groups),
                         formats=sorted(formats), version=1,
                         account=hashlib.sha256(client.display_name.encode()).hexdigest())
        if resume:
            if json.loads((root / "export.json").read_text("utf-8")) != self.meta:
                raise ValueError("续传目录的账号、起止日期、分组或文件格式不同")
            if (root / "manifest.csv").is_file():
                with (root / "manifest.csv").open(encoding="utf-8-sig", newline="") as f:
                    self.reusable = {r["item"] for r in csv.DictReader(f)
                                     if r.get("status") in ("ok", "cached") and r.get("file")}
        else:
            root.mkdir(parents=True, exist_ok=False)
            save(root / "export.json", self.meta)

    def note(self, key, status, file=""):
        self.counts[status] += 1
        self.writer.writerow([key, status, file])
        self.log.flush()
        if status not in OK:
            if key.startswith("pages/"):
                self.incomplete.add(key.split("/")[1])
            print(f"  {key}  {status}", flush=True)
        if status in ("http_401", "http_429", "login_page", "http_301", "http_302", "http_303", "http_307", "http_308"):
            raise StopExport(status)

    def fetch(self, key, path, params=None, fmt=None, *, cache=False):
        dest = self.root / (key + "." + (fmt or "json"))
        if cache and key in self.reusable:
            paths = [dest.with_suffix(".zip"), dest.with_suffix(".fit")] if fmt == "original" else [dest]
            for existing in paths:
                if existing.is_file() and existing.stat().st_size:
                    self.note(key, "cached", existing.relative_to(self.root).as_posix())
                    return
        status, data = request(self.c, path, params, fmt)
        if key.endswith("/details") and isinstance(data, dict):
            count, total = data.get("metricsCount"), data.get("totalMetricsCount")
            if type(count) is int and type(total) is int and total > count:
                status = "sampled_details"
        file = ""
        if data is not None:
            if fmt == "original":
                dest = dest.with_suffix(".zip" if data.startswith(b"PK") else ".fit")
            save(dest, data)
            file = dest.relative_to(self.root).as_posix()
        self.note(key, status, file)
        return data

    def batch(self, prefix, items, cache=False, **values):
        values = self.vars | values
        for name, path, params in items:
            self.fetch(f"{prefix}/{name}", path.format(**values),
                       {k: v.format(**values) for k, v in params.items()}, cache=cache)

    def pages(self, kind):
        path, id_key = cat.PAGES[kind]
        seen = set()
        offset = 0
        for page in range(1, 10001):
            key = f"pages/{kind}/{page:05}"

            status, data = request(self.c, path, {"start": offset, "limit": PAGE})
            self.note(key, status)
            if data is None:
                return
            rows = data.get("activityList") if isinstance(data, dict) else data
            if kind == "favorites" and isinstance(data, dict) and "activityList" in data and rows is None:
                return
            if not isinstance(rows, list):
                self.note(key, "invalid_page")
                return
            if not rows:
                return
            if kind == "workouts":
                save(self.root / (key + ".json"), data)
            added = 0
            older = True
            for item in rows:
                ident = str(item.get(id_key)) if isinstance(item, dict) else ""
                if not re.fullmatch(r"[0-9]+", ident):
                    self.note(key, "invalid_id")
                    continue
                if kind == "activities":
                    try:
                        day = date.fromisoformat(str(item.get("startTimeLocal"))[:10])
                    except ValueError:
                        self.note(key, "missing_local_date")
                        continue
                    older &= day < self.start
                if ident in seen:
                    continue
                seen.add(ident)
                added += 1
                if kind != "activities" or self.start <= day <= self.end:
                    yield ident, item
            if not added:
                self.note(key, "pagination_stalled")
                return
            if kind == "activities" and older:
                return
            offset += len(rows)

            if len(rows) < PAGE:
                return
        self.note(kind, "page_limit")

    def account(self):
        settings = self.fetch("account/settings", cat.SNAPSHOT["account"][0][1])
        self.batch("account", cat.SNAPSHOT["account"][1:])
        settings = settings if isinstance(settings, dict) else {}
        pk = settings.get("id") or (settings.get("userData") or {}).get("userProfilePk")
        if pk:
            gear = self.fetch("account/gear", cat.GEAR, {"userProfilePk": pk})
            for i, item in enumerate(gear if isinstance(gear, list) else []):
                uid = item.get("uuid") if isinstance(item, dict) else None
                if uid and re.fullmatch("[a-zA-Z0-9-]+", str(uid)):
                    self.fetch(f"account/gear_stats/{i}", f"/gear-service/gear/stats/{uid}")
                else:
                    self.note("account/gear_stats", "invalid_id")
        else:
            self.note("account/gear", "missing_profile_id")
        favorites = [item for _, item in self.pages("favorites")]
        name = "favorites.partial" if self.resume and "favorites" in self.incomplete else "favorites"
        save(self.root / f"account/{name}.json", favorites)

    def activity_data(self):
        rows = dict(self.pages("activities"))
        self.activities = len(rows)
        suffix = ".partial" if self.resume and "activities" in self.incomplete else ""
        save(self.root / f"activities/index{suffix}.json", list(rows.values()))
        write_csv(self.root / f"activities{suffix}.csv", build_favorite_rows(list(rows.values())))
        print(f"范围内活动 {len(rows)} 条", flush=True)
        for n, aid in enumerate(rows, 1):
            prefix = "activities/" + aid
            if "details" in self.groups:
                print(f"活动 {n}/{len(rows)}", flush=True)
                self.batch(prefix, cat.DETAILS, cache=True, id=aid)
            for fmt in self.formats:
                path = ("/download-service/files/activity/" if fmt == "original"
                        else f"/download-service/export/{fmt}/activity/")
                self.fetch(prefix + "/" + fmt, path + aid, fmt=fmt, cache=True)

    def daily_csv(self):
        def read(path):
            if not path.is_file():
                return {}
            raw = json.loads(path.read_text("utf-8"))
            return raw if isinstance(raw, dict) else {}

        rows = []
        for a, b in chunks(self.start, self.end):
            weight = read(self.root / f"ranges/{a}_{b}/body/weight.json")
            days = []
            for day, _ in chunks(a, b, 1):
                folder = self.root / "daily" / str(day) / "health"
                days.append(dict(date=str(day), summary=read(folder / "summary.json"),
                                 sleep=read(folder / "sleep.json")))
            rows.extend(build_daily_rows(days, weight))
        write_csv(self.root / "daily.csv", rows)

    def collect(self):
        for a, b in chunks(self.start, self.end):
            for group, items in cat.RANGE.items():
                if group in self.groups:
                    self.batch(f"ranges/{a}_{b}/{group}", items, start=str(a), end=str(b))
        if self.groups.intersection(cat.DAILY):
            for day, _ in chunks(self.start, self.end, 1):
                print(f"每日数据 {day}", flush=True)
                for group, items in cat.DAILY.items():
                    if group in self.groups:
                        self.batch(f"daily/{day}/{group}", items, cache=True, day=str(day))
        if "health" in self.groups:
            self.daily_csv()
        if "activities" in self.groups:
            self.activity_data()
        if "account" in self.groups:
            print("账号、纪录、装备与收藏", flush=True)
            self.account()
        if "workouts" in self.groups:
            print("训练库、路线与计划", flush=True)
            self.batch("workouts", cat.SNAPSHOT["workouts"])
            for wid, row in self.pages("workouts"):
                self.fetch("workouts/library/" + wid, "/workout-service/workout/" + wid, cache=True)

    def run(self):
        print(f"导出目录 {self.root}", flush=True)
        complete = False
        save(self.root / "summary.json", {"completed": False, "failed": None})
        with (self.root / "manifest.csv").open("w", encoding="utf-8-sig", newline="") as self.log:
            self.writer = csv.writer(self.log)
            self.writer.writerow(["item", "status", "file"])
            try:
                self.collect()
                complete = True
            except StopExport as exc:
                print(f"已停止请求（{exc}），请检查登录或稍后续传。")
            finally:
                failed = sum(n for k, n in self.counts.items() if k not in OK)
                save(self.root / "summary.json", dict(completed=complete, failed=failed,
                     activities=self.activities, counts=self.counts))
                print(f"统计 {dict(self.counts)}，详见 manifest.csv")
        return 0 if complete and not failed else 2


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--days", type=int, help="截止日往前共几天，默认 1")
    mode.add_argument("--start", type=date.fromisoformat, help="起始日 YYYY-MM-DD")
    p.add_argument("--end", type=date.fromisoformat, default=date.today(), help="截止日，含当天")
    p.add_argument("--groups", nargs="+", choices=cat.GROUPS, default=list(cat.GROUPS))
    p.add_argument("--formats", nargs="+", choices=cat.FORMATS, default=[], help="额外下载活动文件")
    p.add_argument("--out", type=Path, default=OUTPUT_DIR)
    p.add_argument("--resume", type=Path, help="续传原导出目录，日期与选项需相同")
    p.add_argument("--cookie-file")
    p.add_argument("--list", action="store_true", help="离线查看采集范围")
    args = p.parse_args(argv)
    if args.list:
        for name, label in cat.GROUPS.items():
            print(name, label)
        print("可选活动文件", *cat.FORMATS)
        return 0
    days = args.days if args.days is not None else 1
    if days < 1 or days > args.end.toordinal():
        p.error("天数必须为正，且日期不能越界")
    start = args.start or args.end - timedelta(days=days-1)
    if start > args.end:
        p.error("起始日不能晚于截止日")
    groups = set(args.groups)
    if args.formats or "details" in groups:
        groups.add("activities")
    root = args.resume or args.out / "exports" / f"{start}_{args.end}_{datetime.now():%Y%m%d_%H%M%S_%f}"
    if args.resume and not (root / "export.json").is_file():
        p.error("该目录没有 export.json")
    client = None
    try:
        client = auth.ensure_client(cookie_file=args.cookie_file)
        job = Export(client, root, start, args.end, groups, sorted(set(args.formats)), bool(args.resume))
        return job.run()
    except auth.AuthError as exc:
        print(exc)
    except requests.RequestException:
        print("Garmin 连接失败，请检查网络后重试。")
    except (OSError, ValueError) as exc:
        print(f"导出失败 {exc}")
    finally:
        if client:
            client.close()
    return 1
