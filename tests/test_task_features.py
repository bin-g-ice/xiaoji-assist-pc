# -*- coding: utf-8 -*-
"""全任务子功能开关 + 日常签到任务合并回归测试。"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app import config as CFG  # noqa: E402
from app.config import TASK_ORDER, migrate_daily_checkin  # noqa: E402
from app.core import features as FEAT, settings  # noqa: E402
from app.tasks import REGISTRY  # noqa: E402
from app.tasks import daily_checkin as DC  # noqa: E402
from app.tasks.mine import MineTask  # noqa: E402
from app.tasks.production import ProductionTask  # noqa: E402
from app.tasks.star_tower import StarTowerTask  # noqa: E402


class _TempSettings:
    """隔离 settings.json 与每日状态文件，避免测试污染真实账号配置。"""

    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "settings.json")
        self.old = (settings.PATH, settings.DATA_DIR, CFG.DATA_DIR)
        settings.DATA_DIR = self.tmp.name
        CFG.DATA_DIR = self.tmp.name
        settings.PATH = self.path

    def close(self):
        settings.PATH, settings.DATA_DIR, CFG.DATA_DIR = self.old
        self.tmp.cleanup()


def test_registry_all_tasks_and_plain_feature_names():
    keys = [k for k, _ in TASK_ORDER]
    assert "daily_checkin" in keys
    for old in ("gift", "freereward", "pass", "star"):
        assert old not in keys, "旧签到任务应从任务列表移除：" + old
        assert old not in REGISTRY
        assert any(g == old for _, g in FEAT.ui_groups("daily_checkin"))
    for key in keys:
        assert key in REGISTRY, key
        groups = FEAT.ui_groups(key)
        assert groups, "任务缺少子功能分组：" + key
        total = sum(len(FEAT.items(g)) for _, g in groups)
        assert total >= 1, "任务没有子功能：" + key
        for _, g in groups:
            for it in FEAT.items(g):
                assert "（" not in it["name"] and "(" not in it["name"], (
                    "功能名不能带括号说明：%s/%s = %s" % (g, it["key"], it["name"]))
                assert it["hint"], "应提供独立提示文案：" + g + "/" + it["key"]
                if (g, it["key"]) in (("bounty", "buy"), ("guardian_battle", "buy")) \
                        or g == "guardian_treasure":
                    assert it["default"] is False, "该项默认不勾选：%s/%s" % (g, it["key"])
                else:
                    assert it["default"] is True, "默认应全部勾选：%s/%s" % (g, it["key"])
    assert [FEAT.setting_key("anniversary", k)
            for k in ("balloon", "dice", "museum")] == [
                "anniv_balloon", "anniv_dice", "anniv_museum"]
    assert FEAT.setting_key("bounty", "buy") == "bounty_buy"
    assert FEAT.setting_key("trade", "coin") == "coin_buy"


def test_features_on_off_per_account():
    ts = _TempSettings()
    try:
        assert FEAT.on("mine", "agar") is True
        assert FEAT.on("bounty", "buy") is False
        FEAT.set_on("mine", "agar", False, serial="127.0.0.1:16416")
        assert FEAT.on("mine", "agar", serial="127.0.0.1:16416") is False
        assert FEAT.on("mine", "agar", serial="127.0.0.1:16448") is True
        assert FEAT.any_on("mine", serial="127.0.0.1:16416") is True
        for it in FEAT.items("mine"):
            FEAT.set_on("mine", it["key"], False, serial="127.0.0.1:16416")
        assert FEAT.any_on("mine", serial="127.0.0.1:16416") is False
    finally:
        ts.close()


def test_single_feature_task_skip_without_touching_device():
    class D:
        def __init__(self):
            self.logs = []
            self.taps = 0

        def log(self, m):
            self.logs.append(m)

        def tap(self, *a, **kw):
            self.taps += 1

        def cap(self):
            return None

        def sleep(self, s):
            pass

        def save_fail_shot(self, *a, **kw):
            pass

    ts = _TempSettings()
    try:
        FEAT.set_on("production", "fill", False)
        d = D()
        assert ProductionTask().run(d) is True
        assert d.taps == 0 and "未勾选" in " ".join(d.logs)
    finally:
        ts.close()


def test_mine_respects_sub_switches():
    class D:
        def __init__(self):
            self.serial = "127.0.0.1:16416"
            self.logs = []
            self.taps = 0
            self.calls = []

        def log(self, m):
            self.logs.append(m)

        def tap(self, *a, **kw):
            self.taps += 1

        def sleep(self, s):
            pass

        def cap(self):
            return None

        def save_fail_shot(self, *a, **kw):
            pass

        def back(self):
            pass

    from app.core import cooldown as CD
    ts = _TempSettings()
    try:
        cd = CD.Cooldown("127.0.0.1:16416")
        cd.clear_all()
        for k in ("battle", "agar", "prospect", "dig", "cart"):
            FEAT.set_on("mine", k, False)
        d = D()
        assert MineTask().run(d) is True
        assert d.taps == 0 and "所有子功能均未勾选" in " ".join(d.logs)

        FEAT.set_on("mine", "battle", True)
        d2 = D()
        t = MineTask()
        t._enter_mine = lambda dev: "skip"
        assert t.run(d2) is True
        assert "进入" not in " ".join(d2.logs)
        cd.clear_all()
    finally:
        ts.close()


def test_star_tower_farm200_switch():
    assert StarTowerTask._allow_full_farm({"farm": True, "floor": 200}) is True
    ts = _TempSettings()
    try:
        FEAT.set_on("star_tower", "farm200", False)
        assert StarTowerTask._allow_full_farm({"farm": True, "floor": 200}) is False
    finally:
        ts.close()


def test_daily_checkin_config_migration():
    ts = _TempSettings()
    try:
        cfg = {"instances": [
            {"serial": "127.0.0.1:16416",
             "tasks": ["production", "gift", "freereward", "pass", "star", "mine"]},
            {"serial": "127.0.0.1:16448",
             "tasks": ["production", "gift", "freereward", "mine"]},
        ]}
        assert migrate_daily_checkin(cfg) is True
        t16 = cfg["instances"][0]["tasks"]
        t48 = cfg["instances"][1]["tasks"]
        assert t16 == ["production", "daily_checkin", "mine"], t16
        assert t48 == ["production", "daily_checkin", "mine"], t48
        assert "daily_checkin" in cfg["added_tasks"]
        # 16448 原本没勾选 pass/star，对应分组应默认关闭
        assert FEAT.on("pass", "daily", serial="127.0.0.1:16448") is False
        assert FEAT.on("star", "cookies", serial="127.0.0.1:16448") is False
        assert FEAT.on("gift", "send", serial="127.0.0.1:16448") is True
        assert FEAT.on("star", "cookies", serial="127.0.0.1:16416") is True
        assert migrate_daily_checkin(cfg) is False
    finally:
        ts.close()


def test_daily_checkin_runs_subtasks_in_order_and_retries_only_failed():
    ts = _TempSettings()
    try:
        t = DC.DailyCheckinTask()
        assert t.daily is True and t.day_offset_hours == 0
        order = []
        fail_star = {"v": True}

        def _sub(name, ok):
            class S:
                def __init__(self):
                    self.completed_today = None

                def run(self, dev):
                    order.append(name)
                    return ok
            return S

        orig = DC.SUBS
        DC.SUBS = [
            ("gift", "赠送好友礼物", _sub("gift", True)),
            ("freereward", "领取免费奖励", _sub("freereward", True)),
            ("pass", "王国通行证", _sub("pass", True)),
            ("star", "梦幻繁星岛", _sub("star", False)),
        ]
        try:
            class D:
                serial = "127.0.0.1:16416"
                logs = []

                def log(self, m):
                    self.logs.append(m)

            d = D()
            assert t.run(d) is False
            assert order == ["gift", "freereward", "pass", "star"]
            assert "日常签到·梦幻繁星岛：未完成" in " ".join(d.logs)
            # 第二次重试：前三项当天已完成，只跑失败的那项
            order.clear()
            DC.SUBS[3] = ("star", "梦幻繁星岛", _sub("star", True))
            assert t.run(d) is True
            assert order == ["star"], order
        finally:
            DC.SUBS = orig
    finally:
        ts.close()


if __name__ == "__main__":
    import traceback
    tests = [
        test_registry_all_tasks_and_plain_feature_names,
        test_features_on_off_per_account,
        test_single_feature_task_skip_without_touching_device,
        test_mine_respects_sub_switches,
        test_star_tower_farm200_switch,
        test_daily_checkin_config_migration,
        test_daily_checkin_runs_subtasks_in_order_and_retries_only_failed,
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
