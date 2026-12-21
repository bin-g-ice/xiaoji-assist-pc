# -*- coding: utf-8 -*-
"""MuMu 模拟器实例窗口显隐：默认隐身（不弹到桌面、不占任务栏，画面只在面板内）。

「隐身窗口」开关只碰**实例窗口**（MuMuNxDevice.exe / MuMuPlayer.exe），
而且「显示」时只恢复自己隐藏过的那几个句柄 —— 绝不会把多开管理器、
启动器、广告页之类的窗口一起弹出来。
"""
import os

_ghost = True
_hidden = set()          # 被我们隐藏过的窗口句柄，显示时只认这些
_scope_fn = None         # 面板注册的隐身范围：() -> 窗口句柄集合；None=全部实例窗口

# 实例窗口所在进程（小写 exe 名）
_INSTANCE_EXE = ("mumunxdevice.exe", "mumuplayer.exe")


def ghost_on():
    return _ghost


def _scan_instance_windows():
    """枚举真正的实例窗口，返回 [(hwnd, title, pid)]。

    判据（缺一不可，宁可不碰也别乱弹窗）：
      - 进程是 MuMuNxDevice.exe / MuMuPlayer.exe
      - 顶层窗口、无 owner、不是 WS_EX_TOOLWINDOW（排除 IME / 消息窗 / 工具条）
      - 有标题（排除 0x0 的 ShellWindow / __wglDummy 之类）
      - 尺寸至少 400x300（排除小浮条、隐藏辅助窗）
    """
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    GA_ROOT = 2
    GW_OWNER = 4
    GWL_EXSTYLE = -20
    WS_EX_TOOLWINDOW = 0x80
    found = []

    def proc_path(pid):
        h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not h:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(1024)
            if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                return buf.value
            return ""
        finally:
            kernel32.CloseHandle(h)

    class RECT(ctypes.Structure):
        _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long),
                    ("r", ctypes.c_long), ("b", ctypes.c_long)]

    enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    @enum_proc
    def cb(hwnd, lparam):
        try:
            if user32.GetAncestor(hwnd, GA_ROOT) != hwnd:
                return True
            if user32.GetWindow(hwnd, GW_OWNER):
                return True
            if user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW:
                return True
            if user32.GetWindowTextLengthW(hwnd) <= 0:
                return True
            tbuf = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, tbuf, 256)
            title = tbuf.value
            if title.startswith("__") or title in ("Default IME", "MSCTFIME UI"):
                return True      # MuMu 内部的 __wglDummyWindowFodder / 输入法窗口
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            exe = os.path.basename(proc_path(pid.value)).lower()
            if exe not in _INSTANCE_EXE:
                return True
            rc = RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rc))
            if (rc.r - rc.l) < 400 or (rc.b - rc.t) < 300:
                return True
            found.append((hwnd, title, int(pid.value)))
        except Exception:
            pass
        return True

    user32.EnumWindows(cb, 0)
    return found


def _iter_instance_windows():
    """真正的实例窗口句柄列表。"""
    return [h for h, _t, _p in _scan_instance_windows()]


def instance_window_info():
    """[(hwnd, title, pid)]：给上层按实例名挑窗口用。"""
    if os.name != "nt":
        return []
    try:
        return _scan_instance_windows()
    except Exception:
        return []


def _hide(hwnds):
    import ctypes
    user32 = ctypes.windll.user32
    SW_HIDE = 0
    n = 0
    for hwnd in hwnds:
        try:
            if not user32.IsWindow(hwnd):
                continue
            if user32.IsWindowVisible(hwnd):
                user32.ShowWindow(hwnd, SW_HIDE)
            _hidden.add(hwnd)      # 即使本来就是隐藏的也记下来，方便以后还原
            n += 1
        except Exception:
            pass
    return n


def _show(hwnds):
    import ctypes
    user32 = ctypes.windll.user32
    SW_SHOWNOACTIVATE = 4
    SW_RESTORE = 9
    n = 0
    for hwnd in list(hwnds):
        try:
            if not user32.IsWindow(hwnd):
                _hidden.discard(hwnd)
                continue
            if user32.IsIconic(hwnd):
                user32.ShowWindow(hwnd, SW_RESTORE)
            user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)   # 显示但不抢焦点
            _hidden.discard(hwnd)
            n += 1
        except Exception:
            pass
    return n


