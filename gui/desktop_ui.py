from PySide6.QtWidgets import *
from PySide6.QtCore import *
from PySide6.QtGui import *
from PySide6.QtSvg import QSvgRenderer
from training_store import TYPES

class WheelGuard(QObject):

    active = None

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind not in (QEvent.MouseButtonPress, QEvent.Wheel, QEvent.FocusOut,
                        QEvent.Hide, QEvent.ApplicationDeactivate):
            return False
        if kind == QEvent.ApplicationDeactivate:
            self.active = None
            return False
        if not isinstance(obj, QWidget):
            return False
        field = obj
        if isinstance(obj, QLineEdit):
            field = obj.parentWidget()
        if not isinstance(field, (QAbstractSpinBox, QComboBox, QSlider, QDial)):
            field = None
        if kind == QEvent.MouseButtonPress:
            popup = QApplication.activePopupWidget()
            if popup is None or not isinstance(self.active, QComboBox) or self.active.view().window() is not popup:
                self.active = field if event.button() == Qt.LeftButton else None
        elif kind == QEvent.Wheel:
            if field is not None and field is not self.active:
                event.ignore()
                return True
        elif self.active is not None:
            if kind == QEvent.Hide and obj is self.active:
                self.active = None
            elif kind == QEvent.FocusOut and field is self.active and event.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason, Qt.ShortcutFocusReason):
                self.active = None
        return False


def install_wheel_guard():
    app = QApplication.instance()
    if not hasattr(app, "wheel_guard"):
        app.wheel_guard = WheelGuard(app)
        app.installEventFilter(app.wheel_guard)


