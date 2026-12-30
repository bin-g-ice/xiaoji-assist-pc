# -*- coding: utf-8 -*-
"""守护之战回归：模板裁剪矩阵、状态机分类、法宝/队伍/开箱/补票规则。"""
import os
import sys
import tempfile

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app.config import TASK_ORDER  # noqa: E402
from app.core import features as FEAT, settings as ST  # noqa: E402
from app.tasks import REGISTRY  # noqa: E402
from app.tasks import guardian_battle as GB  # noqa: E402

FIX = os.path.join(ROOT, "tests", "fixtures_guardian")
RES = os.path.join(ROOT, "res")

# 模板 → 对应实机夹具（每个模板在该夹具上必须 1.000）
OWN = {
    "gb_season_card.png": "01_season.png",
    "gb_list_title.png": "02_list.png",
    "gb_enter_btn.png": "02_list.png",
    "gb_team_setup.png": "03_prepare.png",
    "gb_treasure_btn.png": "03_prepare.png",
    "gb_start_btn.png": "03_prepare.png",
    "gb_treasure_title.png": "04_treasure.png",
    "gb_treasure_upgrade.png": "04_treasure.png",
    "gb_treasure_arrow.png": "04_treasure.png",
    "gb_ing_dlg.png": "05_ingredient.png",
    "gb_beacon_dlg.png": "06_beacon.png",
    "gb_beacon_noshow.png": "06_beacon.png",
    "gb_reward_title.png": "07_chest.png",
    "gb_chest_btn.png": "07_chest.png",
    "gb_result_next.png": "08_result.png",
    "gb_result_leave.png": "08_result.png",
    "gb_rank_done.png": "09_rankup.png",
    "gb_ticket_title.png": "10_ticket.png",
    "gb_ticket_buy.png": "10_ticket.png",
    "gb_ticket_cancel.png": "10_ticket.png",
}
# 游戏本身在多个页面复用同一按钮文字，允许在含该按钮的其他夹具共现
COMMON_BUTTONS = {"gb_enter_btn.png", "gb_team_setup.png", "gb_treasure_btn.png",
                  "gb_start_btn.png", "gb_ticket_cancel.png", "gb_list_title.png"}
EXPECTED_STATES = {
    "01_season.png": "season",
    "02_list.png": "list",
    "03_prepare.png": "prep",
    "04_treasure.png": "treasure",
    "05_ingredient.png": "ing_dlg",
    "06_beacon.png": "beacon_dlg",
    "07_chest.png": "chest",
    "08_result.png": "result",
    "09_rankup.png": "rankup",
    "10_ticket.png": "ticket",
    "11_team_confirm.png": "team_confirm",
    "12_list_locked.png": "list",
    "13_team_setup_warn.png": "team_setup",
    "14_team_empty.png": "team_setup",
    "15_fast_fill_dialog.png": "team_setup",
    "16_team_filled.png": "team_setup",
    "17_next_team.png": "next_team",
    "18_cookie_search.png": "cookie_search",
    "19_treasure_pick.png": "treasure_pick",
    "20_prep_fight_start.png": "prep",
}


def _img(path):
    return cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)


def _fixture(name):
    return _img(os.path.join(FIX, name))


class _ScriptDev:
    """按夹具序列推进画面的仿真设备：每次 tap/back 前进一帧。"""

    def __init__(self, frames, serial="127.0.0.1:16416"):
        self.frames = list(frames)
        self.i = 0
        self.serial = serial
        self.taps = []
        self.logs = []
        self.sends = []

    def cap(self):
        return _fixture(self.frames[min(self.i, len(self.frames) - 1)])

    def tap(self, x, y, src="", **kw):
        self.taps.append((self.frames[min(self.i, len(self.frames) - 1)], src, x, y))
        self.i += 1

    def back(self):
        self.taps.append((self.frames[min(self.i, len(self.frames) - 1)], "back", 0, 0))
        self.i += 1

    def swipe(self, *a, **kw):
        pass

    def sleep(self, s):
        pass

    def log(self, m):
        self.logs.append(m)

    def save_fail_shot(self, *a, **kw):
        pass


def _stub_enter(dev, img, its, log):
    dev.tap(0.88, 0.85, "模板:守护之战进入")
    return True


def _isolate():
    """隔离守护之战状态文件与 settings.json，避免测试污染真实账号数据。"""
    tmp = tempfile.TemporaryDirectory()
    old = (GB.DATA_DIR, ST.PATH, ST.DATA_DIR)
    GB.DATA_DIR = tmp.name
    ST.DATA_DIR = tmp.name
    ST.PATH = os.path.join(tmp.name, "settings.json")
    ST.set_scope("127.0.0.1:16416")
    return tmp, old


