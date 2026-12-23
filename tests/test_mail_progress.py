# -*- coding: utf-8 -*-
"""2026-12-24 小狗邮箱「每天 3 次机会」与任务完成情况明细回归。

覆盖：
  1. pick_mail_offer：只领物品库勾选的礼物；满 3 次不再进；22:00 轮次兜底随便领一个；
  2. is_last_mail_window：21:40–21:59（22:00 轮次）判定；
  3. PlazaTask.mail_due：今日领满 3 次后不再触发邮箱窗口；
  4. extract_detail：从任务日志提取「邮箱领取「XX」」等细致完成情况；
  5. TaskProgress / mail_progress：按账号记录今日完成次数与明细；
  6. task_due_map：轮询倒计时与今日已完成标记。

直接 `python tests/test_mail_progress.py` 运行。
"""
import json
import os
import sys
import time
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app.core import cooldown as CD  # noqa: E402
from app.core import progress as P  # noqa: E402
from app.core.runner import TaskClock, task_due_map  # noqa: E402
from app.tasks import plaza  # noqa: E402

FIX = os.path.join(ROOT, "tests")


def test_pick_mail_offer_only_picks_checked_and_max_three():
    """只领勾选礼物；勾选顺序即优先级；满 3 次后一律不领。"""
    names = ["魔法粉末", "神秘礼盒", "金币袋"]
    # 勾选顺序决定优先：即使魔法粉末在第一张，也先命中勾选列表靠前的神秘礼盒
    assert plaza.pick_mail_offer(names, ["神秘礼盒", "魔法粉末"], 0) == (1, "pick")
    assert plaza.pick_mail_offer(names, ["魔法粉末", "神秘礼盒"], 0) == (0, "pick")
    assert plaza.pick_mail_offer(names, ["神秘礼盒"], 1) == (1, "pick")
    # 没有勾选的礼物：不领，留次数
    assert plaza.pick_mail_offer(names, ["经验糖水"], 0) == (-1, "nopick")
    assert plaza.pick_mail_offer(names, [], 0) == (-1, "nopick")
    # 今日 3 次已领满：不再进入邮箱小狗
    assert plaza.pick_mail_offer(names, ["魔法粉末"], 3) == (-1, "full")
    assert plaza.pick_mail_offer(names, ["魔法粉末"], 4) == (-1, "full")


def test_last_mail_window_and_forced_fallback():
    """22:00 轮次（21:40–21:59）没领满 3 次 → 随便领一个把次数用掉。"""
    with mock.patch.object(plaza.time, "localtime",
                           return_value=time.struct_time((2026, 12, 24, 21, 45, 0, 3, 358, 0))):
        assert plaza.is_last_mail_window() is True
    with mock.patch.object(plaza.time, "localtime",
                           return_value=time.struct_time((2026, 12, 24, 19, 45, 0, 3, 358, 0))):
        assert plaza.is_last_mail_window() is False

    names = ["魔法粉末", "神秘礼盒", "金币袋"]
    assert plaza.pick_mail_offer(names, ["经验糖水"], 2, forced=True) == (0, "forced")
    assert plaza.pick_mail_offer(names, [], 1, forced=True) == (0, "forced")
    # 22:00 轮次若有勾选礼物，仍然优先领勾选的
    assert plaza.pick_mail_offer(names, ["神秘礼盒"], 2, forced=True) == (1, "pick")
    # 已经领满 3 次，即使 22:00 兜底也不再领
    assert plaza.pick_mail_offer(names, [], 3, forced=True) == (-1, "full")


def test_mail_due_false_after_three_claims(tmp_path):
    """mail_due 读取当日 plaza_state，满 3 次返回 False（runner 不再进邮箱）。"""
    from app.core import device as DEV
    with mock.patch.object(plaza, "DATA_DIR", str(tmp_path)), \
         mock.patch.object(plaza, "mail_window", return_value=True):
        t = plaza.PlazaTask()
        dev = type("D", (), {"serial": "127.0.0.1:16448"})()
        path = t._state_path(dev)
        today = time.strftime("%Y-%m-%d")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"mail_day": today, "mail_got": 2, "mail_slot": ""}, f)
        assert t.mail_due(dev) is True
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"mail_day": today, "mail_got": 3, "mail_slot": ""}, f)
        assert t.mail_due(dev) is False


