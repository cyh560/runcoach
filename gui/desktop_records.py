import re
from datetime import date, datetime, timedelta
from copy import deepcopy
import yaml
from desktop_ui import *
from garmin import profile, history
from garmin.config import GUI_DEFAULTS_FILE, SUBJECTIVE_HISTORY
import training_store as data


def text_area(value="", hint="", lines=3):
    w = QPlainTextEdit(value or "")
    w.setPlaceholderText(hint)
    w.setFixedHeight(w.fontMetrics().height() * lines + 38)
    return w


def section(layout, title, description=""):
    card = panel(layout)
    card.addWidget(label(title, "heading", True))
    if description:
        card.addWidget(label(description, "small", True))
    return card


class RecordDialog(QDialog):
    def __init__(self, parent, title, tabs):
        super().__init__(parent)
        self.setWindowTitle(title)
        fit(self, 790, 805)
        outer = box(self, pad=12)
        self.head = line(outer, label(title, "heading"), None)
        self.tabs = QTabWidget()
        self.tabs.setUsesScrollButtons(True)
        outer.addWidget(self.tabs, 1)
        self.groups = []
        for name in tabs:
            area, layout = scroll()
            self.tabs.addTab(area, name)
            self.groups.append(layout)
        self.footer = line(
            outer, None, btn("取消", self.reject), btn("保存", self.commit, "primary")
        )

    def finish(self, index=0):
        for layout in self.groups:
            layout.addStretch()
        self.tabs.setCurrentIndex(index)

    def warn(self, text, index):
        self.tabs.setCurrentIndex(index)
        QMessageBox.warning(self, "请核对填写内容", text)