def set_scope_provider(fn):
    """注册隐身范围：fn() 返回「连接上的实例」窗口句柄集合；None = 全部实例窗口。

    ★ 2026-12-16 用户：小鸡辅助把没连接的 MuMu 实例窗口也一起隐藏了。
      面板注册后，隐身只藏自己连上的实例；本机别的 MuMu 实例窗口一律不碰。
    """
    global _scope_fn
    _scope_fn = fn


def _ghost_targets():
    """本次隐身该隐藏的实例窗口（有范围限定就只取范围内的）。"""
    try:
        wins = _iter_instance_windows()
    except Exception:
        return []
    fn = _scope_fn
    if fn is None:
        return wins
    try:
        allow = fn()
    except Exception:
        return []
    if allow is None:
        return wins
    try:
        allow = set(allow)
    except Exception:
        return []
    return [h for h in wins if h in allow]


def _apply(visible):
    if os.name != "nt":
        return 0
    try:
        if visible:
            # 只恢复我们自己隐藏过的；没有记录（如刚重启）才重新扫一次
            targets = [h for h in list(_hidden) if _is_alive(h)]
            if not targets:
                targets = _iter_instance_windows()
            n = _show(targets)
            _hidden.clear()
            return n
        return _hide(_ghost_targets())
    except Exception:
        return 0


def _is_alive(hwnd):
    try:
        import ctypes
        return bool(ctypes.windll.user32.IsWindow(hwnd))
    except Exception:
        return False


def instance_windows():
    """当前所有实例窗口句柄（供面板「只显示选中实例」用）。"""
    if os.name != "nt":
        return []
    try:
        return _iter_instance_windows()
    except Exception:
        return []


def set_visible(hwnd, visible):
    """显示/隐藏指定窗口（面板按「当前选中实例」操作时用）。

    ★ 2026-12-21：MuMu 被最小化后 SW_SHOWNOACTIVATE 只会保持最小化，
      面板点「显示」看起来没反应。这里先 SW_RESTORE 再显示；显示后把句柄
      从 _hidden 里摘掉，避免后台线程再按旧记录把它藏回去。
    """
    if os.name != "nt" or not hwnd:
        return False
    try:
        import ctypes
        user32 = ctypes.windll.user32
        if not user32.IsWindow(hwnd):
            _hidden.discard(hwnd)
            return False
        if visible:
            SW_RESTORE = 9
            SW_SHOWNOACTIVATE = 4
            if user32.IsIconic(hwnd):
                user32.ShowWindow(hwnd, SW_RESTORE)   # 最小化过必须先还原
            user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
            # ★ 2026-12-22：仅 SW_SHOWNOACTIVATE 时窗口仍压在管理器/面板下面，
            #   用户切设备看不到窗口。置顶到普通窗口最上层（不抢键盘焦点）。
            HWND_TOP = 0
            SWP_NOMOVE = 0x0002
            SWP_NOSIZE = 0x0001
            SWP_SHOWWINDOW = 0x0040
            user32.SetWindowPos(hwnd, HWND_TOP, 0, 0, 0, 0,
                                SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW)
            user32.BringWindowToTop(hwnd)
            _hidden.discard(hwnd)
        else:
            SW_HIDE = 0
            user32.ShowWindow(hwnd, SW_HIDE)
            _hidden.add(hwnd)
        return True
    except Exception:
        return False


def hide_mumu_windows():
    """强制隐藏（不改全局开关）。"""
    return _apply(False)


def show_mumu_windows():
    """强制显示实例窗口（不改全局开关）。"""
    return _apply(True)


def set_ghost(on):
    """设置隐身开关并立即生效，返回操作的窗口数。"""
    global _ghost
    _ghost = bool(on)
    return apply()


def apply():
    """按当前隐身开关刷新一次窗口显隐（启动模拟器、切换开关后调用）。"""
    return _apply(not _ghost)