def _restore(ctx):
    tmp, (old_data, old_path, old_st_data) = ctx
    GB.DATA_DIR = old_data
    ST.PATH = old_path
    ST.DATA_DIR = old_st_data
    ST.set_scope("")
    tmp.cleanup()


def test_tpl_crop_matrix():
    imgs = {f: _fixture(f) for f in sorted(os.listdir(FIX))}
    assert len(imgs) == 20
    for name, own in OWN.items():
        p = os.path.join(RES, name)
        assert os.path.isfile(p), "缺模板：" + name
        tpl = _img(p)
        assert 16 <= tpl.shape[1] <= 600 and 16 <= tpl.shape[0] <= 150, (
            "模板过大/过小，须只留稳定文字或图标：%s %s" % (name, tpl.shape[:2][::-1]))
        sc = {f: float(cv2.minMaxLoc(cv2.matchTemplate(im, tpl, cv2.TM_CCOEFF_NORMED))[1])
              for f, im in imgs.items()}
        assert sc[own] >= 0.92, "自有夹具未命中：%s %.3f" % (name, sc[own])
        if name not in COMMON_BUTTONS:
            other = max(v for f, v in sc.items() if f != own)
            assert other <= 0.78, "模板跨画面误命中：%s other=%.3f" % (name, other)


def test_features_and_registry():
    assert "guardian_battle" in [k for k, _ in TASK_ORDER]
    assert "guardian_battle" in REGISTRY
    cls = REGISTRY["guardian_battle"]
    assert cls.daily is True and cls.day_offset_hours == 0
    groups = FEAT.ui_groups("guardian_battle")
    assert groups == [("基础功能", "guardian_battle"), ("法宝属性", "guardian_treasure")]
    for it in FEAT.items("guardian_battle"):
        assert it["default"] is (it["key"] != "buy")
        assert "（" not in it["name"] and "(" not in it["name"]
    attrs = FEAT.items("guardian_treasure")
    assert len(attrs) == len(GB.TREASURE_ATTRS) == 11
    assert [it["name"] for it in attrs] == [n for _, n in GB.TREASURE_ATTRS]
    assert all(it["default"] is False for it in attrs), "法宝属性默认全部不勾"


def test_classify_all_fixtures_and_readers():
    t = GB.GuardianBattleTask()
    for fn, want in EXPECTED_STATES.items():
        im = _fixture(fn)
        its = t._ocr(im)
        assert t._classify(im, its) == want, "%s 应判 %s" % (fn, want)
    its = t._ocr(_fixture("02_list.png"))
    assert t._read_season(its) == "2-22"
    assert t._read_tickets(its) == 8
    assert t._read_attr_level(_fixture("04_treasure.png")) == 0


def test_state_per_account_and_first_ticket():
    ctx = _isolate()
    try:
        t = GB.GuardianBattleTask()
        a = t._account(_ScriptDev([], serial="127.0.0.1:16416"))
        b = t._account(_ScriptDev([], serial="127.0.0.1:16448"))
        assert a is not b
        a["team_season"] = "2-22"
        t._save_state()
        t2 = GB.GuardianBattleTask()
        assert t2._account(_ScriptDev([], serial="127.0.0.1:16416"))["team_season"] == "2-22"
        assert "team_season" not in t2._account(_ScriptDev([], serial="127.0.0.1:16448"))
        assert GB._today(0) == GB.GuardianBattleTask._day()
    finally:
        _restore(ctx)


def test_non_infinite_flow_chest_once_and_ticket_cancel():
    ctx = _isolate()
    try:
        # 勾选一个法宝属性，验证每天第一票检测并写 treasure_day
        GB.FEAT.set_on("guardian_treasure", "dark", True)
        t = GB.GuardianBattleTask()
        # 仅验证调度；导航/选关/队伍单独测
        t._pick_and_enter = _stub_enter
        t._upgrade_treasures = lambda dev, log: True
        t._setup_team = lambda dev, log: True
        t._season = "2-22"
        t._infinite = False
        frames = ["02_list.png", "03_prepare.png", "05_ingredient.png", "06_beacon.png",
                  "07_chest.png", "07_chest.png", "10_ticket.png"]
        d = _ScriptDev(frames)
        assert t.run(d) is True
        srcs = [s for _, s, _, _ in d.taps]
        assert any("开启箱子" in s for s in srcs), srcs
        assert sum("开启箱子" in s for s in srcs) == 1, "非无限难度只开一个箱子"
        assert any("补票取消" in s or s == "back" for s in srcs), srcs
        assert not any("钻石补票" in s for s in srcs)
        assert t._account(d)["done_day"] == t._day()
        assert t._account(d)["treasure_day"] == t._day()
        assert t._account(d)["team_season"] == "2-22"
    finally:
        _restore(ctx)


