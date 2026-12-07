# -*- coding: utf-8 -*-
"""验证模拟器实例对话框的「推荐配置一键创建」流程（offscreen）。"""
import os
import sys
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
# 注意：不能设置 QT_QPA_PLATFORM=offscreen——mumu-cli.exe 也是 Qt 程序，
# 继承该变量会挂起不返回，导致实例列表为空、误判索引。

from PySide6.QtWidgets import QApplication

from app.ui.emulator_dialog import EmulatorDialog
from app.ui.theme import apply_theme

MGR = r"F:\MuMuPlayer\nx_main\MuMuManager.exe"


def main():
    app = QApplication(sys.argv)
    apply_theme(app)
    msgs = []
    dlg = EmulatorDialog(None, MGR, "127.0.0.1:16448", lambda s: None)
    dlg.created.connect(lambda m: msgs.append(m))
    dlg.show()
    dlg._create_instance(True)
    end = time.time() + 60
    while time.time() < end and not msgs:
        app.processEvents()
        time.sleep(0.1)
    print("created msg:", msgs)
    print("status:", dlg.lb_status.text())
    print("rows:", [(r.get("index"), r.get("name")) for r in dlg.rows])
    dlg.close()


if __name__ == "__main__":
    main()
