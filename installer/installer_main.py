# -*- coding: utf-8 -*-
"""小鸡辅助 安装器。

PyInstaller onefile 打包后，程序体内嵌 payload（完整便携版目录）。
安装时选择目录，复制程序本体，并把 data / 调试 绑定到该目录。
"""
import argparse
import ctypes
import os
import shutil
import sys
import threading
import time
import tkinter as tk
from ctypes import wintypes
from datetime import datetime
from tkinter import filedialog

APP_TITLE = "小鸡辅助 安装器"
EXE_NAME = "小鸡辅助.exe"
LNK_NAME = "小鸡辅助.lnk"
OLD_ROOT = os.path.join(os.path.expanduser("~"), "Desktop", "小鸡辅助")
HRESULT = ctypes.c_long
CLSCTX_INPROC_SERVER = 1

# ---------------------------------------------------------------- 界面配色（饼干人风）
BG = "#FFFFFF"
TEXT = "#2B2118"
SUB = "#7C6A56"
LINE = "#EADFCF"
BRAND_A = "#F0913F"      # 主色：烤饼干橙
BRAND_B = "#E2703A"
HEAD_A = "#FFF1DA"       # 头部渐变左
HEAD_B = "#FFD49A"       # 头部渐变右
HEAD_TITLE = "#5C3C1C"
HEAD_SUB = "#8B6A45"
HEAD_STAMP = "#AC8B62"


def _payload_dir():
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
        return os.path.join(base, "payload")
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "payload")


def _build_stamp():
    """payload 主程序的构建时间，显示在标题栏右上角。"""
    try:
        p = os.path.join(_payload_dir(), EXE_NAME)
        return datetime.fromtimestamp(os.path.getmtime(p)).strftime("%m-%d %H:%M")
    except Exception:
        return ""


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


def _guid(text):
    s = text.strip().strip("{}")
    parts = s.split("-")
    raw = bytes.fromhex(parts[3] + parts[4])
    arr = (ctypes.c_ubyte * 8)(*raw)
    return _GUID(int(parts[0], 16), int(parts[1], 16), int(parts[2], 16), arr)


def _vtable(ptr):
    return ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents


def _hr(value):
    if isinstance(value, int) and value < 0:
        raise ctypes.WinError(value)
    return value


def create_shortcut(lnk_path, target, workdir, icon=None, description=None):
    """用纯 ctypes 调 IShellLinkW + IPersistFile 创建真正的 Windows .lnk。"""
    clsid_shell_link = _guid("00021401-0000-0000-C000-000000000046")
    iid_shell_link_w = _guid("000214F9-0000-0000-C000-000000000046")
    iid_persist_file = _guid("0000010B-0000-0000-C000-000000000046")

    ctypes.oledll.ole32.CoInitialize(None)
    shell = ctypes.c_void_p()
    ctypes.oledll.ole32.CoCreateInstance(
        ctypes.byref(clsid_shell_link), None, CLSCTX_INPROC_SERVER,
        ctypes.byref(iid_shell_link_w), ctypes.byref(shell))

    vt = _vtable(shell)

    def call(index, argtypes, *args):
        proto = ctypes.WINFUNCTYPE(HRESULT, ctypes.c_void_p, *argtypes)
        return _hr(proto(vt[index])(shell, *args))

    call(20, (ctypes.c_wchar_p,), target)              # IShellLinkW::SetPath
    call(9, (ctypes.c_wchar_p,), workdir)              # SetWorkingDirectory
    call(7, (ctypes.c_wchar_p,), description or APP_TITLE)  # SetDescription
    call(17, (ctypes.c_wchar_p, ctypes.c_int), icon or target, 0)  # SetIconLocation

    persist = ctypes.c_void_p()
    qi_proto = ctypes.WINFUNCTYPE(
        HRESULT, ctypes.c_void_p, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p))
    _hr(qi_proto(vt[0])(shell, ctypes.byref(iid_persist_file), ctypes.byref(persist)))

    pvt = _vtable(persist)
    save_proto = ctypes.WINFUNCTYPE(HRESULT, ctypes.c_void_p, ctypes.c_wchar_p, wintypes.BOOL)
    _hr(save_proto(pvt[6])(persist, lnk_path, True))   # IPersistFile::Save

    return lnk_path


