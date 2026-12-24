# -*- coding: utf-8 -*-
"""游戏异常提示弹窗回归（2026-12-24 用户实机截图）。

弹窗原文：「哎呀！似乎发生了意想不到的问题，请再试试看呢。如果问题依旧，请重启游戏再试一把。」
居中弹窗 + 绿色「确认」@(0.50,0.703)，盖在蛋糕犬结算「游戏结果」页上（右下「离开」仍可见）。

覆盖：
  1. 弹窗被识别（in_main 排除 / net_dialog_open / confirm_modal_open）
  2. dismiss_net_dialog / dismiss_confirm_modal 点的是「确认」按钮而不是正文
  3. dog_party._classify 弹窗帧判 "popup"（不能因为「离开」模板 0.97 命中就判 result）
  4. dog_party.run：先点确认关弹窗，再点一次「离开」，不虚增场次
"""
import os
import sys
import time

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from app.core import nav  # noqa: E402
from app.tasks.dog_party import DogPartyTask  # noqa: E402
import app.tasks.dog_party as dp  # noqa: E402


def _img(name):
    p = os.path.join(ROOT, "tests", name)
    assert os.path.exists(p), "缺少截图夹具 " + name
    return cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_COLOR)


class _FakeDev:
    def __init__(self, frame=None):
        self.taps = []
        self.logs = []
        self.shots = []
        self.frame = frame

    def log(self, m):
        self.logs.append(str(m))

    def sleep(self, s):
        pass

    def cap(self):
        return self.frame

    def tap(self, x, y, src=""):
        self.taps.append((round(x, 3), round(y, 3), src))
        return True

    def save_fail_shot(self, tag, img=None):
        self.shots.append(tag)


def test_err_popup_detected():
    im = _img("fixtures_err_popup.png")
    assert nav.is_modal(im) is True
    assert nav.net_dialog_open(im) is True, "异常提示弹窗没被识别"
    assert nav.confirm_modal_open(im) is True, "确认弹窗通道也应识别"
    assert nav.in_main(im) is False, "弹窗盖着不能当主界面"
    assert nav.in_main_fast(im) is not True


def test_dismiss_err_popup_taps_confirm_button():
    im = _img("fixtures_err_popup.png")
    dev = _FakeDev(im)
    assert nav.dismiss_net_dialog(dev, im, dev.log) is True
    assert len(dev.taps) == 1, dev.taps
    x, y, why = dev.taps[0]
    assert abs(x - 0.50) <= 0.03 and 0.66 <= y <= 0.75, \
        "没点在「确认」按钮上（可能点到正文）：%r" % (dev.taps,)
    assert why == "OCR:确认"
    assert any("提示弹窗" in m and ("意想不到" in m or "重启游戏再试" in m)
               for m in dev.logs), dev.logs

    dev2 = _FakeDev(im)
    assert nav.dismiss_confirm_modal(dev2, im, dev2.log) is True
    assert len(dev2.taps) == 1 and dev2.taps[0][2] == "OCR:确认", dev2.taps


def test_dog_party_classify_popup_not_result():
    pop = _img("fixtures_err_popup.png")
    res = _img(os.path.join("fixtures_dp", "dp_06_result.png"))
    t = DogPartyTask()
    # 弹窗帧：右下「离开」模板仍 0.97 命中，但必须先判成 popup
    assert t._classify(pop) == "popup", "弹窗盖着结算页仍被判成 result"
    # 正常结算页不受影响
    assert t._classify(res) == "result"


def test_dog_party_popup_confirm_then_leave_once():
    """状态机：popup → 点确认 → result → 点一次离开（games=1）→ 活动页票 0 完成。"""
    old = (dp.in_window, dp.next_window_ts, dp.nav.dismiss_net_dialog,
           dp.nav.dismiss_confirm_modal, dp.nav.back_to_main)
    dp.in_window = lambda ts=None: True
    dp.next_window_ts = lambda ts=None: 0
    dp.nav.dismiss_net_dialog = lambda *a, **k: False
    order = []

    def fake_dismiss_confirm(dev, im, log=None):
        order.append("confirm")
        dev.tap(0.50, 0.703, "OCR:确认")
        return True

    dp.nav.dismiss_confirm_modal = fake_dismiss_confirm
    dp.nav.back_to_main = lambda *a, **k: True
    try:
        t = DogPartyTask()
        script = ["popup", "result", "activity", "activity"]
        idx = {"i": 0}

        def fake_classify(im):
            i = idx["i"]
            idx["i"] += 1
            return script[i] if i < len(script) else "unknown"

        t._classify = fake_classify
        t._read_tickets = lambda im: 0
        t._tpl = lambda im, key, thr=0.86: {"score": 1.0, "cx": 0.914, "cy": 0.923}
        dev = _FakeDev("IMG")
        ok = t.run(dev)
        assert ok is True and t.completed_today is True
        srcs = [s for _, _, s in dev.taps]
        assert srcs == ["OCR:确认", "模板:离开结算"], \
            "应先点确认关弹窗，再只点一次离开（不能虚增场次）：%r" % (srcs,)
        assert order == ["confirm"]
        assert dev.shots == []
        assert any("共打 1 场" in m for m in dev.logs), dev.logs
    finally:
        (dp.in_window, dp.next_window_ts, dp.nav.dismiss_net_dialog,
         dp.nav.dismiss_confirm_modal, dp.nav.back_to_main) = old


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
