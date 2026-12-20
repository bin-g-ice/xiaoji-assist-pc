# -*- coding: utf-8 -*-
"""糖果擂台赛（新任务）识别/安全闸回归测试。

用真实过程截图作为 fixture 验证：
  - 冒险·全新模式抽屉 →「糖果擂台赛」卡片 + 卡片倒计时「13天16:04」；
  - 主界面 / 对手列表 / 编队页 / 结算页（无按钮帧、有按钮帧）识别；
  - 票数读取（主界面/列表「5」，编队页「5/5」）；
  - 对手列表只点**最上面一行**的「战斗」（不点下面排名低的）；
  - 结算页只点右下角「离开」（绝不点「前往王国」）；无按钮帧只在中央空白处点；
  - 次数用完提示只按返回键（不点确认/购买）；疑似购买弹窗绝不点确认；
  - 安全闸：不在预期界面 / 右上角货币栏一律禁点；
  - 赛季剩余时间解析与到期闸；旧配置自动补上新任务 key。
"""
import os
import sys

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app.config import ensure_new_tasks
from app.core import vision as V
from app.tasks.candy_arena import CandyArenaTask

FIX = os.path.dirname(os.path.abspath(__file__))


def _img(name):
    p = os.path.join(FIX, name)
    data = np.fromfile(p, dtype=np.uint8)
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


class FakeDev:
    def __init__(self):
        self.taps = []
        self.logs = []
        self.fails = []
        self.swipes = []
        self.backs = 0

    def cap(self):
        return None

    def tap(self, x, y, src=""):
        self.taps.append((round(x, 3), round(y, 3), src))

    def swipe(self, *a, **k):
        self.swipes.append(a)

    def back(self):
        self.backs += 1

    def sleep(self, s):
        pass

    def log(self, msg):
        self.logs.append(msg)

    def save_fail_shot(self, tag, img=None):
        self.fails.append(tag)


class CapDev(FakeDev):
    """固定画面设备：用于验证安全闸与点击落点（不在预期界面时绝不点击）。"""

    def __init__(self, img):
        FakeDev.__init__(self)
        self.img = img

    def cap(self):
        return self.img


def test_classify_states():
    t = CandyArenaTask()
    cases = [("fixtures_ca_adv.jpg", "adv"), ("fixtures_ca_main.jpg", "ca_main"),
             ("fixtures_ca_list.jpg", "ca_list"), ("fixtures_ca_team.jpg", "ca_team"),
             ("fixtures_ca_res1.jpg", "ca_result"), ("fixtures_ca_res2.jpg", "ca_result"),
             ("fixtures_ca_notice.jpg", "notice"), ("fixtures_ca_upgr.jpg", "upgr")]
    for fn, want in cases:
        img = _img(fn)
        got = t._classify(img)
        assert got == want, "%s 应判为 %s，实际 %s" % (fn, want, got)


def test_adv_card_and_season_time():
    t = CandyArenaTask()
    img = _img("fixtures_ca_adv.jpg")
    its = t._ocr(img)
    assert t._on_adv(its), "冒险抽屉没识别"
    sc = V.find_tpl(img, "candy_arena_card.png", [0.0, 0.14, 1.0, 0.50], 0.85)
    assert sc >= 0.90, "糖果擂台赛卡片标题模板未命中：%.2f" % sc
    tit = t._has(its, ["糖果擂台赛"], [0.0, 0.14, 1.0, 0.50])
    assert tit, "OCR 没找到糖果擂台赛标题"
    left = t._card_season_left(its, tit["cx"])
    want = 13 * 86400 + 16 * 3600 + 4 * 60
    assert left == want, "卡片倒计时应为 13天16:04（%d 秒），实际 %r" % (want, left)


def test_tickets_read():
    t = CandyArenaTask()
    assert t._read_tickets(_img("fixtures_ca_main.jpg")) == 5, "主界面票数应读出 5"
    assert t._read_tickets(_img("fixtures_ca_list.jpg")) == 5, "对手列表票数应读出 5"
    assert t._read_tickets(_img("fixtures_ca_team.jpg")) == 5, "编队页票数应读出 5/5 → 5"


