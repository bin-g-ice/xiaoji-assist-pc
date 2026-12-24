# -*- coding: utf-8 -*-
"""720p 多模板适配回归（老模板保留 + res/720 原生模板，按分辨率择优取最高分）。

夹具为 2026-12-24 真实 1280×720 失败截图：
  - fixtures_720_main.png ：720p 主界面（王国活动 0.773 / 大骚动 0.847 在旧逻辑下失败）
  - fixtures_720_panel.png：720p 王国活动面板（确认 OCR 可读出地底矿山等入口）
"""
import os
import sys

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app.core import nav, ocr, vision as V  # noqa: E402

FIX = os.path.join(ROOT, "tests")


def _img(name):
    p = os.path.join(FIX, name)
    return cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_COLOR)


KEY_TPLS = ("kingdom_event.png", "kingdom_event_side.png", "riot_entry.png",
            "anniv_entry.png", "cookie_event.png", "daily_hook.png")


def test_old_templates_kept_and_720_variants_exist():
    for n in KEY_TPLS:
        assert os.path.isfile(V.res_path(n)), "老模板不能删：%s" % n
        assert V.alt_tpl_name(n) == "720/" + n, n
        assert os.path.isfile(V.res_path("720/" + n)), "缺 720 原生模板：%s" % n
    # 720p 模板必须比老模板尺寸小（原生 720 裁切）
    for n in ("kingdom_event.png", "riot_entry.png"):
        b = V.load_tpl(n)
        a = V.load_tpl("720/" + n)
        assert a.shape[0] < b.shape[0] and a.shape[1] < b.shape[1], n
    assert V.alt_tpl_name("不存在.png") is None


def test_match_candidates_by_resolution():
    im720 = np.zeros((720, 1280, 3), np.uint8)
    c = V.match_candidates(im720, "kingdom_event.png")
    assert c[0][0] == "720/kingdom_event.png" and abs(c[0][1] - 1.0) < 1e-6, c
    assert c[1][0] == "kingdom_event.png" and abs(c[1][1] - 720 / 1080.0) < 1e-6, c
    im1080 = np.zeros((1080, 1920, 3), np.uint8)
    c2 = V.match_candidates(im1080, "kingdom_event.png")
    assert len(c2) == 1 and c2[0][0] == "kingdom_event.png", c2


def test_720_main_entries_now_hit():
    im = _img("fixtures_720_main.png")
    assert im.shape[:2] == (720, 1280)
    V.clear_match_cache()
    p = V.find_tpl_pos(im, "kingdom_event.png", [0.05, 0.80, 0.35, 1.0], 0.78)
    assert p["score"] >= 0.78, "720p 王国活动模板应命中：%r" % p
    assert 0.10 < p["cx"] < 0.28 and p["cy"] > 0.88, p
    V.clear_match_cache()
    r = V.find_tpl_pos(im, "riot_entry.png", [0.86, 0.27, 1.00, 0.45], 0.80)
    assert r["score"] >= 0.80, "720p 大骚动入口模板应命中：%r" % r
    V.clear_match_cache()
    assert nav.in_main(im) is True


def test_720_panel_ocr_entries():
    im = _img("fixtures_720_panel.png")
    texts = " ".join(it["text"] for it in ocr.read_text(im))
    assert "王国活动" in texts
    assert "地底矿山" in texts or "矿山" in texts
    assert "研究室" in texts and "海上贸易中心" in texts


class _FakeDev:
    def __init__(self, img):
        self.img = img
        self.taps = []
        self.logs = []
        self.serial = "127.0.0.1:16416"

    def cap(self):
        return self.img

    def tap(self, x, y, why="", *a, **k):
        self.taps.append((round(float(x), 3), round(float(y), 3), why))

    def sleep(self, s):
        pass

    def log(self, m):
        self.logs.append(m)