def test_extract_detail_from_mail_logs():
    """任务明细从实际日志里提取，能看清「领了什么」。"""
    lines = [
        "小狗邮箱：地图命中红礼盒 0.92 @(0.400,0.500)",
        "小狗邮箱三选一读到：魔法粉末 / 神秘礼盒 / 金币袋（3/3）",
        "勾选第 3 张「魔法粉末」@(0.725,0.650)",
        "小狗邮箱领取完成，本次选「魔法粉末」（今日 2/3）",
        "小狗邮箱窗口已处理（2026122406，今日 2/3）",
    ]
    assert P.extract_detail(lines, "plaza", True) == "邮箱领取「魔法粉末」"
    forced = ["小狗邮箱：22:00 轮次兜底，今日 2/3 未领满，随便领「金币袋」",
              "小狗邮箱领取完成，本次选「金币袋」（今日 3/3）"]
    assert P.extract_detail(forced, "plaza", True) == "邮箱领取「金币袋」"
    nopick = ["小狗邮箱：三选一里没有勾选的礼物（魔法粉末）→ 今日 0/3，不领，留着次数等下个窗口"]
    assert P.extract_detail(nopick, "plaza", True) == "未领（未命中勾选）"
    assert P.extract_detail(["[每日悬赏] 完成，用时 195.2s"], "bounty", True) == ""


def test_progress_and_mail_progress(tmp_path):
    """按账号持久化今日完成次数与明细，跨天自动归零。"""
    with mock.patch.object(P, "DATA_DIR", str(tmp_path)):
        serial = "127.0.0.1:16448"
        pg = P.TaskProgress(serial)
        pg.record("wish", True, "许愿树提交 4 个委托", ts=time.time() - 600)
        pg.record("wish", True, "许愿树领取完成", ts=time.time() - 120)
        assert pg.get("wish")["ok"] == 2
        assert len(pg.get("wish")["items"]) == 2
        assert pg.get("wish")["last"] == "许愿树领取完成"
        assert pg.summary()["tasks"] == 1

        # 跨天归零：同一个文件当天数据不再算进今天
        yesterday = int(time.time()) - 90000
        pg.record("bounty", True, "昨天的悬赏", ts=yesterday)
        assert "bounty" not in pg.get("bounty") or pg.get("bounty") == {}
        assert pg.summary()["tasks"] == 1

        safe = "127_0_0_1_16448"
        with open(os.path.join(str(tmp_path), "plaza_state_%s.json" % safe), "w",
                  encoding="utf-8") as f:
            json.dump({"mail_day": time.strftime("%Y-%m-%d"), "mail_got": 2,
                       "mail_got_items": [{"t": "02:05", "name": "魔法粉末"},
                                          {"t": "06:05", "name": "神秘礼盒"}]}, f)
        got, items = P.mail_progress(serial)
        assert got == 2
        assert [i["name"] for i in items] == ["魔法粉末", "神秘礼盒"]


def test_task_due_map(tmp_path):
    """轮询倒计时：今日已完成给 None，@due / CD 影响下次到点。"""
    from app.core import runner as R
    import app.config as CFG
    with mock.patch.object(R, "DATA_DIR", str(tmp_path)), \
         mock.patch.object(CD, "DATA_DIR", str(tmp_path)), \
         mock.patch.object(CFG, "DATA_DIR", str(tmp_path)):
        serial = "127.0.0.1:16448"
        safe = "127_0_0_1_16448"
        now = time.time() * 1000
        with open(os.path.join(str(tmp_path), "task_last_%s.json" % safe), "w",
                  encoding="utf-8") as f:
            json.dump({"wish": now - 1000, "wish@due": now + 600000,
                       "bounty": now - 600000}, f)
        with open(os.path.join(str(tmp_path), "state_%s.json" % safe), "w",
                  encoding="utf-8") as f:
            json.dump({"wish": time.strftime("%Y%m%d")}, f)
        out = task_due_map(serial, ["wish", "bounty"], {}, {})
        assert out["wish"] is None
        # bounty：上次 10 分钟前 + 30 分钟间隔 → 约剩 20 分钟
        assert 1180 <= out["bounty"] <= 1200


if __name__ == "__main__":
    import inspect
    import tempfile
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    ok = 0
    for fn in fns:
        try:
            arg = tempfile.mkdtemp(prefix="mail_prog_") if inspect.signature(fn).parameters else None
            fn(arg) if arg is not None else fn()
            print("[PASS]", fn.__name__)
            ok += 1
        except Exception as e:
            print("[FAIL]", fn.__name__, repr(e))
            raise
    print("通过 %d/%d" % (ok, len(fns)))
