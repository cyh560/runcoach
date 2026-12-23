import re
from desktop_ui import *
import training_store as data


def scales(parent):
    from app import STD_DOMS, STD_PAIN, STD_ENERGY, STD_RPE

    dlg = Sheet(parent, "体感评分说明")
    for spec in (STD_DOMS, STD_PAIN, STD_ENERGY, STD_RPE):
        group = panel(dlg.body)
        group.addWidget(label(spec["title"], "heading", True))
        group.addWidget(label(spec["intro"], "small", True))
        for row in spec["rows"]:
            group.addWidget(label("   ·   ".join(row[:2]), "tag", True))
            group.addWidget(label("\n".join(row[2:-1]), "", True))
        if spec.get("foot"):
            group.addWidget(label(spec["foot"], "small", True))
    dlg.exec()
    dlg.deleteLater()


class Editor(Sheet):
    def __init__(self, owner, key, r, focus="rpe"):
        super().__init__(owner, r["date"] + "   " + r["name"])
        self.key, self.row = key, r
        self.fields = {}
        parts = [
            (
                "训练反馈",
                [
                    ("rpe", "RPE 体感强度"),
                    ("fatigue", "疲劳度"),
                    ("pain", "伤痛部位"),
                    ("feel", "配速感受"),
                ],
            ),
            (
                "训练详情",
                [
                    ("name", "训练名称"),
                    ("kind", "训练类型"),
                    ("status", "状态"),
                    ("plan_km", "计划里程 km"),
                    ("km", "实际里程 km"),
                    ("plan_pace", "计划配速 /km"),
                    ("pace", "实际配速 /km"),
                ],
            ),
            ("备注与复盘", [("tags", "复盘标签"), ("notes", "备注")]),
        ]
        if r.get("local"):
            parts[1][1].insert(0, ("date", "计划日期"))
        parts.sort(key=lambda g: not any(k == focus for k, _ in g[1]))
        for title, items in parts:
            group = panel(self.body)
            group.addWidget(label(title, "heading"))
            f = form(group)
            for k, title in items:
                val = r.get(k)
                if k == "kind":
                    w = combo(TYPES, val)
                elif k == "status":
                    w = combo(data.STATES, val)
                elif k == "date":
                    w = QDateEdit(QDate.fromString(val, Qt.ISODate))
                    w.setCalendarPopup(True)
                    w.setDisplayFormat("yyyy-MM-dd")
                elif k in ("rpe", "fatigue"):
                    w = combo(["未填", *range(int(k == "rpe"), 11)], val)
                    title += " / 10"
                elif k == "notes":
                    w = QPlainTextEdit(val or "")
                    w.setMinimumHeight(95)
                else:
                    w = QLineEdit("" if val is None else str(val))
                    w.setPlaceholderText(
                        "分:秒，例如 4:35"
                        if k.endswith("pace")
                        else "例如 负分段、炎热"
                        if k == "tags"
                        else ""
                    )
                self.fields[k] = w
                f.addRow(title, w)
        self.send = QCheckBox("同时用于下一次跑后总结（替换今日复盘输入）")
        self.send.setVisible(not r.get("local"))
        self.body.addWidget(self.send)
        self.footer.insertWidget(0, btn("评分说明", lambda: scales(self)))
        self.footer.addWidget(btn("保存", self.commit, "primary"))
        self.fields[focus].setFocus()

    def commit(self):
        out = {}
        for k, w in self.fields.items():
            if isinstance(w, QComboBox):
                v = w.currentText()
                if k in ("rpe", "fatigue"):
                    v = int(v) if v.isdecimal() else ""
            elif isinstance(w, QDateEdit):
                v = w.date().toString(Qt.ISODate)
            elif isinstance(w, QPlainTextEdit):
                v = w.toPlainText().strip()
            else:
                v = w.text().strip()
            if k.endswith("km") and v:
                if not re.fullmatch(r"\d{1,4}(\.\d{1,3})?", v):
                    return QMessageBox.warning(
                        self, "里程", "请输入非负公里数，最多三位小数。"
                    )
                v = float(v)
            if k.endswith("pace") and v and not re.fullmatch(r"\d{1,3}:[0-5]\d", v):
                return QMessageBox.warning(self, "配速", "请使用分:秒，例如 4:35。")
            if k == "name" and not v:
                return QMessageBox.warning(self, "训练名称", "请填写训练名称。")
            out[k] = v
        data.update(self.key, out)
        if self.send.isChecked():
            path = self.parent().input_path
            a = data.load(path)
            prev = a.get("post_run") or {}
            post = data.post_input(self.key, self.row | out)
            if prev.get("date") == post["date"] and str(
                prev.get("activity_id") or ""
            ) in ("", self.key):
                post = {**prev, **post}
            a["post_run"] = post
            data.save(path, a)
        self.accept()
