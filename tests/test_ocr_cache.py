# -*- coding: utf-8 -*-
"""OCR 帧级缓存回归测试（2026-12-15 竞技场提速）。

假设：同一张图+同一区域+同一 scale 在 0.4s 内复用 OCR 结果，
      内容变化必须重算，不同 box/scale 不能串。
把假设写错（比如去掉内容采样、或不区分 box）时下面测试必须红。
"""
import sys
import time
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
from app.core import ocr


def make_img(seed=0):
    """造一张确定性的伪截图（不依赖外部图片，打包后也能跑）。"""
    rng = np.random.RandomState(seed)
    # 大面积纯色 + 噪声块，模拟游戏界面
    img = np.full((1080, 1920, 3), 220, dtype=np.uint8)
    img[100:400, 100:500] = rng.randint(0, 255, (300, 400, 3), dtype=np.uint8)
    img[600:900, 1200:1700] = rng.randint(0, 255, (300, 500, 3), dtype=np.uint8)
    return img


def test_same_frame_uses_cache():
    ocr.clear_cache()
    img = make_img(1)
    t0 = time.time()
    a = ocr.read_text(img)
    t1 = time.time()
    b = ocr.read_text(img)
    t2 = time.time()
    assert a == b, "同一帧两次 OCR 结果必须一致"
    # 第二次必须明显更快（走缓存）。即便第一次极快也不该比第二次慢很多。
    first = t1 - t0
    second = t2 - t1
    assert second < first * 0.5 + 0.02, (
        "第二次应走缓存变快，first=%.3fs second=%.3fs" % (first, second))


def test_content_change_forces_recompute():
    """同一块内存、局部内容变了，key 必须变——去掉降采样签名这条会红。"""
    ocr.clear_cache()
    img = make_img(2)
    k1 = ocr._frame_key(img, None, 1.0, 0.45)
    # 原地改一个小区域（模拟按钮出现/消失），内存地址不变
    img[500:520, 900:920] = 0
    k2 = ocr._frame_key(img, None, 1.0, 0.45)
    assert k1 != k2, "同一内存地址但内容局部变化，key 必须不同（防误用旧帧）"


def test_key_distinguishes_box_and_scale():
    """不同 box/scale 的 key 必须不同，否则会把局部结果当全屏用。"""
    ocr.clear_cache()
    img = make_img(3)
    k_full = ocr._frame_key(img, None, 1.0, 0.45)
    k_box = ocr._frame_key(img, [0.2, 0.2, 0.8, 0.8], 1.0, 0.45)
    k_scale = ocr._frame_key(img, None, 2.0, 0.45)
    assert k_full != k_box, "不同 box 必须不同 key"
    assert k_full != k_scale, "不同 scale 必须不同 key"
    assert k_full == ocr._frame_key(img, None, 1.0, 0.45), "同参数必须同 key"


def test_cache_returns_copy():
    """缓存返回的对象被调用方修改不能污染缓存。"""
    ocr.clear_cache()
    img = make_img(4)
    a = ocr.read_text(img)
    if a:
        a[0]["text"] = "___TAMPERED___"
    b = ocr.read_text(img)
    assert all(it["text"] != "___TAMPERED___" for it in b), (
        "调用方改返回值不能污染缓存")


if __name__ == "__main__":
    test_same_frame_uses_cache()
    print("PASS same_frame_uses_cache")
    test_content_change_forces_recompute()
    print("PASS content_change_forces_recompute")
    test_key_distinguishes_box_and_scale()
    print("PASS key_distinguishes_box_and_scale")
    test_cache_returns_copy()
    print("PASS cache_returns_copy")
    print("ALL PASS")
