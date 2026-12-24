# -*- coding: utf-8 -*-
"""v1.5.57 回归：
1) 蛋糕犬优先时段插队（长任务让路 + 安全断点 PriorityYield + 插队后立刻继续）
2) 蛋糕犬入口：主界面被「传奇服装」类广告弹窗盖住时点右上 X 重试，不再直接停手
3) 周年庆典：点图标后的 hub 宽限期（骰子/纪念展不再秒判未进入）；子功能未完成不标记今日完成
4) 周年庆典大界面底部百分比不再被 scan_login 当成「资源下载中」，back_to_main 能点 X 返回
5) 预览定时器在最小化/隐藏时停止
"""
import inspect
import os
import sys
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import cv2  # noqa: E402

from app.core import nav, vision as V  # noqa: E402
from app.core import device as dev_mod  # noqa: E402
from app.core.device import Device, PriorityYield  # noqa: E402
from app.core import runner as runner_mod  # noqa: E402
from app.core.runner import InstanceRunner  # noqa: E402
from app.tasks.anniversary import AnniversaryTask  # noqa: E402
from app.tasks.dog_party import DogPartyTask  # noqa: E402
from app.tasks import star_tower, rift_guardian, arena, candy_arena  # noqa: E402


def _img(name):
    im = cv2.imdecode(__import__("numpy").fromfile(os.path.join(ROOT, "tests", name), dtype="uint8"),
                      cv2.IMREAD_COLOR)
    assert im is not None, name
    return im


def test_priority_pending_and_guard():
    class FakeTask:
        daily = True
        day_offset_hours = 0
        label = "蛋糕犬大集合"
        key = "dog_party"
        long_running = False

        def __init__(self, in_win):
            self._in = in_win

        def in_priority_window(self):
            return self._in

        def next_priority_at(self):
            return 0 if self._in else int((time.time() + 600) * 1000)

    class LongTask:
        daily = False
        day_offset_hours = 0
        label = "裂隙守护者"
        key = "rift_guardian"
        long_running = True

        def in_priority_window(self):
            return False

        def next_priority_at(self):
            return 0

    class FakeClock:
        def due_ms(self, key, minutes):
            return 0

    class FakeState:
        def is_done_today(self, key, off=0):
            return False

    r = InstanceRunner.__new__(InstanceRunner)
    r.serial = "127.0.0.1:65535"
    r._preempted = set()
    r._retry_at = {}
    r.task_intervals = {}
    r._clock = FakeClock()
    dog = FakeTask(True)
    r._task_list = lambda: [LongTask(), dog]

    old_state = runner_mod.DailyState
    old_cd = runner_mod.CD.Cooldown
    runner_mod.DailyState = lambda serial: FakeState()
    runner_mod.CD.Cooldown = lambda serial: types.SimpleNamespace(get=lambda k: 0)
    try:
        # 窗口内且未完成 → 长任务应看到「有优先活动待插队」
        assert r._priority_pending(exclude_key="rift_guardian") is dog
        # 自己就是优先任务 → 不插自己
        assert r._priority_pending(exclude_key="dog_party") is None
        # 即将开放：600 秒后，小于 15 分钟保护期
        assert abs(r._next_priority_in([LongTask(), dog], exclude_key="rift_guardian") - 0) < 1.0
        dog._in = False
        sec = r._next_priority_in([LongTask(), dog], exclude_key="rift_guardian")
        assert 500 < sec < 700, sec
        assert r._priority_pending(exclude_key="rift_guardian") is None
        # 被插队打断的任务：到点时间立刻变 0（活动做完马上继续）
        r._preempted.add("rift_guardian")
        assert r._task_due(LongTask(), r._clock) == 0
        r._preempted.discard("rift_guardian")
    finally:
        runner_mod.DailyState = old_state
        runner_mod.CD.Cooldown = old_cd

    src = inspect.getsource(InstanceRunner._loop_body)
    assert "PRIORITY_GUARD_SEC" in src and "long_running" in src
    assert "PriorityYield" in src and "yield_check" in src
    for mod in (star_tower, rift_guardian, arena, candy_arena):
        s = inspect.getsource(mod)
        assert "yield_point()" in s, mod.__name__
        assert "long_running = True" in s, mod.__name__


def test_device_yield_point():
    d = Device("127.0.0.1:1")
    d.yield_check = None
    d.yield_point()   # 没注入检查 → 不抛
    d.yield_check = lambda: False
    d.yield_point()
    d.yield_check = lambda: True
    try:
        d.yield_point()
        raise AssertionError("yield_check=True 应抛 PriorityYield")
    except PriorityYield:
        pass
    d.abort.set()
    try:
        d.yield_point()
        raise AssertionError("abort 置位应优先抛 Stopped")
    except dev_mod.Stopped:
        pass


def test_dog_party_popup_close():
    img = _img("fixtures_dp_main_popup.png")
    # 主界面被「传奇服装」弹窗盖住：in_main 仍 True（底部标签可见），但冒险按钮认不出
    assert nav.in_main(img) is True
    fx = nav.find_x(img)
    assert fx and fx["score"] >= 0.74, fx
    assert 0.93 <= fx["cx"] <= 1.0 and 0.02 <= fx["cy"] <= 0.10, fx
    t = DogPartyTask()
    assert t._classify(img) == "main"
    assert t._tap_adv is not None
    # 弹窗挡住时 _tap_adv 必须返回 False（走关闭 X 重试分支）
    class FakeDev:
        def __init__(self):
            self.log = lambda m: None
            self.taps = []

        def tap(self, x, y, src=None, manual=False):
            self.taps.append((x, y, src))
            return True

        def sleep(self, s):
            pass
    fd = FakeDev()
    assert t._tap_adv(fd, img, t._ocr(img, [0.0, 0.78, 1.0, 1.0], scale=1.5), fd.log) is False
    assert not fd.taps
    src = inspect.getsource(DogPartyTask.run)
    assert "nav.find_x" in src and "关闭主界面弹窗X" in src and "popup_tries" in src


