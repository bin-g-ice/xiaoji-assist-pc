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
import time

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
        "dice_shortage": "dice_shortage",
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


def test_720p_dice_screens_and_ocr_variants():
    """★ 2026-12-24：720p 骰子界面回归。

    - 720p 下 OCR 常把「一次使用所有骰子」漏掉「一」读成「次使用所有骰子」→ 复选框
      识别失败、只能靠固定坐标（偏左）点，勾不上「一次使用所有骰子」只掷了免费次数；
    - 绿色勾像素阈值是 1080p 绝对值 1150，720p ROI 只有 ~1600 像素永远达不到 →
      反复点复选框来回开关。现在按 ROI 面积比例判定。
    """
    from app.tasks.anniversary import DICE_USEALL_WORDS
    t = AnniversaryTask()
    for name, want in (("dice_main", "dice_main"), ("dice_checked", "dice_main"),
                       ("dice_use_free", "dice_use"), ("dice_use_paid", "dice_use"),
                       ("dice_result", "dice_result")):
        im = _img(name)
        sm = cv2.resize(im, (1280, 720), interpolation=cv2.INTER_AREA)
        its = t._its(sm)
        assert t._classify(sm, its) == want, "%s@720p 识别错误" % name
        if name == "dice_checked":
            assert t._green_checked(sm) is True, "720p 已勾选应判 True（比例阈值）"
        if name == "dice_main":
            assert t._green_checked(sm) is False
        if name in ("dice_use_free", "dice_use_paid"):
            assert t._has(its, DICE_USEALL_WORDS, [0.28, 0.58, 0.76, 0.84]), name
    # 真实 720p 用户截图：OCR 读成「次使用所有骰子」，仍要能定位复选框（文字左边界 - 0.03）
    p = os.path.join(ROOT, "tests", "fixtures_anniv_dice.png")
    im = cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_COLOR)
    assert im.shape[:2] == (720, 1280)
    its = t._its(im)
    assert t._classify(im, its) == "dice_main"
    assert t._green_checked(im) is False
    cb = t._has(its, DICE_USEALL_WORDS, [0.54, 0.82, 0.90, 0.95])
    assert cb is not None, "720p 漏「一」也要认得出「一次使用所有骰子」"
    cx = cb["x0"] - 0.030
    assert 0.59 <= cx <= 0.63, "复选框横坐标应落在方框内：%.3f" % cx
    # 未分类弹窗兜底：像骰子使用/确认弹窗的才处理，主界面/棋盘不误判
    assert t._dice_popup([{"text": "确定要使用骰子吗"}, {"text": "确定"}]) is True
    assert t._dice_popup([{"text": "使用翻滚吧幸运骰子"}]) is True
    assert t._dice_popup([{"text": "苹果糖饼干的幸运骰子"}]) is False
    assert t._dice_popup([{"text": "战斗开始"}]) is False


def test_balloon_expedition_result_overlay_720():
    """★ 2026-12-25 用户截图：特别热气球「探险完成！」奖励结算层盖在大界面上。

    大界面标题/剩余时间仍可读 → 旧逻辑判 hub，后续骰子/纪念展对着遮罩空点。
    现在判 balloon_result，点「点击画面继续」收掉；热气球已就绪的大界面仍判 hub。
    """
    t = AnniversaryTask()
    ready = _img("balloon_ready_720")
    assert ready.shape[:2] == (720, 1280)
    assert t._classify(ready, t._its(ready)) == "hub"
    assert t._tpl(ready, "balloon")["score"] >= 0.86

    res = _img("balloon_result_720")
    assert res.shape[:2] == (720, 1280)
    assert t._classify(res, t._its(res)) == "balloon_result"
    assert t._tpl(res, "balloon")["score"] < 0.86

    class D:
        serial = "127.0.0.1:16416"
        logs = []
        taps = []

        def cap(self):
            return res

        def tap(self, x, y, why="", *a, **k):
            self.taps.append((round(float(x), 3), round(float(y), 3), why))

        def sleep(self, s):
            pass

        def back(self):
            raise AssertionError("结算层不应按返回键/点右上 X")

        def log(self, m):
            self.logs.append(m)

        def save_fail_shot(self, tag, img=None):
            pass

    d = D()
    assert t._sub_balloon(d, d.log) is True, d.logs
    assert d.taps and "点击画面继续" in d.taps[0][2], d.taps
    assert abs(d.taps[0][0] - 0.5) < 0.03 and 0.82 <= d.taps[0][1] <= 0.92, d.taps
    assert "探险完成" in " ".join(d.logs), d.logs