def test_infinite_opens_two_chests_and_optional_diamond_buy():
    ctx = _isolate()
    try:
        # 勾选钻石买票
        GB.FEAT.set_on("guardian_battle", "buy", True, serial="127.0.0.1:16416")
        t = GB.GuardianBattleTask()
        t._pick_and_enter = _stub_enter
        t._upgrade_treasures = lambda dev, log: True
        t._setup_team = lambda dev, log: True
        t._season = "2-22"
        t._infinite = True
        frames = ["02_list.png", "03_prepare.png", "07_chest.png", "07_chest.png",
                  "07_chest.png", "10_ticket.png", "02_list.png", "10_ticket.png"]
        d = _ScriptDev(frames)
        assert t.run(d) is True
        srcs = [s for _, s, _, _ in d.taps]
        assert sum("开启箱子" in s for s in srcs) == 2, "无限难度可开两个箱子"
        assert sum("钻石补票" in s for s in srcs) == 1, "钻石买票最多一次"
        assert any("补票取消" in s or s == "back" for s in srcs)
    finally:
        GB.FEAT.set_on("guardian_battle", "buy", False, serial="127.0.0.1:16416")
        _restore(ctx)


def test_team_fail_cancels_battle():
    ctx = _isolate()
    try:
        t = GB.GuardianBattleTask()
        t._pick_and_enter = _stub_enter
        t._upgrade_treasures = lambda dev, log: True
        t._setup_team = lambda dev, log: False
        t._season = "2-22"
        d = _ScriptDev(["02_list.png", "03_prepare.png"])
        assert t.run(d) is False
        assert not any("开始战斗" in s for _, s, _, _ in d.taps)
        assert "取消开战" in " ".join(d.logs)
    finally:
        _restore(ctx)


def test_no_treasure_selection_skips_red_dot_logic():
    ctx = _isolate()
    try:
        for it in GB.FEAT.items("guardian_treasure"):
            GB.FEAT.set_on("guardian_treasure", it["key"], False)
        assert GB.FEAT.any_on("guardian_treasure") is False
        # 未勾选法宝属性时，主流程不会去检查红点/进法宝页
        called = []
        t = GB.GuardianBattleTask()
        t._pick_and_enter = _stub_enter
        t._upgrade_treasures = lambda dev, log: called.append(1)
        t._setup_team = lambda dev, log: True
        t._season = "2-22"
        d = _ScriptDev(["02_list.png", "03_prepare.png", "10_ticket.png"])
        assert t.run(d) is True
        assert called == []
    finally:
        _restore(ctx)


class _TimedDev:
    """sleep 推进画面的仿真设备：用于验证点击后等待加载/过渡帧的行为。"""

    def __init__(self, frames, serial="127.0.0.1:16416"):
        self.frames = list(frames)
        self.i = 0
        self.serial = serial
        self.taps = []
        self.swipes = []
        self.logs = []

    def _frame(self):
        f = self.frames[min(self.i, len(self.frames) - 1)]
        if isinstance(f, str):
            return _fixture(f)
        return f

    def cap(self):
        return self._frame()

    def sleep(self, s):
        # 每次 sleep 推进一帧，模拟游戏加载/切页耗时
        if self.i < len(self.frames) - 1:
            self.i += 1

    def tap(self, x, y, src="", **kw):
        self.taps.append((src, x, y))

    def swipe(self, x1, y1, x2, y2, ms=400, *a, **kw):
        self.swipes.append((x1, y1, x2, y2))

    def back(self):
        self.taps.append(("back", 0.0, 0.0))

    def log(self, m):
        self.logs.append(m)

    def save_fail_shot(self, *a, **kw):
        pass


def test_pick_and_enter_waits_for_prep_and_scrolls_card_column():
    """当前画面全是锁才下滑；下滑一屏后看到已解锁「进入」→ 点击并等加载进准备页。"""
    t = GB.GuardianBattleTask()
    blank = np.zeros((1080, 1920, 3), dtype=np.uint8)
    frames = ["12_list_locked.png", "02_list.png", blank] + ["03_prepare.png"] * 10
    d = _TimedDev(frames)
    img = d.cap()
    its = t._ocr(img)
    assert t._pick_and_enter(d, img, its, d.log) is True
    assert sum(1 for src, _, _ in d.taps if "守护之战进入" in src) == 1, d.taps
    assert len(d.swipes) == 1 and all(0.42 <= x1 <= 0.60 for x1, _, _, _ in d.swipes), d.swipes
    assert t._infinite is False, "简单难度不应判成无限"
    assert "已进入关卡准备页" in " ".join(d.logs)
    assert "没找到" not in " ".join(d.logs) and "今天不再进" not in " ".join(d.logs)


