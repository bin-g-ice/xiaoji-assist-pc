# -*- coding: utf-8 -*-
"""路径工具：源码运行 / PyInstaller 打包后都能找到 res 与 data。"""
import os
import sys

FROZEN = getattr(sys, "frozen", False)

if FROZEN:
    # exe 所在目录：data 放这里（用户可见、可备份）
    BASE_DIR = os.path.dirname(sys.executable)
    # PyInstaller --add-data 资源在 _MEIPASS 临时目录
    RES_DIR = os.path.join(getattr(sys, "_MEIPASS", BASE_DIR), "res")
else:
    BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    RES_DIR = os.path.join(BASE_DIR, "res")

DATA_DIR = os.path.join(BASE_DIR, "data")

# 安装器写入该文件后，所有数据都绑定到安装目录，不再散到桌面「小鸡辅助\\调试」。
INSTALL_MARKER = os.path.join(BASE_DIR, "installed.txt")
INSTALL_MODE = os.path.exists(INSTALL_MARKER)


def _debug_dir():
    """调试目录：安装模式绑定安装目录；便携模式仍用桌面「小鸡辅助\\调试」。"""
    if INSTALL_MODE:
        candidates = [os.path.join(BASE_DIR, "调试")]
    else:
        candidates = [
            os.path.join(os.path.expanduser("~"), "Desktop", "小鸡辅助", "调试"),
            os.path.join(BASE_DIR, "调试"),
        ]
    for p in candidates:
        try:
            os.makedirs(p, exist_ok=True)
            return p
        except Exception:
            continue
    return os.path.join(BASE_DIR, "调试")


DEBUG_DIR = _debug_dir()
LOG_DIR = os.path.join(DEBUG_DIR, "日志")
FAILS_DIR = os.path.join(DEBUG_DIR, "失败截图")
STEP_DIR = os.path.join(DEBUG_DIR, "每步截图")
try:
    os.makedirs(LOG_DIR, exist_ok=True)
    os.makedirs(FAILS_DIR, exist_ok=True)
    os.makedirs(STEP_DIR, exist_ok=True)
except Exception:
    pass


def _find_bundled_adb():
    """随程序一起分发的 adb（安装目录\\adb\\adb.exe），找不到返回 ""。

    用户要求 adb 属于「小鸡辅助」自己的内容，不再依赖 C:\\Android\\Sdk。
    """
    cands = [
        os.path.join(BASE_DIR, "adb", "adb.exe"),
        # 打包后 datas 会摊到 _internal/adb（RES_DIR 是 _internal/res）
        os.path.join(os.path.dirname(RES_DIR), "adb", "adb.exe"),
        os.path.join(RES_DIR, "adb", "adb.exe"),
    ]
    for p in cands:
        try:
            if os.path.isfile(p):
                return p
        except Exception:
            continue
    return ""


ADB_BUNDLED = _find_bundled_adb()