def test_dice_shortage_popup_recognized_and_closed():
    """★ 2026-12-28 用户 MuMu 截图（16448）：骰子 0/1 弹「以下道具不足 / 0/1 骰子 /
    前往商城 / 右上 X」模态弹窗，背景「苹果糖饼干的幸运骰子」「掷骰子」仍可读 →
    旧逻辑判 dice_main → 死循环反复点「掷骰子」（弹窗挡住复选框又判未勾上）。
    现在判 dice_shortage → 点弹窗 X 关掉 → 骰子用完收工，不再点掷骰子/不按返回键。"""
    t = AnniversaryTask()
    short = _img("dice_shortage")
    assert t._classify(short, t._its(short)) == "dice_shortage"
    sm = cv2.resize(short, (1280, 720), interpolation=cv2.INTER_AREA)
    assert t._classify(sm, t._its(sm)) == "dice_shortage", "720p 骰子道具不足应可识别"
    # 纪念展的道具不足（绿色「确认」、无前往商城/无骰子背景）仍判 museum_shortage
    ms = _img("museum_shortage")
    assert t._classify(ms, t._its(ms)) == "museum_shortage", "纪念展道具不足不能误判成骰子弹窗"

    taps, logs = [], []
    frames = {"hub": _img("hub"), "short": short, "main": _img("dice_checked")}
    state = {"cur": "hub"}

    class D:
        def cap(self):
            return frames[state["cur"]]

        def tap(self, x, y, why="", *a, **k):
            taps.append((round(float(x), 3), round(float(y), 3), why))
            if why == "幸运骰子图标":
                state["cur"] = "short"
            elif "道具不足弹窗 X" in why:
                state["cur"] = "main"

        def sleep(self, s):
            pass

        def back(self):
            raise AssertionError("骰子道具不足弹窗应点 X 关掉，不应按返回键")

        def log(self, m):
            logs.append(m)

        def save_fail_shot(self, *a, **k):
            pass

    d = D()
    t._back_hub = lambda dev, log, sec=12: True
    assert t._sub_dice(d, d.log) is True, logs
    whys = [w for _, _, w in taps]
    assert "幸运骰子图标" in whys, taps
    assert any("道具不足弹窗 X" in w for w in whys), taps
    assert not any(w == "掷骰子" for w in whys), "骰子 0/1 时不能再去点掷骰子: %s" % taps
    assert not any("勾选" in w for w in whys), "弹窗挡住画面时不能反复点复选框: %s" % taps
    x_tap = [tp for tp in taps if "道具不足弹窗 X" in tp[2]][0]
    assert 0.64 <= x_tap[0] <= 0.72 and 0.23 <= x_tap[1] <= 0.31, x_tap
    s = " ".join(logs)
    assert "以下道具不足" in s and "骰子已用完" in s, logs
    assert state["cur"] == "main", "弹窗应被 X 关掉回到骰子页"


def test_museum_green_reward_bubble_claim():
    """★ 2026-12-25：拼完画卷右下绿色奖励气泡（5+5）要点一下领取，再切下一画卷。"""
    t = AnniversaryTask()
    im = _img("museum_green_reward_720")
    assert im.shape[:2] == (720, 1280)
    assert t._is_green_reward_bubble(im) is True
    assert t._is_green_reward_bubble(_img("museum_recall")) is False
    assert t._classify(im, t._its(im)) == "museum_main"

    taps, logs = [], []

    class D:
        def cap(self):
            return im

        def tap(self, x, y, why="", *a, **k):
            taps.append((round(float(x), 3), round(float(y), 3), why))

        def sleep(self, s):
            pass

        def back(self):
            pass

        def log(self, m):
            logs.append(m)

        def save_fail_shot(self, *a, **k):
            pass

    d = D()
    t._tpl = lambda img, name, thr=None: (
        {"score": 0.95, "cx": 0.5, "cy": 0.5} if name == "museum"
        else {"score": 0.0, "cx": 0.0, "cy": 0.0})
    t._wait_state = lambda dev, log, wants, **kw: ("museum_main", im, t._its(im))
    t._back_hub = lambda dev, log, sec=12: True
    t._sig = lambda img: np.zeros((2, 2))
    orig_green = t._is_green_reward_bubble
    once = [True]

    def green_once(x):
        if not once[0]:
            return False
        once[0] = False
        return orig_green(x)

    t._is_green_reward_bubble = green_once
    assert t._sub_museum(d, logs.append) is True
    claim = [x for x in taps if "领取拼图完成奖励" in x[2]]
    assert claim and abs(claim[0][0] - 0.828) < 0.02 and abs(claim[0][1] - 0.800) < 0.02, taps


def test_special_balloon_countdown_defers_by_hours():
    """★ 2026-12-25：周年庆典特别热气球 08:02:13 = 8 小时，不是一天一次。

    与普通热气球 balloon.py 完全独立：按真实倒计时设 defer_until，
    不标今日完成，到点自动回来收结算/再发车。
    """
    t = AnniversaryTask()
    its = [{"text": "08:02:13", "cx": 0.50, "cy": 0.53}]
    sec = t._balloon_wait(its)
    assert sec == 8 * 3600 + 2 * 60 + 13, sec
    logs = []
    before = time.time()
    assert t._defer_balloon(logs.append, sec, "08:02:13") is False
    assert logs and "到点自动再来" in logs[0], logs
    assert before + sec + 10 <= t.defer_until / 1000.0 <= time.time() + sec + 30, t.defer_until
    assert t._balloon_wait([{"text": "剩余时间", "cx": 0.5, "cy": 0.5}]) == 0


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
