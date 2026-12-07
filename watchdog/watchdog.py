# -*- coding: utf-8 -*-
"""小鸡辅助 Windows 看门狗（独立小工具，不依赖 PC 面板）。

模拟器里的 Android 重启 / 应用被系统清理后，游戏和辅助都不会自己起来。
本工具每 N 秒通过 adb 检查一次，发现不在就自动拉起：
  - 辅助 com.xiaoji.app 不在 → 先写 guard_resume.flag（root），再 am start；
    辅助启动后看到标记会自动继续挂机（需要辅助版本含守护/标记逻辑）。
  - 游戏 com.tencent.cookie 不在 → monkey 拉起。
日志：同目录 watchdog.log（超过 2MB 自动轮转为 .1）。
配置：同目录 watchdog.json（首次运行自动生成）。
  devices 为空时自动从 mumu-cli 读取运行中实例端口，读不到则扫描常见端口。
"""
import json
import os
import subprocess
import sys
import time

APP_PKG = "com.xiaoji.app"
APP_ACT = "com.laobgg.app.SplashActivity"
GAME_PKG = "com.tencent.cookie"
FLAG_PATH = "/data/user/0/com.xiaoji.app/files/project/guard_resume.flag"
CREATE_NO_WINDOW = 0x08000000

FROZEN = bool(getattr(sys, "frozen", False))
BASE = os.path.dirname(os.path.abspath(sys.executable if FROZEN else __file__))
LOG_PATH = os.path.join(BASE, "watchdog.log")
CFG_PATH = os.path.join(BASE, "watchdog.json")

DEFAULT_CFG = {
    "interval": 45,
    "adb_path": "",
    "devices": [],
    "check_app": True,
    "check_game": True,
}

_quiet = False


def log(msg):
    line = "%s  %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    if not _quiet or FROZEN is False:
        try:
            print(line, flush=True)
        except Exception:
            pass
    try:
        if os.path.isfile(LOG_PATH) and os.path.getsize(LOG_PATH) > 2 * 1024 * 1024:
            try:
                os.replace(LOG_PATH, LOG_PATH + ".1")
            except OSError:
                pass
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def _hidden_kwargs():
    if os.name != "nt":
        return {}
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0
    return {"creationflags": CREATE_NO_WINDOW, "startupinfo": si}


def load_cfg():
    cfg = dict(DEFAULT_CFG)
    if os.path.isfile(CFG_PATH):
        try:
            with open(CFG_PATH, "r", encoding="utf-8") as f:
                cfg.update(json.load(f))
        except Exception as e:
            log("配置文件读取失败：%s" % e)
    else:
        try:
            with open(CFG_PATH, "w", encoding="utf-8") as f:
                json.dump(DEFAULT_CFG, f, ensure_ascii=False, indent=2)
            log("已生成默认配置 watchdog.json（devices 为空 = 自动发现）")
        except Exception:
            pass
    return cfg


