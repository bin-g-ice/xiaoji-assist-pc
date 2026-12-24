# -*- coding: utf-8 -*-
"""共鸣星星塔（新任务）识别回归测试。

用真实过程截图作为 fixture 验证：
  - 冒险·全新模式 → 共鸣星星塔卡片识别；
  - 选塔页选出「层数最低」的塔；
  - 塔详情页 / 关卡地图 / 预览页 / 编队页 / 属性共鸣弹窗 / 结算层识别；
  - 关卡地图用 Canny 边缘模板找「空星（暗星）」关卡（月遮塔第13层、铁匠塔第58层）；
  - 属性共鸣「推荐+套用」配对，最上面优先；首屏推荐被底部裁掉时配对为空（触发下滑）；
  - 旧配置自动补上新任务 key（只补一次）。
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
import app.tasks.star_tower as star_tower_mod
from app.tasks.star_tower import StarTowerTask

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

    def cap(self):
        return None

    def tap(self, x, y, src=""):
        self.taps.append((round(x, 3), round(y, 3), src))

    def swipe(self, *a, **k):
        self.swipes.append(a)

    def sleep(self, s):
        pass

    def log(self, msg):
        self.logs.append(msg)

    def save_fail_shot(self, tag, img=None):
        self.fails.append(tag)


def test_adv_card():
    t = StarTowerTask()
    img = _img("fixtures_st_adv.jpg")
    its = t._ocr(img)
    assert t._on_adv(its), "冒险抽屉没识别"
    sc = V.find_tpl(img, "star_tower_card.png", [0.0, 0.16, 1.0, 0.48], 0.85)
    assert sc >= 0.85, "共鸣星星塔卡片标题模板未命中：%.2f" % sc
    assert t._has(its, ["共鸣星星塔"], [0.0, 0.16, 1.0, 0.48]), "OCR 没找到共鸣星星塔标题"
    left = t._season_left(its)
    assert left is not None and 19 * 86400 < left < 21 * 86400, "剩余时间解析异常：%r" % left


def test_select_lowest_tower():
    t = StarTowerTask()
    img = _img("fixtures_st_select.jpg")
    its = t._ocr(img)
    assert t._on_tower_select(its), "选塔页没识别"
    assert t._in_star_ui(img), "选塔页未归入共鸣星星塔界面"
    d = FakeDev()
    name = t._choose_tower(d, img, its, d.log)
    assert name == "雪原药草师塔", "应选第1层的塔，实际：%r" % name
    assert d.taps, "选塔没有点击"
    x, y, _ = d.taps[0]
    assert abs(x - 0.418) < 0.02 and abs(y - 0.319) < 0.03, "选塔落点异常：%r" % (d.taps[0],)


def test_tower_page():
    t = StarTowerTask()
    img = _img("fixtures_st_tower.jpg")
    its = t._ocr(img)
    assert t._on_tower_page(img, its), "塔详情页没识别"
    assert not t._on_map(img, its), "塔详情页被误判成关卡地图"
    assert t._read_tickets(img) == 6, "票数应读出 6"
    assert V.find_tpl(img, "star_tower_challenge.png", [0.70, 0.80, 1.0, 0.99], 0.85) >= 0.85


def test_map_scan_yuezhe():
    t = StarTowerTask()
    img = _img("fixtures_st_map_yz.jpg")
    its = t._ocr(img)
    assert t._on_map(img, its), "月遮塔地图没识别"
    assert t._read_tickets(img) == 6
    tower, cands, n = t._scan_map(img, its)
    assert tower == "月遮塔", "塔名读出：%r" % tower
    assert len(cands) == 1, "应只有 1 个空星关卡，实际：%r" % cands
    c = cands[0]
    assert c["floor"] == 13, "空星关卡应为第13层，实际第%d层" % c["floor"]
    assert c["state"] == "open" and c["dark"] >= 2, "13层应为暗星（未满三星）：%r" % c


def test_map_scan_tiejiang():
    t = StarTowerTask()
    img = _img("fixtures_st_map_tj.jpg")
    tower, cands, n = t._scan_map(img)
    assert tower == "铁匠塔", "塔名读出：%r" % tower
    assert len(cands) == 1, "应只有 1 个空星关卡，实际：%r" % cands
    c = cands[0]
    assert c["floor"] == 58, "空星关卡应为第58层，实际第%d层" % c["floor"]
    assert c["state"] == "open" and c["gold"] == 2, "58层应是 2 金星+1 暗星（未满三星）：%r" % c
    # 其他层都是 3 金星满三星的关卡 → 不能进候选
    assert all(x["floor"] != 76 for x in cands)


def test_map_scan_excludes_locked_nodes():
    """★ 2026-12-21 用户：头顶完全没星的节点是还没开启的关卡，不能当候选。
    月遮塔（100 未满=3暗星可打；111/123/143 无星锁定）、
    雷电偃月刀塔（109 三暗星可打；其余无星锁定）、
    雪原药草师塔（100 三暗星可打；106/112/127 无星锁定）。"""
    cases = [
        ("fixtures_st_map_yz2.jpg", "月遮塔", 100, (111, 123, 143)),
        ("fixtures_st_map_ld.jpg", "雷电偃月刀塔", 109, (128, 139, 150, 158, 166, 184)),
        ("fixtures_st_map_xy.jpg", "雪原药草师塔", 100, (106, 112, 127)),
    ]
    t = StarTowerTask()
    for fn, want_tower, want_floor, locked in cases:
        img = _img(fn)
        tower, cands, _n = t._scan_map(img)
        assert tower == want_tower, "%s 塔名读出：%r" % (fn, tower)
        floors = [c["floor"] for c in cands]
        assert floors == [want_floor], "%s 应只有第%d层可重打（未满三星），实际：%r" % (fn, want_floor, floors)
        for lf in locked:
            assert lf not in floors, "%s 第%d层头顶没星（未开启）不能进候选" % (fn, lf)


def test_lineup_all_towers_and_yz200_special():
    """★ 2026-12-21 用户：4 座塔完整打法 + 宁静黑盐 + 月遮塔200两套阵容打两次。"""
    import app.tasks.star_tower as st
    for tk in ("雪原药草师塔", "铁匠塔", "月遮塔", "雷电偃月刀塔"):
        assert tk in st.LINEUP and len(st.LINEUP[tk]) >= 15, "%s 打法未补齐" % tk
    assert st.LINEUP["铁匠塔"][25][0] == "宁静黑盐", "铁匠塔应写宁静黑盐（不是宁静盐）"
    assert "宁静盐" not in str(st.LINEUP), "打法表里不应再出现笔误「宁静盐」"
    t = StarTowerTask()
    a = t._lineup_cookies("月遮塔", 200, 0)
    b = t._lineup_cookies("月遮塔", 200, 1)
    assert a == st.YZ200_LINEUPS[0] and b == st.YZ200_LINEUPS[1] and a != b, "月遮塔200应有两套阵容"
    assert t._lineup_cookies("月遮塔", 200, 0) != t._lineup_cookies("月遮塔", 100, 0)
    assert t._tower_key("雷电塔") == "雷电偃月刀塔"
    assert t._tower_key("雪原药师塔") == "雪原药草师塔"
    assert t._lineup_cookies("雷电偃月刀塔", 200, 0)[1] == "洋菜"
    assert st.COOKIE_ALIAS["洋菜"] == "洋菜饼干"
    # 2026-12-21 用户纠正：恶魔饼干→淘气饼干；薄荷饼干→全名薄荷巧克力饼干
    assert st.LINEUP["月遮塔"][13][2] == "淘气饼干"
    assert "恶魔饼干" not in str(st.LINEUP) and "薄荷饼干" not in str(st.LINEUP)
    assert all("薄荷巧克力饼干" in line for fl, line in st.LINEUP["雷电偃月刀塔"].items()
               if fl in (31, 55, 93, 128, 158, 194))
    # 月遮塔200 未满 → 需两场（第一场阵容1、第二场阵容2）；满星只是刷200 → 单场
    assert t._is_yz200_special({"tower": "月遮塔", "floor": 200, "state": "open"}, 0) is True
    assert t._is_yz200_special({"tower": "月遮塔", "floor": 200, "state": "full"}, 0) is False
    assert t._is_yz200_special({"tower": "月遮塔", "floor": 200, "state": "open"}, 1) is False
    assert t._is_yz200_special({"tower": "铁匠塔", "floor": 200, "state": "open"}, 0) is False


def test_adb_keyboard_autoinstall_from_bundled_apk():
    """★ 2026-12-21 用户：内置方案，别的设备没装输入法也要能自己装上。"""
    import tempfile
    import app.tasks.star_tower as st
    t = StarTowerTask()

    with tempfile.TemporaryDirectory() as tmp:
        with open(os.path.join(tmp, "ADBKeyboard.apk"), "wb") as f:
            f.write(b"fake apk")

        class Adb:
            installed = False
            calls = []

            def shell(self, cmd):
                self.calls.append(cmd)
                if cmd == "ime list -s":
                    return ("", "com.android.adbkeyboard/.AdbIME" if self.installed else "")
                if cmd.startswith("pm install"):
                    self.installed = True
                return ("", "")

            def push(self, local, remote):
                self.calls.append("push:" + remote)

        d = Adb()
        dev = type("Dev", (), {"adb": d})()
        logs = []
        old_res = st.RES_DIR
        st.RES_DIR = tmp
        try:
            assert t._ensure_adb_keyboard(dev, logs.append) is True
        finally:
            st.RES_DIR = old_res
        assert any("自动安装" in m for m in logs), logs
        assert any(c.startswith("push:") for c in d.calls), d.calls
        assert any(c.startswith("pm install") for c in d.calls), d.calls
        assert any(c == "ime enable com.android.adbkeyboard/.AdbIME" for c in d.calls), d.calls


def test_auto_setup_equips_three_treasures_in_one_popup():
    """★ 2026-12-21 用户：三个宝物可以一次装好再退出，不要装一个退一个。"""
    t = StarTowerTask()

    class Adb:
        def shell(self, cmd):
            if cmd == "ime list -s":
                return ("", "com.android.adbkeyboard/.AdbIME")
            return ("", "")

    class D(FakeDev):
        adb = Adb()

        def __init__(self):
            FakeDev.__init__(self)
            self.backs = 0

        def back(self):
            self.backs += 1

    d = D()
    img = object()
    d.cap = lambda: img
    t._ocr = lambda im, box=None, scale=1.0: (
        [{"text": "全部解除", "cx": 0.888, "cy": 0.245}] if box is None
        else [{"text": "等级 5", "cx": 0.25, "cy": 0.9}])
    t._on_treasure_pick = lambda its: True
    t._on_cookie_search = lambda its: True
    t._find_visible_treasure = lambda dev, name, log: (0.5, 0.5)
    t._gtap = lambda dev, x, y, src, why, allow, img=None, its=None: (
        d.taps.append((round(x, 3), round(y, 3), why)), True)[1]
    t._gswipe = lambda *a, **k: True
    t._adb_input_text = lambda dev, text: True

    assert t._auto_setup_lineup(d, d.log, ["粉雪饼干"]) is True
    assert d.backs == 2, "应只关 2 次（宝物弹窗 1 + 队伍设定页 1），实际 %d" % d.backs
    assert sum("打开装备宝物" in tap[2] for tap in d.taps) == 1, "宝物弹窗只应开一次：%r" % d.taps
    assert sum("装备宝物到槽" in tap[2] for tap in d.taps) == 3, "三件宝物都应装上：%r" % d.taps
    assert sum("全部解除" in tap[2] for tap in d.taps) == 1, "进入队伍设定必须先点全部解除"


def test_scan_tower_bottom_up_order():
    """从下往上找：同一屏有多个未满关卡时应选层数最低的；整塔没找到才 at_top。"""
    t = StarTowerTask()
    img = _img("fixtures_st_map_tj.jpg")
    its = t._ocr(img)
    tower, nodes = t._scan_nodes(img, its)
    assert tower == "铁匠塔"
    opens = sorted([n["floor"] for n in nodes if n["state"] == "open"])
    assert opens == [58], opens
    # 3 金星 = full；没星 = locked（两种都不能当候选）
    states = {n["floor"]: n["state"] for n in nodes}
    assert states.get(76) == "full" and states.get(50) == "full"



def test_preview_and_team():
    t = StarTowerTask()
    prev = _img("fixtures_st_preview.jpg")
    pits = t._ocr(prev)
    assert t._on_preview(prev, pits), "关卡预览页没识别"
    assert not t._on_team(prev, pits), "关卡预览页被误判成编队页"
    assert V.find_tpl(prev, "star_tower_prep.png", [0.70, 0.80, 1.0, 0.99], 0.85) >= 0.85

    team = _img("fixtures_st_team.jpg")
    assert t._on_team(team), "编队页没识别"
    assert not t._on_preview(team), "编队页被误判成预览页"
    assert V.find_tpl(team, "star_tower_start.png", [0.72, 0.82, 1.0, 0.99], 0.85) >= 0.85
    assert t._read_tickets(team) == 7


def test_synergy_pairs_and_scroll():
    t = StarTowerTask()
    img = _img("fixtures_st_synergy.jpg")
    its = t._ocr(img)
    assert t._on_synergy(img, its), "属性共鸣弹窗没识别"
    pairs = t._synergy_pairs(its)
    assert pairs, "应识别到「推荐+套用」配对"
    p = pairs[0]
    assert abs(p["ax"] - 0.827) < 0.015, "套用按钮 x 异常：%r" % p
    assert 0.44 <= p["ay"] <= 0.52, "最上面推荐的套用 y 异常：%r" % p
    assert p["ry"] < pairs[-1]["ry"], "配对顺序应按最上面推荐优先：%r" % pairs

    top = _img("fixtures_st_synergy_top.jpg")
    tits = t._ocr(top)
    assert t._on_synergy(top, tits)
    assert t._synergy_pairs(tits) == [], "首屏推荐被底部裁掉时不应产出可点配对（应触发下滑）"


def test_settle_overlays():
    t = StarTowerTask()
    res = _img("fixtures_st_result.jpg")
    its = t._ocr(res)
    assert t._overlay_kind(its) == "star", "达成星星任务浮层没识别"
    pr = t._find_prompt(its)
    assert pr is not None and abs(pr["cx"] - 0.5) < 0.08, "结算「点击完成」提示没读出"
    lv = t._find_leave(its)
    assert lv is not None and 0.74 < lv["cx"] < 0.80 and lv["cy"] > 0.86

    attr = _img("fixtures_st_attr.jpg")
    aits = t._ocr(attr)
    assert t._overlay_kind(aits) == "attr", "属性强化浮层没识别"
    apr = t._find_prompt(aits)
    assert apr is not None and 0.84 < apr["cy"] < 0.94, "属性强化「点击完成」提示没读出"


def test_season_time_parse():
    f = StarTowerTask._season_left
    assert f([{"text": "剩余时间20天17:25:20"}]) == 20 * 86400 + 17 * 3600 + 25 * 60 + 20
    assert f([{"text": "剩余时间：20天17:25"}]) == 20 * 86400 + 17 * 3600 + 25 * 60
    assert f([{"text": "剩余时间 0天00:00:00"}]) == 0
    assert f([{"text": "共鸣星星塔"}]) is None


def test_config_migration():
    cfg = {"instances": [{"tasks": ["chaos", "bounty"]}]}
    assert ensure_new_tasks(cfg) is True
    assert "star_tower" in cfg["instances"][0]["tasks"]
    assert ensure_new_tasks(cfg) is False
    # 用户之后手动关掉，不会在下次启动时被重新打开
    cfg["instances"][0]["tasks"].remove("star_tower")
    assert ensure_new_tasks(cfg) is False
    assert "star_tower" not in cfg["instances"][0]["tasks"]


class CapDev(FakeDev):
    """固定画面设备：用于验证安全闸（不在预期界面时绝不点击）。"""

    def __init__(self, img):
        FakeDev.__init__(self)
        self.img = img
        self.backs = 0

    def cap(self):
        return self.img

    def back(self):
        self.backs += 1


def test_classify_states():
    t = StarTowerTask()
    cases = [("fixtures_st_adv.jpg", "adv"), ("fixtures_st_select.jpg", "tower_select"),
             ("fixtures_st_tower.jpg", "tower_page"), ("fixtures_st_map_yz.jpg", "map"),
             ("fixtures_st_map_tj.jpg", "map"), ("fixtures_st_preview.jpg", "preview"),
             ("fixtures_st_team.jpg", "team"), ("fixtures_st_synergy.jpg", "synergy"),
             ("fixtures_st_result.jpg", "overlay"), ("fixtures_st_attr.jpg", "overlay")]
    for fn, want in cases:
        img = _img(fn)
        got = t._classify(img)
        assert got == want, "%s 应判为 %s，实际 %s" % (fn, want, got)


def test_safety_gate_blocks_wrong_screen():
    t = StarTowerTask()
    # 场景：选塔页（不是主界面）→ 想点「冒险」必须被安全闸拦住，一次都不许点
    d = CapDev(_img("fixtures_st_select.jpg"))
    ok = t._gtap(d, 0.5, 0.5, "模板:冒险", "主界面「冒险」", ("main",), img=d.img)
    assert ok is False and d.taps == [], "不在预期界面仍然点击了：%r" % (d.taps,)
    assert any("安全闸" in m for m in d.logs) and "star_tower_safety_stop" in d.fails
    # 滑动同理
    ok = t._gswipe(d, 0.5, 0.6, 0.5, 0.4, 600, "地图滑动", ("map",), img=d.img)
    assert ok is False and d.swipes == []
    # 在正确界面（选塔页）才放行
    ok = t._gtap(d, 0.4, 0.3, "OCR:选塔", "选塔", ("tower_select",), img=d.img)
    assert ok is True and len(d.taps) == 1


def test_wait_settle_never_clicks_unknown():
    t = StarTowerTask()
    # 1) 已经回到地图/冒险页 → 直接视为结束，不补任何点击
    for fn in ("fixtures_st_map_yz.jpg", "fixtures_st_adv.jpg"):
        d = CapDev(_img(fn))
        st = t._wait_settle(d, d.log, 5)
        assert st == "left" and d.taps == [], "%s 上不应该有点击：%r" % (fn, d.taps)
    # 2) 认不出的画面（纯灰）→ 只观察不点击，连续多次后停手
    gray = np.full((540, 960, 3), 120, dtype=np.uint8)
    d = CapDev(gray)
    st = t._wait_settle(d, d.log, 30)
    assert st == "unknown" and d.taps == [] and d.swipes == [], \
        "未知画面居然发生了点击/滑动：%r %r" % (d.taps, d.swipes)


def test_fixed_lineup_skips_synergy():
    """★ 2026-12-21 用户：有固定打法的层数配好阵容后不要再套用推荐共鸣。"""
    t = StarTowerTask()
    d = CapDev(object())
    d.taps = []
    t._ocr = lambda img, box=None, scale=1.0: []
    seen = {"n": 0}

    def _cls(img, its=None):
        seen["n"] += 1
        return "map" if seen["n"] == 1 else "team"

    t._classify = _cls
    t._gtap = lambda dev, x, y, src, why, allow, img=None, its=None: (
        d.taps.append((x, y, why)), True)[1]
    called = []
    t._lineup_cookies = lambda tower, floor, idx=0: ["烈焰香料"]
    t._auto_setup_lineup = lambda dev, log, cookies: called.append(cookies) or True
    t._apply_synergy = lambda dev, log: (_ for _ in ()).throw(
        AssertionError("固定阵容层数不应再套用推荐共鸣"))
    t._start_battle = lambda dev, log: "started"
    r = t._enter_level(d, d.log, {"tower": "铁匠塔", "floor": 25, "cx": 0.5, "cy": 0.5})
    assert r == "started" and called, (r, called)
    assert any("跳过" in m for m in d.logs), d.logs


def test_enter_level_blocked_when_not_map():
    t = StarTowerTask()
    d = CapDev(_img("fixtures_st_team.jpg"))
    r = t._enter_level(d, d.log, {"floor": 15, "cx": 0.5, "cy": 0.75, "tower": "雪原药草师塔"})
    assert r == "fail" and d.taps == [], "不在关卡地图仍点了关卡：%r" % (d.taps,)


def test_never_taps_currency_bar_or_popup_x():
    """安全闸 2：右上角货币/钻石栏一律禁点；关属性共鸣弹窗只用返回键、绝不点 X。"""
    t = StarTowerTask()
    team = _img("fixtures_st_team.jpg")
    d = CapDev(team)
    ok = t._gtap(d, 0.905, 0.080, "模板:关闭属性共鸣", "关闭属性共鸣弹窗", ("team",), img=team)
    assert ok is False and d.taps == [], "右上角货币栏被点了：%r" % (d.taps,)
    assert any("货币栏" in m for m in d.logs), d.logs[-3:]

    # _close_synergy：弹窗一直在时只按返回键，3 次后停手不点任何坐标
    syn = _img("fixtures_st_synergy.jpg")
    d2 = CapDev(syn)
    r = t._close_synergy(d2, syn, d2.log)
    assert r is False and d2.taps == [] and d2.backs == 3, (r, d2.taps, d2.backs)


def test_zero_tickets_marks_today_done():
    """★ 2026-12-24 用户：票会恢复，0 票不再标记今日完成；60 分钟轮询回来看，有票继续打。"""
    t = StarTowerTask()
    d = FakeDev()
    t._to_map = lambda dev, log: (object(), [])
    t._read_tickets = lambda img: 0
    old = star_tower_mod.nav.back_to_main
    star_tower_mod.nav.back_to_main = lambda dev, *a, **k: True
    try:
        assert t.run(d) is True
    finally:
        star_tower_mod.nav.back_to_main = old
    assert t.completed_today is False, "0 票不能写当日完成（恢复的票还要继续打）"
    assert any("恢复的票继续打" in m for m in d.logs), d.logs


def test_map_multipoint_dark_stars_and_loose_label():
    """★ 2026-12-22：多点偏移 + 宽松 OCR 标签，月遮50层/雷电139层三暗星不再漏判 locked。"""
    t = StarTowerTask()
    # 月遮塔第50层：三暗星（最右星也暗）；57层无星锁定；38/13/26/1 均满三星
    img = _img("fixtures_st_map_yz50.png")
    tower, nodes = t._scan_nodes(img, t._ocr(img))
    st = {n["floor"]: n["state"] for n in nodes}
    assert st.get(50) == "open", "月遮50层三暗星应为 open，实际：%r" % st
    assert st.get(57) == "locked", "月遮57层无星应 locked"
    assert all(st.get(f) == "full" for f in (38, 13, 26, 1)), st
    # 雷电偃月刀塔第139层：OCR 把右侧塔名粘进同一行，中心偏右 ~110px
    img = _img("fixtures_st_map_ld139.png")
    tower, nodes = t._scan_nodes(img, t._ocr(img))
    st = {n["floor"]: n["state"] for n in nodes}
    assert st.get(139) == "open", "雷电139层三暗星应为 open，实际：%r" % st
    assert st.get(150) == "locked", st
    assert all(st.get(f) == "full" for f in (118, 109, 100, 128)), st


def test_detail_gold_stars_avoid_playing_completed_level():
    """★ 2026-12-22：预览页 3 金星=已完成别打；2 金星/0 金星都可以打。"""
    t = StarTowerTask()
    assert t._detail_gold_stars(_img("fixtures_st_detail_65full.png")) == 3
    assert t._detail_gold_stars(_img("fixtures_st_detail_77two.png")) == 2
    assert t._detail_gold_stars(_img("fixtures_st_detail_100zero.png")) == 0


def test_treasure_icon_templates_direct_hit():
    """★ 2026-12-22：宝物列表图标直接识别，不用逐格点开读名字。"""
    import cv2
    from app.core import vision as V
    import app.tasks.star_tower as st
    p1 = _img("fixtures_treasure_page1.png")
    p2 = _img("fixtures_treasure_page2.png")
    hit1 = V.find_tpl_pos(p1, st.TREASURE_TPLS[0], st.TREASURE_GRID_BOX, 0.78)
    hit2 = V.find_tpl_pos(p1, st.TREASURE_TPLS[1], st.TREASURE_GRID_BOX, 0.78)
    hit3 = V.find_tpl_pos(p2, st.TREASURE_TPLS[2], st.TREASURE_GRID_BOX, 0.78)
    assert hit1["score"] >= 0.95 and hit2["score"] >= 0.95 and hit3["score"] >= 0.95, (
        hit1, hit2, hit3)
    assert 0.47 <= hit1["cx"] <= 0.90 and 0.14 <= hit1["cy"] <= 0.92, hit1
    # 不在当前页的图标不能误命中（否则点错格）
    assert V.find_tpl_pos(p1, st.TREASURE_TPLS[2], st.TREASURE_GRID_BOX, 0.78)["score"] < 0.78
    print("PASS treasure icon templates hit")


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
