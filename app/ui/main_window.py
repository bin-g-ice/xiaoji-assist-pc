# -*- coding: utf-8 -*-
"""PySide6 主面板（新 UI）：
左侧导航（账号管理 / 任务 / 辅助设置）+ 中间列表 + 右侧详情 + 底部操作栏。
深色半透明卡片叠加游戏壁纸；账号详情内嵌实时画面预览（adb screencap）。
关闭窗口 = 最小化到系统托盘后台运行。"""
import glob
import json
import math
import os
import re
import subprocess
import threading
import time
import uuid

import cv2
from PySide6.QtCore import (
    QEasingCurve, QEvent, QObject, QPropertyAnimation, QRectF, Qt, QTimer, Signal,
)
from PySide6.QtGui import (
    QAction, QColor, QIcon, QImage, QLinearGradient, QPainter, QPen, QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QAbstractButton, QButtonGroup, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout,
    QFrame, QGraphicsDropShadowEffect, QGraphicsOpacityEffect, QGridLayout,
    QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMainWindow, QMenu,
    QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QSizePolicy,
    QSpinBox, QStackedWidget, QSystemTrayIcon, QToolBox, QVBoxLayout, QWidget,
)

from ..config import TASK_ORDER, load_config, save_config
from ..core import applog, features as FEAT, gamecfg, license, mumusdk, mumuwindow, paths, settings, updater
from ..core.runner import (
    AUTO_CD_TASKS, DEFAULT_INTERVAL_MIN, TASK_INTERVAL_MIN, InstanceRunner, task_due_map,
)
from ..tasks import REGISTRY
from ..version import APP_VERSION
from .announce_ui import AnnounceDialog
from .emulator_dialog import EmulatorDialog
from .update_ui import UpdateFlow

APP_NAME = "小鸡辅助"
APP_SUB = "冲呀！饼干人王国 · 自动日常"

# 物品库三个来源（与手机版面板一致），勾选分开保存到 settings.shop_picks
SHOP_GROUPS = [
    ("parrot_item", "① 海滩交易所 · 道具交换所"),
    ("beads", "② 璀璨贝艺廊"),
    ("mail_gift", "③ 小狗邮箱礼物"),
]

# 日常任务 = TASK_ORDER 里已注册的任务；推图是单项功能，不在其中
DAILY_KEYS = [k for k, _ in TASK_ORDER if k in REGISTRY]


def _fmt_left(ms):
    """剩余时长：X 天 X 小时 / X 小时 X 分钟 / X 分钟。"""
    if ms <= 0:
        return "已到期"
    d = int(ms // 86400000)
    h = int((ms % 86400000) // 3600000)
    m = int((ms % 3600000) // 60000)
    if d > 0:
        return "%d 天 %d 小时" % (d, h)
    if h > 0:
        return "%d 小时 %d 分钟" % (h, m)
    return "%d 分钟" % max(1, m)


def _fmt_ms(ms):
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(int(ms) / 1000.0))
    except Exception:
        return "—"
TASK_DESC = {
    "production": "王国生产总览「一次填满」，所有生产建筑一键排产",
    "daily_checkin": "日常签到任务：赠送好友礼物、领取免费奖励、王国通行证、梦幻繁星岛，按子功能分别勾选",
    "wish": "提交货物委托，领每日箱子奖励（字形识别持有量）",
    "balloon": "热气球探险，收沿途奖励，到点自动再来",
    "train": "绿色「全部交货」发车 + 月卡券补货 + 归来列车领奖",
    "trade": "海上贸易中心：三码头自动装船 + 最高载货量 + 商店自动采集",
    "arena": "清空竞技场门票，逐个对手打，升段页自动关闭",
    "chaos": "三个关卡蓝色跳转全刷，紫怪进关快转",
    "lab": "糖糖地精研究室：自动研究并记录完成时间",
    "pavilion": "相约之亭：去见指定饼干（每天一次）",
    "bounty": "每日悬赏：选定关卡循环刷票，买票/入场券自动处理",
    "mine": "矿山：勘查收菜重发、开采卡牌领奖励、矿车强化",
    "push": "推图：香脆世界找普通没满星区域，点未通关关卡（第一步）",
    "plaza": "广场挂机：空闲时进广场驻留领挂机奖励，到下一轮自动回主界面跑日常",
    "daily_hook": "绿钩日常：群岛左侧绿钩入口，逐条领取日常奖励",
    "soda": "收泉池：群岛「泉池」快转 + 一次领取 + 回收",
    "guide": "王国向导：四个标签页的任务卡与宝箱奖励，按红点判断该领哪页",
    "farm": "刷图·世界探险：香脆世界找目标关卡反复刷，打完「再一次」循环，次数用完「离开」",
    "anniversary": "3周年纪念庆典：特别热气球（一天一次）+ 幸运骰子（清骰子）+ 3周年纪念展（补拼图），三项可单独勾选",
    "guardian_battle": "守护之战：赛季清票、法宝属性升级（默认不勾、满30级停）、每赛季配一次队伍；详细配置里逐项勾选法宝属性",
}
DEFAULT_WALLPAPER = os.path.join(paths.RES_DIR, "wallpaper_default.png")


def _wallpaper_path():
    wp = settings.get("wallpaper", "") or ""
    if wp and os.path.exists(wp):
        return wp
    return DEFAULT_WALLPAPER


def _wallpaper_label():
    p = _wallpaper_path()
    if os.path.normcase(os.path.abspath(p)) == os.path.normcase(os.path.abspath(DEFAULT_WALLPAPER)):
        return "默认"
    return os.path.splitext(os.path.basename(p))[0]


def make_icon(size=64):
    """应用图标：优先使用 res/app.png（用户提供的黄色小鸡），失败时回退绘制。"""
    icon_png = os.path.join(paths.RES_DIR, "app.png")
    if os.path.exists(icon_png):
        ic = QIcon(icon_png)
        if not ic.isNull():
            return ic
    from PySide6.QtCore import QPointF
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    s = size / 64.0
    p.setPen(Qt.NoPen)
    # 身体 + 头
    p.setBrush(QColor("#FFD84D"))
    p.drawEllipse(int(8 * s), int(14 * s), int(48 * s), int(44 * s))
    p.drawEllipse(int(18 * s), int(2 * s), int(28 * s), int(24 * s))
    # 鸡冠
    p.setBrush(QColor("#FF8A3D"))
    for dx, dy, r in ((26, -2, 7), (34, -4, 8), (42, -2, 7)):
        p.drawEllipse(int(dx * s), int(dy * s), int(r * s), int(r * s))
    # 翅膀
    p.setBrush(QColor("#F7C33A"))
    p.drawEllipse(int(10 * s), int(30 * s), int(16 * s), int(20 * s))
    p.drawEllipse(int(38 * s), int(30 * s), int(16 * s), int(20 * s))
    # 眼睛
    p.setBrush(QColor("#2A2118"))
    p.drawEllipse(int(25 * s), int(10 * s), int(5 * s), int(6 * s))
    p.drawEllipse(int(36 * s), int(10 * s), int(5 * s), int(6 * s))
    # 嘴
    p.setBrush(QColor("#FF9A2E"))
    p.drawPolygon([QPointF(28 * s, 16 * s), QPointF(38 * s, 16 * s), QPointF(33 * s, 23 * s)])
    # 脚
    p.drawEllipse(int(20 * s), int(54 * s), int(10 * s), int(6 * s))
    p.drawEllipse(int(36 * s), int(54 * s), int(10 * s), int(6 * s))
    p.end()
    return QIcon(pm)


STYLE = """
* { font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif; }
QMainWindow, QDialog { background: transparent; color: #E8EAF2; }
QWidget#bg { background: transparent; }
QLabel { color: #E8EAF2; }

/* ===== 卡片面板（Bento 深色） ===== */
QFrame#panel {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(19, 22, 33, 0.94), stop:1 rgba(15, 17, 25, 0.94));
    border: 1px solid rgba(255, 255, 255, 0.075);
    border-radius: 20px;
}
QFrame#card {
    background: rgba(255, 255, 255, 0.028);
    border: 1px solid rgba(255, 255, 255, 0.055);
    border-radius: 13px;
}
QFrame#card:hover { background: rgba(255, 255, 255, 0.055); border-color: rgba(255, 255, 255, 0.11); }
QFrame#card[selected="true"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 rgba(122, 107, 255, 0.20), stop:1 rgba(91, 140, 255, 0.06));
    border: 1px solid rgba(122, 107, 255, 0.62);
}
QFrame#settingsbox {
    background: rgba(255, 255, 255, 0.028);
    border: 1px solid rgba(255, 255, 255, 0.06);
    border-radius: 16px;
}
QFrame#itemcard {
    background: rgba(255, 255, 255, 0.030);
    border: 1px solid rgba(255, 255, 255, 0.06);
    border-radius: 12px;
}
QFrame#itemcard:hover { border-color: rgba(122, 107, 255, 0.60); background: rgba(122, 107, 255, 0.10); }
QFrame#itemcard[checked="true"] {
    background: rgba(122, 107, 255, 0.20);
    border: 1px solid rgba(122, 107, 255, 0.75);
}

/* ===== 文字 ===== */
QLabel#title { font-size: 16px; font-weight: bold; color: #FFFFFF; }
QLabel#ver {
    background: rgba(122, 107, 255, 0.16); color: #B9B1FF;
    border: 1px solid rgba(122, 107, 255, 0.38); border-radius: 7px;
    padding: 1px 7px; font-size: 10px; font-weight: bold;
}
QLabel#h1 { font-size: 15px; font-weight: bold; color: #FFFFFF; }
QLabel#h2 { font-size: 15px; font-weight: bold; color: #FFFFFF; }
QLabel#cardtitle { font-size: 12px; font-weight: bold; color: #CBD1E2; }
QLabel#sub { color: #8E96AC; font-size: 11.5px; }
QLabel#detail { color: #9AA4BC; font-size: 10.5px; }
QLabel#ok { color: #6FE0A8; font-size: 10.5px; font-weight: bold; }
QLabel#cd { color: #B9B1FF; font-size: 10.5px; font-weight: bold; }
QLabel#cdwarn { color: #FFD18A; font-size: 10.5px; font-weight: bold; }
QLabel#kvval { color: #E8EAF2; font-size: 12px; font-weight: bold; }
QLabel#avatar {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 rgba(122, 107, 255, 0.30), stop:1 rgba(91, 140, 255, 0.16));
    border: 1px solid rgba(122, 107, 255, 0.35); border-radius: 11px; font-size: 18px;
}
QLabel#chip {
    background: rgba(69, 212, 147, 0.10); color: #5FE3AE;
    border: 1px solid rgba(69, 212, 147, 0.28); border-radius: 11px;
    padding: 3px 10px; font-size: 11px; font-weight: bold;
}
QLabel#chipdim {
    background: rgba(255, 255, 255, 0.05); color: #AEB6CB;
    border: 1px solid rgba(255, 255, 255, 0.08); border-radius: 10px;
    padding: 3px 9px; font-size: 11px;
}
QLabel#overlay {
    background: rgba(8, 10, 16, 0.62); color: #C9D0E2;
    border: 1px solid rgba(255, 255, 255, 0.10); border-radius: 7px;
    padding: 2px 8px; font-size: 10.5px;
}
QLabel#logtitle { color: #CBD1E2; font-weight: bold; font-size: 12px; }

/* ===== 按钮 ===== */
QPushButton {
    background: rgba(255, 255, 255, 0.045);
    border: 1px solid rgba(255, 255, 255, 0.085);
    border-radius: 10px; padding: 6px 13px; color: #DDE2F0; font-size: 12px;
}
QPushButton:hover { background: rgba(255, 255, 255, 0.085); border-color: rgba(255, 255, 255, 0.16); color: #FFFFFF; }
QPushButton:pressed { background: rgba(122, 107, 255, 0.32); }
QPushButton:disabled { background: rgba(255, 255, 255, 0.022); color: #5E6478; border-color: rgba(255, 255, 255, 0.05); }
QPushButton#primary {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #7A6BFF, stop:1 #5B8CFF);
    border: 1px solid rgba(255, 255, 255, 0.18); border-radius: 11px;
    padding: 9px 20px; color: #FFFFFF; font-size: 13px; font-weight: bold;
}
QPushButton#primary:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #8A7CFF, stop:1 #6C9BFF);
    border-color: rgba(255, 255, 255, 0.34);
}
QPushButton#primary:pressed {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #6A5BF0, stop:1 #4C7DF0);
}
QPushButton#primary:disabled {
    background: rgba(122, 107, 255, 0.16); color: #8F93B0;
    border-color: rgba(122, 107, 255, 0.16);
}
QPushButton#danger {
    background: rgba(238, 111, 134, 0.10); border: 1px solid rgba(238, 111, 134, 0.28);
    color: #FF96A6;
}
QPushButton#danger:hover { background: rgba(238, 111, 134, 0.22); border-color: rgba(238, 111, 134, 0.55); color: #FFC2CB; }
QPushButton#mini { padding: 2px 9px; font-size: 11px; border-radius: 8px; }
QPushButton#linkbtn { background: transparent; border: none; color: #8F9BFF; font-size: 11px; padding: 1px 2px; }
QPushButton#linkbtn:hover { color: #B9C2FF; }

/* ===== 顶部横向页签 ===== */
QFrame#navdock {
    background: rgba(255, 255, 255, 0.035);
    border: 1px solid rgba(255, 255, 255, 0.075);
    border-radius: 14px;
}
QPushButton#navtab {
    background: transparent; border: 1px solid transparent; border-radius: 10px;
    padding: 7px 16px; color: #9AA3B8; font-size: 12.5px; font-weight: normal;
}
QPushButton#navtab:hover { background: rgba(255, 255, 255, 0.055); color: #FFFFFF; }
QPushButton#navtab:pressed { background: rgba(122, 107, 255, 0.20); }
QPushButton#navtab:checked {
    background: rgba(122, 107, 255, 0.20);
    border: 1px solid rgba(122, 107, 255, 0.55);
    color: #FFFFFF; font-weight: bold;
}
QFrame#dock { background: rgba(19, 22, 33, 0.92); border: 1px solid rgba(255, 255, 255, 0.075); border-radius: 20px; }

/* ===== 输入控件 ===== */
QLineEdit, QSpinBox, QComboBox {
    background: rgba(9, 11, 18, 0.85);
    border: 1px solid rgba(255, 255, 255, 0.09);
    border-radius: 9px; padding: 5px 9px; color: #E8EAF2; font-size: 12px;
}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus {
    border-color: rgba(122, 107, 255, 0.80); background: rgba(12, 15, 24, 0.95);
}
QComboBox:hover { border-color: rgba(255, 255, 255, 0.18); }
QComboBox::drop-down { border: none; width: 20px; }
QComboBox QAbstractItemView {
    background-color: #141827; color: #E8EAF2;
    selection-background-color: rgba(122, 107, 255, 0.55);
    border: 1px solid rgba(255, 255, 255, 0.10); outline: none;
}
QSpinBox::up-button, QSpinBox::down-button {
    background: rgba(255, 255, 255, 0.06); border: none; width: 15px;
}
QSpinBox QLineEdit, QDoubleSpinBox QLineEdit { color: #E8EAF2; background: transparent; border: none; padding: 0; }
QComboBox QLineEdit { color: #E8EAF2; background: transparent; }
QToolTip {
    background: #1A1E2E; color: #E8EAF2;
    border: 1px solid rgba(122, 107, 255, 0.45); border-radius: 8px; padding: 5px 8px;
}
QMenu { background: #171B29; color: #E8EAF2; border: 1px solid rgba(255, 255, 255, 0.09); border-radius: 12px; padding: 6px; }
QMenu::item { padding: 6px 18px; border-radius: 7px; }
QMenu::item:selected { background: rgba(122, 107, 255, 0.45); }
QMessageBox { background: #141827; }

/* ===== 步进器 / 物品库 ===== */
QWidget#stepper { background: rgba(9, 11, 18, 0.85); border: 1px solid rgba(255, 255, 255, 0.09); border-radius: 14px; }
QPushButton#stepbtn {
    background: transparent; border: none; border-radius: 10px;
    color: #C6CCDE; font-size: 15px; font-weight: bold; padding: 0;
}
QPushButton#stepbtn:hover { background: rgba(122, 107, 255, 0.35); color: #FFFFFF; }

/* ===== 表格 / 日志 / 文本 ===== */
QPlainTextEdit {
    background: transparent; border: none; color: #AEB6CB;
    font-family: Consolas, "Cascadia Mono", monospace; font-size: 11px;
}
QTextEdit, QListWidget {
    background: rgba(9, 11, 18, 0.85); border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 12px; color: #DDE2F0;
}
QTableWidget {
    background: rgba(9, 11, 18, 0.85); alternate-background-color: rgba(15, 18, 28, 0.85);
    color: #E2E6F5; gridline-color: rgba(255, 255, 255, 0.05);
    border: 1px solid rgba(255, 255, 255, 0.08); border-radius: 12px;
    selection-background-color: rgba(122, 107, 255, 0.45); selection-color: #FFFFFF;
}
QHeaderView::section { background: rgba(22, 26, 40, 0.94); color: #C6CCDE; border: none; padding: 6px; }
QTableWidget QTableCornerButton::section { background: rgba(22, 26, 40, 0.94); }

/* ===== 复选框 ===== */
QCheckBox { spacing: 8px; color: #C6CCDE; font-size: 12px; }
QCheckBox::indicator {
    width: 15px; height: 15px; border-radius: 4px;
    background: rgba(255, 255, 255, 0.05); border: 1px solid rgba(255, 255, 255, 0.22);
}
QCheckBox::indicator:hover { border-color: rgba(122, 107, 255, 0.85); }
QCheckBox::indicator:checked { background: #7A6BFF; border-color: #A79EFF; }

/* ===== 滚动区 ===== */
QScrollArea { border: none; background: transparent; }
QScrollArea > QWidget > QWidget { background: transparent; }
QScrollArea > QWidget { background: transparent; }
QScrollBar:vertical { background: transparent; width: 8px; margin: 2px; }
QScrollBar::handle:vertical { background: rgba(255, 255, 255, 0.16); border-radius: 4px; min-height: 30px; }
QScrollBar::handle:vertical:hover { background: rgba(255, 255, 255, 0.30); }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

/* ===== 预览窗 ===== */
QLabel#preview {
    background: #0A0C13; border-radius: 15px;
    border: 1px solid rgba(255, 255, 255, 0.065); color: #6B7389;
}
"""

# ---------------------------------------------------------------- 背景
class BackgroundWidget(QWidget):
    """壁纸 + 极光（Aurora）动态柔光背景。

    ★ 2026-12-24：用户反馈「貌似没什么区别」→ 升级成会呼吸的极光背景：
      底图缓存（不每帧缩放）；上面叠纵向暗幕，再把一张预渲染的极光纹理
      按正弦轨迹缓慢漂移绘制（纹理只生成一次，每帧只是贴图，开销很低）。
      窗口隐藏/最小化时停表，不占 CPU。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pm = QPixmap()
        self._scaled = None
        self._scaled_key = None
        self._aurora = None
        self._aurora_key = None
        self._phase = 0.0
        self.setObjectName("bg")
        # ★ 2026-12-24：用户反馈卡顿严重 → 取消 70ms 极光漂移（整窗重绘最耗 CPU），
        #   改为一次性合成的静态底图（壁纸+暗幕+柔光），重绘时只贴一张图。
        self._timer = QTimer(self)
        self._timer.setInterval(70)
        self._timer.timeout.connect(self._tick_aurora)
        self._composite = None
        self._composite_key = None
        try:
            self.setAttribute(Qt.WA_OpaquePaintEvent, True)
        except Exception:
            pass
        try:
            self._timer.stop()
        except Exception:
            pass

    def set_wallpaper(self, path):
        self._composite = None
        self._composite_key = None
        if path and os.path.exists(path):
            self._pm = QPixmap(path)
        else:
            self._pm = QPixmap()
        self._scaled = None
        self._scaled_key = None
        self.update()

    def resizeEvent(self, event):
        self._scaled = None
        self._scaled_key = None
        self._aurora = None
        self._aurora_key = None
        self._composite = None
        self._composite_key = None
        super().resizeEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        # 静态柔光背景：不启动动画定时器（省 CPU，避免整窗 14fps 重绘卡顿）

    def hideEvent(self, event):
        super().hideEvent(event)

    def _tick_aurora(self):
        self._phase = (self._phase + 0.013) % 6.2831853
        self.update()

    def _bg_pixmap(self):
        if self._pm.isNull():
            return None
        key = (self.width(), self.height())
        if self._scaled is not None and self._scaled_key == key:
            return self._scaled
        self._scaled = self._pm.scaled(self.size(), Qt.KeepAspectRatioByExpanding,
                                       Qt.SmoothTransformation)
        self._scaled_key = key
        return self._scaled

    def _aurora_pixmap(self):
        """预渲染极光纹理：比窗口大 20%，给漂移留余量（紫 / 青 / 粉三团柔光）。"""
        w, h = self.width(), self.height()
        if w <= 0 or h <= 0:
            return None
        key = (w, h)
        if self._aurora is not None and self._aurora_key == key:
            return self._aurora
        pw, ph = int(w * 1.20), int(h * 1.20)
        pm = QPixmap(pw, ph)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        r = max(pw, ph)
        blobs = [
            (0.20, 0.26, 0.62, QColor(124, 92, 255, 96)),    # 紫
            (0.86, 0.12, 0.52, QColor(62, 198, 252, 74)),    # 青
            (0.74, 0.90, 0.56, QColor(255, 104, 214, 50)),   # 粉
            (0.05, 0.92, 0.46, QColor(64, 140, 255, 46)),    # 蓝
        ]
        for fx, fy, fr, col in blobs:
            g = QRadialGradient(pw * fx, ph * fy, r * fr)
            g.setColorAt(0.0, col)
            c1 = QColor(col)
            c1.setAlpha(int(col.alpha() * 0.45))
            g.setColorAt(0.45, c1)
            g.setColorAt(1.0, QColor(col.red(), col.green(), col.blue(), 0))
            p.setPen(Qt.NoPen)
            p.setBrush(g)
            p.drawRect(0, 0, pw, ph)
        p.end()
        self._aurora = pm
        self._aurora_key = key
        return pm

    def _composite_pixmap(self):
        """把 壁纸 + 暗幕 + 柔光 一次性合成到一张不透明底图（缓存到尺寸/壁纸变化）。"""
        w, h = self.width(), self.height()
        if w <= 0 or h <= 0:
            return None
        key = (w, h, id(self._pm))
        if self._composite is not None and self._composite_key == key:
            return self._composite
        pm = QPixmap(w, h)
        pm.fill(QColor("#0D1018"))
        p = QPainter(pm)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        scaled = self._bg_pixmap()
        if scaled is not None:
            p.drawPixmap((w - scaled.width()) // 2, (h - scaled.height()) // 2, scaled)
        g2 = QLinearGradient(0, 0, 0, h)
        g2.setColorAt(0.0, QColor(8, 10, 18, 172))
        g2.setColorAt(0.55, QColor(7, 9, 16, 198))
        g2.setColorAt(1.0, QColor(5, 6, 12, 224))
        p.fillRect(0, 0, w, h, g2)
        ap = self._aurora_pixmap()
        if ap is not None:
            p.drawPixmap(int(-w * 0.10), int(-h * 0.10), ap)
        p.end()
        self._composite = pm
        self._composite_key = key
        return pm

    def paintEvent(self, event):
        p = QPainter(self)
        comp = self._composite_pixmap()
        if comp is not None:
            p.drawPixmap(0, 0, comp)
        else:
            p.fillRect(self.rect(), QColor("#0D1018"))
        p.end()


# ---------------------------------------------------------------- 预览线程
class Stepper(QWidget):
    """胶囊步进器： − 数字 + （QLabel 显示，避免原生 SpinBox 黑字）。"""
    changed = Signal(int)

    def __init__(self, value=0, minv=0, maxv=9999, step=1):
        super().__init__()
        self.setObjectName("stepper")
        self.minv = minv
        self.maxv = maxv
        self.stepv = step
        self._v = min(maxv, max(minv, int(value)))
        h = QHBoxLayout(self)
        h.setContentsMargins(5, 4, 5, 4)
        h.setSpacing(2)
        btn_m = QPushButton("−")
        btn_m.setObjectName("stepbtn")
        btn_m.setFixedSize(30, 30)
        btn_m.clicked.connect(lambda: self._apply(self._v - self.stepv))
        self.lb = QLabel(str(self._v))
        self.lb.setAlignment(Qt.AlignCenter)
        self.lb.setFixedWidth(52)
        self.lb.setStyleSheet(
            "color:#F2F3F8; font-weight:bold; font-size:15px; background:transparent;")
        btn_p = QPushButton("+")
        btn_p.setObjectName("stepbtn")
        btn_p.setFixedSize(30, 30)
        btn_p.clicked.connect(lambda: self._apply(self._v + self.stepv))
        h.addWidget(btn_m)
        h.addWidget(self.lb)
        h.addWidget(btn_p)

    def _apply(self, v):
        v = min(self.maxv, max(self.minv, int(v)))
        if v != self._v:
            self._v = v
            self.lb.setText(str(v))
            self.changed.emit(v)

    def value(self):
        return self._v

    def setValue(self, v):
        self._apply(v)


class ItemCard(QFrame):
    """物品库卡片：图标 + 名称，点击整卡勾选。"""
    toggled = Signal()

    def __init__(self, name, icon_path, checked=False, display_name=None):
        super().__init__()
        self.name = name
        self._checked = bool(checked)
        self.setObjectName("itemcard")
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(82, 96)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 8, 6, 6)
        lay.setSpacing(4)
        icon = QLabel()
        icon.setAlignment(Qt.AlignCenter)
        icon.setStyleSheet("background:transparent;")
        pm = QPixmap(icon_path) if icon_path else QPixmap()
        if not pm.isNull():
            icon.setPixmap(pm.scaled(44, 44, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            icon.setText("?")
            icon.setStyleSheet("color:#6B7280; font-size:20px; background:transparent;")
        lay.addWidget(icon)
        lb = QLabel(display_name or name)
        lb.setAlignment(Qt.AlignCenter)
        lb.setWordWrap(True)
        lb.setStyleSheet("color:#D7DAE6; font-size:10px; background:transparent;")
        lay.addWidget(lb)
        self._apply()

    def isChecked(self):
        return self._checked

    def _apply(self):
        self.setProperty("checked", "true" if self._checked else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._checked = not self._checked
            self._apply()
            self.toggled.emit()
        super().mousePressEvent(event)


class PreviewView(QLabel):
    """模拟器画面预览 + 直接操控：左键点击=点按，左键拖动=滑动，右键=返回键。"""
    tapped = Signal(float, float)
    swiped = Signal(float, float, float, float)
    backClicked = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("preview")
        self.setAlignment(Qt.AlignCenter)
        self.setCursor(Qt.CrossCursor)
        self._pm = None
        self._draw_rect = (0, 0, 0, 0)
        self._press = None

    def set_frame(self, pm):
        self._pm = pm
        self._rescale()

    def setText(self, text):
        """显示提示文字时必须清掉上一帧：否则模拟器关了 QLabel 仍优先画旧 pixmap。"""
        self._pm = None
        self._draw_rect = (0, 0, 0, 0)
        try:
            self.setPixmap(QPixmap())
        except Exception:
            pass
        super().setText(text)

    def resizeEvent(self, event):
        self._rescale()
        super().resizeEvent(event)

    def _rescale(self):
        if self._pm is None or self._pm.isNull():
            return
        scaled = self._pm.scaled(self.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.setPixmap(scaled)
        self._draw_rect = ((self.width() - scaled.width()) // 2,
                           (self.height() - scaled.height()) // 2,
                           scaled.width(), scaled.height())

    def _to_norm(self, pos):
        x, y, w, h = self._draw_rect
        if w <= 0 or h <= 0:
            return None
        if not (x <= pos.x() <= x + w and y <= pos.y() <= y + h):
            return None
        return ((pos.x() - x) / float(w), (pos.y() - y) / float(h))

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._press = self._to_norm(event.position().toPoint())
        elif event.button() == Qt.RightButton:
            self.backClicked.emit()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.LeftButton or self._press is None:
            return
        start = self._press
        self._press = None
        end = self._to_norm(event.position().toPoint())
        if start is None or end is None:
            return
        if abs(end[0] - start[0]) < 0.006 and abs(end[1] - start[1]) < 0.006:
            self.tapped.emit(end[0], end[1])
        else:
            self.swiped.emit(start[0], start[1], end[0], end[1])


class _PreviewSignals(QObject):
    got = Signal(object, bool)


class _PreviewWorker(threading.Thread):
    """后台截图线程：MuMu SDK（约 25ms）优先、adb 回退；降采样后交给主线程。"""

    def __init__(self, dev, signals, max_side=960):
        super().__init__(daemon=True)
        self.dev = dev
        self.signals = signals
        self.max_side = max_side

    def run(self):
        try:
            img = self.dev.cap()
        except Exception:
            img = None
        if img is None:
            # 在线状态也放到后台线程判定：adb.online() 是子进程调用，放 UI 线程会卡死界面
            try:
                online = bool(self.dev.adb.online())
            except Exception:
                online = False
            self.signals.got.emit(None, online)
            return
        try:
            h, w = img.shape[:2]
            m = max(w, h)
            if m > self.max_side:   # 1920→960：主线程缩放/上传开销约降 75%
                f = self.max_side / float(m)
                img = cv2.resize(img, (max(1, int(round(w * f))), max(1, int(round(h * f)))),
                                 interpolation=cv2.INTER_AREA)
            rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
            h, w = rgb.shape[:2]
            qimg = QImage(rgb.data, w, h, 3 * w, QImage.Format_RGB888).copy()
            self.signals.got.emit(qimg, True)
        except Exception:
            self.signals.got.emit(None, False)


# ---------------------------------------------------------------- 账号卡片
class AccountCard(QFrame):
    clicked = Signal(object)

    def __init__(self, inst, parent=None):
        super().__init__(parent)
        self.inst = inst
        self.setObjectName("card")
        self.setCursor(Qt.PointingHandCursor)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 13, 16, 13)
        lay.setSpacing(11)
        self.dot = QLabel("●")
        self.dot.setStyleSheet("color:#9AA0AE; font-size:16px;")
        lay.addWidget(self.dot)
        col = QVBoxLayout()
        col.setSpacing(3)
        self.lb_name = QLabel(inst.get("name", "实例"))
        self.lb_name.setStyleSheet("font-size:15px; font-weight:bold; color:#FFFFFF;")
        self.lb_serial = QLabel(inst.get("serial", ""))
        self.lb_serial.setObjectName("sub")
        col.addWidget(self.lb_name)
        col.addWidget(self.lb_serial)
        lay.addLayout(col, 1)
        self.lb_state = QLabel("未连接")
        self.lb_state.setObjectName("sub")
        lay.addWidget(self.lb_state)
        self._css_dot = ""
        self._css_state = ""
        self._pulse_q = -1
        self._last_text = ""

    def set_selected(self, on):
        self.setProperty("selected", "true" if on else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def _apply_css(self, dot_css, state_css):
        """只在样式真的变化时才 setStyleSheet（每 tick 重设会触发整卡 QSS 重算 → 卡顿）。"""
        if dot_css != self._css_dot:
            self._css_dot = dot_css
            self.dot.setStyleSheet(dot_css)
        if state_css != self._css_state:
            self._css_state = state_css
            self.lb_state.setStyleSheet(state_css)

    def update_state(self, st):
        if st != self._last_text:
            self._last_text = st
            self.lb_state.setText(st)
        running = ("运行" in st or "挂机" in st)
        if "离线" in st or "异常" in st:
            self._apply_css("color:#FF7B8E; font-size:16px;",
                            "color:#FF9AA8; font-size:12px; font-weight:bold;")
            return
        if running:
            # 运行中：状态灯呼吸脉冲（量化到 12 档，样式每 ~0.5 秒才变一次）
            ph = (time.time() % 2.4) / 2.4
            k = 0.5 + 0.5 * math.cos(2 * math.pi * ph)      # 1 → 0 → 1
            q = int(round(k * 12))
            if q == self._pulse_q:
                return
            self._pulse_q = q
            alpha = int(105 + 130 * q / 12.0)
            self._apply_css("color:rgba(111,224,168,%d); font-size:16px;" % alpha,
                            "color:#93F2E2; font-size:12px; font-weight:bold;")
            return
        self._pulse_q = -1
        color = "#6FE0A8" if ("连接" in st and "未" not in st) else "#9AA0AE"
        self._apply_css("color:%s; font-size:16px;" % color, "")

    def mousePressEvent(self, event):
        self.clicked.emit(self)
        super().mousePressEvent(event)


class RingWidget(QWidget):
    """任务勾选进度圆环（任务配置卡片中心数字）。"""

    def __init__(self, diameter=82, parent=None):
        super().__init__(parent)
        self._done = 0
        self._total = 0
        self.setFixedSize(diameter, diameter)

    def setValue(self, done, total):
        self._done = max(0, int(done))
        self._total = max(0, int(total))
        self.update()

    def paintEvent(self, event):
        try:
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing, True)
            w = min(self.width(), self.height())
            pen = 6.0
            rect = QRectF(pen / 2.0 + 2, pen / 2.0 + 2, w - pen - 4, w - pen - 4)
            p.setPen(QPen(QColor(255, 255, 255, 22), pen, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(rect, 0, 360 * 16)
            ratio = (float(self._done) / self._total) if self._total else 0.0
            ratio = max(0.0, min(1.0, ratio))
            if ratio > 0:
                p.setPen(QPen(QColor("#7E86FF"), pen, Qt.SolidLine, Qt.RoundCap))
                p.drawArc(rect, 90 * 16, -int(360 * 16 * ratio))
            p.setPen(QColor("#FFFFFF"))
            f = p.font()
            f.setPixelSize(17)
            f.setBold(True)
            p.setFont(f)
            p.drawText(self.rect().adjusted(0, -10, 0, -10), Qt.AlignCenter, str(self._done))
            p.setPen(QColor("#8E96AC"))
            f.setPixelSize(9)
            f.setBold(False)
            p.setFont(f)
            p.drawText(self.rect().adjusted(0, 22, 0, 22), Qt.AlignCenter, "共 %d 项" % self._total)
        except Exception:
            pass


class ToggleSwitch(QAbstractButton):
    """胶囊开关（全局控制卡片用）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(36, 20)

    def paintEvent(self, event):
        try:
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing, True)
            on = self.isChecked()
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#7A6BFF") if on else QColor(255, 255, 255, 36))
            p.drawRoundedRect(0, 0, 36, 20, 10, 10)
            p.setBrush(QColor("#FFFFFF"))
            p.drawEllipse(18 if on else 2, 2, 16, 16)
        except Exception:
            pass


# ---------------------------------------------------------------- 设置对话框
class SettingsDialog(QDialog):
    def __init__(self, parent, cfg):
        super().__init__(parent)
        self.setWindowTitle("辅助设置")
        self.setMinimumWidth(460)
        self.setStyleSheet(STYLE)
        cur = settings.load()
        form = QFormLayout(self)

        wp_row = QHBoxLayout()
        self.lb_wp = QLabel(os.path.basename(_wallpaper_path()))
        self.lb_wp.setObjectName("sub")
        btn_wp = QPushButton("选择壁纸…")
        btn_wp.clicked.connect(self._browse_wallpaper)
        btn_wp_reset = QPushButton("恢复默认")
        btn_wp_reset.clicked.connect(self._reset_wallpaper)
        wp_row.addWidget(self.lb_wp, 1)
        wp_row.addWidget(btn_wp)
        wp_row.addWidget(btn_wp_reset)
        form.addRow("面板壁纸", wp_row)
        self._wallpaper = cur.get("wallpaper", "") or ""

        self.cb_dev = QCheckBox("开发者模式（解锁单测任务）")
        self.cb_dev.setChecked(bool(cur.get("dev_mode", False)))
        form.addRow("开发者模式", self.cb_dev)

        adb_row = QHBoxLayout()
        self.ed_adb = QLineEdit(cfg.get("adb_path", ""))
        self.ed_adb.setStyleSheet(
            "QLineEdit { color:#EAECF5; background:rgba(10,12,20,0.65);"
            "border:1px solid rgba(255,255,255,0.12); border-radius:7px; padding:4px 8px; }")
        btn_browse = QPushButton("浏览…")
        btn_browse.clicked.connect(self._browse)
        adb_row.addWidget(self.ed_adb, 1)
        adb_row.addWidget(btn_browse)
        form.addRow("adb.exe 路径", adb_row)

        hint = QLabel("各任务参数（许愿树阈值、通行证选项、悬赏关卡等）在「任务配置」页面调整。")
        hint.setWordWrap(True)
        hint.setObjectName("sub")
        form.addRow(hint)

        # ---- 在线更新（MAA 式：检查 Release → 下载整包 → 退出覆盖 → 自动重启）----
        self.want_update = False
        ver_row = QHBoxLayout()
        lb_ver = QLabel("v%s" % APP_VERSION)
        lb_ver.setObjectName("sub")
        btn_upd = QPushButton("检查更新")
        btn_upd.clicked.connect(self._ask_update)
        ver_row.addWidget(lb_ver, 1)
        ver_row.addWidget(btn_upd)
        form.addRow("当前版本", ver_row)
        try:
            _ucfg = updater.load_config()
        except Exception:
            _ucfg = {}
        self.cb_autoupd = QCheckBox("启动时自动检查更新")
        self.cb_autoupd.setChecked(bool(_ucfg.get("auto_check", True)))
        form.addRow("自动更新", self.cb_autoupd)

        from PySide6.QtWidgets import QDialogButtonBox
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def _ask_update(self):
        """点「检查更新」：先关掉本对话框（避免模态叠模态），由主窗口发起检查。"""
        self.want_update = True
        self.accept()

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择 adb.exe",
                                              self.ed_adb.text(), "adb.exe (adb.exe);;所有文件 (*.*)")
        if path:
            self.ed_adb.setText(path)

    def _browse_wallpaper(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择壁纸图片", "",
                                              "图片 (*.png *.jpg *.jpeg *.webp *.bmp)")
        if path:
            self._wallpaper = path
            self.lb_wp.setText(os.path.basename(path))

    def _reset_wallpaper(self):
        self._wallpaper = ""
        self.lb_wp.setText(os.path.basename(DEFAULT_WALLPAPER))

    def adb_path(self):
        return self.ed_adb.text().strip()

    def wallpaper(self):
        return self._wallpaper

    def values(self):
        return {"wallpaper": self._wallpaper, "dev_mode": self.cb_dev.isChecked(),
                "auto_check_update": self.cb_autoupd.isChecked()}


