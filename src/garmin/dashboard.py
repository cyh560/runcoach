from __future__ import annotations

import csv
import json
import re
import tkinter as tk
from datetime import date, timedelta
from tkinter import ttk
from tkinter import font as tkfont
from urllib.parse import urlsplit

from .coach import TASKS, configuration, atomic_text
from .config import OUTPUT_DIR
from .metrics import num, parse_readiness

HOME, WEEK, REPORT = "今日状态", "周计划", "教练报告"
PANEL, TEAL, LIGHT = "#E2FAF4", "#007866", "#BDF5DC"
INK, SUB, BG, WHITE = "#153947", "#506C77", "#F3F9FD", "#FFFFFF"
BODY_METRICS = (("训练准备度", ""), ("睡眠评分", ""), ("夜间 HRV", " ms"),
                ("静息心率", " bpm"), ("晨起身体电量", ""), ("恢复剩余", " h"))
WEEKDAYS = "一二三四五六日"
MODELS = {"DeepSeek Flash": "deepseek", "Step-5": "step"}


def read_text(path):
    try:
        return path.read_text(encoding="utf-8-sig").strip()
    except (OSError, UnicodeError):
        return ""


def read_json(path):
    try:
        data = json.loads(read_text(path))
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def load_status(root, today):

    readings = {}
    latest = {}
    cutoff = today.isoformat()
    def add(stamp, label, value):
        if stamp and stamp <= cutoff and num(value) is not None:
            readings.setdefault(label, {}).setdefault(stamp, num(value))

    def add_readiness(ready, stamp):
        observed = ready.get("date") or stamp
        add(observed, "训练准备度", ready.get("score"))
        add(observed, "恢复剩余", ready.get("recovery_time_h"))

    for path in sorted(root.glob("????-??-??/brief.json"), reverse=True)[:28]:
        data = read_json(path)
        metrics = data.get("objective") or {}
        stamp = data.get("snapshot_date") or metrics.get("date") or data.get("date")
        if not stamp or stamp > cutoff or not metrics:
            continue
        if stamp > latest.get("stamp", ""):
            latest = dict(stamp=stamp, metrics=metrics, path=path)
        ready = metrics.get("readiness") or {}
        sleep = metrics.get("sleep") or {}
        add_readiness(ready, stamp)
        add(stamp, "晨起身体电量", metrics.get("battery_wake"))
        hrv = metrics.get("hrv") or {}
        add(hrv.get("date") or stamp, "夜间 HRV", hrv.get("last_night"))

        rh = metrics.get("rhr") or {}
        archive = read_json(path.with_name("others_28d.json"))
        rows = {r["date"]: r for r in archive.get("days") or [] if isinstance(r, dict) and r.get("date")}
        if rh.get("date") or stamp not in rows:
            add(rh.get("date") or stamp, "静息心率", rh.get("last_night"))
        for observed, row in rows.items():
            daily = row.get("day") or {}
            night = row.get("sleep") or {}
            add(observed, "静息心率", daily.get("rhr"))
            add(observed, "晨起身体电量", daily.get("bb_wake"))
            add(observed, "夜间 HRV", (row.get("hrv") or {}).get("last_night"))
            add(observed, "睡眠评分", night.get("score"))
            add(observed, "睡眠时长", night.get("h"))
        add(sleep.get("date") or stamp, "睡眠评分", sleep.get("score"))
        add(sleep.get("date") or stamp, "睡眠时长", sleep.get("hours"))


    from .others import normalize
    for path in sorted(root.glob("others/????-??-??.json"), reverse=True)[:28]:
        raw = read_json(path)
        if not raw or raw.get("date") != path.stem:
            continue
        try:
            row = normalize(raw)
        except (ValueError, AttributeError, TypeError):
            continue
        add(path.stem, "静息心率", row["day"].get("rhr"))
        add(path.stem, "晨起身体电量", row["day"].get("bb_wake"))
        add(path.stem, "睡眠评分", row["sleep"].get("score"))
        add(path.stem, "睡眠时长", row["sleep"].get("h"))
        add(path.stem, "夜间 HRV", row["hrv"].get("last_night"))

    for path in sorted(root.glob("others/readiness/????-??-??.json"), reverse=True)[:28]:
        add_readiness(read_json(path), path.stem)

    for path in sorted(root.glob("exports/*/daily/????-??-??/training/readiness.json"), reverse=True)[:28]:
        try:
            stamp = path.parents[1].name
            add_readiness(parse_readiness(json.loads(read_text(path)), stamp), stamp)
        except ValueError:
            continue

    files = list(root.glob("????-??-??/daily_body_metrics.csv")) + list(root.glob("exports/*/daily.csv"))
    for path in sorted(files, reverse=True)[:28]:
        try:
            with path.open(encoding="utf-8-sig", newline="") as handle:
                for row in csv.DictReader(handle):
                    for label, column in (("晨起身体电量", "身体电量_醒来"), ("静息心率", "静息心率"),
                                          ("睡眠评分", "睡眠评分"), ("睡眠时长", "睡眠_总时长_h")):
                        add(row.get("日期"), label, row.get(column))
        except (OSError, UnicodeError, csv.Error):
            continue
    return latest, readings