SIZES = dict(
    title=23,
    heading=15,
    body=11,
    small=10,
    value=18,
    nav=11,
    button=11,
    field=11,
    chart=10,
    report=12,
)
NAMES = [
    "页标题",
    "小标题",
    "正文",
    "注释与日期",
    "配速与指标",
    "导航",
    "按钮",
    "输入框与菜单",
    "图表",
    "教练报告",
]
ART = dict(
    zip(
        TYPES,
        [
            "M2 13h5l3-9 4 16 3-7h5",
            "M4 20Q1 6 21 3Q21 21 4 20L15 10",
            "M5 20L9 4M19 20L15 4M12 6v2m0 4v2m0 4v3",
            "M14 2L4 14h7l-1 8 10-13h-7Z",
            "M3 18A10 10 0 1 1 21 18M12 15l6-7M11 15h2",
            "M2 10v4M5 7v10M5 12h14M19 7v10M22 10v4",
            "M5 22V3Q10 1 14 4L21 3V14Q16 16 12 13L5 14",
            "M4 12a8 8 0 1 1 16 0a8 8 0 1 1-16 0M12 8v8m-4-4h8",
        ],
    )
)
ART.update(
    {
        "休跑": "M20 15A9 9 0 0 1 9 3a9 9 0 1 0 11 12Z",
        "待安排": "M4 6h16v15H4ZM8 3v5m8-5v5M9 15h6m-3-3v6",
        "今日概览": "M3 11L12 3l9 8v10h-6v-7H9v7H3Z",
        "近期训练": "M3 19V12m6 7V5m6 14V9m6 10V3",
        "周计划": "M3 6h18v15H3ZM7 3v5m10-5v5M3 11h18M8 16h2",
        "教练报告": "M5 3h14v18H5ZM9 8h6m-6 4h6m-6 4h4",
        "个性化": "M3 7h5m4 0h9M3 17h9m4 0h5M8 5h4v4H8ZM12 15h4v4h-4Z",
        "外观设置": "M3 7h5m4 0h9M3 17h9m4 0h5M8 5h4v4H8ZM12 15h4v4h-4Z",
        "长期档案": "M3 6h7l2 3h9v11H3ZM7 13h10m-10 3h7",
        "主观状态": "M4 4h16v16H4ZM8 12l3 3 5-6",
    }
)
LOGO = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
<rect x="1" y="1" width="62" height="62" rx="17" fill="#063e47"/>
<circle cx="43" cy="13" r="6" fill="#b9fc64"/>
<path d="M10 30L22 20 36 23 28 36 41 41 37 55M28 36L19 47H8" fill="none" stroke="white" stroke-width="6" stroke-linecap="round" stroke-linejoin="round"/>
<path d="M36 23L44 31 56 26" fill="none" stroke-width="5" stroke="#b9fc64" stroke-linecap="round" stroke-linejoin="round"/></svg>"""


def icon(name, color="#008d76"):
    svg = (
        LOGO
        if name == "logo"
        else f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="{ART[name]}" stroke="{color}" fill="none" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>'
    )
    pm = QPixmap(128, 128)
    pm.fill(Qt.transparent)
    painter = QPainter(pm)
    QSvgRenderer(QByteArray(svg.encode())).render(painter)
    painter.end()
    return QIcon(pm)


def mix_color(a, b, weight):
    x, y = QColor(a), QColor(b)
    return QColor(*(round(u*(1-weight)+v*weight) for u,v in zip(x.getRgb()[:3],y.getRgb()[:3]))).name()


def luminance(color):
    rgb = QColor(color).getRgbF()[:3]
    return sum(w*(c/12.92 if c <= .04045 else ((c+.055)/1.055)**2.4)
               for w,c in zip((.2126,.7152,.0722),rgb))


def readable(color, bg, ratio=4.5):
    end = "#ffffff" if luminance(bg)<.18 else "#000000"
    for i in range(101):
        value = mix_color(color, end, i/100)
        a,b = sorted((luminance(value),luminance(bg)))
        if (b+.05)/(a+.05) >= ratio:
            return value
    return end


def theme_colors(prefs):
    dark = prefs.get("dark", False)
    card = "#192b35" if dark else "#ffffff"
    custom = prefs.get("accent")
    if not custom or not QColor.isValidColorName(custom):
        return (("#66e9c4","#1a4444","#244048") if dark else ("#007660","#dcf8f0","#eafaf6")) + ("#007b69","#006153")
    mint = mix_color(card,custom,.16 if dark else .11)
    primary = readable(custom,"#ffffff")
    return (readable(custom,mint),mint,mix_color(card,custom,.07),primary,mix_color(primary,"#000000",.18))


def style(app, prefs):
    s = SIZES | prefs.get("fonts", {})
    dark = prefs.get("dark", False)
    bg, card, ink, sub, line, mint, accent, hover = (
        (
            "#101c24",
            "#192b35",
            "#eef9fb",
            "#aac1c9",
            "#304752",
            "#1a4444",
            "#66e9c4",
            "#244048",
        )
        if dark
        else (
            "#f1f6fa",
            "#ffffff",
            "#122f40",
            "#526c7b",
            "#dae6eb",
            "#dcf8f0",
            "#007660",
            "#eafaf6",
        )
    )
    accent,mint,hover,primary,pressed = theme_colors(prefs)
    app.setStyleSheet(f"""
    QWidget {{font-family:"Microsoft YaHei UI";color:{ink};font-size:{s["body"]}pt;}}
    QMainWindow,QDialog,QMessageBox,QScrollArea,QWidget#page {{background:{bg};border:none;}}
    QTabWidget::pane {{border:none;}}
    QTabBar::tab {{background:{card};color:{sub};padding:10px 13px;font-size:{s["button"]}pt;}}
    QTabBar::tab:selected {{background:{mint};color:{accent};border-bottom:2px solid {accent};}}
    QLabel,QCheckBox {{background:transparent;}}
    QFrame#card,QFrame#run,QFrame#rail {{background:{card};border:1px solid {line};border-radius:16px;}}
    QFrame#hero {{background:{mint};border-radius:18px;}}
    QFrame#run:hover,QFrame#run:focus {{background:{hover};border:1px solid {accent};}}
    QLabel#title {{font-size:{s["title"]}pt;font-weight:750;}}
    QLabel#heading {{font-size:{s["heading"]}pt;font-weight:650;}}
    QLabel#small {{font-size:{s["small"]}pt;color:{sub};}}
    QLabel#tag {{font-size:{s["small"]}pt;color:{accent};font-weight:650;}}
    QLabel#value {{font-family:Consolas,"Microsoft YaHei UI";font-size:{s["value"]}pt;font-weight:700;}}
    QPushButton {{font-size:{s["button"]}pt;background:{card};border:1px solid {line};border-radius:9px;padding:8px 13px;font-weight:550;}}
    QPushButton#nav {{text-align:left;border:none;font-size:{s["nav"]}pt;padding:12px;}}
    QPushButton:hover,QPushButton#nav:hover {{background:{hover};border-color:{accent};}}
    QPushButton#nav:checked {{background:{mint};color:{accent};font-weight:bold;}}
    QPushButton#primary {{background:{primary};color:white;border-color:{primary};}}
    QPushButton#primary:hover {{background:{pressed};}}
    QPushButton:disabled {{color:{sub};background:{bg};}}
    QLineEdit,QComboBox,QAbstractSpinBox,QTextEdit,QPlainTextEdit,QTextBrowser,QMenu,QAbstractItemView {{
    background:{card};color:{ink};font-size:{s["field"]}pt;border:1px solid {line};border-radius:7px;
    selection-background-color:#007b69;selection-color:white;padding:6px;}}
    QTextBrowser {{font-size:{s["report"]}pt;padding:14px;}}
    QMenu::item {{padding:7px 18px;}} QMenu::item:selected {{background:{mint};color:{accent};}}
    QProgressBar {{border:none;background:{line};border-radius:4px;max-height:8px;}}
    QProgressBar::chunk {{background:{accent};border-radius:4px;}}
    QToolTip {{background:{card};color:{ink};border:1px solid {line};}}
    """)
    return s


def label(text, role="", wrap=False):
    w = QLabel(str(text))
    w.setTextFormat(Qt.PlainText)
    w.setObjectName(role)
    w.setWordWrap(wrap)
    return w


def btn(text, fn, role=""):
    b = QPushButton(text)
    b.setObjectName(role)
    b.setAutoDefault(False)
    b.setCursor(Qt.PointingHandCursor)
    b.clicked.connect(lambda checked=False: fn())
    return b


def box(host=None, h=False, pad=0, gap=10):
    l = (QHBoxLayout if h else QVBoxLayout)(host)
    l.setContentsMargins(pad, pad, pad, pad)
    l.setSpacing(gap)
    return l


def line(parent, *items):
    row = box(h=True)
    parent.addLayout(row)
    for x in items:
        if x is None:
            row.addStretch()
        else:
            row.addWidget(x)
    return row


def panel(parent=None, kind="card", horizontal=False):
    f = QFrame()
    f.setObjectName(kind)
    if parent is not None:
        parent.addWidget(f)
    return box(f, horizontal, 16, 7)


def combo(values, value=None):
    c = QComboBox()
    c.addItems([str(x) for x in values])
    if value is not None:
        c.setCurrentText(str(value))
    return c


def spin(low, high, value):
    w = QSpinBox()
    w.setRange(low, high)
    w.setValue(int(value))
    return w


def scroll():
    area = QScrollArea()
    area.setWidgetResizable(True)
    page = QWidget()
    page.setObjectName("page")
    area.setWidget(page)
    layout = box(page, pad=10, gap=14)
    layout.setSizeConstraint(QLayout.SetMinimumSize)
    return area, layout


def form(parent):
    f = QFormLayout()
    f.setRowWrapPolicy(QFormLayout.WrapLongRows)
    f.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
    f.setSpacing(10)
    parent.addLayout(f)
    return f


def fit(w, width, height):
    g = w.screen().availableGeometry()
    w.resize(min(width, int(g.width() * 0.94)), min(height, int(g.height() * 0.91)))


class Sheet(QDialog):
    def __init__(self, parent, title):
        super().__init__(parent)
        self.setWindowTitle(title)
        fit(self, 610, 710)
        outer = box(self, pad=10)
        area, self.body = scroll()
        outer.addWidget(area)
        self.body.addWidget(label(title, "heading", True))
        self.footer = line(outer, None, btn("关闭", self.reject))


class RunCard(QFrame):
    def __init__(self, edit, menu):
        super().__init__()
        self.setObjectName("run")
        self.edit = edit
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(lambda p: menu(self.mapToGlobal(p)))

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.edit()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Space):
            self.edit()
        else:
            super().keyPressEvent(e)


class Bars(QWidget):


    def __init__(self, series, size, dark, chart=None):
        super().__init__()
        self.chart = readable(chart, "#192b35" if dark else "#ffffff", 3) if chart else None
        self.series = series
        self.dark = dark
        self.focus = -1
        self.setMouseTracking(True)
        self.chartfont = QFont(self.font())
        self.chartfont.setPointSize(size)
        fm = QFontMetrics(self.chartfont)
        self.margin = fm.horizontalAdvance("000") + 12
        self.setMinimumSize(self.margin + 28 * 8, max(190, fm.height() * 8))
        self.setAccessibleName("近 28 天每日跑量")
        self.setAccessibleDescription("，".join(f"{d} {v:g} km" for d, v in series))

    def slot(self):
        return (self.width() - self.margin - 4) / len(self.series)

    def mouseMoveEvent(self, e):
        index = int((e.position().x() - self.margin) // self.slot())
        self.focus = index if 0 <= index < len(self.series) else -1
        if self.focus >= 0:
            d, v = self.series[self.focus]
            QToolTip.showText(
                e.globalPosition().toPoint(),
                f"{d}    {v:g} km" if v else f"{d}    无跑步记录",
                self,
            )
        else:
            QToolTip.hideText()
        self.update()

    def leaveEvent(self, e):
        self.focus = -1
        QToolTip.hideText()
        self.update()

    def paintEvent(self, e):
        import math

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setFont(self.chartfont)
        fm = p.fontMetrics()
        h = fm.height() + 7
        step = self.slot()
        base = self.height() - h - 2
        top = h
        peak = max(v for _, v in self.series)
        tick = max(1, math.ceil(peak / 4)) if peak <= 20 else math.ceil(peak / 20) * 5
        ink = QColor("#d2e7ed" if self.dark else "#486375")
        grid = QColor("#354d59" if self.dark else "#e0ecef")
        for j in range(5):
            y = base - j * (base - top) / 4
            p.setPen(grid)
            p.drawLine(QPointF(self.margin, y), QPointF(self.width() - 4, y))
            p.setPen(ink)
            p.drawText(
                QRectF(0, y - h / 2, self.margin - 9, h),
                Qt.AlignRight | Qt.AlignVCenter,
                str(j * tick),
            )
        every = (
            1
            if step > fm.horizontalAdvance("00") + 6
            else 2
            if 2 * step > fm.horizontalAdvance("00") + 5
            else 7
        )
        for i, (stamp, v) in enumerate(self.series):
            x = self.margin + step * (i + 0.5)
            y = base - v / (tick * 4) * (base - top)
            width = max(3, min(35, step * 0.67))
            if i == self.focus:
                p.fillRect(
                    QRectF(x - step / 2, top - 5, step, base - top + 5),
                    QColor.fromRgba(QColor(self.chart or "#03ae93").rgb() & 0xffffff | (35 << 24)),
                )
            p.setPen(Qt.NoPen)
            color = "#06b591" if v == peak or i == self.focus else "#5cb7cc"
            if self.chart:
                color = mix_color(self.chart,"#ffffff" if self.dark else "#000000",.27) if v==peak or i==self.focus else self.chart
            p.setBrush(
                QColor(color) if v else QColor("#718c97" if self.dark else "#becfd6")
            )
            height = max(3, base - y)
            radius = min(height / 2, width / 3, 5)
            p.drawRoundedRect(
                QRectF(x - width / 2, base - height, width, height), radius, radius
            )
            p.setPen(ink)
            if i % every == 0:
                p.drawText(
                    QRectF(x - 35, base + 2, 70, h),
                    Qt.AlignCenter,
                    stamp[5:].replace("-", "/") if every == 7 else stamp[-2:],
                )
            if v and (
                i == self.focus
                or (
                    self.focus < 0
                    and (v == peak or step >= fm.horizontalAdvance(f"{v:.1f}") + 6)
                )
            ):
                val = f"{v:g}" if i == self.focus or v == peak else f"{v:.1f}"
                tw = fm.horizontalAdvance(val) + 6
                p.drawText(
                    QRectF(max(0, min(x - tw / 2, self.width() - tw)), y - h, tw, h),
                    Qt.AlignCenter,
                    val,
                )
        p.end()


class DayTile(QFrame):
    def __init__(self, select, selected, day, heading, title, km, info, badge, size):
        super().__init__()
        self.select = select
        self.setObjectName("hero" if selected else "run")
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName("  ".join([day, title, km, info]))
        self.setToolTip(self.accessibleName())
        group = box(self, pad=10, gap=5)
        image = QLabel()
        image.setPixmap(
            icon(badge, "#12b997" if selected else "#479eb6").pixmap(26, 26)
        )
        group.addWidget(label(heading, "tag" if selected else "small"))
        group.addWidget(image)
        self.name = label(title)
        self.name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.title = title
        group.addWidget(self.name)
        group.addWidget(label(km, "tag"))
        group.addWidget(label(info, "small"))
        self.setMinimumWidth(max(108, size * 10))
        for l in self.findChildren(QLabel):
            l.setAttribute(Qt.WA_TransparentForMouseEvents)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.name.setText(
            self.name.fontMetrics().elidedText(
                self.title, Qt.ElideRight, max(10, self.width() - 22)
            )
        )

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.select()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Space):
            self.select()
        else:
            super().keyPressEvent(e)


class Spark(QWidget):


    def __init__(self, values):
        from datetime import date, timedelta

        super().__init__()
        end = date.fromisoformat(max(values)) if values else date.today()
        self.days = [(end - timedelta(days=d)).isoformat() for d in reversed(range(7))]
        self.values = [values.get(d) for d in self.days]
        self.setToolTip(
            "\n".join(
                f"{d}    {v:g}" for d, v in zip(self.days, self.values) if v is not None
            )
        )
        self.setFixedHeight(25)

    def paintEvent(self, event):
        vals = [v for v in self.values if v is not None]
        if not vals:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        lo = min(vals)
        span = max(vals) - lo
        previous = None
        color = QColor("#1eb59a")
        p.setPen(QPen(color, 1.8))
        for i, v in enumerate(self.values):
            if v is None:
                previous = None
                continue
            pt = QPointF(
                4 + i * (self.width() - 8) / 6,
                21 - 17 * ((v - lo) / span if span else 0.5),
            )
            if previous is not None:
                p.drawLine(previous, pt)
            p.setBrush(color)
            p.drawEllipse(pt, 2.3 if i == 6 else 1.1, 2.3 if i == 6 else 1.1)
            previous = pt
        p.end()
