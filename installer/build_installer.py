# -*- coding: utf-8 -*-
"""构建「小鸡辅助安装器.exe」。

用法：
    .venv\\Scripts\\python.exe installer\\build_installer.py

默认把 dist_1229\\小鸡辅助 作为 payload；可用 XJ_PAYLOAD 覆盖。
"""
import os
import shutil

import PyInstaller.__main__

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERE = os.path.join(ROOT, "installer")
PAYLOAD = os.path.join(HERE, "payload")
DEFAULT_SOURCE = os.path.join(ROOT, "dist_1229", "小鸡辅助")
ICON = os.path.join(HERE, "app.ico")
if not os.path.isfile(ICON):
    ICON = os.path.join(ROOT, "res", "app.ico")


def main():
    source = os.environ.get("XJ_PAYLOAD", "").strip() or DEFAULT_SOURCE
    if not os.path.isfile(os.path.join(source, "小鸡辅助.exe")):
        raise SystemExit("缺少源程序：" + os.path.join(source, "小鸡辅助.exe"))

    # 不用 rmtree：payload 文件多，删除会被安全钩子拦；直接覆盖同步即可。
    shutil.copytree(source, PAYLOAD, dirs_exist_ok=True)

    distpath = os.environ.get("XJ_INSTALLER_DISTPATH", "").strip() or os.path.join(HERE, "dist")
    args = [
        os.path.join(HERE, "installer_main.py"),
        "--name", "小鸡辅助安装器",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--uac-admin",          # 请求管理员权限：旧版若以管理员运行，普通权限 taskkill 杀不掉会卡死
        "--icon", ICON,
        "--distpath", distpath,
        "--workpath", os.path.join(HERE, "build"),
        "--specpath", HERE,
        "--add-data", PAYLOAD + os.pathsep + "payload",
        "--add-data", ICON + os.pathsep + ".",
        "--add-data", os.path.join(HERE, "assets") + os.pathsep + "assets",
    ]
    PyInstaller.__main__.run(args)


if __name__ == "__main__":
    main()
