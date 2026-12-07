# -*- coding: utf-8 -*-
"""ADB 协议直连客户端（纯 socket，不依赖 adb.exe 子进程）。

背景：打包后的主程序在部分机器上创建 adb.exe 子进程会被系统拒绝
（返回码 5、stdout/stderr 全空），而 adb server 的 5037 端口本身是可连的。
这里直接按 ADB smart-socket 协议跟 server 对话，绕开子进程：

    请求 = 4 位十六进制长度 + 载荷
    应答 = OKAY / FAIL + （FAIL 时跟 4 位长度 + 原因）

覆盖：截图（exec:screencap）、点击/滑动/按键（shell:input ...）、
      前台包名（shell:dumpsys）、get-state、connect、devices、version。
pull/push 走 sync 协议较复杂，仍交给子进程路径。

本模块只负责"能做就做"：任何一步不满足就返回 None，由调用方回退。
"""
import socket
import time

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 5037
_CONNECT_TIMEOUT = 6.0
_MAX_READ = 64 * 1024 * 1024   # 单次响应上限，防异常服务端灌爆内存


def _encode(payload):
    if isinstance(payload, str):
        payload = payload.encode("utf-8")
    return ("%04x" % len(payload)).encode("ascii") + payload


class _Conn:
    """一条到 adb server 的短连接。"""

    def __init__(self, host=DEFAULT_HOST, port=DEFAULT_PORT, timeout=_CONNECT_TIMEOUT):
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.settimeout(timeout)

    def send(self, payload):
        self.sock.sendall(_encode(payload))

    def status(self):
        """读 4 字节状态字：OKAY / FAIL。"""
        buf = b""
        while len(buf) < 4:
            chunk = self.sock.recv(4 - len(buf))
            if not chunk:
                return None
            buf += chunk
        return buf

    def read_len_prefixed(self, timeout=8.0):
        """读 4 位十六进制长度 + 内容（host 服务的返回格式）。"""
        self.sock.settimeout(timeout)
        head = b""
        while len(head) < 4:
            chunk = self.sock.recv(4 - len(head))
            if not chunk:
                return None
            head += chunk
        try:
            n = int(head, 16)
        except ValueError:
            return None
        if n < 0 or n > _MAX_READ:
            return None
        body = b""
        while len(body) < n:
            chunk = self.sock.recv(min(65536, n - len(body)))
            if not chunk:
                break
            body += chunk
        return body

    def read_all(self, timeout=15.0):
        """读到对端关闭（exec/shell 的输出方式）。"""
        self.sock.settimeout(timeout)
        chunks = []
        total = 0
        while True:
            try:
                chunk = self.sock.recv(65536)
            except socket.timeout:
                break
            except OSError:
                break
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
            if total > _MAX_READ:
                break
        return b"".join(chunks)

    def close(self):
        try:
            self.sock.close()
        except Exception:
            pass


class AdbSock:
    """按 adb serial 直连 server；接口与 adb.Adb 的 run() 对齐。"""

    def __init__(self, serial, host=DEFAULT_HOST, port=DEFAULT_PORT):
        self.serial = str(serial)
        self.host = host
        self.port = port
        self._down_until = 0.0     # 连续失败后短暂熔断，避免每次调用都等超时
        self.last_error = ""

    # ---------------- 底层 ----------------
    def _open(self):
        if time.time() < self._down_until:
            raise OSError("adb socket 熔断中：%s" % self.last_error)
        return _Conn(self.host, self.port)

    def _fail(self, why):
        self.last_error = why
        self._down_until = time.time() + 3.0
        return None

    def _host_query(self, payload, timeout=8.0):
        """host:xxx 服务：返回 (ok, text)。"""
        conn = None
        try:
            conn = self._open()
            conn.send(payload)
            st = conn.status()
            if st != b"OKAY":
                if st == b"FAIL":
                    conn.read_len_prefixed(timeout)
                self._fail("%s -> %r" % (payload, st))
                return False, ""
            body = conn.read_len_prefixed(timeout)
            return True, (body or b"").decode("utf-8", "replace")
        except Exception as e:
            self._fail("%s EXC %r" % (payload, e))
            return False, ""
        finally:
            if conn:
                conn.close()

    def _device_exec(self, service, timeout=15.0):
        """设备级服务（exec:/shell:），返回 (ok, bytes)。"""
        conn = None
        try:
            conn = self._open()
            conn.send("host:transport:%s" % self.serial)
            st = conn.status()
            if st != b"OKAY":
                self._fail("transport %s -> %r" % (self.serial, st))
                return False, b""
            conn.send(service)
            st = conn.status()
            if st != b"OKAY":
                self._fail("%s -> %r" % (service, st))
                return False, b""
            return True, conn.read_all(timeout)
        except Exception as e:
            self._fail("%s EXC %r" % (service, e))
            return False, b""
        finally:
            if conn:
                conn.close()

    # ---------------- 对外 ----------------
    def alive(self):
        """server 在且目标设备 online。"""
        # 正确服务名是 host-serial:<serial>:get-state；host:get-state:<serial> 不合法
        ok, out = self._host_query("host-serial:%s:get-state" % self.serial)
        if ok:
            return out.strip() == "device"
        # 老版本 server 不支持时退回 devices 列表解析
        ok, out = self._host_query("host:devices")
        if not ok:
            return False
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[0] == self.serial:
                return parts[1] == "device"
        return False

    def connect_device(self):
        ok, out = self._host_query("host:connect:%s" % self.serial, timeout=10.0)
        return ok and "connected" in out.lower()

    def shell(self, cmd, timeout=15.0):
        return self._device_exec("shell:%s" % cmd, timeout)

    def exec_out(self, cmd, timeout=15.0):
        """二进制安全（不过 PTY，无 \\r\\n 转换）。"""
        return self._device_exec("exec:%s" % cmd, timeout)

    def version(self):
        ok, out = self._host_query("host:version")
        return out.strip() if ok else ""


def available(host=DEFAULT_HOST, port=DEFAULT_PORT):
    """server 端口是否可连（用于决定是否启用 socket 通道）。"""
    try:
        conn = socket.create_connection((host, port), timeout=2.0)
        conn.close()
        return True
    except Exception:
        return False