# ---------------------------------------------------------------- 复制 / 安装
def _normalize_target(target):
    target = os.path.abspath(os.path.expanduser(target))
    if os.path.basename(os.path.normpath(target)) != "小鸡辅助":
        target = os.path.join(target, "小鸡辅助")
    return os.path.abspath(target)


def _tree_size(src):
    total = 0
    for root_dir, _dirs, files in os.walk(src):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root_dir, f))
            except Exception:
                pass
    return total


def _copy_tree(src, dst, progress=None, total=0):
    os.makedirs(dst, exist_ok=True)
    done = 0
    for root_dir, _dirs, files in os.walk(src):
        rel = os.path.relpath(root_dir, src)
        target = dst if rel == "." else os.path.join(dst, rel)
        os.makedirs(target, exist_ok=True)
        for f in files:
            s = os.path.join(root_dir, f)
            d = os.path.join(target, f)
            shutil.copy2(s, d)
            try:
                done += os.path.getsize(s)
            except Exception:
                pass
            if progress:
                progress(done, total)


def _desktop():
    return os.path.join(os.path.expanduser("~"), "Desktop")


# ---------------------------------------------------------------- 已安装检测
REG_KEY = r"Software\小鸡辅助"


def _read_reg_install():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_KEY) as k:
            p, _ = winreg.QueryValueEx(k, "InstallPath")
            return str(p or "")
    except Exception:
        return ""


def _write_reg_install(target):
    try:
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, REG_KEY) as k:
            winreg.SetValueEx(k, "InstallPath", 0, winreg.REG_SZ, target)
            winreg.SetValueEx(k, "Build", 0, winreg.REG_SZ, _build_stamp())
    except Exception:
        pass


def _scan_installed():
    """已安装目录：注册表优先，其次各盘根目录的 小鸡辅助\\小鸡辅助.exe。"""
    hits = []
    p = _read_reg_install()
    if p and os.path.isfile(os.path.join(p, EXE_NAME)):
        hits.append(os.path.abspath(p))
    for letter in "CDEFGH":
        cand = os.path.join(letter + ":\\", "小鸡辅助")
        if os.path.isfile(os.path.join(cand, EXE_NAME)):
            cand = os.path.abspath(cand)
            if cand not in hits:
                hits.append(cand)
    return hits


def _proc_alive():
    """旧版本是否还在运行（tasklist 查镜像名，不依赖 psutil）。"""
    import subprocess
    try:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq " + EXE_NAME],
                             capture_output=True, text=True,
                             creationflags=0x08000000, timeout=8)
        return EXE_NAME.lower() in (out.stdout or "").lower()
    except Exception:
        return False


def _stop_running():
    """覆盖更新前结束正在运行的旧版本。

    旧版若以管理员权限运行，普通权限的 taskkill 会静默失败；此时必须明确报错
    让用户手动关，绝不能继续复制被占用的 exe（否则界面一直卡在进度条）。
    """
    import subprocess
    import time
    if not _proc_alive():
        return
    # 1) 常规强杀
    try:
        subprocess.run(["taskkill", "/F", "/IM", EXE_NAME], capture_output=True,
                       creationflags=0x08000000, timeout=12)
    except Exception:
        pass
    for _ in range(20):                      # 最多等 10 秒
        if not _proc_alive():
            return
        time.sleep(0.5)
    # 2) 兜底：wmic / PowerShell（权限够时有效）
    for cmd in (
        ["wmic", "process", "where", "name='%s'" % EXE_NAME, "delete"],
        ["powershell", "-NoProfile", "-Command",
         "Stop-Process -Name '%s' -Force -ErrorAction SilentlyContinue"
         % EXE_NAME[:-4]],
    ):
        try:
            subprocess.run(cmd, capture_output=True,
                           creationflags=0x08000000, timeout=12)
        except Exception:
            pass
        for _ in range(8):
            if not _proc_alive():
                return
            time.sleep(0.5)
    raise RuntimeError(
        "无法自动关闭正在运行的旧版本「%s」（可能是它以管理员身份运行）。"
        "请先在任务管理器里手动结束该进程，再点「覆盖更新」。" % EXE_NAME)