def test_tap_kingdom_event_uses_template_on_720_main():
    dev = _FakeDev(_img("fixtures_720_main.png"))
    V.clear_match_cache()
    p = nav.tap_kingdom_event(dev)
    assert p is not None, dev.logs
    assert dev.taps, "应产生一次点击"
    x, y, why = dev.taps[0]
    assert "模板:王国活动" in why, dev.taps
    assert 0.10 < x < 0.28 and y > 0.88, dev.taps


def test_tap_kingdom_event_ocr_prefers_bottom_and_never_left_on_main():
    """模板失配时 OCR 兜底：底部「王国活动」优先；主界面上绝不点左侧「活动」。"""
    im = np.zeros((720, 1280, 3), np.uint8)
    orig_pos = V.find_tpl_pos
    orig_read = ocr.read_text
    orig_fast = nav.in_main_fast
    try:
        V.find_tpl_pos = lambda *a, **k: {"score": 0.0, "cx": 0.0, "cy": 0.0}
        ocr.read_text = lambda *a, **k: [
            {"text": "活动", "cx": 0.044, "cy": 0.408, "x0": 0.02, "x1": 0.07,
             "y0": 0.39, "y1": 0.43},
            {"text": "王国活动", "cx": 0.164, "cy": 0.956, "x0": 0.12, "x1": 0.21,
             "y0": 0.94, "y1": 0.97},
        ]
        nav.in_main_fast = lambda img: True
        dev = _FakeDev(im)
        p = nav.tap_kingdom_event(dev)
        assert p is not None and dev.taps, dev.logs
        assert "王国活动" in dev.taps[0][2], dev.taps
        assert dev.taps[0][0] > 0.10, "不能点左侧「活动」：%r" % (dev.taps,)
        # 只有左侧「活动」时（主界面）宁可不点
        ocr.read_text = lambda *a, **k: [
            {"text": "活动", "cx": 0.044, "cy": 0.408, "x0": 0.02, "x1": 0.07,
             "y0": 0.39, "y1": 0.43},
        ]
        dev2 = _FakeDev(im)
        p2 = nav.tap_kingdom_event(dev2)
        assert p2 is None, "主界面不应拿左侧「活动」顶替王国活动"
        assert dev2.taps == [], dev2.taps
    finally:
        V.find_tpl_pos = orig_pos
        ocr.read_text = orig_read
        nav.in_main_fast = orig_fast


def test_is_plaza_not_fooled_by_main_and_side_template_not_used():
    """★ 2026-12-25：主街 in_main_fast=True 但 is_plaza 必须仍为 False
    （tap_cookie_event 在主街靠它放行生产入口）；王国活动入口直接走底部模板、
    不点左侧侧栏「活动」。
    """
    im = _img("fixtures_720_main.png")
    assert nav.is_plaza(im) is False, "主街不能判成中央广场（否则生产入口失效）"
    assert nav.in_main_fast(im) is True

    calls = []

    class D:
        def cap(self):
            return im

        def tap(self, x, y, why=""):
            calls.append((x, y, why))

        def sleep(self, s):
            pass

    nav.tap_kingdom_event(D(), im)
    assert calls and "模板:王国活动" in calls[0][2], calls
    assert not any("侧栏" in c[2] for c in calls), calls


def test_main_street_production_entry_still_clickable_1080():
    """实机回归（v1.5.62 07:13 生产失败截屏）：1080p 主街上
    is_plaza=False 且 tap_cookie_event 必须命中「饼干活动」入口。"""
    im = _img("fixtures_main_production_1080.png")
    assert im is not None
    assert nav.is_plaza(im) is False
    assert nav.in_main_fast(im) is True
    calls = []

    class D:
        def cap(self):
            return im

        def tap(self, x, y, why=""):
            calls.append((x, y, why))

        def sleep(self, s):
            pass

        def log(self, m):
            pass

    p = nav.tap_cookie_event(D(), im)
    assert p is not None and calls, "主街必须能认出饼干活动入口"
    assert "饼干活动" in calls[0][2], calls
    nav.tap_kingdom_event(D(), im)
    assert any("模板:王国活动" in c[2] and c[1] > 0.88 for c in calls), calls
    assert not any("侧栏" in c[2] for c in calls), calls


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
