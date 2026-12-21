# -*- coding: utf-8 -*-
"""实证战场（yanshi）回归测试：用 1920x1080 实机截图做 fixture。

验证：
  - 7 个紧裁模板在目标界面 ≥0.95、不相关界面 ≤0.6（开发规范第三章）；
  - 各状态分类（主界面/冒险/赛季/列表/关卡/准备页/快转弹窗/结算层/次数用完通知）；
  - 可战斗次数读取、5 个关卡定位（含卡片露半截时的 partial 提示）；
  - 次数用完通知只按返回键、绝不点「补充」；
  - 任务注册/轮询间隔/设置默认值/配置迁移；更新公告解析。
"""
import json
import os
import sys

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app.config import DEFAULT_CONFIG, NEW_DEFAULT_TASKS, TASK_ORDER, ensure_new_tasks
from app.core import vision as V
from app.core.runner import TASK_INTERVAL_MIN
from app.core.settings import DEFAULTS
from app.tasks import REGISTRY
from app.tasks.yanshi import BOX, LEVELS, TPL, YanshiTask

FIX = os.path.dirname(os.path.abspath(__file__))


def _img(name):
    p = os.path.join(FIX, name)
    data = np.fromfile(p, dtype=np.uint8)
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def _score(img, tpl):
    """不用阈值取原始最高匹配分。"""
    got = V.match_region(img, TPL[tpl], BOX[tpl])
    if got is None:
        return 0.0
    roi, t, _, _ = got
    res = cv2.matchTemplate(roi, t, cv2.TM_CCOEFF_NORMED)
    return float(res.max()) if res.size else 0.0


def test_templates_tight_and_discriminative():
    cases = [
        ("card", "fixtures_yz_season.png", ["fixtures_yz_list.png", "fixtures_yz_main.png"]),
        ("enter", "fixtures_yz_list.png", ["fixtures_yz_stage.png", "fixtures_yz_main.png"]),
        ("prep", "fixtures_yz_stage.png", ["fixtures_yz_prep.png", "fixtures_yz_season.png"]),
        ("fast", "fixtures_yz_prep.png", ["fixtures_yz_stage.png", "fixtures_yz_list.png"]),
        ("max", "fixtures_yz_fast_dialog.png", ["fixtures_yz_list.png", "fixtures_yz_prep.png"]),
        ("fast_ok", "fixtures_yz_fast_dialog.png", ["fixtures_yz_prep.png", "fixtures_yz_list.png"]),
        ("done", "fixtures_yz_settle.png", ["fixtures_yz_stage.png", "fixtures_yz_list.png"]),
    ]
    for tpl, target, others in cases:
        s = _score(_img(target), tpl)
        assert s >= 0.95, "模板 %s 在目标图 %s 只有 %.2f" % (tpl, target, s)
        for other in others:
            s2 = _score(_img(other), tpl)
            assert s2 <= 0.6, "模板 %s 在不相关图 %s 误匹配 %.2f" % (tpl, other, s2)


def test_classify_all_screens():
    t = YanshiTask()
    expect = {
        "fixtures_yz_main.png": "main",
        "fixtures_yz_adv.png": "adv",
        "fixtures_yz_season.png": "season",
        "fixtures_yz_list.png": "list",
        "fixtures_yz_list_down.png": "list",
        "fixtures_yz_stage.png": "stage",
        "fixtures_yz_prep.png": "prep",
        "fixtures_yz_fast_dialog.png": "fast_dialog",
        "fixtures_yz_settle.png": "settle",
        "fixtures_yz_no_count.png": "no_count",
    }
    for name, want in expect.items():
        img = _img(name)
        its = t._ocr(img)
        got = t._classify(img, its)
        assert got == want, "%s 识别为 %s，期望 %s" % (name, got, want)


