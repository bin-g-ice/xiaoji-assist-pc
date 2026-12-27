# -*- coding: utf-8 -*-
"""2026-12-27 v1.5.69 大骚动：蓝钮跳转后角色站上关卡（紫怪/星徽被立绘挡住）
→ 当前位置箭头 + 中心关卡编号 OCR 定位节点并打开详情。

夹具：
  fixtures_riot_map_215745.png  用户实机截图（角色站 4-13，头顶有箭头）
  fixtures_riot_map_214616.png  16448 失败现场（角色站 4-13，无箭头）
  fixtures_riot_main_street.png 主街失败现场（不应产生任何节点候选）
"""
import os
import sys

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app.core import vision as V  # noqa: E402
from app.tasks.chaos import BOX, TPL, ChaosTask  # noqa: E402


def _img(name):
    p = os.path.join(ROOT, "tests", name)
    assert os.path.exists(p), "缺少截图夹具 " + p
    return cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_COLOR)


def test_templates_are_covered_by_character():
    """前提锁定：角色站上节点时紫怪头/底座星徽模板确实低于阈值。"""
    t = ChaosTask()
    for name in ("fixtures_riot_map_215745.png", "fixtures_riot_map_214616.png"):
        img = _img(name)
        ms = V.find_tpl(img, TPL["monster"], BOX["monster"], 0.3)
        bs = V.find_tpl(img, TPL["badge"], BOX["badge"], 0.3)
        assert ms < 0.78, (name, ms)
        assert bs < 0.90, (name, bs)


def test_position_arrow_detected_on_215745_only():
    t = ChaosTask()
    hit = t._position_arrow(_img("fixtures_riot_map_215745.png"))
    assert hit is not None, "应命中角色头顶当前位置箭头"
    assert abs(hit["cx"] - 0.50) < 0.03 and abs(hit["cy"] - 0.49) < 0.03, hit
    assert "箭头" in hit["src"], hit
    # 无箭头帧不误报（角色身上青色装饰不能被当成箭头）
    assert t._position_arrow(_img("fixtures_riot_map_214616.png")) is None
    # 主街帧不误报
    assert t._position_arrow(_img("fixtures_riot_main_street.png")) is None


def test_center_stage_label_all_map_frames():
    t = ChaosTask()
    for name in ("fixtures_riot_map_215745.png", "fixtures_riot_map_214616.png"):
        hit = t._center_stage_label(_img(name))
        assert hit is not None, name
        assert "4-13" in hit["src"], (name, hit)
        assert abs(hit["cx"] - 0.50) < 0.03 and abs(hit["cy"] - 0.50) < 0.03, (name, hit)
    # 主街帧不能认出关卡编号落点
    assert t._center_stage_label(_img("fixtures_riot_main_street.png")) is None


class _Dev:
    def __init__(self, frames):
        self.frames = frames
        self.i = 0
        self.taps = []
        self.logs = []

    def cap(self, max_age=0.0):
        im = self.frames[min(self.i, len(self.frames) - 1)]
        self.i += 1
        return im

    def tap(self, x, y, why=""):
        self.taps.append((round(float(x), 3), round(float(y), 3), why))

    def sleep(self, s):
        pass

    def log(self, m):
        self.logs.append(str(m))

    def back(self, manual=False):
        return True


def test_open_stage_panel_taps_arrow_node_when_templates_missed():
    """模板全灭时 _open_stage_panel 必须用箭头/编号候选点击节点并完成面板确认。"""
    from app.tasks import chaos as chaos_mod
    t = ChaosTask()
    img = _img("fixtures_riot_map_215745.png")
    d = _Dev([img, img, img, img, img, img])
    # 第一次点击后判定为大骚动详情面板
    orig_find = chaos_mod.V.find_tpl
    orig_find_pos = chaos_mod.V.find_tpl_pos
    calls = {"n": 0}

    def _find_tpl(im, name, box, thr):
        return 0.0

    def _find_tpl_pos(im, name, box, thr):
        calls["n"] += 1
        return {"score": 0.0, "cx": 0.0, "cy": 0.0}

    try:
        chaos_mod.V.find_tpl = _find_tpl
        chaos_mod.V.find_tpl_pos = _find_tpl_pos
        # 面板确认：OCR 返回「怪物大骚动」
        orig_read = chaos_mod.ocr.read_text
        state = {"after_tap": False}

        def _read_text(im, box=None, **k):
            if state["after_tap"] and box is None:
                return [{"text": "怪物大骚动", "cx": 0.45, "cy": 0.22}]
            return []
        chaos_mod.ocr.read_text = _read_text

        orig_tap = d.tap

        def _tap(x, y, why=""):
            state["after_tap"] = True
            orig_tap(x, y, why)
        d.tap = _tap
        try:
            ok = t._open_stage_panel(d)
        finally:
            chaos_mod.ocr.read_text = orig_read
    finally:
        chaos_mod.V.find_tpl = orig_find
        chaos_mod.V.find_tpl_pos = orig_find_pos

    assert ok is True, d.logs
    assert d.taps, d.logs
    x, y, why = d.taps[0]
    assert abs(x - 0.50) < 0.03 and abs(y - 0.50) < 0.03, d.taps
    assert ("当前位置箭头" in why) or ("中心关卡编号" in why), d.taps
    assert any("关卡详情已打开" in s for s in d.logs), d.logs


def test_open_stage_panel_no_candidates_on_main_street():
    """主街帧模板全灭且无箭头/编号 → 不产生候选、不盲点。"""
    from app.tasks import chaos as chaos_mod
    t = ChaosTask()
    img = _img("fixtures_riot_main_street.png")
    d = _Dev([img, img, img, img, img])
    orig_find = chaos_mod.V.find_tpl
    orig_find_pos = chaos_mod.V.find_tpl_pos
    try:
        chaos_mod.V.find_tpl = lambda *a, **k: 0.0
        chaos_mod.V.find_tpl_pos = lambda *a, **k: {"score": 0.0, "cx": 0.0, "cy": 0.0}
        ok = t._open_stage_panel(d)
    finally:
        chaos_mod.V.find_tpl = orig_find
        chaos_mod.V.find_tpl_pos = orig_find_pos
    assert ok is False
    assert not d.taps, d.taps


if __name__ == "__main__":
    ok = 0
    fns = [test_templates_are_covered_by_character,
           test_position_arrow_detected_on_215745_only,
           test_center_stage_label_all_map_frames,
           test_open_stage_panel_taps_arrow_node_when_templates_missed,
           test_open_stage_panel_no_candidates_on_main_street]
    for fn in fns:
        try:
            fn()
            print("[PASS]", fn.__name__)
            ok += 1
        except Exception:
            print("[FAIL]", fn.__name__)
            import traceback
            traceback.print_exc()
    print("通过 %d/%d" % (ok, len(fns)))
    sys.exit(0 if ok == len(fns) else 1)