def test_anniversary_wait_state_hub_grace():
    t = AnniversaryTask()
    seq = ["hub", "hub", "dice_main"]

    class FakeDev:
        def __init__(self):
            self.log = lambda m: None
            self.n = 0

        def cap(self, max_age=0):
            self.n += 1
            return object()

        def sleep(self, s):
            pass

    old_cls = t._classify
    fd = FakeDev()
    it = iter(seq)

    def fake_classify(img, its=None):
        try:
            return next(it)
        except StopIteration:
            return "hub"
    t._classify = fake_classify
    try:
        st, _, _ = t._wait_state(fd, fd.log, ("dice_main", "hub"), sec=5, tick=0.05, hub_grace=0.5)
        assert st == "dice_main", st
        assert fd.n >= 3
        # 一直停在 hub：宽限期过后才返回 hub（判为没进去）
        t._classify = lambda img, its=None: "hub"
        fd2 = FakeDev()
        t0 = time.time()
        st2, _, _ = t._wait_state(fd2, fd2.log, ("dice_main", "hub"), sec=3, tick=0.05, hub_grace=0.2)
        assert st2 == "hub"
        assert time.time() - t0 >= 0.15
    finally:
        t._classify = old_cls


def test_anniversary_partial_fail_not_marked_done():
    t = AnniversaryTask()
    t._ensure_hub = lambda dev, log: True
    old_back = nav.back_to_main
    nav.back_to_main = lambda *a, **k: True
    try:
        class FD:
            def __init__(self):
                self.log = lambda m: None

            def save_fail_shot(self, *a, **k):
                pass
        d = FD()
        # 三个子功能全部没做成 → 不能标记今日完成
        t._sub_balloon = lambda dev, log: False
        t._sub_dice = lambda dev, log: False
        t._sub_museum = lambda dev, log: False
        assert t.run(d) is False
        assert t.completed_today is False
        # 全部成功 → 才标记今日完成
        t._sub_balloon = lambda dev, log: True
        t._sub_dice = lambda dev, log: True
        t._sub_museum = lambda dev, log: True
        assert t.run(d) is True
        assert t.completed_today is True
    finally:
        nav.back_to_main = old_back
    src = inspect.getsource(AnniversaryTask._sub_balloon)
    assert "return False" in src and "倒计时" in src


def test_anniv_hub_not_loading_and_back_closes_x():
    img = _img("fixtures_anniv_hub.png")
    s = nav.scan_login(img)
    assert s["loading"] is False, "周年庆大界面底部百分比被误判为资源下载中"
    assert not s["start"]
    t = AnniversaryTask()
    assert t._classify(img) == "hub"
    assert t._tpl(img, "dice")["score"] >= 0.99
    assert t._tpl(img, "museum")["score"] >= 0.99

    class FD:
        def __init__(self):
            self.adb = types.SimpleNamespace(front_pkg=lambda: "com.other")
            self.log = lambda m: None
            self.taps = []

        def cap(self, max_age=0):
            return img

        def sleep(self, s):
            pass

        def tap(self, x, y, src=None, manual=False):
            self.taps.append((x, y, src))
            return True

        def back(self, manual=False):
            return True

    fd = FD()
    assert nav.back_to_main(fd, 2) is False
    assert fd.taps, "back_to_main 应该点周年庆大界面右上角 X"
    assert abs(fd.taps[0][0] - 0.965) < 0.03 and abs(fd.taps[0][1] - 0.08) < 0.03, fd.taps
    src = inspect.getsource(nav.scan_login)
    assert '"MB" in t.upper()' in src and 'or "%" in t' not in src


def test_star_tower_keeps_checking_recovered_tickets():
    src = inspect.getsource(star_tower.StarTowerTask.run)
    assert "恢复的票继续打" in src
    assert "恢复的票当天不再管" not in src
    # 三处「票清空」分支都不能写 completed_today = True
    i = src.index("if tk == 0:")
    seg = src[i:i + 400]
    assert "completed_today = False" in seg
    i2 = src.index("if tk2 == 0:")
    seg2 = src[i2:i2 + 300]
    assert "completed_today = False" in seg2


def test_preview_pauses_when_minimized():
    p = os.path.join(ROOT, "app", "ui", "main_window.py")
    s = open(p, encoding="utf-8").read()
    i = s.index("def _tick_preview")
    assert "isMinimized()" in s[i:i + 700]
    assert "def _sync_preview_timer" in s
    assert "QEvent.WindowStateChange" in s
    assert "preview_timer.stop()" in s


def main():
    tests = [
        test_priority_pending_and_guard,
        test_device_yield_point,
        test_dog_party_popup_close,
        test_anniversary_wait_state_hub_grace,
        test_anniversary_partial_fail_not_marked_done,
        test_anniv_hub_not_loading_and_back_closes_x,
        test_star_tower_keeps_checking_recovered_tickets,
        test_preview_pauses_when_minimized,
    ]
    ok = 0
    for fn in tests:
        try:
            fn()
            print("PASS", fn.__name__)
            ok += 1
        except Exception as e:
            import traceback
            print("FAIL", fn.__name__, "::", e)
            traceback.print_exc()
    print("%d/%d PASS" % (ok, len(tests)))
    return 0 if ok == len(tests) else 1


if __name__ == "__main__":
    sys.exit(main())