def test_pick_and_enter_prefers_visible_unlocked_and_scans_difficulty():
    """用户：不要直接下滑找进入，优先看上方难度解锁没有再下滑；根据难度一个个看。"""
    t = GB.GuardianBattleTask()
    blank = np.zeros((1080, 1920, 3), dtype=np.uint8)
    d = _TimedDev(["02_list.png", blank, blank, "03_prepare.png", "03_prepare.png"])
    img = d.cap()
    its = t._ocr(img)
    assert t._pick_and_enter(d, img, its, d.log) is True
    assert d.swipes == [], "当前画面已有可进入的难度，不应下滑"
    assert len(d.taps) == 1 and "守护之战进入" in d.taps[0][0], d.taps
    _, _, ty = d.taps[0]
    assert 0.20 <= ty <= 0.34, "应点当前可见的简单难度「进入」(0.88,0.28)，不是滑到底后的位置: %s" % ty
    s = " ".join(d.logs)
    assert "难度逐个看" in s and "简单:可进入" in s and "普通:未解锁" in s, s


def test_pick_and_enter_skips_when_already_in_prep():
    t = GB.GuardianBattleTask()
    img = _fixture("03_prepare.png")
    its = t._ocr(img)
    d = _TimedDev(["03_prepare.png"])
    assert t._pick_and_enter(d, img, its, d.log) is True
    assert d.taps == [] and d.swipes == []


def test_wait_state_change_crosses_loading_frames():
    t = GB.GuardianBattleTask()
    blank = np.zeros((1080, 1920, 3), dtype=np.uint8)
    d = _TimedDev([blank, blank, "03_prepare.png", "03_prepare.png"])
    st, img, its = t._wait_state_change(d, "list", timeout=10.0)
    assert st == "prep", st
    assert img is not None


def test_team_confirm_dialog_tapped_once_and_battle_flow():
    """2026-12-28 实机：队伍未满弹「队伍设置确认」，以前判 prep 反复点开始战斗 176 次。"""
    ctx = _isolate()
    try:
        t = GB.GuardianBattleTask()
        t._pick_and_enter = _stub_enter
        t._upgrade_treasures = lambda dev, log: True
        t._setup_team = lambda dev, log: True
        t._season = "2-22"
        t._infinite = False
        frames = ["03_prepare.png", "11_team_confirm.png", "05_ingredient.png",
                  "06_beacon.png", "06_beacon.png", "07_chest.png", "07_chest.png",
                  "07_chest.png", "10_ticket.png"]
        d = _ScriptDev(frames)
        assert t.run(d) is True
        srcs = [s for _, s, _, _ in d.taps]
        assert sum(s == "OCR:队伍设置确认开始" for s in srcs) == 1, srcs
        assert sum("模板:开始战斗" in s for s in srcs) == 1, "弹窗处理后就该开战，不应重复点开始战斗"
        i_cf = srcs.index("OCR:队伍设置确认开始")
        i_ing = srcs.index("OCR:未装配配料确认")
        assert i_cf < i_ing, srcs
        assert t._account(d)["done_day"] == t._day()
        assert "队伍未满提示弹窗" in " ".join(d.logs)
        assert "第 2 场" not in " ".join(d.logs)
    finally:
        _restore(ctx)


def test_list_all_locked_marks_day_done_no_polling():
    """2026-12-28 实机 16448：清单 4 关全上锁（无绿色进入）→ 记为今日完成，不再 10 分钟轮询。"""
    ctx = _isolate()
    try:
        t = GB.GuardianBattleTask()
        d = _TimedDev(["12_list_locked.png"])
        assert t.run(d) is True
        assert t.completed_today is True
        acc = t._account(d)
        assert acc.get("done_day") == t._day(), "无已解锁关卡应写 done_day，第二天 0 点后再来"
        assert d.taps == [], d.taps
        assert "今天不再进" in " ".join(d.logs), d.logs
        # 同日再次调用直接跳过，不碰设备
        d2 = _TimedDev(["12_list_locked.png"])
        assert t.run(d2) is True
        assert d2.taps == [] and "今日已完成" in " ".join(d2.logs)
    finally:
        _restore(ctx)