class Dossier(RecordDialog):
    def __init__(self, parent, path):
        super().__init__(
            parent, "长期档案", ["长期约束", "周期与赛事", "身体与器械", "成绩与配速"]
        )
        self.path = path
        self.original = path.read_bytes() if path.exists() else None
        p = self.start = profile.load(path)
        constraints = p["constraints"]
        first, race, body, perf = self.groups
        c = section(
            first,
            "每周训练安排",
            "保存到 profile.yaml，持续用于后面的训练计划。临时变动请在「周计划」里调整。",
        )
        f = form(c)
        self.days = spin(1, 7, constraints["weekly_days"])
        self.long = combo(
            ["周" + d for d in "一二三四五六日"] + ["不固定"],
            constraints["long_run_day"],
        )
        self.km = QLineEdit(constraints["target_weekly_km"])
        self.pace = QLineEdit(constraints["target_average_pace"])
        self.km.setPlaceholderText("例如 60 或 62.5，可留空")
        self.pace.setPlaceholderText("例如 4:30，可留空")
        for title, w in [
            ("每周训练天数", self.days),
            ("长距离日", self.long),
            ("目标周跑量 · km", self.km),
            ("目标周均配速 · /km", self.pace),
        ]:
            f.addRow(title, w)
        c.addWidget(
            label(
                "周均配速按整周总用时除以总距离计算，含热身、冷身和组间恢复。",
                "small",
                True,
            )
        )
        f = form(section(first, "场地与其他长期约束"))
        self.track = text_area(
            constraints["track_access"], "可用场地、固定队训时段、下雨时的替代场地"
        )
        self.rules = text_area(
            constraints.get("standing_rules", ""),
            "例如每周三无法训练、晚间不安排强度课",
        )
        f.addRow("场地与时段", self.track)
        f.addRow("其他长期约束", self.rules)
        f = form(section(race, "训练周期"))
        self.phase = combo(profile.PHASES)
        self.phase.setEditable(True)
        self.phase.setCurrentText(p["goals"]["phase"])
        self.phase_note = text_area(p["goals"]["phase_note"], "本周期训练重点", 2)
        f.addRow("当前周期", self.phase)
        f.addRow("周期备注", self.phase_note)
        self.races = []
        self.race_list = section(
            race, "目标赛事", "优先级 A 最高。赛事日期用于计算倒计时。"
        )
        self.race_list.addWidget(btn("＋ 添加赛事", self.add_race))
        for r in p["goals"]["races"]:
            self.add_race(r)
        self.lists = {}
        for k, title, hint in [
            ("weak_points", "身体薄弱环节", "记录反复出现的不适或动作短板"),
            ("injury_history", "伤病史", "时间、部位和恢复情况"),
            ("strength_equipment", "可用力量器械", "健身房、哑铃、弹力带等"),
        ]:
            c = section(body, title, "每行一条")
            self.lists[k] = text_area("\n".join(p[k]), hint)
            c.addWidget(self.lists[k])
        self.pbs = {}
        f = form(
            section(
                perf,
                "个人最好成绩 · PB",
                "使用分:秒或时:分:秒，赛季最佳由 Garmin 活动另行计算。",
            )
        )
        for k in profile.PB_KEYS:
            self.pbs[k] = QLineEdit(p["performance"]["pbs"][k])
            f.addRow(profile.PB_LABEL[k], self.pbs[k])
        f = form(section(perf, "参考配速", "用于本地计算，留空时按现有规则估算。"))
        self.refs = {}
        for k in ("E", "M"):
            self.refs[k] = QLineEdit(p["performance"]["pace_ref"][k])
            self.refs[k].setPlaceholderText("分:秒")
            f.addRow(k + " 跑 · /km", self.refs[k])
        self.retry = spin(0, 30, p["settings"]["strength_sets_retry_days"])
        form(section(perf, "数据采集")).addRow("力量动作补抓天数", self.retry)
        self.finish()

    def add_race(self, r=None):
        item = r or {}
        c = panel(self.race_list, "hero")
        name = QLineEdit(item.get("name", ""))
        stamp = QDateEdit(
            QDate.fromString(item["date"], Qt.ISODate)
            if item.get("date")
            else QDate.currentDate()
        )
        stamp.setCalendarPopup(True)
        stamp.setDisplayFormat("yyyy-MM-dd")
        target = QLineEdit(item.get("target", ""))
        rank = combo(["A", "B", "C"], item.get("priority", "B"))
        row = (name, stamp, target, rank)
        self.races.append(row)

        def remove():
            self.races.remove(row)
            c.parentWidget().deleteLater()

        line(c, label("赛事"), name, btn("移除", remove))
        f = form(c)
        f.addRow("日期", stamp)
        f.addRow("目标成绩", target)
        f.addRow("优先级", rank)
        if not r:
            name.setFocus()
            QTimer.singleShot(0, lambda: self.tabs.widget(1).ensureWidgetVisible(name))

    def commit(self):
        p = deepcopy(self.start)
        km = self.km.text().strip()
        if km and (
            not re.fullmatch(r"\d+(\.\d+)?", km) or not 0 < float(km) < float("inf")
        ):
            return self.warn("周跑量请填正数或留空。", 0)
        for field, index in [(self.pace, 0), *((w, 3) for w in self.refs.values())]:
            pace = field.text().strip()
            if pace and (
                not re.fullmatch(r"\d{1,2}:[0-5]\d", pace) or pace in ("0:00", "00:00")
            ):
                return self.warn("配速请填分:秒，例如 4:30。", index)
        p["constraints"].update(
            weekly_days=self.days.value(),
            long_run_day=self.long.currentText(),
            target_weekly_km=km,
            target_average_pace=self.pace.text().strip(),
            track_access=self.track.toPlainText().strip(),
            standing_rules=self.rules.toPlainText().strip(),
        )
        races = []
        for name, stamp, target, rank in self.races:
            if not name.text().strip():
                return self.warn("请填写赛事名称或移除空白赛事。", 1)
            races.append(
                dict(
                    name=name.text().strip(),
                    date=stamp.date().toString(Qt.ISODate),
                    target=target.text().strip(),
                    priority=rank.currentText(),
                )
            )
        p["goals"].update(
            phase=self.phase.currentText().strip() or "不确定",
            phase_note=self.phase_note.toPlainText().strip(),
            races=races,
        )
        for k, w in self.lists.items():
            p[k] = [x.strip() for x in w.toPlainText().splitlines() if x.strip()]
        for k, w in self.pbs.items():
            pb = w.text().strip()
            if pb and not re.fullmatch(r"(?:\d{1,2}:)?\d{1,2}:[0-5]\d", pb):
                return self.warn(profile.PB_LABEL[k] + " 成绩请填分:秒或时:分:秒。", 3)
            p["performance"]["pbs"][k] = pb
        p["performance"]["pace_ref"] = {
            k: w.text().strip() for k, w in self.refs.items()
        }
        p["settings"]["strength_sets_retry_days"] = self.retry.value()
        if self.original != (self.path.read_bytes() if self.path.exists() else None):
            return self.warn("档案已在别处修改，请重新打开后编辑。", 0)
        if self.original:

            try:
                raw = yaml.safe_load(self.original)
            except yaml.YAMLError:
                return self.warn("原档案无法解析，未写入。", 0)

            def extra(a, b):
                if isinstance(a, dict):
                    return not isinstance(b, dict) or any(
                        str(k) not in b or extra(v, b[str(k)]) for k, v in a.items()
                    )
                if isinstance(a, list) and a and isinstance(a[0], dict):
                    return any(
                        set(v) - {"name", "date", "priority", "target"} for v in a
                    )
                return False

            if not isinstance(raw, dict) or extra(raw, p):
                return self.warn("原档案包含无法识别的字段，已保留原文件。", 0)
            from garmin.coach import atomic_text

            atomic_text(
                self.path.with_suffix(".yaml.bak"),
                self.original.decode("utf-8"),
            )
        profile.save(self.path, p)
        self.accept()


