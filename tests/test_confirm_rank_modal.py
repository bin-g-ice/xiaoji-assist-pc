# -*- coding: utf-8 -*-
"""2026-12-24 糖果擂台赛「排名变动」弹窗识别回归。

用户提供实机截图 MuMu-20261224-062848-558.png：排名变动弹窗盖在糖果擂台赛
主界面上，居中无 X，只有绿色「确认」按钮。旧逻辑 _on_ca_main 只认左上标题和
右下「挑战」→ 误判 ca_main 直接点「挑战」被弹窗挡住，且 CONFIRM_MODAL_WORDS
不含「排名变动」，dismiss_confirm_modal 也不触发。

直接 `python tests/test_confirm_rank_modal.py` 运行。
"""
import os
import sys

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app.core import nav  # noqa: E402
from app.tasks.candy_arena import CandyArenaTask  # noqa: E402

FIX = os.path.join(ROOT, "tests")


def _img(name):
    p = os.path.join(FIX, name)
    assert os.path.exists(p), "缺少截图夹具 " + p
    return cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_COLOR)


class FakeDev:
    def __init__(self):
        self.taps = []
        self.backs = 0
        self.logs = []

    def tap(self, x, y, src=""):
        self.taps.append((x, y, src))

    def back(self):
        self.backs += 1

    def sleep(self, s):
        pass

    def log(self, msg):
        self.logs.append(msg)


def test_rank_change_modal_detected_and_confirmed():
    im = _img("fixtures_confirm_rank.png")
    assert nav.is_modal(im) is True
    assert nav.confirm_modal_open(im) is True, "排名变动弹窗没被识别"
    assert nav.confirm_modal_open(im, nav.ocr.read_text(im)) is True, "复用 its 也应识别"

    t = CandyArenaTask()
    its = t._ocr(im)
    assert t._classify(im, its) == "confirm", "擂台赛分类应拦下点击，不能误判 ca_main"

    d = FakeDev()
    assert nav.dismiss_confirm_modal(d, im, d.log) is True
    assert len(d.taps) == 1, d.taps
    x, y, src = d.taps[0]
    assert 0.45 <= x <= 0.55 and 0.62 <= y <= 0.76, "应点绿色「确认」按钮：%r" % d.taps
    assert src == "OCR:确认"
    assert any("排名变动" in m for m in d.logs), d.logs


def test_normal_ca_main_not_taken_as_confirm():
    """正常糖果擂台赛主界面不能误判成确认弹窗。"""
    im = _img("fixtures_ca_main.jpg")
    t = CandyArenaTask()
    its = t._ocr(im)
    assert nav.confirm_modal_open(im, its) is False
    assert t._classify(im, its) == "ca_main"


def test_close_any_prefers_back_over_x():
    """用户口径：弹窗优先返回键，不许一直点页面右上 X 关不掉。

    实机教训：06:30~06:37 排名变动弹窗点 @(0.977,0.058) 16 次全无效，返回键即可关。
    """
    im = _img("fixtures_confirm_rank.png")
    # 把确认词临时屏蔽，模拟无确认按钮的普通居中弹窗，验证的是返回键优先级
    old = nav.CONFIRM_MODAL_WORDS
    try:
        nav.CONFIRM_MODAL_WORDS = ()
        d = FakeDev()
        assert nav.close_any(d, im, d.log) == "back"
        assert d.backs == 1 and d.taps == [], "close_any 没优先返回键：%r %r" % (d.backs, d.taps)
    finally:
        nav.CONFIRM_MODAL_WORDS = old

    # 锁死 back_to_main / settle_into_game 也改为返回键优先，不再先 tap_close_x
    src = open(os.path.join(ROOT, "app", "core", "nav.py"), encoding="utf-8").read()
    for marker in ("优先按返回键关闭", "弹窗返回键无效 → 点弹窗自己的 X"):
        assert marker in src, "缺少返回键优先逻辑：" + marker
    i = src.index("def back_to_main(")
    assert "tap_close_x" not in src[i:], "back_to_main 仍可能点页面右上 X"


if __name__ == "__main__":
    import traceback
    tests = (test_rank_change_modal_detected_and_confirmed,
             test_normal_ca_main_not_taken_as_confirm,
             test_close_any_prefers_back_over_x)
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
