# -*- coding: utf-8 -*-
"""新功能公告（更新公告）弹窗。

两个时机共用一套界面：
  · mode="update"：更新包已下载并替换就绪 → 展示本次更新内容，倒计时结束自动重启；
  · mode="after" ：新版本首次启动 → 展示同一份公告，点「开始使用」关闭。
公告正文来自更新源 notes（GitHub Release body / version.json 的 notes）：
  「【小标题】正文」分段，"- " 开头的行当条目，其余行当段落。
"""
import re

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QDialog, QFrame, QHBoxLayout, QLabel,
                               QPushButton, QScrollArea, QVBoxLayout, QWidget)

from ..version import APP_VERSION

STYLE = """
QDialog { background-color: #151725; }
QLabel { color: #DDE0EC; font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif; }
QLabel#pill {
    background: rgba(122, 107, 255, 0.20); color: #B9B1FF;
    border: 1px solid rgba(150, 140, 255, 0.45); border-radius: 11px;
    padding: 3px 12px; font-size: 12px; font-weight: bold;
}
QLabel#title { font-size: 22px; font-weight: bold; color: #FFFFFF; }
QLabel#sec { font-size: 15px; font-weight: bold; color: #FFFFFF; }
QLabel#p { font-size: 13px; color: #D6DAE8; }
QLabel#li { font-size: 13px; color: #C3C8DB; }
QLabel#hint { font-size: 12px; color: #8E94AB; }
QFrame#divider { background: rgba(255, 255, 255, 0.08); border: none; }
QFrame#bar {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #7A6BFF, stop:1 #5B8CFF);
    border-radius: 2px; border: none;
}
QPushButton#primary {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #7A6BFF, stop:1 #5B8CFF);
    border: none; border-radius: 11px; padding: 10px 26px;
    color: white; font-size: 14px; font-weight: bold;
}
QPushButton#primary:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #8B7CFF, stop:1 #6C9DFF);
}
QPushButton#ghost {
    background: transparent; border: 1px solid rgba(255, 255, 255, 0.16);
    border-radius: 11px; padding: 9px 18px; color: #C3C8DB; font-size: 13px;
}
QPushButton#ghost:hover { background: rgba(255, 255, 255, 0.06); color: #FFFFFF; }
QScrollArea { border: none; background: transparent; }
QScrollArea > QWidget > QWidget { background: transparent; }
QScrollBar:vertical { background: transparent; width: 6px; }
QScrollBar::handle:vertical { background: rgba(255, 255, 255, 0.18); border-radius: 3px; min-height: 30px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QCheckBox { color: #C3C8DB; font-size: 12px; spacing: 6px; }
QCheckBox::indicator { width: 14px; height: 14px; border-radius: 3px;
    background: rgba(255,255,255,0.08); border: 1px solid rgba(255,255,255,0.28); }
QCheckBox::indicator:checked { background: #7A6BFF; border-color: #9C8FFF; }
"""


def parse_notes(notes):
    """把公告文本解析成 [{"title": str, "items": [("p"|"li", text), ...]}, ...]。"""
    secs = []
    cur = [None]

    def ensure():
        if cur[0] is None:
            cur[0] = {"title": "", "items": []}
            secs.append(cur[0])
        return cur[0]

    text = (notes or "").replace("\r\n", "\n").replace("\r", "\n")
    for raw in text.split("\n"):
        line = raw.strip()
        if not line:
            continue
        line = re.sub(r"^#{1,6}\s*", "", line)
        line = line.replace("**", "").replace("__", "")
        m = re.match(r"^[【\[](.+?)[】\]]\s*(.*)$", line)
        if m:
            cur[0] = {"title": m.group(1).strip(), "items": []}
            secs.append(cur[0])
            rest = m.group(2).strip()
            if rest:
                cur[0]["items"].append(("p", rest))
            continue
        if line.startswith(("- ", "* ", "· ", "• ")):
            ensure()["items"].append(("li", line[2:].strip() if line[1] == " " else line[1:].strip()))
            continue
        ensure()["items"].append(("p", line))
    return [s for s in secs if s["title"] or s["items"]]


