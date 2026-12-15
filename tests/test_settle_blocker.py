# -*- coding: utf-8 -*-
"""失败截图优化回归测试（2026-12-16）。

两类高频失败截图：
  1. 模拟器定时重启后停在「选择登录方式 + 同意用户协议」gate 页：
     旧逻辑未识别 → 点登录页固定点 (0.50,0.925) 空转到 settle_main 失败 →
     之后每个任务在 gate 页「认不出界面 → 按返回」刷 8/8。
  2. 顶号弹窗「您正在其他设备上进行游戏，游戏将终止。」+「确认」：
     盖在主界面之上，btn_adv 模板仍命中 → in_main 误判在主界面 →
     刷图任务对着弹窗反复点「冒险」空转 350 秒。

用真实失败截图（若本机存在）验证：
  - scan_login 认出 gate / kicked；
  - in_main / in_main_fast 不把顶号弹窗当主界面；
  - settle_into_game 遇 gate 不点固定点、遇 kicked 点「确认」并返回 blocked；
  - back_to_main 遇 gate 不按返回空转。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app.core import nav

FAIL_DIRS = [
    r"D:\小鸡辅助\调试\失败截图\127_0_0_1_16416",
    r"D:\小鸡辅助\调试\失败截图\127_0_0_1_16448",
]
GATE_NAME = "settle_main_20261216_000914.png"
KICK_NAME = "task_farm_20261215_230904.png"


def _load(name):
    import cv2
    import numpy as np
    for d in FAIL_DIRS:
        p = os.path.join(d, name)
        if os.path.exists(p):
            data = np.fromfile(p, dtype=np.uint8)
            return cv2.imdecode(data, cv2.IMREAD_COLOR)
    return None


class FakeDev:
    def __init__(self, img):
        self.img = img
        self.taps = []
        self.backs = 0
        self.logs = []
        self.fails = []

    def cap(self):
        return self.img

    def tap(self, x, y, why=""):
        self.taps.append((round(x, 3), round(y, 3), why))
        return True

    def back(self):
        self.backs += 1

    def sleep(self, s):
        pass

    def log(self, msg):
        self.logs.append(msg)

    def save_fail_shot(self, name, img=None):
        self.fails.append(name)


def test_gate_screenshot():
    img = _load(GATE_NAME)
    if img is None:
        print("跳过（本机无 gate 截图样本）")
        return
    s = nav.scan_login(img)
    assert s["gate"] is True, "gate 页没被识别：%r" % {k: s[k] for k in ("gate", "brand", "loading", "start")}
    assert s["start"] is None, "gate 页不应给出固定点点击目标"
    assert nav.in_main(img) is False

    dev = FakeDev(img)
    info = {}
    assert nav.settle_into_game(dev, rounds=2, info=info) is False
    assert info.get("blocked") == "gate", "settle 没标记 blocked=gate：%r" % info
    assert dev.taps == [], "gate 页不应盲点任何位置：%r" % dev.taps
    assert any("登录/协议页" in m for m in dev.logs)

    dev2 = FakeDev(img)
    assert nav.back_to_main(dev2, 3) is False
    assert dev2.backs == 0, "gate 页不应反复按返回：backs=%d" % dev2.backs
    assert dev2.taps == []


def test_kicked_screenshot():
    img = _load(KICK_NAME)
    if img is None:
        print("跳过（本机无顶号截图样本）")
        return
    s = nav.scan_login(img)
    assert s["kicked"] is True, "顶号弹窗没被识别"
    assert s["kicked_ok"] and 0.38 <= s["kicked_ok"]["cx"] <= 0.62, "没定位到「确认」"
    assert nav.in_main(img) is False, "顶号弹窗仍被当成主界面"
    assert nav.in_main_fast(img) is False, "in_main_fast 仍把顶号弹窗当主界面"

    dev = FakeDev(img)
    info = {}
    assert nav.settle_into_game(dev, rounds=2, info=info) is False
    assert info.get("blocked") == "kicked", "settle 没标记 blocked=kicked：%r" % info
    assert any(t[2] == "OCR:顶号确认" for t in dev.taps), "没点「确认」：%r" % dev.taps
    assert not any(abs(t[0] - 0.50) < 0.02 and abs(t[1] - 0.925) < 0.02 for t in dev.taps), \
        "在顶号弹窗上点了登录页固定点"

    dev2 = FakeDev(img)
    assert nav.back_to_main(dev2, 3) is False
    assert dev2.backs == 0, "顶号弹窗上不应空按返回"


def test_beads_big_soldout_skip():
    """贝艺廊大格售罄（红缎带）→ 直接跳过，不连点、不存 beads_big_missing 失败图。"""
    img = _load("beads_cell_missing_20261215_234858.png")
    if img is None:
        print("跳过（本机无贝艺廊售罄截图样本）")
        return
    from app.tasks import shop_collect as SC
    dev = FakeDev(img)
    col = SC.BeadsCollector(dev)
    got = col._probe_big()
    assert got is None
    assert dev.taps == [], "售罄大格仍去点了：%r" % dev.taps
    assert not dev.fails, "售罄大格仍存失败图：%r" % dev.fails
    assert any("售罄" in m for m in dev.logs), "没记录售罄跳过：%r" % dev.logs


def _fixture(name):
    import cv2
    import numpy as np
    p = os.path.join(ROOT, "tests", name)
    if not os.path.exists(p):
        return None
    return cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_COLOR)


def test_net_dialog_taps_confirm_button():
    """网络不稳定弹窗：旧逻辑点在正文「请确认网络状态。」上，永远关不掉。"""
    img = _fixture("fixtures_net_unstable.png")
    if img is None:
        print("跳过（无网络弹窗样本）")
        return
    dev = FakeDev(img)
    assert nav.in_main(img) is False, "网络弹窗盖着主界面仍被当主界面"
    assert nav.dismiss_net_dialog(dev, img) is True
    assert len(dev.taps) == 1, "没点确认：%r" % dev.taps
    x, y, why = dev.taps[0]
    assert 0.45 <= x <= 0.55 and 0.65 <= y <= 0.75, \
        "点到了提示正文而不是「确认」按钮：%r" % dev.taps
    assert why == "OCR:确认"


def test_plaza_server_error_dismissed_before_leave():
    """点离开弹出「目前无法使用广场服务器。」：先点确认，不盲点被遮住的离开。"""
    img = _fixture("fixtures_plaza_server_error.png")
    if img is None:
        print("跳过（无广场服务器错误样本）")
        return
    dev = FakeDev(img)
    assert nav.dismiss_net_dialog(dev, img) is True
    assert len(dev.taps) == 1 and 0.65 <= dev.taps[0][1] <= 0.75, dev.taps

    dev2 = FakeDev(img)
    assert nav._leave_plaza_once(dev2, img, dev2.log) is True
    assert dev2.taps and dev2.taps[0][2] == "OCR:确认", \
        "_leave_plaza_once 没先关服务器错误弹窗：%r" % dev2.taps
    assert not any(abs(t[0] - 0.406) < 0.02 and abs(t[1] - 0.894) < 0.02
                   for t in dev2.taps), "被弹窗盖住时还盲点「离开」"


def test_reset_cont_stick():
    """许愿树连续宝箱：压满 3 次熔断后，新结算层 reset 后能正常点继续。"""
    nav.reset_cont_stick()
    key = "点击画面继续@0.50,0.87"
    assert nav._stick(key, "cont") is False
    assert nav._stick(key, "cont") is False
    assert nav._stick(key, "cont") is False
    assert nav._stick(key, "cont") is True, "连续 4 次应触发熔断"
    nav.reset_cont_stick()
    assert nav._stick(key, "cont") is False, "reset 后仍被熔断拦住"


def test_beads_grid_not_taken_as_detail_popup():
    """贝艺廊货架整屏不能被当成详情弹窗（否则 _wait_detail 误判已打开）。"""
    img = _load("beads_cell_missing_20261215_234858.png")
    if img is None:
        print("跳过（无贝艺廊截图样本）")
        return
    from app.tasks import shop_collect as SC
    assert SC._popup_open(img) is False
    dev = FakeDev(img)
    col = SC.BeadsCollector(dev)
    assert col._wait_detail(200, before=img) is None


def test_restart_timer_persists():
    """4 小时重启计时跨程序重启保留；停机超 12h 重新计时。"""
    import tempfile
    import time
    from app.core import runner as R
    old = R.DATA_DIR
    R.DATA_DIR = tempfile.mkdtemp(prefix="xiaoji_restart_")
    try:
        r = object.__new__(R.InstanceRunner)
        r.serial = "127.0.0.1:9999"
        now = time.time()
        r._save_boot_at(now - 3600)
        assert abs(r._load_boot_at() - (now - 3600)) < 3, "1 小时前的计时没恢复"
        r._save_boot_at(now - 13 * 3600)
        assert abs(r._load_boot_at() - now) < 3, "停机超 12h 应重新计时"
    finally:
        R.DATA_DIR = old


if __name__ == "__main__":
    import traceback
    tests = (test_gate_screenshot, test_kicked_screenshot, test_beads_big_soldout_skip,
             test_net_dialog_taps_confirm_button,
             test_plaza_server_error_dismissed_before_leave,
             test_reset_cont_stick, test_beads_grid_not_taken_as_detail_popup,
             test_restart_timer_persists)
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
