# -*- coding: utf-8 -*-
"""MuMu 官方共享内存截图（external_renderer_ipc.dll）。

- 1920x1080 实测约 25ms/帧（adb screencap 约 300~600ms），模拟器窗口隐藏时同样可用；
- 实例未运行、DLL 缺失或版本不匹配时返回 None，调用方自动回退 adb；
- 同一实例的 capture 由实例级锁串行化（任务线程与面板预览线程共用）；
- 实例索引按 adb serial 端口从 `mumu-cli info -v all` 的 adb_port 反查并缓存。
"""
import ctypes
import json
import os
import re
import subprocess
import threading
import time
from contextlib import contextmanager

import cv2
import numpy as np

from . import mumuwindow
from .paths import DATA_DIR

_lock = threading.RLock()
_libs = {}          # dll_path -> CDLL
_dll_dirs = []      # 保持 os.add_dll_directory 句柄存活
_caps = {}          # (install, index) -> _Cap
_cap_fail = {}      # (install, index) -> 重试时间戳
_index_cache = {}   # (install, serial) -> (ts, index)
_wnd_cache = {}     # (install, serial) -> (ts, hwnd)
_install_cache = [0.0, ""]
_err = ""

_DLL_REL = (
    os.path.join("nx_main", "sdk", "external_renderer_ipc.dll"),
    os.path.join("nx_device", "15.0", "shell", "sdk", "external_renderer_ipc.dll"),
    os.path.join("nx_device", "12.0", "shell", "sdk", "external_renderer_ipc.dll"),
    os.path.join("shell", "sdk", "external_renderer_ipc.dll"),
)

_INSTALL_CANDIDATES = (
    # 2026-12-22 实机：这台机器装在 D:\MuMu Player 12，旧列表没有 → 定时重启一直报
    # 「找不到 MuMu 安装目录」，然后每 2 分钟重试把任务卡死。
    r"D:\MuMu Player 12",
    r"C:\MuMu Player 12",
    r"E:\MuMu Player 12",
    r"F:\MuMu Player 12",
    r"F:\MuMuPlayer",
    r"C:\Program Files\Netease\MuMuPlayer-12.0",
    r"C:\Program Files\Netease\MuMu Player 12",
    r"D:\Program Files\Netease\MuMuPlayer-12.0",
    r"D:\MuMuPlayer",
    r"E:\MuMuPlayer",
    r"F:\Program Files\Netease\MuMuPlayer-12.0",
)

_REG_KEYS = (
    r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\MuMuPlayer-12.0",
    r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\MuMuPlayer-15.0",
)


def last_error():
    return _err


def _hidden_kwargs():
    if os.name != "nt":
        return {}
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0
    return {"creationflags": 0x08000000, "startupinfo": si}


def _valid_install(path):
    """安装根目录：含 uninstall.exe 且带 nx_main / nx_device 主目录。

    nx_device\\15.0 这类组件子目录也可能带 uninstall.exe，不能只凭它判断，
    否则会把安装根误判成组件目录，导致 mumu-cli 反查实例失效。
    """
    if not path:
        return False
    try:
        return (os.path.isfile(os.path.join(path, "uninstall.exe"))
                and (os.path.isdir(os.path.join(path, "nx_main"))
                     or os.path.isdir(os.path.join(path, "nx_device"))))
    except Exception:
        return False


def _from_registry():
    if os.name != "nt":
        return ""
    try:
        import winreg
    except Exception:
        return ""
    for key in _REG_KEYS:
        for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(hive, key) as k:
                    for name in ("InstallLocation", "UninstallString", "DisplayIcon"):
                        try:
                            v = str(winreg.QueryValueEx(k, name)[0])
                        except Exception:
                            continue
                        v = v.strip().strip('"')
                        if ".exe" in v.lower():
                            v = os.path.dirname(v)
                        v = v.strip().strip('"')
                        if _valid_install(v):
                            return v
            except Exception:
                pass
    return ""


def _from_process():
    """从运行中的 MuMu 进程路径反推安装根（...\\nx_device\\15.0\\shell\\MuMuNxDevice.exe）。"""
    try:
        import ctypes.wintypes as wt
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        psapi = ctypes.windll.psapi
        found = []

        @ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
        def cb(hwnd, _):
            pid = wt.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            h = kernel32.OpenProcess(0x1000, False, pid.value)
            if h:
                try:
                    buf = ctypes.create_unicode_buffer(1024)
                    size = wt.DWORD(1024)
                    if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                        p = buf.value
                        if any(n in p.lower() for n in (
                                "mumunxdevice", "mumuplayer", "mumunxmain",
                                "mumuremoteservice", "mumunxservice")):
                            found.append(p)
                finally:
                    kernel32.CloseHandle(h)
            return True

        user32.EnumWindows(cb, 0)
        for exe in found:
            d = os.path.dirname(exe)
            for _ in range(4):
                if _valid_install(d):
                    return d
                d = os.path.dirname(d)
    except Exception:
        pass
    return ""


