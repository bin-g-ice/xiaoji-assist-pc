# -*- coding: utf-8 -*-
"""验证面板预览点击 → adb tap 链路（offscreen）。"""
import os
import sys
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app.ui.main_window import MainWindow
from app.ui.theme import apply_theme


def pump(app, sec):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        time.sleep(0.05)


def main():
    app = QApplication(sys.argv)
    apply_theme(app)
    win = MainWindow()
    win.show()
    pump(app, 0.5)
    if not win.cards:
        print("no instance")
        return
    win._select_card(win.cards[0])
    deadline = time.time() + 10
    while time.time() < deadline and win.preview._pm is None:
        pump(app, 0.2)
    print("pm loaded:", win.preview._pm is not None,
          "rect:", win.preview._draw_rect, "size:", win.preview.width(), win.preview.height())
    x0, y0, w, h = win.preview._draw_rect
    if w <= 0:
        print("no draw rect, click aborted")
    else:
        QTest.mouseClick(win.preview, Qt.LeftButton, Qt.NoModifier,
                         QPoint(x0 + w // 2, y0 + h // 2))
        pump(app, 1.5)
    runner = win.runners.get(win.cards[0].inst.get("id"))
    print("--- runner logs tail ---")
    print("\n".join(list(runner.logs)[-6:]) if runner else "no runner")
    print("--- detail log tail ---")
    print(win.detail_log.toPlainText()[-500:])
    win._really_quit = True
    win.close()


if __name__ == "__main__":
    main()
