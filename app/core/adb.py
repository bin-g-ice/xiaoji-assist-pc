# -*- coding: utf-8 -*-
"""ADB 多实例封装：截图 / 点击 / 滑动 / 返回 / 启停应用。

与 APK 版 R.sh 语义对齐，但 PC 端直接走 subprocess，无 Auto.js 子线程限制。
截图优先 exec-out PNG（binary safe），失败回退 raw screencap 解析。
"""
import os
import struct
import subprocess
import sys
import time

import cv2
import numpy as np

from . import adb_sock
from .paths import ADB_BUNDLED

# 自带 adb（安装目录\adb\adb.exe）优先；没有才用系统 SDK 的
DEFAULT_ADB = ADB_BUNDLED or r"C:\Android\Sdk\platform-tools\adb.exe"
GAME_PKG = "com.tencent.cookie"

# Windows 下隐藏子进程控制台窗口（否则每次 adb 调用都会闪黑框）
CREATE_NO_WINDOW = 0x08000000

_DIAG = os.path.join(os.environ.get("TEMP", "."), "xiaoji_adb_diag.txt")


def _diag(msg):
    """临时诊断：adb 调用异常/非零返回写文件（排查打包后截图失败）。"""
    try:
        with open(_DIAG, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%H:%M:%S"), msg))
    except Exception:
        pass


def _hidden_kwargs():
    if os.name != "nt":
        return {}
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0
    return {"creationflags": CREATE_NO_WINDOW, "startupinfo": si}


_DEEP_DIAG_DONE = [False]


def _deep_diag(bad_cmd):
    """首次出现「非零返回且无任何输出」时做一次性深层诊断。

    正常 adb 失败会往 stderr 写原因；rc!=0 且 out/err 全空说明子进程
    根本没跑起来（被拦截 / 环境损坏），需要在打包环境下记录进程上下文。
    """
    if _DEEP_DIAG_DONE[0]:
        return
    _DEEP_DIAG_DONE[0] = True
    adb = bad_cmd[0]
    lines = ["=== DEEP DIAG ==="]
    try:
        lines.append("exe=%r frozen=%r cwd=%r" % (sys.executable, getattr(sys, "frozen", False), os.getcwd()))
        lines.append("_MEIPASS=%r" % getattr(sys, "_MEIPASS", None))
        for k in ("PATH", "SystemRoot", "windir", "TEMP", "TMP", "ComSpec",
                  "USERPROFILE", "HOMEDRIVE", "PYTHONHOME", "PYTHONPATH"):
            lines.append("%s=%r" % (k, os.environ.get(k)))
        lines.append("adb exists=%r" % os.path.exists(adb))

        def try_run(tag, c, **kw):
            try:
                r = subprocess.run(c, capture_output=True, timeout=15, **kw)
                lines.append("%s rc=%r out=%r err=%r"
                             % (tag, r.returncode, (r.stdout or b"")[:200], (r.stderr or b"")[:300]))
            except Exception as e:
                lines.append("%s EXC %r" % (tag, e))

        # 1) 原样复现
        try_run("D1 same", bad_cmd, **_hidden_kwargs())
        # 2) 裸调用（不带 startupinfo / creationflags）
        try_run("D2 plain", bad_cmd)
        # 3) 显式干净环境（补回系统关键变量）
        env = dict(os.environ)
        env["SystemRoot"] = env.get("SystemRoot") or r"C:\Windows"
        env["windir"] = env.get("windir") or r"C:\Windows"
        env["ComSpec"] = env.get("ComSpec") or r"C:\Windows\System32\cmd.exe"
        try_run("D3 cleanenv", bad_cmd, env=env, creationflags=CREATE_NO_WINDOW)
        # 4) 走 cmd.exe 中转
        try_run("D4 cmd", '""%s" %s"' % (adb, " ".join(bad_cmd[1:])), shell=True)
        # 5) 直接跑 version（不连 server）
        try_run("D5 version", [adb, "version"], **_hidden_kwargs())
        # 6) 工作目录切到 adb 所在目录
        try_run("D6 cwd", bad_cmd, cwd=os.path.dirname(adb), **_hidden_kwargs())
    except Exception as e:
        lines.append("DIAG EXC %r" % (e,))
    lines.append("=== END DIAG ===")
    _diag("\n".join(lines))


def find_adb():
    tried = []
    for p in (DEFAULT_ADB, "adb.exe", "adb"):
        try:
            out = subprocess.run([p, "version"], capture_output=True, timeout=10,
                                 **_hidden_kwargs())
            tried.append("%s rc=%d" % (p, out.returncode))
            if out.returncode == 0:
                _diag("find_adb -> %s" % p)
                return p
        except Exception as e:
            tried.append("%s EXC %r" % (p, e))
    _diag("find_adb fallback %s | %s" % (DEFAULT_ADB, "; ".join(tried)))
    return DEFAULT_ADB


class Adb:
    def __init__(self, serial, adb_path=None):
        self.serial = serial
        # 优先走 ADB 协议直连（纯 socket）。打包环境下 adb.exe 子进程可能被系统
        # 拒绝（rc=5 且无任何输出），socket 通道不受影响且每次调用省掉进程启动开销。
        self._sock = adb_sock.AdbSock(serial)
        self._sock_ok = adb_sock.available()
        if self._sock_ok:
            self.adb_path = adb_path or DEFAULT_ADB
        else:
            self.adb_path = adb_path or find_adb()
        self._sock_miss = 0        # socket 通道连续不可用次数，超阈值就固定走子进程

    def set_serial(self, serial):
        """切换连接目标（MuMu 端口被占用时会顺延，配置里的端口会过期）。"""
        serial = str(serial or "")
        if serial == self.serial:
            return False
        self.serial = serial
        try:
            self._sock = adb_sock.AdbSock(serial)
            self._sock_ok = adb_sock.available()
        except Exception:
            self._sock_ok = False
        self._sock_miss = 0
        return True

    # ---------------- socket 通道 ----------------
    def _run_sock(self, args, timeout, binary, no_serial):
        """用 ADB 协议完成一次调用；不支持的形态返回 None 交给子进程。"""
        if not self._sock_ok or self._sock_miss >= 6:
            return None
        if not args:
            return None
        head = args[0]
        if head in ("pull", "push", "start-server", "kill-server", "forward", "reverse"):
            return None
        try:
            if head == "exec-out":
                cmd = " ".join(str(x) for x in args[1:])
                ok, data = self._sock.exec_out(cmd, timeout)
                if not ok:
                    self._sock_miss += 1
                    return None
                self._sock_miss = 0
                return (0, data if binary else data.decode("utf-8", "replace"), b"")
            if head == "shell":
                cmd = " ".join(str(x) for x in args[1:])
                ok, data = self._sock.shell(cmd, timeout)
                if not ok:
                    self._sock_miss += 1
                    return None
                self._sock_miss = 0
                return (0, data if binary else data.decode("utf-8", "replace"), b"")
            if head == "connect":
                ok = self._sock.connect_device()
                self._sock_miss = 0 if ok else self._sock_miss + 1
                return (0, "", "") if ok else (1, "", "connect failed")
            if head == "get-state":
                ok = self._sock.alive()
                self._sock_miss = 0 if ok else self._sock_miss + 1
                return (0, "device", "") if ok else (1, "", "offline")
            if head == "version":
                ver = self._sock.version()
                return (0, ver, "") if ver else None
            if head == "devices":
                ok, out = self._sock._host_query("host:devices")
                if not ok:
                    self._sock_miss += 1
                    return None
                return (0, out, "")
        except Exception:
            self._sock_miss += 1
            return None
        return None

    # ---------------- 基础 ----------------
    def run(self, args, timeout=20, binary=False, no_serial=False):
        got = self._run_sock(args, timeout, binary, no_serial)
        if got is not None:
            return got
        cmd = [self.adb_path]
        if self.serial and not no_serial:
            cmd += ["-s", self.serial]
        cmd += args
        try:
            r = subprocess.run(cmd, capture_output=True, timeout=timeout, **_hidden_kwargs())
            if r.returncode != 0:
                _diag("rc=%d %s | out=%r | err=%r"
                      % (r.returncode, " ".join(cmd),
                         (r.stdout or b"")[:300], (r.stderr or b"")[:300]))
                if not (r.stdout or b"") and not (r.stderr or b""):
                    _deep_diag(cmd)
            if binary:
                return r.returncode, r.stdout, r.stderr
            return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")
        except subprocess.TimeoutExpired:
            _diag("timeout %s" % " ".join(cmd))
            return 124, b"" if binary else "", "timeout"
        except Exception as e:
            _diag("EXC %s | %r" % (" ".join(cmd), e))
            return 1, b"" if binary else "", str(e)

    def shell(self, cmd, timeout=20):
        return self.run(["shell", cmd], timeout=timeout)

    # ---------------- 设备状态 ----------------
    def connect(self, tries=1, wait=0.0):
        """模拟器多开：127.0.0.1:端口 需要先 connect。本机 usb 序列号则忽略。

        ★ connect 是全局命令，不能带 -s（adb -s X connect X 在部分 adb 版本直接
          返回 rc=5 且无 stderr），所以这里走 no_serial。
        tries/wait：手动打开模拟器时 adb 端口可能还在初始化，允许多试几次。
        """
        if ":" in str(self.serial):
            n = max(1, int(tries or 1))
            for i in range(n):
                self.run(["connect", self.serial], timeout=10, no_serial=True)
                if self.online():
                    return True
                if i + 1 < n and wait:
                    time.sleep(wait)
            return False
        return self.online()

    def online(self):
        code, out, _ = self.run(["get-state"], timeout=8)
        return code == 0 and out.strip() == "device"

    def wm_size(self):
        """返回 (w, h)，默认 1920x1080。"""
        code, out, _ = self.shell("wm size", timeout=8)
        if code == 0:
            try:
                s = out.split(":")[-1].strip()
                w, h = s.lower().split("x")
                return int(w), int(h)
            except Exception:
                pass
        return 1920, 1080

    # ---------------- 截图 ----------------
    def screencap_png(self, timeout=12):
        code, data, err = self.run(["exec-out", "screencap", "-p"], timeout=timeout, binary=True)
        if code == 0 and data[:8] == b"\x89PNG\r\n\x1a\n":
            arr = np.frombuffer(data, np.uint8)
            img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            if img is not None and img.size:
                return img
        # 回退：先写到设备再 pull
        tmp = "/sdcard/.xiaoji_cap.png"
        code, _, _ = self.shell("screencap -p %s" % tmp, timeout=timeout)
        if code == 0:
            local = os.path.join(os.environ.get("TEMP", "."), "xiaoji_cap_%s.png" % (abs(hash(self.serial)) % (10 ** 8)))
            code, data, _ = self.run(["pull", tmp, local], timeout=timeout, binary=True)
            if code == 0:
                img = None
                try:
                    with open(local, "rb") as f:
                        img = cv2.imdecode(np.frombuffer(f.read(), np.uint8), cv2.IMREAD_COLOR)
                except Exception:
                    pass
                try:
                    os.remove(local)
                except Exception:
                    pass
                if img is not None and img.size:
                    return img
        return None

    def screencap_raw(self, timeout=12):
        code, data, err = self.run(["exec-out", "screencap"], timeout=timeout, binary=True)
        if code != 0 or len(data) < 16:
            return None
        # 16 字节头：w, h, format, colorspace（小端）
        w, h, fmt, cs = struct.unpack("<IIII", data[:16])
        if w <= 0 or h <= 0 or w * h > 8192 * 8192:
            return None
        need = w * h * 4
        body = data[16:]
        if len(body) < need:
            return None
        arr = np.frombuffer(body[:need], np.uint8).reshape(h, w, 4)
        # RGBA → BGR
        return cv2.cvtColor(arr, cv2.COLOR_RGBA2BGR)

    def screencap(self):
        img = self.screencap_png()
        if img is None:
            img = self.screencap_raw()
        return img

    # ---------------- 操作 ----------------
    def tap_px(self, x, y, timeout=10):
        code, _, _ = self.shell("input tap %d %d" % (int(x), int(y)), timeout=timeout)
        return code == 0

    def tap_norm(self, nx, ny, w, h):
        return self.tap_px(round(nx * w), round(ny * h))

    def swipe_px(self, x1, y1, x2, y2, ms=300):
        code, _, _ = self.shell("input swipe %d %d %d %d %d" % (x1, y1, x2, y2, ms))
        return code == 0

    def back(self):
        return self.shell("input keyevent 4")[0] == 0

    def home(self):
        return self.shell("input keyevent 3")[0] == 0

    def am_start(self, pkg=GAME_PKG):
        return self.shell("monkey -p %s -c android.intent.category.LAUNCHER 1" % pkg, timeout=15)[0] == 0

    def force_stop(self, pkg=GAME_PKG):
        return self.shell("am force-stop %s" % pkg, timeout=10)[0] == 0

    def pidof(self, pkg=GAME_PKG):
        code, out, _ = self.shell("pidof %s" % pkg, timeout=8)
        return code == 0 and bool(out.strip())

    def front_pkg(self):
        """当前前台包名（dumpsys window 的 mCurrentFocus，格式 pkg/Activity）。"""
        import re
        cmds = ("dumpsys window | grep mCurrentFocus",
                "dumpsys activity activities | grep -E 'mResumedActivity|topResumedActivity'")
        for cmd in cmds:
            code, out, _ = self.shell(cmd, timeout=10)
            if code != 0 or not out:
                continue
            m = re.search(r"([A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+)/[A-Za-z0-9_.$]+", out)
            if m:
                return m.group(1)
        return None

    def pull(self, remote, local, timeout=60):
        return self.run(["pull", remote, local], timeout=timeout, binary=True)[0] == 0

    def push(self, local, remote, timeout=60):
        return self.run(["push", local, remote], timeout=timeout, binary=True)[0] == 0

    # ---------------- 等待 ----------------
    def wait_boot(self, timeout=60):
        t0 = time.time()
        while time.time() - t0 < timeout:
            code, out, _ = self.shell("getprop sys.boot_completed", timeout=8)
            if code == 0 and out.strip() == "1":
                return True
            time.sleep(2)
        return False