def _from_drives(roots=None):
    """扫描各盘根目录里名字带 MuMu 的文件夹，兜底非标准安装路径。"""
    if roots is None:
        roots = [os.path.abspath(os.sep)]
        if os.name == "nt":
            import string
            roots += [d + ":\\" for d in string.ascii_uppercase]
    for root in roots or []:
        try:
            names = os.listdir(root)
        except Exception:
            continue
        for name in names:
            if "mumu" not in str(name).lower():
                continue
            cand = os.path.join(root, name)
            if _valid_install(cand):
                return cand
    return ""


def find_install(refresh=False):
    """MuMu 安装根目录（含 uninstall.exe）；找不到返回 ""。"""
    now = time.time()
    if not refresh and _install_cache[1] and now - _install_cache[0] < 120:
        return _install_cache[1]
    path = os.environ.get("MUMU_INSTALL", "").strip().strip('"')
    if not _valid_install(path):
        path = _from_registry()
    if not path:
        path = _from_process()
    if not path:
        for cand in _INSTALL_CANDIDATES:
            if _valid_install(cand):
                path = cand
                break
    if not path:
        path = _from_drives()
    _install_cache[0], _install_cache[1] = now, path
    return path


def _load_dll(install):
    dll_path = ""
    for rel in _DLL_REL:
        p = os.path.join(install, rel)
        if os.path.isfile(p):
            dll_path = p
            break
    if not dll_path:
        raise OSError("external_renderer_ipc.dll not found under %s" % install)
    with _lock:
        lib = _libs.get(dll_path)
        if lib is not None:
            return lib
        for d in (os.path.dirname(dll_path), install):
            try:
                _dll_dirs.append(os.add_dll_directory(d))
            except Exception:
                pass
        lib = ctypes.CDLL(dll_path)
        lib.nemu_connect.restype = ctypes.c_int
        lib.nemu_connect.argtypes = [ctypes.c_wchar_p, ctypes.c_int]
        lib.nemu_disconnect.restype = ctypes.c_int
        lib.nemu_disconnect.argtypes = [ctypes.c_int]
        lib.nemu_capture_display.restype = ctypes.c_int
        lib.nemu_capture_display.argtypes = [
            ctypes.c_int, ctypes.c_uint, ctypes.c_int,
            ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_ubyte),
        ]
        _libs[dll_path] = lib
        return lib


class _Cap:
    """单个模拟器实例的截图连接（handle + 复用像素缓冲）。"""

    def __init__(self, install, index):
        self.install = install
        self.index = index
        self.lib = _load_dll(install)
        self.handle = int(self.lib.nemu_connect(install, index))
        if self.handle <= 0:
            raise OSError("nemu_connect(instance %d) failed: %d" % (index, self.handle))
        self.lock = threading.RLock()
        self.width = 0
        self.height = 0
        self._buf = None
        self._query_size()

    def _query_size(self):
        w = ctypes.c_int(0)
        h = ctypes.c_int(0)
        r = self.lib.nemu_capture_display(self.handle, 0, 0,
                                          ctypes.byref(w), ctypes.byref(h), None)
        if r != 0 or w.value <= 0 or h.value <= 0:
            raise OSError("capture_display size failed: %d" % r)
        self.width, self.height = int(w.value), int(h.value)
        self._buf = (ctypes.c_ubyte * (self.width * self.height * 4))()

    def capture(self):
        """返回 BGR ndarray；失败抛异常。"""
        with self.lock:
            if self._buf is None:
                self._query_size()
            w = ctypes.c_int(self.width)
            h = ctypes.c_int(self.height)
            r = self.lib.nemu_capture_display(
                self.handle, 0, self.width * self.height * 4,
                ctypes.byref(w), ctypes.byref(h), self._buf)
            if r != 0:
                self._buf = None
                raise OSError("capture_display failed: %d" % r)
            if w.value != self.width or h.value != self.height:
                self.width, self.height = int(w.value), int(h.value)
                self._buf = None
                raise OSError("display size changed -> %dx%d" % (self.width, self.height))
            arr = np.frombuffer(self._buf, dtype=np.uint8)
            arr = arr.reshape((self.height, self.width, 4))[::-1, :, :]
            return cv2.cvtColor(arr, cv2.COLOR_RGBA2BGR)

    def close(self):
        try:
            self.lib.nemu_disconnect(self.handle)
        except Exception:
            pass
        self.handle = 0
        self._buf = None


def _cli_path(install):
    for rel in (os.path.join("nx_main", "mumu-cli.exe"),
                os.path.join("nx_main", "MuMuManager.exe"),
                os.path.join("shell", "mumu-cli.exe"),
                os.path.join("shell", "MuMuManager.exe")):
        p = os.path.join(install, rel)
        if os.path.isfile(p):
            return p
    return ""