def parse_week(text):

    days = {}
    for line in text.splitlines():
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) == 4 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", cells[0]):
            stamp, title, distance, duration = cells
            days[stamp] = (title, distance, duration, "")
    for stamp, details in re.findall(r"^### (\d{4}-\d{2}-\d{2})\s*\n([^\n]+)", text, re.M):
        if stamp in days:
            days[stamp] = (*days[stamp][:3], details.strip())
    return days


def label(parent, text, font="GarminBody", color=INK, **kw):
    return tk.Label(parent, text=text, font=font, fg=color, bg=parent.cget("bg"),
                    anchor="w", justify="left", **kw)


def box(parent, color=WHITE):
    return tk.Frame(parent, bg=color, padx=16, pady=13)


class Board(tk.Canvas):

    def __init__(self, parent, lines, draw):
        super().__init__(parent, bg=BG, highlightthickness=0, width=1)
        self.unit = tkfont.nametofont("GarminBody").metrics("linespace")
        self.configure(height=round(lines * self.unit))
        self.bind("<Configure>", lambda e: draw(self, e.width, e.height))

    def tile(self, x, y, right, bottom, fill):
        r = min(15, (right - x) / 4, (bottom - y) / 4)
        self.create_polygon(x+r,y, right-r,y, right,y, right,y+r, right,bottom-r,
                            right,bottom, right-r,bottom, x+r,bottom, x,bottom,
                            x,bottom-r, x,y+r, x,y, smooth=True, fill=fill)

    def text(self, x, y, value, font="GarminBody", color=INK, anchor="w"):
        self.create_text(x, y, text=value, fill=color, font=font, anchor=anchor)


