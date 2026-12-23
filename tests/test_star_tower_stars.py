# -*- coding: utf-8 -*-
"""2026-12-24 星塔每账号星级记录 / 宝物滑到底找模板 / 悬赏等结算超时回归。

覆盖：
  1. _bind_stars / _record_stars / _save_stars：按 serial 独立持久化每层星级；
  2. _tower_is_all_full + _scan_to_200_fast：全满塔跳过逐屏补星扫描直接刷 200；
  3. 未通关时同级优先更高层新关（打最新的）；
  4. _find_visible_treasure：模板先滑到列表底找，全页未中才回退逐格点开；
  5. 悬赏等结算超时 > 210s（实机战斗约 3 分 15 秒）。

直接 `python tests/test_star_tower_stars.py` 运行。
"""
import ast
import json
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


class Dev:
    def __init__(self, serial="127.0.0.1:16416"):
        self.serial = serial
        self.taps = []
        self.swipes = []

    def cap(self):
        return None

    def tap(self, x, y, src=""):
        self.taps.append((x, y, src))

    def swipe(self, x1, y1, x2, y2, ms=400):
        self.swipes.append((y1, y2))

    def sleep(self, s):
        pass

    def log(self, msg):
        pass


def test_stars_per_account_and_all_full(tmp_path):
    """按账号隔离记录每层星级；全满（含200层3星）才判全满。"""
    t = StarTowerTask()
    t._stars_path = os.path.join(tmp_path, "star_tower_stars.json")
    d1, d2 = Dev("127.0.0.1:16416"), Dev("127.0.0.1:16448")

    t._bind_stars(d1)
    t._record_stars("月遮塔", [{"floor": 1, "state": "full", "gold": 3, "tower": "月遮塔"},
                              {"floor": 200, "state": "open", "gold": 2, "tower": "月遮塔"},
                              {"floor": 109, "state": "locked", "gold": 0, "tower": "月遮塔"}])
    assert t._save_stars() is True
    t._bind_stars(d2)
    t._record_stars("月遮塔", [{"floor": 1, "state": "open", "gold": 2, "tower": "月遮塔"}])
    assert t._save_stars() is True

    data = json.load(open(t._stars_path, encoding="utf-8"))
    assert data["127.0.0.1:16416"]["月遮塔"] == {"1": 3, "200": 2}, data
    assert data["127.0.0.1:16448"]["月遮塔"] == {"1": 2}, data
    assert "109" not in data["127.0.0.1:16416"]["月遮塔"], "未开启关卡不应记星"

    # 重新切回账号 1 不串写
    t._bind_stars(d1)
    assert t._stars["月遮塔"]["1"] == 3
    assert t._node_stars({"state": "locked"}) is None
    assert t._node_stars({"state": "open", "gold": 0}) == 0
    assert t._node_stars({"state": "full", "gold": 1}) == 3

    # 全满判定：记录不足 / 200非3 / 有未满层 → False；全 3 星 → True
    assert t._tower_is_all_full("月遮塔") is False
    t._stars["月遮塔"] = {str(i): 3 for i in range(1, 201)}
    assert t._tower_is_all_full("月遮塔") is True
    t._stars["月遮塔"]["58"] = 2
    assert t._tower_is_all_full("月遮塔") is False
    t._stars["月遮塔"]["58"] = 3
    t._stars["月遮塔"]["200"] = 2
    assert t._tower_is_all_full("月遮塔") is False