def _serial_port(serial):
    if ":" not in str(serial):
        return None
    try:
        return int(str(serial).rsplit(":", 1)[1])
    except ValueError:
        return None


def _vm_list(install):
    """枚举 vms 目录 → [(index, vm_name, android_ver)]，不依赖 mumu-cli。

    目录名形如 MuMuPlayer-12.0-1 / MuMuPlayer-15.0-2，最后一段就是实例索引。
    """
    out = []
    root = os.path.join(install, "vms")
    try:
        names = os.listdir(root)
    except Exception:
        return out
    for nm in names:
        m = re.match(r"MuMuPlayer-([0-9.]+)-(\d+)$", nm)
        if not m:
            continue
        out.append((int(m.group(2)), nm, m.group(1)))
    out.sort()
    return out


def _vm_adb_port(install, vm_name):
    """读实例配置里的 adb 端口（创建时写死，运行中可能因占用 +1）。"""
    try:
        p = os.path.join(install, "vms", vm_name, "configs", "vm_config.json")
        with open(p, "r", encoding="utf-8") as f:
            d = json.load(f)
        return int(d["vm"]["nat"]["port_forward"]["adb"]["host_port"])
    except Exception:
        return None


def _info_one(install, idx, timeout=8):
    """单个实例的 info（0.1 秒级）。

    ★ 绝不能用 `info -v all`：某个实例异常时管理器会卡在给它发消息，
      整条命令永不返回，之前「找不到实例 / 不会自动启动」就是这么来的。
    """
    cli = _cli_path(install)
    if not cli:
        return {}
    try:
        r = subprocess.run([cli, "info", "-v", str(idx)], capture_output=True,
                           timeout=timeout, **_hidden_kwargs())
        text = (r.stdout or b"").decode("utf-8", "replace").strip()
        d = json.loads(text) if text else {}
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _control(install, idx, action, timeout=20):
    """mumu-cli control（超时就杀掉子进程，避免残留卡死后续调用）。"""
    cli = _cli_path(install)
    if not cli:
        return False
    p = None
    try:
        p = subprocess.Popen([cli, "control", "-v", str(idx), action],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             **_hidden_kwargs())
        p.wait(timeout=timeout)
        return p.returncode == 0
    except Exception:
        try:
            if p is not None and p.poll() is None:
                p.kill()
        except Exception:
            pass
        return False


def _device_exe(install, ver):
    p = os.path.join(install, "nx_device", str(ver), "shell", "MuMuNxDevice.exe")
    return p if os.path.isfile(p) else ""


def _detached_kwargs():
    if os.name != "nt":
        return {}
    return {"creationflags": 0x00000008 | 0x00000200}   # DETACHED | NEW_GROUP


def _window_by_name(name, refresh=False):
    """按实例名找窗口（MuMu 的实例窗口标题就是实例名，如「小鸡-3」）。

    ★ 2026-12-28：精确匹配不到时不能随便「子串包含」——实例名「饼干人」是用户
      自己实例「饼干人 3」的前缀，旧子串兜底把「饼干人 3」窗口当成「饼干人」→
      隐身时把用户自己的实例隐藏了。带后缀的标题只认「空格/(/（」开头的附加说明，
      后面紧跟数字或 -/_ 的一律视为别的实例。
    """
    name = str(name or "").strip()
    if not name:
        return 0
    try:
        rows = mumuwindow.instance_window_info()
    except Exception:
        return 0
    for hwnd, title, _pid in rows:
        if title.strip() == name:
            return hwnd
    for hwnd, title, _pid in rows:
        t = title.strip()
        if not t.startswith(name):
            continue
        tail = t[len(name):]
        if not tail:
            return hwnd
        if tail[0] not in " (（[【":
            continue          # 「饼干人2」「饼干人-3」「饼干人_3」都是别的实例
        if tail.lstrip()[:1].isdigit():
            continue          # 「饼干人 3」= 别的实例（空格+数字）
        return hwnd
    return 0


def index_for_serial(serial, install):
    """adb serial（127.0.0.1:16448）→ MuMu 实例索引；反查不到返回 None。

    顺序：实例配置（无子进程）→ 单实例 info（实际端口可能被占用后 +1）→ 默认端口推算。
    """
    port = _serial_port(serial)
    if port is None:
        return None
    key = (install, str(serial))
    hit = _index_cache.get(key)
    now = time.time()
    if hit and now - hit[0] < (60 if hit[1] is not None else 15):
        return hit[1]

    vms = _vm_list(install)
    idx = None
    # ① 配置文件里的 adb 端口
    for i, name, _ver in vms:
        if _vm_adb_port(install, name) == port:
            idx = i
            break
    # ② 实际 adb 端口（MuMu 端口被占时会顺延，配置里还是老端口）
    if idx is None:
        for i, _name, _ver in vms:
            d = _info_one(install, i)
            try:
                if d and int(d.get("adb_port") or 0) == port:
                    idx = i
                    break
            except Exception:
                continue
    # ③ MuMu 默认规则 16384 + index*32
    if idx is None and port >= 16384 and (port - 16384) % 32 == 0:
        cand = (port - 16384) // 32
        if any(i == cand for i, _n, _v in vms) or not vms:
            idx = cand
    _index_cache[key] = (now, idx)
    return idx