def split_items(text):
    return list(
        dict.fromkeys(x.strip() for x in re.split("[、，,]", text) if x.strip())
    )


def latest_input(path):

    if path.exists():
        return data.load(path), path.parent.name
    for f in sorted(path.parent.parent.glob("????-??-??/checkin.json"), reverse=True):
        if f.parent.name >= path.parent.name:
            continue
        try:
            date.fromisoformat(f.parent.name)
            obj = data.load(f)
        except (OSError, ValueError):
            continue
        if obj:
            return obj, f.parent.name
    return {}, None


REST = "0 · 昨日未训练"


def initial_ratings(owner):
    values, source = latest_input(owner.input_path)
    if source == str(owner.today):
        return values, source
    m = owner.m
    yesterday = str(owner.today - timedelta(days=1))
    if (
        owner.latest.get("stamp") == str(owner.today)
        and str(m.get("activity_sync", "")).startswith(str(owner.today))
        and "已取完活动列表" in m["activity_sync"]
        and all(
            isinstance(m.get(k), list) for k in ("recent_runs", "other_activities_14d")
        )
    ):
        trained = any(
            r.get("date") == yesterday
            for k in ("recent_runs", "other_activities_14d")
            for r in m[k]
        )
        if not trained:
            values["rpe_yesterday"] = 0
        elif values.get("rpe_yesterday") == 0:
            values["rpe_yesterday"] = None
    return values, source


def write_today(owner, a):
    data.save(owner.input_path, a)
    history.save(owner.today, a, path=owner.history_path)


