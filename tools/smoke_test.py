# -*- coding: utf-8 -*-
"""离线冒烟测试：识别库（合成图命中/缩放）+ OCR + 面板创建（offscreen）。"""
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

import cv2
import numpy as np

from app.core import vision as V
from app.core import ocr


def test_tpl():
    img = np.zeros((1080, 1920, 3), np.uint8)
    tpl = V.load_tpl("gacha_entry.png")
    assert tpl is not None, "gacha_entry.png 缺失"
    h, w = tpl.shape[:2]
    cx, cy = int(0.54 * 1920), int(0.93 * 1080)
    img[cy - h // 2:cy - h // 2 + h, cx - w // 2:cx - w // 2 + w] = tpl
    p = V.find_tpl_pos(img, "gacha_entry.png", [0.470, 0.860, 0.610, 1.000], 0.80)
    print("1080p 合成命中: score=%.3f cx=%.3f cy=%.3f" % (p["score"], p["cx"], p["cy"]))
    assert p["score"] > 0.95 and abs(p["cx"] - 0.54) < 0.02 and abs(p["cy"] - 0.93) < 0.02

    small = cv2.resize(img, (1280, 720), interpolation=cv2.INTER_AREA)
    p2 = V.find_tpl_pos(small, "gacha_entry.png", [0.470, 0.860, 0.610, 1.000], 0.80)
    print("720p 缩放命中: score=%.3f cx=%.3f cy=%.3f" % (p2["score"], p2["cx"], p2["cy"]))
    assert p2["score"] > 0.90 and abs(p2["cx"] - 0.54) < 0.02


def test_color():
    img = np.zeros((1080, 1920, 3), np.uint8)
    img[:, :] = (0, 0, 0)
    img[500:700, 800:1100] = (0xdf, 0xa6, 0x0d)  # BGR #0da6df
    c = V.color_point(img, "#0da6df", 55, [0.25, 0.30, 0.72, 1.0])
    print("颜色点: n=%d cx=%.3f cy=%.3f" % (c["n"], c["cx"], c["cy"]))
    assert c and c["n"] > 1000 and abs(c["cx"] - 0.494) < 0.02 and abs(c["cy"] - 0.555) < 0.02


def test_ocr():
    tpl = V.load_tpl("pass_entry.png")
    assert tpl is not None
    items = ocr.read_text(tpl)
    print("OCR items:", [(it["text"], round(it["score"], 2)) for it in items])
    assert any("王国" in it["text"] or "通行证" in it["text"] for it in items), items


def test_ui():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from app.ui.main_window import MainWindow
    app = QApplication.instance() or QApplication(sys.argv)
    win = MainWindow()
    win.show()
    app.processEvents()
    n = len(win.cards)
    win._really_quit = True
    win.close()
    print("面板创建 OK，实例卡片 %d 个" % n)
    assert n >= 1


if __name__ == "__main__":
    test_tpl()
    test_color()
    test_ocr()
    test_ui()
    print("SMOKE OK")