def resolve_serial(serial, name=None, install=None, log=None):
    """配置里的 serial → 实例当前真实 adb 端口，返回 (serial, index)。

    MuMu 端口被占用时会顺延（16416 → 16417），配置里不会自动改；
    这里按实例反查真实端口，避免「模拟器明明开着却连不上」。
    """
    install = install or find_install()
    if not install:
        return serial, None
    idx = index_for_serial(serial, install)
    if idx is None and name:
        # 端口对不上时按实例名兜底（账号名与 MuMu 实例名一致）
        for i, vm_name, _ver in _vm_list(install):
            d = _info_one(install, i)
            if str(d.get("name") or "").strip() == str(name).strip():
                idx = i
                break
    if idx is None:
        return serial, None
    d = _info_one(install, idx)
    port = 0
    try:
        port = int(d.get("adb_port") or 0)
    except Exception:
        port = 0
    if port and _serial_port(serial) and port != _serial_port(serial):
        new = str(serial).rsplit(":", 1)[0] + ":" + str(port)
        if log:
            log("实例 %d 当前 adb 端口是 %d（配置写的是 %s）→ 自动跟随"
                % (idx, port, serial))
        return new, idx
    return serial, idx


def _instance_state(install, idx):
    """读实例运行状态，返回 (is_process_started, is_android_started, player_state)。

    用于判断「半死」：进程活着、android 也报启动完成，但 adb 端口却不监听。
    读不到时返回 (False, False, "")。
    """
    d = _info_one(install, idx)
    if not d:
        return (False, False, "")
    return (bool(d.get("is_process_started")),
            bool(d.get("is_android_started")),
            d.get("player_state") or "")


def _window_for_index(install, idx):
    d = _info_one(install, idx)
    hwnd = _window_by_name(d.get("name") if d else "")
    if not hwnd and d:
        try:
            raw = d.get("main_wnd") or "0"
            hwnd = int(str(raw), 16)
        except Exception:
            hwnd = 0
    return hwnd


def window_for_serial(serial, install=None, refresh=False):
    """adb serial → 该实例的窗口句柄。

    实例窗口标题就是 MuMu 实例名（如「小鸡-3」），比 info 里的 main_wnd 可靠
    （实测 main_wnd 经常是 None）。拿不到返回 0。
    """
    install = install or find_install()
    key = (install, str(serial))
    now = time.time()
    hit = _wnd_cache.get(key)
    if not refresh and hit and now - hit[0] < 5:
        return hit[1]
    hwnd = 0
    idx = index_for_serial(serial, install)
    if idx is not None:
        hwnd = _window_for_index(install, idx)
    if not hwnd:
        # 只剩一个实例窗口时直接认它（单开场景）
        try:
            rows = mumuwindow.instance_window_info()
        except Exception:
            rows = []
        if len(rows) == 1:
            hwnd = rows[0][0]
    _wnd_cache[key] = (now, hwnd)
    return hwnd


def show_window(serial, install=None, log=None):
    """按实例索引唤出该实例窗口（mumu-cli control -v N show_window）。

    ★ 2026-12-22：实例被隐藏后 MuMu 会把它的窗口变成无标题 WS_EX_TOOLWINDOW，
      EnumWindows 按实例名找不到；而 window_for_serial 的「仅剩一个窗口」兜底
      会把别的实例窗口误当成目标（切到饼干人2却显示饼干人）。
      CLI 的 show_window 能按索引准确唤出窗口，再重新解析 hwnd。
    返回 hwnd（0=没唤出）。
    """
    log = log or (lambda m: None)
    install = install or find_install()
    if not install:
        return 0
    idx = index_for_serial(serial, install)
    if idx is None:
        log("找不到 %s 对应的 MuMu 实例索引，无法唤出窗口" % serial)
        return 0
    ok = _control(install, idx, "show_window", timeout=20)
    _wnd_cache.pop((install, str(serial)), None)
    hwnd = 0
    for _ in range(5):
        hwnd = _window_for_index(install, idx) or window_for_serial(
            serial, install, refresh=True)
        if hwnd:
            break
        time.sleep(0.8)
    if hwnd:
        log("已通过 MuMu 管理器唤出实例 %d 窗口" % idx)
    elif not ok:
        log("MuMu show_window 命令失败（实例 %d）" % idx)
    return hwnd