# 覆盖更新用的延迟替换脚本：安装器先把新版复制到 staging，本脚本在后台关掉
# 旧进程再用 robocopy 覆盖，避免「边运行边覆盖 exe/DLL」导致界面卡死。
_DEFER_BAT = r"""@echo off
setlocal enabledelayedexpansion
set "DST=%~1"
set "STG=%~2"
set "EXE=%~3"

rem 反复强杀旧进程（不依赖中文名匹配，taskkill 失败也无妨）；最多约 10 秒
for /L %%i in (1,1,10) do (
  taskkill /F /IM "%EXE%" >nul 2>&1
  timeout /t 1 /nobreak >nul
)

rem robocopy 只覆盖，不删 target 里的 data/日志；/R /W 自动重试被占用文件
robocopy "%STG%" "%DST%" /E /R:10 /W:3 /NFL /NDL /NJH /NJS /NP >>"%DST%\_install_log.txt" 2>&1
set "RC=%ERRORLEVEL%"
echo [%DATE% %TIME%] robocopy rc=%RC% >>"%DST%\_install_log.txt"
for %%d in ("%STG%") do rd /S /Q "%%~fd" >nul 2>&1
if %RC% GEQ 8 goto fail
start "" "%DST%\%EXE%"
(goto) 2>nul & del "%~f0"
exit /b 0

:fail
(goto) 2>nul & del "%~f0"
exit /b 1
"""


def _launch_defer_bat(target, staging):
    """后台启动延迟替换 bat（脱离父进程，装完安装器自己关掉也不受影响）。"""
    import subprocess
    bat = os.path.join(target, "_apply_install.bat")
    with open(bat, "w", encoding="gbk") as f:
        f.write(_DEFER_BAT)
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | \
        getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(["cmd", "/c", bat, target, staging, EXE_NAME],
                     creationflags=flags, close_fds=True,
                     stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL)