class Dashboard:
    def __init__(self, app):
        self.app = app
        self.model = tk.StringVar(value=next(iter(MODELS)))
        self.source = tk.StringVar(value="同步 Garmin")
        self.task = tk.StringVar(value="全部五项")
        self.report_day = tk.StringVar(value=date.today().isoformat())
        self.report_task = next(iter(TASKS))
        self.selected = 0
        self.limits_path = OUTPUT_DIR / "plans" / "availability.json"
        self.limits = read_json(self.limits_path)
        self.pages = {}
        for title in (HOME, WEEK, REPORT):
            self.pages[title] = tk.Frame(app.page, bg=BG)
        app.cards = {**self.pages, **app.cards}
        self.header()
        self.refresh()

    def header(self):
        head = self.app.head
        self.title = label(head, HOME, "GarminTitle")
        self.title.pack(side="left")
        self.run = ttk.Button(head, text="生成建议", style="Accent.TButton", command=self.start)
        self.run.pack(side="right", padx=(8, 0))
        for var, options, width in (
            (self.task, ["全部五项", *TASKS.values()], 10),
            (self.model, list(MODELS), 16),
            (self.source, ["同步 Garmin", "使用本地快照"], 14),
        ):
            ttk.Combobox(head, textvariable=var, values=options, width=width,
                         state="readonly").pack(side="right", padx=(8, 0))
        self.model.trace_add("write", lambda *_: self.app.status.configure(text=self.hint()))

    def hint(self):
        try:
            url, model, key = configuration(MODELS[self.model.get()])
            return f"{model}   ·   {urlsplit(url).hostname}   ·   " + (
                "生成建议时发送所选训练提示词" if key else r"请检查 C:\LLM\.env 中的密钥")
        except (OSError, ValueError):
            return r"请检查 C:\LLM\.env 服务配置"

    def refresh(self):
        self.today = date.today()
        self.latest, self.readings = load_status(OUTPUT_DIR, self.today)
        self.metrics = self.latest.get("metrics", {})
        self.report_dates = sorted({self.today.isoformat(), *(
            p.parent.name for p in OUTPUT_DIR.glob("????-??-??/coach") if p.is_dir())}, reverse=True)
        self.week_text = ""
        for offset in range(7):
            folder = OUTPUT_DIR / (self.today - timedelta(days=offset)).isoformat()
            text = read_text(folder / "coach" / "05_weekly_plan.md") or read_text(folder / "deepseek_week_plan.md")
            if text and len(parse_week(text)) == 7:
                self.week_text = text
                break
        self.days = parse_week(self.week_text)
        self.show(getattr(self.app, "active_tab", HOME))

    def show(self, title):
        self.title.configure(text=title)
        if title not in self.pages:
            return
        body = self.pages[title]
        for child in body.winfo_children():
            child.destroy()
        {HOME: self.home, WEEK: self.week, REPORT: self.reports}[title](body)

    def start(self, task=None):
        if self.app.logpanel.running:
            self.app._show_log()
            return
        choice = task or self.task.get()
        names = [name for name, title in TASKS.items() if choice in (title, "全部五项")]
        self.app._generate_ai(MODELS[self.model.get()], names, self.source.get() == "使用本地快照")

    def completed(self, names, code):
        self.report_day.set(date.today().isoformat())
        self.report_task = names[0]
        self.refresh()
        if code == 0:
            self.app._hide_log()
            self.app._show_tab(WEEK if names == ["05_weekly_plan.md"] else REPORT)
            self.app._toast(f"已生成 {len(names)} 项教练建议")
        else:
            self.app._toast("生成未全部完成，已保存的答复可在教练报告中查看。具体原因见日志。", "danger")

    def status_summary(self):
        count = sum(self.today.isoformat() in self.readings.get(name, {}) for name, _ in BODY_METRICS)
        return f"今日已取得 {count}/{len(BODY_METRICS)} 项"

    def home(self, body):
        Board(body, 5.4, self.draw_goal).pack(fill="x")
        strip = tk.Frame(body, bg=BG)
        strip.pack(fill="x", pady=(12, 7))
        label(strip, "身体状态", "GarminHeading").pack(side="left")
        stamp = self.latest.get("stamp")
        info = "尚无训练简报" if not stamp else f"训练简报  {stamp}"
        if stamp != self.today.isoformat():
            info += "    ·    今日待同步"
        else:
            info += "    ·    " + self.status_summary()
        ttk.Button(strip, text="同步数据", style="Soft.TButton",
                   command=self.app._sync_metrics).pack(side="right")
        label(strip, info, "GarminSmall", SUB).pack(side="right", padx=12)
        Board(body, 5.0, self.draw_metrics).pack(fill="x")
        if any(self.today.isoformat() not in self.readings.get(name, {}) for name, _ in BODY_METRICS):
            label(body, "部分指标暂无今日数据。卡片内小字为最近记录，可先在 Garmin Connect 同步手表，再点「同步数据」。",
                  "GarminSmall", "#906014").pack(anchor="w", pady=(6, 0))
        weather = self.metrics.get("weather") or {}
        if weather.get("ok"):
            parts = [weather.get("place") or "天气", stamp, weather.get("window")]
            for key, name, unit in (("temp","气温","°C"), ("feels","体感","°C"),
                                    ("rh","湿度","%"), ("wind","风速"," km/h")):
                if weather.get(key) is not None:
                    parts.append(f"{name} {weather[key]}{unit}")
            label(body, "     ·     ".join(str(s) for s in parts if s), "GarminSmall", SUB).pack(anchor="w", pady=6)
        row = tk.Frame(body, bg=BG)
        row.pack(fill="x", pady=(10, 0))
        row.columnconfigure(0, weight=1, uniform="pair")
        row.columnconfigure(1, weight=1, uniform="pair")
        quick = box(row)
        quick.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        label(quick, "跑前体感", "GarminHeading").pack(fill="x")
        fields = tk.Frame(quick, bg=WHITE)
        fields.pack(fill="x", pady=(9, 5))
        def field_label(name):
            spec = self.app.rating_scales.get(name)
            if spec:
                return self.app._std_link(fields, spec, name.split(" /")[0] + " 说明")
            return label(fields, name, "GarminSmall", SUB)

        for col, (name, var, opts) in enumerate((
                ("时间 / 分钟", self.app.v_min, None),
                ("精力 / 5", self.app.v_energy, range(1, 6)),
                ("昨日 RPE", self.app.v_rpe, range(0, 11)))):
            fields.columnconfigure(col, weight=1, uniform="q")
            field_label(name).grid(row=0, column=col, sticky="w")
            widget = (ttk.Combobox(fields, values=list(opts), textvariable=var, state="readonly", width=4)
                      if opts else ttk.Entry(fields, textvariable=var, width=6))
            widget.grid(row=1, column=col, sticky="ew", padx=(0, 8), pady=4)
        for col, (name, variable, options) in enumerate((
                ("DOMS / 10", self.app.doms, ["未填", *range(11)]),
                ("关节疼痛", self.app.joint, ["未填", "无", "有"]),
                ("异常信号", self.app.v_abnormal, None))):
            field_label(name).grid(row=2, column=col, sticky="w", pady=(5, 0))
            if options:
                widget = ttk.Combobox(fields, values=options, textvariable=variable, state="readonly", width=5)
            else:
                widget = tk.Checkbutton(fields, variable=variable, text="有", bg=WHITE,
                                        activebackground=WHITE, font="GarminSmall", anchor="w")
            widget.grid(row=3, column=col, sticky="ew", padx=(0, 8), pady=4)
        sores = self.app._collect_soreness("pre")
        summary = "、".join(f"{x['part']} {x['type']} {x['score']}/10" for x in sores)
        link = label(quick, (summary or "肌肉 / 关节  ·  未填部位") + "   ›", "GarminSmallBold", TEAL,
                     cursor="hand2", wraplength=325)
        link.pack(fill="x", pady=4)
        link.bind("<Button-1>", lambda e: self.app._show_tab("跑前肌肉 / 关节"))
        note = tk.Frame(quick, bg=WHITE)
        note.pack(fill="x")
        label(note, "备注", "GarminSmall", SUB).pack(side="left", padx=(0, 8))
        ttk.Entry(note, textvariable=self.app.quick_note).pack(side="left", fill="x", expand=True)
        actions = tk.Frame(quick, bg=WHITE)
        actions.pack(fill="x", pady=(8, 0))
        ttk.Button(actions, text="保存体感", style="Soft.TButton", command=self.app._save_today).pack(side="left")
        ttk.Button(actions, text="场地与时段", style="Mini.TButton",
                   command=lambda: self.app._show_tab("今天怎么练")).pack(side="right")
        plan = box(row, PANEL)
        plan.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        label(plan, "今日课表     /     " + self.today.strftime("%m.%d"), "GarminHeading", TEAL).pack(fill="x")
        today = self.today.isoformat()
        confirmed = read_text(OUTPUT_DIR / "plans" / f"{today}.md")
        draft = read_text(OUTPUT_DIR / today / "coach" / "01_daily_plan.md")
        previous = OUTPUT_DIR / (self.today - timedelta(days=1)).isoformat() / "coach"
        draft = draft or read_text(previous / "04_tomorrow_plan.md")
        week_day = self.days.get(today)
        brief = "   ".join(week_day) if week_day else ""
        message = confirmed or draft.partition("\n\n")[2] or brief or "今天还没有课表。填写跑前体感后，生成今日计划。"
        self.paragraph(plan, message.replace("#", "").replace("**", "").strip()[:108], INK)
        buttons = tk.Frame(plan, bg=PANEL)
        buttons.pack(side="bottom", fill="x", pady=(10, 0))
        ttk.Button(buttons, text="生成今日计划", style="Soft.TButton",
                   command=lambda: self.start("今日计划")).pack(side="left")
        if draft or confirmed:
            ttk.Button(buttons, text="查看详情", style="Mini.TButton",
                       command=lambda: self.open_today(confirmed)).pack(side="right")
        elif brief:
            ttk.Button(buttons, text="编辑并确认", style="Mini.TButton",
                       command=lambda: self.app._edit_confirmed_plan(self.today, brief)).pack(side="right")
        self.recent(body)

    def open_today(self, confirmed):
        if confirmed:
            self.app._edit_confirmed_plan(self.today)
            return
        self.report_day.set(self.today.isoformat())
        self.report_task = "01_daily_plan.md"
        if not (OUTPUT_DIR / self.report_day.get() / "coach" / self.report_task).exists():
            self.report_task = "04_tomorrow_plan.md"
            self.report_day.set((self.today - timedelta(days=1)).isoformat())
        self.app._show_tab(REPORT)

    def draw_goal(self, canvas, w, h):
        canvas.delete("all")
        if w < 100:
            return
        goals = self.app.profile.get("goals") or {}
        cons = self.app.profile.get("constraints") or {}
        races = sorted((r for r in goals.get("races", []) if str(r.get("date")) >= self.today.isoformat()),
                       key=lambda r: (r.get("priority") or "Z", str(r.get("date"))))
        c = canvas
        c.tile(0, 0, w, h, PANEL)
        for r in range(25, 155, 12):
            c.create_oval(w-65-r, -12-r, w-65+r, -12+r, outline="#CBF1E7")
        c.text(21, h*.22, f"{self.today:%m 月 %d 日}   周{WEEKDAYS[self.today.weekday()]}     /     {goals.get('phase') or '训练周期'}",
               "GarminSmallBold", TEAL)
        race = races[0] if races else {}
        c.text(21, h*.52, "   ".join(filter(None, [race.get("name") or "训练目标", race.get("target")])),
               "GarminTitle", INK)
        if race:
            try:
                remaining = (date.fromisoformat(str(race["date"])) - self.today).days
                c.text(21, h*.81, f"{race['date']}   ·   距比赛 {remaining} 天", "GarminSmall", SUB)
            except ValueError:
                pass
        x = w*.48
        km = (self.metrics.get("volume") or {}).get("km_7d")
        target = num(cons.get("target_weekly_km"))
        stamp = self.latest.get("stamp", "")
        c.text(x, h*.23, f"近 7 天跑量   ·   截至 {stamp or '待同步'}", "GarminSmall", SUB)
        c.text(x, h*.52, f"{km if km is not None else '—'} / {target or '—'} km     ·     每周 {cons.get('weekly_days') or '—'} 跑",
               "GarminHeading", INK)
        c.create_line(x, h*.8, w-28, h*.8, fill="#B9E6DD", width=5, capstyle="round")
        if target and num(km):
            c.create_line(x, h*.8, x+(w-28-x)*min(1, km/target), h*.8, fill="#0AA382", width=5, capstyle="round")

    def draw_metrics(self, c, w, h):
        c.delete("all")
        if w < 100:
            return
        for i, (title, unit) in enumerate(BODY_METRICS):
            x, right = w*i/6+4, w*(i+1)/6-4
            c.tile(x, 0, right, h, WHITE)
            values = self.readings.get(title, {})
            stamp = max(values, default="")
            value = values.get(stamp)
            c.text(x+11, h*.2, title, "GarminSmall", SUB)
            c.text(x+11, h*.50, f"{value:g}{unit}" if value is not None else "—", "GarminTitle", INK)
            when = "今日" if stamp == self.today.isoformat() else "暂无记录"
            if stamp and stamp != self.today.isoformat():
                when = f"最近 {stamp[5:]}"
            hours = self.readings.get("睡眠时长", {}).get(stamp)
            if title == "睡眠评分" and hours and value is not None:
                when += f" · {hours:g} h"
            c.text(x+11, h*.81, when or "暂无数据", "GarminHint", TEAL if when.startswith("今日") else SUB)
            dates = sorted(values)[-7:]
            if value is not None and len(dates) > 1 and right-x > 131 and title != "睡眠评分":
                series = [values[d] for d in dates]
                span = max(series)-min(series) or 1
                points = [(right-51+j*40/(len(series)-1), h*.87-(v-min(series))/span*h*.14)
                          for j,v in enumerate(series)]
                c.create_line(*points, width=2, fill="#42AC98")

    def paragraph(self, parent, text, color=INK):
        item = label(parent, text, "GarminBody", color, wraplength=300)
        item.pack(fill="x", pady=(8, 2))
        item.bind("<Configure>", lambda e: item.configure(wraplength=max(10, e.width-4)))

    def recent(self, parent):
        card = box(parent)
        card.pack(fill="x", pady=(12, 0))
        ttk.Button(card, text="跑后反馈", style="Soft.TButton",
                   command=lambda: self.app._show_tab("跑后复盘")).pack(side="right", anchor="n")
        label(card, "近期训练", "GarminHeading").pack(anchor="w")
        for run in (self.metrics.get("recent_runs") or [])[:4]:
            row = tk.Frame(card, bg=WHITE)
            row.pack(fill="x", pady=(7, 0))
            for col, value in enumerate((run.get("date"), run.get("name") or "跑步",
                                         f"{run.get('km') or '—'} km", f"{run.get('pace') or '—'}/km",
                                         f"{run.get('hr_avg') or '—'} bpm")):
                row.columnconfigure(col, weight=2 if col == 1 else 1, uniform="runs")
                label(row, str(value or "—"), "GarminSmallBold" if col == 2 else "GarminSmall",
                      INK if col in (1,2) else SUB, width=1).grid(row=0, column=col, sticky="ew")

    def week(self, body):
        from .spacing import week_start
        self.dates = [week_start(self.today,self.metrics)+timedelta(days=i) for i in range(7)]
        top = tk.Frame(body, bg=BG)
        top.pack(fill="x", pady=(0, 12))
        label(top, f"{self.dates[0]:%m.%d} — {self.dates[-1]:%m.%d}", "GarminHeading").pack(side="left")
        ttk.Button(top, text="生成未来七天", command=lambda: self.start("周计划"),
                   style="Accent.TButton").pack(side="right")
        self.confirmed = {d.isoformat():read_text(OUTPUT_DIR / "plans" / f"{d}.md") for d in self.dates}
        board = Board(body, 5.7, self.draw_week)
        board.pack(fill="x")
        board.configure(cursor="hand2")
        def pick(event):
            self.selected = min(6, max(0, int(event.x * 7 / board.winfo_width())))
            self.show(WEEK)
        board.bind("<Button-1>", pick)
        totals = [line.replace("**", "") for line in self.week_text.splitlines()
                  if line.startswith(("**复算合计", "目标 ", "距离占比"))]
        if self.days:
            meta = self.week_text.splitlines()[0]
            if meta.startswith("#"):
                meta = "上次生成的周计划"
            label(body, meta, "GarminSmall", SUB).pack(anchor="w", pady=(8, 0))
        if totals and all(d.isoformat() in self.days for d in self.dates):
            self.paragraph(body, "AI 草案  ·  " + "\n".join(totals), TEAL)
        d = self.dates[self.selected]
        stamp = d.isoformat()
        title, km, duration, parts = self.days.get(stamp, ("未排课", "", "", ""))
        confirmed = self.confirmed[stamp]
        panel = box(body, PANEL)
        panel.pack(fill="x", pady=(14, 0))
        label(panel, f"{d:%m 月 %d 日}   周{WEEKDAYS[d.weekday()]}    /    " +
              ("已确认" if confirmed else "训练草案"), "GarminSmallBold", TEAL).pack(fill="x")
        if confirmed:
            self.paragraph(panel, confirmed, INK)
        else:
            label(panel, f"{title}    {km}    {duration}", "GarminTitle", INK,
                  wraplength=620).pack(anchor="w", pady=9)
            if parts:
                for part in parts.split("；"):
                    label(panel, part, "GarminBody", INK).pack(anchor="w", pady=3)
            elif not km:
                self.paragraph(panel, "生成周计划后，这里会显示当日课型、距离、用时和训练分段。", INK)
        proposal = f"{title}  {km}  {duration}\n{parts}".strip() if km else ""
        ttk.Button(panel, text="编辑确认课表" if confirmed else "编辑并确认当天",
                   command=lambda: self.app._edit_confirmed_plan(d, proposal),
                   style="Soft.TButton").pack(anchor="w", pady=(12, 0))
        adjust = box(body)
        adjust.pack(fill="x", pady=(12, 0))
        label(adjust, "当日可用时间", "GarminHeading").pack(side="left", padx=(0, 12))
        self.minutes = tk.StringVar(value=str(self.limits.get(stamp, "")))
        for minutes in (0, 30, 45, 60, 90):
            ttk.Button(adjust, text=f"{minutes} 分" if minutes else "休跑", style="Mini.TButton",
                       command=lambda n=minutes: self.minutes.set(str(n))).pack(side="left", padx=2)
        ttk.Entry(adjust, width=5, textvariable=self.minutes).pack(side="left", padx=5)
        label(adjust, "分钟", "GarminSmall", SUB).pack(side="left")
        ttk.Button(adjust, text="保存并重排", command=lambda: self.adjust(d, True),
                   style="Accent.TButton").pack(side="right")
        ttk.Button(adjust, text="清除限制", command=lambda: self.adjust(d, False),
                   style="Mini.TButton").pack(side="right", padx=6)
        self.recent(body)

    def adjust(self, day, rerun):
        if self.app.logpanel.running:
            self.app._show_log()
            return
        stamp = day.isoformat()
        limits = read_json(self.limits_path)
        if rerun:
            raw = self.minutes.get().strip()
            if not raw.isdecimal() or len(raw) > 3 or int(raw) > 600:
                self.app._toast("请填写 0–600 的整数分钟，0 代表休跑。", "danger")
                return
            limits[stamp] = int(raw)
        else:
            limits.pop(stamp, None)
        try:
            atomic_text(self.limits_path, json.dumps(limits, indent=2))
        except OSError as exc:
            self.app._toast(f"无法保存可用时间：{exc}", "danger")
            return
        self.limits = limits
        self.show(WEEK)
        if rerun:
            self.start("周计划")
        else:
            self.app._toast("已清除当日限制，下一次排课生效。")

    def draw_week(self, c, w, h):
        c.delete("all")
        if w < 100:
            return
        for i, d in enumerate(self.dates):
            stamp = d.isoformat()
            x, right = i*w/7+3, (i+1)*w/7-3
            selected = i == self.selected
            c.tile(x, 0, right, h, LIGHT if selected else WHITE)
            day_label = "今天" if d==self.today else "明天" if d==self.today+timedelta(days=1) else "周" + WEEKDAYS[d.weekday()]
            c.text(x+10, h*.18, f"{day_label}  {d:%m/%d}", "GarminSmallBold", INK)
            confirmed = self.confirmed[stamp]
            name, km, duration, _ = self.days.get(stamp, ("待安排", "", "", ""))
            if confirmed:
                name = confirmed.removeprefix("关键课｜").splitlines()[0]
            c.text(x+10, h*.42, "已确认" if confirmed else (km or "—"), "GarminSmall", TEAL)
            count = max(3, int((right-x-17)/tkfont.nametofont("GarminSmallBold").measure("跑")))
            short = name if len(name) <= count else name[:count-1]+"…"
            c.text(x+10, h*.64, short, "GarminSmallBold")
            info = "查看课表" if confirmed else duration
            if stamp in self.limits:
                info = f"限 {self.limits[stamp]} 分" if self.limits[stamp] else "休跑"
            c.text(x+10, h*.84, info, "GarminSmall", SUB)

    def reports(self, body):
        controls = tk.Frame(body, bg=BG)
        controls.pack(fill="x", pady=(0, 12))
        selector = ttk.Combobox(controls, textvariable=self.report_day, values=self.report_dates,
                                state="readonly", width=12)
        selector.pack(side="right")
        selector.bind("<<ComboboxSelected>>", lambda _: self.show(REPORT))
        for name, title in TASKS.items():
            ttk.Button(controls, text=title, command=lambda n=name: self.choose_report(n),
                       style="Accent.TButton" if name == self.report_task else "Soft.TButton").pack(
                           side="left", padx=(0, 6))
        path = OUTPUT_DIR / self.report_day.get() / "coach" / self.report_task
        text = read_text(path)
        card = box(body)
        card.pack(fill="x")
        actions = tk.Frame(card, bg=WHITE)
        actions.pack(fill="x")
        title = TASKS[self.report_task]
        ttk.Button(actions, text="按今天生成此项", style="Soft.TButton",
                   command=lambda: self.start(title)).pack(side="right")
        if not text:
            label(actions, f"{self.report_day.get()} 暂无{title}", "GarminHeading").pack(side="left")
            return
        def copy():
            self.app.clipboard_clear()
            self.app.clipboard_append(text)
            self.app._toast("答复已复制")
        ttk.Button(actions, text="复制全文", command=copy, style="Mini.TButton").pack(side="right", padx=8)
        meta, _, answer = text.partition("\n\n")
        label(actions, meta, "GarminSmall", SUB).pack(side="left")
        for line in answer.splitlines():
            clean = line.strip().replace("**", "").strip()
            if not clean or clean.startswith("|---"):
                continue
            if clean.startswith("#") or line.startswith("**"):
                label(card, clean.lstrip("# "), "GarminHeading", TEAL, wraplength=650).pack(
                    anchor="w", pady=(12, 2))
            else:
                self.paragraph(card, clean.strip("|").replace(" | ", "     "))

    def choose_report(self, name):
        self.report_task = name
        self.show(REPORT)