def _get_cap(install, index):
    global _err
    key = (install, index)
    with _lock:
        cap = _caps.get(key)
        if cap is not None:
            return cap
        if time.time() < _cap_fail.get(key, 0):
            return None
    # 连接/DLL 加载放在锁外：RPC 可能耗时，避免阻塞预览线程
    try:
        cap = _Cap(install, index)
    except Exception as e:
        _err = str(e)
        with _lock:
            _cap_fail[key] = time.time() + 8
        return None
    with _lock:
        exist = _caps.get(key)
        if exist is not None:
            try:
                cap.close()
            except Exception:
                pass
            return exist
        _caps[key] = cap
        return cap


def capture_for_serial(serial, install=None):
    """按 adb serial 抓一帧 BGR；不可用返回 None。"""
    global _err
    try:
        install = install or find_install()
        if not install:
            return None
        idx = index_for_serial(serial, install)
        if idx is None:
            return None
        key = (install, idx)
        cap = _get_cap(install, idx)
        if cap is None:
            return None
        try:
            return cap.capture()
        except Exception as e:
            # handle 失效（实例重启）：断开后重连一次
            _err = str(e)
            with _lock:
                _caps.pop(key, None)
            try:
                cap.close()
            except Exception:
                pass
            cap = _get_cap(install, idx)
            if cap is None:
                return None
            try:
                return cap.capture()
            except Exception as e2:
                _err = str(e2)
                with _lock:
                    _caps.pop(key, None)
                _cap_fail[key] = time.time() + 8
                return None
    except Exception as e:
        _err = str(e)
        return None


def manager_cli(install=None):
    """mumu-cli.exe 路径（纯命令行，不会弹 MuMuManager GUI）。"""
    install = install or find_install()
    return _cli_path(install) if install else ""


def _adb_online(adb):
    try:
        return bool(adb.connect() and adb.online())
    except Exception:
        return False


def list_instances(install=None):
    """全部实例信息（逐个 info，避免 `-v all` 被异常实例卡死）。

    返回 [{index,name,android_version,adb_port,is_process_started,
           is_android_started,player_state}]，按 index 升序。
    """
    install = install or find_install()
    if not install:
        return []
    out = []
    for idx, vm_name, ver in _vm_list(install):
        d = _info_one(install, idx)
        port = d.get("adb_port")
        if port is None:
            port = _vm_adb_port(install, vm_name) or (16384 + idx * 32)
        out.append({
            "index": idx,
            "name": str(d.get("name") or vm_name),
            "android_version": str(d.get("android_version") or ver),
            "adb_port": int(port),
            "is_process_started": bool(d.get("is_process_started")),
            "is_android_started": bool(d.get("is_android_started")),
            "player_state": d.get("player_state") or "",
        })
    out.sort(key=lambda r: r["index"])
    return out


def stop_instance(serial, log=None):
    """关闭 adb serial 对应的 MuMu 实例（退出辅助时调用）。返回 True=命令已发出。"""
    log = log or (lambda m: None)
    install = find_install()
    if not install:
        log("找不到 MuMu 安装目录，无法关闭模拟器")
        return False
    idx = index_for_serial(serial, install)
    if idx is None:
        log("找不到 %s 对应的 MuMu 实例，跳过关闭" % serial)
        return False
    if _control(install, idx, "shutdown", timeout=30):
        log("已关闭 MuMu 实例 %d（%s）" % (idx, serial))
        return True
    log("关闭模拟器失败（mumu-cli 无响应）")
    return False


def launch_instance(serial, log=None, install=None, idx=None):
    """直接拉起实例（不依赖 mumu-cli）：起 MuMuNxDevice，VM 和窗口一起起来。

    ★ 2026-12-06：用户反馈「点连接不会帮我打开模拟器」。
      实测 `mumu-cli info -v all` 在某个实例异常时会永久卡住（管理器卡在给它
      发消息），导致 index 反查失败 → 不启动。改成直接起实例播放器进程，
      参数与 MuMu 自己启动时一致：MuMuNxDevice.exe -v <idx> --vm <vm 目录名>。
    """
    log = log or (lambda m: None)
    install = install or find_install()
    if not install:
        log("找不到 MuMu 安装目录，无法自动启动模拟器")
        return False, serial, None
    if idx is None:
        idx = index_for_serial(serial, install)
    if idx is None:
        log("找不到 %s 对应的 MuMu 实例（确认该模拟器已创建）" % serial)
        return False, serial, None
    vm_name, ver = "", ""
    for i, nm, v in _vm_list(install):
        if i == idx:
            vm_name, ver = nm, v
            break
    exe = _device_exe(install, ver) if ver else ""
    if not exe:
        log("没找到实例播放器程序 → 改用 mumu-cli 启动实例 %d" % idx)
        return (_control(install, idx, "launch", timeout=30), serial, idx)
    log("启动 MuMu 实例 %d（%s / Android %s）…" % (idx, vm_name, ver))
    try:
        subprocess.Popen([exe, "-v", str(idx), "--vm", vm_name],
                         cwd=os.path.dirname(exe),
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, **_detached_kwargs())
    except Exception as e:
        log("启动模拟器失败：%s" % e)
        return False, serial, idx
    return True, serial, idx


