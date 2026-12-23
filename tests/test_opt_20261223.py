# -*- coding: utf-8 -*-
"""2026-12-23 运行日志分析出来的优化项回归。

覆盖：
  - 区域地图选关页识别（nav.world_map_btn）：实机图 003004
  - 悬赏「已在战斗/结算」判断（BountyTask._in_fight_or_settle）：实机图 003301（胜利横幅）
  - 设备截图连续失败计数 / 退避 / 恢复日志（Device.cap）
  - runner._device_lost 判定与 _recover_device 存在
  - 悬赏单轮预算设置默认值

直接 `python tests/test_opt_20261223.py` 运行。
"""
import ast
import inspect
import os
import sys
import textwrap

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from app.core import nav  # noqa: E402
from app.core import settings  # noqa: E402
from app.core.device import Device  # noqa: E402
from app.core.runner import InstanceRunner as Runner  # noqa: E402
from app.tasks.bounty import BountyTask  # noqa: E402
from app.tasks.star_tower import StarTowerTask  # noqa: E402

FIX = os.path.join(ROOT, "tests", "fixtures_opt")
DP = os.path.join(ROOT, "tests", "fixtures_dp")


def img(path):
    assert os.path.exists(path), "缺少截图夹具 " + path
    return cv2.imdecode(np.fromfile(path, dtype=np.uint8), 1)


def test_world_map_btn_real():
    """实机区域地图页（第13区域…右下「前往王国」）能认出并返回右下按钮。"""
    m = img(os.path.join(FIX, "opt_map_region13.png"))
    hit = nav.world_map_btn(m)
    assert hit is not None, "区域地图没认出「前往王国」"
    assert hit["cx"] > 0.70 and hit["cy"] > 0.78, hit
    # 活动页 / 冒险页不能误判成地图页
    for name in ("dp_01_activity.png", "dp_02_adv.png"):
        assert nav.world_map_btn(img(os.path.join(DP, name))) is None, name


def test_bounty_in_fight_or_settle():
    """胜利横幅画面判「已在战斗/结算」；准备页不判。"""
    task = BountyTask()
    win = img(os.path.join(FIX, "opt_bounty_win.png"))
    prep = img(os.path.join(ROOT, "tests", "fixtures_bounty_prep.png"))
    assert task._in_fight_or_settle(win) is True
    assert task._in_fight_or_settle(prep) is False
    assert task._in_fight_or_settle(None) is False


def test_device_cap_fail_streak_backoff():
    dev = Device("127.0.0.1:1")
    dev.use_sdk = False
    logs = []
    dev.logger = logs.append
    dev.adb.screencap = lambda: None
    for _ in range(3):
        assert dev.cap() is None
    assert dev.cap_fail_streak == 3, dev.cap_fail_streak
    fail_logs = [m for m in logs if "截图失败" in m]
    assert len(fail_logs) == 1, fail_logs          # 连续失败只打第一行，不刷屏
    # 恢复：截图有输出 → 计数清零 + 补一行恢复日志
    dev.adb.screencap = lambda: np.zeros((1080, 1920, 3), np.uint8)
    assert dev.cap() is not None
    assert dev.cap_fail_streak == 0
    assert any("截图已恢复" in m for m in logs), logs


def test_runner_device_lost_and_recover():
    class _Adb:
        def __init__(self, ok):
            self.ok = ok

        def online(self):
            return self.ok

    class _Dev:
        def __init__(self, streak, ok=True):
            self.cap_fail_streak = streak
            self.adb = _Adb(ok)

    r = object.__new__(Runner)
    r.dev = _Dev(5, True)
    assert r._device_lost() is True
    r.dev = _Dev(0, True)
    assert r._device_lost() is False
    r.dev = _Dev(0, False)
    assert r._device_lost() is True
    assert callable(getattr(Runner, "_recover_device", None))


def test_bounty_budget_defaults():
    assert int(settings.DEFAULTS.get("bounty_max_fights")) == 6
    assert int(settings.DEFAULTS.get("bounty_max_minutes")) == 7