class AnnounceDialog(QDialog):
    """更新公告弹窗。父窗口传主窗口即可，样式表自带不依赖主窗口 STYLE。"""

    def __init__(self, parent, version, notes, mode="after", seconds=30, extra=""):
        # mode: found=检测到新版本（立即更新/稍后）· update=已下载（倒计时重启）· after=更新后首次启动
        super().__init__(parent)
        self._mode = mode
        self._left = int(seconds)
        self._extra = str(extra or "")
        self._timer = None
        self.setWindowTitle("小鸡辅助 · 更新公告")
        self.setModal(True)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        self.setFixedWidth(600)
        self.setStyleSheet(STYLE)

        root = QVBoxLayout(self)
        root.setContentsMargins(26, 22, 26, 20)
        root.setSpacing(14)

        # ---- 头部：版本徽标 + 标题
        ver = str(version or APP_VERSION).strip().lstrip("vV")
        self._ver = ver
        pill = QLabel("新版本 v%s" % ver)
        pill.setObjectName("pill")
        pill_row = QHBoxLayout()
        pill_row.addWidget(pill, 0, Qt.AlignLeft)
        pill_row.addStretch(1)
        root.addLayout(pill_row)
        title = QLabel("更新公告")
        title.setObjectName("title")
        root.addWidget(title)
        if self._extra:
            lb_extra = QLabel(self._extra)
            lb_extra.setObjectName("hint")
            lb_extra.setWordWrap(True)
            root.addWidget(lb_extra)
        div = QFrame()
        div.setObjectName("divider")
        div.setFixedHeight(1)
        root.addWidget(div)

        # ---- 正文
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(2, 4, 8, 4)
        bl.setSpacing(9)
        secs = parse_notes(notes)
        if not secs:
            secs = [{"title": "", "items": [("p", "本次更新包含若干改进与修复，欢迎体验。")]}]
        for sec in secs:
            if sec["title"]:
                hrow = QHBoxLayout()
                hrow.setSpacing(8)
                bar = QFrame()
                bar.setObjectName("bar")
                bar.setFixedSize(4, 18)
                hrow.addWidget(bar, 0, Qt.AlignVCenter)
                hl = QLabel(sec["title"])
                hl.setObjectName("sec")
                hl.setWordWrap(True)
                hrow.addWidget(hl, 1)
                bl.addLayout(hrow)
            for kind, text in sec["items"]:
                lb = QLabel(("•  " + text) if kind == "li" else text)
                lb.setWordWrap(True)
                lb.setTextInteractionFlags(Qt.TextSelectableByMouse)
                lb.setObjectName("li" if kind == "li" else "p")
                if kind == "li":
                    lb.setContentsMargins(14, 0, 0, 0)
                bl.addWidget(lb)
            bl.addSpacing(4)
        bl.addStretch(1)
        scroll.setWidget(body)
        # 按正文控件的实际 sizeHint 定滚动区高度：短公告不留大片空白，长公告内部滚动
        try:
            self.ensurePolished()
            body.ensurePolished()
            self.layout().activate()
            bl.activate()
            total = body.minimumSizeHint().height() + 62
            scroll.setFixedHeight(int(max(110, min(560, total))))
        except Exception:
            scroll.setFixedHeight(320)
        root.addWidget(scroll, 1)

        # ---- 底部：提示（独占一行）+ 勾选框 + 按钮
        self.lb_hint = QLabel("")
        self.lb_hint.setObjectName("hint")
        self.lb_hint.setWordWrap(True)
        root.addWidget(self.lb_hint)
        foot = QHBoxLayout()
        foot.setSpacing(10)
        self.cb_snooze = QCheckBox("忽略此版本，下次更新前不再提示")
        self.cb_snooze.setVisible(mode in ("after", "found"))
        foot.addWidget(self.cb_snooze, 0, Qt.AlignVCenter)
        foot.addStretch(1)
        self.btn_later = None
        if mode == "found":
            self.btn_later = QPushButton("稍后再说")
            self.btn_later.setObjectName("ghost")
            self.btn_later.setCursor(Qt.PointingHandCursor)
            self.btn_later.clicked.connect(self.reject)
            foot.addWidget(self.btn_later, 0, Qt.AlignBottom)
        self.btn_ok = QPushButton(
            "立即重启更新" if mode == "update"
            else ("立即更新" if mode == "found" else "开始使用"))
        self.btn_ok.setObjectName("primary")
        self.btn_ok.setCursor(Qt.PointingHandCursor)
        self.btn_ok.clicked.connect(self.accept)
        foot.addWidget(self.btn_ok, 0, Qt.AlignBottom)
        root.addLayout(foot)

        if mode == "update":
            self.lb_hint.setText("更新包已下载完成，%d 秒后自动重启完成更新" % self._left)
            self._timer = QTimer(self)
            self._timer.timeout.connect(self._tick)
            self._timer.start(1000)
        elif mode == "found":
            self.lb_hint.setText("立即更新会下载更新包并在完成后自动重启")
        else:
            self.lb_hint.setText("更新完成，以上是本次更新的全部内容")

    def _tick(self):
        self._left -= 1
        if self._left <= 0:
            try:
                self._timer.stop()
            except Exception:
                pass
            self.accept()
            return
        self.lb_hint.setText("更新包已下载完成，%d 秒后自动重启完成更新" % self._left)

    def done(self, r):
        # 勾选后：这个版本不再弹，直到下次更新（版本号变化）
        try:
            if self._mode in ("after", "found") and self.cb_snooze.isChecked():
                # 「忽略此版本」：after 模式直接生效；found 模式只在点「稍后再说」时生效
                if self._mode == "after" or r != QDialog.Accepted:
                    from ..core import updater
                    updater.set_announce_snoozed(self._ver)
        except Exception:
            pass
        if self._timer is not None:
            try:
                self._timer.stop()
            except Exception:
                pass
        super().done(r)