def _vm_port(install, idx):
    """实例当前 adb 端口：运行中问 info，未运行用配置端口，再不行按默认规则。"""
    d = _info_one(install, idx)
    try:
        port = int(d.get("adb_port") or 0)
    except Exception:
        port = 0
    if not port:
        for i, nm, _v in _vm_list(install):
            if i == idx:
                port = _vm_adb_port(install, nm) or 0
                break
    return port or (16384 + int(idx) * 32)


def _wait_online(adb, install, idx, seconds, log=None):
    """等 adb 上线；按实例索引取真实端口（重启后端口可能顺延）。"""
    log = log or (lambda m: None)
    t0 = time.time()
    last = ""
    while time.time() - t0 < seconds:
        mumuwindow.apply()
        try:
            port = _vm_port(install, idx)
            new = "127.0.0.1:%d" % port
            if new != adb.serial:
                adb.set_serial(new)
                if new != last:
                    log("adb 端口跟随为 %s" % new)
                    last = new
        except Exception:
            pass
        try:
            adb.connect()
        except Exception:
            pass
        if adb.online():
            mumuwindow.apply()
            return True
        time.sleep(2.0)
    return False


def ensure_window(serial, adb=None, log=None, install=None, timeout=40):
    """确保实例有播放器窗口；后台无界面时直接拉起。返回 hwnd（0=没拉到）。"""
    log = log or (lambda m: None)
    install = install or find_install()
    if not install:
        return 0
    idx = index_for_serial(serial, install)
    hwnd = _window_for_index(install, idx) if idx is not None else 0
    if not hwnd:
        hwnd = window_for_serial(serial, install, refresh=True)
    if hwnd:
        return hwnd
    log("实例没有窗口（后台无界面）→ 拉起模拟器窗口…")
    ok, _s, idx2 = launch_instance(serial, log, install, idx=idx)
    if not ok:
        return 0
    if idx2 is not None:
        idx = idx2
    t0 = time.time()
    while time.time() - t0 < timeout:
        time.sleep(1.5)
        hwnd = _window_for_index(install, idx) if idx is not None else 0
        if not hwnd:
            hwnd = window_for_serial(serial, install, refresh=True)
        if hwnd:
            log("模拟器窗口已就绪")
            return hwnd
    log("等了 %d 秒窗口还没出来" % timeout)
    return 0


def ensure_instance_running(serial, adb, timeout=150, log=None, name=None):
    """模拟器没开/半死/无窗口时拉起对应实例，等 adb 在线。

    serial: 127.0.0.1:端口；adb: app.core.adb.Adb 实例。
    返回 True = adb 已在线。
    """
    log = log or (lambda m: None)
    install = find_install()
    if not install:
        log("找不到 MuMu 安装目录，无法自动启动模拟器")
        return _adb_online(adb)

    serial2, idx = resolve_serial(serial, name, install, log)
    if idx is None:
        log("找不到 %s 对应的 MuMu 实例（确认该模拟器已创建）" % serial)
        return _adb_online(adb)
    if serial2 != adb.serial:
        try:
            adb.set_serial(serial2)
        except Exception:
            pass

    hwnd = _window_for_index(install, idx)
    online = _adb_online(adb)
    if online and hwnd:
        return True
    if online and not hwnd:
        # 后台无界面：VM 在跑但没有播放器窗口，截图/操作都会失败
        log("实例 %d adb 在线但没有窗口（后台无界面）→ 拉起窗口" % idx)
        ok, _s, _i = launch_instance(serial2, log, install, idx=idx)
        if not ok:
            return True
        return _wait_online(adb, install, idx, timeout, log)

    # ★ 半死自愈：实例进程活着、android 也报启动完成，但 adb 端口没监听
    ps, started, pstate = _instance_state(install, idx)
    if ps and (started or pstate in ("start_finished", "started", "running")):
        # 手动打开的模拟器 adb 端口可能还在初始化：先等 20 秒，别一上来就强杀
        log("实例 %d 已启动但 adb 未在线 → 先等 20 秒（可能是手动启动中）" % idx)
        if _wait_online(adb, install, idx, 20, log):
            log("实例 %d adb 已连上（手动启动的实例，无需重启）" % idx)
            return True
        log("实例 %d 等了 20 秒 adb 仍未在线（半死，player_state=%s）→ 重启实例"
            % (idx, pstate))
        _control(install, idx, "shutdown", timeout=40)
        for _ in range(20):
            time.sleep(2.0)
            if not _instance_state(install, idx)[0]:
                break
        log("半死实例已关闭，重新启动…")

    ok, _s, _i = launch_instance(serial2, log, install, idx=idx)
    if not ok:
        return False
    if _wait_online(adb, install, idx, timeout, log):
        log("模拟器已启动，adb 已连接")
        return True
    log("模拟器启动超时（%d 秒），检查端口/模拟器状态" % timeout)
    # ★ 兜底：进程活着但 adb 一直不通（player_state=start_finished 的半死态）
    #   → 关掉再拉一次，别让「启动」看起来什么都没做。
    try:
        ps2, _st2, pst2 = _instance_state(install, idx)
    except Exception:
        ps2, pst2 = False, ""
    if ps2:
        log("实例 %d 进程在跑但 adb 不通（player_state=%s）→ 强制重启一次"
            % (idx, pst2))
        _control(install, idx, "shutdown", timeout=40)
        for _ in range(20):
            time.sleep(2.0)
            try:
                if not _instance_state(install, idx)[0]:
                    break
            except Exception:
                break
        reset()
        ok2, _s2, _i2 = launch_instance(serial2, log, install, idx=idx)
        if ok2 and _wait_online(adb, install, idx, timeout, log):
            log("实例 %d 重启后 adb 已连接" % idx)
            return True
        log("实例 %d 重启后仍有没连上，请手动打开该模拟器检查" % idx)
    return False