class _FlowDev(_TimedDev):
    """tap 与 sleep 都推进帧：用来验证点开始后遇加载/战斗画面不会按返回键。"""

    def tap(self, x, y, src="", **kw):
        self.taps.append((src, x, y))
        if self.i < len(self.frames) - 1:
            self.i += 1


def test_battle_unknown_waits_instead_of_back():
    ctx = _isolate()
    try:
        t = GB.GuardianBattleTask()
        t._pick_and_enter = _stub_enter
        t._upgrade_treasures = lambda dev, log: True
        t._setup_team = lambda dev, log: True
        t._season = "2-22"
        t._infinite = False
        frames = ["03_prepare.png", "03_prepare.png", "11_team_confirm.png",
                  "11_team_confirm.png",
                  np.zeros((1080, 1920, 3), dtype=np.uint8),
                  np.zeros((1080, 1920, 3), dtype=np.uint8),
                  np.zeros((1080, 1920, 3), dtype=np.uint8),
                  "07_chest.png", "07_chest.png", "07_chest.png", "10_ticket.png"]
        d = _FlowDev(frames)
        assert t.run(d) is True
        assert any(s == "OCR:队伍设置确认开始" for s, _, _ in d.taps), d.taps
        assert not any(s == "back" for s, _, _ in d.taps), "战斗/加载黑屏期间不能按返回键"
        assert "继续等待" in " ".join(d.logs), d.logs
    finally:
        _restore(ctx)


def test_in_fight_ignores_misclassified_season_page():
    """实机：战斗 3 分钟中途 OCR 把战斗画面误判成赛季页 → 点屏幕中央+返回键打断战斗。"""
    ctx = _isolate()
    try:
        t = GB.GuardianBattleTask()
        t._pick_and_enter = _stub_enter
        t._upgrade_treasures = lambda dev, log: True
        t._setup_team = lambda dev, log: True
        t._season = "2-22"
        t._infinite = False
        blank = np.zeros((1080, 1920, 3), dtype=np.uint8)
        frames = ["03_prepare.png", "11_team_confirm.png", "11_team_confirm.png",
                  "11_team_confirm.png", blank, blank, "01_season.png",
                  "07_chest.png", "07_chest.png", "07_chest.png", "07_chest.png",
                  "10_ticket.png"]
        d = _FlowDev(frames)
        assert t.run(d) is True
        assert not any("守护之战卡片" in s for s, _, _ in d.taps), "战斗中不能把画面当赛季页去点卡片"
        assert not any(s == "back" for s, _, _ in d.taps), "战斗中不能按返回键"
        assert any("开启箱子" in s for s, _, _ in d.taps), d.taps
        assert "继续等待" in " ".join(d.logs), d.logs
    finally:
        _restore(ctx)


def test_team_partial_count_not_marked_reconfigure_next_time():
    """队伍只配到 3/5 只饼干（07:52 实机）→ 不写 team_season，下次进来重新全部解除重配。"""
    ctx = _isolate()
    try:
        t = GB.GuardianBattleTask()

        def _partial(dev, log):
            t._team_count = 3
            return True

        t._pick_and_enter = _stub_enter
        t._upgrade_treasures = lambda dev, log: True
        t._setup_team = _partial
        t._season = "2-22"
        d = _ScriptDev(["02_list.png", "03_prepare.png", "10_ticket.png"])
        assert t.run(d) is True
        acc = t._account(d)
        assert "team_season" not in acc, "只配 3/5 不能算本赛季已配置"
        assert "下次进来重新全部解除再配" in " ".join(d.logs), d.logs
        # 同样桩但 5/5 → 记赛季已配置
        t2 = GB.GuardianBattleTask()
        t2._pick_and_enter = _stub_enter
        t2._upgrade_treasures = lambda dev, log: True
        t2._setup_team = lambda dev, log: True
        t2._season = "2-22"
        # 换一个账号 serial，避免沿用上一段已写 done_day 的状态
        d2 = _ScriptDev(["02_list.png", "03_prepare.png", "10_ticket.png"],
                        serial="127.0.0.1:16448")
        assert t2.run(d2) is True
        assert t2._account(d2).get("team_season") == "2-22"
        assert t2._account(d2).get("team_count") == 5
    finally:
        _restore(ctx)