def _finalize(target, migrate, shortcut):
    """安装收尾：标记/注册表/旧数据迁移/快捷方式。都不碰 exe/DLL，不会被占用卡住。"""
    marker = os.path.join(target, "installed.txt")
    with open(marker, "w", encoding="utf-8") as f:
        f.write("installed=1\n")
        f.write("time=%s\n" % datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        f.write("data_scope=install_dir\n")
        f.write("debug_scope=install_dir/调试\n")
    _write_reg_install(target)
    if migrate:
        migrations = [
            (os.path.join(OLD_ROOT, "小鸡辅助PC版", "data"), os.path.join(target, "data")),
            (os.path.join(OLD_ROOT, "调试"), os.path.join(target, "调试")),
        ]
        for old, new in migrations:
            if os.path.isdir(old) and not os.path.exists(new):
                shutil.copytree(old, new)
    lnk = ""
    if shortcut:
        lnk = os.path.join(_desktop(), LNK_NAME)
        create_shortcut(
            lnk,
            os.path.join(target, EXE_NAME),
            target,
            icon=os.path.join(target, EXE_NAME),
            description="小鸡辅助",
        )
    return lnk


def install(target, migrate=True, shortcut=True, result_file=None, progress=None):
    src = _payload_dir()
    exe = os.path.join(src, EXE_NAME)
    if not os.path.exists(exe):
        raise RuntimeError("安装包缺少 payload/" + EXE_NAME)

    target = _normalize_target(target)
    if os.path.exists(target) and not os.path.isdir(target):
        raise RuntimeError("安装位置不是文件夹：" + target)
    upgrading = os.path.isfile(os.path.join(target, EXE_NAME))

    if upgrading:
        # 覆盖更新：先复制到全新 staging 目录（写新文件不会被占用卡住），
        # UI 立即完成，真正的进程关闭 + 覆盖交给后台 bat。
        import time as _t
        staging = os.path.join(target, "_install_stage")
        if os.path.isdir(staging):
            shutil.rmtree(staging, ignore_errors=True)
        os.makedirs(staging, exist_ok=True)
        _copy_tree(src, staging, progress, _tree_size(src))
        _finalize(target, migrate, shortcut)
        _launch_defer_bat(target, staging)
        msg = ("新版已准备完成，正在后台替换并自动重启。\n"
               "安装位置：%s\n若程序未自动重启，请手动双击打开。" % target)
        if result_file:
            try:
                with open(result_file, "w", encoding="utf-8") as f:
                    f.write(msg + "\n")
            except Exception:
                pass
        return msg

    # 全新安装：目标无旧 exe，直接复制不会卡
    os.makedirs(target, exist_ok=True)
    _copy_tree(src, target, progress, _tree_size(src))
    lnk = _finalize(target, migrate, shortcut)

    msg = "已安装到：%s\n桌面快捷方式：%s" % (target, lnk or "未创建")
    if result_file:
        try:
            with open(result_file, "w", encoding="utf-8") as f:
                f.write(msg + "\n")
        except Exception:
            pass
    return msg


# ---------------------------------------------------------------- 自绘控件
def _lerp(c1, c2, t):
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _rrect_pts(x1, y1, x2, y2, r):
    return [
        x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
        x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
        x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
    ]


def _rrect(canvas, x1, y1, x2, y2, r, fill=None, outline=None, width=1):
    """圆角矩形。

    tkinter 没有原生圆角，用平滑多边形填充；描边不能直接给 outline
    （平滑会把长边拉弯出现缺口），改成「外层描边色块 + 内层填充色块」。
    """
    if outline:
        canvas.create_polygon(_rrect_pts(x1, y1, x2, y2, r), smooth=True,
                              fill=outline, outline="")
        canvas.create_polygon(_rrect_pts(x1 + width, y1 + width,
                                         x2 - width, y2 - width,
                                         max(1, r - width)), smooth=True,
                              fill=fill or BG, outline="")
    elif fill:
        canvas.create_polygon(_rrect_pts(x1, y1, x2, y2, r), smooth=True,
                              fill=fill, outline="")


class _RoundBtn(tk.Canvas):
    def __init__(self, parent, text, w, h, radius, cmd, kind="primary", fsize=13):
        super().__init__(parent, width=w, height=h, bg=BG,
                         highlightthickness=0, bd=0, cursor="hand2")
        self._cw, self._ch, self._r = w, h, radius
        self._text, self._cmd, self._kind = text, cmd, kind
        self._fs = fsize
        self._enabled = True
        self._hover = False
        self._draw()
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<Button-1>", self._click)

    def _colors(self):
        if not self._enabled:
            return "#D9CBB8", "#FFFFFF"
        if self._kind == "primary":
            return ("#F5A45B" if self._hover else BRAND_A), "#FFFFFF"
        return ("#FBE7CF" if self._hover else "#FDF3E6"), "#C07A3C"

    def _draw(self):
        self.delete("all")
        fill, fg = self._colors()
        _rrect(self, 0, 0, self._cw, self._ch, self._r, fill=fill)
        self.create_text(self._cw // 2, self._ch // 2, text=self._text, fill=fg,
                         font=("Microsoft YaHei UI", -self._fs, "bold"))

    def _set_hover(self, v):
        if self._hover == v:
            return
        self._hover = v
        self._draw()

    def _click(self, _e):
        if self._enabled and self._cmd:
            self._cmd()

    def set_enabled(self, v):
        self._enabled = bool(v)
        try:
            self.configure(cursor="hand2" if v else "arrow")
        except Exception:
            pass
        self._draw()

    def set_text(self, t):
        self._text = t
        self._draw()


class _Check(tk.Canvas):
    """自绘勾选框（原生 ttk 勾选框在高 DPI 下很丑）。"""

    def __init__(self, parent, text, var, box=20, fsize=12):
        super().__init__(parent, width=box + 12 + 280, height=box + 6,
                         bg=BG, highlightthickness=0, bd=0, cursor="hand2")
        self._box = box
        self._text = text
        self._fs = fsize
        self._var = var
        self._enabled = True
        self._draw()
        self.bind("<Button-1>", self._toggle)
        try:
            self._var.trace_add("write", lambda *a: self._draw())
        except Exception:
            pass

    def _draw(self):
        self.delete("all")
        b = self._box
        y0 = 2
        if self._var.get():
            _rrect(self, 0, y0, b, y0 + b, b * 0.3, fill=BRAND_A, outline=BRAND_A)
            self.create_line(b * 0.25, y0 + b * 0.52, b * 0.44, y0 + b * 0.71,
                             b * 0.75, y0 + b * 0.30, fill="#FFFFFF",
                             width=max(2, int(b * 0.12)),
                             capstyle="round", joinstyle="round")
        else:
            _rrect(self, 1, y0 + 1, b - 1, y0 + b - 1, b * 0.3,
                   fill="#FFFFFF", outline="#D9CBB8")
        self.create_text(b + 10, y0 + b / 2.0, text=self._text, anchor="w",
                         fill=TEXT if self._enabled else "#B3A492",
                         font=("Microsoft YaHei UI", -self._fs))

    def _toggle(self, _e):
        if not self._enabled:
            return
        self._var.set(not self._var.get())

    def set_enabled(self, v):
        self._enabled = bool(v)
        try:
            self.configure(cursor="hand2" if v else "arrow")
        except Exception:
            pass
        self._draw()


def _draw_cookie(c, cx, cy, r, base="#D89A55", inner="#E8B77C", chip="#5B3A1E"):
    """画一块巧克力豆饼干（纯 Canvas 图元，DPI 变化不会糊）。"""
    c.create_oval(cx - r, cy - r, cx + r, cy + r, fill=base, outline="")
    c.create_oval(cx - r * 0.86, cy - r * 0.86, cx + r * 0.86, cy + r * 0.86,
                  fill=inner, outline="")
    for dx, dy, s in ((-0.36, -0.28, 0.17), (0.30, -0.34, 0.14), (0.02, 0.08, 0.20),
                      (-0.32, 0.30, 0.13), (0.36, 0.26, 0.15)):
        x, y, rr = cx + dx * r, cy + dy * r, s * r
        c.create_oval(x - rr, y - rr, x + rr, y + rr, fill=chip, outline="")


def _draw_sprinkle(c, x, y, size, color, dx, dy):
    """彩色糖针。"""
    c.create_line(x, y, x + dx * size, y + dy * size, fill=color,
                  width=max(2, int(size * 0.42)), capstyle="round")


def _asset_dir():
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, "assets")