def restart_instance(serial, adb, timeout=240, log=None, name=None, tag="定时重启"):
    """强制重启 MuMu 实例（定时维护 / 改分辨率用）：shutdown → 等退出 → 拉起 → 等 adb 在线。"""
    log = log or (lambda m: None)
    install = find_install()
    if not install:
        log("找不到 MuMu 安装目录，无法重启模拟器")
        return False
    serial2, idx = resolve_serial(serial, name, install, log)
    if idx is None:
        log("找不到 %s 对应的 MuMu 实例，无法重启" % serial)
        return False
    if serial2 != adb.serial:
        try:
            adb.set_serial(serial2)
        except Exception:
            pass

    log("%s MuMu 实例 %d（%s）→ shutdown" % (tag, idx, serial2))
    _control(install, idx, "shutdown", timeout=60)
    exited = False
    for _ in range(30):
        time.sleep(2.0)
        try:
            ps = _instance_state(install, idx)[0]
        except Exception:
            ps = False
        if not ps:
            exited = True
            break
    if not exited:
        log("实例 %d 关闭超时（60 秒），仍尝试重启" % idx)

    log("%s MuMu 实例 %d → 拉起" % (tag, idx))
    reset()   # 释放旧截图连接，重启后重新握手
    ok, _s, _i = launch_instance(serial2, log, install, idx=idx)
    if not ok:
        return False
    if _wait_online(adb, install, idx, timeout, log):
        # 重启后可能是「后台无界面」，补一次窗口
        if not window_for_serial(serial2, install, refresh=True):
            ensure_window(serial2, adb, log=log, install=install)
        mumuwindow.apply()
        log("实例 %d 重启完成，adb 已连接" % idx)
        return True
    log("实例 %d 重启后 adb 未在 %d 秒内上线" % (idx, timeout))
    return False


# ---------------- 开始任务前自动统一分辨率（1920×1080 横屏） ----------------
# ★ 2026-12-24 用户需求：连接的实例开始任务时自动检测分辨率，不是 1920×1080 就改配置。
#   v1.5.59 曾自动切到 1280×720，但 720p 下多个 1080 设计模板得分掉到阈值以下（王国活动
#   0.773<0.78 等）导致当天大量失败 → v1.5.60 起目标改回 1920×1080（竖屏 1080×1920）。
#   dpi 480 与 MuMu 默认手机预设 1080:1920:480 一致（与历史 1080p 模板/截图同密度）。
#   720p 画面仍有 res/720 原生多模板兜底（vision.match_candidates），不再依赖切换分辨率。
RES_TARGET_CFG = (1080, 1920, 480)   # (config width, config height, dpi)
RES_TARGET_LANDSCAPE = (1920, 1080)  # 横屏显示尺寸（wm size 归一化后比较）


@contextmanager
def _setting_lock(timeout=40):
    """跨进程互斥：两实例同时改分辨率时 mumu-cli setting 会静默失败（rc≠0、无输出）。"""
    path = os.path.join(DATA_DIR, "mumu_setting.lock")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    f = open(path, "a+b")
    try:
        f.seek(0)
        if os.name == "nt":
            import msvcrt
            end = time.time() + timeout
            while True:
                try:
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.time() >= end:
                        raise
                    time.sleep(0.2)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        yield
    finally:
        try:
            if os.name == "nt":
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        except Exception:
            pass
        f.close()