class _FakeAdb:
    """仿真 adb：回报已装 ADBKeyboard、记录 ADB_INPUT_B64 输入的中文。"""

    def __init__(self, dev):
        self.dev = dev

    def shell(self, cmd):
        cmd = str(cmd or "")
        self.dev.shells.append(cmd)
        if cmd.strip() == "ime list -s":
            return ("", "com.android.adbkeyboard/.AdbIME")
        if cmd.startswith("settings get secure default_input_method"):
            return ("", "com.sohu.inputmethod.sogou/.SogouIME")
        if cmd.startswith("am broadcast -a ADB_INPUT_B64"):
            import base64
            b64 = cmd.split("--es msg ")[-1].strip()
            try:
                self.dev.inputs.append(base64.b64decode(b64).decode("utf-8"))
            except Exception:
                pass
            return ("", "")
        return ("", "")


class _TeamDev:
    """队伍设置页仿真设备：按 (当前画面, 点击来源) 切帧，验证「全部解除 → 关空队提示
    → 宝物槽1 开弹窗手装 3 宝物 → 搜寻指定 5 只饼干 → 退回准备页」链路。"""

    TRANS = {
        ("prep", "模板:队伍设置"): "warn",
        ("warn", "OCR:全部解除"): "warn",
        ("warn", "OCR:空队提示确认"): "empty",
        ("empty", "图色:宝物槽1"): "tro_pick",
        ("empty", "OCR/图色:搜寻"): "search",
    }
    BACK = {"prep": "prep", "warn": "prep", "empty": "prep",
            "tro_pick": "empty", "search": "empty"}
    FRAMES = {
        "prep": "03_prepare.png",
        "warn": "13_team_setup_warn.png",
        "empty": "14_team_empty.png",
        "tro_pick": "19_treasure_pick.png",
        "search": "18_cookie_search.png",
    }

    def __init__(self, serial="127.0.0.1:16416"):
        self.cur = "prep"
        self.serial = serial
        self.taps = []
        self.logs = []
        self.shells = []
        self.inputs = []
        self.adb = _FakeAdb(self)

    def cap(self):
        return _fixture(self.FRAMES[self.cur])

    def tap(self, x, y, src="", **kw):
        self.taps.append((self.cur, src, x, y))
        nxt = self.TRANS.get((self.cur, src))
        if nxt:
            self.cur = nxt

    def back(self):
        self.taps.append((self.cur, "back", 0, 0))
        self.cur = self.BACK.get(self.cur, "prep")

    def swipe(self, *a, **kw):
        pass

    def sleep(self, s):
        pass

    def log(self, m):
        self.logs.append(m)

    def save_fail_shot(self, *a, **kw):
        pass


def test_setup_team_all_clear_then_manual_treasures_and_5_cookies():
    """用户 2026-12-28：不要「快速上阵」，按给的固定阵容手动配：
    全部解除 → 关「至少必须派出1个饼干」→ 宝物槽1 开「装备宝物」一次装 3 件指定宝物
    → 点「搜寻」逐只输入指定 5 只饼干名字并点结果卡上阵 → 退回准备页。"""
    from app.tasks import star_tower as ST_MOD
    t = GB.GuardianBattleTask()
    d = _TeamDev()
    orig = ST_MOD.StarTowerTask._find_visible_treasure
    found = []

    def fake_find(self, dev, name, log):
        found.append(name)
        return (0.60, 0.30)

    ST_MOD.StarTowerTask._find_visible_treasure = fake_find
    try:
        assert t._setup_team(d, d.log) is True
    finally:
        ST_MOD.StarTowerTask._find_visible_treasure = orig
    srcs = [s for _, s, _, _ in d.taps]
    assert "OCR:全部解除" in srcs, srcs
    assert "OCR:空队提示确认" in srcs, "必须先关掉「至少必须派出1个饼干」否则后面所有点击都被挡"
    assert not any("快速上阵" in s for s in srcs), "用户已否决快速上阵: %s" % srcs
    # 宝物：只开一次弹窗，3 件指定宝物依次装到弹窗 3 个槽位
    assert found == GB.TREASURES, found
    assert srcs.count("图色:宝物槽1") == 1, srcs
    for i in (1, 2, 3):
        assert srcs.count("图色:弹窗宝物槽%d" % i) == 1, srcs
    # 搜寻 5 只指定饼干（「火精灵饼干」游戏内搜「火精灵」才出结果）
    assert d.inputs == ["千年古树", "魔女饼干", "永恒砂糖", "火精灵", "纯香草饼干"], d.inputs
    assert srcs.count("图色:搜寻结果卡") == 5, srcs
    # 顺序：全部解除 → 关空队提示 → 开宝物弹窗 → 装到槽3 → 点搜寻 → 点结果卡
    i_clr = srcs.index("OCR:全部解除")
    i_warn = srcs.index("OCR:空队提示确认")
    i_tro = srcs.index("图色:宝物槽1")
    i_slot3 = srcs.index("图色:弹窗宝物槽3")
    i_search = srcs.index("OCR/图色:搜寻")
    i_card = srcs.index("图色:搜寻结果卡")
    assert i_clr < i_warn < i_tro < i_slot3 < i_search < i_card, srcs
    assert d.cur == "prep", "配完要退回准备页，否则开始战斗点不到"
    assert t._team_count == 5
    s = " ".join(d.logs)
    assert "手动配队后上阵 5/5 只饼干" in s, s
    assert "本次队伍配置完成（5/5 只饼干" in s, s
    for cname in GB.COOKIES:
        assert ("饼干 %s → 配置进队伍" % cname) in s, s
    # 读法校验：实机配满页 5 个「N级」标签 + 战力
    filled = t._ocr(_fixture("16_team_filled.png"))
    assert t._count_team_cookies(filled) == 5
    assert t._read_team_power(filled) == 7063096
    empty = t._ocr(_fixture("14_team_empty.png"))
    assert t._count_team_cookies(empty) == 0, "空队伍不能数出饼干"