def _compose_header(w, h):
    """用官方素材（Logo + 饼干人立绘）合成头部图，返回临时 PNG 路径。

    合成失败返回空串，调用方退化成纯渐变 + 手绘饼干。
    """
    try:
        from PIL import Image
        import tempfile
    except Exception:
        return ""
    d = _asset_dir()
    try:
        logo = Image.open(os.path.join(d, "logo-cn.png")).convert("RGBA")
        gold = Image.open(os.path.join(d, "golden-cheese-cookie.png")).convert("RGBA")
        holly = Image.open(os.path.join(d, "hollyberry-cookie.png")).convert("RGBA")
    except Exception:
        return ""

    c1, c2 = (255, 241, 218), (255, 212, 154)
    im = Image.new("RGB", (w, h))
    px = im.load()
    for x in range(w):
        t = x / max(1, w - 1)
        c = tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))
        for y in range(h):
            px[x, y] = c
    im = im.convert("RGBA")

    def put(img, height, right, bottom):
        ww = max(1, int(img.width * height / img.height))
        im.alpha_composite(img.resize((ww, height), Image.LANCZOS),
                           (w - right - ww, h - bottom - height))

    put(gold, int(h * 0.843), -int(w * 0.006), int(h * 0.014))
    put(holly, int(h * 0.614), int(w * 0.155), 0)
    lw = int(w * 0.161)
    lh = max(1, int(logo.height * lw / logo.width))
    im.alpha_composite(logo.resize((lw, lh), Image.LANCZOS),
                       (w - lw - int(w * 0.019), int(h * 0.043)))

    try:
        p = os.path.join(tempfile.gettempdir(), "xj_setup_header.png")
        im.save(p)
        return p
    except Exception:
        return ""