def ensure_resolution(serial, adb, log=None, name=None, cfg=RES_TARGET_CFG):
    """把实例配置改成 1080×1920/dpi480（横屏 1920×1080）并重启实例生效。返回 (ok, changed)。"""
    log = log or (lambda m: None)
    width, height, dpi = cfg
    install = find_install()
    if not install:
        log("分辨率检测：找不到 MuMu 安装目录，跳过自动改分辨率")
        return False, False
    cli = _cli_path(install)
    if not cli:
        log("分辨率检测：找不到 mumu-cli/MuMuManager，跳过自动改分辨率")
        return False, False
    serial2, idx = resolve_serial(serial, name, install, log)
    if idx is None:
        log("分辨率检测：找不到 %s 对应的 MuMu 实例，跳过" % serial)
        return False, False
    args = [cli, "setting", "-v", str(idx),
            "-k", "resolution_mode", "-val", "custom",
            "-k", "resolution_width.custom", "-val", str(width),
            "-k", "resolution_height.custom", "-val", str(height),
            "-k", "resolution_dpi.custom", "-val", str(dpi)]
    # ★ 2026-12-25：实机 00:59 两实例并发写配置同时静默失败（rc≠0、无输出）
    #   → 16448 一直停在 720×1280。加跨进程互斥锁 + 失败重试，并打印 rc 便于定位。
    ok_set = False
    out = ""
    rc = -1
    with _setting_lock():
        for attempt in (1, 2):
            try:
                r = subprocess.run(args, capture_output=True, timeout=30, **_hidden_kwargs())
                rc = r.returncode
                ok_set = (rc == 0)
                out = ((getattr(r, "stdout", None) or b"")
                       + (getattr(r, "stderr", None) or b"")).decode("utf-8", "replace").strip()
            except Exception as e:
                rc, ok_set, out = -1, False, str(e)
            if ok_set:
                break
            log("分辨率检测：写 MuMu 配置第 %d 次失败（rc=%s，%s）" % (attempt, rc, out[:160]))
            if attempt == 1:
                time.sleep(1.0)
                install = find_install(refresh=True)
                cli = _cli_path(install)
                if not cli:
                    log("分辨率检测：重新定位 MuMu CLI 失败，跳过")
                    return False, False
                args[0] = cli
    if not ok_set:
        return False, False
    log("分辨率检测：实例 %d 配置改为 %d×%d（dpi %d）→ 重启实例生效…"
        % (idx, width, height, dpi))
    if adb is None:
        return False, True
    ok = restart_instance(serial2, adb, timeout=240, log=log, name=name, tag="改分辨率")
    if not ok:
        log("分辨率检测：实例重启后 adb 未上线，按当前分辨率继续")
        return False, True
    try:
        cur = adb.wm_size()
        cw, ch = max(int(cur[0]), int(cur[1])), min(int(cur[0]), int(cur[1]))
    except Exception:
        cw, ch = 0, 0
    tw, th = max(RES_TARGET_LANDSCAPE), min(RES_TARGET_LANDSCAPE)
    if (cw, ch) == (tw, th):
        log("分辨率检测：实例已切换为 %d×%d" % (tw, th))
        return True, True
    log("分辨率检测：重启后实际分辨率 %d×%d（目标 %d×%d）→ 按当前分辨率继续"
        % (cw, ch, tw, th))
    return False, True


def maybe_fix_resolution(adb, serial, log=None, name=None):
    """开始任务前检测：当前分辨率不是 1920×1080 横屏才去改。返回 (ok, changed)。

    adb 不在线 / 读不到尺寸时直接跳过（不阻塞任务启动，由原有启动流程处理）。
    """
    log = log or (lambda m: None)
    try:
        cur = adb.wm_size()
        cw, ch = max(int(cur[0]), int(cur[1])), min(int(cur[0]), int(cur[1]))
    except Exception:
        return False, False
    tw, th = max(RES_TARGET_LANDSCAPE), min(RES_TARGET_LANDSCAPE)
    if (cw, ch) == (tw, th):
        return True, False
    log("分辨率检测：当前 %d×%d → 自动改为 %d×%d（需重启模拟器，稍等）…"
        % (cw, ch, tw, th))
    ok, changed = ensure_resolution(serial, adb, log=log, name=name)
    if ok:
        log("分辨率检测：已切换为 %d×%d" % (tw, th))
    else:
        log("分辨率检测：未能自动切换（按当前分辨率继续）")
    return ok, changed


def reset():
    """释放所有连接（实例重启/切换时调用）。"""
    with _lock:
        caps = list(_caps.values())
        _caps.clear()
        _cap_fail.clear()
    for cap in caps:
        try:
            cap.close()
        except Exception:
            pass