def test_flash_prep_not_retapped_and_battle_team_layer_noise_ignored():
    """实机 14:46：配料/队伍确认后约 2 秒又拍到准备页被再点一次开始（多记一场）；
    加载中 OCR 噪声误判成「装备宝物」→ 连按 6 次返回键。_in_battle 下两者都只能等待。"""
    ctx = _isolate()
    try:
        t = GB.GuardianBattleTask()
        t._pick_and_enter = _stub_enter
        t._upgrade_treasures = lambda dev, log: True
        t._setup_team = lambda dev, log: True
        t._season = "2-22"
        t._infinite = False
        noise = np.full((1080, 1920, 3), 13, dtype=np.uint8)
        orig_ocr = t._ocr

        def fake_ocr(img, *a, **kw):
            if img is noise:
                return [{"text": "装备宝物", "cx": 0.5, "cy": 0.5}]
            return orig_ocr(img, *a, **kw)

        t._ocr = fake_ocr
        frames = ["03_prepare.png", "03_prepare.png", "11_team_confirm.png",
                  "11_team_confirm.png",
                  "03_prepare.png", "03_prepare.png", noise, noise,
                  "07_chest.png", "07_chest.png", "07_chest.png", "07_chest.png",
                  "10_ticket.png"]
        d = _FlowDev(frames)
        assert t.run(d) is True
        srcs = [s for s, _, _ in d.taps]
        assert sum("模板:开始战斗" in s for s in srcs) == 1, "闪帧不能重复点开始: %s" % srcs
        assert not any(s == "back" for s in srcs), "战斗中误判队伍设置层不能按返回键: %s" % srcs
        s_log = " ".join(d.logs)
        assert "刚开战仍拍到准备页（闪帧）→ 等待加载" in s_log, d.logs
        assert "第 2 场" not in s_log, d.logs
    finally:
        _restore(ctx)


def test_next_team_dialog_picks_green_battle_and_continues():
    """实机 14:57：大师难度一关要多队接力，队伍1 全灭后弹「选择下一组战斗队伍」，
    之前被当 unknown 等到 301 秒超时按返回键退场。现在应点下一队绿色「战斗」继续接力。"""
    ctx = _isolate()
    try:
        t = GB.GuardianBattleTask()
        img = _fixture("17_next_team.png")
        its = t._ocr(img)
        assert t._classify(img, its) == "next_team"
        assert not GB._green_at(img, GB.NEXT_TEAM_BTN_X, GB.NEXT_TEAM_ROWS[0], 0.030), \
            "队伍1 全军覆没那行不是绿色按钮"
        assert GB._green_at(img, GB.NEXT_TEAM_BTN_X, GB.NEXT_TEAM_ROWS[1], 0.030), \
            "队伍2 那行是绿色「战斗」"
        # 进战斗后弹下一队选择 → 点队伍2 战斗 → 结算开箱进补票，全程不按返回键
        t._pick_and_enter = _stub_enter
        t._upgrade_treasures = lambda dev, log: True
        t._setup_team = lambda dev, log: True
        t._season = "2-22"
        t._infinite = False
        frames = ["03_prepare.png", "03_prepare.png", "11_team_confirm.png",
                  "11_team_confirm.png", "17_next_team.png", "17_next_team.png",
                  "07_chest.png", "07_chest.png", "07_chest.png", "07_chest.png",
                  "10_ticket.png"]
        d = _FlowDev(frames)
        assert t.run(d) is True
        hits = [(x, y) for s, x, y in d.taps if s == "图色:下一组战斗队伍"]
        assert len(hits) == 1, d.taps
        assert abs(hits[0][0] - GB.NEXT_TEAM_BTN_X) < 1e-3
        assert abs(hits[0][1] - GB.NEXT_TEAM_ROWS[1]) < 1e-3, "应点队伍2 那行(0.483)而不是全灭的队伍1"
        assert not any(s == "back" for s, _, _ in d.taps), d.taps
        assert "上一队覆没 → 点下一组战斗队伍" in " ".join(d.logs), d.logs
        assert GB.BATTLE_TIMEOUT >= 600.0, "多队接力单场可能超过 5 分钟，等待上限要够长"
    finally:
        _restore(ctx)


