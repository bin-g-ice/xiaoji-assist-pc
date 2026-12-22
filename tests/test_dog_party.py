# -*- coding: utf-8 -*-
"""蛋糕犬大集合 + 贝艺廊售罄判定离线回归（2026-12-23）。

pytest 不是必需；直接 `python tests/test_dog_party.py` 也能跑。
夹具来自用户实机截图（1920x1080，MuMu 共享文件夹）：
  dp_01_activity / dp_07_activity3 —— 活动页（票 6/7、3/7，带绿色「游戏开始」）
  dp_02_adv       —— 冒险页「全新模式」卡片列表
  dp_03_select    —— 两个小游戏选择页（左：蛋糕犬大集合）
  dp_04_matching  —— 匹配浮层（正在搜寻… / 取消配对）
  dp_05_ingame    —— 游戏内（挂机）
  dp_06_result    —— 结算页（游戏结果 / 离开）
  dp_08_beads_ok / dp_09_beads_limit —— 贝艺廊：全部有货 / 大格与上中格已达持有上限
"""
import os
import sys
import time

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from app.tasks.dog_party import (  # noqa: E402
    DogPartyTask, TPL, BOX, MAX_GAMES, in_window, next_window_ts,
)
import app.tasks.dog_party as dp  # noqa: E402
from app.tasks import REGISTRY  # noqa: E402
from app.config import TASK_ORDER  # noqa: E402
from app.core.runner import TASK_INTERVAL_MIN  # noqa: E402
from app.core import vision as V  # noqa: E402
from app.tasks.shop_collect import beads_soldout, beads_price_button  # noqa: E402

FIX = os.path.join(ROOT, "tests", "fixtures_dp")
TASK = DogPartyTask()


def img(name):
    p = os.path.join(FIX, name)
    assert os.path.exists(p), "缺少截图夹具 " + name
    return cv2.imdecode(np.fromfile(p, dtype=np.uint8), 1)


def test_template_discrimination():
    """每个模板只在自己的截图命中（≥0.95），在别的截图不串分（≤0.60）。"""
    cases = [
        ("card", "dp_02_adv.png",
         ["dp_01_activity.png", "dp_03_select.png", "dp_04_matching.png",
          "dp_05_ingame.png", "dp_06_result.png"]),
        ("select", "dp_03_select.png",
         ["dp_01_activity.png", "dp_02_adv.png", "dp_04_matching.png",
          "dp_05_ingame.png", "dp_06_result.png"]),
        ("start", "dp_01_activity.png",
         ["dp_02_adv.png", "dp_03_select.png", "dp_05_ingame.png", "dp_06_result.png"]),
        ("title", "dp_01_activity.png",
         ["dp_02_adv.png", "dp_03_select.png", "dp_05_ingame.png", "dp_06_result.png"]),
        ("matching", "dp_04_matching.png",
         ["dp_01_activity.png", "dp_02_adv.png", "dp_03_select.png",
          "dp_05_ingame.png", "dp_06_result.png"]),
        ("leave", "dp_06_result.png",
         ["dp_01_activity.png", "dp_02_adv.png", "dp_03_select.png",
          "dp_04_matching.png", "dp_05_ingame.png"]),
    ]
    for key, target, others in cases:
        s = V.find_tpl_pos(img(target), TPL[key], BOX[key], 0.0)["score"]
        assert s >= 0.95, (key, target, s)
        for other in others:
            s2 = V.find_tpl_pos(img(other), TPL[key], BOX[key], 0.0)["score"]
            assert s2 <= 0.60, (key, "误命中", other, s2)


def test_classify_real_screens():
    expected = {
        "dp_01_activity.png": "activity",
        "dp_07_activity3.png": "activity",
        "dp_02_adv.png": "adv",
        "dp_03_select.png": "select",
        "dp_04_matching.png": "matching",
        "dp_05_ingame.png": "unknown",
        "dp_06_result.png": "result",
    }
    for name, st in expected.items():
        got = TASK._classify(img(name))
        assert got == st, (name, got, st)


def test_read_tickets():
    assert TASK._read_tickets(img("dp_01_activity.png")) == 6
    assert TASK._read_tickets(img("dp_07_activity3.png")) == 3
    assert TASK._read_tickets(img("dp_06_result.png")) == -1


def test_registration_and_priority_hooks():
    assert "dog_party" in REGISTRY
    assert ("dog_party", "蛋糕犬大集合") in TASK_ORDER
    assert TASK_INTERVAL_MIN["dog_party"] == 60
    cls = REGISTRY["dog_party"]
    assert cls.daily is True
    t = cls()
    assert t.defer_until is None
    # 基类默认无优先时段；蛋糕犬跟开放时段一致
    from app.tasks.base import Task
    assert Task().in_priority_window() is False
    assert Task().next_priority_at() == 0


