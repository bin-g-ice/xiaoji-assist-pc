# -*- coding: utf-8 -*-
"""实测：MuMu SDK 截图 + 登录页收敛 settle_into_game（冷启动到主界面）。"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core import mumusdk, nav          # noqa: E402
from app.core.device import Device         # noqa: E402

serial = sys.argv[1] if len(sys.argv) > 1 else "127.0.0.1:16448"
adb = r"C:\Android\Sdk\platform-tools\adb.exe"

dev = Device(serial, adb, logger=print)
install = mumusdk.find_install()
print("install:", install)
print("index  :", mumusdk.index_for_serial(serial, install))

if "--cold" in sys.argv:
    print("force-stop 游戏 → 冷启动")
    dev.adb.force_stop()
    time.sleep(1.5)
    print("ensure_game:", dev.ensure_game())

t0 = time.time()
img = dev.cap()
print("cap    :", None if img is None else img.shape, "%.1fms" % ((time.time() - t0) * 1000))
if img is None:
    sys.exit(1)
print("in_main:", nav.in_main(img))
print("find_start:", nav.find_start(img))

t0 = time.time()
ok = nav.settle_into_game(dev)
print("settle :", ok, "%.1fs" % (time.time() - t0))

img = dev.cap()
print("after in_main:", nav.in_main(img))
if img is not None:
    out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "data", "settle_after.png")
    import cv2
    cv2.imencode(".png", img)[1].tofile(out)
    print("shot   :", out)