def _dpi_scale():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass
    dpi = 96
    try:
        dpi = ctypes.windll.user32.GetDpiForSystem() or 96
    except Exception:
        try:
            hdc = ctypes.windll.user32.GetDC(0)
            dpi = ctypes.windll.gdi32.GetDeviceCaps(hdc, 88) or 96
            ctypes.windll.user32.ReleaseDC(0, hdc)
        except Exception:
            dpi = 96
    return max(1.0, min(2.0, dpi / 96.0))


# ---------------------------------------------------------------- 界面
def _run_gui():
    scale = _dpi_scale()

    def S(v):
        return int(round(v * scale))

    root = tk.Tk()
    root.title(APP_TITLE)
    root.configure(bg=BG)
    root.resizable(False, False)
    try:
        root.tk.call("tk", "scaling", 1.0)
    except Exception:
        pass

    W, H = S(620), S(440)
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    root.geometry("%dx%d+%d+%d" % (W, H, max(0, (sw - W) // 2), max(0, (sh - H) // 2)))
    try:
        base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
        ico = os.path.join(base, "app.ico")
        if os.path.isfile(ico):
            root.iconbitmap(ico)
    except Exception:
        pass

    # ---------------- 顶部渐变头（官方素材合成） ----------------
    head_h = S(140)
    hd = tk.Canvas(root, width=W, height=head_h, bg=HEAD_A, highlightthickness=0, bd=0)
    hd.place(x=0, y=0)
    hdr_img = None
    hdr_path = _compose_header(W, head_h)
    if hdr_path:
        try:
            hdr_img = tk.PhotoImage(file=hdr_path)
            hd.create_image(0, 0, anchor="nw", image=hdr_img)
        except Exception:
            hdr_img = None
    if hdr_img is None:
        for i in range(W):
            hd.create_line(i, 0, i, head_h, fill=_lerp(HEAD_A, HEAD_B, i / max(1, W - 1)))
        _draw_cookie(hd, W - S(52), S(56), S(46))
        _draw_cookie(hd, W - S(130), S(112), S(22))
        _draw_sprinkle(hd, W - S(188), S(72), S(16), "#F2798D", 0.9, -0.5)
    hd.create_text(S(34), S(52), text="小鸡辅助", anchor="w", fill=HEAD_TITLE,
                   font=("Microsoft YaHei UI", -S(30), "bold"))
    hd.create_text(S(36), S(92), text="安装程序 · 饼干人王国专用", anchor="w",
                   fill=HEAD_SUB, font=("Microsoft YaHei UI", -S(12)))
    stamp = _build_stamp()
    if stamp:
        hd.create_text(S(36), S(114), text="构建 " + stamp, anchor="w",
                       fill=HEAD_STAMP, font=("Microsoft YaHei UI", -S(10)))

    body = tk.Frame(root, bg=BG)
    body.place(x=0, y=head_h, width=W, height=H - head_h)

    # ---------------- 安装位置 ----------------
    tk.Label(body, text="安装位置", bg=BG, fg=TEXT,
             font=("Microsoft YaHei UI", -S(13), "bold")).place(x=S(36), y=S(20))

    installed = _scan_installed()
    path_var = tk.StringVar(value=installed[0] if installed else os.path.expanduser("~"))
    field = tk.Canvas(body, width=S(440), height=S(42), bg=BG,
                      highlightthickness=0, bd=0)
    field.place(x=S(36), y=S(46))

    def draw_field(color):
        field.delete("all")
        _rrect(field, 0, 0, S(440), S(42), S(10), fill="#FFFFFF",
               outline=color, width=1)

    draw_field(LINE)
    entry = tk.Entry(field, textvariable=path_var, bd=0, relief="flat",
                     bg="#FFFFFF", fg=TEXT, insertbackground=BRAND_A,
                     highlightthickness=0, font=("Microsoft YaHei UI", -S(12)))
    entry.place(x=S(14), y=S(11), width=S(410), height=S(20))
    entry.bind("<FocusIn>", lambda e: draw_field(BRAND_A))
    entry.bind("<FocusOut>", lambda e: draw_field(LINE))

    def browse():
        p = filedialog.askdirectory(initialdir=path_var.get() or os.path.expanduser("~"))
        if p:
            path_var.set(p)

    btn_browse = _RoundBtn(body, "浏览…", S(96), S(42), S(10), browse,
                           kind="ghost", fsize=S(12))
    btn_browse.place(x=S(488), y=S(46))

    hint = tk.Label(body, text="", bg=BG, fg="#C9803A",
                    font=("Microsoft YaHei UI", -S(10)))
    hint.place(x=S(36), y=S(94))

    # ---------------- 选项（只留快捷方式） ----------------
    shortcut_var = tk.BooleanVar(value=True)
    chk = _Check(body, "创建桌面快捷方式", shortcut_var, box=S(20), fsize=S(12))
    chk.place(x=S(36), y=S(120))

    # ---------------- 进度条 + 状态 ----------------
    prog = tk.Canvas(body, width=S(548), height=S(4), bg=BG,
                     highlightthickness=0, bd=0)
    prog.create_rectangle(0, 0, S(548), S(4), fill="#F2E7D8", outline="")
    seg = prog.create_rectangle(0, 0, S(120), S(4), fill=BRAND_A, outline="")

    status = tk.Label(body, text="", bg=BG, fg=SUB, font=("Microsoft YaHei UI", -S(11)))
    status.place(relx=0.5, y=S(228), anchor="n")

    def set_status(msg, err=False):
        status.configure(text=msg, fg="#DC2626" if err else SUB)

    tk.Label(body, text="安装后 data、日志、失败截图、每步截图都放在安装目录内。",
             bg=BG, fg="#A99A88", font=("Microsoft YaHei UI", -S(10))).place(
        x=S(36), y=S(262))

    # ---------------- 安装流程 ----------------
    prog_state = {"done": 0, "total": 0, "run": False, "job": None, "x": 0, "d": 1}

    def _progress(done, total):
        prog_state["done"] = done
        prog_state["total"] = total

    def _poll():
        if not prog_state["run"]:
            return
        total = prog_state["total"]
        if total > 0:
            pct = min(1.0, float(prog_state["done"]) / total)
            prog.coords(seg, 0, 0, int(S(548) * pct), S(4))
            set_status("正在安装… %d%%" % int(pct * 100))
        else:
            track, segw = S(548), S(120)
            x = prog_state["x"] + prog_state["d"] * S(10)
            if x <= 0:
                x, prog_state["d"] = 0, 1
            elif x >= track - segw:
                x, prog_state["d"] = track - segw, -1
            prog_state["x"] = x
            prog.coords(seg, x, 0, x + segw, S(4))
        prog_state["job"] = root.after(110, _poll)

    def start_progress():
        prog.place(x=S(36), y=S(214))
        prog_state.update(done=0, total=0, run=True, x=0, d=1)
        _poll()

    def stop_progress():
        prog_state["run"] = False
        if prog_state["job"]:
            try:
                root.after_cancel(prog_state["job"])
            except Exception:
                pass
            prog_state["job"] = None
        prog.place_forget()

    def show_success(target, linked, upgraded=False):
        for w in list(body.winfo_children()):
            w.destroy()
        cv = tk.Canvas(body, width=W, height=S(76), bg=BG,
                       highlightthickness=0, bd=0)
        cv.place(x=0, y=S(26))
        cx = W // 2
        cv.create_oval(cx - S(35), 0, cx + S(35), S(70), fill="#E9F9EF", outline="")
        cv.create_line(cx - S(15), S(35), cx - S(5), S(45), cx + S(16), S(23),
                       fill="#22C55E", width=S(4), capstyle="round", joinstyle="round")
        tk.Label(body, text="更新完成" if upgraded else "安装完成", bg=BG, fg=TEXT,
                 font=("Microsoft YaHei UI", -S(20), "bold")).place(relx=0.5, y=S(112),
                                                                    anchor="n")
        tk.Label(body, text=target, bg=BG, fg=SUB, wraplength=S(520),
                 font=("Microsoft YaHei UI", -S(11))).place(relx=0.5, y=S(146), anchor="n")
        tk.Label(body, text="桌面快捷方式：%s" % ("已创建" if linked else "未创建"),
                 bg=BG, fg="#A99A88",
                 font=("Microsoft YaHei UI", -S(10))).place(relx=0.5, y=S(172), anchor="n")
        _RoundBtn(body, "打开安装目录", S(268), S(44), S(10),
                  lambda: os.startfile(target), kind="ghost", fsize=S(12)).place(
            x=S(36), y=S(206))
        _RoundBtn(body, "完成", S(268), S(44), S(10), root.destroy,
                  kind="primary", fsize=S(12)).place(x=S(316), y=S(206))

    def do_install():
        p = path_var.get().strip()
        if not p:
            set_status("请先选择安装位置", err=True)
            return
        try:
            target = _normalize_target(p)
        except Exception as e:
            set_status("安装位置无效：%s" % e, err=True)
            return
        upgrade = os.path.isfile(os.path.join(target, EXE_NAME))
        btn_install.set_enabled(False)
        btn_install.set_text("正在更新…" if upgrade else "正在安装…")
        btn_browse.set_enabled(False)
        chk.set_enabled(False)
        entry.configure(state="disabled")
        set_status("正在关闭旧版本…" if upgrade else "正在准备…")
        start_progress()

        def worker():
            try:
                install(target, True, shortcut_var.get(), progress=_progress)
                root.after(0, lambda: done())
            except Exception as e:
                root.after(0, lambda: failed(e))

        def done():
            stop_progress()
            show_success(target, shortcut_var.get(), upgrade)

        def failed(e):
            stop_progress()
            btn_install.set_enabled(True)
            btn_install.set_text("覆盖更新" if upgrade else "开始安装")
            btn_browse.set_enabled(True)
            chk.set_enabled(True)
            entry.configure(state="normal")
            set_status("安装失败：%s" % e, err=True)

        threading.Thread(target=worker, daemon=True).start()

    btn_install = _RoundBtn(body, "开始安装", S(548), S(48), S(12), do_install,
                            kind="primary", fsize=S(14))
    btn_install.place(x=S(36), y=S(158))

    def refresh_state(*_):
        """路径一变就判断是不是已安装目录：是就把按钮改成「覆盖更新」。"""
        try:
            p = path_var.get().strip()
            target = _normalize_target(p) if p else ""
            up = bool(target) and os.path.isfile(os.path.join(target, EXE_NAME))
        except Exception:
            up = False
        if up:
            hint.configure(text="已检测到该目录安装过 → 覆盖更新，data 与日志保留")
            btn_install.set_text("覆盖更新")
        elif installed:
            hint.configure(text="已安装于 %s，本次可选择覆盖更新" % installed[0])
            btn_install.set_text("开始安装")
        else:
            hint.configure(text="")
            btn_install.set_text("开始安装")

    try:
        path_var.trace_add("write", refresh_state)
    except Exception:
        pass
    refresh_state()

    root.mainloop()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", dest="target", help="非交互安装到指定目录")
    ap.add_argument("--yes", action="store_true", help="配合 --dir 使用")
    ap.add_argument("--no-migrate", action="store_true")
    ap.add_argument("--no-shortcut", action="store_true")
    ap.add_argument("--result-file", help="把安装结果写入文件")
    args = ap.parse_args()

    if args.target:
        try:
            msg = install(args.target, not args.no_migrate, not args.no_shortcut,
                          args.result_file)
            if sys.stdout:
                try:
                    sys.stdout.write(msg + "\n")
                except Exception:
                    pass
        except Exception as e:
            if args.result_file:
                try:
                    with open(args.result_file, "w", encoding="utf-8") as f:
                        f.write("FAILED: %s\n" % e)
                except Exception:
                    pass
            raise
    else:
        _run_gui()


if __name__ == "__main__":
    main()
