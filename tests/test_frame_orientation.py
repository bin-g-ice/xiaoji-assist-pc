# -*- coding: utf-8 -*-
"""2026-12-24 截图方向异常 + _settle 认不出主界面熔断回归。

实机背景（16448 / 2026-12-24 03:55 定时重启后）：
  MuMu 共享内存/adb 连续约 2 小时返回 1080x1920 竖屏帧（实际是横屏画面
  逆时针旋转 90°）。全部模板/OCR 坐标按 1920x1080 横屏写，竖屏帧下
  全错位：_settle 认不出主界面、back_to_main 按返回 8 次关不掉公告弹窗，
  05:22~06:00 四个任务白耗 25 分钟全失败。

覆盖：
  1. normalize_frame 把竖屏帧旋正为横屏，方向由实机公告页 X 模板分锁死；
     顺时针（错误假设）必须让 X 分掉到阈值下，测试变红。
  2. Device.cap() 统一入口纠正方向、self.w/h 与点击坐标一致、日志限频。
  3. _settle() 认不出主界面时标记 unknown 并进问题收集。
  4. 主循环 _settle_block == "unknown" 时熔断，不放行任务（AST 锁死）。

直接 `python tests/test_frame_orientation.py` 运行。
"""
import ast
import os
import sys
import time

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app.core import nav, runner as runner_mod  # noqa: E402
from app.core import device as device_mod  # noqa: E402
from app.core.device import Device, normalize_frame  # noqa: E402
from app.core.runner import InstanceRunner  # noqa: E402

FIX = os.path.join(ROOT, "tests", "fixtures_orient", "orient_announce_portrait.png")
X_THR = 0.74


def _portrait():
    assert os.path.exists(FIX), "缺少竖屏实机夹具 " + FIX
    return cv2.imdecode(np.fromfile(FIX, dtype=np.uint8), cv2.IMREAD_COLOR)


def test_normalize_frame_real_portrait():
    """竖屏公告帧旋正后 X 命中；原始竖屏与顺时针旋转都不命中（锁死方向）。"""
    raw = _portrait()
    assert raw.shape[:2] == (1920, 1080), "夹具应为 1080x1920 竖屏图"

    # 原始竖屏帧：所有按横屏写的模板坐标全部错位
    assert (nav.find_x(raw) or {}).get("score", 0) < X_THR, "竖屏帧不该命中公告 X"

    fixed, rotated = normalize_frame(raw)
    assert rotated is True
    assert fixed.shape[:2] == (1080, 1920), "纠正后必须回到 1920x1080 横屏"
    hit = nav.find_x(fixed)
    assert hit is not None and hit.get("score", 0) >= X_THR, "旋正后公告 X 应命中：%r" % hit
    assert 0.88 <= hit["cx"] <= 0.97 and 0.03 <= hit["cy"] <= 0.12, \
        "公告 X 落点不对：%r" % hit

    # 横屏帧原样返回，不重复旋转
    fixed2, rotated2 = normalize_frame(fixed)
    assert rotated2 is False and fixed2 is fixed

    # 反向验证：若方向猜错（顺时针），文字上下颠倒、X 分必掉到阈值下
    cw = np.ascontiguousarray(cv2.rotate(raw, cv2.ROTATE_90_CLOCKWISE))
    assert (nav.find_x(cw) or {}).get("score", 0) < X_THR, "顺时针旋转不应命中公告 X"


def test_device_cap_rotates_and_keeps_coords():
    """Device.cap() 统一入口纠正方向，w/h 与点击坐标一致，日志限频。"""
    raw = _portrait()
    fixed, _ = normalize_frame(raw)
    orig = device_mod.mumusdk.capture_for_serial
    device_mod.mumusdk.capture_for_serial = lambda serial, install=None: raw
    dev = Device("127.0.0.1:9999")
    logs = []
    dev.logger = logs.append
    try:
        frame = dev.cap()
        assert frame.shape[:2] == (1080, 1920)
        assert dev.w == 1920 and dev.h == 1080, "w/h 必须对应旋正后的横屏"
        assert dev.frame_rotated_streak == 1
        assert any("截图方向异常" in m for m in logs), "方向异常必须留日志"
        assert sum("截图方向异常" in m for m in logs) == 1

        # 同帧缓存复用不会重复刷日志
        assert dev.cap() is frame
        assert dev.frame_rotated_streak == 1
        assert sum("截图方向异常" in m for m in logs) == 1

        # 恢复横屏后计数清零
        device_mod.mumusdk.capture_for_serial = lambda serial, install=None: fixed
        dev.invalidate()
        assert dev.cap() is fixed
        assert dev.frame_rotated_streak == 0
    finally:
        device_mod.mumusdk.capture_for_serial = orig


class FakeDev:
    def __init__(self, img):
        self.img = img
        self.frame_rotated_streak = 0
        self.issues = []
        self.shots = []

    def cap(self):
        return self.img

    def sleep(self, s):
        pass

    def save_fail_shot(self, name, img=None):
        self.shots.append(name)

    def note_issue(self, kind, detail="", extra=None, tag=None, img=None):
        self.issues.append((kind, detail, extra))


def test_settle_unknown_blocks_tasks():
    """_settle 认不出主界面时标记 unknown + 进问题收集；主循环必须熔断。"""
    r = object.__new__(InstanceRunner)
    r.dev = FakeDev(_portrait())
    logs = []
    r.log = logs.append
    r._settle_block = ""
    r._settle_unknown = 0

    orig_settle = runner_mod.nav.settle_into_game
    runner_mod.nav.settle_into_game = lambda dev, info=None: (info.update({}) or False)
    try:
        assert r._settle() is False
        assert r._settle_block == "unknown", "未标记 unknown，主循环会放行任务"
        assert r.dev.issues and r.dev.issues[0][0] == "主界面未认出"
        assert any("还是没认出主界面" in m for m in logs)
    finally:
        runner_mod.nav.settle_into_game = orig_settle

    # AST 锁死：主循环里 not self._settle() 分支必须处理 unknown 并 continue，
    # 不能退回「_settle_block 留空 → 照旧跑 24 个任务」的老逻辑。
    src = open(os.path.join(ROOT, "app", "core", "runner.py"), encoding="utf-8").read()
    tree = ast.parse(src)
    fn = next(n for n in ast.walk(tree)
              if isinstance(n, ast.FunctionDef) and n.name == "_loop_body")
    found = False
    for node in ast.walk(fn):
        if not isinstance(node, ast.If):
            continue
        test = ast.unparse(node.test)
        if "not self._settle()" in test:
            body = ast.unparse(node)
            assert '"unknown"' in body or "'unknown'" in body, "主循环没处理 unknown 分支"
            assert "continue" in body
            found = True
    assert found, "找不到 _settle 熔断分支"


if __name__ == "__main__":
    import traceback
    tests = (test_normalize_frame_real_portrait,
             test_device_cap_rotates_and_keeps_coords,
             test_settle_unknown_blocks_tasks)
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
