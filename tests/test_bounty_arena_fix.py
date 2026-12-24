# -*- coding: utf-8 -*-
"""2026-12-24 修复回归：
  1. 每日悬赏胜利画面左上角仍有战斗计时 00:31.07 → 不能判成「战斗中」卡死；
  2. task_due_map 必须读取热气球等自动识别任务写入的 CD 冷却（4 小时），不再显示固定 15 分钟；
  3. 竞技场不读门票剩余，有票一直打；弹出「补充入场券」= 今日打完。
直接 `python tests/test_bounty_arena_fix.py` 运行。
"""
import json
import os
import sys
import time
from unittest import mock

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app.core import cooldown as CD  # noqa: E402
from app.core.runner import task_due_map  # noqa: E402
from app.tasks.arena import ArenaTask  # noqa: E402
from app.tasks.bounty import BountyTask  # noqa: E402

FIX = os.path.join(ROOT, "tests", "fixtures_bounty_victory_timer.png")


def _img(path):
    return cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)


def test_bounty_victory_with_timer_is_not_battle():
    im = _img(FIX)
    t = BountyTask()
    assert t._result_banner(im) is True, "胜利横幅应识别"
    assert t._in_battle(im) is False, "胜利画面不能判成战斗中"


def test_task_due_map_respects_balloon_cd(tmp_path):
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
            json.dump({"balloon": now - 1000}, f)
        cd = CD.Cooldown(serial)
        cd.set_sec("balloon", 4 * 3600, pad_sec=0)
        out = task_due_map(serial, ["balloon"], {}, {})
        assert 4 * 3600 - 5 <= out["balloon"] <= 4 * 3600 + 30, out


def test_arena_no_ticket_reading_and_buy_popup_ends():
    import inspect
    src = inspect.getsource(ArenaTask.run)
    assert "_tickets_left(" not in src and "门票剩余：" not in src
    assert "补充入场券" in src and "_ticket_buy_open" in src

    class D:
        serial = "127.0.0.1:16448"
        logs = []

        def log(self, m):
            self.logs.append(m)

        def sleep(self, s):
            pass

        def cap(self):
            return np.zeros((1080, 1920, 3), np.uint8)

    t = ArenaTask()
    # 2026-12-24 用户实机「补充8个/补充1个竞技场入场券 + 购买」弹窗
    buy_im = _img(os.path.join(ROOT, "tests", "fixtures_arena_buy_popup.png"))
    assert t._ticket_buy_open(buy_im) is True, "补票弹窗必须识别为买票界面"
    d = D()
    closed = []
    with mock.patch.object(t, "_ticket_buy_open", lambda img: True), \
         mock.patch.object(t, "_close_ticket_buy", lambda dev: closed.append(True)), \
         mock.patch.object(t, "_on_list", lambda img: False), \
         mock.patch.object(t, "_arena_settling", lambda img: False), \
         mock.patch.object(t, "_tap_battle_tab_if_arena_main", lambda dev, img: False), \
         mock.patch("app.core.nav.in_main", lambda img: False):
        assert t._ensure_list(d, 2, False) == "noticket"
    assert closed, "买票弹窗应被关闭"
    assert any("门票用完" in x for x in d.logs)


if __name__ == "__main__":
    import inspect
    import tempfile
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    ok = 0
    for fn in fns:
        try:
            arg = tempfile.mkdtemp(prefix="bounty_arena_") if inspect.signature(fn).parameters else None
            fn(arg) if arg is not None else fn()
            print("[PASS]", fn.__name__)
            ok += 1
        except Exception as e:
            print("[FAIL]", fn.__name__, repr(e))
            raise
    print("通过 %d/%d" % (ok, len(fns)))
