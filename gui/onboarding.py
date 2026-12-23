from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication, QProgressBar, QScrollArea
from desktop_ui import Sheet, label, btn, panel, fit
from garmin.config import STATE_FILE, PROFILE_FILE
from garmin.coach import NAMES, configuration, env_path
from garmin import auth


def preferences():
    return QSettings("GarminCoach", "RunningStudio")


def welcome(window, automatic=False):
    settings = preferences()
    if automatic and settings.value("tutorial/seen", False, type=bool):
        return
    dialog = Guide(window)
    try:
        if dialog.exec():
            settings.setValue("tutorial/seen", True)
            settings.sync()
    finally:
        dialog.deleteLater()


class Guide(Sheet):
    def __init__(self, owner):
        super().__init__(owner, "个人跑步教练  ·  新手指引")
        self.owner = owner
        self.step = 0
        fit(self, 590, 600)
        self.progress = QProgressBar()
        self.progress.setRange(0, 4)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        self.body.addWidget(self.progress)
        self.title = label("", "heading", True)
        self.body.addWidget(self.title)
        card = panel(self.body)
        self.status = label("", "tag", True)
        self.text = label("", "", True)
        self.text.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.action = btn("", self.open_step)
        for widget in (self.status, self.text, self.action):
            card.addWidget(widget)
        self.tip = label("", "small", True)
        self.body.addWidget(self.tip)
        self.body.addStretch()
        self.skip = self.footer.itemAt(self.footer.count() - 1).widget()
        self.skip.setText("跳过")
        self.skip.clicked.disconnect()
        self.skip.clicked.connect(self.accept)
        self.back = btn("上一步", lambda: self.show_step(self.step - 1))
        self.forward = btn("下一步", lambda: self.show_step(self.step + 1), "primary")
        self.footer.addWidget(self.back)
        self.footer.addWidget(self.forward)
        self.show_step(0)

    def show_step(self, n):
        if n == 4:
            self.accept()
            return
        self.step = n
        self.progress.setValue(n + 1)
        self.back.setEnabled(n > 0)
        self.forward.setText("完成" if n == 3 else "下一步")
        self.title.setText(
            f"0{n + 1} / 04   "
            + ("让教练了解你", "同步 Garmin 数据", "选择 AI 教练", "安排第一次训练")[n]
        )
        self.action.setText(
            (
                "打开长期档案",
                "复制 Garmin 配置示例",
                "打开模型与 API 配置",
                "填写今天的主观状态",
            )[n]
        )
        if n == 0:
            status = (
                "已有本地档案，请确认属于你"
                if PROFILE_FILE.is_file()
                else "先建立你的长期档案"
            )
            text = "在「长期档案」中填写个人最好成绩、目标赛事、每周可跑天数与长期限制。成绩未知可先留空。\n\n在「个性化」中设置年龄、性别和跑者水平。未选水平时，教练会尝试根据半马或全马成绩匹配文献。精英档参考男女田径二级成绩，手动选择优先。\n\n在「个性化 → 外观与字号」可调整深浅模式、主题色、跑量图颜色和各类字号，预览后点「应用并保存」。"
            tip = "多人使用时请分别保存项目和账号数据。不要共享包含档案、登录会话或密钥的项目副本。跳过或完成后，可从「个性化」重看指引。"
        elif n == 1:
            try:
                env = auth.load_env()
                ready = all(
                    env.get(k, "").strip()
                    for k in ("GARMIN_USERNAME", "GARMIN_PASSWORD")
                )
                status = (
                    "已检测到账号配置"
                    if ready
                    else "检测到缓存会话"
                    if STATE_FILE.is_file()
                    else "未检测到账号配置"
                ) + " · 未联网验证"
            except OSError:
                status = "无法读取账号配置，请检查文件权限"
            text = "使用 Garmin 中国区账号。将示例中的两个变量设为 Windows 用户环境变量，或填入本机 C:\\LLM\\.env 文件。项目目录中的 .env 优先于该文件，系统变量优先级最高。\n\nGARMIN_USERNAME=你的手机号或邮箱\nGARMIN_PASSWORD=你的密码\n\n重新启动后，点击顶部「同步 Garmin」，在「今日概览」核对身体状态的日期、睡眠与已完成活动。\n\n如提示缺少浏览器，请在选定的 Python 环境执行 python -m playwright install chromium。"
            tip = "只复制变量示例，不复制现有密码。避免把明文密码放进云同步目录。同步失败时可在「运行日志」查看原因。"
        elif n == 2:
            try:
                secret = configuration(self.owner.provider)[2]
                status = NAMES[self.owner.provider] + (
                    " · 已读取密钥，未联网验证" if secret else " · 未配置密钥"
                )
            except (ValueError, OSError):
                status = "请检查服务地址和密钥文件"
            text = f"AI 服务可选。打开下方设置，选择模型，复制配置示例，将自己的 API 密钥填入文件。\n\n当前读取位置\n{env_path()}\n\n其他路径可用 Windows 用户环境变量 GARMIN_LLM_ENV 指向 .env 文件。修改环境变量后重启软件。\n\n建议先试 DeepSeek Flash。报告末尾可查看本次检索的文献、证据类型和人群匹配度。文献可直接读 Markdown。"
            tip = "「生成建议」会把训练信息和文献摘录发给所选服务，可能产生费用。使用本地数据并选择「仅生成提示词」可先在本机查看。"
        else:
            status = (
                "今天已保存主观状态"
                if self.owner.input_path.is_file()
                else "从今天的可用时间开始"
            )
            text = "在「主观状态」中填写今天可训练的分钟数、疲劳和肌肉酸痛。昨天休息就选未训练。保存到今天，打开时沿用上次内容，请复核。各面板可存默认值，左下角可一次填入全部默认值。\n\n少跑原因、未来七天时间和当前恢复分开填。科研忙与伤病未愈会给教练不同的调整依据。\n\n回到「今日概览」，选「今日计划」和数据来源，再点「生成建议」。想排一周可去「周计划」点「生成未来七天」。当天已运动从明天开始，否则从今天开始。先设置每天的时间上限，没空填 0。\n\n跑完后点击「近期训练」卡片填写体感，右键可编辑、复制、标记或删除。查看间歇时核对每组秒数与走跑恢复。"
            tip = "完成后不再自动弹出。需要重看时，打开「个性化」中的「新手指引」。"
        self.status.setText(status)
        self.text.setText(text)
        self.tip.setText(tip)
        self.findChild(QScrollArea).verticalScrollBar().setValue(0)

    def open_step(self):
        if self.step == 1:
            QApplication.clipboard().setText(
                "GARMIN_USERNAME=你的手机号或邮箱\nGARMIN_PASSWORD=你的密码"
            )
            self.action.setText("已复制示例")
            return
        (self.owner.dossier, None, self.owner.models, self.owner.checkin)[self.step]()
        self.show_step(self.step)