def test_all_full_tower_skips_scan(tmp_path):
    """全满塔直接走 _scan_to_200_fast，不逐屏滑下去找补星。"""
    t = StarTowerTask()
    t._stars_path = os.path.join(tmp_path, "star_tower_stars.json")
    t._bind_stars(Dev())
    t._stars["铁匠塔"] = {str(i): 3 for i in range(1, 201)}
    its = [{"text": "铁匠塔", "cx": 0.5, "cy": 0.05}]
    d = Dev()
    calls = []

    def fake_scroll(dev, log, direction, why="地图滑动", **kw):
        calls.append(direction)
        t._last_scroll_moved = False
        t._last_map_its = its
        t._last_map_state = "map"
        return d.cap()

    d.cap = lambda: _img("fixtures_st_map_tj109.png")
    t._map_scroll = fake_scroll
    t._ocr = lambda im, box=None, scale=1.0: its
    t._classify = lambda im, its=None: "map"
    t._header_tower = lambda x: "铁匠塔"
    t._labels = lambda x: [{"floor": 200, "cx": 0.5, "cy": 0.5, "tower": "铁匠塔"}]
    logs = []
    info = t._scan_tower(d, logs.append)
    assert info["cand"] and info["cand"]["floor"] == 200 and info["cand"].get("farm") is True
    assert info["at_top"] is True
    assert "跳过逐屏补星扫描" in "".join(logs), logs
    assert calls.count("down") == 2, "到顶后连续两次滑不动即停，不该逐屏扫描：%r" % calls


def test_treasure_template_scrolls_to_bottom_before_fallback():
    """第三个宝物（紫闹钟）在第二页：模板必须先滑到底找，全页没中才逐格点开。"""
    t = StarTowerTask()
    p1 = _img("fixtures_treasure_page1.png")
    p2 = _img("fixtures_treasure_page2.png")
    assert t._treasure_name_hit is not None
    t._treasure_name_hit = lambda im, n: True

    class TDev(Dev):
        def __init__(self):
            super().__init__()
            self.frames = [p1, p2]
            self.i = 0

        def cap(self):
            return self.frames[min(self.i, len(self.frames) - 1)]

        def swipe(self, x1, y1, x2, y2, ms=400):
            super().swipe(x1, y1, x2, y2, ms)
            if y1 > y2:      # 向上滑才是翻到下一页；「回到顶部」不换页
                self.i += 1

    d = TDev()
    got = t._find_visible_treasure(d, "做梦熊熊果冻的闪烁果冻钟表", print)
    assert got is not None, "第二页的紫闹钟模板没找到"
    assert not any("宝物格子" in s for _, _, s in d.taps), \
        "模板还没滑到底就回退逐格点开了：%r" % d.taps
    assert any(y1 > y2 for y1, y2 in d.swipes), "没有往上滑到下一页找模板"
    assert any(t[2].startswith("模板:treasure_clock") for t in d.taps), d.taps

    # 反向验证：整列表都没有的宝物才允许回退逐格点开
    t._treasure_name_hit = lambda im, n: False
    d2 = TDev()
    d2.frames = [p1, p1]
    assert t._find_visible_treasure(d2, "做梦熊熊果冻的闪烁果冻钟表", lambda m: None) is None
    assert any("宝物格子" in s for _, _, s in d2.taps), "全页没中却没有回退逐格"


def test_bounty_settle_timeout_room():
    """悬赏等结算超时必须大于 210 秒（实机战斗约 3 分 15 秒）。"""
    src = open(os.path.join(ROOT, "app", "tasks", "bounty.py"), encoding="utf-8").read()
    tree = ast.parse(src)
    vals = [n.args[1].value for n in ast.walk(tree)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and n.func.attr == "_wait_settle" and len(n.args) >= 2
            and isinstance(n.args[1], ast.Constant)]
    assert vals and max(vals) > 210, "等结算超时仍偏紧：%r" % vals


if __name__ == "__main__":
    import tempfile
    import traceback
    ok = 0
    tests = [test_treasure_template_scrolls_to_bottom_before_fallback,
             test_bounty_settle_timeout_room]
    for fn in tests:
        try:
            fn()
            print("[PASS]", fn.__name__)
            ok += 1
        except Exception:
            print("[FAIL]", fn.__name__)
            traceback.print_exc()
    with tempfile.TemporaryDirectory() as tmp:
        for fn in (test_stars_per_account_and_all_full, test_all_full_tower_skips_scan):
            try:
                fn(tmp)
                print("[PASS]", fn.__name__)
                ok += 1
            except Exception:
                print("[FAIL]", fn.__name__)
                traceback.print_exc()
    print("通过 %d/%d" % (ok, len(tests) + 2))
    sys.exit(0 if ok == len(tests) + 2 else 1)
