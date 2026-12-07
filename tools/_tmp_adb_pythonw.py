# -*- coding: utf-8 -*-
"""在无控制台环境（pythonw）里测试 adb 调用，结果写文件。"""
import os
import sys
import time

sys.path.insert(0, ".")
OUT = "D:/tmp_trade/adb_pythonw.txt"
lines = ["start %s" % time.strftime("%H:%M:%S")]


def w(s):
    lines.append(s)


try:
    from app.core.adb import Adb
    a = Adb("127.0.0.1:16448")
    w("path=%s" % a.adb_path)
    c, o, e = a.run(["get-state"], timeout=8)
    w("get-state rc=%d out=%r err=%r" % (c, o, e))
    c, o, e = a.run(["connect", a.serial], timeout=8)
    w("connect rc=%d out=%r err=%r" % (c, o, e))
    c, o, e = a.run(["get-state"], timeout=8)
    w("get-state2 rc=%d out=%r err=%r" % (c, o, e))
    img = a.screencap()
    w("screencap=%s" % (None if img is None else img.shape))
except Exception as ex:
    import traceback
    w("EXC " + traceback.format_exc())
finally:
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
