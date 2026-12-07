# -*- coding: utf-8 -*-
"""真实桌面启动面板 2.5 秒后自动退出（验证 UI 无异常）。"""
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from app.ui.main_window import MainWindow
from app.ui.theme import apply_theme


def main():
    app = QApplication(sys.argv)
    apply_theme(app)
    win = MainWindow()
    win.show()

    def grab_accounts():
        win.grab().save(os.path.join(BASE, "tools", "_ui_shot.png"))

    def grab_tasks():
        win.btn_nav_task.setChecked(True)
        win.stack.setCurrentIndex(1)
        win._show_task_desc("wish", "许愿树")
        QTimer.singleShot(250, lambda: win.grab().save(os.path.join(BASE, "tools", "_ui_shot_tasks.png")))
        QTimer.singleShot(450, lambda: win._show_task_desc("bounty", "每日悬赏"))
        QTimer.singleShot(650, lambda: win.grab().save(os.path.join(BASE, "tools", "_ui_shot_bounty.png")))
        QTimer.singleShot(850, lambda: win._show_task_desc("trade", "海上贸易中心"))
        QTimer.singleShot(1050, lambda: win.grab().save(os.path.join(BASE, "tools", "_ui_shot_trade.png")))

    def grab_settings():
        win.btn_nav_set.setChecked(True)
        win.stack.setCurrentIndex(2)
        QTimer.singleShot(250, lambda: win.grab().save(os.path.join(BASE, "tools", "_ui_shot_settings.png")))

    def grab_combo():
        win.cb_test.showPopup()
        QTimer.singleShot(350, lambda: app.primaryScreen().grabWindow(0).save(
            os.path.join(BASE, "tools", "_ui_shot_combo.png")))
        QTimer.singleShot(700, win.cb_test.hidePopup)

    def exit_no_emu():
        # 冒烟测试不关闭用户的模拟器（正式退出才会自动关）
        win._emu_shutdown_done = True
        win._quit()

    QTimer.singleShot(800, grab_combo)
    QTimer.singleShot(1400, grab_accounts)
    QTimer.singleShot(1800, grab_tasks)
    QTimer.singleShot(3100, grab_settings)
    QTimer.singleShot(4200, exit_no_emu)
    app.exec()


if __name__ == "__main__":
    main()
