# -*- coding: utf-8 -*-
"""许愿树「道具不足」弹窗判据回归测试（2026-12-15）。

线上事故：04:01:24–04:02:11 连点右上角 X 9 次关不掉道具不足弹窗。
根因：原判据要求 OCR 同时读到「不足」+「购买/立即」，漏一个就判不出，
      退回 tap_close_x 只点右上角（弹窗自己的 X 在中上部），且每次返回
      「成功」→ 静默失败、连失败截图都没有。

本测试锁住：单词「道具不足」即可判、悬浮日志自指不误判、别处「不足」不误判。
把判据改回「必须同时两个词」时 test_single_keyword_detects 必须变红。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
from app.tasks.wish import WishTask
from app.core import ocr

IMG = np.zeros((1080, 1920, 3), dtype=np.uint8)


def item(text, cx, cy):
    return {"text": text, "score": 0.9, "cx": cx, "cy": cy,
            "x0": cx - 0.05, "y0": cy - 0.02, "x1": cx + 0.05, "y1": cy + 0.02}


def run(items, monkeypatch=None):
    """用假 OCR 结果驱动判据（不依赖真机截图）。"""
    task = WishTask()
    original = ocr.read_text
    ocr.read_text = lambda img, *a, **k: items
    try:
        return task._shortage_open(IMG)
    finally:
        ocr.read_text = original


def test_single_keyword_detects():
    """★ 事故回归：只 OCR 到「以下道具不足」、没读到「立即购买」也必须判出。"""
    assert run([item("以下道具不足", 0.50, 0.40)]), (
        "单词「以下道具不足」必须判为弹窗，否则又会漏判退回点右上角 X")


def test_shortage_word_in_dialog_area():
    """「不足」单字在弹窗中上部也算。"""
    assert run([item("不足", 0.52, 0.45)])


def test_floaty_log_not_mistaken():
    """左下角悬浮日志里的「不足」不能自指误判（会把日志当弹窗）。"""
    assert not run([item("不足", 0.20, 0.90)]), (
        "悬浮日志区的文字不能触发判据")


def test_unrelated_shortage_not_mistaken():
    """别处的「不足」（体力等）在角落，不应误判为道具不足弹窗。"""
    assert not run([item("体力不足", 0.90, 0.30)])


def test_no_text_returns_false():
    assert not run([])


def test_wish_source_has_delivery_guard():
    """2026-12-20：交付点击前查绿键、点后 sleep、整批后验数字变化，防同秒连点被吞。"""
    import inspect
    from app.tasks import wish as W
    src = inspect.getsource(W.WishTask)
    assert "dev.sleep(1.1)" in src, "交付点击后必须有等待，防游戏动画未结束吞点击"
    assert "交付按钮已变灰" in src, "交付点击前必须确认按钮仍是绿色"
    assert "交付后数字没变" in src, "整批交付后必须验证数字是否变化"


if __name__ == "__main__":
    test_single_keyword_detects()
    print("PASS single_keyword_detects")
    test_shortage_word_in_dialog_area()
    print("PASS shortage_word_in_dialog_area")
    test_wish_source_has_delivery_guard()
    print("PASS wish_source_has_delivery_guard")
    test_floaty_log_not_mistaken()
    print("PASS floaty_log_not_mistaken")
    test_unrelated_shortage_not_mistaken()
    print("PASS unrelated_shortage_not_mistaken")
    test_no_text_returns_false()
    print("PASS no_text_returns_false")
    print("ALL PASS")
