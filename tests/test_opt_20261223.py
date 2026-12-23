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
