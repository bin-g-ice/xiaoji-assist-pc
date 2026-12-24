# -*- coding: utf-8 -*-
"""后台挂机降 CPU：画面内容签名缓存（模板匹配 + OCR 跨帧复用）回归。

约定：
  - 内容相同的不同帧数组（dev.cap 每轮都是新数组）→ 复用上次匹配/OCR 结果；
  - 内容一变（哪怕只改一小块）→ 签名必变 → 必须重算，不能拿旧结果误点。
"""
import os
import sys

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from app.core import vision as V, ocr  # noqa: E402


def _img(seed=0):
    rng = np.random.RandomState(seed)
    img = np.full((1080, 1920, 3), 200, dtype=np.uint8)
    img[100:400, 100:500] = rng.randint(0, 255, (300, 400, 3), dtype=np.uint8)
    return img


def test_match_cache_reuses_same_content_and_recomputes_on_change():
    V.clear_match_cache()
    a = _img(1)
    b = a.copy()                      # 新数组、同内容（模拟下一帧画面没变）
    r1 = V.find_tpl_pos(a, "btn_adv.png", [0.815, 0.855, 0.975, 0.975], 0.0)
    assert len(V._MATCH_CACHE) == 1
    r2 = V.find_tpl_pos(b, "btn_adv.png", [0.815, 0.855, 0.975, 0.975], 0.0)
    assert len(V._MATCH_CACHE) == 1, "同内容新帧应命中缓存，不应新增条目"
    assert abs(r1["score"] - r2["score"]) < 1e-9 and r1["cx"] == r2["cx"]
    # 原地改一小块 → 签名变 → 必须新增缓存条目（重算）
    s1 = V.frame_sig(b)
    b[500:520, 900:920] = 0
    s2 = V.frame_sig(b)
    assert s1 != s2, "局部变化后画面签名必须不同"
    V.find_tpl_pos(b, "btn_adv.png", [0.815, 0.855, 0.975, 0.975], 0.0)
    assert len(V._MATCH_CACHE) == 2, "内容变了还命中旧缓存（会按旧画面误点）"


def test_ocr_cache_cross_frame_by_content():
    ocr.clear_cache()
    a = _img(2)
    b = a.copy()
    k1 = ocr._frame_key(a, None, 1.0, 0.45)
    k2 = ocr._frame_key(b, None, 1.0, 0.45)
    assert k1 == k2, "同内容不同数组应同 key（跨帧复用）"
    b[300:320, 700:760] = 0
    assert ocr._frame_key(b, None, 1.0, 0.45) != k1, "内容变了 key 必须变"


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items())
           if k.startswith("test_") and callable(v)]
    failed = 0
    for fn in fns:
        try:
            fn()
            print("PASS", fn.__name__)
        except Exception as e:
            failed += 1
            print("FAIL", fn.__name__, "::", e)
    print("%d/%d PASS" % (len(fns) - failed, len(fns)))
    sys.exit(1 if failed else 0)