def test_open_windows():
    def ts(h, m=30):
        return time.mktime((2026, 12, 23, h, m, 0, 0, 0, -1))
    assert not in_window(ts(9))
    assert in_window(ts(10))
    assert in_window(ts(11, 59))
    assert not in_window(ts(12))
    assert not in_window(ts(21))
    assert in_window(ts(22))
    assert in_window(ts(23, 59))
    assert not in_window(ts(0))
    # 下一个开放时刻
    assert next_window_ts(ts(9)) == int(ts(10, 0) * 1000)
    assert next_window_ts(ts(12)) == int(ts(22, 0) * 1000)
    assert next_window_ts(ts(23)) == 0
    # 凌晨 → 当天 10:00
    assert next_window_ts(ts(1)) == int(ts(10, 0) * 1000)


class _FakeDev:
    def __init__(self):
        self.taps = []
        self.logs = []
        self.shots = []
        self.swipes = []

    def log(self, m):
        self.logs.append(str(m))

    def sleep(self, s):
        pass

    def cap(self):
        return "IMG"

    def tap(self, x, y, src=""):
        self.taps.append((round(x, 3), round(y, 3), src))
        return True

    def swipe(self, x1, y1, x2, y2, ms=500):
        self.swipes.append((x1, y1, x2, y2))
        return True

    def save_fail_shot(self, tag, img=None):
        self.shots.append(tag)


def test_run_outside_window_defers_without_touching_game():
    """窗口外：不点任何东西，把下次执行约到下一个开放时段。"""
    old = (dp.in_window, dp.next_window_ts)
    dp.in_window = lambda ts=None: False
    dp.next_window_ts = lambda ts=None: 1766500000000
    try:
        dev = _FakeDev()
        t = DogPartyTask()
        ok = t.run(dev)
        assert ok is False
        assert t.defer_until == 1766500000000
        assert dev.taps == [] and dev.shots == []
        assert any("未到开放时间" in m for m in dev.logs), dev.logs
    finally:
        dp.in_window, dp.next_window_ts = old


def test_run_clears_two_tickets_then_marks_done():
    """状态机：主界面→冒险→卡片→选机→活动页→开始→匹配→游戏内→结算离开 ×2 → 票 0 完成。"""
    old = (dp.in_window, dp.next_window_ts, dp.nav.dismiss_net_dialog,
           dp.nav.back_to_main, dp.time)
    dp.in_window = lambda ts=None: True
    dp.next_window_ts = lambda ts=None: 0
    dp.nav.dismiss_net_dialog = lambda *a, **k: False
    backs = []
    dp.nav.back_to_main = lambda *a, **k: backs.append(1)
    # 假时钟：FakeDev.sleep 会推进 monotonic，避免 2.5s 点击保护永不结束
    fake_clock = {"m": 1000.0}

    class _TimeShim:
        def __getattr__(self, k):
            return getattr(time, k)

        def monotonic(self):
            return fake_clock["m"]

    dp.time = _TimeShim()

    class _Dev2(_FakeDev):
        def sleep(self, s):
            fake_clock["m"] += float(s or 0)

    try:
        t = DogPartyTask()
        # 每帧喂状态：main → adv → select → activity(进入活动页)
        #   → activity(点开始) → matching → unknown(游戏内) → result
        #   → activity(进入) → activity(点开始) → matching → unknown → result
        #   → activity(票 0)
        script = ["main", "adv", "select",
                  "activity", "activity", "matching", "unknown", "result",
                  "activity", "activity", "matching", "unknown", "result",
                  "activity", "activity"]
        idx = {"i": 0}

        def fake_classify(im):
            i = idx["i"]
            idx["i"] += 1
            return script[i] if i < len(script) else "unknown"

        tk_seq = [6, 5, 0]

        def fake_read(im):
            # 第 1 次读 6，第 2 次读 5，第 3 次读 0（清空）
            return tk_seq.pop(0)

        t._classify = fake_classify
        t._read_tickets = fake_read
        t._tpl = lambda im, key, thr=0.86: {"score": 1.0, "cx": 0.8, "cy": 0.9}
        t._tap_adv = lambda dev, img, its, log: (dev.tap(0.9, 0.9, "冒险") or True)
        t._tap_card = lambda dev, log: (dev.tap(0.5, 0.5, "蛋糕犬卡片") or True)

        dev = _Dev2()
        ok = t.run(dev)
        assert ok is True
        assert t.completed_today is True
        srcs = [s for _, _, s in dev.taps]
        # 冒险 1 次、卡片 1 次、选左 1 次；游戏开始/离开各 2 次
        assert srcs == ["冒险", "蛋糕犬卡片", "模板:蛋糕犬大集合（左）",
                        "模板:游戏开始", "模板:离开结算",
                        "模板:游戏开始", "模板:离开结算"], srcs
        assert dev.shots == []
        assert any("今日票已清空" in m for m in dev.logs), dev.logs
        assert backs, "收尾必须回主界面"
        assert idx["i"] == len(script), (idx["i"], len(script))
    finally:
        (dp.in_window, dp.next_window_ts, dp.nav.dismiss_net_dialog,
         dp.nav.back_to_main, dp.time) = old


