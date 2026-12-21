# -*- coding: utf-8 -*-
"""把开发/构建产物收拢到 D:\\小鸡辅助\\_开发归档，运行时文件与源码根目录不动。

策略：只保留最新版本；旧版本/旧构建产物移入回收站（可恢复），不再长期堆在归档里。
可重复运行，可恢复（回收站），清单追加写入。
用法：.venv\\Scripts\\python.exe tools\\tidy_dev.py
"""
import ctypes
import os
import re
import shutil
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = os.path.dirname(ROOT)
ARCHIVE = os.path.join(BASE, "_开发归档")
REPO = os.path.join(BASE, "小鸡辅助-PC")
MANIFEST = os.path.join(ARCHIVE, "整理清单.txt")
VER_RE = re.compile(r"\d+\.\d+\.\d+")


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

# 归档中按「只留最新」收敛的分组；日志/截图/脚本按时间保留
LATEST_ONLY_GROUPS = ("构建产物", "旧版本", "混淆缓存", "仓库旧产物")
_lines = []
_cleaned = 0


DRY_RUN = "--dry-run" in __import__("sys").argv


def _recycle(path):
    """优先送 Windows 回收站（可恢复），失败时再直接删除。"""
    global _cleaned
    if not os.path.exists(path):
        return False
    if DRY_RUN:
        _lines.append("预演清理 %s" % path)
        _cleaned += 1
        return True
    try:
        if os.name == "nt":
            class SHFILEOPSTRUCTW(ctypes.Structure):
                _fields_ = [
                    ("hwnd", ctypes.c_void_p),
                    ("wFunc", ctypes.c_uint),
                    ("pFrom", ctypes.c_wchar_p),
                    ("pTo", ctypes.c_wchar_p),
                    ("fFlags", ctypes.c_ushort),
                    ("fAnyOperationsAborted", ctypes.c_int),
                    ("hNameMappings", ctypes.c_void_p),
                    ("lpszProgressTitle", ctypes.c_wchar_p),
                ]
            op = SHFILEOPSTRUCTW()
            op.wFunc = 3  # FO_DELETE
            op.pFrom = os.path.abspath(path) + "\0\0"
            op.fFlags = 0x0002 | 0x0010 | 0x0040  # UNDO | NOCONFIRM | SILENT
            rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
            if rc == 0 and not op.fAnyOperationsAborted:
                _lines.append("清理(回收站) %s" % path)
                _cleaned += 1
                return True
        if os.path.isdir(path):
            shutil.rmtree(path)
        else:
            os.remove(path)
        _lines.append("清理 %s" % path)
        _cleaned += 1
        return True
    except Exception as e:
        _lines.append("SKIP 清理 %s : %s" % (path, e))
        return False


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
    if DRY_RUN:
        _lines.append("预演移动 %s  ->  %s" % (src, group))
        return True
    dst = _target(group, name or os.path.basename(src.rstrip("\\/")))
    try:
        shutil.move(src, dst)
        _lines.append("%s  ->  %s" % (src, dst))
        return True
    except Exception as e:
        _lines.append("SKIP %s : %s" % (src, e))
        return False


def _family(name):
    """把同一类产物的不同版本/备份归到同一族，用于只留最新。"""
    s = name.lower()
    s = re.sub(r"_\d{8}\d{6}", "", s)
    s = re.sub(r"_(bak|old|prev|auto)(_.*)?$", "", s)
    s = VER_RE.sub("", s)
    s = re.sub(r"_\d{3,4}[a-z]?(?=_|$)", "", s)
    s = re.sub(r"_(final|latest|new|tmp|extracted)$", "", s)
    return s.strip("_-")


def _prune_group(group, cur_ver):
    """归档分组只留最新版本 / 每类产物最新一份；「旧版本」组整体不留。"""
    folder = os.path.join(ARCHIVE, group)
    if not os.path.isdir(folder):
        return
    items = [os.path.join(folder, n) for n in os.listdir(folder)]
    if group == "旧版本":
        for p in sorted(items):
            _recycle(p)
        return
    keep = set()
    for p in items:
        name = os.path.basename(p)
        vers = VER_RE.findall(name)
        if vers and cur_ver:
            if cur_ver in vers:
                keep.add(p)
            continue
        fam = _family(name)
        same = [q for q in items if _family(os.path.basename(q)) == fam
                and not (VER_RE.findall(os.path.basename(q)) and cur_ver)]
        canonical = [q for q in same if not any(tag in os.path.basename(q).lower()
                     for tag in ("_bak", "_old", "_prev", "auto_"))]
        keep.add(max(canonical or same, key=os.path.getmtime))
    for p in sorted(items):
        if p not in keep:
            _recycle(p)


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

    # release/out 里非当前版本的包：不再归档保留，直接清理
    out = os.path.join(REPO, "release", "out")
    if os.path.isdir(out):
        for name in sorted(os.listdir(out)):
            if name == "version.json" or name == "cdn" or (cur_ver and cur_ver in name):
                continue
            _recycle(os.path.join(out, name))

    # 归档内只留最新版本
    for group in LATEST_ONLY_GROUPS:
        _prune_group(group, cur_ver)

    if DRY_RUN:
        print("预演：移动 %d 项，将清理旧版本 %d 项（未实际改动）" % (moved, _cleaned))
        print("\n".join(_lines))
        return
    if moved == 0 and _cleaned == 0 and os.path.isfile(MANIFEST):
        print("无需整理，保留原清单：%s" % MANIFEST)
        return
    mode = "a" if os.path.isfile(MANIFEST) else "w"
    with open(MANIFEST, mode, encoding="utf-8") as f:
        f.write("\n整理时间：%s\n移动项目：%d，清理旧版本：%d\n" % (
            time.strftime("%Y-%m-%d %H:%M:%S"), moved, _cleaned))
        f.write("\n".join(_lines) + "\n")
    print("整理完成：移动 %d 项，清理旧版本 %d 项，清单：%s" % (moved, _cleaned, MANIFEST))


if __name__ == "__main__":
    main()
