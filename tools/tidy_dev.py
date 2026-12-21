# -*- coding: utf-8 -*-
"""把开发/构建产物归档到 D:\\小鸡辅助\\_开发归档，运行时文件与源码根目录不动。

只移动，不删除；可重复运行（目标重名自动加时间戳）。
用法：.venv\\Scripts\\python.exe tools\\tidy_dev.py
"""
import os
import re
import shutil
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = os.path.dirname(ROOT)
ARCHIVE = os.path.join(BASE, "_开发归档")
REPO = os.path.join(BASE, "小鸡辅助-PC")
MANIFEST = os.path.join(ARCHIVE, "整理清单.txt")


def _current_version():
    """从 app/version.py 读取当前版本，避免整理脚本写死版本号。"""
    p = os.path.join(REPO, "app", "version.py")
    if os.path.isfile(p):
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            m = re.search(r'APP_VERSION\s*=\s*["\']([^"\']+)["\']', f.read())
        if m:
            return m.group(1)
    return ""

# 运行时与源码根目录：绝不移动
KEEP = {
    "小鸡辅助.exe", "_internal", "data", "installed.txt", "调试",
    "小鸡辅助-PC", "小鸡辅助-APK",
    "开发文档", "手机版文档", "手机版skill", "_参考运行数据",
    "_开发归档",
}

TOP_DIRS = {
    "构建产物": [
        "dist_1540", "dist_1541", "dist_1541b", "dist_1542",
        "installer_1540_out", "installer_1541_out", "installer_1542_out",
        "安装器", "baseline", "_build_new", "_build_obf",
        "小鸡辅助.exe_extracted", "_update", "_tpl_new", "_tpl_ca",
        "_star_shots",
    ],
    "旧版本": ["_backup"],
}
REPO_DIRS = [
    "build", "dist", "dist_1539", "dist_1539b", "dist_1539c", "dist_final",
    "installer/build", "installer/dist", "installer/payload",
]

_lines = []


def _target(group, name):
    d = os.path.join(ARCHIVE, group)
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, name)
    if os.path.exists(p):
        stem, ext = os.path.splitext(name)
        p = os.path.join(d, "%s_%s%s" % (stem, time.strftime("%m%d%H%M%S"), ext))
    return p


def _move(src, group, name=None):
    if not os.path.exists(src):
        return False
    dst = _target(group, name or os.path.basename(src.rstrip("\\/")))
    try:
        shutil.move(src, dst)
        _lines.append("%s  ->  %s" % (src, dst))
        return True
    except Exception as e:
        _lines.append("SKIP %s : %s" % (src, e))
        return False


def main():
    os.makedirs(ARCHIVE, exist_ok=True)
    moved = 0
    cur_ver = _current_version()

    # 顶层临时文件：下划线开头的日志/截图/脚本
    for name in sorted(os.listdir(BASE)):
        if name in KEEP or not name.startswith("_"):
            continue
        p = os.path.join(BASE, name)
        if not os.path.isfile(p):
            continue
        low = name.lower()
        if low.endswith((".log", ".txt")):
            group = "日志"
        elif low.endswith((".png", ".jpg", ".jpeg", ".bmp", ".gif")):
            group = "截图"
        elif low.endswith(".py"):
            group = "脚本"
        else:
            continue
        moved += bool(_move(p, group))

    # 顶层构建目录（显式名单 + 版本前缀规则，后续新版本无需再改脚本）
    for group, names in TOP_DIRS.items():
        for name in names:
            moved += bool(_move(os.path.join(BASE, name), group))
    for name in sorted(os.listdir(BASE)):
        if name in KEEP:
            continue
        p = os.path.join(BASE, name)
        if not os.path.isdir(p):
            continue
        if name.startswith(("dist_", "installer_", "_build_", "baseline_", "_update_")):
            moved += bool(_move(p, "构建产物", "auto_" + name))
        elif name.startswith("_obf_"):
            moved += bool(_move(p, "混淆缓存"))

    # 仓库里的旧构建产物（不动源码、res、tests、release/out/version.json）
    for rel in REPO_DIRS:
        moved += bool(_move(os.path.join(REPO, rel.replace("/", os.sep)),
                            "仓库旧产物", "repo_" + rel.replace("/", "_")))

    out = os.path.join(REPO, "release", "out")
    if os.path.isdir(out):
        for name in sorted(os.listdir(out)):
            if name == "version.json" or name == "cdn" or (cur_ver and cur_ver in name):
                continue
            p = os.path.join(out, name)
            moved += bool(_move(p, "仓库旧产物", "release_out_" + name))

    if moved == 0 and os.path.isfile(MANIFEST):
        print("无需整理，保留原清单：%s" % MANIFEST)
        return
    mode = "a" if os.path.isfile(MANIFEST) else "w"
    with open(MANIFEST, mode, encoding="utf-8") as f:
        f.write("\n整理时间：%s\n移动项目：%d\n" % (
            time.strftime("%Y-%m-%d %H:%M:%S"), moved))
        f.write("\n".join(_lines) + "\n")
    print("整理完成：移动 %d 项，清单：%s" % (moved, MANIFEST))


if __name__ == "__main__":
    main()