def test_fight_buttons_sorted_topmost():
    t = CandyArenaTask()
    img = _img("fixtures_ca_list.jpg")
    its = t._ocr(img)
    assert t._on_ca_list(img, its), "对手列表没识别"
    hits = t._fight_buttons(img)
    assert len(hits) >= 3, "应至少识别到 3 个「战斗」按钮：%r" % hits
    ys = [h["cy"] for h in hits]
    assert ys == sorted(ys), "战斗按钮应按 cy 升序（最上面优先）：%r" % ys
    assert abs(ys[0] - 0.259) < 0.02, "最上面（第1名）的「战斗」应在 y≈0.259：%r" % hits[0]
    assert ys[0] < ys[1] - 0.10, "第 1 行和第 2 行按钮应明显分开：%r" % ys
    assert all(0.86 < h["cx"] < 0.94 for h in hits), "按钮 x 应 ≈0.90：%r" % hits


def test_tap_only_topmost_fight():
    t = CandyArenaTask()
    img = _img("fixtures_ca_list.jpg")
    d = CapDev(img)
    r = t._tap_top_fight(d, d.log)
    assert r is not None, "没有点出「战斗」"
    assert len(d.taps) == 1, "应只点一次：%r" % (d.taps,)
    x, y, _ = d.taps[0]
    assert abs(y - 0.259) < 0.02, "应点最上面的战斗（y≈0.259），实际 y=%.3f" % y
    assert y < 0.40, "绝不允许点到下面排名低的按钮（y=%.3f）" % y
    assert r["n"] >= 3 and r["score"] >= 0.90, "应识别到多个战斗按钮且取最上面：%r" % r
    assert any("最上方" in m for m in d.logs), d.logs[-3:]


def test_tap_challenge_blocked_when_not_main():
    t = CandyArenaTask()
    d = CapDev(_img("fixtures_ca_list.jpg"))
    assert t._tap_challenge(d, d.log) is False and d.taps == [], \
        "不在糖果擂台赛主界面仍点了挑战：%r" % (d.taps,)
    assert any("不在糖果擂台赛主界面" in m for m in d.logs), d.logs[-3:]


def test_card_title_ocr_typo_and_left_edge():
    """★ 2026-12-21 排查：卡片半露在左缘时 OCR 把「糖」认成「唐」→ 不能判成活动下线。"""
    t = CandyArenaTask()
    its = [{"text": "唐果擂台赛", "cx": 0.06, "cy": 0.29},
           {"text": "S8赛季", "cx": 0.05, "cy": 0.35}]
    tit = t._find_card_title(its)
    assert tit is not None and abs(tit["cx"] - 0.06) < 1e-6, "OCR 错字「唐果擂台赛」应认出：%r" % (tit,)
    # 不在卡片区域的文本不算
    assert t._find_card_title([{"text": "糖果擂台赛", "cx": 0.5, "cy": 0.62}]) is None
    # 正常标题仍识别
    assert t._find_card_title([{"text": "糖果擂台赛", "cx": 0.604, "cy": 0.292}]) is not None


def test_adv_card_click_point():
    t = CandyArenaTask()
    d = CapDev(_img("fixtures_ca_adv.jpg"))
    r = t._tap_card(d, d.log)
    # 固定画面停在冒险抽屉 → 等 8 次仍没进入活动界面 → 返回 False；但卡片只点一次
    assert r is False, "固定 adv 画面不应判为进入成功：%r" % (r,)
    assert len(d.taps) == 1, "卡片应只点一次：%r" % (d.taps,)
    x, y, _ = d.taps[0]
    assert abs(x - 0.604) < 0.03 and abs(y - 0.512) < 0.04, "卡片落点异常：%r" % (d.taps[0],)
    assert t.completed_today is None, "卡片还在且时间未到，不应标记今日完成"


def test_wait_result_clicks_leave_not_go_kingdom():
    t = CandyArenaTask()
    img = _img("fixtures_ca_res2.jpg")
    its = t._ocr(img)
    lv = t._find_leave(its)
    assert lv is not None and abs(lv["cx"] - 0.915) < 0.02 and lv["cy"] > 0.87, \
        "「离开」应读出右下角 (0.915,0.905)：%r" % (lv,)
    assert not (0.74 < lv["cx"] < 0.80), "不能把左侧「前往王国」当成「离开」"
    d = CapDev(img)
    st = t._wait_result(d, d.log, 30)
    assert st == "left", "结算页应点离开并返回 left：%s" % st
    assert len(d.taps) == 1, "应只点一次离开：%r" % (d.taps,)
    x, y, _ = d.taps[0]
    assert abs(x - 0.915) < 0.02 and abs(y - 0.905) < 0.02, "离开落点异常：%r" % (d.taps[0],)
    assert not any(0.74 < tx < 0.80 for tx, _, _ in d.taps), "绝不能点「前往王国」：%r" % (d.taps,)


