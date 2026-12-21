# -*- coding: utf-8 -*-
"""PyInstaller 打包脚本：默认先做 PyArmor 混淆，再生成 dist/小鸡辅助PC版/ 便携目录。

用法：
    .venv\\Scripts\\python.exe build_exe.py

临时关闭混淆（排错用）：
    set XJ_NO_OBF=1
"""
import ast
import os
import shutil
import subprocess
import sys
import time

import PyInstaller.__main__

BASE = os.path.dirname(os.path.abspath(__file__))
PARENT = os.path.dirname(BASE)
# 允许用 XJ_OBF_ROOT 把混淆缓存放到独立目录，避免污染 D:\小鸡辅助 根目录
OBF_ROOT = os.path.abspath(os.environ.get("XJ_OBF_ROOT", "").strip()
                           or os.path.join(PARENT, "_obf_build"))
PYARMOR = os.path.join(BASE, ".venv", "Scripts", "pyarmor.exe")


def _retire_old_obf():
    """旧混淆树只移不删：既避免安全删除拦截，也留作排错回退。"""
    if not os.path.isdir(OBF_ROOT):
        return
    archive = os.path.join(PARENT, "_开发归档", "混淆缓存")
    os.makedirs(archive, exist_ok=True)
    stamp = time.strftime("%Y%m%d%H%M%S")
    dst = os.path.join(archive, "%s_%s" % (os.path.basename(OBF_ROOT), stamp))
    try:
        shutil.move(OBF_ROOT, dst)
        print("[build] 旧混淆目录已归档 → %s" % dst, flush=True)
    except Exception as e:
        # 跨盘或占用导致移动失败时，退回到改名，仍不执行批量删除
        fallback = OBF_ROOT + "_prev_" + stamp
        shutil.move(OBF_ROOT, fallback)
        print("[build] 旧混淆目录改名 → %s (%s)" % (fallback, e), flush=True)


def _run(cmd, cwd=BASE):
    print("[build] " + " ".join(cmd), flush=True)
    subprocess.check_call(cmd, cwd=cwd)


def _source_files():
    files = [os.path.join(BASE, "main.py")]
    app_dir = os.path.join(BASE, "app")
    for root, dirs, names in os.walk(app_dir):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for n in names:
            if n.endswith(".py"):
                files.append(os.path.join(root, n))
    return sorted(files)


def _hidden_imports(files):
    """混淆后 PyInstaller 静态分析看不到 import，全部从原源码 AST 里补出来。"""
    mods = set()
    for src in files:
        with open(src, "r", encoding="utf-8", errors="replace") as f:
            tree = ast.parse(f.read(), filename=src)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    mods.add(a.name.split(".")[0] if a.name.startswith("PySide6") else a.name)
            elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
                mods.add(node.module.split(".")[0] if node.module.startswith("PySide6") else node.module)
        if os.path.basename(src) == "main.py":
            continue
        rel = os.path.relpath(src, BASE)[:-3].replace(os.sep, ".")
        if rel.endswith(".__init__"):
            rel = rel[:-9]
        mods.add(rel)
    mods.discard("__main__")
    return sorted(mods)


def obfuscate_sources():
    """逐文件混淆：PyArmor 试用版不支持一次递归整个包，只能共享 runtime 逐个来。"""
    _retire_old_obf()
    os.makedirs(OBF_ROOT)

    # 只生成一次运行时，后续所有脚本共用，避免每个文件带一套 runtime。
    _run([PYARMOR, "gen", "runtime", "-O", OBF_ROOT])

    files = _source_files()

    for src in files:
        rel = os.path.relpath(src, BASE)
        out_dir = os.path.join(OBF_ROOT, os.path.dirname(rel))
        os.makedirs(out_dir, exist_ok=True)
        # 空的 __init__.py 混淆器会报 out of license，直接原样复制即可（无逻辑可藏）。
        if os.path.getsize(src) == 0:
            shutil.copyfile(src, os.path.join(out_dir, os.path.basename(src)))
            continue
        # 试用版可用最高档：整模块混淆 + 每个函数深度混淆。
        # --mix-str / --enable jit,bcc,rft / --restrict 均需 PyArmor 授权，这里不强求。
        # 试用版还会按脚本大小限制 obf-code=2，超限时自动回退到 1（仍是整模块混淆）。
        base = [PYARMOR, "gen", "--use-runtime", OBF_ROOT, "-O", out_dir,
                "--obf-module", "1"]
        obfuscated = False
        for level in ("2", "1", "0"):
            cmd = base + ["--obf-code", level, src]
            print("[build] " + " ".join(cmd), flush=True)
            p = subprocess.run(cmd, cwd=BASE, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True,
                               encoding="utf-8", errors="replace")
            if p.stdout:
                print(p.stdout.rstrip(), flush=True)
            if p.returncode == 0:
                obfuscated = True
                break
            if "out of license" in (p.stdout or ""):
                continue
            raise RuntimeError("PyArmor 混淆失败：%s" % src)
        if not obfuscated:
            # 试用版对超大脚本直接拒绝；只能原样带上，保证程序还能跑。
            print("[build] 试用版无法混淆（脚本过大），原样复制：%s" % rel, flush=True)
            shutil.copyfile(src, os.path.join(out_dir, os.path.basename(src)))
    return OBF_ROOT


if __name__ == "__main__":
    no_obf = os.environ.get("XJ_NO_OBF", "").strip() == "1"
    src_root = BASE if no_obf else obfuscate_sources()

    main_py = os.path.join(src_root, "main.py")
    args = [
        main_py,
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
    if not no_obf:
        # 让 PyInstaller 只从混淆树里找 app/main，并把 PyArmor runtime.pyd 一起打进去。
        args += [
            "--paths", src_root,
            "--hidden-import", "pyarmor_runtime_000000",
            "--add-binary",
            os.path.join(src_root, "pyarmor_runtime_000000", "pyarmor_runtime.pyd")
            + os.pathsep + "pyarmor_runtime_000000",
        ]
        for mod in _hidden_imports(_source_files()):
            args += ["--hidden-import", mod]

    # 输出目录被正在运行的程序占用时，可用 XJ_DISTPATH 指定另一个目录
    distpath = os.environ.get("XJ_DISTPATH", "").strip()
    if distpath:
        args += ["--distpath", distpath]
    PyInstaller.__main__.run(args)

    # 打包完成后再算哈希：exe 里的代码已定稿，写进 _internal/res 不影响 exe 本身。
    out_dir = os.path.join(distpath or os.path.join(BASE, "dist"), "小鸡辅助")
    from app.core import guard
    integrity = guard.write_integrity(out_dir)
    print("[build] integrity manifest → %s" % integrity, flush=True)
