# -*- coding: utf-8 -*-
"""裂隙守护者离线回归：用真实截图把识别/顺序/读数假设钉死。

pytest 不是必需；直接 `python tests/test_rift_guardian.py` 也能跑。
"""
import os
import sys

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from app.tasks.rift_guardian import RiftGuardianTask, TPL, BOX  # noqa: E402
from app.tasks import REGISTRY  # noqa: E402
from app.config import TASK_ORDER  # noqa: E402
from app.core.runner import TASK_INTERVAL_MIN  # noqa: E402
from app.core import vision as V  # noqa: E402

FIX = os.path.join(ROOT, "tests", "fixtures_rg")
TASK = RiftGuardianTask()


def img(n):
    fs = [f for f in os.listdir(FIX) if f.startswith(n + "_") and f.endswith(".png")]
    assert fs, "缺少截图夹具 " + n
    return cv2.imdecode(np.fromfile(os.path.join(FIX, fs[0]), dtype=np.uint8), 1)


def test_template_target_and_discrimination():
    cases = [
        ("rg_entry.png", "02", ["03", "06", "09", "10", "12"]),
        ("rg_challenge.png", "03", ["02", "06", "09", "10", "12"]),
        ("rg_equip.png", "01", ["03", "09", "10", "12"]),
        ("rg_equipped.png", "04", ["02", "06", "09", "10"]),
        ("rg_combo.png", "09", ["03", "05", "06", "10", "12"]),
        ("rg_instant.png", "10", ["03", "05", "09", "12", "17"]),
        ("rg_reward_title.png", "09", ["03", "06", "10", "12", "14"]),
        ("rg_result_title.png", "12", ["03", "06", "09", "10"]),
        ("rg_leave.png", "12", ["03", "06", "09", "10"]),
        ("rg_all_upgrade.png", "14", ["03", "06", "09", "10", "12"]),
        ("rg_confirm.png", "15", ["03", "06", "09", "10", "12"]),
        ("rg_hard_sel.png", "03", ["06", "09", "10", "12"]),
    ]
    for name, target, others in cases:
        s = V.find_tpl(img(target), TPL.get(name.replace(".png", ""), name),
                       (0, 0, 1, 1), 0.0) if name in TPL else V.find_tpl(
                           img(target), name, (0, 0, 1, 1), 0.0)
        assert s >= 0.95, (name, target, s)
        for other in others:
            s2 = V.find_tpl(img(other), name, (0, 0, 1, 1), 0.0)
            assert s2 <= 0.60, (name, "误命中", other, s2)


def test_classify_real_screens():
    expected = {
        "02": "adv", "03": "event", "04": "tower", "05": "reward",
        "06": "battle", "09": "reward", "10": "battle", "12": "result",
        "14": "codex", "15": "level_dialog", "16": "tower", "17": "battle",
        "23": "paused", "24": "codex",
    }
    got = {}
    for n, want in expected.items():
        got[n] = TASK._classify(img(n))
        assert got[n] == want, (n, want, got[n])


def test_read_header():
    cases = {
        "06": (23, 11, "hard"),
        "07": (27, 8, "hard"),
        "17": (1, 5, "hard"),
        "22": (17, 31, "hard"),
    }
    for n, (wave, monsters, mode) in cases.items():
        h = TASK.read_header(img(n))
        assert h == {"wave": wave, "monsters": monsters, "mode": mode}, (n, h)


def test_read_bottom_population_and_cash():
    cases = {"06": (16, 44), "07": (18, 113), "08": (17, 238),
             "10": (18, 373), "17": (0, 210), "22": (10, 20)}
    for n, (pop, cash) in cases.items():
        b = TASK.read_bottom(img(n))
        assert (b["pop"], b["cash"]) == (pop, cash), (n, b)


def test_read_tower_charge():
    cases = {"06": 4, "07": 5, "10": 5, "11": 0, "17": 1, "22": 2}
    for n, want in cases.items():
        got = TASK.read_tower(img(n))
        assert got == want, (n, got, want)


def test_read_upgrade_levels_and_costs():
    cases = {
        "17": ([1, 1, 1, 1], [10, 50, 10, 30]),
        "18": ([1, 4, 3, 1], [10, 100, 30, 30]),
        "21": ([1, 4, 3, 6], [10, 100, 30, 100]),
        "22": ([1, 4, 3, 10], [10, 100, 30, -1]),
        "06": ([1, 4, 3, 10], [10, 100, 30, -1]),
        "11": ([11, 13, 3, 10], [120, 250, 30, -1]),
    }
    for n, (levels, costs) in cases.items():
        got = TASK.read_levels(img(n))
        assert list(got["levels"].values()) == levels, (n, got["levels"], levels)
        assert list(got["costs"].values()) == costs, (n, got["costs"], costs)