# ---------------------------------------------------------------- 主窗口
class MainWindow(QMainWindow):
    license_sig = Signal(dict)
    # ★ 2026-12-06：「停止单项」在后台线程等线程收尾，用信号回主线程改按钮，
    #   绝不在 UI 线程里 join（连点会累计阻塞 → Windows 判定「未响应」）
    solo_stop_sig = Signal(bool)
    stopped_sig = Signal(str, bool)
    # ★ 2026-12-08：「全部开始」= 起模拟器 → 连接 → 开始任务；起模拟器等耗时动作
    #   在后台线程做，进度与「逐个开跑」用信号回主线程（绝不在工作线程碰控件）
    auto_msg_sig = Signal(str)
    auto_one_sig = Signal(str)
    auto_done_sig = Signal()

    def __init__(self):
        super().__init__()
        self.cfg = load_config()
        self._migrate_tasks()
        self.tick_handlers = []
        self.cards = []
        self.runners = {}
        self._ghost_connecting = set()   # 正在连接中的实例 serial：窗口一出现就藏，别闪
        self._ghost_online = {}          # serial -> (ts, online)：隐身范围查询的在线缓存
        self._selected = None
        self._form_task_key = ""
        self._form_target = None
        self._really_quit = False
        self._preview_busy = False
        self._preview_serial = None
        self._preview_retry_at = 0.0
        self._preview_reconnect_at = 0.0
        self._preview_signals = _PreviewSignals()
        self._preview_signals.got.connect(self._on_preview)
        self._solo_stopping = False          # 单项停止收尾中，防连点重复 join
        self._stopping_ids = set()           # 账号「停止」收尾中的实例 id，防连点
        self._stop_all_busy = False          # 「全部停止」收尾中，防连点
        self.solo_stop_sig.connect(self._on_solo_stopped)
        self.stopped_sig.connect(self._on_stopped)
        self.auto_msg_sig.connect(self._auto_msg)
        self.auto_one_sig.connect(self._auto_start_one)
        self.auto_done_sig.connect(self._auto_done)
        self.setWindowTitle("%s v%s" % (APP_NAME, APP_VERSION))
        self.setWindowIcon(make_icon())
        self.setStyleSheet(STYLE)
        self.resize(1280, 800)
        self._build()
        self.tick_handlers.append(self._refresh_task_progress)
        self._refresh_task_progress(force=True)
        self._build_tray()
        # ★ 在线更新：MAA 式「Release 检查 → 整包替换 → 自动重启」
        self.upd_flow = UpdateFlow(self)
        if updater.load_config().get("auto_check", True):
            QTimer.singleShot(15000, lambda: self.upd_flow.start(manual=False))
        for inst in self.cfg["instances"]:
            self.add_card(inst)
        if self.cards:
            self._select_card(self.cards[0])
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(400)
        self.preview_timer = QTimer(self)
        self.preview_timer.timeout.connect(self._tick_preview)
        # 250ms 轮询（约 4fps）+ _preview_busy 串行门控：够看清操作，CPU 占用更低
        self.preview_timer.start(250)
        self._apply_dev_mode()
        # ★ 2026-12-16 用户：隐身窗口只藏「连接上的实例」，没连接的 MuMu 实例窗口不碰
        mumuwindow.set_scope_provider(self._ghost_scope_hwnds)
        self._apply_ghost()
        # 授权：启动后自动向服务器同步一次（10 分钟内复用缓存）
        self._lic_busy = False
        self.license_sig.connect(self._on_license_result)
        QTimer.singleShot(800, lambda: self._refresh_license_async(False))
        # ★ 更新后首次启动：再弹一次更新公告（本次更新了哪些，每版一次）
        QTimer.singleShot(1600, self._maybe_show_whatsnew)

    def _maybe_show_whatsnew(self):
        """更新完成后的首次启动：把这次的更新公告再展示一遍（每版一次，可忽略）。"""
        try:
            cfg = updater.load_config()
            ver = str(cfg.get("announce_version") or "").lstrip("vV")
            cur = str(APP_VERSION).lstrip("vV")
            if not ver or ver != cur:
                return
            if str(cfg.get("announce_seen") or "").lstrip("vV") == cur:
                return
            if str(cfg.get("announce_snooze") or "").lstrip("vV") == cur:
                return
            dlg = AnnounceDialog(self, cur, str(cfg.get("announce_notes") or ""),
                                 mode="after")
            dlg.exec()
            cfg2 = updater.load_config()
            cfg2["announce_seen"] = cur
            updater.save_config(cfg2)
        except Exception:
            pass

    def _migrate_tasks(self):
        """老配置迁移：v2 补全任务；v3 补推图；v4 推图移出日常；v5 补广场挂机；v6 补新移植模块。"""
        ver = int(self.cfg.get("tasks_version", 0))
        if ver >= 6:
            return
        reg = [k for k, _ in TASK_ORDER if k in REGISTRY]
        # v6 新增的移植模块（与 APK 功能/ 目录对齐）
        new_keys = [k for k in ("daily_hook", "soda", "guide", "daily_checkin", "farm") if k in REGISTRY]
        for inst in self.cfg.get("instances", []):
            cur = [k for k in (inst.get("tasks") or []) if k in REGISTRY]
            if ver < 2:
                cur = list(dict.fromkeys(cur + reg))
                inst.pop("enabled", None)
            elif ver < 3 and "push" in REGISTRY and "push" not in cur:
                cur.append("push")
            # ★ v4：推图是单项功能，不随日常任务执行
            cur = [k for k in cur if k != "push"]
            # ★ v5：新增广场挂机（默认开启，可在任务配置里关掉）
            if "plaza" in REGISTRY and "plaza" not in cur:
                cur.append("plaza")
            # ★ v6：补齐 APK 已移植但配置里还没有的模块
            for k in new_keys:
                if k not in cur:
                    cur.append(k)
            inst["tasks"] = cur
        self.cfg["tasks_version"] = 6
        save_config(self.cfg)

    # ---------------- 构建 ----------------
    def _build(self):
        self.bg = BackgroundWidget()
        self.bg.set_wallpaper(_wallpaper_path())
        self.setCentralWidget(self.bg)
        root = QVBoxLayout(self.bg)
        root.setContentsMargins(18, 14, 18, 14)
        root.setSpacing(12)

        # ===== 顶栏：品牌 | 横向页签 | 壁纸/已选/在线/辅助设置 =====
        head = QHBoxLayout()
        head.setSpacing(10)
        logo = QLabel()
        logo.setPixmap(make_icon(64).pixmap(38, 38))
        head.addWidget(logo)
        t1 = QLabel(APP_NAME)
        t1.setObjectName("title")
        head.addWidget(t1)
        lb_ver = QLabel("v%s" % APP_VERSION)
        lb_ver.setObjectName("ver")
        head.addWidget(lb_ver)
        head.addSpacing(14)

        # 横向页签导航坞
        navbox = QFrame()
        navbox.setObjectName("navdock")
        nv = QHBoxLayout(navbox)
        nv.setContentsMargins(4, 3, 4, 3)
        nv.setSpacing(2)
        self.btn_nav_account = QPushButton("👤  账号")
        self.btn_nav_task = QPushButton("📋  任务")
        self.btn_nav_lic = QPushButton("🔑  激活")
        self.btn_nav_set = QPushButton("⚙  设置")
        self.btn_nav_account.setToolTip("账号管理：账号列表 + 实时画面 + 运行日志")
        self.btn_nav_task.setToolTip("任务配置：任务列表 + 专属参数 + 物品库")
        self.btn_nav_lic.setToolTip("激活：授权状态与激活码")
        self.btn_nav_set.setToolTip("辅助设置：壁纸、adb、自动更新等")
        for b in (self.btn_nav_account, self.btn_nav_task,
                  self.btn_nav_lic, self.btn_nav_set):
            b.setObjectName("navtab")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            nv.addWidget(b)
        self.nav_group = QButtonGroup(self)
        for b in (self.btn_nav_account, self.btn_nav_task,
                  self.btn_nav_lic, self.btn_nav_set):
            self.nav_group.addButton(b)
        self.btn_nav_account.setChecked(True)
        # 选中账号后才显示其它功能（用户要求）
        self.btn_nav_task.setVisible(False)
        self.btn_nav_set.setVisible(False)
        self.lb_side_note = QLabel("")
        self.lb_side_note.setVisible(False)
        head.addWidget(navbox)

        head.addStretch(1)
        self.lb_wall = QLabel("壁纸: " + _wallpaper_label())
        self.lb_wall.setObjectName("sub")
        head.addWidget(self.lb_wall)
        lb_dot = QLabel("·")
        lb_dot.setObjectName("sub")
        head.addWidget(lb_dot)
        self.lb_count = QLabel("已选 0 / 0")
        self.lb_count.setObjectName("sub")
        head.addWidget(self.lb_count)
        self.lb_conn = QLabel("未连接")
        self.lb_conn.setObjectName("chip")
        head.addWidget(self.lb_conn)
        btn_set_head = QPushButton("⚙")
        btn_set_head.setToolTip("打开辅助设置对话框（壁纸 / adb / 自动更新）")
        btn_set_head.setFixedSize(32, 30)
        btn_set_head.clicked.connect(self._settings)
        head.addWidget(btn_set_head)
        root.addLayout(head)

        # 内容：堆叠页
        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_accounts_page())
        self.stack.addWidget(self._build_tasks_page())
        self.stack.addWidget(self._build_settings_page())
        self.stack.addWidget(self._build_license_page())
        root.addWidget(self.stack, 1)

        self.btn_nav_account.clicked.connect(lambda: self.stack.setCurrentIndex(0))
        self.btn_nav_task.clicked.connect(self._goto_task_page)
        self.btn_nav_lic.clicked.connect(self._goto_license_page)
        self.btn_nav_set.clicked.connect(lambda: self.stack.setCurrentIndex(2))
        self.stack.currentChanged.connect(self._on_page_changed)

    def _on_page_changed(self, idx):
        btns = {0: self.btn_nav_account, 1: self.btn_nav_task,
                2: self.btn_nav_set, 3: self.btn_nav_lic}
        b = btns.get(idx)
        if b is not None and not b.isChecked():
            b.setChecked(True)
        self._animate_page(idx)

    def _animate_page(self, idx):
        """切页 200ms 淡入（OutCubic），动画完立刻摘掉 effect 不留开销。"""
        try:
            w = self.stack.widget(idx)
            if w is None:
                return
            prev = getattr(self, "_page_anim", None)
            if prev is not None:
                try:
                    prev.stop()
                except Exception:
                    pass
            oldw = getattr(self, "_page_fx_widget", None)
            if oldw is not None and oldw is not w:
                try:
                    oldw.setGraphicsEffect(None)
                except Exception:
                    pass
            fx = QGraphicsOpacityEffect(w)
            fx.setOpacity(0.0)
            w.setGraphicsEffect(fx)
            anim = QPropertyAnimation(fx, b"opacity", self)
            anim.setDuration(200)
            anim.setStartValue(0.0)
            anim.setEndValue(1.0)
            anim.setEasingCurve(QEasingCurve.OutCubic)
            anim.finished.connect(lambda ww=w: self._page_fade_done(ww))
            self._page_anim = anim
            self._page_fx_widget = w
            anim.start()
        except Exception:
            pass

    def _page_fade_done(self, w):
        try:
            if getattr(self, "_page_anim", None) is not None:
                self._page_anim.deleteLater()
                self._page_anim = None
            w.setGraphicsEffect(None)
            self._page_fx_widget = None
        except Exception:
            pass

    def _build_accounts_page(self):
        page = QWidget()
        lay = QHBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        # ---------------- 左列：实时画面 + 运行日志 ----------------
        left = QVBoxLayout()
        left.setSpacing(12)

        prev_card = QFrame()
        prev_card.setObjectName("panel")
        pl = QVBoxLayout(prev_card)
        pl.setContentsMargins(16, 12, 16, 12)
        pl.setSpacing(10)

        ph = QHBoxLayout()
        ph.setSpacing(10)
        avatar = QLabel("🍪")
        avatar.setObjectName("avatar")
        avatar.setFixedSize(36, 36)
        avatar.setAlignment(Qt.AlignCenter)
        ph.addWidget(avatar)
        pcol = QVBoxLayout()
        pcol.setSpacing(1)
        self.lb_detail_title = QLabel("未选择账号")
        self.lb_detail_title.setObjectName("h2")
        self.lb_detail_sub = QLabel("添加实例后选择账号查看实时画面")
        self.lb_detail_sub.setObjectName("sub")
        pcol.addWidget(self.lb_detail_title)
        pcol.addWidget(self.lb_detail_sub)
        ph.addLayout(pcol)
        ph.addStretch(1)
        self.lb_prev_chip = QLabel("未连接")
        self.lb_prev_chip.setObjectName("chipdim")
        ph.addWidget(self.lb_prev_chip)
        pl.addLayout(ph)

        self.preview = PreviewView()
        self.preview.setText("选择账号后在这里显示模拟器画面\n可直接点击 / 拖动 / 右键返回操控")
        self.preview.setMinimumHeight(240)
        self.preview.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.preview.tapped.connect(self._preview_tap)
        self.preview.swiped.connect(self._preview_swipe)
        self.preview.backClicked.connect(self._preview_back)
        pl.addWidget(self.preview, 1)

        # 画面左上角的浮层标签（固定在预览控件左上）
        chip1 = QLabel("实时画面", self.preview)
        chip1.setObjectName("overlay")
        chip1.adjustSize()
        chip1.move(12, 10)
        chip1.raise_()
        chip2 = QLabel("可直接点击 / 拖动操控", self.preview)
        chip2.setObjectName("overlay")
        chip2.adjustSize()
        chip2.move(12 + chip1.width() + 6, 10)
        chip2.raise_()

        pf = QHBoxLayout()
        pf.setSpacing(8)
        btn_start = QPushButton("▶  开始")
        btn_start.setObjectName("primary")
        btn_start.clicked.connect(self._start_selected)
        pf.addWidget(btn_start)
        btn_stop_one = QPushButton("■  停止")
        btn_stop_one.clicked.connect(self._stop_selected)
        pf.addWidget(btn_stop_one)
        btn_del = QPushButton("删除")
        btn_del.setObjectName("danger")
        btn_del.clicked.connect(self._delete_selected)
        pf.addWidget(btn_del)
        btn_conn = QPushButton("连接")
        btn_conn.clicked.connect(self._connect_selected)
        pf.addWidget(btn_conn)
        btn_emu = QPushButton("模拟器实例")
        btn_emu.clicked.connect(self._start_emulator)
        pf.addWidget(btn_emu)
        self.cb_test = QComboBox()
        self.cb_test.addItem("单测任务…", "")
        for key, _ in TASK_ORDER:
            if key in REGISTRY:
                self.cb_test.addItem(REGISTRY[key].label, key)
        self.cb_test.currentIndexChanged.connect(self._test_task)
        self.cb_test.setToolTip("开发者功能：开发者功能：在「辅助设置」打开开发者模式后可用")
        self.cb_test.setVisible(bool(settings.get("dev_mode")))
        pf.addWidget(self.cb_test)
        pf.addStretch(1)
        self.lb_run_state = QLabel("状态：未连接")
        self.lb_run_state.setObjectName("sub")
        pf.addWidget(self.lb_run_state)
        pl.addLayout(pf)

        # 旧版工具栏的两项开关：逻辑仍同步，只是不再占画面区（改由右侧「全局控制」开关控制）
        self.cb_dev_bar = QCheckBox("开发模式", self)
        self.cb_dev_bar.setChecked(bool(settings.get("dev_step_shots")))
        self.cb_dev_bar.setVisible(False)
        self.cb_dev_bar.toggled.connect(self._toggle_step_shots)
        self.btn_ghost = QPushButton(self)
        self.btn_ghost.setCheckable(True)
        self.btn_ghost.setChecked(bool(settings.get("ghost_window", True)))
        self.btn_ghost.setVisible(False)
        self.btn_ghost.toggled.connect(self._toggle_ghost)

        left.addWidget(prev_card, 10)

        # 全局控制卡片（中列，单项功能下方；纵向排布适配中列窄宽度）
        ctrl = QFrame()
        ctrl.setObjectName("panel")
        cv = QVBoxLayout(ctrl)
        cv.setContentsMargins(14, 10, 14, 10)
        cv.setSpacing(7)

        ch = QHBoxLayout()
        ct = QLabel("全局控制")
        ct.setObjectName("cardtitle")
        ch.addWidget(ct)
        ch.addStretch(1)
        cs = QLabel("一键启停")
        cs.setObjectName("sub")
        ch.addWidget(cs)
        cv.addLayout(ch)
        self.btn_run = QPushButton("▶  全部开始")
        self.btn_run.setToolTip(
            "一键全部开始：挨个启动已添加的模拟器实例 → 连接 → 开始任务（没连上的跳过）")
        self.btn_run.setObjectName("primary")
        self.btn_run.setCursor(Qt.PointingHandCursor)
        self.btn_run.clicked.connect(self._start_all_auto)
        cv.addWidget(self.btn_run)
        brow = QHBoxLayout()
        brow.setSpacing(8)
        self.btn_pause = QPushButton("Ⅱ  暂停")
        self.btn_pause.clicked.connect(self._pause_selected)
        self.btn_pause.setEnabled(False)
        brow.addWidget(self.btn_pause, 1)
        self.btn_stop = QPushButton("■  全部停止")
        self.btn_stop.clicked.connect(lambda: self._stop_all())
        brow.addWidget(self.btn_stop, 1)
        cv.addLayout(brow)

        self.sw_ghost = ToggleSwitch()
        self.sw_ghost.setChecked(bool(settings.get("ghost_window", True)))
        self.sw_ghost.setToolTip("隐身窗口：隐藏实例窗口，画面只在面板内显示")
        self.sw_ghost.toggled.connect(self._toggle_ghost)
        self.sw_dev = ToggleSwitch()
        self.sw_dev.setChecked(bool(settings.get("dev_step_shots")))
        self.sw_dev.setToolTip("开发模式：每个动作前逐步截图，保存到「调试\\每步截图」")
        self.sw_dev.toggled.connect(self._toggle_step_shots)
        self.sw_auto = ToggleSwitch()
        try:
            self.sw_auto.setChecked(bool(updater.load_config().get("auto_check", True)))
        except Exception:
            self.sw_auto.setChecked(True)
        self.sw_auto.setToolTip("启动时自动检查更新：发现新版本会弹出更新公告")
        self.sw_auto.toggled.connect(self._toggle_auto_check)
        cr = QVBoxLayout()
        cr.setSpacing(4)
        for txt, sw in (("隐身窗口", self.sw_ghost),
                        ("开发模式", self.sw_dev),
                        ("自动检查更新", self.sw_auto)):
            sr2 = QHBoxLayout()
            sr2.setSpacing(8)
            sl2 = QLabel(txt)
            sl2.setStyleSheet("font-size:12px; color:#C6CCDE;")
            sr2.addWidget(sl2)
            sr2.addStretch(1)
            sr2.addWidget(sw)
            cr.addLayout(sr2)
        cv.addLayout(cr)

        log_card = QFrame()
        log_card.setObjectName("panel")
        lg = QVBoxLayout(log_card)
        lg.setContentsMargins(16, 10, 16, 8)
        lg.setSpacing(6)
        lh = QHBoxLayout()
        lt = QLabel("运行日志")
        lt.setObjectName("logtitle")
        lh.addWidget(lt)
        lh.addStretch(1)
        lr = QLabel("最多 400 行")
        lr.setObjectName("sub")
        lh.addWidget(lr)
        lg.addLayout(lh)
        self.detail_log = QPlainTextEdit()
        self.detail_log.setReadOnly(True)
        self.detail_log.setMaximumBlockCount(400)
        lg.addWidget(self.detail_log, 1)
        left.addWidget(log_card, 5)
        lay.addLayout(left, 1)

        # ---------------- 中列：账号 + 单项功能 ----------------
        midw = QWidget()
        midw.setFixedWidth(254)
        mid = QVBoxLayout(midw)
        mid.setContentsMargins(0, 0, 0, 0)
        mid.setSpacing(12)

        acc_card = QFrame()
        acc_card.setObjectName("panel")
        acc_card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        al = QVBoxLayout(acc_card)
        al.setContentsMargins(14, 12, 14, 12)
        al.setSpacing(8)
        ah = QHBoxLayout()
        at = QLabel("账号")
        at.setObjectName("cardtitle")
        ah.addWidget(at)
        ah.addStretch(1)
        self.lb_acc_count = QLabel("0 / 0 在线")
        self.lb_acc_count.setObjectName("sub")
        ah.addWidget(self.lb_acc_count)
        al.addLayout(ah)
        self.acc_scroll = QScrollArea()
        self.acc_scroll.setWidgetResizable(True)
        self.acc_scroll.setFrameShape(QFrame.NoFrame)
        self.acc_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.acc_scroll.viewport().setStyleSheet("background: transparent;")
        holder = QWidget()
        holder.setStyleSheet("background: transparent;")
        self.cards_lay = QVBoxLayout(holder)
        self.cards_lay.setContentsMargins(0, 2, 0, 2)
        self.cards_lay.setSpacing(6)
        self.cards_lay.addStretch(1)
        self.acc_scroll.setWidget(holder)
        al.addWidget(self.acc_scroll, 1)
        btn_add = QPushButton("＋ 添加实例")
        btn_add.setObjectName("linkbtn")
        btn_add.setCursor(Qt.PointingHandCursor)
        btn_add.clicked.connect(self._add_instance)
        al.addWidget(btn_add, 0, Qt.AlignLeft)
        mid.addWidget(acc_card, 1)

        solo_box = QFrame()
        solo_box.setObjectName("panel")
        sv = QVBoxLayout(solo_box)
        sv.setContentsMargins(14, 12, 14, 12)
        sv.setSpacing(8)
        sh = QHBoxLayout()
        st = QLabel("单项功能")
        st.setObjectName("cardtitle")
        sh.addWidget(st)
        sh.addStretch(1)
        self.lb_solo_state = QLabel("就绪")
        self.lb_solo_state.setObjectName("sub")
        sh.addWidget(self.lb_solo_state)
        sv.addLayout(sh)

        # 实例：跟随当前选中的账号（画面切到哪个实例，单项就打哪个，不用手动选）
        ir = QHBoxLayout()
        ir.setSpacing(8)
        il = QLabel("实例")
        il.setObjectName("sub")
        ir.addWidget(il)
        self.lb_solo_inst = QLabel("未选择账号")
        self.lb_solo_inst.setObjectName("chipdim")
        self.lb_solo_inst.setToolTip("跟随当前选中的账号：切换上方实时画面的实例，单项功能就作用于它")
        ir.addWidget(self.lb_solo_inst, 1)
        sv.addLayout(ir)

        fr = QHBoxLayout()
        fr.setSpacing(8)
        fl = QLabel("功能")
        fl.setObjectName("sub")
        fr.addWidget(fl)
        self.cb_solo_func = QComboBox()
        self.cb_solo_func.addItem("竞技场刷场", "arena")
        self.cb_solo_func.addItem("推图", "push")
        self.cb_solo_func.currentIndexChanged.connect(self._solo_func_changed)
        fr.addWidget(self.cb_solo_func, 1)
        sv.addLayout(fr)

        rr = QHBoxLayout()
        rr.setSpacing(8)
        lb_solo_rounds = QLabel("局数")
        lb_solo_rounds.setObjectName("sub")
        rr.addWidget(lb_solo_rounds)
        self.sp_solo_rounds = QSpinBox()
        self.sp_solo_rounds.setRange(0, 999)
        self.sp_solo_rounds.setFixedWidth(58)
        self.sp_solo_rounds.setToolTip("0 = 不限，一直打到点「停止」")
        rr.addWidget(self.sp_solo_rounds)
        lb_solo_mode = QLabel("打法")
        lb_solo_mode.setObjectName("sub")
        rr.addWidget(lb_solo_mode)
        self.cb_solo_mode = QComboBox()
        self.cb_solo_mode.addItem("有票就全打", "all")
        self.cb_solo_mode.addItem("只打高杯", "higher")
        rr.addWidget(self.cb_solo_mode, 1)
        sv.addLayout(rr)
        self._solo_arena_widgets = (
            lb_solo_rounds, self.sp_solo_rounds, lb_solo_mode, self.cb_solo_mode)

        sr = QHBoxLayout()
        sr.setSpacing(8)
        btn_solo_start = QPushButton("▶ 开始单项")
        btn_solo_start.setObjectName("primary")
        btn_solo_start.clicked.connect(self._start_solo_panel)
        sr.addWidget(btn_solo_start, 1)
        btn_solo_stop = QPushButton("■ 停止")
        btn_solo_stop.clicked.connect(self._stop_solo_panel)
        self.btn_solo_stop = btn_solo_stop
        sr.addWidget(btn_solo_stop)
        sv.addLayout(sr)
        mid.addWidget(solo_box, 0)
        mid.addWidget(ctrl, 0)
        lay.addWidget(midw)

        # ---------------- 右列：任务配置（拉长对齐整列）----------------
        rightw = QWidget()
        rightw.setFixedWidth(248)
        right = QVBoxLayout(rightw)
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(12)

        def _kv(key, val, color=""):
            row = QHBoxLayout()
            row.setSpacing(6)
            a = QLabel(key)
            a.setObjectName("sub")
            row.addWidget(a)
            row.addStretch(1)
            b = QLabel(val)
            b.setObjectName("kvval")
            if color:
                b.setStyleSheet("color:%s;" % color)
            row.addWidget(b)
            return row, b

        # 任务配置卡片
        task_card = QFrame()
        task_card.setObjectName("panel")
        tl = QVBoxLayout(task_card)
        tl.setContentsMargins(14, 12, 14, 12)
        tl.setSpacing(10)
        th = QHBoxLayout()
        tt = QLabel("任务配置")
        tt.setObjectName("cardtitle")
        th.addWidget(tt)
        th.addStretch(1)
        btn_edit = QPushButton("配置 ›")
        btn_edit.setObjectName("linkbtn")
        btn_edit.setCursor(Qt.PointingHandCursor)
        btn_edit.clicked.connect(self._goto_task_page)
        th.addWidget(btn_edit)
        tl.addLayout(th)
        trow = QHBoxLayout()
        trow.setSpacing(12)
        self.ring = RingWidget(76)
        trow.addWidget(self.ring)
        tcol = QVBoxLayout()
        tcol.setSpacing(5)
        r1, self.lb_stat_sel = _kv("已勾选", "0 项")
        r2, self.lb_stat_unsel = _kv("未勾选", "0 项")
        r3, self.lb_stat_interval = _kv("下次轮询", "—")
        for r in (r1, r2, r3):
            tcol.addLayout(r)
        trow.addLayout(tcol, 1)
        tl.addLayout(trow)
        self.lb_mini_overview = QLabel("今日完成 0 项")
        self.lb_mini_overview.setObjectName("chip")
        tl.addWidget(self.lb_mini_overview)
        # 每项任务的完成情况 + 倒计时（滚动小清单，与任务页同源）
        self.mini_task_scroll = QScrollArea()
        self.mini_task_scroll.setWidgetResizable(True)
        self.mini_task_scroll.setFrameShape(QFrame.NoFrame)
        self.mini_task_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.mini_task_scroll.setMinimumHeight(160)
        self.mini_task_scroll.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.mini_task_scroll.viewport().setStyleSheet("background: transparent;")
        holder2 = QWidget()
        holder2.setStyleSheet("background: transparent;")
        self.mini_task_lay = QVBoxLayout(holder2)
        self.mini_task_lay.setContentsMargins(0, 0, 0, 0)
        self.mini_task_lay.setSpacing(4)
        self.mini_task_rows = {}
        for key, label in TASK_ORDER:
            if key not in REGISTRY:
                continue
            m = QFrame()
            m.setObjectName("card")
            ml2 = QVBoxLayout(m)
            ml2.setContentsMargins(8, 5, 8, 5)
            ml2.setSpacing(1)
            h2 = QHBoxLayout()
            h2.setSpacing(4)
            n2 = QLabel(label)
            n2.setStyleSheet("font-size:11.5px; color:#E8EAF2;")
            h2.addWidget(n2, 1)
            s2 = QLabel("—")
            s2.setObjectName("cd")
            h2.addWidget(s2)
            ml2.addLayout(h2)
            d2 = QLabel("")
            d2.setObjectName("detail")
            d2.setMinimumWidth(0)
            ml2.addWidget(d2)
            self.mini_task_lay.addWidget(m)
            self.mini_task_rows[key] = {"frame": m, "name": n2, "state": s2, "detail": d2}
        self.mini_task_lay.addStretch(1)
        self.mini_task_scroll.setWidget(holder2)
        tl.addWidget(self.mini_task_scroll, 1)
        right.addWidget(task_card, 1)
        lay.addWidget(rightw)

        return page

    def _build_tasks_page(self):
        """方案 A · 三列 Bento 任务配置（左：任务勾选与完成情况 / 中：专属设置与今日明细 / 右：物品库）。"""
        page = QWidget()
        lay = QHBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        # ===== 左列：任务勾选两列网格 + 每项状态/明细/倒计时 =====
        left = QFrame()
        left.setObjectName("panel")
        ll = QVBoxLayout(left)
        ll.setContentsMargins(14, 14, 14, 14)
        ll.setSpacing(8)
        top = QHBoxLayout()
        lb = QLabel("任务配置")
        lb.setObjectName("h1")
        top.addWidget(lb)
        top.addStretch(1)
        btn_all = QPushButton("全选")
        btn_all.setObjectName("mini")
        btn_all.clicked.connect(lambda: self._check_all(True))
        btn_none = QPushButton("全不选")
        btn_none.setObjectName("mini")
        btn_none.clicked.connect(lambda: self._check_all(False))
        top.addWidget(btn_all)
        top.addWidget(btn_none)
        ll.addLayout(top)
        self.lb_task_owner = QLabel("当前账号：未选择")
        self.lb_task_owner.setObjectName("sub")
        ll.addWidget(self.lb_task_owner)
        self.lb_task_overview = QLabel("勾选 0 项 · 今日完成 0 项")
        self.lb_task_overview.setObjectName("chip")
        ll.addWidget(self.lb_task_overview)
        self.task_scroll = QScrollArea()
        self.task_scroll.setWidgetResizable(True)
        self.task_scroll.setFrameShape(QFrame.NoFrame)
        self.task_scroll.viewport().setStyleSheet("background: transparent;")
        holder = QWidget()
        holder.setStyleSheet("background: transparent;")
        grid = QGridLayout(holder)
        grid.setContentsMargins(0, 2, 0, 2)
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(5)
        self.task_boxes = {}
        self.task_info = {}
        self.task_rows = {}
        keys = [k for k, _ in TASK_ORDER if k in REGISTRY]
        for idx, key in enumerate(keys):
            label = dict(TASK_ORDER)[key]
            row = QFrame()
            row.setObjectName("card")
            row.setProperty("selected", False)
            row.setCursor(Qt.PointingHandCursor)
            row.mousePressEvent = (lambda event, k=key, lb=label:
                                   self._show_task_desc(k, lb) if event.button() == Qt.LeftButton else None)
            rl = QVBoxLayout(row)
            rl.setContentsMargins(9, 6, 9, 6)
            rl.setSpacing(2)
            r1 = QHBoxLayout()
            r1.setSpacing(4)
            cb = QCheckBox(label)
            cb.toggled.connect(self._tasks_changed)
            r1.addWidget(cb, 1)
            st = QLabel("")
            st.setObjectName("cd")
            st.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)
            r1.addWidget(st)
            rl.addLayout(r1)
            dt = QLabel("")
            dt.setObjectName("detail")
            dt.setMinimumWidth(0)
            dt.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            rl.addWidget(dt)
            grid.addWidget(row, idx // 2, idx % 2)
            self.task_boxes[key] = cb
            self.task_info[key] = st          # 兼容原有状态标签引用
            self.task_rows[key] = {"frame": row, "cb": cb, "state": st, "detail": dt}
        grid.setRowStretch(len(keys) // 2 + 1, 1)
        self.task_scroll.setWidget(holder)
        ll.addWidget(self.task_scroll, 1)
        hint = QLabel("勾选后立即保存 · 点击任务行查看专属设置与今日明细")
        hint.setObjectName("sub")
        ll.addWidget(hint)
        lay.addWidget(left, 4)

        # ===== 右列（上下两个可收缩窗口）：详细配置默认占 1/3，物品库占 2/3；收起后只占一行标题条 =====
        col = QVBoxLayout()
        col.setSpacing(12)

        # ---- 上：任务的详细配置（专属设置 + 今日完成明细）----
        mid = QFrame()
        mid.setObjectName("panel")
        mid.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        ml = QVBoxLayout(mid)
        ml.setContentsMargins(16, 12, 16, 12)
        ml.setSpacing(8)
        mh = QHBoxLayout()
        self.lb_task_title = QLabel("任务说明")
        self.lb_task_title.setObjectName("h1")
        mh.addWidget(self.lb_task_title)
        tag = QLabel("专属设置")
        tag.setObjectName("chip")
        mh.addWidget(tag)
        mh.addStretch(1)
        self.btn_detail_toggle = QPushButton("收起 ▾")
        self.btn_detail_toggle.setObjectName("mini")
        self.btn_detail_toggle.setCursor(Qt.PointingHandCursor)
        self.btn_detail_toggle.setToolTip("收起/展开任务详细配置")
        self.btn_detail_toggle.clicked.connect(lambda: self._toggle_task_section("detail"))
        mh.addWidget(self.btn_detail_toggle)
        ml.addLayout(mh)

        self.detail_scroll = QScrollArea()
        self.detail_scroll.setWidgetResizable(True)
        self.detail_scroll.setFrameShape(QFrame.NoFrame)
        self.detail_scroll.setMinimumHeight(40)
        self.detail_scroll.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.detail_scroll.viewport().setStyleSheet("background: transparent;")
        self.detail_body = QWidget()
        self.detail_body.setStyleSheet("background: transparent;")
        db = QVBoxLayout(self.detail_body)
        db.setContentsMargins(0, 0, 0, 0)
        db.setSpacing(6)
        self.lb_task_desc = QLabel("在左侧勾选要执行的任务。\n点击任务行查看并修改专属设置。")
        self.lb_task_desc.setWordWrap(True)
        self.lb_task_desc.setObjectName("sub")
        db.addWidget(self.lb_task_desc)
        self.lb_task_sel = QLabel("")
        self.lb_task_sel.setObjectName("sub")
        db.addWidget(self.lb_task_sel)
        self.task_form = QWidget()
        self.task_form.setStyleSheet("background: transparent;")
        self.task_form_lay = QVBoxLayout(self.task_form)
        self.task_form_lay.setContentsMargins(0, 2, 0, 0)
        self.task_form_lay.setSpacing(8)
        db.addWidget(self.task_form, 0)
        self.lb_task_saved = QLabel("")
        self.lb_task_saved.setStyleSheet("color:#6FE0A8; font-size:12px;")
        db.addWidget(self.lb_task_saved)

        # 选中任务的今日完成明细（小狗邮箱能直接看到「领了什么」）
        hist = QFrame()
        hist.setObjectName("card")
        hl = QVBoxLayout(hist)
        hl.setContentsMargins(12, 8, 12, 8)
        hl.setSpacing(4)
        hh = QHBoxLayout()
        ht = QLabel("今日完成情况")
        ht.setObjectName("cardtitle")
        hh.addWidget(ht)
        hh.addStretch(1)
        self.lb_today_count = QLabel("")
        self.lb_today_count.setObjectName("cd")
        hh.addWidget(self.lb_today_count)
        hl.addLayout(hh)
        self.lb_today_detail = QLabel("选择账号后显示每项任务的完成情况")
        self.lb_today_detail.setObjectName("sub")
        self.lb_today_detail.setWordWrap(True)
        self.lb_today_detail.setAlignment(Qt.AlignTop)
        self.lb_today_detail.setMinimumHeight(40)
        hl.addWidget(self.lb_today_detail, 0)
        db.addWidget(hist, 0)
        db.addStretch(1)
        self.detail_scroll.setWidget(self.detail_body)
        ml.addWidget(self.detail_scroll, 1)

        # ---- 下：物品库（采集/购买清单，默认占 2/3 高度，展开可看全图标）----
        lib = QFrame()
        lib.setObjectName("panel")
        lib.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        lib_lay = QVBoxLayout(lib)
        lib_lay.setContentsMargins(14, 12, 14, 12)
        lib_lay.setSpacing(6)
        lib_top = QHBoxLayout()
        lib_title = QLabel("物品库")
        lib_title.setStyleSheet("font-weight:bold; color:#F2F3F8; font-size:13px;")
        lib_top.addWidget(lib_title)
        lib_top.addStretch(1)
        btn_all = QPushButton("全选")
        btn_all.setObjectName("mini")
        btn_all.clicked.connect(lambda: self._set_all_shop(True))
        btn_none = QPushButton("清空")
        btn_none.setObjectName("mini")
        btn_none.clicked.connect(lambda: self._set_all_shop(False))
        lib_top.addWidget(btn_all)
        lib_top.addWidget(btn_none)
        self.btn_lib_toggle = QPushButton("收起 ▾")
        self.btn_lib_toggle.setObjectName("mini")
        self.btn_lib_toggle.setCursor(Qt.PointingHandCursor)
        self.btn_lib_toggle.setToolTip("收起/展开物品库")
        self.btn_lib_toggle.clicked.connect(lambda: self._toggle_task_section("lib"))
        lib_top.addWidget(self.btn_lib_toggle)
        lib_lay.addLayout(lib_top)

        self.lib_body = QWidget()
        self.lib_body.setStyleSheet("background: transparent;")
        lb2 = QVBoxLayout(self.lib_body)
        lb2.setContentsMargins(0, 0, 0, 0)
        lb2.setSpacing(6)
        lib_hint = QLabel("按商店分开勾选（没图标的物品不显示）")
        lib_hint.setObjectName("sub")
        lb2.addWidget(lib_hint)
        # ★ 2026-12-07 用户要求：金币交换所要有勾选，让玩家自己决定买不买
        self.ck_coin_buy = QCheckBox("金币交换所：全部选择后购买（花金币）")
        self.ck_coin_buy.setChecked(bool(settings.get("coin_buy", True)))
        self.ck_coin_buy.setToolTip(
            "勾上：道具页采集完切到金币页，「购买多个 → 全部选择 → 购买所选商品」\n"
            "取消：连金币页都不切过去，一点金币都不花")
        self.ck_coin_buy.toggled.connect(
            lambda on: settings.set_value("coin_buy", bool(on)))
        lb2.addWidget(self.ck_coin_buy)
        self.lib_box = QToolBox()
        self.lib_box.setMinimumHeight(150)
        self.lib_box.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.lib_box.setStyleSheet(
            "QToolBox { background: transparent; }"
            "QToolBox::tab { background: rgba(255,255,255,0.06); color: #F2F3F8;"
            " border-radius: 6px; padding: 5px 8px; font-weight: bold; }"
            "QToolBox::tab:selected { background: rgba(111,224,168,0.16);"
            " color: #6FE0A8; }")
        self.lib_box.currentChanged.connect(self._on_shop_group_changed)
        self.shop_boxes = {}
        self.shop_groups = {}
        self.shop_group_current = "parrot_item"
        self._populate_item_lib()
        lb2.addWidget(self.lib_box, 1)
        extra = QLineEdit(settings.get("extra_items", "") or "")
        extra.setPlaceholderText("追加物品（逗号分隔，可留空）")
        extra.setStyleSheet(
            "QLineEdit { color:#EAECF5; background:rgba(10,12,20,0.65);"
            "border:1px solid rgba(255,255,255,0.12); border-radius:7px; padding:4px 8px; }")
        extra.editingFinished.connect(lambda e=extra: self._save_extra_items(e.text()))
        lb2.addWidget(extra)
        lib_lay.addWidget(self.lib_body, 1)

        # 底部：单项功能紧凑入口条
        solo = QFrame()
        solo.setObjectName("card")
        sl = QHBoxLayout(solo)
        sl.setContentsMargins(12, 8, 12, 8)
        sl.setSpacing(8)
        st = QLabel("单项功能")
        st.setStyleSheet("font-weight:bold; color:#F2F3F8; font-size:13px;")
        sl.addWidget(st)
        ssub = QLabel("与日常任务互不干扰")
        ssub.setObjectName("sub")
        sl.addWidget(ssub)
        sl.addStretch(1)
        btn_back = QPushButton("返回账号管理（使用单项功能）")
        btn_back.clicked.connect(lambda: (self.btn_nav_account.setChecked(True),
                                          self.stack.setCurrentIndex(0)))
        sl.addWidget(btn_back)

        self._detail_collapsed = False
        self._lib_collapsed = False
        self.task_col = col
        self.task_detail_card = mid
        self.task_lib_card = lib
        col.addWidget(mid, 1)
        col.addWidget(lib, 2)
        col.addWidget(solo, 0)
        col.addStretch(0)
        lay.addLayout(col, 5)
        self._apply_task_section_stretch()
        return page

    def _toggle_task_section(self, which):
        """任务页右侧两个窗口的收起/展开。"""
        if which == "detail":
            self._detail_collapsed = not getattr(self, "_detail_collapsed", False)
            c = self._detail_collapsed
            self.detail_scroll.setVisible(not c)
            self.btn_detail_toggle.setText("展开 ▸" if c else "收起 ▾")
        else:
            self._lib_collapsed = not getattr(self, "_lib_collapsed", False)
            c = self._lib_collapsed
            self.lib_body.setVisible(not c)
            self.btn_lib_toggle.setText("展开 ▸" if c else "收起 ▾")
        self._apply_task_section_stretch()

    def _apply_task_section_stretch(self):
        """展开时 详细配置:物品库 = 1:2；只展开其一则占满；都收起则只剩两条标题条。"""
        if not hasattr(self, "task_col"):
            return
        dc = bool(getattr(self, "_detail_collapsed", False))
        lc = bool(getattr(self, "_lib_collapsed", False))
        col = self.task_col
        # 0=详细配置 1=物品库 2=单项入口 3=占位 stretch
        col.setStretch(0, 0 if dc else 1)
        col.setStretch(1, 0 if lc else (1 if dc else 2))
        col.setStretch(2, 0)
        col.setStretch(3, 1 if (dc and lc) else 0)
        if hasattr(self, "task_detail_card"):
            self.task_detail_card.setSizePolicy(
                QSizePolicy.Expanding,
                QSizePolicy.Maximum if dc else QSizePolicy.Expanding)
        if hasattr(self, "task_lib_card"):
            self.task_lib_card.setSizePolicy(
                QSizePolicy.Expanding,
                QSizePolicy.Maximum if lc else QSizePolicy.Expanding)
        col.invalidate()


    # ---------------- 激活页 ----------------
    def _build_license_page(self):
        """方案 A · 激活页（左：授权状态大卡 + 概览磁贴；右：卡密激活 + 激活步骤 + 授权说明）。"""
        page = QWidget()
        lay = QHBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        def _tile(cap, value_label, min_h=58):
            f = QFrame()
            f.setObjectName("card")
            f.setMinimumHeight(min_h)
            f.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            v = QVBoxLayout(f)
            v.setContentsMargins(12, 8, 12, 8)
            v.setSpacing(3)
            c = QLabel(cap)
            c.setObjectName("sub")
            v.addWidget(c)
            value_label.setStyleSheet(
                "font-size:13px; font-weight:bold; color:#EAECF5;")
            value_label.setWordWrap(True)
            v.addWidget(value_label)
            return f

        # ===== 左大卡：授权状态（主视觉 + 概览磁贴）=====
        card = QFrame()
        card.setObjectName("panel")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(22, 18, 22, 18)
        cl.setSpacing(12)
        top = QHBoxLayout()
        t = QLabel("授权状态")
        t.setObjectName("h1")
        top.addWidget(t)
        top.addStretch(1)
        sync_hint = QLabel("自动同步 · 10 分钟内复用缓存")
        sync_hint.setObjectName("sub")
        top.addWidget(sync_hint)
        cl.addLayout(top)

        hero = QFrame()
        hero.setObjectName("card")
        hero.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        hl = QVBoxLayout(hero)
        hl.setContentsMargins(20, 16, 20, 16)
        hl.setSpacing(8)
        htop = QHBoxLayout()
        htag = QLabel("当前授权")
        htag.setObjectName("chipdim")
        htop.addWidget(htag)
        htop.addStretch(1)
        self.lb_lic_mode_tag = QLabel("PC 版 · 一机一码")
        self.lb_lic_mode_tag.setObjectName("sub")
        htop.addWidget(self.lb_lic_mode_tag)
        hl.addLayout(htop)
        self.lb_lic_state = QLabel("正在连接服务器…")
        self.lb_lic_state.setStyleSheet(
            "font-size:38px; font-weight:bold; color:#6FE0A8;")
        hl.addWidget(self.lb_lic_state)
        self.lb_lic_left = QLabel("")
        self.lb_lic_left.setStyleSheet("font-size:15px; color:#D7DAE6;")
        hl.addWidget(self.lb_lic_left)
        self.lic_bar = QProgressBar()
        self.lic_bar.setRange(0, 100)
        self.lic_bar.setValue(8)
        self.lic_bar.setFixedHeight(8)
        self.lic_bar.setTextVisible(False)
        self.lic_bar.setStyleSheet(
            "QProgressBar { background:rgba(255,255,255,0.08); border-radius:4px; }"
            "QProgressBar::chunk { border-radius:4px;"
            " background: qlineargradient(x1:0,y1:0,x2:1,y2:0,"
            " stop:0 #5B8CFF, stop:0.6 #5FE3AE, stop:1 #6FE0A8); }")
        hl.addWidget(self.lic_bar)
        self.lb_lic_used = QLabel("")
        self.lb_lic_used.setObjectName("sub")
        hl.addWidget(self.lb_lic_used)
        cl.addWidget(hero, 0)

        self.lb_lic_mode = QLabel("PC 版试用 1 年")
        self.lb_lic_end = QLabel("—")
        self.lb_lic_dev = QLabel("—")
        self.lb_lic_dev.setTextInteractionFlags(Qt.TextSelectableByMouse)
        grid = QGridLayout()
        grid.setSpacing(10)
        grid.addWidget(_tile("授权模式", self.lb_lic_mode), 0, 0)
        grid.addWidget(_tile("到期时间", self.lb_lic_end), 0, 1)
        grid.addWidget(_tile("设备码（一机一码）", self.lb_lic_dev), 1, 0, 1, 2)
        cl.addLayout(grid)

        # 试用版包含功能（随页面高度自适应铺开，避免大片空白）
        rights = QFrame()
        rights.setObjectName("card")
        rights.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        rl = QVBoxLayout(rights)
        rl.setContentsMargins(16, 12, 16, 12)
        rl.setSpacing(8)
        rh = QHBoxLayout()
        rt = QLabel("试用版包含")
        rt.setStyleSheet("font-weight:bold; color:#F2F3F8; font-size:13px;")
        rh.addWidget(rt)
        rh.addStretch(1)
        rsub = QLabel("全部 PC 功能")
        rsub.setObjectName("sub")
        rh.addWidget(rsub)
        rl.addLayout(rh)
        rg = QGridLayout()
        rg.setHorizontalSpacing(12)
        rg.setVerticalSpacing(8)
        feats = ("全部日常任务自动挂机", "多开实例统一管理", "实时画面预览与操控",
                 "自动检查更新公告", "增量热更新不丢数据", "授权状态自动同步",
                 "任务明细与轮询倒计时", "壁纸与深色主题自定义")
        for i, ft in enumerate(feats):
            fl = QLabel("✓  " + ft)
            fl.setStyleSheet("color:#C6CCDE; font-size:12.5px;")
            rg.addWidget(fl, i // 2, i % 2, Qt.AlignVCenter)
        for rr_ in range(len(feats) // 2):
            rg.setRowStretch(rr_, 1)
        rl.addLayout(rg, 1)
        cl.addWidget(rights, 1)

        row = QHBoxLayout()
        row.setSpacing(10)
        self.btn_lic_refresh = QPushButton("刷新状态")
        self.btn_lic_refresh.setObjectName("mini")
        self.btn_lic_refresh.clicked.connect(lambda: self._refresh_license_async(True))
        row.addWidget(self.btn_lic_refresh)
        tip = QLabel("状态仅保存在本机，定期自动同步")
        tip.setObjectName("sub")
        row.addStretch(1)
        row.addWidget(tip)
        cl.addLayout(row)
        lay.addWidget(card, 1)

        # ===== 右列：卡密激活 + 激活步骤 + 授权说明 =====
        right = QVBoxLayout()
        right.setSpacing(12)

        card2 = QFrame()
        card2.setObjectName("panel")
        c2 = QVBoxLayout(card2)
        c2.setContentsMargins(18, 14, 18, 14)
        c2.setSpacing(8)
        h2 = QHBoxLayout()
        t2 = QLabel("卡密激活")
        t2.setStyleSheet("font-weight:bold; color:#F2F3F8; font-size:13px;")
        h2.addWidget(t2)
        h2.addStretch(1)
        k1 = QLabel("一机一码")
        k1.setObjectName("chipdim")
        h2.addWidget(k1)
        c2.addLayout(h2)
        sub2 = QLabel("输入卡密后点击激活，时长由服务器验证")
        sub2.setObjectName("sub")
        c2.addWidget(sub2)
        self.ed_lic_code = QLineEdit()
        self.ed_lic_code.setPlaceholderText("请输入卡密（如 X3-XXXX-XXXX-XXXX）")
        self.ed_lic_code.setStyleSheet(
            "QLineEdit { color:#EAECF5; background:rgba(10,12,20,0.65);"
            "border:1px solid rgba(255,255,255,0.12); border-radius:7px; padding:6px 10px; }")
        self.ed_lic_code.returnPressed.connect(self._activate_license)
        c2.addWidget(self.ed_lic_code)
        self.btn_lic_activate = QPushButton("激活")
        self.btn_lic_activate.setObjectName("primary")
        self.btn_lic_activate.clicked.connect(self._activate_license)
        c2.addWidget(self.btn_lic_activate)
        self.lb_lic_msg = QLabel("")
        self.lb_lic_msg.setWordWrap(True)
        self.lb_lic_msg.setMinimumHeight(18)
        self.lb_lic_msg.setStyleSheet("font-size:13px; color:#D7DAE6;")
        c2.addWidget(self.lb_lic_msg)
        note = QLabel("激活码一机一码：在新设备激活后，旧设备上的同一卡密会自动失效。")
        note.setObjectName("sub")
        note.setWordWrap(True)
        c2.addWidget(note)
        right.addWidget(card2, 0)

        steps = QFrame()
        steps.setObjectName("panel")
        steps.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        sl = QVBoxLayout(steps)
        sl.setContentsMargins(18, 14, 18, 14)
        sl.setSpacing(8)
        sht = QHBoxLayout()
        t_s = QLabel("激活步骤")
        t_s.setStyleSheet("font-weight:bold; color:#F2F3F8; font-size:13px;")
        sht.addWidget(t_s)
        sht.addStretch(1)
        ssub = QLabel("三步完成")
        ssub.setObjectName("sub")
        sht.addWidget(ssub)
        sl.addLayout(sht)
        for num, title, desc in (
                ("1", "获取卡密", "购买后获得一机一码卡密（X3-XXXX-XXXX-XXXX）"),
                ("2", "输入并激活", "粘贴到上方输入框，点击「激活」等待服务器验证"),
                ("3", "查看有效期", "左侧授权状态自动同步，无需重启，10 分钟内复用缓存")):
            sf = QFrame()
            sf.setObjectName("card")
            sf.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            shl = QHBoxLayout(sf)
            shl.setContentsMargins(12, 8, 12, 8)
            shl.setSpacing(10)
            badge = QLabel(num)
            badge.setFixedSize(24, 24)
            badge.setAlignment(Qt.AlignCenter)
            badge.setStyleSheet(
                "background:rgba(122,107,255,0.22); color:#CFC8FF;"
                "border-radius:12px; font-weight:bold; font-size:12px;")
            shl.addWidget(badge, 0, Qt.AlignTop)
            scol = QVBoxLayout()
            scol.setSpacing(2)
            stl = QLabel(title)
            stl.setStyleSheet("font-size:12.5px; font-weight:bold; color:#EAECF5;")
            scol.addWidget(stl)
            sdl = QLabel(desc)
            sdl.setObjectName("sub")
            sdl.setWordWrap(True)
            scol.addWidget(sdl)
            shl.addLayout(scol, 1)
            sl.addWidget(sf, 1)
        sl.addStretch(0)
        right.addWidget(steps, 1)

        info = QFrame()
        info.setObjectName("panel")
        il = QVBoxLayout(info)
        il.setContentsMargins(18, 14, 18, 14)
        il.setSpacing(8)
        t3 = QLabel("授权说明")
        t3.setStyleSheet("font-weight:bold; color:#F2F3F8; font-size:13px;")
        il.addWidget(t3)
        ig = QGridLayout()
        ig.setSpacing(8)
        for i, (k, v, col) in enumerate((
                ("PC 版试用", "1 年", "#EAECF5"),
                ("到期后", "输入卡密激活", "#EAECF5"),
                ("时长验证", "全部由服务器验证", "#EAECF5"),
                ("异常提示", "到「激活」页刷新同步", "#F2B45C"))):
            tf = QFrame()
            tf.setObjectName("card")
            tl2 = QVBoxLayout(tf)
            tl2.setContentsMargins(12, 7, 12, 7)
            tl2.setSpacing(2)
            kl = QLabel(k)
            kl.setObjectName("sub")
            vl = QLabel(v)
            vl.setStyleSheet("color:%s; font-size:12.5px; font-weight:bold;" % col)
            tl2.addWidget(kl)
            tl2.addWidget(vl)
            ig.addWidget(tf, i // 2, i % 2)
        il.addLayout(ig)
        right.addWidget(info, 0)
        lay.addLayout(right, 1)

        try:
            self.lb_lic_dev.setText(license.device_code())
        except Exception:
            pass
        return page

    def _goto_license_page(self):
        self.stack.setCurrentIndex(3)
        self._refresh_license_async(False)

    def _refresh_license_async(self, force=False):
        if getattr(self, "_lic_busy", False):
            return
        self._lic_busy = True
        self.btn_lic_refresh.setEnabled(False)
        self.lb_lic_state.setText("正在连接服务器…")
        self.lb_lic_state.setStyleSheet(
            "font-size:20px; font-weight:bold; color:#EAECF5;")

        def work():
            try:
                st = license.status(force=bool(force))
            except Exception as e:
                st = license.local_state()
                st["mode"] = "error"
                st["msg"] = "查询异常：%s" % e
            self.license_sig.emit({"action": "status", "status": st})

        threading.Thread(target=work, daemon=True).start()

    def _activate_license(self):
        if getattr(self, "_lic_busy", False):
            return
        code = self.ed_lic_code.text().strip()
        if not code:
            self.lb_lic_msg.setStyleSheet("font-size:13px; color:#FF8A80;")
            self.lb_lic_msg.setText("请输入卡密")
            return
        self._lic_busy = True
        self.btn_lic_activate.setEnabled(False)
        self.lb_lic_msg.setStyleSheet("font-size:13px; color:#D7DAE6;")
        self.lb_lic_msg.setText("正在验证…")

        def work():
            res = license.activate(code)
            st = None
            if res.get("ok"):
                try:
                    st = license.status(force=True)
                except Exception:
                    st = None
            self.license_sig.emit({"action": "activate", "res": res, "status": st})

        threading.Thread(target=work, daemon=True).start()

    def _on_license_result(self, payload):
        action = payload.get("action")
        if action == "activate":
            res = payload.get("res") or {}
            self.btn_lic_activate.setEnabled(True)
            if res.get("ok"):
                self.lb_lic_msg.setStyleSheet("font-size:13px; color:#6FE0A8;")
                self.lb_lic_msg.setText(
                    "激活成功，有效期至 %s" % _fmt_ms(res.get("end") or 0))
                self.ed_lic_code.clear()
            else:
                self.lb_lic_msg.setStyleSheet("font-size:13px; color:#FF8A80;")
                self.lb_lic_msg.setText(str(res.get("msg") or "激活失败"))
            if payload.get("status"):
                self._render_license(payload["status"])
        else:
            self._render_license(payload.get("status") or {})
        self.btn_lic_refresh.setEnabled(True)
        self._lic_busy = False

    def _render_license(self, st):
        mode = str(st.get("mode") or "unknown")
        left = int(st.get("left_ms") or 0)
        texts = {"trial": "试用中", "active": "已激活",
                 "expired": "试用已到期", "error": "授权异常",
                 "unknown": "未同步"}
        colors = {"trial": "#6FE0A8", "active": "#6FE0A8",
                  "expired": "#FF8A80", "error": "#FFB74D",
                  "unknown": "#EAECF5"}
        self.lb_lic_state.setText(texts.get(mode, "未知"))
        if hasattr(self, "lb_sys_lic"):
            lic_txt = {"trial": "试用中", "active": "已激活", "expired": "已到期",
                       "error": "异常", "unknown": "未同步"}.get(mode, "未知")
            lic_col = "#5FE3AE" if mode in ("trial", "active") else (
                "#FF96A6" if mode == "expired" else "#F2B45C")
            self.lb_sys_lic.setText(lic_txt)
            self.lb_sys_lic.setStyleSheet("color:%s;" % lic_col)
        self.lb_lic_state.setStyleSheet(
            "font-size:20px; font-weight:bold; color:%s;"
            % colors.get(mode, "#EAECF5"))
        if left > 0:
            self.lb_lic_left.setText("剩余 " + _fmt_left(left))
        elif mode == "expired":
            self.lb_lic_left.setText("已到期，请输入卡密激活")
        else:
            self.lb_lic_left.setText("")
        end = int(st.get("end") or 0)
        self.lb_lic_end.setText(_fmt_ms(end) if end else "—")
        if st.get("dev"):
            self.lb_lic_dev.setText(str(st["dev"]))
        msg = str(st.get("msg") or "")
        if msg and mode in ("expired", "error", "unknown"):
            self.lb_lic_msg.setStyleSheet("font-size:13px; color:#FFB74D;")
            self.lb_lic_msg.setText(msg)
        if hasattr(self, "lic_bar"):
            total = 365 * 86400 * 1000
            used = (max(0, min(100, int(round((1 - left / float(total)) * 100))))
                    if left > 0 else 100)
            self.lic_bar.setValue(used)
            self.lb_lic_used.setText("有效期已使用的 %d%%" % used if mode == "trial" else "")

    def _license_gate(self):
        st = license.local_state()
        if st.get("ok", True):
            return True
        QMessageBox.warning(self, "授权已过期",
                            "试用已到期或授权异常，请到「激活」页面输入卡密激活。")
        try:
            self.btn_nav_lic.setChecked(True)
            self.stack.setCurrentIndex(3)
            self._refresh_license_async(True)
        except Exception:
            pass
        return False

    def _build_settings_page(self):
        """方案 A · 三列 Bento 辅助设置（面板壁纸 / 运行选项 / adb 路径与关于）。"""
        page = QWidget()
        lay = QHBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        # ===== 左列：面板壁纸（实时预览）=====
        left = QFrame()
        left.setObjectName("panel")
        ll = QVBoxLayout(left)
        ll.setContentsMargins(16, 14, 16, 14)
        ll.setSpacing(10)
        wh = QHBoxLayout()
        lb = QLabel("面板壁纸")
        lb.setObjectName("h1")
        wh.addWidget(lb)
        wh.addStretch(1)
        wp_tag = QLabel("实时预览")
        wp_tag.setObjectName("sub")
        wh.addWidget(wp_tag)
        ll.addLayout(wh)
        self.wp_preview = QLabel()
        self.wp_preview.setObjectName("preview")
        self.wp_preview.setAlignment(Qt.AlignCenter)
        self.wp_preview.setMinimumHeight(220)
        self.wp_preview.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        ll.addWidget(self.wp_preview, 1)
        swatches = QHBoxLayout()
        for col in ("#7A6BFF", "#4FD0E8", "#F2B45C"):
            sw = QLabel()
            sw.setFixedSize(20, 20)
            sw.setStyleSheet("background:%s; border-radius:6px;" % col)
            swatches.addWidget(sw)
        swatches.addStretch(1)
        ll.addLayout(swatches)
        row = QHBoxLayout()
        btn_choose = QPushButton("选择壁纸…")
        btn_choose.setObjectName("mini")
        btn_choose.clicked.connect(self._choose_wallpaper_quick)
        btn_reset = QPushButton("恢复默认壁纸")
        btn_reset.setObjectName("mini")
        btn_reset.clicked.connect(self._reset_wallpaper_quick)
        self.lb_wp_name = QLabel("默认壁纸" if _wallpaper_label() == "默认"
                                 else os.path.basename(_wallpaper_path()))
        self.lb_wp_name.setObjectName("sub")
        row.addWidget(btn_choose)
        row.addWidget(btn_reset)
        row.addStretch(1)
        row.addWidget(self.lb_wp_name)
        ll.addLayout(row)
        lay.addWidget(left, 3)

        # ===== 中列：运行选项（全局生效）=====
        mid = QFrame()
        mid.setObjectName("panel")
        ml = QVBoxLayout(mid)
        ml.setContentsMargins(16, 14, 16, 14)
        ml.setSpacing(10)
        mh = QHBoxLayout()
        mt = QLabel("运行选项")
        mt.setObjectName("h1")
        mh.addWidget(mt)
        mh.addStretch(1)
        mtag = QLabel("全局生效")
        mtag.setObjectName("sub")
        mh.addWidget(mtag)
        ml.addLayout(mh)

        def _opt(title, desc, widget):
            box = QVBoxLayout()
            box.setSpacing(3)
            h = QHBoxLayout()
            tl = QLabel(title)
            tl.setStyleSheet("color:#EAECF5; font-size:12px;")
            h.addWidget(tl)
            h.addStretch(1)
            h.addWidget(widget)
            box.addLayout(h)
            dl = QLabel(desc)
            dl.setObjectName("sub")
            dl.setWordWrap(True)
            box.addWidget(dl)
            return box

        self.cb_dev_mode = ToggleSwitch()
        self.cb_dev_mode.setChecked(bool(settings.get("dev_mode")))
        self.cb_dev_mode.toggled.connect(self._toggle_dev_mode)
        ml.addLayout(_opt("开发者模式", "解锁单测任务入口与每步截图开关", self.cb_dev_mode))
        self.cb_step_shots = ToggleSwitch()
        self.cb_step_shots.setChecked(bool(settings.get("dev_step_shots")))
        self.cb_step_shots.toggled.connect(self._toggle_step_shots)
        ml.addLayout(_opt("每步截图", "调试用，保存到「调试\\每步截图」，保留最近 3 天", self.cb_step_shots))
        lay.addWidget(mid, 0)

        # ===== 右列：adb 路径 + 关于 =====
        right = QVBoxLayout()
        right.setSpacing(12)
        adb_card = QFrame()
        adb_card.setObjectName("panel")
        al = QVBoxLayout(adb_card)
        al.setContentsMargins(16, 14, 16, 14)
        al.setSpacing(8)
        ah = QHBoxLayout()
        at = QLabel("adb 路径")
        at.setObjectName("h1")
        ah.addWidget(at)
        ah.addStretch(1)
        ah.addWidget(QLabel("adb.exe"))
        al.addLayout(ah)
        self.ed_adb = QLineEdit(self.cfg.get("adb_path", ""))
        self.ed_adb.setStyleSheet(
            "QLineEdit { color:#EAECF5; background:rgba(10,12,20,0.65);"
            "border:1px solid rgba(255,255,255,0.12); border-radius:7px; padding:4px 8px; }")
        btn_browse = QPushButton("浏览…")
        btn_browse.setObjectName("mini")
        btn_browse.clicked.connect(self._browse_adb_quick)
        btn_save = QPushButton("保存")
        btn_save.setObjectName("mini")
        btn_save.clicked.connect(self._save_settings_page)
        ar = QHBoxLayout()
        ar.addWidget(self.ed_adb, 1)
        ar.addWidget(btn_browse)
        ar.addWidget(btn_save)
        al.addLayout(ar)
        adb_note = QLabel("各任务参数（采购间隔、通行证、悬赏预算等）在「任务配置」页调整。")
        adb_note.setObjectName("sub")
        adb_note.setWordWrap(True)
        al.addWidget(adb_note)
        right.addWidget(adb_card, 0)

        about = QFrame()
        about.setObjectName("panel")
        bl = QVBoxLayout(about)
        bl.setContentsMargins(16, 14, 16, 14)
        bl.setSpacing(6)
        bh = QHBoxLayout()
        bt = QLabel("关于")
        bt.setStyleSheet("font-weight:bold; color:#F2F3F8; font-size:13px;")
        bh.addWidget(bt)
        bh.addStretch(1)
        bh.addWidget(QLabel("v%s" % APP_VERSION))
        bl.addLayout(bh)
        for k, v in (("程序", "小鸡辅助 · 冲呀！饼干人：王国"),
                     ("自动更新", "已开启")):
            r = QHBoxLayout()
            kl = QLabel(k)
            kl.setObjectName("sub")
            vl = QLabel(v)
            vl.setStyleSheet("color:#6FE0A8;" if k == "自动更新" else "color:#EAECF5;")
            r.addWidget(kl)
            r.addStretch(1)
            r.addWidget(vl)
            bl.addLayout(r)
        right.addWidget(about, 0)
        right.addStretch(1)
        lay.addLayout(right, 2)
        self._refresh_wp_preview()
        return page

    def _browse_adb_quick(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择 adb.exe", self.ed_adb.text(), "adb.exe (adb.exe);;所有文件 (*.*)")
        if path:
            self.ed_adb.setText(path)

    @staticmethod
    def _form_row(label, widget):
        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(0, 0, 0, 0)
        lb = QLabel(label)
        lb.setObjectName("sub")
        h.addWidget(lb, 1)
        h.addWidget(widget)
        return box

    def _build_tray(self):
        self.tray = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(make_icon(), self)
        self.tray.setToolTip(APP_NAME)
        menu = QMenu()
        act_show = QAction("显示面板", self)
        act_show.triggered.connect(self._show_from_tray)
        menu.addAction(act_show)
        act_start = QAction("全部开始", self)
        act_start.triggered.connect(self._start_all)
        menu.addAction(act_start)
        act_stop = QAction("全部停止", self)
        act_stop.triggered.connect(lambda: self._stop_all())
        menu.addAction(act_stop)
        menu.addSeparator()
        act_quit = QAction("退出", self)
        act_quit.triggered.connect(self._quit)
        menu.addAction(act_quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda reason: self._show_from_tray()
            if reason == QSystemTrayIcon.Trigger else None)
        self.tray.show()

    # ---------------- 实例管理 ----------------
    def _runner_for(self, inst):
        rid = inst.setdefault("id", uuid.uuid4().hex[:8])
        if rid not in self.runners:
            runner = InstanceRunner(inst, self.cfg, REGISTRY)
            runner.dev.step_shots = bool(settings.get("dev_step_shots"))
            self.runners[rid] = runner
        return self.runners[rid]

    def add_card(self, inst):
        inst.setdefault("id", uuid.uuid4().hex[:8])
        card = AccountCard(inst)
        card.clicked.connect(self._select_card)
        self.cards.append(card)
        self.cards_lay.insertWidget(self.cards_lay.count() - 1, card)

    def _select_card(self, card):
        if card is None:
            return
        self._selected = card
        # 设置页/物品库/任务专属配置都跟着当前账号走
        settings.set_scope(str(card.inst.get("serial") or ""))
        self.btn_nav_task.setVisible(True)
        self.btn_nav_set.setVisible(True)
        self.lb_side_note.setText("已选择账号\n可配置任务")
        for c in self.cards:
            c.set_selected(c is card)
        inst = card.inst
        self._runner_for(inst)
        self.lb_detail_title.setText(inst.get("name", "实例"))
        self.lb_detail_sub.setText("ADB " + inst.get("serial", ""))
        self.lb_task_owner.setText("当前账号：" + inst.get("name", "实例"))
        self.preview.setText("画面加载中…")
        self._preview_serial = inst.get("serial")
        # 隐身开关处于「显示」状态时，跟着切换成当前选中实例的窗口
        if not bool(settings.get("ghost_window", True)):
            self._show_only_selected()
        self._sync_task_checks(inst)
        self._update_counts()
        self._refresh_solo_insts()
        self.lb_stat_interval.setText(
            "%d 分钟" % TASK_INTERVAL_MIN.get(self._form_task_key, DEFAULT_INTERVAL_MIN))
        if self.stack.currentIndex() == 1:
            try:
                self._populate_item_lib()   # 物品库勾选也按账号刷新
            except Exception:
                pass
        first = self._form_task_key or next(iter(self.task_boxes), "")
        if first:
            self._show_task_desc(first, self.task_boxes[first].text())

    def _sync_task_checks(self, inst):
        enabled = set(inst.get("tasks") or [])
        for key, cb in self.task_boxes.items():
            cb.blockSignals(True)
            cb.setChecked(key in enabled)
            cb.blockSignals(False)

    def _tasks_changed(self):
        if not self._selected:
            return
        inst = self._selected.inst
        inst["tasks"] = [k for k, cb in self.task_boxes.items() if cb.isChecked()]
        self._update_counts()
        self._save()

    def _goto_task_page(self):
        self.stack.setCurrentIndex(1)
        try:
            self._populate_item_lib()
        except Exception:
            pass

    def _load_shop_picks(self):
        """按商店分组的勾选（settings.shop_picks）；旧版单一列表自动迁移。"""
        picks = settings.get("shop_picks")
        if isinstance(picks, dict):
            return {k: list(picks.get(k) or []) for k, _ in SHOP_GROUPS}
        legacy = list(settings.get("shop_items") or [])
        data = {k: [] for k, _ in SHOP_GROUPS}
        # 旧版物品库把道具页和贝艺廊混在一起展示，迁移时两边都保留
        data["parrot_item"] = list(legacy)
        data["beads"] = list(legacy)
        merged = settings.load()
        merged["shop_picks"] = data
        settings.save(merged)
        return data

    def _shop_lib_entries(self, key):
        """某一商店的物品库：内置采集库 + 本机自动采集库，无图标的直接不返回。

        去重：内置库是早期 OCR 采的名字（缺「型」、有错字），本地库是新采的准确名，
        两者按归一化名合并；图标指纹相同的条目也只保留一个（准确名优先）。
        """
        def _norm(n):
            n = str(n or "").strip()
            if not n or n.lower().startswith("ico#"):
                return ""
            # 与采集端共用同一套归一化，避免「库里去重了、采集又写回变体名」
            try:
                from ..tasks.shop_collect import name_key
                return name_key(n)
            except Exception:
                return n

        def _icon_sig(p):
            m = re.search(r"_sig(ico[0-9A-Za-z]+)\.png$", os.path.basename(p or ""), re.I)
            return m.group(1).lower() if m else ""

        raw = []  # (name, icon_path, norm_key, source)  source: 本地=1 优先

        def collect(name, icon_path, source=0):
            name = str(name or "").strip()
            if not name:
                return
            raw.append((name, icon_path, _norm(name), source))

        # ① 安装包内置采集库（随版本下发）
        try:
            sp = os.path.join(paths.RES_DIR, "shop_stock_builtin.json")
            with open(sp, "r", encoding="utf-8") as f:
                stock = json.load(f)
            for it in ((stock.get("shops") or {}).get(key) or {}).get("items") or []:
                nm = str(it.get("name") or "").strip()
                if not nm:
                    continue
                icon = ""
                fn = str(it.get("icon") or "")
                if fn:
                    p = os.path.join(paths.RES_DIR, fn)
                    if os.path.exists(p):
                        icon = p
                if not icon:
                    safe = re.sub(r'[\\/:*?"<>|]', "_", nm)
                    icon = os.path.join(paths.RES_DIR, "items", safe + ".png")
                collect(nm, icon, 0)
        except Exception:
            pass

        # ② 本机自动采集库（data/shop_stock.json + data/shop_icons/），同名物品图标优先本地
        try:
            from ..tasks.shop_collect import load_stock
            local = load_stock()
            for it in ((local.get("shops") or {}).get(key) or {}).get("items") or []:
                nm = str(it.get("name") or "").strip()
                if not nm:
                    continue
                p = ""
                fn = str(it.get("icon") or "")
                if fn:
                    p = os.path.join(paths.DATA_DIR, "shop_icons", fn)
                collect(nm, p, 1)
        except Exception:
            pass

        # 按归一化名分组，组内选准确名（本地优先、非占位、更长）与本地图标
        groups = {}
        order = []
        for name, icon, nk, src in raw:
            gk = nk or name  # 占位名不归一化，用自己的名字做键
            if gk not in groups:
                groups[gk] = {"name": name, "icon": "", "src": src}
                order.append(gk)
            g = groups[gk]
            cur = g["name"]
            # 来源优先级：本地(1) 优先于内置(0)；同源再比非占位/更长
            better = src > g["src"]
            if not better and src == g["src"]:
                if not name.lower().startswith("ico#") and (
                        cur.lower().startswith("ico#") or len(name) > len(cur)):
                    better = True
            if better:
                g["name"] = name
                g["src"] = src
            if icon and os.path.exists(icon):
                g["icon"] = icon

        # 图标同指纹去重：保留名字更准确的条目（含 ico# 占位名与真实名撞指纹）
        # ★ 2026-12-15：指纹相同但名字明确不同 → 不是同一件物品。
        #   8x8 灰度指纹不含颜色，粉末只靠颜色/职业区分（闪亮奇袭 / 闪亮射击 /
        #   闪亮支援 共用 ico001018183c7c7e7e），旧版按指纹去重会把后一条整条
        #   隐藏，面板上「少了几个粉末」。现在只有归一化名相同（或一方是 ico#
        #   占位名）才当同一件去重，名字不同的各留一条。
        drop = set()
        by_sig = {}
        for gk in order:
            g = groups[gk]
            s = _icon_sig(g["icon"])
            if not s:
                continue
            cands = by_sig.setdefault(s, [])
            nk_cur = _norm(g["name"])
            same_gk = None
            for ogk in cands:
                nk_old = _norm(groups[ogk]["name"])
                if nk_cur == nk_old or not nk_cur or not nk_old:
                    same_gk = ogk
                    break
            if same_gk is None:
                cands.append(gk)
                continue
            prev = groups[same_gk]
            prev_ph = prev["name"].lower().startswith("ico#")
            cur_ph = g["name"].lower().startswith("ico#")
            # 选优：本地来源 > 非占位 > 更长
            pick_cur = g["src"] > prev["src"]
            if not pick_cur and g["src"] == prev["src"]:
                if prev_ph and not cur_ph:
                    pick_cur = True
                elif not (cur_ph and not prev_ph) and len(g["name"]) > len(prev["name"]):
                    pick_cur = True
            if pick_cur:
                cands[cands.index(same_gk)] = gk
                drop.add(same_gk)
            else:
                drop.add(gk)

        def _rank(n):
            n = str(n or "")
            # 灵魂石排最下面
            if "灵魂石" in n:
                return 100
            # 粉末：紫色（神秘）> 蓝色（闪亮）> 褐色/黄（无前缀）
            if "粉末" in n:
                if n.startswith("神秘") or n.startswith("神"):
                    return 0
                if n.startswith("闪亮") or n.startswith("閃亮"):
                    return 1
                return 2
            # 砂糖：魔力砂糖 > 其他砂糖/方糖
            if "砂糖" in n:
                return 3 if "魔力" in n else 4
            if "方糖" in n:
                return 5
            # 加速券
            if "加速券" in n or "加速卷" in n:
                return 6
            # 模具/宝箱
            if "模具" in n or "磨具" in n or "宝箱" in n:
                return 7
            return 8

        out = []
        for gk in order:
            if gk in drop:
                continue
            g = groups[gk]
            if not g["icon"]:
                continue          # ★ 没图标的物品不显示
            nm = g["name"]
            display = "物品" if nm.lower().startswith("ico#") else nm
            out.append((nm, display, g["icon"]))
        out.sort(key=lambda it: (_rank(it[0]), it[0]))
        return out

    def _populate_item_lib(self):
        box = getattr(self, "lib_box", None)
        if box is None:
            return
        box.blockSignals(True)
        while box.count():
            w = box.widget(0)
            box.removeItem(0)
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        picks = self._load_shop_picks()
        self.shop_boxes = {}
        self.shop_groups = {}
        for key, title in SHOP_GROUPS:
            page = QWidget()
            page.setStyleSheet("background: transparent;")
            pv = QVBoxLayout(page)
            pv.setContentsMargins(0, 2, 0, 2)
            pv.setSpacing(2)
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(4)
            row.addStretch(1)
            b_all = QPushButton("全选")
            b_all.setObjectName("mini")
            b_all.clicked.connect(lambda _=False, k=key: self._set_group_shop(k, True))
            b_none = QPushButton("清空")
            b_none.setObjectName("mini")
            b_none.clicked.connect(lambda _=False, k=key: self._set_group_shop(k, False))
            row.addWidget(b_all)
            row.addWidget(b_none)
            pv.addLayout(row)

            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.NoFrame)
            scroll.viewport().setStyleSheet("background: transparent;")
            host = QWidget()
            host.setStyleSheet("background: transparent;")
            grid = QGridLayout(host)
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setHorizontalSpacing(8)
            grid.setVerticalSpacing(8)
            items = self._shop_lib_entries(key)
            chosen = set(picks.get(key) or [])
            self.shop_boxes[key] = {}
            for i, (name, display, icon_path) in enumerate(items):
                card = ItemCard(name, icon_path, name in chosen, display)
                card.toggled.connect(self._save_shop_items)
                grid.addWidget(card, i // 6, i % 6)
                self.shop_boxes[key][name] = card
            grid.setColumnStretch(6, 1)
            if not items:
                empty = QLabel("暂无带图标的物品（先进贸易任务自动采集）")
                empty.setObjectName("sub")
                grid.addWidget(empty, 0, 0)
            scroll.setWidget(host)
            pv.addWidget(scroll, 1)
            box.addItem(page, title)
            self.shop_groups[key] = {"title": title}
        box.blockSignals(False)
        # 金币交换所开关跟着账号走（切号后 _populate_item_lib 会重跑）
        ck = getattr(self, "ck_coin_buy", None)
        if ck is not None:
            ck.blockSignals(True)
            ck.setChecked(bool(settings.get("coin_buy", True)))
            ck.blockSignals(False)
        idx = 0
        for i, (k, _) in enumerate(SHOP_GROUPS):
            if k == self.shop_group_current:
                idx = i
                break
        box.setCurrentIndex(idx)
        self._update_group_titles()

    def _on_shop_group_changed(self, idx):
        if 0 <= idx < len(SHOP_GROUPS):
            self.shop_group_current = SHOP_GROUPS[idx][0]

    def _update_group_titles(self):
        box = getattr(self, "lib_box", None)
        if box is None:
            return
        for idx, (key, title) in enumerate(SHOP_GROUPS):
            n = sum(1 for c in (self.shop_boxes.get(key) or {}).values()
                    if c.isChecked())
            box.setItemText(idx, "%s（已选 %d）" % (title, n))

    def _save_shop_items(self):
        # 保留没显示出来的旧勾选（例如暂时缺图标的物品），避免一次重建就丢
        old = self._load_shop_picks()
        picks = {}
        all_names = []
        for key, _ in SHOP_GROUPS:
            shown = set((self.shop_boxes.get(key) or {}).keys())
            kept = [n for n in (old.get(key) or []) if n not in shown]
            names = [n for n, c in (self.shop_boxes.get(key) or {}).items()
                     if c.isChecked()]
            picks[key] = list(dict.fromkeys(kept + names))
            all_names.extend(picks[key])
        merged = settings.load()
        merged["shop_picks"] = picks
        merged["shop_items"] = all_names
        settings.save(merged)
        self._update_group_titles()

    def _set_group_shop(self, key, on):
        for card in (self.shop_boxes.get(key) or {}).values():
            card._checked = bool(on)
            card._apply()
        self._save_shop_items()

    def _set_all_shop(self, on):
        for key, _ in SHOP_GROUPS:
            for card in (self.shop_boxes.get(key) or {}).values():
                card._checked = bool(on)
                card._apply()
        self._save_shop_items()

    def _save_extra_items(self, text):
        merged = settings.load()
        merged["extra_items"] = text.strip()
        settings.save(merged)

    def _check_all(self, on):
        for cb in self.task_boxes.values():
            cb.blockSignals(True)
            cb.setChecked(on)
            cb.blockSignals(False)
        self._tasks_changed()

    # ---------- 任务详情 / 专属配置 ----------
    @staticmethod
    def _clear_layout(lay):
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.deleteLater()
                continue
            sub = item.layout()
            if sub is not None:
                while sub.count():
                    it2 = sub.takeAt(0)
                    w2 = it2.widget()
                    if w2 is not None:
                        w2.hide()
                        w2.deleteLater()

    def _default_interval(self, key):
        return int(TASK_INTERVAL_MIN.get(key, DEFAULT_INTERVAL_MIN))

    def _task_interval(self, key):
        try:
            v = int((settings.get("task_intervals") or {}).get(key) or 0)
            if v > 0:
                return v
        except Exception:
            pass
        return self._default_interval(key)

    def _save_task_interval(self, key, value):
        merged = settings.load()
        d = merged.get("task_intervals")
        if not isinstance(d, dict):
            d = {}
        d[key] = int(value)
        merged["task_intervals"] = d
        settings.save(merged)
        # 轮询间隔按账号隔离：只更新当前账号的 runner
        if self._selected:
            runner = self.runners.get(self._selected.inst.get("id"))
            if runner is not None:
                runner.task_intervals = dict(d)
        self.lb_task_saved.setText("轮询间隔已保存 ✓")

    def _save_setting(self, key, value):
        merged = settings.load()
        merged[key] = value
        settings.save(merged)
        self.lb_task_saved.setText("已保存 ✓")
        self._refresh_task_sel(self._form_task_key)

    def _refresh_task_sel(self, key=None):
        if not self._selected:
            return
        sel = len(self._selected.inst.get("tasks") or [])
        state = ""
        if key:
            cb = self.task_boxes.get(key)
            state = " · 该任务" + ("已勾选" if cb and cb.isChecked() else "未勾选")
        self.lb_task_sel.setText("当前账号已选 %d / %d 项%s"
                                 % (sel, len(DAILY_KEYS), state))

    @staticmethod
    def _form_combo(items, current_value):
        cb = QComboBox()
        for label, data in items:
            cb.addItem(label, data)
        idx = 0
        for i in range(cb.count()):
            if cb.itemData(i) == current_value:
                idx = i
                break
        cb.setCurrentIndex(idx)
        return cb

    def _add_form_row(self, text, widget, hint=""):
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 2, 0, 2)
        v.setSpacing(2)
        row = QHBoxLayout()
        lb = QLabel(text)
        lb.setObjectName("sub")
        row.addWidget(lb, 1)
        row.addWidget(widget)
        v.addLayout(row)
        if hint:
            h = QLabel(hint)
            h.setStyleSheet("font-size:11px; color:#8A91A8;")
            v.addWidget(h)
        (self._form_target or self.task_form_lay).addWidget(box)

    def _show_task_desc(self, key, label):
        self._form_task_key = key
        self.lb_task_title.setText(label)
        self.lb_task_desc.setText(TASK_DESC.get(key, "该任务暂无说明。"))
        self.lb_task_saved.setText("")
        self._clear_layout(self.task_form_lay)
        box = QFrame()
        box.setObjectName("settingsbox")
        box_lay = QVBoxLayout(box)
        box_lay.setContentsMargins(18, 12, 18, 14)
        box_lay.setSpacing(10)
        self._form_target = box_lay
        cur = settings.load()
        if key != "plaza" and key not in AUTO_CD_TASKS:
            default_min = int(TASK_INTERVAL_MIN.get(key, DEFAULT_INTERVAL_MIN))
            sp = QSpinBox()
            sp.setRange(5, 1440)
            sp.setSingleStep(5)
            sp.setSuffix(" 分钟")
            sp.setValue(self._task_interval(key))
            sp.valueChanged.connect(lambda v, k=key: self._save_task_interval(k, v))
            self._add_form_row("轮询间隔", sp,
                               "默认 %d 分钟；到点才跑这一项，没到点静默跳过" % default_min)
        elif key in AUTO_CD_TASKS:
            lb = QLabel("该任务会自动识别游戏内刷新时间，到点才跑，无需手动配置轮询间隔")
            lb.setStyleSheet("font-size:11px; color:#8A91A8;")
            lb.setWordWrap(True)
            self._form_target.addWidget(lb)
        if key == "wish":
            sp = Stepper(int(cur.get("keep_stock", 50)), 0, 9999)
            sp.changed.connect(lambda v: self._save_setting("keep_stock", v))
            self._add_form_row("库存阈值", sp, "持有量低于该值的委托会被刷新掉")
            cb = QCheckBox("领完每日奖励后不再提交委托")
            cb.setChecked(bool(cur.get("wish_stop_done", True)))
            cb.toggled.connect(lambda v: self._save_setting("wish_stop_done", v))
            self._form_target.addWidget(cb)
        elif key == "daily_checkin":
            cb = self._form_combo([("水晶", 1), ("彩虹方块", 2), ("金面团（默认）", 3)],
                                  int(cur.get("pass_choice", 3)))
            cb.currentIndexChanged.connect(
                lambda i, c=cb: self._save_setting("pass_choice", c.currentData()))
            self._add_form_row("每日签到选择", cb, "进入王国通行证时自动选择该奖励")
        elif key == "bounty":
            from ..tasks.bounty import LEVELS
            items = [("第%d关 · %s（奖励：%s）" % (i + 1, lv["boss"], lv["reward"]), i + 1)
                     for i, lv in enumerate(LEVELS)]
            cb = self._form_combo(items, int(cur.get("bounty_level", 1)))
            cb.setMinimumWidth(300)
            cb.currentIndexChanged.connect(
                lambda i, c=cb: self._save_setting("bounty_level", c.currentData()))
            self._add_form_row("刷第几关", cb, "每关的 BOSS 与奖励都在下拉列表里")
            # ★ 2026-12-28：钻石买票改为统一子功能勾选，下方「子功能」区管理
            # ★ 2026-12-23：单轮悬赏预算，避免一场接一场把后面任务全挤掉（0 = 不限）
            sp_f = QSpinBox()
            sp_f.setRange(0, 999)
            sp_f.setSuffix(" 场")
            sp_f.setValue(int(cur.get("bounty_max_fights", 6) or 0))
            sp_f.valueChanged.connect(lambda v: self._save_setting("bounty_max_fights", v))
            self._add_form_row("单轮最多打", sp_f,
                               "达到场次就收工、剩余票下次再打；0 = 不限（一次清完）")
            sp_m = QSpinBox()
            sp_m.setRange(0, 120)
            sp_m.setSuffix(" 分钟")
            sp_m.setValue(int(cur.get("bounty_max_minutes", 7) or 0))
            sp_m.valueChanged.connect(lambda v: self._save_setting("bounty_max_minutes", v))
            self._add_form_row("单轮时间上限", sp_m,
                               "达到分钟数就收工；0 = 不限")
        elif key == "trade":
            lb = QLabel("采集/购买物品清单在左侧任务列表下方的「物品库」里勾选。")
            lb.setWordWrap(True)
            lb.setObjectName("sub")
            self._form_target.addWidget(lb)
        elif key == "arena":
            cb = self._form_combo([("有票就全打", "all"), ("只打奖杯比我高的", "higher")],
                                  cur.get("arena_mode", "all"))
            cb.currentIndexChanged.connect(
                lambda i, c=cb: self._save_setting("arena_mode", c.currentData()))
            self._add_form_row("竞技场打法", cb)
            sp = QSpinBox()
            sp.setRange(0, 999)
            sp.setSuffix(" 局")
            sp.setValue(int(cur.get("arena_rounds", 20) or 0))
            sp.valueChanged.connect(lambda v: self._save_setting("arena_rounds", v))
            self._add_form_row("单项刷场局数", sp,
                               "单项「竞技场刷场」打满就停；0 = 不限。不影响日常任务")
        elif key == "pavilion":
            cookies = []
            try:
                cookies = gamecfg.screen("pavilion").get("cookies") or []
            except Exception:
                cookies = []
            if not cookies:
                cookies = ["棉花糖兔饼干", "鲜奶油貂饼干", "冰霜雪怪", "花小龙饼干"]
            target = cur.get("pavilion_target") or cookies[0]
            cb = self._form_combo([(c, c) for c in cookies], target)
            cb.currentIndexChanged.connect(
                lambda i, c=cb: self._save_setting("pavilion_target", c.currentData()))
            self._add_form_row("去见哪位饼干", cb)
        self._form_target = None
        self._add_subfeatures(key, box_lay)
        self.task_form_lay.addWidget(box)
        self._refresh_task_sel(key)
        self._refresh_task_progress(force=True)

    def _add_subfeatures(self, key, parent):
        """子功能勾选区：每个任务的所有子项独立开关，默认全勾选，按账号保存。"""
        groups = FEAT.ui_groups(key)
        entries = [(title, g) for title, g in groups if FEAT.items(g)]
        if not entries:
            return
        head = QHBoxLayout()
        title = QLabel("子功能")
        title.setStyleSheet("font-size:13px; font-weight:bold; color:#CFC9FF;")
        head.addWidget(title)
        self.lb_subfeat_count = QLabel("")
        self.lb_subfeat_count.setObjectName("sub")
        head.addWidget(self.lb_subfeat_count)
        head.addStretch(1)
        btn_all = QPushButton("全选")
        btn_all.setObjectName("mini")
        btn_none = QPushButton("全不选")
        btn_none.setObjectName("mini")
        head.addWidget(btn_all)
        head.addWidget(btn_none)
        parent.addLayout(head)

        def _refresh_count():
            total = n_on = 0
            for _, g in entries:
                for it in FEAT.items(g):
                    total += 1
                    if FEAT.on(g, it["key"]):
                        n_on += 1
            self.lb_subfeat_count.setText("已启用 %d/%d 项" % (n_on, total))

        def _set_all(value):
            for _, g in entries:
                for it in FEAT.items(g):
                    FEAT.set_on(g, it["key"], value)
            for cb in all_boxes:
                cb.blockSignals(True)
                cb.setChecked(value)
                cb.blockSignals(False)
            self.lb_task_saved.setText("子功能已保存 ✓")
            _refresh_count()

        all_boxes = []
        for group_title, g in entries:
            if group_title:
                sep = QLabel(group_title)
                sep.setStyleSheet("font-size:12px; font-weight:bold; color:#6FE0A8;")
                parent.addWidget(sep)
            for it in FEAT.items(g):
                cb = QCheckBox(it["name"])
                cb.setChecked(FEAT.on(g, it["key"]))
                if it["hint"]:
                    cb.setToolTip(it["hint"])
                cb.toggled.connect(
                    lambda v, gg=g, ik=it["key"]: (
                        self._save_subfeature(gg, ik, v), _refresh_count()))
                parent.addWidget(cb)
                all_boxes.append(cb)
                if it["hint"]:
                    hint = QLabel(it["hint"])
                    hint.setObjectName("sub")
                    hint.setWordWrap(True)
                    parent.addWidget(hint)
        btn_all.clicked.connect(lambda: _set_all(True))
        btn_none.clicked.connect(lambda: _set_all(False))
        _refresh_count()

    @staticmethod
    def _save_subfeature(group, key, value):
        FEAT.set_on(group, key, value)
        # 主窗口保存提示由各任务行 own 的 label 承担，这里不强制刷新整个表单
        return True

    def _detect_devices(self):
        """adb devices 里在线的设备（模拟器已启动时自动填给新实例）。"""
        try:
            r = subprocess.run([self.cfg.get("adb_path", "adb"), "devices"],
                               capture_output=True, timeout=8,
                               creationflags=0x08000000)
            out = []
            for line in r.stdout.decode("utf-8", "replace").splitlines()[1:]:
                parts = line.split()
                if len(parts) >= 2 and parts[1] == "device":
                    out.append(parts[0])
            return out
        except Exception:
            return []

    def _mumu_instances(self):
        """MuMu 全部多开实例：[(index, name, adb_port, is_started)]，按 index 升序。"""
        # 逐个实例查，不用 `info -v all`（异常实例会把整条命令卡死）
        try:
            rows = mumusdk.list_instances()
        except Exception:
            rows = []
        if rows:
            return [(int(r["index"]), str(r["name"]), int(r["adb_port"]),
                     bool(r["is_process_started"])) for r in rows]
        mgr = settings.get("mumu_manager", "") or ""
        if not mgr or not os.path.exists(mgr):
            mgr = self._guess_mumu()
        if not mgr or not os.path.exists(mgr):
            mgr = mumusdk.manager_cli()   # 复用 mumusdk 的安装探测（支持 nx_main）
        if not mgr or not os.path.exists(mgr):
            return []
        cli = os.path.join(os.path.dirname(mgr), "mumu-cli.exe")
        if not os.path.isfile(cli):
            cli = mgr
        try:
            r = subprocess.run([cli, "info", "-v", "all"], capture_output=True,
                               timeout=12, creationflags=0x08000000)
            data = json.loads(r.stdout.decode("utf-8", "replace") or "{}")
            rows = data.values() if isinstance(data, dict) else (data or [])
            out = []
            for d in rows:
                try:
                    idx = int(d.get("index"))
                except Exception:
                    continue
                port = d.get("adb_port")
                if port is None:   # 未启动实例不返回 adb_port，按 MuMu 默认规则推算
                    port = 16384 + idx * 32
                out.append((idx, str(d.get("name") or ""), int(port),
                            bool(d.get("is_process_started"))))
            return sorted(out)
        except Exception:
            return []

    def _add_instance(self):
        """添加账号：从 MuMu 多开实例里选一个未使用的端口，避免所有账号连同一实例。"""
        used = {c.inst.get("serial") for c in self.cards}
        instances = self._mumu_instances()
        cands = [m for m in instances
                 if "127.0.0.1:%d" % m[2] not in used]
        if instances and not cands:
            QMessageBox.information(
                self, APP_NAME,
                "MuMu 里所有实例都已经添加过了。\n"
                "要再开一个账号，请先点「模拟器实例」→「＋ 新建实例」创建并启动新多开。")
            return
        if not instances:
            # 找不到 MuMu 实例列表：退回 adb devices（只列出已启动的设备）
            devices = [d for d in self._detect_devices() if d not in used]
            if not devices:
                QMessageBox.information(
                    self, APP_NAME,
                    "没有检测到可用的 MuMu 实例。\n"
                    "请先启动模拟器，或在「模拟器实例」里新建多开后再添加账号。")
                return
            serial, label = devices[0], devices[0]
            name = ""
        else:
            labels = []
            for idx, name, port, started in cands:
                labels.append("%s（实例 %d · 端口 %d · %s）"
                              % (name or "实例", idx, port,
                                 "运行中" if started else "未启动"))
            label, ok = QInputDialog.getItem(
                self, "添加实例", "选择要连接的 MuMu 实例：", labels, 0, False)
            if not ok or not label:
                return
            idx, name, port, started = cands[labels.index(label)]
            serial = "127.0.0.1:%d" % port
        n = len(self.cards) + 1
        inst = {"id": uuid.uuid4().hex[:8], "name": name or ("MuMu-%d" % n),
                "serial": serial, "enabled": True,
                "tasks": list(DAILY_KEYS)}
        self.cfg["instances"].append(inst)
        self.add_card(inst)
        self._save()
        self._select_card(self.cards[-1])

    def _delete_selected(self):
        if not self._selected:
            return
        card = self._selected
        runner = self.runners.get(card.inst.get("id"))
        if runner and runner.busy():
            QMessageBox.warning(self, APP_NAME, "请先停止该账号再删除")
            return
        if len(self.cards) <= 1:
            # 删掉最后一个账号等于把配置清空，容易误触 → 二次确认
            ret = QMessageBox.question(
                self, APP_NAME,
                "这是最后一个账号。删除后账号列表会清空，需要重新添加实例。\n\n确定删除？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if ret != QMessageBox.Yes:
                return
        self.cards.remove(card)
        card.setParent(None)
        card.deleteLater()
        self._selected = None
        self.lb_detail_title.setText("未选择账号")
        self.lb_detail_sub.setText("添加实例后选择账号查看实时画面")
        self.preview.setText("")
        if hasattr(self, "lb_prev_chip"):
            self.lb_prev_chip.setObjectName("chipdim")
            self.lb_prev_chip.setText("未连接")
            self.lb_prev_chip.style().unpolish(self.lb_prev_chip)
            self.lb_prev_chip.style().polish(self.lb_prev_chip)
        self.detail_log.clear()
        self._update_counts()
        self._refresh_solo_insts()
        self._save()
        if self.cards:
            self._select_card(self.cards[0])
        else:
            self.btn_nav_task.setVisible(False)
            self.btn_nav_set.setVisible(False)
            self.lb_side_note.setText("选中账号后\n解锁任务配置")
            self.btn_nav_account.setChecked(True)
            self.stack.setCurrentIndex(0)

    # ---------------- 单项功能面板 ----------------
    def _solo_serial(self):
        """单项功能作用的实例 = 当前选中的账号（画面正在显示的那个）。"""
        if self._selected:
            return str(self._selected.inst.get("serial") or "")
        return ""

    def _refresh_solo_insts(self):
        """单项功能跟随当前选中的账号：切画面（或切账号）即自动换实例，不用手动选。"""
        if not hasattr(self, "lb_solo_inst"):
            return
        if self._selected:
            inst = self._selected.inst
            self.lb_solo_inst.setText("%s · %s" % (inst.get("name") or "实例",
                                                  inst.get("serial") or ""))
        else:
            self.lb_solo_inst.setText("未选择账号")
        self.lb_solo_state.setText("就绪")
        self._load_solo_config()

    def _load_solo_config(self, idx=None):
        """单项面板按当前账号加载局数/打法，不跟别的账号串配置。"""
        if not hasattr(self, "sp_solo_rounds"):
            return
        serial = self._solo_serial()
        self.sp_solo_rounds.blockSignals(True)
        self.sp_solo_rounds.setValue(
            int(settings.get("arena_rounds", 20, serial=serial) or 0))
        self.sp_solo_rounds.blockSignals(False)
        i = self.cb_solo_mode.findData(
            settings.get("arena_mode", "all", serial=serial))
        self.cb_solo_mode.blockSignals(True)
        self.cb_solo_mode.setCurrentIndex(max(0, i))
        self.cb_solo_mode.blockSignals(False)

    def _solo_inst(self):
        """单项功能作用的实例：当前选中的账号（与上方实时画面一致）。"""
        if getattr(self, "_selected", None) is not None:
            return self._selected.inst
        return None

    def _solo_func_changed(self, idx=None):
        if not hasattr(self, "sp_solo_rounds"):
            return
        on = self.cb_solo_func.currentData() == "arena"
        for w in getattr(self, "_solo_arena_widgets", ()):
            w.setVisible(on)

    def _start_solo_panel(self):
        inst = self._solo_inst()
        if not inst:
            QMessageBox.information(self, APP_NAME, "请先在上方账号列表里选中一个账号（单项功能跟随当前实例画面）")
            return
        if not self._license_gate():
            return
        key = self.cb_solo_func.currentData() or "arena"
        runner = self._runner_for(inst)
        if runner.busy():
            self.detail_log.appendPlainText("该实例已有任务在跑，先点「停止」再启动单项功能")
            return
        rounds = 0
        if key == "arena":
            rounds = int(self.sp_solo_rounds.value())
            serial = str(inst.get("serial") or "")
            settings.set_value("arena_rounds", rounds, serial=serial)
            settings.set_value("arena_mode", self.cb_solo_mode.currentData(),
                               serial=serial)
        name = inst.get("name") or inst.get("serial")
        label = "竞技场刷场" if key == "arena" else "推图"
        extra = ""
        if key == "arena":
            extra = "（%s 局，%s）" % (
                rounds if rounds else "不限",
                "只打高杯" if self.cb_solo_mode.currentData() == "higher" else "全部打")
        self.detail_log.appendPlainText("单项功能：%s → %s%s" % (label, name, extra))
        if runner.run_solo(key, rounds=rounds):
            self.lb_solo_state.setText("已启动：" + label)
        else:
            self.lb_solo_state.setText("启动失败")

    def _stop_solo_panel(self):
        """停止单项：只发中断信号，等线程收尾放到后台，UI 线程一秒都不阻塞。

        反馈问题：以前这里直接 runner.stop()（内部 join 20 秒）跑在主线程，
        任务正卡在 adb 动作里时点一次冻 20 秒，连点几次就被 Windows 判「未响应」。
        """
        inst = self._solo_inst()
        if not inst:
            return
        runner = self.runners.get(inst.get("id"))
        if not runner:
            self.lb_solo_state.setText("已停止")     # 还没启动过，直接归位
            return
        if self._solo_stopping:                 # 上一轮收尾还没回来，连点直接忽略
            self.lb_solo_state.setText("正在停止…（等当前动作退出）")
            return
        if not runner.busy():                   # 没在跑：状态归位即可（wait=0 不阻塞）
            runner.stop(0)
            self.lb_solo_state.setText("已停止")
            return
        self._solo_stopping = True
        self.btn_solo_stop.setEnabled(False)
        self.btn_solo_stop.setText("■ 正在停止…")
        self.lb_solo_state.setText("正在停止…")
        self.detail_log.appendPlainText("已发出停止信号，等当前动作退出（界面不卡）")

        def job():
            ok = False
            try:
                ok = bool(runner.stop(wait=20))
            except Exception:
                ok = False
            self.solo_stop_sig.emit(ok)         # 跨线程发信号，主线程改按钮

        threading.Thread(target=job, daemon=True, name="solo-stop").start()

    def _on_solo_stopped(self, ok):
        self._solo_stopping = False
        btn = getattr(self, "btn_solo_stop", None)
        if btn is not None:
            btn.setEnabled(True)
            btn.setText("■ 停止单项")
        if ok:
            self.lb_solo_state.setText("已停止")
            self.detail_log.appendPlainText("单项功能已停止")
        else:
            self.lb_solo_state.setText("正在停止…（动作未退出，可再点一次）")
            self.detail_log.appendPlainText("20 秒内没退出（adb 动作卡住），可再点一次停止")

    def _show_solo_window(self):
        inst = self._solo_inst()
        if not inst:
            return
        hwnd = 0
        try:
            hwnd = mumusdk.window_for_serial(
                str(inst.get("serial") or ""), self.cfg.get("mumu_manager") or None)
        except Exception:
            pass
        for h in mumuwindow.instance_windows():
            if h != hwnd and h in self._ghost_scope_hwnds():
                mumuwindow.set_visible(h, False)
        if hwnd:
            mumuwindow.set_visible(hwnd, True)
            self.lb_solo_state.setText("已显示窗口：" + str(inst.get("name") or hwnd))
        else:
            self.lb_solo_state.setText("该实例没有窗口（未启动？）")

    # ---------------- 控制 ----------------
    def _run_solo(self, key):
        """单项功能：手机版只有「竞技场刷场 / 推图」两项，不跑日常任务。"""
        if not self._selected:
            return
        if not self._license_gate():
            return
        if key not in REGISTRY:
            return
        name = "竞技场刷场" if key == "arena" else "推图"
        rounds = max(0, int(settings.get("arena_rounds", 20) or 0)) if key == "arena" else 0
        extra = ""
        if key == "arena":
            mode = settings.get("arena_mode", "all")
            extra = "（%d 局，%s）" % (
                rounds if rounds else "不限",
                "只打高杯" if mode == "higher" else "全部打")
        self.detail_log.appendPlainText("启动单项功能：%s%s …" % (name, extra))
        self._runner_for(self._selected.inst).run_solo(key, rounds=rounds)

    def _start_selected(self):
        if not self._selected:
            return
        if not self._license_gate():
            return
        inst = self._selected.inst
        runner = self._runner_for(inst)
        if runner.busy():
            if runner.is_running():
                self.detail_log.appendPlainText("该账号已在运行中")
            return
        try:
            online = bool(runner.dev.adb.online())
        except Exception:
            online = False
        if online:
            self.detail_log.appendPlainText("启动账号…")
            # ★ 2026-12-24：开跑前先检测/统一分辨率 1920×1080（后台线程，不卡界面）
            threading.Thread(target=self._start_with_res_check,
                             args=(runner, inst), daemon=True,
                             name="start-selected").start()
            return
        # ★ 模拟器没开时点「开始」：先自动拉起该实例 → 连接 → 再开始（后台线程，不卡界面）
        name = inst.get("name") or inst.get("serial") or "实例"
        self.detail_log.appendPlainText(
            "模拟器未连接 → 正在启动「%s」（拉起后自动连接并开始任务）…" % name)

        def job():
            ok = False
            try:
                ok = bool(self._auto_prepare(runner, inst))
            except Exception as e:
                self.auto_msg_sig.emit("启动失败：%s" % e)
            if ok:
                self.auto_one_sig.emit(str(inst.get("id") or ""))
            else:
                self.auto_msg_sig.emit(
                    "「%s」没启动成功：可点「连接」或「模拟器实例」重试" % name)

        threading.Thread(target=job, daemon=True, name="start-selected").start()

    def _start_all(self):
        if not self._license_gate():
            return
        for card in self.cards:
            runner = self._runner_for(card.inst)
            if not runner.busy():
                threading.Thread(target=self._start_with_res_check,
                                 args=(runner, card.inst), daemon=True,
                                 name="start-all").start()

    def _ensure_res_1280x720(self, runner, inst):
        """开跑前检测实例分辨率：不是 1920×1080 就改 MuMu 配置并重启实例（阻塞，放后台线程）。"""
        try:
            dev = runner.dev
            if not dev.adb.online():
                return True
            from ..core import mumusdk
            ok, _ch = mumusdk.maybe_fix_resolution(
                dev.adb, dev.serial, log=runner.log, name=(inst or {}).get("name"))
            return ok
        except Exception as e:
            try:
                runner.log("分辨率检测异常：%s" % e)
            except Exception:
                pass
            return False

    def _start_with_res_check(self, runner, inst):
        """后台线程：先把实例分辨率统一成 1920×1080，再通知主线程真正开跑任务。"""
        rid = str((inst or {}).get("id") or "")
        try:
            self._ensure_res_1280x720(runner, inst)
        except Exception:
            pass
        self.auto_one_sig.emit(rid)

    # ---------------- 一键全部开始：起模拟器 → 连接 → 开始任务 ----------------
    def _start_all_auto(self):
        """左上角「全部开始」：把已添加的实例挨个启动并连接，连上就开跑。"""
        if getattr(self, "_auto_busy", False):
            try:
                self.statusBar().showMessage("全部开始正在执行中，请稍候…", 4000)
            except Exception:
                pass
            return
        if not self._license_gate():
            return
        if not self.cards:
            QMessageBox.information(
                self, APP_NAME,
                "还没有添加账号实例。\n"
                "先点右上角「＋ 添加实例」把模拟器加进来，再点「全部开始」。")
            return
        self._auto_busy = True
        self.btn_run.setEnabled(False)
        self.btn_run.setText("⏳  正在启动…")
        try:
            self.statusBar().showMessage("全部开始：正在启动模拟器…")
            self.detail_log.appendPlainText("全部开始：%d 个实例排队启动" % len(self.cards))
        except Exception:
            pass
        threading.Thread(target=self._start_all_auto_job,
                         args=(list(self.cards),), daemon=True).start()

    def _start_all_auto_job(self, cards):
        """后台线程：逐个 起模拟器 → 连 adb，连上就发信号让主线程开跑。"""
        total = len(cards)
        ok_cnt = 0
        for i, card in enumerate(cards, 1):
            inst = card.inst or {}
            name = inst.get("name") or inst.get("serial") or "实例"
            runner = None
            ok = False
            try:
                runner = self._runner_for(inst)
                self.auto_msg_sig.emit("全部开始 %d/%d：启动模拟器「%s」…"
                                       % (i, total, name))
                ok = self._auto_prepare(runner, inst)
            except Exception as e:
                try:
                    if runner is not None:
                        runner.log("全部开始：%s 启动异常 %s" % (name, e))
                except Exception:
                    pass
            if ok:
                ok_cnt += 1
                self.auto_one_sig.emit(str(inst.get("id") or ""))
            else:
                self.auto_msg_sig.emit("全部开始：%s 没连上（可手动点「连接」重试）" % name)
        self.auto_msg_sig.emit("全部开始完成：%d/%d 个实例已开始" % (ok_cnt, total))
        self.auto_done_sig.emit()

    def _auto_prepare(self, runner, inst):
        """确保实例在跑且 adb 在线：先直接连，连不上再后台拉起模拟器。"""
        dev = runner.dev
        try:
            new_serial, _idx = mumusdk.resolve_serial(
                dev.serial, inst.get("name"), log=runner.log)
            if new_serial and new_serial != dev.serial:
                dev.set_serial(new_serial)
        except Exception:
            pass
        try:
            dev.adb.connect(tries=2, wait=1.2)
        except Exception:
            pass
        try:
            if dev.adb.online():
                runner.log("全部开始：%s 已在运行" % (inst.get("name") or dev.serial))
                try:
                    self._ensure_res_1280x720(runner, inst)
                except Exception:
                    pass
                return True
        except Exception:
            pass
        runner.log("全部开始：模拟器未连接 → 后台启动该实例…")
        try:
            ok = bool(mumusdk.ensure_instance_running(
                dev.serial, dev.adb, log=runner.log, name=inst.get("name")))
        except Exception as e:
            runner.log("全部开始：启动模拟器失败 %s" % e)
            return False
        if ok:
            # ★ 用户要的是「点全部开始，实例窗口自己开出来」：
            #   拉起后把模拟器窗口显示出来（隐身窗口=开 时也强制显示这一次）
            try:
                hwnd = mumusdk.ensure_window(dev.serial, dev.adb, log=runner.log)
                if hwnd:
                    mumuwindow.set_visible(hwnd, True)
                    runner.log("全部开始：已打开模拟器窗口（%s）"
                               % (inst.get("name") or dev.serial))
            except Exception as e:
                runner.log("全部开始：显示模拟器窗口失败 %s" % e)
        if ok:
            try:
                self._ensure_res_1280x720(runner, inst)
            except Exception:
                pass
        return ok

    def _auto_msg(self, text):
        try:
            self.statusBar().showMessage(text, 8000)
        except Exception:
            pass
        try:
            self.detail_log.appendPlainText(text)
        except Exception:
            pass

    def _auto_start_one(self, rid):
        rid = str(rid or "")
        for card in self.cards:
            if str((card.inst or {}).get("id") or "") == rid:
                runner = self._runner_for(card.inst)
                if not runner.busy():
                    runner.start()
                return

    def _auto_done(self):
        self._auto_busy = False
        try:
            self.btn_run.setEnabled(True)
            self.btn_run.setText("▶  全部开始")
        except Exception:
            pass

    def _pause_selected(self):
        # 暂停 = 停止；同样不能在 UI 线程 join，直接复用异步停止
        if self._selected:
            self._stop_selected()

    def _stop_selected(self):
        if not self._selected:
            return
        runner = self._runner_for(self._selected.inst)
        rid = str(self._selected.inst.get("id") or "")
        if not runner.busy():
            runner.stop(0)          # 没在跑也把状态归位
            return
        if rid in self._stopping_ids:   # 连点：上一轮 join 还没回来，忽略
            self.detail_log.appendPlainText("正在停止中…（连点已忽略）")
            return
        self._stopping_ids.add(rid)
        self.detail_log.appendPlainText("正在停止…（当前动作会立刻中断）")

        def job():
            ok = False
            try:
                ok = bool(runner.stop(wait=20))
            except Exception:
                ok = False
            self.stopped_sig.emit(rid, ok)   # 跨线程回主线程清理状态

        # 等线程收尾放到后台，别卡住界面
        threading.Thread(target=job, daemon=True).start()

    def _on_stopped(self, rid, ok):
        rid = str(rid or "")
        if not rid:                       # 「全部停止」收尾完成
            self._stop_all_busy = False
            return
        self._stopping_ids.discard(rid)
        if not ok:
            self.detail_log.appendPlainText("停止信号已发出，任务线程还在退出（可再点一次）")

    def _stop_all(self, async_ok=True):
        runners = [self._runner_for(card.inst) for card in self.cards]
        busy = [r for r in runners if r.busy()]
        if not busy:
            for r in runners:
                r.stop(0)
            return
        if async_ok:
            if self._stop_all_busy:      # 连点：上一轮收尾还没回来
                self.detail_log.appendPlainText("正在停止中…（连点已忽略）")
                return
            self._stop_all_busy = True
            self.detail_log.appendPlainText("正在停止 %d 个账号…" % len(busy))

            def job():
                try:
                    for r in runners:
                        r.stop(wait=20)
                finally:
                    self.stopped_sig.emit("", True)   # 回主线程清防重入标志
            threading.Thread(target=job, daemon=True).start()
        else:
            for r in runners:
                r.stop(wait=8)

    def _test_task(self):
        if not settings.get("dev_mode"):
            self.cb_test.setCurrentIndex(0)
            QMessageBox.information(self, APP_NAME,
                                    "单测属于开发者功能，请先在「辅助设置」打开开发者模式。")
            return
        key = self.cb_test.currentData()
        self.cb_test.setCurrentIndex(0)
        if key and self._selected:
            self._runner_for(self._selected.inst).run_once(key)

    def _connect_selected(self):
        if not self._selected:
            # 没选中账号时点「连接」什么都不发生，用户会以为按钮坏了 → 给提示
            try:
                self.detail_log.appendPlainText("请先在左边选中一个账号，再点「连接」")
            except Exception:
                pass
            return
        runner = self._runner_for(self._selected.inst)
        inst = self._selected.inst

        def job():
            runner.log("手动连接 %s …" % runner.serial)
            # MuMu 端口可能顺延（16416→16417），先跟随实例真实端口
            try:
                new_serial, _idx = mumusdk.resolve_serial(
                    runner.dev.serial, inst.get("name"), log=runner.log)
                if new_serial and new_serial != runner.dev.serial:
                    runner.dev.set_serial(new_serial)
            except Exception:
                pass
            runner.dev.adb.connect(tries=3, wait=1.5)
            ok = runner.dev.adb.online()
            if not ok:
                runner.log("模拟器未连接 → 尝试在后台启动该实例…")
                ok = mumusdk.ensure_instance_running(
                    runner.dev.serial, runner.dev.adb, log=runner.log,
                    name=inst.get("name"))
            if ok:
                # 后台无界面（有 adb 没窗口）时把模拟器窗口拉起来；
                # 手动连接 = 用户要看画面，这里直接把窗口显示出来。
                hwnd = mumusdk.ensure_window(runner.dev.serial, runner.dev.adb,
                                             log=runner.log)
                if hwnd:
                    try:
                        mumuwindow.set_visible(hwnd, True)
                        runner.log("已打开模拟器窗口（%s）" % inst.get("name", ""))
                    except Exception:
                        pass
                    if not runner.dev.adb.online():
                        runner.log("拉起窗口后实例在重启 → 等 adb 重新连上（最多 2 分钟）…")
                        runner.dev.adb.connect(tries=60, wait=2.0)
                        ok = runner.dev.adb.online()
            runner.log("连接结果：" + ("在线" if ok else "离线（检查模拟器已启动、端口正确）"))

        threading.Thread(target=job, daemon=True).start()

    @staticmethod
    def _guess_mumu():
        """自动查找 MuMuManager.exe：注册表 → 运行中的 MuMu 进程 → 各盘常见目录。"""
        found = []

        def add_root(root):
            if not root:
                return
            root = str(root).strip().strip('"')
            if ".exe" in root.lower():
                root = os.path.dirname(root)
            for cand in (os.path.join(root, "shell", "mumu-cli.exe"),
                         os.path.join(root, "shell", "MuMuManager.exe"),
                         os.path.join(root, "nx_main", "mumu-cli.exe"),
                         os.path.join(root, "nx_main", "MuMuManager.exe"),
                         os.path.join(root, "mumu-cli.exe"),
                         os.path.join(root, "MuMuManager.exe"),
                         os.path.join(os.path.dirname(root), "shell", "mumu-cli.exe"),
                         os.path.join(os.path.dirname(root), "shell", "MuMuManager.exe"),
                         os.path.join(os.path.dirname(root), "nx_main", "mumu-cli.exe"),
                         os.path.join(os.path.dirname(root), "nx_main", "MuMuManager.exe")):
                if os.path.isfile(cand) and cand not in found:
                    found.append(cand)
                    return

        # 1) 注册表：卸载项 DisplayName 含 MuMu / Netease 子键
        try:
            import winreg
            uninstall_roots = [
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
                (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
            ]
            for hive, path in uninstall_roots:
                try:
                    with winreg.OpenKey(hive, path) as k:
                        for i in range(winreg.QueryInfoKey(k)[0]):
                            try:
                                with winreg.OpenKey(k, winreg.EnumKey(k, i)) as sub:
                                    disp = str(winreg.QueryValueEx(sub, "DisplayName")[0])
                                    if "mumu" not in disp.lower():
                                        continue
                                    for val in ("InstallLocation", "DisplayIcon", "UninstallString"):
                                        try:
                                            add_root(winreg.QueryValueEx(sub, val)[0])
                                        except OSError:
                                            pass
                            except OSError:
                                pass
                except OSError:
                    pass
            for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                for base in (r"Software\Netease", r"SOFTWARE\Netease",
                             r"SOFTWARE\WOW6432Node\Netease"):
                    try:
                        with winreg.OpenKey(hive, base) as k:
                            for i in range(winreg.QueryInfoKey(k)[0]):
                                try:
                                    sub_name = winreg.EnumKey(k, i)
                                    if "mumu" not in sub_name.lower():
                                        continue
                                    with winreg.OpenKey(k, sub_name) as sub:
                                        for val in ("InstallPath", "InstallLocation", "Path", "InstallDir"):
                                            try:
                                                add_root(winreg.QueryValueEx(sub, val)[0])
                                            except OSError:
                                                pass
                                except OSError:
                                    pass
                    except OSError:
                        pass
        except Exception:
            pass

        # 2) 正在运行的 MuMu 进程路径（说明模拟器已经开着）
        try:
            r = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 "(Get-Process | Where-Object { $_.ProcessName -match 'MuMu' } | "
                 "Select-Object -First 1).Path"],
                capture_output=True, timeout=8, creationflags=0x08000000)
            out = r.stdout.decode("utf-8", "replace").strip()
            if out:
                d = os.path.dirname(out)
                for _ in range(5):
                    add_root(d)
                    d = os.path.dirname(d)
        except Exception:
            pass

        # 3) 各盘常见安装目录（含 F:\MuMuPlayer 这种盘根目录）
        for drive in "CDEFG":
            for sub in ("MuMuPlayer", "MuMuPlayer-12.0",
                        "Program Files\\Netease", "Program Files (x86)\\Netease",
                        "Netease", "Program Files", "Program Files (x86)"):
                base = "%s:\\%s" % (drive, sub)
                if not os.path.isdir(base):
                    continue
                if "mumu" in os.path.basename(base).lower():
                    add_root(base)
                try:
                    for name in os.listdir(base):
                        low = name.lower()
                        if "mumu" in low:
                            add_root(os.path.join(base, name))
                except OSError:
                    pass

        return found[0] if found else ""

    def _start_emulator(self):
        """打开模拟器实例管理：选择实例、查看/修改配置、新建实例、开 Root、启动。"""
        if not self._selected:
            return
        mgr = settings.get("mumu_manager", "") or ""
        if not (mgr and os.path.exists(mgr)):
            mgr = self._guess_mumu()
        if not (mgr and os.path.exists(mgr)):
            mgr = mumusdk.manager_cli()
        if not mgr:
            path, _ = QFileDialog.getOpenFileName(
                self, "选择 MuMuManager.exe（MuMu 安装目录 shell 下）", "",
                "MuMuManager.exe (MuMuManager.exe);;所有文件 (*.*)")
            if not path:
                return
            merged = settings.load()
            merged["mumu_manager"] = path
            settings.save(merged)
            mgr = path
        dlg = EmulatorDialog(self, mgr, self._selected.inst.get("serial", ""),
                             self._on_emulator_started)
        dlg.setStyleSheet(self.styleSheet())
        dlg.exec()

    def _on_emulator_started(self, serial):
        """对话框里启动实例后：绑定当前账号端口并后台连接。"""
        if not self._selected:
            return
        inst = self._selected.inst
        inst["serial"] = serial
        self._selected.lb_serial.setText(serial)
        self.lb_detail_sub.setText("ADB: " + serial)
        self._preview_serial = serial
        self._save()
        runner = self._runner_for(inst)
        runner.serial = serial
        try:
            runner.dev.set_serial(serial)   # 同时重建 adb socket 通道
        except Exception:
            pass
        runner.log("绑定模拟器实例：" + serial)
        threading.Thread(target=self._wait_connect, args=(runner,), daemon=True).start()

    def _wait_connect(self, runner):
        connected = False
        s0 = str(runner.dev.serial or "")
        if s0:
            self._ghost_connecting.add(s0)
        try:
            for i in range(150):          # 30 秒内每 0.2 秒隐藏一次，窗口几乎不会露脸
                # ★ 2026-12-21：开关必须在这一轮里读。旧代码在线程启动时读一次
                #   就固定住，用户在这 30 秒里关掉隐身，窗口还是被反复藏回去。
                ghost = bool(settings.get("ghost_window", True))
                if ghost:
                    cur = str(runner.dev.serial or "")
                    if cur:
                        self._ghost_connecting.add(cur)
                    MainWindow._hide_mumu_windows()
                if not connected and i % 15 == 0:
                    # 实例启动后 adb 端口可能顺延（16416→16417），跟着实例真实端口走
                    try:
                        new, _idx = mumusdk.resolve_serial(runner.dev.serial, runner.name)
                        if new and new != runner.dev.serial:
                            runner.dev.set_serial(new)
                    except Exception:
                        pass
                    if runner.dev.adb.connect():
                        connected = True
                        self._ghost_online[str(runner.dev.serial or "")] = (time.time(), True)
                        runner.log("模拟器已在后台启动，adb 连接成功（画面只在面板内显示）")
                time.sleep(0.2)
        finally:
            for s in (s0, str(runner.dev.serial or "")):
                if s:
                    self._ghost_connecting.discard(s)
        if not connected:
            runner.log("模拟器启动后 30 秒仍未连上，请检查端口或手动点「连接」")

    @staticmethod
    def _hide_mumu_windows():
        """隐藏「连接上的」MuMu 实例窗口：不弹窗、不占任务栏，画面只在面板内显示。

        范围由 _ghost_scope_hwnds 限定：本机没连接的其它 MuMu 实例窗口不动。
        """
        mumuwindow.hide_mumu_windows()

    def _ghost_scope_hwnds(self):
        """隐身窗口的隐藏范围：只算「连接上的实例」。

        ★ 2026-12-16 用户：小鸡辅助把没连接的 MuMu 实例也隐藏了，应该只隐藏
          连接上的实例。规则：
            · 账号列表里的实例，且 adb 在线（或刚连上）→ 算连接上；
            · 正在由面板拉起/连接的实例（_ghost_connecting / 状态「连接中」）→ 也算；
            · 不在账号列表里的 MuMu 实例（用户自己开的）→ 绝不动。
        线程安全：可能在 mumusdk 后台线程调用，只读 cfg/runners 等普通数据。
        """
        try:
            rows = mumuwindow.instance_window_info()
        except Exception:
            rows = []
        if not rows:
            return set()
        by_title = {}
        titles = {}
        all_hwnds = set()
        for hwnd, title, _pid in rows:
            all_hwnds.add(hwnd)
            t = str(title or "").strip()
            titles[hwnd] = t
            by_title.setdefault(t, hwnd)
        now = time.time()
        out = set()
        mgr = self.cfg.get("mumu_manager") or None
        try:
            insts = list(self.cfg.get("instances") or [])
        except Exception:
            insts = []
        for inst in insts:
            inst_serial = str(inst.get("serial") or "")
            if not inst_serial:
                continue
            runner = self.runners.get(inst.get("id"))
            serial = str(runner.dev.serial or inst_serial) if runner is not None else inst_serial
            connected = False
            if inst_serial in self._ghost_connecting or serial in self._ghost_connecting:
                connected = True
            elif runner is not None and runner.status == "连接中":
                connected = True
            else:
                hit = self._ghost_online.get(serial)
                if hit is not None and now - hit[0] < 1.5:
                    connected = bool(hit[1])
                else:
                    try:
                        adb = runner.dev.adb if runner is not None else None
                        if adb is None:
                            from ..core.adb import Adb
                            adb = Adb(serial, self.cfg.get("adb_path"))
                        connected = bool(adb.online())
                    except Exception:
                        connected = False
                    self._ghost_online[serial] = (now, connected)
            if not connected:
                continue
            # 窗口标题就是 MuMu 实例名（如「小鸡-3」）；找不到再按 serial 反查。
            # ★ 2026-12-28 用户：把用户自己的「饼干人 3」也隐藏了。
            #   根因：实例「饼干人」被隐藏后主窗无标题，反查走到子串兜底，
            #   把「饼干人 3」的窗口当成「饼干人」收进隐身范围。
            #   反查结果必须再校验「窗口标题 == 实例名（去空格）」才收。
            name = str(inst.get("name") or "").strip()
            hwnd = by_title.get(name, 0)
            if not hwnd:
                try:
                    hwnd = mumusdk.window_for_serial(inst_serial, mgr)
                except Exception:
                    hwnd = 0
                if hwnd:
                    t = re.sub(r"\s+", "", titles.get(hwnd, ""))
                    want = re.sub(r"\s+", "", name)
                    if not (t and want and t == want):
                        hwnd = 0
            if hwnd and hwnd in all_hwnds:
                out.add(hwnd)
        return out

    # ---------------- 预览 ----------------
    def _tick_preview(self):
        # ★ 2026-12-24：最小化（isVisible 仍为 True）时旧逻辑还在 4fps 截图+重绘，
        #   白耗 ~10% 单核；画面控件不在当前页时也停掉。
        if (self._preview_busy or not self._selected or not self.isVisible()
                or self.isMinimized()):
            return
        try:
            if not self.preview.isVisible():
                return
        except Exception:
            pass
        if time.time() < self._preview_retry_at:   # 截图失败后退避，别刷屏
            return
        serial = self._selected.inst.get("serial")
        if not serial:
            return
        runner = self.runners.get(self._selected.inst.get("id"))
        if runner is None:
            return
        self._preview_busy = True
        self._preview_serial = serial
        worker = _PreviewWorker(runner.dev, self._preview_signals)
        worker.start()

    def _on_preview(self, qimg, online=False):
        self._preview_busy = False
        if qimg is None:
            self._preview_retry_at = time.time() + 3.0
            if self._selected:
                inst = self._selected.inst
                runner = self.runners.get(inst.get("id"))
                online = bool(online)
                if online:
                    # ADB 在线但截图失败：别再说「未连接」，用户看到会以为模拟器掉了
                    self.preview.setText("ADB 已连接，画面截取失败，正在重试…")
                    return
                serial = str(inst.get("serial") or "-")
                self.preview.setText("模拟器未连接（%s）\n点「连接」会自动启动该实例，或在「模拟器实例」里启动"
                                     % serial)
                if runner is not None and time.time() >= self._preview_reconnect_at:
                    self._preview_reconnect_at = time.time() + 10.0
                    threading.Thread(target=self._preview_reconnect,
                                     args=(runner,), daemon=True).start()
            return
        if not self._selected or self._selected.inst.get("serial") != self._preview_serial:
            return
        pm = QPixmap.fromImage(qimg)
        self.preview.set_frame(pm)

    def _preview_reconnect(self, runner):
        """面板预览发现离线时，先补一次 adb connect（最多 10 秒一次，不刷屏）。"""
        try:
            serial, _idx = mumusdk.resolve_serial(
                runner.dev.serial, runner.name, log=runner.log)
            if serial and serial != runner.dev.serial:
                runner.dev.set_serial(serial)
            if runner.dev.adb.connect(tries=3, wait=1.0):
                self._preview_retry_at = 0.0
                self._auto_msg("面板：%s 已重新连上" % serial)
            else:
                self._auto_msg("面板：%s 仍连不上，请检查实例端口或手动点「连接」" % serial)
        except Exception as e:
            self._auto_msg("面板重连失败：%s" % e)

    def _preview_dev(self):
        if not self._selected:
            return None
        runner = self._runner_for(self._selected.inst)
        return runner.dev

    def _preview_tap(self, nx, ny):
        dev = self._preview_dev()
        if dev is None:
            return
        # manual=True：面板手动操作不受「停止」影响
        threading.Thread(target=lambda: dev.tap(nx, ny, "面板:手动点击", manual=True),
                         daemon=True).start()
        QTimer.singleShot(350, self._tick_preview)

    def _preview_swipe(self, nx1, ny1, nx2, ny2):
        dev = self._preview_dev()
        if dev is None:
            return
        threading.Thread(target=lambda: dev.swipe(nx1, ny1, nx2, ny2, 300, manual=True),
                         daemon=True).start()
        QTimer.singleShot(450, self._tick_preview)

    def _preview_back(self):
        dev = self._preview_dev()
        if dev is None:
            return
        threading.Thread(target=lambda: dev.back(manual=True), daemon=True).start()
        QTimer.singleShot(400, self._tick_preview)

    # ---------------- 设置页 ----------------
    def _toggle_dev_mode(self, on):
        merged = settings.load()
        merged["dev_mode"] = bool(on)
        settings.save(merged)
        self._apply_dev_mode()

    def _apply_dev_mode(self):
        """开发者模式：账号页「单测任务」下拉只在开启后显示。"""
        dev_on = bool(settings.get("dev_mode"))
        self.cb_test.setVisible(dev_on)
        self._update_step_shots()

    def _update_step_shots(self):
        on = bool(settings.get("dev_step_shots"))
        for runner in getattr(self, "runners", {}).values():
            try:
                runner.dev.step_shots = on
            except Exception:
                pass

    def _toggle_step_shots(self, on):
        merged = settings.load()
        merged["dev_step_shots"] = bool(on)
        settings.save(merged)
        # 工具栏和设置页两个入口指向同一个开关，互相同步（屏蔽信号防回环）
        for cb in (getattr(self, "cb_dev_bar", None),
                   getattr(self, "cb_step_shots", None)):
            if cb is not None and cb.isChecked() != bool(on):
                cb.blockSignals(True)
                cb.setChecked(bool(on))
                cb.blockSignals(False)
        sw = getattr(self, "sw_dev", None)
        if sw is not None and sw.isChecked() != bool(on):
            sw.blockSignals(True)
            sw.setChecked(bool(on))
            sw.blockSignals(False)
        self._update_step_shots()
        if on:
            self.detail_log.appendPlainText(
                "开发模式：每步截图已开启 → %s" % paths.STEP_DIR)

    # ---------------- 隐身窗口 ----------------
    def _instance_hwnd(self, inst=None):
        """当前（或指定）实例的 MuMu 主窗口句柄；拿不到返回 0。

        ★ 2026-12-21：MuMu 管理器 DLL 有时读不到实例信息（尤其管理器没开），
          只靠 serial 反查会返回 0，于是面板误报「这个实例还没有窗口」。
          这里加实例名→窗口标题兜底；标题对不上再退回单窗口场景。
        """
        inst = inst or (self._selected.inst if self._selected else None)
        if not inst:
            return 0
        name = str(inst.get("name") or "").strip()
        serial = str(inst.get("serial") or "")
        try:
            rows = mumuwindow.instance_window_info()
        except Exception:
            rows = []
        titles = {h: str(t or "").strip() for h, t, _p in rows}
        hwnd = 0
        try:
            hwnd = mumusdk.window_for_serial(
                serial, self.cfg.get("mumu_manager") or None, refresh=True)
        except Exception:
            pass
        # ★ 2026-12-22：隐藏后的实例窗口变成无标题工具窗，"仅剩一个窗口"兜底
        #   会把「饼干人」的窗口误当「饼干人2」→ 切换设备时根本切不出饼干人2。
        #   必须标题与实例名严格相等（去掉空格）才认；「饼干人」≠「饼干人2」，
        #   不能靠子串包含放行。不符则改走 mumu-cli show_window 按索引唤出。
        if hwnd:
            t = re.sub(r"\s+", "", titles.get(hwnd, ""))
            want_t = re.sub(r"\s+", "", name)
            if t and t != "MuMuNxDevice" and want_t and t != want_t:
                self.detail_log.appendPlainText(
                    "窗口句柄 %s 标题为「%s」，与当前实例「%s」不符 → 不复用，重新唤出"
                    % (hwnd, t, name))
                hwnd = 0
        if hwnd:
            return hwnd
        for h, title, _pid in rows:
            if name and str(title or "").strip() == name:
                return h
        # 按实例索引让 MuMu 管理器唤出该实例自己的窗口，再重新解析句柄
        try:
            return mumusdk.show_window(serial, log=lambda s: self.detail_log.appendPlainText(s))
        except Exception:
            return 0

    def _show_only_selected(self):
        """只显示当前选中实例的窗口，其它「连接上的」实例保持隐身（没连接的实例不动）。"""
        hwnd = self._instance_hwnd()
        scope = self._ghost_scope_hwnds()
        for h in mumuwindow.instance_windows():
            if h != hwnd and h in scope:
                mumuwindow.set_visible(h, False)
        if hwnd:
            ok = mumuwindow.set_visible(hwnd, True)
            if ok:
                return True
        # 给出可排查的现场：账号名 / serial / 实际扫到的窗口标题 / 隐身范围
        inst = self._selected.inst if self._selected else None
        rows = mumuwindow.instance_window_info()
        titles = "/".join(str(t) for _h, t, _p in rows) or "无"
        try:
            runner = self.runners.get(inst.get("id")) if inst else None
            online = bool(runner and runner.dev.adb.online())
        except Exception:
            online = False
        self.detail_log.appendPlainText(
            "没有找到实例窗口：账号=%s serial=%s adb在线=%s 当前MuMu窗口=[%s] 隐身范围=%d个"
            % (str((inst or {}).get("name") or "-"),
               str((inst or {}).get("serial") or "-"),
               "是" if online else "否", titles, len(scope)))
        return False

    def _apply_ghost(self):
        on = bool(settings.get("ghost_window", True))
        if getattr(self, "btn_ghost", None) is not None:
            if self.btn_ghost.isChecked() != on:
                self.btn_ghost.blockSignals(True)
                self.btn_ghost.setChecked(on)
                self.btn_ghost.blockSignals(False)
            self.btn_ghost.setText("隐身窗口 · 开" if on else "隐身窗口 · 关")
        if hasattr(self, "sw_ghost") and self.sw_ghost.isChecked() != bool(on):
            self.sw_ghost.blockSignals(True)
            self.sw_ghost.setChecked(bool(on))
            self.sw_ghost.blockSignals(False)
        try:
            if on:
                mumuwindow.hide_mumu_windows()
        except Exception:
            pass

    def _toggle_ghost(self, on):
        """开 = 全部隐身；关 = 只显示当前选中的那个实例窗口。"""
        merged = settings.load()
        merged["ghost_window"] = bool(on)
        settings.save(merged)
        if not on and not self._selected:
            # 用户没点账号也想「显示窗口」：自动挑第一个在线实例，别把开关弹回去
            cards = list(getattr(self, "cards", []) or [])
            pick = None
            for card in cards:
                try:
                    runner = self.runners.get(str(card.inst.get("id") or ""))
                    if runner is not None and runner.dev.adb.online():
                        pick = card
                        break
                except Exception:
                    pass
            pick = pick or (cards[0] if cards else None)
            if pick is not None:
                self._select_card(pick)
                self.detail_log.appendPlainText(
                    "未选中账号 → 已自动选中「%s」并显示它的窗口"
                    % (pick.inst.get("name") or pick.inst.get("serial")))
        if not on and not self._selected:
            self.detail_log.appendPlainText("还没有添加实例，先把模拟器账号加进来")
            self.btn_ghost.blockSignals(True)
            self.btn_ghost.setChecked(True)
            self.btn_ghost.blockSignals(False)
            if hasattr(self, "sw_ghost"):
                self.sw_ghost.blockSignals(True)
                self.sw_ghost.setChecked(True)
                self.sw_ghost.blockSignals(False)
            return
        self.btn_ghost.setText("隐身窗口 · 开" if on else "隐身窗口 · 关")
        if hasattr(self, "sw_ghost") and self.sw_ghost.isChecked() != bool(on):
            self.sw_ghost.blockSignals(True)
            self.sw_ghost.setChecked(bool(on))
            self.sw_ghost.blockSignals(False)
        if on:
            n = mumuwindow.hide_mumu_windows()
            self.detail_log.appendPlainText("隐身窗口：已隐藏实例窗口 %d 个" % n)
            return
        if self._show_only_selected():
            name = self._selected.inst.get("name") or self._selected.inst.get("serial")
            self.detail_log.appendPlainText("已显示实例窗口：%s（其它实例仍隐身）" % name)
        else:
            self.detail_log.appendPlainText(
                "这个实例还没有窗口（未启动？）→ 先点「连接」把模拟器拉起来")

    def _refresh_wp_preview(self):
        pm = QPixmap(_wallpaper_path())
        if pm.isNull():
            self.wp_preview.setText("无壁纸")
            return
        self.wp_preview.setPixmap(pm.scaled(self.wp_preview.size(), Qt.KeepAspectRatioByExpanding,
                                            Qt.SmoothTransformation))

    def _choose_wallpaper_quick(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择壁纸图片", "",
                                              "图片 (*.png *.jpg *.jpeg *.webp *.bmp)")
        if not path:
            return
        merged = settings.load()
        merged["wallpaper"] = path
        settings.save(merged)
        self.lb_wp_name.setText(os.path.basename(path))
        self.lb_wall.setText("壁纸: " + os.path.splitext(os.path.basename(path))[0])
        self.bg.set_wallpaper(path)
        self._refresh_wp_preview()
        self._refresh_sys_card()

    def _reset_wallpaper_quick(self):
        merged = settings.load()
        merged["wallpaper"] = ""
        settings.save(merged)
        self.lb_wp_name.setText("默认壁纸")
        self.lb_wall.setText("壁纸: 默认")
        self.bg.set_wallpaper(DEFAULT_WALLPAPER)
        self._refresh_wp_preview()
        self._refresh_sys_card()

    def _save_settings_page(self):
        self.cfg["adb_path"] = self.ed_adb.text().strip()
        for runner in self.runners.values():
            runner.dev.adb.adb_path = self.cfg["adb_path"]
        self._save()
        QMessageBox.information(self, APP_NAME, "设置已保存")

    def _settings(self):
        dlg = SettingsDialog(self, self.cfg)
        if dlg.exec() == QDialog.Accepted:
            self.cfg["adb_path"] = dlg.adb_path()
            merged = settings.load()
            merged.update(dlg.values())
            settings.save(merged)
            self._save()
            self.cb_dev_mode.blockSignals(True)
            self.cb_dev_mode.setChecked(bool(merged.get("dev_mode")))
            self.cb_dev_mode.blockSignals(False)
            self._apply_dev_mode()
            for runner in self.runners.values():
                runner.dev.adb.adb_path = dlg.adb_path()
            self.bg.set_wallpaper(_wallpaper_path())
            self.lb_wall.setText("壁纸: " + _wallpaper_label())
            self.lb_wp_name.setText("默认壁纸" if _wallpaper_label() == "默认"
                                    else os.path.basename(_wallpaper_path()))
            self._refresh_wp_preview()
            self._refresh_sys_card()
            if hasattr(self, "sw_auto"):
                try:
                    self.sw_auto.blockSignals(True)
                    self.sw_auto.setChecked(bool(updater.load_config().get("auto_check", True)))
                    self.sw_auto.blockSignals(False)
                except Exception:
                    pass
            if hasattr(self, "sw_ghost"):
                self.sw_ghost.blockSignals(True)
                self.sw_ghost.setChecked(bool(settings.get("ghost_window", True)))
                self.sw_ghost.blockSignals(False)
            # 自动检查更新开关落到 res/update.json（更新器读它）
            try:
                _u = updater.load_config()
                _u["auto_check"] = bool(merged.get("auto_check_update", True))
                updater.save_config(_u)
            except Exception:
                pass
            # 用户在设置里点了「检查更新」→ 对话框关掉后再发起，避免模态叠模态
            if getattr(dlg, "want_update", False):
                QTimer.singleShot(200, lambda: self.upd_flow.start(manual=True))

    # ---------------- 状态/日志 ----------------
    def _save(self):
        old = list(self.cfg.get("instances") or [])
        new = [card.inst for card in self.cards]
        if old and not new:
            # 防御：账号列表被清空时先留一份备份，避免「实例全没了」无从恢复
            try:
                cfgp = os.path.join(paths.DATA_DIR, "config.json")
                bak = os.path.join(paths.DATA_DIR, "config_backup_%s.json"
                                   % time.strftime("%Y%m%d_%H%M%S"))
                if os.path.exists(cfgp):
                    with open(cfgp, "rb") as f:
                        raw = f.read()
                    with open(bak, "wb") as f:
                        f.write(raw)
                applog.event("账号列表被清空，旧配置已备份：%s"
                             % os.path.basename(bak))
            except Exception:
                pass
        self.cfg["instances"] = new
        save_config(self.cfg)

    def _update_counts(self):
        total = len(self.cards)
        if self._selected:
            inst = self._selected.inst
            sel = len([k for k in (inst.get("tasks") or []) if k in REGISTRY])
            have = len(DAILY_KEYS)
            self.lb_count.setText("已选 %d / %d" % (sel, have))
        else:
            sel, have = 0, len(DAILY_KEYS)
            self.lb_count.setText("已选 0 / 0")
        self.lb_conn.setText("● 实例 %d" % total if total else "未连接")
        self._refresh_task_card(sel, have, total)

    def _refresh_task_card(self, sel=None, total_tasks=None, inst_count=None):
        """右侧「任务配置」卡片：圆环 + 已勾选/未勾选/轮询间隔。"""
        if not hasattr(self, "ring"):
            return
        have = len(DAILY_KEYS) if total_tasks is None else int(total_tasks)
        if sel is None:
            sel = 0
            if self._selected:
                sel = len([k for k in (self._selected.inst.get("tasks") or [])
                           if k in REGISTRY])
        self.ring.setValue(sel, have)
        self.lb_stat_sel.setText("%d 项" % sel)
        self.lb_stat_unsel.setText("%d 项" % max(0, have - sel))
        if inst_count is not None and hasattr(self, "lb_acc_count"):
            self.lb_acc_count.setText("%d 个实例" % inst_count)

    @staticmethod
    def _fmt_due_short(sec):
        """任务行倒计时文案：1:05:20 / 12:30 / 待运行 / 今日已完成。"""
        if sec is None:
            return "今日已完成"
        sec = max(0, int(sec))
        if sec <= 0:
            return "待运行"
        if sec >= 3600:
            return "%d:%02d:%02d" % (sec // 3600, (sec % 3600) // 60, sec % 60)
        return "%d:%02d" % (sec // 60, sec % 60)

    @staticmethod
    def _short(text, n=24):
        s = str(text or "")
        return s if len(s) <= n else s[:n - 1] + "…"

    def _refresh_task_progress(self, force=False):
        """任务页每秒刷新：每项完成情况、明细、轮询倒计时（方案 A 细致化）。"""
        if not hasattr(self, "task_rows"):
            return
        now = time.time()
        if not force and now - getattr(self, "_last_prog_tick", 0) < 1.0:
            return
        # ★ 2026-12-24：窗口隐藏/最小化时没人看，别每秒对 60+ 个控件 unpolish/polish 重算样式
        if not force:
            try:
                if self.isMinimized() or not self.isVisible():
                    return
            except Exception:
                pass
        self._last_prog_tick = now
        from ..core import progress as P
        from ..tasks.plaza import MAIL_DAILY_MAX
        names = dict(TASK_ORDER)
        sel = self._selected
        runner = self.runners.get(sel.inst.get("id")) if sel else None
        serial = sel.inst.get("serial", "") if sel else ""
        prog = P.TaskProgress(serial) if serial else None
        due_map = (task_due_map(serial, self.task_rows.keys(), REGISTRY,
                                runner.task_intervals if runner else None)
                   if serial else {})
        mail_got, mail_items = P.mail_progress(serial) if serial else (0, [])
        cur_task = getattr(runner, "current_task", "") if runner else ""
        done_cnt = 0
        soon = []
        for key, row in self.task_rows.items():
            cb, st, dt = row["cb"], row["state"], row["detail"]
            checked = cb.isChecked()
            info = prog.get(key) if prog else {}
            ok_cnt = int(info.get("ok") or 0)
            last = str(info.get("last") or "")
            due = due_map.get(key)
            if due is None:
                done_cnt += 1
            else:
                soon.append((due, names.get(key, key)))
            if cur_task and names.get(key) == cur_task:
                st.setText("进行中")
                st.setObjectName("ok")
            elif due is None:
                st.setText("今日已完成")
                st.setObjectName("ok")
            elif key == "plaza" and mail_got >= MAIL_DAILY_MAX:
                st.setText("邮箱 %d/%d" % (mail_got, MAIL_DAILY_MAX))
                st.setObjectName("ok")
            elif checked and due is not None and due <= 0:
                st.setText("待运行")
                st.setObjectName("cdwarn")
            elif due is not None:
                st.setText(self._fmt_due_short(due))
                st.setObjectName("cd")
            else:
                st.setText("—")
                st.setObjectName("sub")
            st.style().unpolish(st)
            st.style().polish(st)
            if not serial:
                txt = "选择账号后显示完成情况"
            elif key == "plaza":
                if mail_items:
                    it = mail_items[-1]
                    txt = "邮箱 %d/%d · %s 领「%s」" % (
                        mail_got, MAIL_DAILY_MAX, it.get("t", ""), it.get("name", ""))
                else:
                    txt = "邮箱 %d/%d · 只领勾选礼物" % (mail_got, MAIL_DAILY_MAX)
                if last and "邮箱" not in last and "猫薄荷" not in last:
                    txt = "邮箱 %d/%d · %s" % (mail_got, MAIL_DAILY_MAX, last[:16])
            elif ok_cnt > 0 and last:
                txt = "今日 %d 次 · %s" % (ok_cnt, last)
            elif last:
                txt = last
            else:
                txt = "尚无完成记录"
            dt.setText(self._short(txt, 24))
            dt.setToolTip(txt)
            mini = self.mini_task_rows.get(key) if hasattr(self, "mini_task_rows") else None
            if mini is not None:
                if checked:
                    mst, mobj = st.text(), st.objectName()
                else:
                    mst, mobj = "未勾选", "sub"
                mini["state"].setText(mst)
                mini["state"].setObjectName(mobj)
                mini["state"].style().unpolish(mini["state"])
                mini["state"].style().polish(mini["state"])
                mini["detail"].setText(self._short(txt, 20))
                mini["detail"].setToolTip(txt)
        for key, row in self.task_rows.items():
            on = key == self._form_task_key
            if row["frame"].property("selected") != on:
                row["frame"].setProperty("selected", on)
                row["frame"].style().unpolish(row["frame"])
                row["frame"].style().polish(row["frame"])
        # 账号页任务配置清单：按「轮询时间最接近要做」排序（进行中最前 → 待运行 → 倒计时升序 → 今日已完成 → 未勾选）
        if hasattr(self, "mini_task_lay"):
            orig = {k: i for i, (k, _) in enumerate(TASK_ORDER)}
            def _mkey(k):
                r = self.task_rows.get(k)
                nm = names.get(k, k)
                due = due_map.get(k)
                if cur_task and nm == cur_task:
                    b = -1
                elif r is not None and not r["cb"].isChecked():
                    b = 3
                elif due is None:
                    b = 2
                elif due <= 0:
                    b = 0
                else:
                    b = 1
                return (b, 0 if due is None else max(0, due), orig.get(k, 999))
            order = sorted(self.mini_task_rows.keys(), key=_mkey)
            if order != getattr(self, "_mini_order", None):
                self._mini_order = order
                for k in self.mini_task_rows:
                    self.mini_task_lay.removeWidget(self.mini_task_rows[k]["frame"])
                for i, k in enumerate(order):
                    self.mini_task_lay.insertWidget(i, self.mini_task_rows[k]["frame"])
        sel_n = sum(1 for r in self.task_rows.values() if r["cb"].isChecked())
        soon.sort()
        near = ("最近「%s」%s" % (soon[0][1], self._fmt_due_short(soon[0][0]))
                if soon else "今日任务已跑完")
        self.lb_task_overview.setText("勾选 %d · 今日完成 %d · %s" % (sel_n, done_cnt, near))
        if hasattr(self, "lb_mini_overview"):
            self.lb_mini_overview.setText("今日完成 %d · %s" % (done_cnt, near))
        if hasattr(self, "lb_stat_interval"):
            self.lb_stat_interval.setText(
                self._fmt_due_short(soon[0][0]) if soon else "今日已跑完")
        self._refresh_today_detail(prog, mail_got, mail_items)

    def _refresh_today_detail(self, prog, mail_got, mail_items):
        """中列「今日完成情况」：按所选任务展示每一次明细（含小狗邮箱领取了什么）。"""
        key = self._form_task_key
        if not hasattr(self, "lb_today_detail") or not key:
            return
        from ..tasks.plaza import MAIL_DAILY_MAX
        info = prog.get(key) if prog else {}
        items = info.get("items") or []
        if key == "plaza":
            self.lb_today_count.setText("邮箱 %d/%d" % (mail_got, MAIL_DAILY_MAX))
            if mail_items:
                lines = ["%s  领取「%s」" % (it.get("t", ""), it.get("name", ""))
                         for it in mail_items]
                lines.append("22:00 轮次未领满则兜底领一个")
                self.lb_today_detail.setText("\n".join(lines))
            else:
                self.lb_today_detail.setText(
                    "今日尚未领取邮箱礼物（每天最多 %d 次，只领物品库勾选的）" % MAIL_DAILY_MAX)
            return
        ok_n = int(info.get("ok") or 0)
        fail_n = int(info.get("fail") or 0)
        self.lb_today_count.setText("完成 %d 次" % ok_n if ok_n else "暂无记录")
        if items:
            self.lb_today_detail.setText("\n".join(
                "%s  %s" % (it.get("t", ""), it.get("d", ""))
                for it in reversed(items[-6:])))
        elif fail_n:
            self.lb_today_detail.setText(
                "今日尝试 %d 次，尚未成功；下次轮询会自动重试" % fail_n)
        else:
            self.lb_today_detail.setText("今日尚无完成记录")

    def _refresh_sys_card(self):
        """右侧「系统」卡片：壁纸 / adb / 问题收集 / 授权状态。"""
        if not hasattr(self, "lb_sys_wall"):
            return
        self.lb_sys_wall.setText(_wallpaper_label() or "默认")
        ap = str(self.cfg.get("adb_path") or "")
        bundled = ""
        try:
            bundled = str(getattr(paths, "ADB_BUNDLED", "") or "")
        except Exception:
            bundled = ""
        try:
            if ap and bundled and os.path.normcase(os.path.abspath(ap)) == os.path.normcase(os.path.abspath(bundled)):
                adb_txt = "自带 adb"
            elif "_internal" in ap.lower():
                adb_txt = "自带 adb"
            elif ap:
                adb_txt = os.path.basename(ap)
            else:
                adb_txt = "未设置"
        except Exception:
            adb_txt = "自带 adb"
        self.lb_sys_adb.setText(adb_txt)
        self.lb_sys_issues.setText("已开启")

    def _toggle_auto_check(self, on):
        """全局控制卡片里的「自动检查更新」开关。"""
        merged = settings.load()
        merged["auto_check_update"] = bool(on)
        settings.save(merged)
        try:
            u = updater.load_config()
            u["auto_check"] = bool(on)
            updater.save_config(u)
        except Exception:
            pass
        self.detail_log.appendPlainText(
            "自动检查更新：%s" % ("已开启（发现新版本会弹出更新公告）" if on else "已关闭"))

    def _tick(self):
        online = 0
        running = 0
        for card in self.cards:
            runner = self.runners.get(card.inst.get("id"))
            if runner is None:
                continue
            st = self._state_text(runner, compact=True)
            card.update_state(st)
            if "离线" not in st and "未连接" not in st:
                online += 1
            if runner.busy():
                running += 1
        if self.cards:
            self.lb_conn.setText("● 在线 %d / %d · 运行 %d" % (online, len(self.cards), running))
            if hasattr(self, "lb_acc_count"):
                self.lb_acc_count.setText("%d / %d 在线" % (online, len(self.cards)))
        elif hasattr(self, "lb_acc_count"):
            self.lb_acc_count.setText("0 / 0 在线")
        if self._selected:
            runner = self.runners.get(self._selected.inst.get("id"))
            if runner is not None:
                for line in runner.drain_logs():
                    self.detail_log.appendPlainText(line)
                st = self._state_text(runner)
                if st != getattr(self, "_last_run_st", None):
                    self._last_run_st = st
                    self.lb_run_state.setText("状态：" + st)
                if hasattr(self, "lb_prev_chip"):
                    on = runner.busy()
                    cst = self._state_text(runner, compact=True)
                    key = (on, cst)
                    if key != getattr(self, "_prev_chip_key", None):
                        self._prev_chip_key = key
                        name = "chip" if on else "chipdim"
                        if self.lb_prev_chip.objectName() != name:
                            self.lb_prev_chip.setObjectName(name)
                            self.lb_prev_chip.style().unpolish(self.lb_prev_chip)
                            self.lb_prev_chip.style().polish(self.lb_prev_chip)
                        self.lb_prev_chip.setText(("● " if on else "") + cst)
                # 「全部开始」是全局按钮，不随单个账号忙闲变化（避免看起来像坏了）
                self.btn_pause.setEnabled(runner.busy())
        if hasattr(self, "lb_solo_inst"):
            sinst = self._solo_inst()
            sr = self.runners.get(sinst.get("id")) if sinst else None
            if sr is not None:
                if sr.busy():
                    self.lb_solo_state.setText(self._state_text(sr, compact=True))
                    self._solo_was_busy = True
                elif getattr(self, "_solo_was_busy", False):
                    self.lb_solo_state.setText("单项已结束：" + sr.status)
                    self._solo_was_busy = False
        for fn in list(self.tick_handlers):
            try:
                fn()
            except Exception:
                pass

    @staticmethod
    def _state_text(runner, compact=False):
        """状态栏文案：状态 + 当前任务 + 空闲/广场驻留的最近任务倒计时（每秒刷新）。"""
        st = runner.status
        if runner.current_task:
            st += "：" + runner.current_task
        try:
            cd = runner.idle_countdown_text(compact=compact)
        except Exception:
            cd = ""
        if cd:
            st += ("（%s）" % cd) if compact else (" · " + cd)
        return st

    # ---------------- 托盘 ----------------
    def _show_from_tray(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _quit(self):
        applog.event("退出流程：托盘菜单点击退出")
        self._really_quit = True
        self._stop_all(async_ok=False)   # 退出前同步收尾，别让线程还在点
        applog.event("退出流程：任务已停止")
        self._shutdown_emulators()
        applog.event("退出流程：模拟器已处理")
        if self.tray:
            self.tray.hide()
        self.close()

    def _shutdown_emulators(self):
        """退出辅助时关闭它连接的 MuMu 模拟器（每个实例一次）。"""
        if getattr(self, "_emu_shutdown_done", False):
            return
        self._emu_shutdown_done = True
        serials = []
        for inst in self.cfg.get("instances") or []:
            s = str(inst.get("serial") or "")
            if s and s not in serials:
                serials.append(s)
        for s in serials:
            try:
                mumusdk.stop_instance(s, log=lambda m: None)
            except Exception:
                pass

    def _set_bg_priority(self, bg):
        """挂后台（隐藏/最小化）时把进程降到 BelowNormal，让前台应用优先；恢复显示即还原。

        只影响调度优先级（不降功能、不降任务速度），退出/隐藏都不影响后台挂机。
        """
        try:
            if getattr(self, "_bg_prio", None) == bg:
                return
            self._bg_prio = bg
            import ctypes
            h = ctypes.windll.kernel32.GetCurrentProcess()
            # 0x20 = NORMAL_PRIORITY_CLASS, 0x4000 = BELOW_NORMAL_PRIORITY_CLASS
            ctypes.windll.kernel32.SetPriorityClass(h, 0x4000 if bg else 0x20)
        except Exception:
            pass

    def _sync_preview_timer(self):
        """预览定时器按窗口状态启停：隐藏/最小化停；后台降到 1fps；前台 4fps。"""
        try:
            active = bool(self.isVisible() and not self.isMinimized())
        except Exception:
            active = False
        self._set_bg_priority(not active)
        try:
            if not active:
                if self.preview_timer.isActive():
                    self.preview_timer.stop()
                return
            try:
                on_preview_page = self.preview.isVisible()
            except Exception:
                on_preview_page = True
            if not on_preview_page:
                if self.preview_timer.isActive():
                    self.preview_timer.stop()
                return
            interval = 250 if self.isActiveWindow() else 1000
            if self.preview_timer.interval() != interval:
                self.preview_timer.setInterval(interval)
            if not self.preview_timer.isActive():
                self.preview_timer.start(interval)
        except Exception:
            pass

    def changeEvent(self, event):
        super().changeEvent(event)
        try:
            if event.type() in (QEvent.WindowStateChange, QEvent.ActivationChange):
                self._sync_preview_timer()
                if self.isVisible() and not self.isMinimized():
                    QTimer.singleShot(0, lambda: self._refresh_task_progress(force=True))
        except Exception:
            pass

    def hideEvent(self, event):
        super().hideEvent(event)
        try:
            self._sync_preview_timer()
        except Exception:
            pass

    def showEvent(self, event):
        super().showEvent(event)
        try:
            QTimer.singleShot(0, self._sync_preview_timer)
            QTimer.singleShot(0, lambda: self._refresh_task_progress(force=True))
        except Exception:
            pass
        # 首次显示：整窗 320ms 淡入（之后从托盘点出来不再闪）
        if not getattr(self, "_shown_fade_done", False):
            self._shown_fade_done = True
            try:
                self.setWindowOpacity(0.0)
                self._win_fade = QPropertyAnimation(self, b"windowOpacity", self)
                self._win_fade.setDuration(320)
                self._win_fade.setStartValue(0.0)
                self._win_fade.setEndValue(1.0)
                self._win_fade.setEasingCurve(QEasingCurve.OutCubic)
                self._win_fade.start()
            except Exception:
                try:
                    self.setWindowOpacity(1.0)
                except Exception:
                    pass

    def closeEvent(self, event):
        if self.tray and not self._really_quit:
            applog.event("窗口关闭：最小化到托盘，任务继续运行")
            event.ignore()
            self.hide()
            self.tray.showMessage(APP_NAME, "已最小化到托盘，任务继续在后台运行",
                                  QSystemTrayIcon.Information, 2000)
            return
        applog.event("窗口关闭：真正退出")
        self._stop_all(async_ok=False)
        applog.event("退出流程：任务已停止")
        self._shutdown_emulators()
        applog.event("退出流程：模拟器已处理")
        event.accept()
