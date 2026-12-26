# -*- coding: utf-8 -*-
"""2026-12-21 回归：居中弹窗 X 优先 + 失败截图按画面去重 + 矿山战斗空状态。"""
import os
import sys
import tempfile
import types

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app.core import device as DEV
from app.core import nav
from app.tasks.mine import MineTask


def _read(path):
    return cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)


def test_modal_x_preferred():
    img = _read(os.path.join(ROOT, "tests", "fixtures_modal_chest.png"))
    assert nav.is_modal(img)
    p = nav.find_x(img)
    # 弹窗自己的 X 在 (0.763, 0.094)，页面 X 在 (0.977, 0.058)
    assert 0.70 < p["cx"] < 0.82 and 0.05 < p["cy"] < 0.14, p
    assert p.get("src") == "modalX", p
    print("PASS modal X preferred")


def test_fail_shot_dedupe_by_image():
    old_dir = DEV.FAILS_DIR
    d = tempfile.mkdtemp(prefix="xj_failshot_")
    DEV.FAILS_DIR = d
    logs = []
    dev = DEV.Device("127.0.0.1:41999", logger=lambda s: logs.append(s))
    img = np.full((1080, 1920, 3), 60, dtype=np.uint8)
    img[200:800, 300:1500] = (120, 180, 220)
    dev.cap = lambda: img
    p1 = dev.save_fail_shot("rg_unknown")
    p2 = dev.save_fail_shot("task_rift_guardian")
    dev._frame = img
    p3 = dev.save_fail_shot("task_yanshi")
    DEV.FAILS_DIR = old_dir
    assert p1 and p2 is None and p3 is None, (p1, p2, p3)
    shots = [f for root, _dirs, files in os.walk(d)
             for f in files if f.lower().endswith(".png")]
    assert len(shots) == 1, shots
    assert any("跳过重复保存" in s for s in logs), logs
    print("PASS fail shot dedupe")


class _MineDev:
    def __init__(self, img):
        self.img = img
        self.logs = []
        self.taps = []

    def cap(self):
        return self.img

    def log(self, s):
        self.logs.append(s)

    def sleep(self, _s):
        pass

    def tap(self, *a, **k):
        self.taps.append((a, k))


def test_mine_battle_empty_is_skip():
    m = MineTask()
    img = np.full((1080, 1920, 3), 80, dtype=np.uint8)
    dev = _MineDev(img)
    m._hit_tpl = lambda *a, **k: None
    m._word_hit = lambda *a, **k: None
    assert m._run_battle(dev) == "skip", dev.logs
    assert any("正常空状态" in s for s in dev.logs), dev.logs

    # 点了入口、画面仍在矿山主界面 → 也算空状态，不刷失败图
    dev2 = _MineDev(img)
    m._hit_tpl = lambda *a, **k: {"cx": 0.94, "cy": 0.73, "score": 0.9}
    m._word_hit = lambda *a, **k: None
    m._battle_panel_open = lambda im: False
    m._in_mine = lambda im: True
    m._ensure_mine_main = lambda dev, n=3: True
    assert m._run_battle(dev2) == "skip", dev2.logs
    assert any("仍在矿山主界面" in s for s in dev2.logs), dev2.logs
    print("PASS mine battle empty skip")


def test_confirm_modal_without_x():
    """★ 2026-12-22：通行证「自选宝箱已移动至仓库，请在仓库里确认」无 X 弹窗要点确认。"""
    import cv2
    import os
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                     "fixtures_confirm_warehouse.png")
    img = cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_COLOR)
    assert img is not None
    assert nav.is_modal(img)
    hit, btn = nav._confirm_modal_scan(img)
    assert hit and "仓库" in hit, hit
    assert btn and btn["text"] in nav.CONFIRM_OK_WORDS, btn
    assert 0.35 <= btn["cx"] <= 0.65 and 0.60 <= btn["cy"] <= 0.80, btn

    class D:
        def __init__(self):
            self.logs = []
            self.taps = []
        def log(self, s):
            self.logs.append(s)
        def tap(self, x, y, src):
            self.taps.append((x, y, src))
        def sleep(self, s):
            pass

    d = D()
    assert nav.dismiss_confirm_modal(d, img) is True
    assert d.taps and abs(d.taps[0][0] - btn["cx"]) < 0.01, d.taps
    assert any("确认" in s for s in d.logs), d.logs
    print("PASS confirm modal without X")


def test_unknown_story_popup_uses_back_key_first():
    """★ 2026-12-27：星塔200层剧情弹窗（右上亮蓝X）被判认不出 → 返回键优先退出，不反复点X。"""
    import cv2
    import numpy as np
    import os
    here = os.path.dirname(os.path.abspath(__file__))
    story = cv2.imdecode(np.fromfile(os.path.join(here, "fixtures_st_story_popup.png"),
                                     dtype=np.uint8), cv2.IMREAD_COLOR)
    main = cv2.imdecode(np.fromfile(os.path.join(here, "fixtures_main_production_1080.png"),
                                    dtype=np.uint8), cv2.IMREAD_COLOR)
    assert not nav.in_main(story) and not nav.story_open(story) and not nav.is_modal(story)

    class D:
        def __init__(self):
            self.frames = [story, main]
            self.idx = 0
            self.logs = []
            self.taps = []
            self.backs = 0
            self.adb = None

        def log(self, s):
            self.logs.append(s)

        def cap(self, max_age=0):
            return self.frames[min(self.idx, len(self.frames) - 1)]

        def tap(self, x, y, src=None, manual=False):
            self.taps.append((x, y, src))

        def back(self, manual=False):
            self.backs += 1
            self.idx += 1
            return True

        def sleep(self, s):
            pass

    d = D()
    assert nav.back_to_main(d, 8) is True
    assert d.backs >= 1 and not d.taps, (d.backs, d.taps, d.logs)
    assert any("优先按返回键" in s for s in d.logs), d.logs
    print("PASS unknown story popup uses back key first")


if __name__ == "__main__":
    test_modal_x_preferred()
    test_fail_shot_dedupe_by_image()
    test_mine_battle_empty_is_skip()
    test_confirm_modal_without_x()
    test_unknown_story_popup_uses_back_key_first()
    print("ALL PASS")