def test_run_title_only_marks_done_after_frames():
    """活动页没有绿色「游戏开始」按钮（票用完/变灰）：连续几帧后判今日完成，不乱点。"""
    old = (dp.in_window, dp.next_window_ts, dp.nav.dismiss_net_dialog,
           dp.nav.back_to_main)
    dp.in_window = lambda ts=None: True
    dp.next_window_ts = lambda ts=None: 0
    dp.nav.dismiss_net_dialog = lambda *a, **k: False
    dp.nav.back_to_main = lambda *a, **k: True
    try:
        t = DogPartyTask()
        seq = ["main", "adv"] + ["activity_title"] * 10
        idx = {"i": 0}

        def fake_classify(im):
            i = idx["i"]
            idx["i"] += 1
            return seq[i] if i < len(seq) else "activity_title"

        t._classify = fake_classify
        t._read_tickets = lambda im: -1
        t._tpl = lambda im, key, thr=0.86: {"score": 0.0, "cx": 0.0, "cy": 0.0}
        t._tap_adv = lambda dev, img, its, log: (dev.tap(0.9, 0.9, "冒险") or True)
        t._tap_card = lambda dev, log: True
        dev = _FakeDev()
        ok = t.run(dev)
        assert ok is True and t.completed_today is True
        # 只点了冒险 + 卡片，没有点过「游戏开始」
        assert [s for _, _, s in dev.taps] == ["冒险"], dev.taps
        assert idx["i"] <= 9, ("应连续 6 帧后收手，不应跑满整段", idx["i"])
    finally:
        (dp.in_window, dp.next_window_ts, dp.nav.dismiss_net_dialog,
         dp.nav.back_to_main) = old


def test_beads_soldout_by_price_button_and_ribbon():
    """贝艺廊：有货格有绿色价格按钮（红物品图标不再误判）；上限格没有按钮。"""
    ok = img("dp_08_beads_ok.png")      # 全部有货（左侧大格是红色高级灵魂石）
    lim = img("dp_09_beads_limit.png")  # 大格与上中格「已达持有上限」
    cells = [(0.4, 0.509), (0.594, 0.509), (0.784, 0.509),
             (0.4, 0.828), (0.594, 0.828), (0.784, 0.828)]
    # 有货截图：大格 + 6 格全部买得到（红色灵魂石不再被误判售罄）
    assert beads_soldout(ok, 0.186, 0.55, btn_xy=(0.186, 0.844))[0] is False
    for cx, cy in cells:
        assert beads_soldout(ok, cx, cy)[0] is False, (cx, cy)
        assert beads_price_button(ok, cx, cy) is True
    # 上限截图：大格（价格按钮在 (0.186,0.844)）与上中格买不了
    sold_big, why_big = beads_soldout(lim, 0.186, 0.55, btn_xy=(0.186, 0.844))
    assert sold_big is True and why_big == "无购买键", (sold_big, why_big)
    sold_mid, why_mid = beads_soldout(lim, 0.594, 0.509)
    assert sold_mid is True and why_mid == "无购买键"
    for cx, cy in [(0.4, 0.509), (0.784, 0.509),
                   (0.4, 0.828), (0.594, 0.828), (0.784, 0.828)]:
        assert beads_soldout(lim, cx, cy)[0] is False, (cx, cy)
    # 旧判据（整框红占比）在这张有货图上会误判大格，锁死不许回退
    from app.core.vision import red_ratio
    assert red_ratio(ok, [0.186 - 0.095, 0.55 - 0.21, 0.186 + 0.095, 0.55 + 0.05]) >= 0.05


def test_runner_task_due_priority_and_next_open():
    """runner 调度契约：窗口内 _task_due=0（立即+排最前）；窗口外=下一个开放时刻。"""
    import types
    from app.core import runner as RN

    class _Clock:
        def due_ms(self, key, minutes):
            return 10 ** 17   # 正常轮询远未到点

    fake = types.SimpleNamespace(_interval_of=lambda t: 60,
                                 _cd_until_ms=lambda t: 0, _retry_at={})
    t = DogPartyTask()
    old = (dp.in_window, dp.next_window_ts)
    try:
        dp.in_window = lambda ts=None: True
        dp.next_window_ts = lambda ts=None: 0
        assert t.in_priority_window() is True
        assert RN.InstanceRunner._task_due(fake, t, _Clock()) == 0

        dp.in_window = lambda ts=None: False
        dp.next_window_ts = lambda ts=None: 1766500000000
        assert t.in_priority_window() is False
        assert RN.InstanceRunner._task_due(fake, t, _Clock()) == 1766500000000
    finally:
        dp.in_window, dp.next_window_ts = old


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
