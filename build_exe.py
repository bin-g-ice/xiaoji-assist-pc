# -*- coding: utf-8 -*-
"""PyInstaller 打包脚本：生成 dist/小鸡辅助PC版/ 便携目录。

用法：
    .venv\\Scripts\\python.exe build_exe.py
"""
import os

import PyInstaller.__main__

BASE = os.path.dirname(os.path.abspath(__file__))

if __name__ == "__main__":
    args = [
        os.path.join(BASE, "main.py"),
        "--name", "小鸡辅助",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--icon", os.path.join(BASE, "res", "app.ico"),
        "--add-data", os.path.join(BASE, "res") + os.pathsep + "res",
        "--collect-all", "rapidocr_onnxruntime",
        "--collect-all", "onnxruntime",
        "--hidden-import", "cv2",
        "--hidden-import", "PySide6.QtSvg",
    ]
    # 输出目录被正在运行的程序占用时，可用 XJ_DISTPATH 指定另一个目录
    distpath = os.environ.get("XJ_DISTPATH", "").strip()
    if distpath:
        args += ["--distpath", distpath]
    PyInstaller.__main__.run(args)