class Checkin(RecordDialog):
    def __init__(self, owner, tab=0):
        from desktop_forms import scales

        super().__init__(owner, "主观状态", ["跑前体感", "时间与场地", "跑后复盘"])
        self.head.addWidget(btn("评分说明", lambda: scales(self)))
        self.footer.itemAt(self.footer.count() - 1).widget().setText("保存今天")
        self.head.insertWidget(1, label(str(owner.today), "tag"))
        self.path = owner.input_path
        self.prev = data.load(self.path)
        self.defaults_path = owner.defaults_path
        self.fields = {}
        pre, time, post = self.groups
        c = section(
            pre,
            "今天感觉如何？",
            "未填表示未知，DOMS 0 表示无酸痛。点右上角查看四项评分说明。",
        )
        f = form(c)
        for k, title, lo, hi in [
            ("doms", "整体 DOMS / 10", 0, 10),
            ("energy", "今早精力 / 5", 1, 5),
            ("rpe_yesterday", "昨日 RPE / 10", 1, 10),
        ]:
            self.fields[k] = combo(["未填", *range(lo, hi + 1)])
            if k == "rpe_yesterday":
                self.fields[k].insertItem(1, REST)
                self.fields[k].setToolTip(
                    "今日已同步且昨天没有活动记录时预选 0，可手动修改。"
                )
            f.addRow(title, self.fields[k])
        self.joint = combo(["未填", "无", "有"])
        f.addRow("关节疼痛", self.joint)
        self.flex_fields = {
            "low_reason": ("近期少跑原因", ["未填","正常训练","时间或场地","疲劳或伤病","两者都有"]),
            "week_access": ("未来七天时间", ["未填","正常","充足","科研或出行忙","无时间或场地"]),
            "recovery_now": ("当前恢复", ["未填","恢复良好","仍疲劳","伤病未愈"]),
        }
        for field,(title,values) in self.flex_fields.items():
            self.fields[field]=combo(values)
            f.addRow(title,self.fields[field])
        self.abnormal = QCheckBox("食欲下降、莫名烦躁等")
        f.addRow("异常信号", self.abnormal)
        self.fields["pre_note"] = text_area("", "睡醒后的感觉、热身状态等", 2)
        f.addRow("跑前感受", self.fields["pre_note"])
        self.sores = []
        self.post_sores = []
        self.list = section(
            pre, "跑前肌肉与关节", "可分别记录多个部位的类型、分数和备注。"
        )
        self.list.addWidget(btn("＋ 添加跑前不适部位", self.add))
        c = section(time, "今天怎么练")
        self.fields["minutes"] = spin(5, 600, 60)
        self.fields["minutes"].setSuffix(" 分钟")
        form(c).addRow("可用时间", self.fields["minutes"])
        line(
            c,
            *[
                btn(str(m), lambda m=m: self.fields["minutes"].setValue(m))
                for m in [30, 45, 60, 90, 120]
            ],
        )
        self.fields["time_slot"] = QLineEdit()
        self.fields["time_slot"].setPlaceholderText("例如 下午 4～6 点")
        form(c).addRow("大致时间段", self.fields["time_slot"])
        self.venues = [QCheckBox(n) for n in ["操场", "跑步机", "公路"]]
        line(c, label("场地 · 多选"), *self.venues, None)
        self.fields["venue_other"] = QLineEdit()
        form(c).addRow("其他场地", self.fields["venue_other"])
        c = section(time, "跑鞋、天气与补充")
        self.fields["shoes"] = QLineEdit()
        self.fields["shoes"].setPlaceholderText("从鞋柜选择，或输入型号，用顿号分隔")
        line(c, self.fields["shoes"], btn("选择跑鞋", self.shoes))
        f = form(c)
        self.fields["weather"] = QLineEdit()
        self.fields["weather"].setPlaceholderText("留空使用最近一次跑步的城市")
        f.addRow("天气地点", self.fields["weather"])
        self.fields["note"] = text_area("", "训练意愿、比赛安排、伤病顾虑等")
        f.addRow("补充说明", self.fields["note"])
        c = section(
            post,
            "跑后复盘",
            "报告按训练日期匹配体感。一天多练时请选中主课，活动编号也可以留空。",
        )
        self.activity = combo(["从近期训练带入日期与编号…"])
        for key, r in owner.items:
            if not r.get("local"):
                self.activity.addItem(r["date"] + "  " + r["name"], (r["date"], key))
        self.activity.activated.connect(self.select_run)
        c.addWidget(self.activity)
        self.post_date = QDateEdit()
        self.post_date.setCalendarPopup(True)
        self.post_date.setDisplayFormat("yyyy-MM-dd")
        self.post = dict(
            activity_id=QLineEdit(),
            rpe=combo(["未填", *range(11)]),
            completion=text_area("", "实际完成情况", 2),
            symptoms=text_area("", "跑中或跑后感受、配速体验", 2),
            tomorrow_minutes=spin(-1, 600, -1),
        )
        self.post["tomorrow_minutes"].setSpecialValueText("未填")
        f = form(c)
        f.addRow("训练日期", self.post_date)
        for k, n in [
            ("activity_id", "活动编号"),
            ("rpe", "本课 RPE / 10"),
            ("completion", "完成情况"),
            ("symptoms", "跑中或跑后补充"),
            ("tomorrow_minutes", "明日可用分钟"),
        ]:
            f.addRow(n, self.post[k])
        c.addWidget(
            btn(
                "查看或编辑该日确认课表",
                lambda: owner.confirm(self.post_date.date().toString(Qt.ISODate), ""),
            )
        )
        self.after = section(post, "跑后肌肉与关节")
        self.none = QCheckBox("已检查，无肌肉或关节不适")
        self.after.addWidget(self.none)
        self.after.addWidget(btn("＋ 添加跑后不适部位", lambda: self.add(post=True)))
        self.footer.insertWidget(0, btn("默认值", self.restore))
        self.footer.itemAt(0).widget().setToolTip(
            "用默认值填写全部三个面板，点击保存今天后才写入"
        )
        self.footer.insertWidget(1, btn("导入 / 导出", self.files))
        self.panel_keys = [
            (
                "energy",
                "rpe_yesterday",
                "doms",
                "joint_pain",
                *self.flex_fields,
                "abnormal_signal",
                "pre_note",
                "soreness",
            ),
            (
                "minutes",
                "time_slot",
                "venue",
                "venue_other",
                "weather",
                "shoes",
                "note",
            ),
            ("post_run",),
        ]
        initial, source = initial_ratings(owner)
        self.default_hints = []
        for i, group in enumerate(self.groups):
            header = box(h=True)
            group.insertLayout(0, header)
            hint = label("", "small", True)
            self.default_hints.append(hint)
            header.addWidget(hint, 1)
            header.addWidget(
                btn("存为默认值", lambda i=i: self.remember(self.panel_keys[i], i))
            )
        self.fill(initial if source else self.defaults() | initial)
        if source and source != str(owner.today):
            message = f"沿用 {source} 的记录，请核对后保存到今天。"
        elif source:
            message = "已载入今天上次保存的内容。"
        else:
            message = "首次填写，已载入默认值。"
        self.show_source(message)
        self.finish(tab)

    def show_source(self, message):
        for hint in self.default_hints:
            hint.setText(message)

    def defaults(self):
        from app import FACTORY

        saved = data.load(self.defaults_path).get("values", {})
        return {
            **FACTORY,
            "energy": None,
            "rpe_yesterday": None,
            "soreness": [],
            **saved,
        }

    def fill(self, a):
        for k, w in self.fields.items():
            val = a.get(k)
            if isinstance(w, QComboBox):
                w.setCurrentText(
                    REST
                    if k == "rpe_yesterday" and str(val) == "0"
                    else str(val)
                    if val not in (None, "")
                    else "未填"
                )
            elif isinstance(w, QSpinBox):
                w.setValue(int(val or 60))
            elif isinstance(w, QPlainTextEdit):
                w.setPlainText(val or "")
            elif k == "shoes":
                w.setText("、".join(val) if isinstance(val, list) else val or "")
            else:
                w.setText(val or "")
        venues = split_items(
            (a.get("venue") or "") + "、" + (a.get("venue_other") or "")
        )
        for w in self.venues:
            w.setChecked(w.text() in venues)
            if w.isChecked():
                venues.remove(w.text())
        self.fields["venue_other"].setText("、".join(venues))
        self.joint.setCurrentText(a.get("joint_pain") or "未填")
        self.abnormal.setChecked(bool(a.get("abnormal_signal")))
        post = a.get("post_run") or {}
        self.post_date.setDate(
            QDate.fromString(post.get("date") or str(self.parent().today), Qt.ISODate)
        )
        for k, w in self.post.items():
            v = post.get(k)
            if isinstance(w, QSpinBox):
                w.setValue(int(v) if v not in ("", None) else -1)
            elif isinstance(w, QComboBox):
                w.setCurrentText(str(v) if v not in ("", None) else "未填")
            elif isinstance(w, QPlainTextEdit):
                w.setPlainText(v or "")
            else:
                w.setText(str(v or ""))
        self.activity.setCurrentIndex(0)
        self.none.setChecked(post.get("soreness") == [])
        for after, group, s, rows in [
            (False, self.list, a, self.sores),
            (True, self.after, post, self.post_sores),
        ]:
            for *_, frame in rows:
                frame.hide()
                frame.deleteLater()
            rows.clear()
            for item in s.get("soreness") or []:
                if item.get("part"):
                    self.add(item, after)

    def add(self, item=None, post=False):
        a = item or {}
        rows = self.post_sores if post else self.sores
        group = panel(self.after if post else self.list, "hero")
        part = QLineEdit(a.get("part", ""))
        typ = combo(["DOMS", "刺痛", "紧绷", "其他"], a.get("type"))
        score = spin(1, 10, a.get("score") or 3)
        note = QLineEdit(a.get("note", ""))
        row = (part, typ, score, note, group.parentWidget())
        rows.append(row)

        def remove():
            rows.remove(row)
            row[-1].deleteLater()

        line(group, typ, score, label("/ 10"), None, btn("移除", remove))
        f = form(group)
        f.addRow("部位", part)
        f.addRow("备注", note)
        if not item:
            if post:
                self.none.setChecked(False)
            part.setFocus()
            QTimer.singleShot(
                0,
                lambda: (
                    self.tabs.widget(2 if post else 0).ensureWidgetVisible(part)
                    if row in rows
                    else None
                ),
            )

    def select_run(self, index):
        if index:
            day, key = self.activity.itemData(index)
            self.post_date.setDate(QDate.fromString(day, Qt.ISODate))
            self.post["activity_id"].setText(key)

    def shoes(self):
        from app import load_shoes

        dlg = Sheet(self, "选择跑鞋")
        field = self.fields["shoes"]
        picked = split_items(field.text())
        rows = {}
        for shoe in load_shoes():
            name = shoe["name"]
            mark = (
                "退役" if shoe["retired"] else "在手" if shoe["in_hand"] else "不在手边"
            )
            w = QCheckBox(name)
            w.setChecked(name in picked)
            rows[name] = w
            line(
                dlg.body,
                w,
                None,
                label(
                    f"{shoe['position']}  ·  {shoe['km'] or 0} km  ·  {mark}", "small"
                ),
            )
        for name in picked:
            if name not in rows:
                rows[name] = QCheckBox(name)
                rows[name].setChecked(True)
                dlg.body.addWidget(rows[name])
        if not rows:
            dlg.body.addWidget(
                label("鞋柜暂无记录，可以在表单里直接输入型号。", "small", True)
            )
        dlg.body.addStretch()
        dlg.footer.addWidget(btn("确认选择", dlg.accept, "primary"))
        if dlg.exec():
            field.setText("、".join(n for n, w in rows.items() if w.isChecked()))
        dlg.deleteLater()

    def collect(self, panel_index=None):
        a = self.prev.copy()
        for k, w in self.fields.items():
            if isinstance(w, QComboBox):
                if not w.currentIndex():
                    a.pop(k, None)
                    continue
                a[k] = w.currentText() if k in self.flex_fields else (0 if w.currentText() == REST else int(w.currentText()))
            elif isinstance(w, QSpinBox):
                a[k] = w.value()
            elif isinstance(w, QPlainTextEdit):
                a[k] = w.toPlainText().strip()
            else:
                a[k] = w.text().strip()
        a["shoes"] = split_items(a["shoes"])
        a["venue"] = "、".join(
            [w.text() for w in self.venues if w.isChecked()]
            + split_items(a.pop("venue_other"))
        )
        a["abnormal_signal"] = self.abnormal.isChecked()
        a.pop("joint_pain", None)
        if self.joint.currentIndex():
            a["joint_pain"] = self.joint.currentText()

        def sores(rows):
            return [
                dict(
                    part=p.text().strip(),
                    type=t.currentText(),
                    score=s.value(),
                    note=n.text().strip(),
                )
                for p, t, s, n, _ in rows
                if p.text().strip()
            ]

        a["soreness"] = sores(self.sores)
        if (
            panel_index in (None, 0)
            and a.get("doms") == 0
            and any(x["type"] == "DOMS" for x in a["soreness"])
        ):
            return self.warn("已填写肌肉酸痛部位，请核对整体 DOMS。", 0)
        p = {"date": self.post_date.date().toString(Qt.ISODate)}
        for k, w in self.post.items():
            if isinstance(w, QComboBox):
                v = int(w.currentText()) if w.currentIndex() else ""
            elif isinstance(w, QSpinBox):
                v = w.value() if w.value() >= 0 else ""
            elif isinstance(w, QPlainTextEdit):
                v = w.toPlainText().strip()
            else:
                v = w.text().strip()
            if v != "":
                p[k] = v
        rows = sores(self.post_sores)
        if panel_index in (None, 2) and rows and self.none.isChecked():
            return self.warn("已填跑后不适，请取消「无不适」或移除对应部位。", 2)
        if rows or self.none.isChecked():
            p["soreness"] = rows
        if len(p) > 1:
            a["post_run"] = p
        elif "post_run" in self.prev:
            a["post_run"] = {}
        return a

    def remember(self, keys, panel_index=None):
        a = self.collect(panel_index)
        if a is None:
            return
        a["venue"] = "、".join(w.text() for w in self.venues if w.isChecked())
        a["venue_other"] = self.fields["venue_other"].text().strip()
        values = data.load(self.defaults_path).get("values", {})
        for k in keys:
            if k in a:
                values[k] = a[k]
            else:
                values.pop(k, None)
        data.save(
            self.defaults_path,
            dict(
                values=values,
                fields=sorted(values),
                saved_at=datetime.now().strftime("%m-%d %H:%M"),
            ),
        )
        if panel_index is not None:
            self.default_hints[panel_index].setText(
                "已存为此面板的默认值，今天的记录未变。"
            )

    def restore(self):
        self.fill(self.defaults())
        self.show_source("三个面板均已填入默认值，尚未保存到今天。")

    def files(self):
        m = QMenu(self)
        m.addAction("载入记录…", self.import_file)
        m.addAction("另存为…", self.export_file)
        m.exec(QCursor.pos())
        m.deleteLater()

    def import_file(self):
        from pathlib import Path

        path, _ = QFileDialog.getOpenFileName(
            self, "载入记录", str(self.path.parent.parent), "记录 (*.json)"
        )
        if path:
            try:
                a = data.load(Path(path))
                a = a.get("subjective", a)
                if not isinstance(a, dict) or not set(a).intersection(
                    {"minutes", "energy", "doms", "soreness", "post_run"}
                ):
                    raise ValueError
                self.fill(a)
                self.show_source("已载入外部记录，保存时写入今天。")
            except (TypeError, ValueError, AttributeError):
                self.warn("文件不是有效的主观记录。", 0)

    def export_file(self):
        from pathlib import Path

        a = self.collect()
        if a is None:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "另存为", "主观状态.json", "记录 (*.json)"
        )
        if path:
            data.save(Path(path), a)

    def commit(self):
        a = self.collect()
        if a is None:
            return
        if (
            self.parent().today != date.today()
            or self.path != self.parent().input_path
            or data.load(self.path) != self.prev
        ):
            return self.warn("日期或本地记录发生变化，请重新打开核对。", 0)
        write_today(self.parent(), a)
        self.accept()
