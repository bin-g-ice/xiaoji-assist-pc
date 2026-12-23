# -*- coding: utf-8 -*-
"""2026-12-24 星星塔地图滑动提速回归。

旧版每滑一屏对同一帧做 4 次全屏 OCR（_map_scroll 入口 _classify(pre)、
_gswipe 内 _classify(pre)、滑动后 _classify(cur)、_scan_tower 下一轮 _ocr(cur)），
外加固定睡 1.1/1.5s，扫完整塔要 2~3 分钟。

新版：
  - pre_its / _last_map_its 按帧复用 OCR，每屏只做 1 次全屏 OCR；
  - 0.22s 轮询「画面已移动且停稳」即走，不再固定长睡；
  - 安全闸 _gswipe 与滑动生效校验全部保留。

直接 `python tests/test_star_tower_scroll_speed.py` 运行。
"""
import os
import sys

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app.tasks.star_tower import StarTowerTask  # noqa: E402

FIX = os.path.join(ROOT, "tests")


def _img(name):
    p = os.path.join(FIX, name)
    assert os.path.exists(p), "缺少截图夹具 " + p
    return cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_COLOR)


def test_map_scroll_reuses_ocr_and_polls():
    """滑一屏只做 1 次 OCR，按 0.22s 轮询停稳即返回，不固定睡 1.1s。"""
    t = StarTowerTask()
    a = _img("fixtures_st_map_tj109.png")
    b = _img("fixtures_st_map_tj.jpg")
    ocr_calls = []
    t._ocr = lambda im, box=None, scale=1.0: (ocr_calls.append(im), [])[1]
    t._classify = lambda im, its=None: "map"

    class Dev:
        def __init__(self):
            self.cur = a
            self.swipes = 0
            self.sleeps = []

        def cap(self):
            return self.cur

        def sleep(self, s):
            self.sleeps.append(s)

        def swipe(self, *args, **kwargs):
            self.swipes += 1
            self.cur = b

    d = Dev()
    out = t._map_scroll(d, print, "up", "测试提速",
                        pre_its=[{"text": "铁匠塔第109层"}], pre_state="map")
    assert out is b
    assert d.swipes == 1 and t._last_scroll_moved is True
    assert len(ocr_calls) == 1, "每滑一屏只应 OCR 一次，实际 %d 次" % len(ocr_calls)
    assert ocr_calls[0] is b, "OCR 应作用在滑动后的最终帧"
    assert d.sleeps and max(d.sleeps) <= 0.25, "仍是旧版固定长睡：%r" % d.sleeps
    assert sum(d.sleeps) <= 0.9, "滑动等待过长：%r" % d.sleeps
    assert t._last_map_its == [] and t._last_map_state == "map"


def test_map_scroll_stall_retries_without_extra_ocr():
    """滑动失效补滑时复用当前帧 OCR，不重复识别。"""
    t = StarTowerTask()
    a = _img("fixtures_st_map_tj109.png")
    b = _img("fixtures_st_map_tj.jpg")
    ocr_calls = []
    t._ocr = lambda im, box=None, scale=1.0: (ocr_calls.append(im), [])[1]
    t._classify = lambda im, its=None: "map"

    class Dev:
        def __init__(self):
            self.cur = a
            self.swipes = 0

        def cap(self):
            return self.cur

        def sleep(self, s):
            pass

        def swipe(self, *args, **kwargs):
            self.swipes += 1
            if self.swipes >= 2:
                self.cur = b

    d = Dev()
    out = t._map_scroll(d, print, "up", "测试补滑提速")
    assert out is b and d.swipes == 2 and t._last_scroll_moved is True
    assert len(ocr_calls) == 2, "补滑前后各 1 次 OCR，实际 %d 次" % len(ocr_calls)


if __name__ == "__main__":
    import traceback
    tests = (test_map_scroll_reuses_ocr_and_polls,
             test_map_scroll_stall_retries_without_extra_ocr)
    ok = 0
    for fn in tests:
        try:
            fn()
            print("[PASS]", fn.__name__)
            ok += 1
        except Exception:
            print("[FAIL]", fn.__name__)
            traceback.print_exc()
    print("通过 %d/%d" % (ok, len(tests)))
    sys.exit(0 if ok == len(tests) else 1)