def test_loop_body_took_always_assigned():
    """回归：_loop_body 里 took 必须在 run_order 循环体顶层无条件赋值。

    2026-12-23 21:00：v1.5.46 的恢复重跑改动把 took 只写在重试分支里，
    普通任务跑完就在 `log("[%s] 完成，用时 %.1fs" % (..., took))` 抛
    UnboundLocalError，主循环直接退出，挂一天全停。
    """
    tree = ast.parse(textwrap.dedent(inspect.getsource(Runner._loop_body)))
    loop = None
    for node in ast.walk(tree):
        if (isinstance(node, ast.For) and isinstance(node.iter, ast.Name)
                and node.iter.id == "run_order"):
            loop = node
            break
    assert loop is not None, "找不到 for task in run_order"
    body = loop.body
    # 顶层（非 if/try 内部）必须有一句 took 赋值，且早于任何一次读取
    def is_uncond_store(st):
        return (isinstance(st, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == "took"
                        for t in st.targets))
    def first_load(st):
        return any(isinstance(n, ast.Name) and n.id == "took"
                   and isinstance(n.ctx, ast.Load) for n in ast.walk(st))
    store_i = next((i for i, st in enumerate(body) if is_uncond_store(st)), None)
    load_i = next((i for i, st in enumerate(body) if first_load(st)), None)
    assert store_i is not None and load_i is not None and store_i < load_i, (
        "took 未在循环体顶层无条件赋值：store=%s load=%s" % (store_i, load_i))

def test_tiejiang_109_real_frame():
    """★ 2026-12-23 用户：铁匠塔109层有新关卡（3暗星）必须判为可重打。"""
    import app.tasks.star_tower as st
    assert st.LINEUP["月遮塔"][131] == ["巴斯克起司饼干", "永恒砂糖", "黄金起司饼干", "百合饼干", "意大利宽面"]
    assert st.LINEUP["月遮塔"][159] == ["巴斯克起司饼干", "百合饼干", "黄金起司饼干", "烟熏起司饼干", "意大利宽面"]
    t = StarTowerTask()
    im = img(os.path.join(ROOT, "tests", "fixtures_st_map_tj109.png"))
    tower, nodes = t._scan_nodes(im, t._ocr(im))
    assert tower == "铁匠塔", tower
    st_map = {n["floor"]: n["state"] for n in nodes}
    assert st_map.get(109) == "open", "铁匠塔109层（3暗星）应可重打：%r" % st_map
    assert st_map.get(100) == "full", "铁匠塔100层应已满三星"
    assert st_map.get(122) == "locked" and st_map.get(129) == "locked", st_map


def test_map_scroll_retries_when_swipe_has_no_effect():
    """★ 双实例负载下偶发一次 swipe 未生效：必须补滑，不能当作到底/到顶。"""
    t = StarTowerTask()
    a = img(os.path.join(ROOT, "tests", "fixtures_st_map_tj109.png"))
    b = img(os.path.join(ROOT, "tests", "fixtures_st_map_tj.jpg"))
    t._classify = lambda im, its=None: "map"

    class Dev:
        def __init__(self, frames):
            self.frames = list(frames)
            self.cur = self.frames.pop(0) if self.frames else a
            self.swipes = 0

        def cap(self):
            return self.cur

        def sleep(self, s):
            pass

        def swipe(self, *args, **kwargs):
            self.swipes += 1
            # 新版按帧轮询（一次滑动会 cap 多次），帧随 swipe 推进而非 cap 推进
            if self.frames:
                self.cur = self.frames.pop(0)

    d = Dev([a, a, b])   # 第一次滑动没动，补滑一次才动
    out = t._map_scroll(d, print, "up", "测试补滑")
    assert d.swipes == 2 and t._last_scroll_moved is True, (d.swipes, t._last_scroll_moved)
    assert out is b

    d2 = Dev([a, a, a, a])
    out2 = t._map_scroll(d2, print, "up", "测试真到底", retries=2)
    assert d2.swipes == 2 and t._last_scroll_moved is False and out2 is a