def test_wait_result_no_leave_only_blank_center():
    """无按钮帧（结算动画中）：只在中央空白处点，绝不点「前往王国」/「离开」/货币栏。"""
    t = CandyArenaTask()
    d = CapDev(_img("fixtures_ca_res1.jpg"))
    st = t._wait_result(d, d.log, 30)
    assert st == "stuck", "固定无按钮帧多次尝试后应停手：%s" % st
    assert d.taps, "应尝试点中央空白处露出按钮"
    for x, y, _ in d.taps:
        assert abs(x - 0.50) < 0.02 and abs(y - 0.35) < 0.02, \
            "无按钮帧只能点中央空白处：%r" % (d.taps,)
        assert not (x > 0.74 and y < 0.13), "点了右上角货币栏：%r" % (d.taps,)
    assert any("candy_arena_no_leave" == f for f in d.fails), d.fails


def test_wait_result_already_on_list_no_click():
    t = CandyArenaTask()
    d = CapDev(_img("fixtures_ca_list.jpg"))
    st = t._wait_result(d, d.log, 10)
    assert st == "left" and d.taps == [], "已在列表不应再点击：%r %r" % (st, d.taps)


def test_safety_gate_blocks_wrong_screen_and_currency_bar():
    t = CandyArenaTask()
    # 1) 编队页上想按「对手列表」白名单点「战斗」→ 拒绝
    d = CapDev(_img("fixtures_ca_team.jpg"))
    ok = t._gtap(d, 0.899, 0.259, "模板:最上方战斗", "对手列表最上方「战斗」",
                 ("ca_list",), img=d.img)
    assert ok is False and d.taps == [], "不在预期界面仍然点击了：%r" % (d.taps,)
    assert any("安全闸" in m for m in d.logs) and "candy_arena_safety_stop" in d.fails
    # 滑动同理
    ok = t._gswipe(d, 0.78, 0.52, 0.22, 0.52, 600, "卡片滑动", ("adv",), img=d.img)
    assert ok is False and d.swipes == []
    # 2) 结算页上点在右上角货币栏（x>0.74 且 y<0.13）→ 硬禁
    res = _img("fixtures_ca_res2.jpg")
    d2 = CapDev(res)
    ok = t._gtap(d2, 0.90, 0.08, "图色:随便", "右上角", ("ca_result",), img=res)
    assert ok is False and d2.taps == [], "右上角货币栏被点了：%r" % (d2.taps,)
    assert any("货币栏" in m for m in d2.logs), d2.logs[-3:]


def test_buyout_only_back_no_click():
    t = CandyArenaTask()
    img = _img("fixtures_ca_list.jpg")
    its = [{"text": "今日挑战次数已用完", "cx": 0.5, "cy": 0.30},
           {"text": "确认", "cx": 0.5, "cy": 0.62}]
    assert t._bought_out_open(its), "次数用完提示没识别"
    d = CapDev(img)
    t._dismiss_buyout(d, img, its, d.log)
    assert d.taps == [] and d.backs == 1, "次数用完只按返回键，不许点确认/购买：%r backs=%d" % (d.taps, d.backs)


def test_purchase_dialog_never_confirms():
    t = CandyArenaTask()
    img = _img("fixtures_ca_list.jpg")
    its = [{"text": "是否花费50钻石购买挑战次数？", "cx": 0.5, "cy": 0.30},
           {"text": "确认", "cx": 0.5, "cy": 0.62}]
    d = CapDev(img)
    t._confirm_warn(d, img, its, ("buyout",))
    assert d.taps == [], "疑似购买弹窗居然点了确认：%r" % (d.taps,)
    assert any("安全闸" in m for m in d.logs), d.logs[-3:]


def test_season_time_parse_and_gate():
    f = CandyArenaTask._parse_time
    assert f("13天16:04") == 13 * 86400 + 16 * 3600 + 4 * 60
    assert f("剩余时间：27天18:04") == 27 * 86400 + 18 * 3600 + 4 * 60
    assert f("剩余时间 0天00:00:00") == 0
    assert f("0天00:00") == 0
    assert f("5/5") is None
    assert f("00:04.25") is None
    assert f("S8赛季") is None
    assert f("活动已结束") == 0

    # 卡片区域取时间：只认卡片附近，不把别的卡片倒计时混进来
    its = [{"text": "13天16:04", "cx": 0.567, "cy": 0.733},
           {"text": "剩余时间：41天18:04", "cx": 0.875, "cy": 0.812},
           {"text": "5/5", "cx": 0.566, "cy": 0.650}]
    assert CandyArenaTask._card_season_left(its, 0.604) == 13 * 86400 + 16 * 3600 + 4 * 60

    # 到期 → 今日完成
    t = CandyArenaTask()
    logs = []
    assert t._season_gate([{"text": "剩余时间：0天00:00:00", "cx": 0.5, "cy": 0.9}], logs.append) is True
    assert t.completed_today is True
    assert any("今日不再执行" in m for m in logs), logs

    # 未到期 → 放行并只记一次剩余时间
    t2 = CandyArenaTask()
    logs2 = []
    its2 = [{"text": "剩余时间：13天16:04:00", "cx": 0.5, "cy": 0.9}]
    assert t2._season_gate(its2, logs2.append) is False
    assert t2._season_gate(its2, logs2.append) is False
    assert sum(1 for m in logs2 if "剩余时间" in m) == 1, logs2
    assert t2.completed_today is None


