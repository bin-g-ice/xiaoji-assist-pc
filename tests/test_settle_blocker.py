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


if __name__ == "__main__":
    import traceback
    ok = 0
    for fn in (test_gate_screenshot, test_kicked_screenshot, test_beads_big_soldout_skip):
        try:
            fn()
            print("[PASS]", fn.__name__)
            ok += 1
        except Exception:
            print("[FAIL]", fn.__name__)
            traceback.print_exc()
    print("通过 %d/3" % ok)
    sys.exit(0 if ok == 3 else 1)