def test_read_event_ticket_and_time():
    a = TASK.read_event(img("03"))
    b = TASK.read_event(img("13"))
    assert a == {"ticket": 5, "has_time": True}, a
    assert b == {"ticket": 4, "has_time": True}, b


def test_reward_choice_combo_priority():
    assert TASK.reward_choice(img("09")) == 1, "中间卡有可组合！时必须选中间"
    assert TASK.reward_choice(img("05")) == 2, "没有可组合！时默认最右"


def test_registration_and_intervals():
    assert "rift_guardian" in REGISTRY
    assert ("rift_guardian", "裂隙守护者") in TASK_ORDER
    assert TASK_INTERVAL_MIN["rift_guardian"] == 60
    assert REGISTRY["rift_guardian"].daily is True


class _FakeDev:
    def __init__(self):
        self.taps = []
        self.backs = 0

    def tap(self, x, y, src=""):
        self.taps.append((round(x, 3), round(y, 3), src))

    def sleep(self, s):
        pass

    def cap(self):
        return object()

    def log(self, *a):
        pass

    def back(self):
        self.backs += 1


def test_paused_menu_detected_and_continue_coords():
    im = img("23")
    b = TASK._paused_continue(im)
    assert b and "继续" in b["text"], b
    assert 0.42 <= b["cx"] <= 0.58 and 0.33 <= b["cy"] <= 0.43, b
    assert TASK._classify(im) == "paused"
    assert TASK._paused_continue(img("06")) is None


def test_codex_detail_without_all_upgrade_goes_back():
    t = RiftGuardianTask()
    dev = _FakeDev()
    r = t._handle_codex(dev, img("24"), lambda *a: None, False)
    assert r == "back" and dev.backs == 1 and not dev.taps


def test_codex_without_upgrade_button_goes_back():
    import app.tasks.rift_guardian as rg

    t = RiftGuardianTask()
    dev = _FakeDev()
    t._ocr = lambda *a, **k: []
    old = rg.V.find_tpl_pos
    rg.V.find_tpl_pos = lambda *a, **k: {"score": 0.0, "cx": 0.0, "cy": 0.0}
    try:
        r = t._handle_codex(dev, object(), lambda *a: None, False)
        assert r == "back" and dev.backs == 1 and not dev.taps
    finally:
        rg.V.find_tpl_pos = old


def test_codex_recognized_by_title_without_all_upgrade_template():
    import app.tasks.rift_guardian as rg

    t = RiftGuardianTask()
    t.read_header = lambda im: {"wave": -1, "monsters": -1, "mode": ""}

    def fake_ocr(im, box=None, scale=1.0, min_score=0.45):
        if box == [0.42, 0.04, 0.58, 0.14]:
            return [{"text": "图鉴", "cx": 0.5, "cy": 0.08, "score": 0.99}]
        return []

    t._ocr = fake_ocr
    old = rg.V.find_tpl
    rg.V.find_tpl = lambda *a, **k: 0.0
    try:
        assert t._classify(object()) == "codex"
    finally:
        rg.V.find_tpl = old


def test_sync_pair_upgrades_lower_level_first():
    import app.tasks.rift_guardian as rg

    t = RiftGuardianTask()
    dev = _FakeDev()
    old = rg.V.green_pixels
    rg.V.green_pixels = lambda *a, **k: 999
    try:
        levels = {"speed": 2, "attack": 5, "cooldown": 1, "prob": 1}
        assert t._tap_sync_pair(dev, object(), levels, lambda *a: None, 6) is True
        srcs = [s for _, _, s in dev.taps]
        assert srcs == ["图色:同步强化-speed"] * 4 + ["图色:同步强化-attack"], srcs
        assert levels["speed"] == 6 and levels["attack"] == 6

        dev2 = _FakeDev()
        levels2 = {"speed": 1, "attack": 1, "cooldown": 1, "prob": 1}
        t._tap_sync_pair(dev2, object(), levels2, lambda *a: None, 99)
        srcs2 = [s for _, _, s in dev2.taps]
        assert len(srcs2) == 12
        assert abs(levels2["speed"] - levels2["attack"]) <= 1, levels2
        assert srcs2[0] != srcs2[1], "必须交替同步，不能连点同一项"
    finally:
        rg.V.green_pixels = old