def test_scan_tower_not_stopped_by_single_stalled_swipe():
    """单次滑动失效时 _scan_tower 必须继续扫完，不能漏掉低层未满三星关卡。"""
    t = StarTowerTask()
    a = img(os.path.join(ROOT, "tests", "fixtures_st_map_tj109.png"))
    b = img(os.path.join(ROOT, "tests", "fixtures_st_map_tj.jpg"))
    t._classify = lambda im, its=None: "map"
    # 下滑序列：第1次失效(stall)，不提前 break；下一屏就能扫到 109
    up_seq = [(b, True), (b, False), (b, False)]
    down_seq = [(a, False), (b, True), (a, True)]
    calls = []

    def fake_scroll(dev, log, direction, why="地图滑动", **kw):
        calls.append(direction)
        fr, moved = (up_seq if direction == "up" else down_seq).pop(0)
        t._last_scroll_moved = moved
        return fr

    t._map_scroll = fake_scroll
    t._scan_nodes = lambda im, its=None: (
        "铁匠塔", [{"floor": 109, "cx": 0.44, "cy": 0.5, "tower": "铁匠塔",
                    "state": "open", "gold": 0, "dark": 3}]) if im is a else (
        "铁匠塔", [{"floor": 12, "cx": 0.3, "cy": 0.5, "tower": "铁匠塔",
                    "state": "full", "gold": 3, "dark": 0}])
    logs = []
    info = t._scan_tower(type("D", (), {"cap": lambda self: b, "sleep": lambda self, s: None})(),
                         logs.append)
    assert info["cand"] and info["cand"]["floor"] == 109, (info, logs)
    assert calls.count("down") >= 1, calls


def test_star_tower_priority_and_fail_collection(tmp_path=None):
    """★ 2026-12-23 用户：未全塔到200优先没打过的新关；全到200补两星；收集失败关卡。"""
    import tempfile
    import app.tasks.star_tower as st
    t = StarTowerTask()
    # 优先级档位
    assert t._cand_class({"gold": 0}, False) == 0
    assert t._cand_class({"gold": 2}, False) == 1
    assert t._cand_class({"gold": 1}, False) == 2
    assert t._cand_class({"gold": 2}, True) == 0
    assert t._cand_class({"gold": 1}, True) == 1
    assert t._cand_class({"gold": 0}, True) == 2
    # 四塔全到200 判定
    assert t._all_towers_at_200() is False
    t._state["200"] = {k: "open" for k in st.LINEUP}
    assert t._all_towers_at_200() is True
    t._state["200"] = {k: "open" for k in st.LINEUP}
    t._state["200"]["铁匠塔"] = "locked"
    assert t._all_towers_at_200() is False

    # 未到200：铁匠塔58(2星) 与 109(0星新关) 同屏 → 选 109
    t._state["200"] = {}
    a = img(os.path.join(ROOT, "tests", "fixtures_st_map_tj109.png"))
    cands = [{"floor": 58, "gold": 2, "dark": 1, "state": "open", "cx": 0.5, "cy": 0.5, "tower": "铁匠塔"},
             {"floor": 109, "gold": 0, "dark": 3, "state": "open", "cx": 0.44, "cy": 0.62, "tower": "铁匠塔"}]
    t._map_scroll = lambda *a, **k: None
    t._scan_tower = lambda dev, log: {
        "tower": "铁匠塔",
        "cand": min(cands, key=lambda x: (t._cand_class(x, t._all_towers_at_200()), x["floor"])),
        "all_cands": cands, "nodes": {}, "floor200": None, "at_top": False}
    t._tap_next_tower = lambda *a, **k: False
    c, tower, _ = t._pick_target(type("D", (), {"cap": lambda self: a})(), print)
    assert c["floor"] == 109, c

    # 全到200：优先补两星（58层的 2星 > 109层的 0星）
    t._state["200"] = {k: "open" for k in st.LINEUP}
    c, tower, _ = t._pick_target(type("D", (), {"cap": lambda self: a})(), print)
    assert c["floor"] == 58, c

    # 失败关卡收集（写 data/star_tower_state.json 同结构，隔离到临时目录）
    with tempfile.TemporaryDirectory() as tmp:
        t._state_path = os.path.join(tmp, "star_tower_state.json")
        t._state = {"failed": {}, "200": {}}
        logs = []
        t._record_fail({"tower": "月遮塔", "floor": 131}, "战斗失败", logs.append)
        t._fail_recorded = False
        t._record_fail({"tower": "月遮塔", "floor": 131}, "战斗失败", logs.append)
        import json
        data = json.load(open(t._state_path, encoding="utf-8"))
        assert data["failed"]["月遮塔"]["131"]["count"] == 2, data
        assert len(logs) == 2 and "收集失败关卡" in logs[0], logs


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    bad = 0
    for t in tests:
        try:
            t()
            print("PASS", t.__name__)
        except Exception as e:
            bad += 1
            print("FAIL", t.__name__, ":", e)
    print("%d/%d PASS" % (len(tests) - bad, len(tests)))
    sys.exit(1 if bad else 0)
