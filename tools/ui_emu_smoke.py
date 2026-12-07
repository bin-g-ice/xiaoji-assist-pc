# -*- coding: utf-8 -*-
"""模拟器实例管理对话框冒烟：加载实例列表并截图。"""
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from app.ui.emulator_dialog import EmulatorDialog
from app.ui.main_window import STYLE
from app.ui.theme import apply_theme

MGR = r"F:\MuMuPlayer\nx_main\MuMuManager.exe"


def main():
    app = QApplication(sys.argv)
    apply_theme(app)
    dlg = EmulatorDialog(None, MGR, "127.0.0.1:16448", lambda s: print("start", s))
    dlg.setStyleSheet(STYLE)
    dlg.show()

    def grab():
        dlg.grab().save(os.path.join(BASE, "tools", "_ui_emu.png"))

    QTimer.singleShot(1500, grab)
    QTimer.singleShot(3000, dlg.close)
    app.exec()


if __name__ == "__main__":
    main()