def test_boss_tower_released_until_zero():
    import app.tasks.rift_guardian as rg

    t = RiftGuardianTask()
    dev = _FakeDev()
    dev.tower = 3
    base_tap = dev.tap

    def tap(x, y, src=""):
        base_tap(x, y, src)
        if abs(x - 0.066) < 1e-6 and abs(y - 0.886) < 1e-6 and dev.tower > 0:
            dev.tower -= 1

    dev.tap = tap
    t.read_header = lambda im: {"wave": 10, "monsters": 5, "mode": "hard"}
    t.read_bottom = lambda im: {"pop": 10, "cash": 100}
    t.read_tower = lambda im: dev.tower
    t._instant_button = lambda im: None
    t.read_levels = lambda im: {
        "levels": {k: 5 for k in rg.UPGRADE_ORDER},
        "costs": {k: 100 for k in rg.UPGRADE_ORDER},
    }
    old_all = rg.V.find_tpl_all
    rg.V.find_tpl_all = lambda *a, **k: []
    try:
        st = rg.new_battle_state()
        r = t._battle_tick(dev, object(), st, lambda *a: None)
        assert r is True
        assert dev.tower == 0, dev.tower
        assert len(dev.taps) == 3, dev.taps
        assert all(abs(x - 0.066) < 1e-6 and abs(y - 0.886) < 1e-6
                   for x, y, _ in dev.taps), dev.taps
        assert st["boss_wave"] == 10
    finally:
        rg.V.find_tpl_all = old_all


def test_full_population_stop_summon_blocks_normal_summon():
    import app.tasks.rift_guardian as rg

    t = RiftGuardianTask()
    dev = _FakeDev()
    pop = {"v": 18}
    t.read_header = lambda im: {"wave": 3, "monsters": 10, "mode": "hard"}
    t.read_dock = lambda im: {"pop": pop["v"], "cash": 500, "summon_cost": 100}
    t.read_tower = lambda im: 0
    t._instant_button = lambda im: None
    t.read_levels = lambda im: {
        "levels": {"speed": 5, "attack": 5, "cooldown": 3, "prob": 10},
        "costs": {"speed": 100, "attack": 100, "cooldown": 30, "prob": 100},
    }
    t._ocr = lambda *a, **k: [{"text": "召唤", "cx": 0.88, "cy": 0.88}]
    old_gp, old_gr, old_all = rg.V.green_pixels, rg.V.greenness, rg.V.find_tpl_all
    rg.V.green_pixels = lambda *a, **k: 0
    rg.V.greenness = lambda *a, **k: 99
    rg.V.find_tpl_all = lambda *a, **k: []
    try:
        st = rg.new_battle_state()
        st.update(init_done=True, summons=3, prob_maxed=True,
                  heroes=0, stop_summon=False)
        # 满 18/18：标记永久停止普通召唤
        t._battle_tick(dev, object(), st, lambda *a: None)
        assert st["stop_summon"] is True
        # 回收后 17/18 有空位，也不能再普通召唤
        pop["v"] = 17
        dev.taps.clear()
        t._battle_tick(dev, object(), st, lambda *a: None)
        assert not any(abs(x - 0.88) < 0.05 and abs(y - 0.88) < 0.05
                       for x, y, _ in dev.taps), dev.taps
    finally:
        rg.V.green_pixels, rg.V.greenness, rg.V.find_tpl_all = old_gp, old_gr, old_all


def test_read_dock_pop_cash_summon_cost():
    cases = {
        "06": (16, 44, 102), "10": (18, 373, 112), "17": (0, 210, 30),
        "21": (9, 260, 60), "22": (10, 20, 78),
    }
    for n, (pop, cash, cost) in cases.items():
        d = TASK.read_dock(img(n))
        assert (d["pop"], d["cash"], d["summon_cost"]) == (pop, cash, cost), (n, d)


def test_instant_summon_text_finds_both_avatars():
    im = img("10")
    its = TASK._ocr(im, BOX["instant"], scale=1.5)
    hits = [it for it in its if "立即召唤" in TASK._norm(it["text"])]
    hits.sort(key=lambda it: it["cy"])
    assert len(hits) == 2, hits
    assert hits[1]["cy"] > hits[0]["cy"] + 0.10, hits
    b = TASK._instant_button(im)
    assert b and abs(b["cx"] - hits[0]["cx"]) < 0.01, b


