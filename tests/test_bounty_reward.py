# -*- coding: utf-8 -*-
"""2026-12-22 回归：悬赏金自选最少持有量（技能粉末 8 项 / 砂糖结晶 4 项）。"""
import os
import sys

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app.core import vision as V
from app.tasks.bounty import (BountyTask, HOLD_POWDER_SLOTS, HOLD_SUGAR_SLOTS,
                              SEL_POWDER_SLOTS, SEL_SUGAR_SLOTS, SWITCH_BOX)

FIX = os.path.dirname(os.path.abspath(__file__))


def _img(name):
    return cv2.imdecode(np.fromfile(os.path.join(FIX, name), dtype=np.uint8), 1)


def test_powder_counts_and_min_slot():
    task = BountyTask()
    img = _img("fixtures_bounty_powder_hold.png")
    vals = task._read_counts(img, HOLD_POWDER_SLOTS, [0.33, 0.44, 0.67, 0.70])
    assert vals == [4088, 2233, 893, 3835, 3127, 1083, 1128, 4089], vals
    mi, slot = task._min_slot(vals, SEL_POWDER_SLOTS)
    assert mi == 2 and slot == SEL_POWDER_SLOTS[2], (mi, slot)
    # 第 1 个「?」默认项不参与计数：最少项 = 弹窗第 3 个「星」图标
    assert abs(slot[0] - 0.587) < 0.001 and abs(slot[1] - 0.390) < 0.001, slot
    print("PASS powder counts/min")


def test_sugar_counts_and_min_slot():
    task = BountyTask()
    img = _img("fixtures_bounty_sugar_hold.png")
    vals = task._read_counts(img, HOLD_SUGAR_SLOTS, [0.33, 0.66, 0.67, 0.75])
    assert vals == [8244, 7482, 2786, 3044], vals
    mi, slot = task._min_slot(vals, SEL_SUGAR_SLOTS)
    assert mi == 2 and slot == SEL_SUGAR_SLOTS[2], (mi, slot)
    assert abs(slot[0] - 0.587) < 0.001, slot
    print("PASS sugar counts/min")


def test_switch_button_template():
    pre = _img("fixtures_bounty_prep.png")
    main = _img("fixtures_bounty_main.png")
    p = V.find_tpl_pos(pre, "bounty_switch.png", SWITCH_BOX, 0.72)
    assert p["score"] >= 0.90, p
    assert abs(p["cx"] - 0.880) < 0.01 and abs(p["cy"] - 0.596) < 0.01, p
    q = V.find_tpl_pos(main, "bounty_switch.png", SWITCH_BOX, 0.72)
    assert q["score"] < 0.72, q
    print("PASS switch template")


class _FlowDev:
    def __init__(self):
        self.state = "prep"
        self.taps = []
        self.logs = []
        self.swipes = []
        self.imgs = {
            "prep": _img("fixtures_bounty_prep.png"),
            "hold": _img("fixtures_bounty_powder_hold.png"),
            "pick": _img("fixtures_bounty_powder_pick.png"),
        }

    def cap(self):
        return self.imgs[self.state]

    def log(self, s):
        self.logs.append(s)

    def sleep(self, _s):
        pass

    def swipe(self, *a, **k):
        self.swipes.append((a, k))

    def tap(self, x, y, why=""):
        self.taps.append((x, y, why))
        if why.startswith("OCR:持有悬赏金数量"):
            self.state = "hold"
        elif why.startswith("OCR:关闭持有悬赏金"):
            self.state = "prep"
        elif why.startswith("模板:悬赏金清单切换"):
            self.state = "pick"
        elif why.startswith("OCR:选择悬赏金"):
            self.state = "prep"


def test_pick_least_reward_flow():
    task = BountyTask()
    dev = _FlowDev()
    assert task._pick_least_reward(dev, "技能粉末") is True
    assert dev.state == "prep", dev.state
    icon_taps = [t for t in dev.taps if t[2].startswith("图色:选择最少悬赏金")]
    assert icon_taps and abs(icon_taps[0][0] - 0.587) < 0.001 and abs(icon_taps[0][1] - 0.390) < 0.001, dev.taps
    assert any(t[2] == "OCR:选择悬赏金" for t in dev.taps), dev.taps
    assert any("选最少的第 3 个 893" in s for s in dev.logs), dev.logs
    print("PASS reward pick flow")


if __name__ == "__main__":
    test_powder_counts_and_min_slot()
    test_sugar_counts_and_min_slot()
    test_switch_button_template()
    test_pick_least_reward_flow()
    print("ALL BOUNTY REWARD TESTS PASSED")