def test_notice_dialog_confirm_then_continue_fight():
    """「对手信息更新且正在被攻击…」提示弹窗：识别为 notice → 只点「确认」。"""
    t = CandyArenaTask()
    img = _img("fixtures_ca_notice.jpg")
    its = t._ocr(img)
    assert t._classify(img) == "notice", "提示弹窗应判为 notice（优先于背后的对手列表）"
    cf = t._find_notice_confirm(its)
    assert cf is not None and abs(cf["cx"] - 0.50) < 0.02 and abs(cf["cy"] - 0.703) < 0.02, cf
    d = CapDev(img)
    ok = t._confirm_notice(d, d.log, img, its)
    assert ok and len(d.taps) == 1, (ok, d.taps)
    x, y, _ = d.taps[0]
    assert abs(x - 0.50) < 0.02 and abs(y - 0.703) < 0.02, d.taps
    assert any("提示弹窗" in m for m in d.logs), d.logs[-3:]

    # 固定画面一直弹提示：只许反复点「确认」，绝不点背后的战斗按钮；多次后停手
    d2 = CapDev(img)
    r = t._fight_top(d2, d2.log)
    assert r == "fail", r
    assert 1 <= len(d2.taps) <= 3, "应只点确认且有限次：%r" % (d2.taps,)
    for x, y, _ in d2.taps:
        assert abs(x - 0.50) < 0.02 and abs(y - 0.703) < 0.02, \
            "提示弹窗阶段只许点「确认」：%r" % (d2.taps,)
    assert "candy_arena_notice_loop" in d2.fails, d2.fails


def test_upgrade_overlay_clicks_done():
    """「已升级…区域」升阶动画：识别底部「点击完成」并点它。"""
    t = CandyArenaTask()
    img = _img("fixtures_ca_upgr.jpg")
    its = t._ocr(img)
    assert t._classify(img) == "upgr", "升阶动画应判为 upgr"
    h = t._overlay_done(its)
    assert h is not None and abs(h["cx"] - 0.50) < 0.03 and abs(h["cy"] - 0.919) < 0.03, h
    d = CapDev(img)
    assert t._tap_done(d, d.log, img, its) is True
    assert len(d.taps) == 1, d.taps
    x, y, _ = d.taps[0]
    assert abs(x - 0.501) < 0.02 and abs(y - 0.919) < 0.02, d.taps
    assert any("点击完成" in m for m in d.logs), d.logs[-3:]

    # 固定画面一直停在升阶动画：_wait_result 只会反复点「点击完成」，不点别处
    d2 = CapDev(img)
    st = t._wait_result(d2, d2.log, 4)
    assert st == "timeout", st
    assert d2.taps, "应点击「点击完成」"
    for x, y, _ in d2.taps:
        assert abs(x - 0.501) < 0.03 and abs(y - 0.919) < 0.03, "升阶动画只许点点击完成：%r" % (d2.taps,)


def test_config_migration():
    cfg = {"instances": [{"tasks": ["chaos", "bounty"]}]}
    assert ensure_new_tasks(cfg) is True
    ts = cfg["instances"][0]["tasks"]
    assert "star_tower" in ts and "candy_arena" in ts, ts
    assert ensure_new_tasks(cfg) is False
    # 用户之后手动关掉，不会在下次启动时被重新打开
    ts.remove("candy_arena")
    assert ensure_new_tasks(cfg) is False
    assert "candy_arena" not in ts


def run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    failed = 0
    for fn in tests:
        try:
            fn()
            print("PASS", fn.__name__)
        except Exception as e:
            failed += 1
            print("FAIL", fn.__name__, "::", e)
    print("%d/%d PASS" % (len(tests) - failed, len(tests)))
    return failed


if __name__ == "__main__":
    sys.exit(1 if run_all() else 0)
