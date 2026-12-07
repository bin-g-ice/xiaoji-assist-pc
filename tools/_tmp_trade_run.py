# -*- coding: utf-8 -*-
"""实机跑一次海上贸易中心（只跑这一项），验证入口循环修复。"""
import sys
import time

sys.path.insert(0, ".")
from app.core.device import Device  # noqa: E402
from app.core.runner import TaskClock  # noqa: E402
from app.core.cooldown import Cooldown  # noqa: E402
from app.tasks.trade import TradeTask  # noqa: E402

SERIAL = "127.0.0.1:16448"


def main():
    cd = Cooldown(SERIAL)
    cd.data.pop("trade", None)
    cd._save()
    print("已清 trade 冷却")

    dev = Device(SERIAL, None, logger=lambda m: print("  " + m), name="MuMu-1")
    dev.clock = TaskClock(SERIAL)
    print("开始：", time.strftime("%H:%M:%S"))
    t0 = time.time()
    try:
        ok = TradeTask().run(dev)
    except Exception as e:
        import traceback
        traceback.print_exc()
        ok = "异常 %s" % e
    print("结果：%s  用时 %.1fs" % (ok, time.time() - t0))
    print("下次 trade：", cd.get("trade") and time.strftime(
        "%H:%M:%S", time.localtime(cd.get("trade") / 1000.0)))


if __name__ == "__main__":
    main()
