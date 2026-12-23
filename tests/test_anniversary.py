# -*- coding: utf-8 -*-
"""3周年纪念庆典（周年庆典）识别与流程回归测试。

用 2026-12-24 用户全流程实机截图验证：
  - 主界面入口 / 大界面 / 热气球探险基地 / 发车倒计时；
  - 幸运骰子主界面（免费/自带两种掷骰按钮、勾选框状态）、使用弹窗、投掷完毕；
  - 纪念展空白画卷、一次回忆弹窗、已获得、自选宝箱确认、道具不足、动画跳过；
  - 三个子功能默认全开，且可在设置里单独关闭；
  - 任务注册 / 配置迁移 / UI 专属设置存在。
"""
import os
import sys

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app.config import TASK_ORDER, ensure_new_tasks  # noqa: E402
from app.core import settings  # noqa: E402
from app.tasks import REGISTRY  # noqa: E402
from app.tasks.anniversary import AnniversaryTask, SUB_KEYS  # noqa: E402

FIX = os.path.join(ROOT, "tests", "fixtures_anniv")


def _img(name):
    p = os.path.join(FIX, name + ".png")
    return cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_COLOR)


def test_classify_all_16_real_screens():
    t = AnniversaryTask()
    want = {
        "main": "main", "hub": "hub", "hub_cd": "hub", "balloon_base": "balloon_base",
        "dice_main": "dice_main", "dice_checked": "dice_main",
        "dice_use_free": "dice_use", "dice_use_paid": "dice_use",
        "dice_result": "dice_result",
        "museum_main": "museum_main", "museum_done": "museum_main",
        "museum_recall": "museum_recall", "museum_get": "museum_get",
        "museum_chest": "museum_chest", "museum_shortage": "museum_shortage",
        "story": "story",
    }
    for name, expected in want.items():
        im = _img(name)
        got = t._classify(im, t._its(im))
        assert got == expected, "%s 期望 %s，实际 %s" % (name, expected, got)


def test_templates_and_checkbox():
    t = AnniversaryTask()
    assert t._tpl(_img("main"), "entry")["score"] >= 0.72
    hub = _img("hub")
    for k in ("balloon", "dice", "museum"):
        assert t._tpl(hub, k)["score"] >= 0.86, "%s 模板在大界面未命中" % k
    # 发车后热气球图标被倒计时替换
    assert t._tpl(_img("hub_cd"), "balloon")["score"] < 0.86
    assert t._tpl(_img("story"), "skip")["score"] >= 0.85
    assert t._green_checked(_img("dice_main")) is False
    assert t._green_checked(_img("dice_checked")) is True


def test_key_buttons_on_each_popup():
    t = AnniversaryTask()
    for name in ("dice_use_free", "dice_use_paid"):
        im = _img(name)
        its = t._its(im)
        assert t._has(its, ["最多"], [0.55, 0.52, 0.72, 0.66]), name
        assert t._has(its, ["一次使用所有骰子"], [0.32, 0.64, 0.68, 0.79]), name
    # 「掷骰子」OCR 常识别为「掷般子」，_norm 已归一
    d = _img("dice_main")
    assert t._has(t._its(d), ["掷骰子"], [0.75, 0.68, 0.99, 0.92])
    assert t._has(t._its(_img("dice_result")), ["点击完成"], [0.30, 0.87, 0.70, 0.99])
    r = _img("museum_recall")
    rits = t._its(r)
    assert t._has(rits, ["最多"], [0.55, 0.52, 0.72, 0.66])
    assert t._has(rits, ["回忆拼图"], [0.30, 0.62, 0.70, 0.78])
    assert t._has(t._its(_img("museum_get")), ["点击以继续"], [0.30, 0.85, 0.70, 0.99])
    assert t._has(t._its(_img("museum_chest")), ["确认"], [0.30, 0.58, 0.70, 0.80])
    assert t._has(t._its(_img("museum_shortage")), ["以下道具不足"])


def test_registration_defaults_and_sub_switches():
    assert ("anniversary", "周年庆典") in TASK_ORDER
    assert "anniversary" in REGISTRY and REGISTRY["anniversary"] is AnniversaryTask
    assert [k for k, _ in SUB_KEYS] == ["balloon", "dice", "museum"]
    for k, _ in SUB_KEYS:
        assert settings.DEFAULTS.get("anniv_" + k) is True, "默认应全部勾选"
    cfg = {"instances": [{"tasks": ["production"]}]}
    assert ensure_new_tasks(cfg) is True
    assert "anniversary" in cfg["instances"][0]["tasks"]
    assert cfg["added_tasks"].count("anniversary") == 1
    assert ensure_new_tasks(cfg) is False
    cfg["instances"][0]["tasks"].remove("anniversary")
    assert ensure_new_tasks(cfg) is False


def test_run_respects_sub_switches():
    class D:
        serial = "127.0.0.1:16416"
        logs = []

        def log(self, m):
            self.logs.append(m)

        def save_fail_shot(self, tag, img=None):
            pass

    t = AnniversaryTask()
    old = settings.get
    try:
        settings.get = lambda k, d=None, serial=None: (
            False if k in ("anniv_balloon", "anniv_dice", "anniv_museum") else d)
        d = D()
        assert t.run(d) is True
        assert "三个子功能均未勾选" in " ".join(d.logs), d.logs
    finally:
        settings.get = old


def run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    bad = 0
    for fn in tests:
        try:
            fn()
            print("PASS", fn.__name__)
        except Exception as e:
            bad += 1
            print("FAIL", fn.__name__, "::", e)
    print("%d/%d PASS" % (len(tests) - bad, len(tests)))
    return bad


if __name__ == "__main__":
    sys.exit(1 if run_all() else 0)