def find_adb(cfg):
    cands = [str(cfg.get("adb_path") or "").strip().strip('"')]
    env_root = os.environ.get("MUMU_INSTALL", "").strip().strip('"')
    if env_root:
        cands.append(os.path.join(env_root, "nx_main", "adb.exe"))
    if os.name == "nt":
        try:
            import winreg
            for key in (r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\MuMuPlayer-12.0",
                        r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\MuMuPlayer-12.0"):
                try:
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as k:
                        v = str(winreg.QueryValueEx(k, "UninstallString")[0]).strip('"')
                        low = v.lower()
                        root = v[:low.rfind("\\uninstall.exe")] if "\\uninstall.exe" in low else os.path.dirname(v)
                        cands.append(os.path.join(root, "nx_main", "adb.exe"))
                        cands.append(os.path.join(root, "shell", "adb.exe"))
                except Exception:
                    pass
        except Exception:
            pass
        for drive in "CDEFG":
            for sub in (r"MuMuPlayer", r"Netease\MuMuPlayer-12.0",
                        r"Program Files\Netease\MuMuPlayer-12.0"):
                cands.append("%s:\\%s\\nx_main\\adb.exe" % (drive, sub))
    for p in cands:
        if p and os.path.isfile(p):
            return p
    return "adb.exe"


def discover_devices(adb_path, cfg):
    """返回 [{"name": ..., "serial": ...}]。优先 mumu-cli info 的 adb_port。"""
    devices = cfg.get("devices") or []
    out = []
    for d in devices:
        serial = str(d.get("serial") or "").strip()
        if serial:
            out.append({"name": str(d.get("name") or serial), "serial": serial})
    if out:
        return out
    cli = os.path.join(os.path.dirname(adb_path), "mumu-cli.exe")
    if not os.path.isfile(cli):
        cli = os.path.join(os.path.dirname(adb_path), "MuMuManager.exe")
    if os.path.isfile(cli):
        try:
            r = subprocess.run([cli, "info", "-v", "all"], capture_output=True,
                               timeout=15, **_hidden_kwargs())
            data = json.loads(r.stdout.decode("utf-8", "replace") or "{}")
            rows = data.values() if isinstance(data, dict) else (data or [])
            for d in rows:
                try:
                    port = d.get("adb_port")
                    if port is None:
                        port = 16384 + int(d.get("index")) * 32
                    out.append({"name": "%s(实例%s)" % (d.get("name") or "MuMu", d.get("index")),
                                "serial": "127.0.0.1:%d" % int(port)})
                except Exception:
                    continue
        except Exception as e:
            log("mumu-cli 读取实例失败：%s" % e)
    if out:
        return out
    # 兜底：扫描 MuMu 常见端口（16384 起，每实例 +32）
    return [{"name": "端口 %d" % p, "serial": "127.0.0.1:%d" % p}
            for p in range(16384, 16641, 32)]


class Adb:
    def __init__(self, path, serial):
        self.path = path
        self.serial = serial

    def run(self, args, timeout=15):
        try:
            r = subprocess.run([self.path, "-s", self.serial] + args,
                               capture_output=True, timeout=timeout, **_hidden_kwargs())
            return (r.returncode,
                    r.stdout.decode("utf-8", "replace"),
                    r.stderr.decode("utf-8", "replace"))
        except Exception:
            return 1, "", ""

    def shell(self, cmd, timeout=15):
        return self.run(["shell", cmd], timeout=timeout)

    def connect(self):
        self.run(["connect", self.serial], timeout=8)

    def online(self):
        code, out, _ = self.run(["get-state"], timeout=8)
        return code == 0 and out.strip() == "device"

    def pidof(self, pkg):
        code, out, _ = self.shell("pidof %s" % pkg, timeout=10)
        return code == 0 and bool(out.strip())


def write_resume_flag(adb):
    """写 guard_resume.flag：辅助启动块看到它会自动继续挂机。"""
    code, out, _ = adb.shell("id", timeout=8)
    if "uid=0" in out:
        code, _, _ = adb.shell("echo 1 > %s" % FLAG_PATH, timeout=8)
        return code == 0
    code, _, _ = adb.shell('su -c "echo 1 > %s"' % FLAG_PATH, timeout=10)
    if code == 0:
        return True
    # 没有 root 也尝试直接写（部分 MuMu adb 是 shell 但目录可写）
    return adb.shell("echo 1 > %s" % FLAG_PATH, timeout=8)[0] == 0


def start_app(adb):
    return adb.shell("am start -n %s/%s" % (APP_PKG, APP_ACT), timeout=20)[0] == 0


def start_game(adb):
    return adb.shell("monkey -p %s -c android.intent.category.LAUNCHER 1" % GAME_PKG,
                     timeout=20)[0] == 0


def check_once(adb_path, devices, cfg):
    for dev in devices:
        serial = dev["serial"]
        adb = Adb(adb_path, serial)
        adb.connect()
        if not adb.online():
            continue
        name = dev.get("name") or serial
        if cfg.get("check_app", True) and not adb.pidof(APP_PKG):
            log("[%s] 辅助不在 → 写自动恢复标记并拉起" % name)
            flag_ok = write_resume_flag(adb)
            ok = start_app(adb)
            log("[%s] 拉起辅助：%s（自动恢复标记：%s）"
                % (name, "已发送" if ok else "失败", "已写" if flag_ok else "失败"))
            if ok:
                time.sleep(8)
        if cfg.get("check_game", True) and not adb.pidof(GAME_PKG):
            log("[%s] 游戏不在 → 拉起游戏" % name)
            ok = start_game(adb)
            log("[%s] 拉起游戏：%s" % (name, "已发送" if ok else "失败"))
            if ok:
                time.sleep(4)


def _single_instance():
    if os.name != "nt":
        return True
    try:
        import ctypes
        ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\XiaojiWatchdog")
        return ctypes.windll.kernel32.GetLastError() != 183  # ERROR_ALREADY_EXISTS
    except Exception:
        return True


def main():
    global _quiet
    _quiet = FROZEN
    if not _single_instance():
        log("已有一个看门狗在运行，退出")
        return 0
    cfg = load_cfg()
    adb_path = find_adb(cfg)
    interval = max(15, int(cfg.get("interval") or 45))
    log("看门狗启动：adb=%s，间隔 %d 秒，配置 %s" % (adb_path, interval, CFG_PATH))
    if not os.path.isfile(adb_path) and adb_path != "adb.exe":
        log("警告：找不到 adb.exe，请编辑 watchdog.json 的 adb_path")
    devices = discover_devices(adb_path, cfg)
    log("监控设备：%s" % ", ".join(d["serial"] for d in devices))
    while True:
        try:
            if not (cfg.get("devices") or []):
                # 自动发现模式：模拟器后启动/新多开也能纳入监控
                discovered = discover_devices(adb_path, cfg)
                if discovered:
                    devices = discovered
            check_once(adb_path, devices, cfg)
        except Exception as e:
            log("检查异常：%s" % e)
        time.sleep(interval)


def run_test():
    """--test：检查一轮并把结果打印到控制台。"""
    cfg = load_cfg()
    adb_path = find_adb(cfg)
    devices = discover_devices(adb_path, cfg)
    log("adb=%s" % adb_path)
    log("设备=%s" % ", ".join(d["serial"] for d in devices))
    check_once(adb_path, devices, cfg)
    log("测试完成（结果见上）")
    return 0


if __name__ == "__main__":
    if "--test" in sys.argv:
        _quiet = False
        raise SystemExit(run_test())
    raise SystemExit(main())
