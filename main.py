# -*- coding: utf-8 -*-
"""小鸡辅助 PC版 入口。"""
import atexit
import faulthandler
import os
import sys
import threading
import traceback
from datetime import datetime

from PySide6.QtWidgets import QApplication

from app.core.paths import LOG_DIR
from app.ui.main_window import APP_NAME, MainWindow, make_icon
from app.ui.theme import apply_theme


def _log_dir():
    """与 paths.py 一致的日志目录，但在 import PySide6 之前也能用。"""
    if getattr(sys, "frozen", False):
        base = os.path.dirname(sys.executable)
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    if os.path.exists(os.path.join(base, "installed.txt")):
        candidates = [os.path.join(base, "调试", "日志")]
    else:
        candidates = [
            os.path.join(os.path.expanduser("~"), "Desktop", "小鸡辅助", "调试", "日志"),
            os.path.join(base, "调试", "日志"),
        ]
    for p in candidates:
        try:
            os.makedirs(p, exist_ok=True)
            return p
        except Exception:
            continue
    return candidates[-1]


_LOG_DIR = _log_dir()
_FAULT_FILE = None


def _stamp():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _write_event(text):
    """记录启动/正常退出，用于区分「闪退」和「被正常关闭」。"""
    from app.core import applog
    applog.event(text)


def _write_crash(kind, text):
    """任何未捕获异常都落盘，避免打包后 stderr 不可见、表现为「闪退」。"""
    from app.core import applog
    applog.crash(kind, text)


try:
    _FAULT_FILE = open(os.path.join(_LOG_DIR, "faulthandler.log"), "a", encoding="utf-8")
    faulthandler.enable(file=_FAULT_FILE, all_threads=True)
    # 自测：确认 faulthandler 真的可用；若下次崩溃仍无堆栈，说明是被强杀。
    _FAULT_FILE.write("[%s] faulthandler enabled\n" % _stamp())
    _FAULT_FILE.flush()
except Exception:
    _FAULT_FILE = None


def _excepthook(tp, val, tb):
    _write_crash("主线程未捕获异常",
                 "".join(traceback.format_exception(tp, val, tb)))
    try:
        sys.__excepthook__(tp, val, tb)
    except Exception:
        pass


def _thread_hook(args):
    _write_crash("线程异常 [%s]" % getattr(args.thread, "name", "?"),
                 "".join(traceback.format_exception(
                     args.exc_type, args.exc_value, args.exc_traceback)))


sys.excepthook = _excepthook
threading.excepthook = _thread_hook


def main():
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    apply_theme(app)
    app.setWindowIcon(make_icon())
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    _write_event("启动 PID=%s frozen=%s" % (os.getpid(), getattr(sys, "frozen", False)))
    atexit.register(lambda: _write_event("正常退出 PID=%s" % os.getpid()))
    try:
        from app.core import applog
        applog.start_heartbeat()
        applog.event("心跳已启动（每5秒）")
    except Exception as e:
        _write_event("心跳启动失败: %s" % e)
    try:
        # 便于排查「adb 到底用哪个 / 资源在哪」这类问题（部署后看 app.log 就够）
        from app.core import paths as _p
        _write_event("路径 BASE=%s | RES=%s | 自带adb=%s"
                     % (_p.BASE_DIR, _p.RES_DIR, _p.ADB_BUNDLED or "无"))
    except Exception as e:
        _write_event("路径探测失败: %s" % e)
    main()
