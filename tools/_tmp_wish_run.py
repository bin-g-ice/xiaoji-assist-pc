# -*- coding: utf-8 -*-
"""实机跑一次许愿树任务（只跑这一项，不动其它任务）。"""
import sys
import time

sys.path.insert(0, ".")
from app.core.device import Device  # noqa: E402
from app.core.runner import TaskClock  # noqa: E402
from app.tasks.wish import WishTask  # noqa: E402

SERIAL = "127.0.0.1:16448"


def main():
    dev = Device(SERIAL, None, logger=lambda m: print("  " + m), name="MuMu-1")
    dev.clock = TaskClock(SERIAL)
    print("开始：", time.strftime("%H:%M:%S"))
    t0 = time.time()
    try:
        ok = WishTask().run(dev)
    except Exception as e:
        import traceback
        traceback.print_exc()
        ok = "异常 %s" % e
    print("结果：%s  用时 %.1fs" % (ok, time.time() - t0))
    d = dev.clock.data.get("wish@due")
    if d:
        print("下次到点：%s（%.0f 秒后）"
              % (time.strftime("%H:%M:%S", time.localtime(d / 1000.0)),
                 d / 1000.0 - time.time()))


if __name__ == "__main__":
    main()