def test_prep_fight_start_button_variant_recognized():
    """2026-12-30 实机 16416：无限难度准备页按钮由「开始战斗」变「战斗开始」，
    旧模板 0.00 + OCR 只认「开始战斗」→ 判 unknown→返回键→再点进入死循环 1 小时。"""
    ctx = _isolate()
    try:
        im = _fixture("20_prep_fight_start.png")
        t = GB.GuardianBattleTask()
        its = t._ocr(im)
        assert t._classify(im, its) == "prep"
        assert t._on_prep(im, its)
        assert t._tpl(im, "start", 0.85)["score"] < 0.85, "旧模板应确实不命中，靠 OCR 兜底"
        assert t._read_tickets(its) == 2
        t._pick_and_enter = _stub_enter
        t._upgrade_treasures = lambda dev, log: True
        t._setup_team = lambda dev, log: True
        t._season = "2-22"
        t._infinite = False
        frames = ["20_prep_fight_start.png", "20_prep_fight_start.png",
                  "11_team_confirm.png", "11_team_confirm.png",
                  "07_chest.png", "07_chest.png", "07_chest.png", "10_ticket.png"]
        d = _FlowDev(frames)
        assert t.run(d) is True
        hits = [(x, y) for s, x, y in d.taps if s == "模板:开始战斗"]
        assert len(hits) == 1, d.taps
        assert 0.85 <= hits[0][0] <= 0.98 and 0.86 <= hits[0][1] <= 0.96, hits
        assert not any(s == "back" for s, _, _ in d.taps), d.taps
        assert "认不出" not in " ".join(d.logs), d.logs
    finally:
        _restore(ctx)


def test_unknown_cycles_finish_day_instead_of_loop():
    """连续 3 轮「认不出→返回键→又被清单拉回」应当天收手，不占死调度。"""
    ctx = _isolate()
    try:
        t = GB.GuardianBattleTask()
        t._pick_and_enter = _stub_enter
        t._upgrade_treasures = lambda dev, log: True
        t._setup_team = lambda dev, log: True
        t._season = "2-22"
        t._infinite = False
        black = np.zeros((1080, 1920, 3), dtype=np.uint8)
        d = _FlowDev(["02_list.png"] + [black] * 40)
        assert t.run(d) is True
        assert "今日收手，避免死循环" in " ".join(d.logs), d.logs
        assert sum(1 for s, _, _ in d.taps if s == "back") <= 4, d.taps
        assert t._account(d)["done_day"] == t._day()
    finally:
        _restore(ctx)


if __name__ == "__main__":
    import traceback
    tests = [
        test_tpl_crop_matrix,
        test_features_and_registry,
        test_classify_all_fixtures_and_readers,
        test_state_per_account_and_first_ticket,
        test_non_infinite_flow_chest_once_and_ticket_cancel,
        test_infinite_opens_two_chests_and_optional_diamond_buy,
        test_team_fail_cancels_battle,
        test_no_treasure_selection_skips_red_dot_logic,
        test_pick_and_enter_waits_for_prep_and_scrolls_card_column,
        test_pick_and_enter_prefers_visible_unlocked_and_scans_difficulty,
        test_pick_and_enter_skips_when_already_in_prep,
        test_wait_state_change_crosses_loading_frames,
        test_team_confirm_dialog_tapped_once_and_battle_flow,
        test_list_all_locked_marks_day_done_no_polling,
        test_battle_unknown_waits_instead_of_back,
        test_in_fight_ignores_misclassified_season_page,
        test_team_partial_count_not_marked_reconfigure_next_time,
        test_setup_team_all_clear_then_manual_treasures_and_5_cookies,
        test_flash_prep_not_retapped_and_battle_team_layer_noise_ignored,
        test_next_team_dialog_picks_green_battle_and_continues,
        test_prep_fight_start_button_variant_recognized,
        test_unknown_cycles_finish_day_instead_of_loop,
    ]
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