def test_counts_and_level_lookup():
    t = YanshiTask()
    for name in ("fixtures_yz_list.png", "fixtures_yz_list_down.png", "fixtures_yz_stage.png"):
        its = t._ocr(_img(name))
        assert t._read_counts(its) == 1, name + " 次数读取错误"
    its = t._ocr(_img("fixtures_yz_no_count.png"))
    assert t._read_counts(its) == 0

    its = t._ocr(_img("fixtures_yz_list.png"))
    btn, partial = t._find_level_enter(its, LEVELS[0]["name"], LEVELS[0]["owner"])
    assert btn and 0.8 < btn["cx"] < 0.9 and 0.38 < btn["cy"] < 0.46
    btn, partial = t._find_level_enter(its, LEVELS[1]["name"], LEVELS[1]["owner"])
    assert btn and 0.62 < btn["cy"] < 0.70
    # 第 3 关只露出标题行、进按钮被顶部遮住 → partial，让主流程小幅下滑
    btn, partial = t._find_level_enter(its, LEVELS[2]["name"], LEVELS[2]["owner"])
    assert btn is None and partial is not None and partial["cy"] > 0.74

    its = t._ocr(_img("fixtures_yz_list_down.png"))
    btn, partial = t._find_level_enter(its, LEVELS[3]["name"], LEVELS[3]["owner"])
    assert btn and 0.46 < btn["cy"] < 0.53
    btn, partial = t._find_level_enter(its, LEVELS[4]["name"], LEVELS[4]["owner"])
    assert btn and 0.70 < btn["cy"] < 0.78


def test_no_count_dialog_only_back():
    """次数用完通知：只按返回键，绝不点「补充」。"""
    t = YanshiTask()
    calls = []

    class Dev:
        log = staticmethod(lambda s: calls.append("log:" + s))

        def back(self):
            calls.append("back")

        def sleep(self, s):
            pass

    t._close_dialog_by_back(Dev(), Dev.log, "次数用完通知")
    assert "back" in calls
    assert [c for c in calls if c == "back"] == ["back"]  # 只按一次返回键
    assert not any(c.startswith("tap") for c in calls)


def test_registration_and_defaults():
    assert "yanshi" in REGISTRY
    assert any(k == "yanshi" for k, _ in TASK_ORDER)
    assert "yanshi" in NEW_DEFAULT_TASKS
    assert TASK_INTERVAL_MIN["yanshi"] == 60
    assert DEFAULTS["yanshi_level"] == 0
    cfg = dict(DEFAULT_CONFIG)
    cfg["instances"] = [{"serial": "x", "tasks": []}]
    ensure_new_tasks(cfg)
    assert "yanshi" in cfg["instances"][0]["tasks"]


def test_announce_notes_parse():
    from app.ui.announce_ui import parse_notes
    notes = ("【新功能 · 实证战场】每天一次\n- 关卡可选\n\n【新功能 · 更新公告】\n- 看公告\n")
    secs = parse_notes(notes)
    assert len(secs) == 2
    assert secs[0]["title"] == "新功能 · 实证战场"
    assert secs[0]["items"][-1] == ("li", "关卡可选")
    assert secs[1]["items"] == [("li", "看公告")]


def test_announce_pending_version_normalized():
    """GitHub tag 是 v1.5.36，APP_VERSION 不带 v —— 公告不能因此不弹。"""
    import tempfile
    from app.core import updater
    old = updater.ANNOUNCE_FILE
    try:
        with tempfile.TemporaryDirectory() as d:
            updater.ANNOUNCE_FILE = os.path.join(d, "announce_pending.json")
            assert updater.save_pending_announce("v1.5.36", "新功能")
            data = updater.load_pending_announce("1.5.36")
            assert data and data["version"] == "1.5.36" and data["notes"] == "新功能"
            assert updater.load_pending_announce("1.5.35") is None
            updater.clear_pending_announce()
    finally:
        updater.ANNOUNCE_FILE = old


def test_announce_snooze_and_bundled():
    """每次启动都弹；勾选后只在本版本静音，更新到新版本自动恢复。"""
    import tempfile
    from app.core import updater
    old1, old2 = updater.ANNOUNCE_SNOOZE_FILE, updater.WHATSNEW_FILE
    try:
        with tempfile.TemporaryDirectory() as d:
            updater.ANNOUNCE_SNOOZE_FILE = os.path.join(d, "snoozed.json")
            updater.WHATSNEW_FILE = os.path.join(d, "whatsnew.json")
            assert not updater.is_announce_snoozed("1.5.37")
            with open(updater.WHATSNEW_FILE, "w", encoding="utf-8") as f:
                json.dump({"version": "1.5.37", "notes": "内置公告"}, f)
            assert updater.load_bundled_announce("1.5.37")["notes"] == "内置公告"
            assert updater.load_bundled_announce("1.5.38") is None
            updater.set_announce_snoozed("v1.5.37")
            assert updater.is_announce_snoozed("1.5.37")
            assert not updater.is_announce_snoozed("1.5.38")
    finally:
        updater.ANNOUNCE_SNOOZE_FILE, updater.WHATSNEW_FILE = old1, old2
