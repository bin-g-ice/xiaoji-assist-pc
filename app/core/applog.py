# -*- coding: utf-8 -*-
"""应用级事件日志：启动/退出/退出流程/心跳。

用于区分「代码崩溃」「正常退出」「被外部强制终止」。
日志目录与 paths.py / main.py 完全一致。
"""
import os
import sys
import threading
import time
from datetime import datetime

_lock = threading.Lock()
_dir = None
_heartbeat_on = False


def stamp():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def log_dir():
    global _dir
    if _dir:
        return _dir
    if getattr(sys, "frozen", False):
        base = os.path.dirname(sys.executable)
    else:
        base = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if os.path.exists(os.path.join(base, "installed.txt")):
        dirs = [os.path.join(base, "调试", "日志")]
    else:
        dirs = [
            os.path.join(os.path.expanduser("~"), "Desktop", "小鸡辅助", "调试", "日志"),
            os.path.join(base, "调试", "日志"),
        ]
    for d in dirs:
        try:
            os.makedirs(d, exist_ok=True)
            _dir = d
            return d
        except Exception:
            continue
    _dir = dirs[-1]
    return _dir


def event(text):
    """追加一行事件到 app.log。"""
    try:
        with _lock:
            with open(os.path.join(log_dir(), "app.log"), "a", encoding="utf-8") as f:
                f.write("[%s] %s\n" % (stamp(), text))
    except Exception:
        pass


def crash(kind, text):
    """追加未捕获异常到 crash.log。"""
    try:
        with _lock:
            with open(os.path.join(log_dir(), "crash.log"), "a", encoding="utf-8") as f:
                f.write("\n[%s] %s\n%s\n" % (stamp(), kind, text))
    except Exception:
        pass


def _beat():
    """每 5 秒覆盖写一次心跳文件；进程被强杀时最后一行即死亡时间。"""
    path = os.path.join(log_dir(), "heartbeat.log")
    while True:
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write("[%s] alive pid=%s\n" % (stamp(), os.getpid()))
        except Exception:
            pass
        time.sleep(5)


def start_heartbeat():
    global _heartbeat_on
    if _heartbeat_on:
        return
    _heartbeat_on = True
    t = threading.Thread(target=_beat, name="applog-heartbeat", daemon=True)
    t.start()
