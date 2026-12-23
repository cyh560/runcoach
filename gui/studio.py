from datetime import date, timedelta
from pathlib import Path
import logging
import os
import subprocess
import sys
import uuid
from desktop_ui import *
from desktop_forms import Editor, scales
from desktop_records import Checkin, Dossier, write_today, initial_ratings, REST
from garmin.config import GUI_DEFAULTS_FILE, SUBJECTIVE_HISTORY
import training_store as data
from onboarding import welcome
from garmin.dashboard import BODY_METRICS, WEEKDAYS, load_status, read_text
from garmin.config import ROOT, OUTPUT_DIR, PROFILE_FILE
from garmin.coach import TASKS, configuration, PROVIDERS, NAMES, env_path
from garmin import profile

PAGES = ["今日概览", "近期训练", "周计划", "教练报告", "个性化"]
ALL = "全部五项"


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        install_wheel_guard()
        self.setWindowTitle("个人跑步教练")
        self.setWindowIcon(QIcon(str(ROOT / "gui" / "stride.ico")))
        self.defaults_path = GUI_DEFAULTS_FILE
        self.history_path = SUBJECTIVE_HISTORY
        self.prefs = data.load(data.PREFS)
        self.s = style(QApplication.instance(), self.prefs)
        self.active = 0
        self.proc = None
        self.status = "本地快照"
        self.log = ""
        self.refresh()
        fit(self, 1240, 910)
        self.init()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.rollover)
        self.timer.start(30000)

    def refresh(self):
        self.today = date.today()
        self.input_path = OUTPUT_DIR / str(self.today) / "checkin.json"
        self.latest, self.values = load_status(OUTPUT_DIR, self.today)
        self.m = self.latest.get("metrics", {})
        self.profile = profile.load(PROFILE_FILE)
        self.items = data.records(self.m)

    def rollover(self):
        if not self.proc and date.today() != self.today:
            self.refresh()
            self.go(self.active)

    def init(self):
        root = QWidget()
        self.setCentralWidget(root)
        self.shell = box(root, True, 10)
        rail_area = QScrollArea()
        rail_area.setWidgetResizable(True)
        rail_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.shell.addWidget(rail_area)
        rail = QFrame()
        rail.setObjectName("rail")
        rail_area.setWidget(rail)
        self.rail_area = rail_area
        self.rail = box(rail)
        self.brand = QLabel()
        self.brand.setPixmap(icon("logo").pixmap(42, 42))
        self.brand.setAlignment(Qt.AlignCenter)
        self.rail.addWidget(self.brand)
        self.nav = []
        for i, t in enumerate(PAGES):
            b = btn(t, lambda i=i: self.go(i), "nav")
            b.setCheckable(True)
            b.setIcon(icon(t, theme_colors(self.prefs)[0]))
            b.setIconSize(QSize(21, 21))
            b.setToolTip(t)
            b.setShortcut(QKeySequence(f"Ctrl+{i + 1}"))
            self.nav.append(b)
            self.rail.addWidget(b)
        right = box()
        self.shell.addLayout(right, 1)
        header = panel(right, "card", True)
        self.date_label = label("", "tag")
        self.date_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        header.addWidget(self.date_label, 1)
        self.record_buttons = []
        for n, (title, action) in enumerate(
            [("主观状态", self.checkin), ("长期档案", self.dossier)]
        ):
            b = btn(title, action)
            b.setIcon(icon(title, theme_colors(self.prefs)[0]))
            b.setIconSize(QSize(21, 21))
            b.setToolTip(title)
            b.setAccessibleName(title)
            b.setShortcut(QKeySequence(f"Ctrl+{n + 6}"))
            self.record_buttons.append(b)
            header.addWidget(b)
        self.sync_btn = btn("同步 Garmin", lambda: self.run("sync"), "primary")
        header.addWidget(self.sync_btn)
        self.rail.addStretch()
        self.provider = self.prefs.get("provider", "deepseek")
        if self.provider not in NAMES:
            self.provider = "deepseek"
        self.hint = btn("模型", self.models)
        self.hint.setToolTip("选择 AI 模型与环境变量配置")
        self.rail.addWidget(self.hint)
        self.pages = QStackedWidget()
        right.addWidget(self.pages)
        self.msg = label(self.status, "small", True)
        self.msg.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.logs = btn("运行日志", self.showlog)
        line(right, self.msg, self.logs).setStretch(0, 1)
        self.go(self.active)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if hasattr(self, "nav"):
            self.adapt()

    def adapt(self):
        narrow = self.width() < max(830, self.s["nav"] * 68)
        for t, b in zip(PAGES, self.nav):
            b.setText("" if narrow else "  " + t)
            b.setAccessibleName(t)
        for button in self.record_buttons:
            button.setText(button.accessibleName())
            button.setIconSize(QSize(0, 0) if self.width() < 680 else QSize(19, 19))
        self.date_label.setVisible(
            not narrow
            and self.width() > self.s["button"] * 37 + self.s["small"] * 23 + 190
        )
        self.sync_btn.setText("同步" if narrow else "同步 Garmin")
        self.hint.setText(
            "AI" if narrow else "模型 ▾\n" + NAMES[self.provider].replace(" ", "\n", 1)
        )
        self.hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.brand.setVisible(self.height() > 480)
        self.rail.setContentsMargins(*([4 if narrow else 13] * 4))
        self.rail.setSpacing(3 if self.height() < 550 else 9)
        rail_width = (
            76 if narrow else max(152, max(b.sizeHint().width() for b in self.nav) + 34)
        )
        self.rail_area.setFixedWidth(
            rail_width
            + (18 if self.rail.minimumSize().height() > self.height() - 25 else 0)
        )
        for grid, widgets, cols in self.grids:
            room = self.width() - (145 if narrow else 290)
            n = next(
                (
                    c
                    for c in cols
                    if room >= c * max(144, self.s["value"] * 8, self.s["small"] * 14)
                ),
                1,
            )
            if getattr(grid, "count_cols", 0) == n:
                continue
            grid.count_cols = n
            for i, w in enumerate(widgets):
                grid.addWidget(w, i // n, i % n)

    def go(self, index, keep=False):
        previous = self.pages.currentWidget()
        pos = previous.verticalScrollBar().value() if previous and keep else 0
        self.active = index
        self.grids = []
        for i, b in enumerate(self.nav):
            b.setChecked(i == index)
            b.setIcon(
                icon(PAGES[i], theme_colors(self.prefs)[0])
            )
        area, self.page = scroll()
        self.pages.addWidget(area)
        self.pages.setCurrentWidget(area)
        if previous:
            self.pages.removeWidget(previous)
            previous.deleteLater()
        self.date_label.setText(
            f"{self.today:%Y 年 %m 月 %d 日}    /    星期{WEEKDAYS[self.today.weekday()]}"
        )
        self.page.addWidget(label(PAGES[index], "title"))
        (self.home, self.history, self.week, self.reports, self.settings)[index]()
        self.page.addStretch()
        self.adapt()
        if pos:
            QTimer.singleShot(
                0,
                lambda: (
                    area.verticalScrollBar().setValue(pos)
                    if self.pages.currentWidget() == area
                    else None
                ),
            )

    def notify(self, text):
        self.status = text
        self.msg.setText(text)

    def home(self):
        group = panel(self.page, "hero")
        goals = self.profile.get("goals") or {}
        races = sorted(
            (
                r
                for r in goals.get("races", [])
                if str(r.get("date")) >= str(self.today)
            ),
            key=lambda r: (r.get("priority") or "Z", str(r["date"])),
        )
        stamp = self.latest.get("stamp", "待同步")
        target = (self.profile.get("constraints") or {}).get("target_weekly_km")
        km = (self.m.get("volume") or {}).get("km_7d")
        group.addWidget(
            label(
                f"{goals.get('phase') or '训练周期'}    /    近 7 天跑量 · 截至 {stamp}",
                "tag",
                True,
            )
        )
        line(
            group,
            label(f"{km if km is not None else '—'} / {target or '—'} km", "value"),
            None,
            btn("长期约束", self.dossier),
        )
        cons = self.profile.get("constraints") or {}
        group.addWidget(
            label(
                "    ·    ".join(
                    filter(
                        None,
                        [
                            f"每周 {cons.get('weekly_days', '—')} 天",
                            f"目标均配 {cons['target_average_pace']}/km"
                            if cons.get("target_average_pace")
                            else "",
                            f"长距离 {cons.get('long_run_day', '不固定')}",
                        ],
                    )
                ),
                "small",
                True,
            )
        )
        if km is not None and target:
            bar = QProgressBar()
            bar.setTextVisible(False)
            bar.setValue(min(100, int(km * 100 / float(target))))
            group.addWidget(bar)
        if races:
            r = races[0]
            left = (date.fromisoformat(str(r["date"])) - self.today).days
            group.addWidget(
                label(
                    f"距 {r['name']} 还有 {left} 天    ·    {r.get('target', '')}",
                    "",
                    True,
                )
            )
        count = sum(str(self.today) in self.values.get(k, {}) for k, _ in BODY_METRICS)
        line(
            self.page,
            label("身体状态", "heading"),
            None,
            label(f"今日 {count} / 6 项", "tag"),
        )
        if count < 6:
            self.page.addWidget(
                label(
                    "今日缺测的项目显示「历史」，不代表今日状态。请先在 Garmin Connect 同步手表，再点「同步 Garmin」。",
                    "small",
                    True,
                )
            )
        grid = QGridLayout()
        grid.setSpacing(8)
        self.page.addLayout(grid)
        tiles = []
        for k, unit in BODY_METRICS:
            vals = self.values.get(k, {})
            d = max(vals, default="")
            tile = QFrame()
            tile.setObjectName("card")
            tiles.append(tile)
            group = box(tile, pad=12, gap=6)
            group.addWidget(
                label(
                    k if d == str(self.today) or not d else k + " · 历史", "small", True
                )
            )
            group.addWidget(label(f"{vals[d]:g}{unit}" if d else "—", "value"))
            group.addWidget(Spark(vals))
            when = "今日" if d == str(self.today) else d or "暂无数据"
            hours = self.values.get("睡眠时长", {}).get(d)
            if k == "睡眠评分" and hours:
                when += f" · {hours:g}h"
            group.addWidget(label(when, "tag" if when == "今日" else "small", True))
        self.grids.append((grid, tiles, [6, 3, 2]))
        a, self.rating_source = initial_ratings(self)
        weather = self.m.get("weather") or {}
        if weather.get("ok"):
            self.page.addWidget(
                label(
                    f"{stamp}   {weather.get('place', '')}   {weather.get('window', '')}   {weather.get('temp', '—')} °C    湿度 {weather.get('rh', '—')}%",
                    "small",
                    True,
                )
            )
        self.ratings(a)
        proposal = self.suggestion(str(self.today))
        if proposal:
            group = panel(self.page)
            line(
                group,
                label("今日课表", "heading"),
                None,
                btn("查看与确认", lambda: self.confirm(str(self.today), proposal)),
            )
            group.addWidget(
                label(proposal.replace("#", "").replace("**", "")[:130], "", True)
            )
        self.actions()
        line(
            self.page,
            label("近期训练", "heading"),
            None,
            btn("查看全部", lambda: self.go(1)),
        )
        self.cards(self.items[:4])

    def models(self):
        dlg = Sheet(self, "模型与 API 配置")
        choice = combo(NAMES.values(), NAMES[self.provider])
        dlg.body.addWidget(choice)
        info = label("", "tag", True)
        dlg.body.addWidget(info)
        dlg.body.addWidget(
            label(
                f"当前密钥文件  {env_path()}\n设置 Windows 用户环境变量 GARMIN_LLM_ENV 指向 .env 文件或所在目录，例如 C:\\LLM。修改系统变量后重启应用。系统变量优先于文件。",
                "",
                True,
            )
        )
        sample = QPlainTextEdit()
        sample.setReadOnly(True)
        sample.setMinimumHeight(150)
        dlg.body.addWidget(sample)
        dlg.body.addWidget(
            label(
                "仅配置所选服务。BASE_URL 为 HTTPS 接口根地址，不含 /chat/completions。模型 ID 按账号权限调整。自定义服务需兼容 OpenAI Chat Completions。豆包可用接入点 ID。",
                "small",
                True,
            )
        )
        dlg.body.addWidget(
            label(
                "生成时会将训练提示词与最多三篇论文的短摘录发送至所选服务。自动纠错最多三轮，可能增加用量。不会自动切换服务。",
                "small",
                True,
            )
        )

        def selected():
            return list(PROVIDERS)[choice.currentIndex()]

        def update():
            key = selected()
            prefix, url, model = PROVIDERS[key]
            suffix = {
                "deepseek": "FLASH_MODEL",
                "pro": "PRO_MODEL",
                "mini": "MINI_MODEL",
            }.get(key, "MODEL")
            sample.setPlainText(
                f"{prefix}_API_KEY=填写自己的密钥\n{prefix}_BASE_URL={url}\n{prefix}_{suffix}={model}"
            )
            try:
                from urllib.parse import urlsplit

                endpoint, mid, secret = configuration(key)
                info.setText(
                    f"{mid}  ·  {urlsplit(endpoint).hostname}  ·  "
                    + ("已读取密钥，未联网验证" if secret else "缺少密钥")
                )
            except (OSError, ValueError) as exc:
                info.setText(str(exc))

        choice.currentIndexChanged.connect(update)
        update()
        dlg.body.addWidget(
            btn(
                "复制配置示例",
                lambda: QApplication.clipboard().setText(sample.toPlainText()),
            )
        )

        def apply():
            self.provider = selected()
            self.prefs["provider"] = self.provider
            data.save(data.PREFS, self.prefs)
            self.go(self.active, True)
            dlg.accept()

        dlg.footer.addWidget(btn("使用所选模型", apply, "primary"))
        dlg.exec()
        dlg.deleteLater()

    def actions(self):
        group = panel(self.page)
        line(
            group,
            label("AI 教练", "heading"),
            None,
            btn(NAMES[self.provider] + " ▾", self.models),
        )
        task = combo([*TASKS.values(), ALL])
        source = combo(["本地快照", "先同步 Garmin"])
        controls = QGridLayout()
        group.addLayout(controls)
        widgets = [
            task,
            source,
            btn(
                "生成建议",
                lambda: self.run("ai", task.currentText(), source.currentIndex()),
                "primary",
            ),
            btn(
                "仅生成提示词",
                lambda: self.run("prompt", task.currentText(), source.currentIndex()),
            ),
        ]
        self.grids.append((controls, widgets, [4, 2]))
        group.addWidget(
            label(
                f"生成建议时，训练提示词和本地文献摘录将发给 {NAMES[self.provider]}。仅生成提示词保存在本地。",
                "small",
                True,
            )
        )

    def history(self):
        group = panel(self.page)
        group.addWidget(label("近 28 天跑量  /  km", "heading"))
        if self.latest and ("recent_runs" in self.m or "runs_28d_brief" in self.m):
            end = date.fromisoformat(self.latest["stamp"])
            series = data.daily_volume(self.m, end)
            total = sum(v for d, v in series)
            group.addWidget(
                label(
                    f"{series[0][0]}   —   {end}     ·     合计 {total:.2f} km     ·     跑步 {sum(v > 0 for _, v in series)} 天",
                    "tag",
                    True,
                )
            )
            group.addWidget(Bars(series, self.s["chart"], self.prefs.get("dark"), self.prefs.get("chart_color") or self.prefs.get("accent")))
            group.addWidget(
                label(
                    "每天一柱，悬停查看日期与里程。灰色短线表示当日没有跑步记录。",
                    "small",
                    True,
                )
            )
        else:
            group.addWidget(label("请先同步 Garmin，获取逐日跑量。", "small", True))
        self.page.addWidget(
            label("点击卡片填写反馈，右键或点 ··· 管理训练与计划。", "small", True)
        )
        self.cards(self.items)

    def cards(self, items):
        if not items:
            self.page.addWidget(label("暂无训练记录，请同步 Garmin。", "small"))
        for key, r in items:

            def menu(pt, k=key, x=r):
                self.menu(pt, k, x)

            card = RunCard(lambda k=key, x=r: self.edit(k, x), menu)
            self.page.addWidget(card)
            outer = box(card, True, 14, 13)
            badge = QLabel()
            color = [
                "#009d89",
                "#60ad45",
                "#299fc8",
                "#ed8136",
                "#9472ed",
                "#e2637f",
                "#e1a52d",
                "#8194ae",
            ][TYPES.index(r["kind"])]
            badge.setPixmap(icon(r["kind"], color).pixmap(33, 33))
            outer.addWidget(badge)
            middle = box(gap=3)
            outer.addLayout(middle, 1)
            middle.addWidget(
                label(
                    f"{r['date']}    ·    {r['kind']}    /    {r['status']}",
                    "tag",
                    True,
                )
            )
            middle.addWidget(label(r["name"], "", True))
            parts = [
                f"{r[k]} {unit}"
                for k, unit in [
                    ("km", "km"),
                    ("pace", "/km"),
                    ("duration", "min"),
                    ("hr", "bpm"),
                ]
                if r.get(k) not in (None, "")
            ]
            if parts:
                middle.addWidget(label("   ".join(parts), "value", True))
            more = [
                f"{name} {r[k]}"
                for k, name in [
                    ("plan_km", "计划 km"),
                    ("plan_pace", "计划配速"),
                    ("rpe", "RPE"),
                    ("fatigue", "疲劳"),
                    ("tags", "标签"),
                ]
                if r.get(k) not in ("", None)
            ]
            if more:
                middle.addWidget(label("    ·    ".join(more), "small", True))
            b = QPushButton("···")
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(
                lambda checked=False, b=b, menu=menu: menu(
                    b.mapToGlobal(b.rect().bottomLeft())
                )
            )
            b.setAccessibleName("训练操作")
            outer.addWidget(b)
            for w in card.findChildren(QLabel):
                w.setAttribute(Qt.WA_TransparentForMouseEvents)

    def menu(self, point, key, r):
        m = QMenu(self)
        for text, focus in [
            ("填写主观反馈", "rpe"),
            ("编辑训练详情", "kind"),
            ("备注与复盘标签", "tags"),
        ]:
            m.addAction(text, lambda checked=False, t=focus: self.edit(key, r, t))
        m.addAction("复制训练计划到…", lambda: self.copy_plan(r))
        states = m.addMenu("标记状态")
        for s in data.STATES:
            a = states.addAction(
                s, lambda checked=False, s=s: self.change(key, {"status": s})
            )
            a.setCheckable(True)
            a.setChecked(r["status"] == s)
        m.addSeparator()
        m.addAction("删除记录", lambda: self.remove(key))
        m.exec(point)
        m.deleteLater()

    def changed(self):
        self.items = data.records(self.m)
        self.go(self.active, True)
        self.notify("已保存到本地")

    def change(self, key, values):
        data.update(key, values)
        self.changed()

    def remove(self, key):
        if (
            QMessageBox.question(
                self,
                "删除记录",
                "从教练列表删除这条记录？保留 Garmin 原始档案。",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            == QMessageBox.Yes
        ):
            self.change(key, {"deleted": True})

    def edit(self, key, row, focus="rpe"):
        dlg = Editor(self, key, row, focus)
        if dlg.exec():
            self.changed()
        dlg.deleteLater()

    def copy_plan(self, row):
        r = data.plan_copy(row, str(self.today + timedelta(days=1)))
        self.edit("local-" + uuid.uuid4().hex, r, "date")

    def ratings(self, a):
        c = panel(self.page)
        line(
            c,
            label("主观状态", "heading"),
            None,
            btn("评分说明", lambda: scales(self)),
            btn("完整填写", self.checkin, "primary"),
        )
        grid = QGridLayout()
        c.addLayout(grid)
        cells = []
        self.quick = {}
        for k, title, opts in [
            ("doms", "DOMS / 10", range(11)),
            ("joint_pain", "关节疼痛", ["无", "有"]),
            ("energy", "今早精力 / 5", range(1, 6)),
            ("rpe_yesterday", "昨日 RPE / 10", range(1, 11)),
        ]:
            cell = QWidget()
            col = box(cell, gap=4)
            col.addWidget(label(title, "small"))
            field = combo(["未填", *opts], a.get(k))
            if k == "rpe_yesterday":
                field.insertItem(1, REST)
                if str(a.get(k)) == "0":
                    field.setCurrentIndex(1)
                field.setSizeAdjustPolicy(
                    QComboBox.AdjustToMinimumContentsLengthWithIcon
                )
                field.setMinimumContentsLength(3)
                field.setToolTip(
                    "昨日没有训练选 0；未填表示未知。可手动修改自动预选值。"
                )
            self.quick[k] = field
            field.activated.connect(lambda _, key=k, w=field: self.quick_save(key, w))
            col.addWidget(field)
            cells.append(cell)
        minutes = spin(0, 600, a.get("minutes") or 0)
        minutes.setSpecialValueText("未填")
        minutes.setKeyboardTracking(False)
        minutes.editingFinished.connect(
            lambda: (
                self.quick_save("minutes", minutes)
                if (initial_ratings(self)[0].get("minutes") or 0) != minutes.value()
                else None
            )
        )
        abnormal = combo(
            ["未填", "无", "有"],
            ("有" if a.get("abnormal_signal") else "无")
            if "abnormal_signal" in a
            else None,
        )
        abnormal.activated.connect(
            lambda _: self.quick_save("abnormal_signal", abnormal)
        )
        for k, title, field in [
            ("minutes", "可用时间 · 分钟", minutes),
            ("abnormal_signal", "异常信号", abnormal),
        ]:
            cell = QWidget()
            col = box(cell, gap=4)
            col.addWidget(label(title, "small"))
            col.addWidget(field)
            self.quick[k] = field
            cells.append(cell)
        self.grids.append((grid, cells, [6, 3, 2]))
        note = QLineEdit(a.get("pre_note") or "")
        note.setPlaceholderText("跑前备注")
        self.quick["pre_note"] = note
        note.editingFinished.connect(
            lambda: self.quick_save("pre_note", note) if note.isModified() else None
        )
        line(c, note, btn("保存体感", self.save_quick))
        detail = "、".join(
            f"{x['part']} {x['type']} {x['score']}/10"
            for x in a.get("soreness") or []
            if x.get("part")
        )
        self.rating_hint = label("", "small", True)
        self.rating_detail = detail + "    ·    " if detail else ""
        carried = self.rating_source and self.rating_source != str(self.today)
        self.rating_hint.setText(
            self.rating_detail
            + (
                f"沿用 {self.rating_source}，尚未保存到今天。请核对后保存。"
                if carried
                else "上方选项改动即保存。更多体感和不适部位请点「完整填写」。"
            )
        )
        c.addWidget(self.rating_hint)
        line(
            c,
            btn("时间与场地", lambda: self.checkin(1)),
            btn("跑后复盘", lambda: self.checkin(2)),
            None,
        )

    def save_quick(self):
        if self.today != date.today():
            return self.rollover()
        a, _ = initial_ratings(self)
        if not a:
            return self.checkin()
        write_today(self, a)
        self.rating_hint.setText(self.rating_detail + "已保存到今天。")
        self.notify("今日体感已保存")

    def quick_save(self, key, w):
        if (
            self.active != 0
            or self.quick.get(key) is not w
            or date.today() != self.today
        ):
            return
        a, _ = initial_ratings(self)
        if key == "minutes":
            if 0 < w.value() < 5:
                w.setValue(a.get(key) or 0)
                return self.notify("可用时间请填 5–600 分钟，0 表示未填")
            if w.value():
                a[key] = w.value()
            else:
                a.pop(key, None)
        elif key == "pre_note":
            a[key] = w.text().strip()
            w.setModified(False)
        elif not w.currentIndex():
            a.pop(key, None)
        elif key == "abnormal_signal":
            a[key] = w.currentText() == "有"
        elif key == "joint_pain":
            a[key] = w.currentText()
        else:
            a[key] = 0 if w.currentText() == REST else int(w.currentText())
        if (
            key == "doms"
            and a.get("doms") == 0
            and any(x.get("type") == "DOMS" for x in a.get("soreness") or [])
        ):
            w.setCurrentText(str(initial_ratings(self)[0].get("doms", "未填")))
            QMessageBox.information(
                self,
                "核对 DOMS",
                "已有分部位肌肉酸痛记录，请在完整表单中一起核对后保存。",
            )
            self.checkin()
            return
        write_today(self, a)
        self.rating_hint.setText(self.rating_detail + "已保存到今天。")
        self.notify("今日主观状态已保存")

    def dossier(self):
        dlg = Dossier(self, PROFILE_FILE)
        if dlg.exec():
            self.profile = profile.load(PROFILE_FILE)
            self.go(self.active, True)
            self.notify("长期档案已保存，下次生成建议时使用")
        dlg.deleteLater()

    def checkin(self, tab=0):
        dlg = Checkin(self, tab)
        if dlg.exec():
            self.changed()
        dlg.deleteLater()

    def suggestion(self, day):
        confirmed = read_text(OUTPUT_DIR / "plans" / f"{day}.md")
        draft = read_text(OUTPUT_DIR / day / "coach" / "01_daily_plan.md") or read_text(
            OUTPUT_DIR
            / str(self.today - timedelta(days=1))
            / "coach"
            / "04_tomorrow_plan.md"
        )
        if "复算合计" not in draft:
            draft = ""
        return (
            confirmed
            or draft.partition("\n\n")[2]
            or "  ".join(data.week(self.today).get(day, ()))
        )

    def confirm(self, day, proposal):
        from garmin.plans import save

        dlg = Sheet(self, f"{day}   确认课表")
        dlg.body.addWidget(
            label(
                "填入训练内容、里程或时长、强度。关键课可在开头加「关键课｜」。",
                "small",
                True,
            )
        )
        w = QPlainTextEdit(read_text(OUTPUT_DIR / "plans" / f"{day}.md") or proposal)
        w.setMinimumHeight(240)
        dlg.body.addWidget(w)

        def commit():
            text, _, note = w.toPlainText().strip().partition("\n执行备注：")
            try:
                save(
                    OUTPUT_DIR,
                    date.fromisoformat(day),
                    text.removeprefix("关键课｜"),
                    key=text.startswith("关键课｜"),
                    note=note,
                )
            except ValueError as e:
                return QMessageBox.warning(dlg, "课表", str(e))
            dlg.accept()

        dlg.footer.addWidget(btn("保存课表", commit, "primary"))
        if dlg.exec():
            self.go(self.active, True)
        dlg.deleteLater()

    def revise_week(self, raw, errors):
        if self.proc:
            return self.showlog()
        dlg = Sheet(self, "继续调整周计划")
        dlg.body.addWidget(
            label(
                "将当前草案、冲突和你的意见发给 "
                + NAMES[self.provider]
                + "。通过校验后更新草案，已确认课表保持原样。",
                "small",
                True,
            )
        )
        preview = QTextBrowser()
        preview.setMarkdown(raw)
        preview.setMinimumHeight(220)
        dlg.body.addWidget(preview)
        edit = QPlainTextEdit()
        edit.setPlaceholderText("例如保留周六间歇，周日休跑，把长跑移到周一。")
        if errors:
            edit.setPlainText("请把以下重课隔开，优先与附近的休息日对调。")
        dlg.body.addWidget(edit)
        dlg.footer.addWidget(btn("提交并重新核对", dlg.accept, "primary"))
        if dlg.exec():
            note = edit.toPlainText().strip()
            if note or errors:
                self.run(
                    "ai",
                    "周计划",
                    feedback=raw[:7000]
                    + "\n核对结果："
                    + " ".join(errors)
                    + "\n本次意见："
                    + note[:1500],
                )
        dlg.deleteLater()

    def week(self):
        limits = data.load(data.LIMITS)
        from garmin.spacing import week_start

        start = week_start(self.today, self.m)
        dates = [start + timedelta(days=i) for i in range(7)]
        if getattr(self, "week_origin", None) != start:
            self.selected_day = start
            self.week_origin = start
        state = (
            "今日已有运动，明天起排。"
            if start != self.today
            else "今日尚无运动记录，今天起排。"
        )
        if self.latest.get("stamp") != str(self.today):
            state = "今日尚未同步，暂从今天起排。"
        plan, raw = data.week_draft(self.today)
        current = getattr(self, "selected_day", None)
        if current not in dates:
            current = dates[0]
        self.selected_day = current
        line(
            self.page,
            label(f"{dates[0]:%m.%d}  —  {dates[-1]:%m.%d}", "heading"),
            None,
            btn("生成未来七天", lambda: self.run("ai", "周计划"), "primary"),
        )
        self.page.addWidget(
            label(
                f"{state}生成或重排会把训练提示词和文献摘录发送至 {NAMES[self.provider]}。",
                "small",
                True,
            )
        )
        from garmin import spacing

        confirmed_view = {
            str(d): read_text(OUTPUT_DIR / "plans" / f"{d}.md")
            for d in [start - timedelta(days=1), *dates, dates[-1] + timedelta(days=1)]
        }
        errors = spacing.review(plan, confirmed_view)
        if errors:
            alert = panel(self.page, "hero")
            alert.addWidget(label("需要调整 · 连续重课", "heading"))
            for error in errors:
                alert.addWidget(label(error, "", True))
        self.page.addWidget(label(spacing.RULE, "small", True))
        if raw:
            self.page.addWidget(
                btn("继续讨论 · 修改这份周计划", lambda: self.revise_week(raw, errors))
            )
        board = QScrollArea()
        board.setWidgetResizable(True)
        board.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        holder = QWidget()
        holder.setObjectName("page")
        row = box(holder, True, 0, 7)
        board.setWidget(holder)
        self.page.addWidget(board)
        self.tiles = []
        confirmed = {}
        for i, d in enumerate(dates):
            key = str(d)
            title, km, duration, _ = plan.get(key, ("待安排", "", "", ""))
            saved = confirmed[key] = read_text(OUTPUT_DIR / "plans" / f"{key}.md")
            if saved:
                title = saved.removeprefix("关键课｜").splitlines()[0]
            info = duration or ("查看详情" if saved else "可设置时间")
            if key in limits:
                info = f"限 {limits[key]} 分" if limits[key] else "休跑"
            badge = (
                "待安排"
                if title == "待安排"
                else data.category({"name": title}, "力量" not in title)
            )
            if "休息" in title or "休跑" in title:
                badge = "休跑"
            if "长距离" in title or "长有氧" in title:
                badge = "长距离有氧"
            heading = (
                "今天"
                if d == self.today
                else "明天"
                if d == self.today + timedelta(days=1)
                else "周" + WEEKDAYS[d.weekday()]
            ) + f"  {d:%m/%d}"
            tile = DayTile(
                lambda day=d: self.pick_day(day),
                current == d,
                key,
                heading,
                title,
                "已确认" if saved else km or "—",
                info,
                badge,
                self.s["small"],
            )
            self.tiles.append(tile)
            row.addWidget(tile, 1)
        row.setSizeConstraint(QLayout.SetMinimumSize)
        board.setFixedHeight(
            row.sizeHint().height()
            + board.horizontalScrollBar().sizeHint().height()
            + 6
        )
        active = self.tiles[dates.index(current)]
        QTimer.singleShot(
            0,
            lambda: (
                board.ensureWidgetVisible(active, 6, 0)
                if active in self.tiles and self.active == 2
                else None
            ),
        )
        if all(str(d) in plan for d in dates):
            totals = [
                x.replace("**", "")
                for x in raw.splitlines()
                if x.startswith(("**复算合计", "目标 ", "距离占比"))
            ]
            if totals:
                self.page.addWidget(
                    label("AI 草案  ·  " + "\n".join(totals), "tag", True)
                )
        elif plan:
            self.page.addWidget(
                label("上次草案仅覆盖部分日期，可重新生成完整七天。", "small", True)
            )
        stamp = str(current)
        title, km, duration, detail = plan.get(stamp, ("", "", "", ""))
        saved = confirmed[stamp]
        proposal = f"{title}  {km}  {duration}\n{detail}".strip()
        group = panel(self.page, "hero")
        group.addWidget(
            label(
                f"{current:%m 月 %d 日}   周{WEEKDAYS[current.weekday()]}    /    "
                + ("已确认" if saved else "训练草案" if proposal else "待安排"),
                "tag",
            )
        )
        if saved:
            group.addWidget(label(saved, "", True))
        elif proposal:
            group.addWidget(label(f"{title}    {km}    {duration}", "heading", True))
            for segment in detail.split("；"):
                if segment.strip():
                    group.addWidget(label(segment.strip(), "", True))
        else:
            group.addWidget(
                label("可直接填写当天课表，或生成未来七天的训练计划。", "", True)
            )
        line(
            group,
            btn(
                "编辑确认课表" if saved else "编辑并确认当天",
                lambda: self.confirm(stamp, proposal),
            ),
            None,
        )
        adjust = panel(self.page)
        self.limit_minutes = spin(-1, 600, limits.get(stamp, -1))
        self.limit_minutes.setSpecialValueText("无限制")
        self.limit_minutes.setSuffix(" 分钟")
        line(adjust, label("当日可用时间", "heading"), None, self.limit_minutes)
        grid = QGridLayout()
        adjust.addLayout(grid)
        actions = [
            btn(f"{v} 分" if v else "休跑", lambda v=v: self.limit_minutes.setValue(v))
            for v in [0, 30, 45, 60, 90]
        ]
        self.grids.append((grid, actions, [5, 3, 2]))
        line(
            adjust,
            btn("清除限制", lambda: self.set_limit(None)),
            None,
            btn("仅保存", lambda: self.set_limit(self.limit_minutes.value())),
            btn(
                "保存并重排",
                lambda: self.set_limit(self.limit_minutes.value(), True),
                "primary",
            ),
        )
        self.page.addWidget(label("近期训练", "heading"))
        self.cards(self.items[:4])

    def pick_day(self, day):
        self.selected_day = day
        self.go(2, True)

    def set_limit(self, value, rerun=False):
        if self.proc:
            return self.showlog()
        limits = data.load(data.LIMITS)
        key = str(self.selected_day)
        if value is None or value < 0:
            limits.pop(key, None)
        else:
            limits[key] = value
        data.save(data.LIMITS, limits)
        self.go(2, True)
        self.notify(
            f"{key}  "
            + (
                "已清除时间限制"
                if key not in limits
                else "已设为休跑"
                if not value
                else f"已保存 {value} 分钟"
            )
        )
        if rerun:
            self.run("ai", "周计划")

    def reports(self):
        self.actions()
        dates = sorted(
            {
                str(self.today),
                *(p.parent.name for p in OUTPUT_DIR.glob("????-??-??/coach")),
            },
            reverse=True,
        )
        day = combo(dates)
        task = combo(TASKS.values(), getattr(self, "last_task", None))
        view = QTextBrowser()
        view.setOpenLinks(False)
        view.setMinimumHeight(390)

        def show():
            path = (
                OUTPUT_DIR
                / day.currentText()
                / "coach"
                / list(TASKS)[task.currentIndex()]
            )
            text = read_text(path)
            if text and task.currentIndex() in (0, 3) and "复算合计" not in text:
                text = "**旧版报告，未校验日期和时长，请重新生成后使用。**\n\n" + text
            view.setMarkdown(text) if text else view.setPlainText(
                "当天尚未生成这项报告。"
            )
            copy.setEnabled(bool(text))
            copy.setProperty("raw", text)

        def copy_text():
            QApplication.instance().clipboard().setText(copy.property("raw"))
            self.notify("已复制报告全文")

        copy = btn("复制全文", copy_text)
        line(self.page, day, task, None, copy)
        self.page.addWidget(view, 1)
        day.currentIndexChanged.connect(show)
        task.currentIndexChanged.connect(show)
        show()

    def initialize(self):
        if getattr(self,"setup_process",None) is not None:
            return self.notify("环境选择窗口已打开")
        proc=QProcess(self)
        self.setup_process=proc
        def end(code):
            self.setup_process=None
            proc.deleteLater()
            if code==0:
                welcome(self)
            elif code!=2:
                self.notify("环境配置失败，请查看 launcher.log")
        proc.finished.connect(lambda code,status:end(code if status==QProcess.NormalExit else 1))
        proc.errorOccurred.connect(lambda err:end(1) if err==QProcess.FailedToStart else None)
        proc.start(str(ROOT/"个人跑步教练.exe"),["--setup"])

    def settings(self):
        self.page.addWidget(btn("新手指引", lambda: welcome(self)))
        launcher = ROOT / "个人跑步教练.exe"
        if launcher.is_file():
            switch = btn(
                "更换 Python 环境",
                lambda: os.startfile(str(launcher), arguments="--setup"),
            )
            switch.setToolTip(sys.executable)
            self.page.addWidget(switch)
            self.page.addWidget(btn("重新初始化", self.initialize))
            self.page.addWidget(label("先选择 Python，再走一遍新手指引。取消选择可退出，保留原有档案和训练记录。","small",True))
            self.page.addWidget(
                label(
                    f"当前 Python {sys.version.split()[0]} · 更换后下次启动生效",
                    "small",
                    True,
                )
            )
        p = profile.load(PROFILE_FILE)
        rn = p.get("runner") or {}
        person = panel(self.page)
        person.addWidget(label("跑者信息", "heading"))
        person.addWidget(
            label(
                "性别、年龄和目标水平会写入 profile.yaml；AI 据此选择更适用的文献，并调整训练量、强度与恢复。",
                "small",
                True,
            )
        )
        sex = combo(profile.SEXES, rn.get("sex") or "未填")
        age = spin(0, 110, int(rn.get("age") or 0))
        age.setSpecialValueText("未填")
        age.setSuffix(" 岁")
        level = combo(profile.LEVELS, rn.get("level") or "未选")
        f = form(person)
        f.addRow("性别", sex)
        f.addRow("年龄", age)
        f.addRow("目标水平", level)
        person.addWidget(
            label(
                "目标水平：大众跑者（健康完赛/稳步提升）、进阶跑者（系统训练并有成绩目标）、精英运动员（参考田径二级成绩，任一项达到即可）。\n男子全马 ≤ 2:51:30，半马 ≤ 1:17:30。女子全马 ≤ 3:20:40，半马 ≤ 1:33:35。\n仅用于训练和文献匹配。手动选择优先，未填性别时沿用通用估计。",
                "small",
                True,
            )
        )

        def save_runner():
            current = profile.load(PROFILE_FILE)
            current["runner"] = {
                "sex": sex.currentText(),
                "age": int(age.value()),
                "level": level.currentText(),
            }
            if PROFILE_FILE.exists():
                try:
                    backup = ROOT / ".state" / "profile.yaml.bak"
                    backup.parent.mkdir(parents=True, exist_ok=True)
                    backup.write_text(
                        PROFILE_FILE.read_text(encoding="utf-8"), encoding="utf-8"
                    )
                except OSError:
                    pass
            profile.save(PROFILE_FILE, current)
            self.profile = current
            self.notify("个性化设置已保存，下次生成建议时生效")

        line(person, None, None, btn("保存跑者信息", save_runner, "primary"))
        look = panel(self.page)
        look.addWidget(label("外观与字号", "heading"))
        theme = combo(["浅色", "深色"], "深色" if self.prefs.get("dark") else "浅色")
        inputs = {}
        f = form(look)
        f.addRow("主题", theme)
        colors = {k:self.prefs[k] for k in ("accent","chart_color") if self.prefs.get(k)}
        swatches = {}

        def preview(*_):
            dark = bool(theme.currentIndex())
            accent, mint, _, primary, _ = theme_colors(dict(colors, dark=dark))
            for k,b in swatches.items():
                raw = colors.get(k)
                value = primary if k=="accent" else readable(raw or colors.get("accent","#5cb7cc"),"#192b35" if dark else "#ffffff",3)
                text = "#ffffff" if luminance(value)<.18 else "#000000"
                b.setText((raw or ("跟随主题" if k=="chart_color" else "系统默认"))+"   ·   选择颜色")
                b.setStyleSheet(f"background:{value};color:{text};border:1px solid {accent};")
            sample.setStyleSheet(f"background:{mint};color:{accent};padding:8px;border-radius:8px;")

        def choose(k):
            initial = colors.get(k) or colors.get("accent") or ("#007660" if k=="accent" else "#5cb7cc")
            color = QColorDialog.getColor(QColor(initial),self,"选择颜色")
            if color.isValid():
                colors[k] = color.name()
                preview()

        def clear_color(k):
            colors.pop(k,None)
            preview()

        for k,name in [("accent","主题色"),("chart_color","跑量柱状图")]:
            row = box(h=True)
            swatches[k] = btn("",lambda key=k: choose(key))
            swatches[k].setObjectName(k)
            row.addWidget(swatches[k],1)
            row.addWidget(btn("重置",lambda key=k: clear_color(key)))
            f.addRow(name,row)
        sample = label("选中效果预览 · 自动调整明暗以保证可读性", "small", True)
        f.addRow(sample)
        theme.currentIndexChanged.connect(preview)
        preview()
        for name, k in zip(NAMES, SIZES):
            inputs[k] = spin(8, 36, self.s[k])
            inputs[k].setSuffix(" pt")
            f.addRow(name, inputs[k])

        def apply(default=False):
            prefs = (
                {}
                if default
                else dict(
                    dark=bool(theme.currentIndex()),
                    fonts={k: w.value() for k, w in inputs.items()},
                    **colors,
                )
            )
            prefs["provider"] = self.provider
            data.save(data.PREFS, prefs)
            self.prefs = prefs
            self.s = style(QApplication.instance(), prefs)
            self.init()
            self.notify("外观已保存")

        line(
            look,
            btn("恢复默认", lambda: apply(True)),
            None,
            btn("应用并保存", apply, "primary"),
        )
        self.page.addWidget(label("更多工具", "heading"))
        line(
            self.page,
            btn("输出目录", lambda: os.startfile(OUTPUT_DIR)),
            btn("日志目录", lambda: os.startfile(ROOT / "logs")),
            btn("重新读取", self.reload),
        )

    def reload(self):
        self.refresh()
        self.go(self.active)
        self.notify("本地快照已重新读取")

    def showlog(self):
        dlg = Sheet(self, "运行日志")
        view = QPlainTextEdit()
        view.setReadOnly(True)
        view.setMinimumHeight(370)

        def fill():
            text = self.log or self.status
            if view.toPlainText() != text:
                view.setPlainText(text)
                view.moveCursor(QTextCursor.End)

        fill()
        t = QTimer(dlg)
        t.timeout.connect(fill)
        t.start(600)
        dlg.body.addWidget(view)
        dlg.footer.insertWidget(0, btn("日志目录", lambda: os.startfile(ROOT / "logs")))
        dlg.exec()
        dlg.deleteLater()

    def run(self, kind, task="", sync=False, feedback=""):
        if self.proc:
            return self.showlog()
        if date.today() != self.today:
            self.refresh()
            self.go(self.active)
            return self.notify("日期已更新，请重新选择操作")
        args = [
            "-X",
            "utf8",
            "-u",
            str(ROOT / "bin/main.py"),
            "brief",
            "--no-clipboard",
        ]
        args += (
            ["--input", str(self.input_path)]
            if self.input_path.exists()
            else ["--no-input"]
        )
        if kind == "sync":
            args += ["--sync-only"]
        else:
            if not sync:
                if not self.latest:
                    return self.notify("请先同步 Garmin，再使用本地快照")
                args += ["--render-only", str(self.latest["path"]), "--today"]
            names = [k for k, v in TASKS.items() if task in (v, ALL)]
            args += ["--templates", ",".join(names)]
            if kind == "ai":
                try:
                    url, model, key = configuration(self.provider)
                except (ValueError, OSError) as exc:
                    return self.notify(str(exc))
                if not key:
                    self.notify(
                        f"请在 {env_path()} 配置 {PROVIDERS[self.provider][0]}_API_KEY"
                    )
                    return self.models()
                args += ["--coach", self.provider]
                self.last_task = TASKS[names[0]]
        self.log = ""
        proc = self.proc = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        env.remove("GARMIN_WEEK_FEEDBACK")
        if feedback:
            env.insert("GARMIN_WEEK_FEEDBACK", feedback)
        proc.setProcessEnvironment(env)
        proc.setWorkingDirectory(str(ROOT))
        proc.setProcessChannelMode(QProcess.MergedChannels)

        def read():
            chunk = bytes(proc.readAllStandardOutput()).decode("utf8", "replace")
            safe = "\n".join(
                x
                for x in chunk.split("\n")
                if not any(
                    k in x.lower()
                    for k in (
                        "token",
                        "cookie",
                        "password",
                        "api_key",
                        "密码",
                        "bearer",
                    )
                )
            )
            self.log = (self.log + safe)[-35000:]
            if safe.strip():
                logging.info("%s", safe.strip())
                self.notify("运行中  ·  " + safe.strip().splitlines()[-1][:45])

        def done(code, *_):
            if self.proc is not proc:
                return
            read()
            self.proc = None
            proc.deleteLater()
            self.refresh()
            self.go(
                (2 if task == "周计划" else 3)
                if not code and kind == "ai"
                else self.active
            )
            if code:
                self.notify("任务未完成，请查看运行日志")
            elif kind == "sync":
                count = sum(
                    str(self.today) in self.values.get(k, {}) for k, _ in BODY_METRICS
                )
                self.notify(f"同步完成，今日身体指标 {count}/6 项")
            elif kind == "prompt":
                self.notify("已保存提示词")
                os.startfile(OUTPUT_DIR / str(self.today))
            else:
                self.notify("已生成建议 · " + task)

        def fail(err):
            logging.error("Process error %s", proc.errorString())
            if err == QProcess.FailedToStart:
                self.log = proc.errorString()
                done(1)

        proc.readyReadStandardOutput.connect(read)
        proc.finished.connect(done)
        proc.errorOccurred.connect(fail)
        self.notify("正在执行任务…")

        proc.start(str(Path(sys.executable).with_name("pythonw.exe")), args)

    def closeEvent(self, e):
        if self.proc:
            e.ignore()
            self.notify("任务仍在执行，请完成后关闭窗口")
        else:
            e.accept()


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setWindowIcon(icon("logo"))
    window = Window()
    window.show()
    if (ROOT/"bin"/"first-run.flag").is_file():
        QTimer.singleShot(0, lambda: welcome(window, automatic=True))
    logging.info("Desktop ready, %s metrics available", len(window.values))
    return app.exec()