def test_summon_cost_60_gate_then_prob_max():
    import app.tasks.rift_guardian as rg

    t = RiftGuardianTask()
    dev = _FakeDev()
    dock = {"pop": 3, "cash": 500, "summon_cost": 30}
    lv = {"speed": 1, "attack": 4, "cooldown": 3, "prob": 3}
    costs = {"speed": 10, "attack": 100, "cooldown": 30, "prob": 100}
    t._instant_button = lambda im: None
    t.read_header = lambda im: {"wave": 5, "monsters": 10, "mode": "hard"}
    t.read_dock = lambda im: dict(dock)
    t.read_levels = lambda im: {"levels": lv, "costs": costs}
    t._ocr = lambda *a, **k: [{"text": "召唤", "cx": 0.88, "cy": 0.88}]
    old_gp, old_gr, old_ft = rg.V.green_pixels, rg.V.greenness, rg.V.find_tpl
    rg.V.green_pixels = lambda *a, **k: 999
    rg.V.greenness = lambda *a, **k: 99
    rg.V.find_tpl = lambda *a, **k: 0.0
    try:
        st = rg.new_battle_state()
        st.update(init_done=True, summons=3, heroes=0)
        # 召唤费用 30 块：只召唤，不能提前点召唤机率
        t._battle_tick(dev, object(), st, lambda *a: None)
        assert dev.taps and all(abs(x - 0.88) < 0.01 for x, y, _ in dev.taps), dev.taps
        assert lv["prob"] == 3 and st["cost_reached"] is False
        # 费用到 60 块：停止普通召唤，连续点召唤机率到 10
        dev.taps.clear()
        dock["summon_cost"] = 60
        t._battle_tick(dev, object(), st, lambda *a: None)
        assert st["cost_reached"] is True
        assert lv["prob"] == 10, lv
        assert dev.taps and all(abs(x - 0.760) < 0.01 for x, y, _ in dev.taps), dev.taps
        # 机率满级后恢复普通召唤
        d2 = _FakeDev()
        t._battle_tick(d2, object(), st, lambda *a: None)
        assert st["prob_maxed"] is True
        assert any(abs(x - 0.88) < 0.01 for x, y, _ in d2.taps), d2.taps
    finally:
        rg.V.green_pixels, rg.V.greenness, rg.V.find_tpl = old_gp, old_gr, old_ft


def test_speed_capped_at_10_then_attack_only():
    """★ 2026-12-20 用户：攻速到 10 级不再升级，只升级攻击力。"""
    import app.tasks.rift_guardian as rg

    t = RiftGuardianTask()
    dev = _FakeDev()
    old = rg.V.green_pixels
    rg.V.green_pixels = lambda *a, **k: 999
    try:
        # 攻速已经 10 → 只点攻击力
        levels = {"speed": 10, "attack": 5, "cooldown": 1, "prob": 1}
        assert t._tap_sync_pair(dev, object(), levels, lambda *a: None, 99) is True
        srcs = [s for _, _, s in dev.taps]
        assert all("attack" in s for s in srcs), srcs
        assert levels["speed"] == 10 and levels["attack"] == 17, levels

        # 攻速 9 → 先补攻速到 10，之后只升攻击力
        dev2 = _FakeDev()
        levels2 = {"speed": 9, "attack": 9, "cooldown": 1, "prob": 1}
        t._tap_sync_pair(dev2, object(), levels2, lambda *a: None, 99)
        srcs2 = [s for _, _, s in dev2.taps]
        assert levels2["speed"] == 10, levels2
        assert all("speed" not in s for s in srcs2[2:]), srcs2
    finally:
        rg.V.green_pixels = old


def test_mode_tab_skips_unlock_hint():
    """★ 2026-12-21 用户：困难已解锁但没点到。
    实机截图 OCR：无限模式上面有锁提示「通过困难模式」@(0.342,0.239)，排在「困难模式」
    @(0.215,0.277) 前面；旧逻辑子串匹配会点到提示上。"""
    its = [
        {"text": "Clear", "cx": 0.062, "cy": 0.240},
        {"text": "通过困难模式", "cx": 0.342, "cy": 0.239},
        {"text": "普通模式", "cx": 0.084, "cy": 0.277},
        {"text": "困难模式", "cx": 0.215, "cy": 0.277},
        {"text": "无限模式", "cx": 0.344, "cy": 0.277},
    ]
    h = RiftGuardianTask._find_tab(its, "困难模式")
    assert h is not None and abs(h["cx"] - 0.215) < 1e-6, h
    n = RiftGuardianTask._find_tab(its, "普通模式")
    assert n is not None and abs(n["cx"] - 0.084) < 1e-6, n


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in fns:
        fn()
        print("PASS", fn.__name__)
    print("ALL PASS", len(fns))
