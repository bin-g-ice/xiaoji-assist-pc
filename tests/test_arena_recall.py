# -*- coding: utf-8 -*-
"""竞技场 OCR 提速后的关键词召回回归测试（2026-12-15）。

提速手段：_ocr_has 从全屏 scale=1.0 改成 scale=0.75。
风险：缩小后大字关键词可能识别不到 → 界面判据失效 → 静默错误
      （明明在准备页却认为不在，继续点卡/不点战斗开始）。
本测试用真实竞技场准备页截图做真值样本，锁住"战斗开始/快速上阵"
在 scale=0.75 下必须召回。去掉 0.75 或换成 0.5 时应该变红。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cv2
import numpy as np
from app.core import ocr
from app.tasks.arena import ArenaTask

FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       "fixtures_arena_prepare.png")


def load_fixture():
    # cv2.imread 在 Windows 中文路径下会静默失败，必须用 fromfile+imdecode。
    buf = np.fromfile(FIXTURE, dtype=np.uint8)
    img = cv2.imdecode(buf, cv2.IMREAD_COLOR)
    assert img is not None, "真值样本读取失败: %s" % FIXTURE
    return img


def test_prepare_keywords_at_075():
    """准备页大字：scale=0.75 必须仍能识别"战斗开始"。"""
    ocr.clear_cache()
    img = load_fixture()
    items = ocr.read_text(img, scale=0.75)
    texts = [it["text"] for it in items]
    assert any("战斗开始" in t for t in texts), (
        "scale=0.75 没认出「战斗开始」→ 提速过头，准备页判据会失效。texts=%s" % texts)


def test_quick_lineup_at_075():
    """准备页另一个大字「快速上阵」也应召回（佐证 0.75 没丢大字）。"""
    ocr.clear_cache()
    img = load_fixture()
    items = ocr.read_text(img, scale=0.75)
    texts = [it["text"] for it in items]
    assert any("快速上阵" in t for t in texts), (
        "scale=0.75 没认出「快速上阵」。texts=%s" % texts)


def test_arena_task_on_prepare():
    """端到端：ArenaTask._on_prepare 在 0.75 缩略图上必须判为准备页。"""
    ocr.clear_cache()
    img = load_fixture()
    task = ArenaTask()
    assert task._on_prepare(img), (
        "真值准备页被 _on_prepare 判为 False → 点卡后会重复点卡，不能提速")


def test_full_scale_still_works():
    """默认 scale=1.0 仍保留精确识别能力（小字路径不受影响）。"""
    ocr.clear_cache()
    img = load_fixture()
    items = ocr.read_text(img)
    texts = [it["text"] for it in items]
    assert any("战斗开始" in t for t in texts), (
        "默认 scale=1.0 竟然认不出「战斗开始」，基础识别坏了。texts=%s" % texts)


if __name__ == "__main__":
    test_prepare_keywords_at_075()
    print("PASS prepare_keywords_at_075")
    test_quick_lineup_at_075()
    print("PASS quick_lineup_at_075")
    test_arena_task_on_prepare()
    print("PASS arena_task_on_prepare")
    test_full_scale_still_works()
    print("PASS full_scale_still_works")
    print("ALL PASS")
