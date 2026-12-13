# -*- coding: utf-8 -*-
"""PC 版授权：1 年试用（服务器记录防清数据重置）+ 卡密激活（服务器验证，一机一码）。

协议与手机版 lib/云同步.js 完全一致：
  GET  activate.php?action=activate&code=..&dev=..  → {ok,end,msg,server_time,sig}
  GET  activate.php?action=check&dev=..            → {ok,active,end,server_time,sig}
  GET  xiaoji.php?file=trial/<dev>.json            → {ok,data} / 404
  POST xiaoji.php?file=trial/<dev>.json  body      → {ok}

签名：
  activate: md5(code|dev|end|ACT_SECRET)
  check:    md5(dev|end|active|ACT_SECRET)
激活时长只认服务器返回的 end（带签名校验），本地不自行累加。
"""
import hashlib
import json
import os
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from .paths import DATA_DIR

API_BASE = "http://103.236.96.203:325/xiaoji.php"
ACT_BASE = "http://103.236.96.203:325/activate.php"
TOKEN = "7abae04ceca3de485fab1d73b6fba4e8f4923248c765cb8d"
ACT_SECRET = "XJ-ACT-2026-7c1e"

TRIAL_DAYS = 365
CACHE_MS = 10 * 60 * 1000          # 10 分钟内不重复请求服务器
TIME_TOLERANCE_MS = 10 * 60 * 1000  # 本地时间与服务器差超过 10 分钟 → 异常

LIC_PATH = os.path.join(DATA_DIR, "license.json")


# ---------------------------------------------------------------- 本地存储

def load():
    try:
        with open(LIC_PATH, "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def save(d):
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = LIC_PATH + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        os.replace(tmp, LIC_PATH)
    except Exception:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass


def _now_ms():
    return int(time.time() * 1000)


def _md5(s):
    return hashlib.md5(str(s).encode("utf-8")).hexdigest()


def _machine_src():
    """稳定机器码来源：Windows MachineGuid 优先，重装辅助/清 data 不会变。"""
    try:
        import winreg
        k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography")
        v, _ = winreg.QueryValueEx(k, "MachineGuid")
        winreg.CloseKey(k)
        if v:
            return str(v)
    except Exception:
        pass
    try:
        return "%s-%s" % (socket.gethostname(), uuid.getnode())
    except Exception:
        return "pc"


def _gen_dev():
    return "pc" + _md5("XJ-PC-2026|" + _machine_src())[:24]


def _dev_for(d):
    dev = str(d.get("dev") or "")
    if dev:
        return dev
    dev = _gen_dev()
    d["dev"] = dev
    return dev


def device_code():
    d = load()
    had = bool(d.get("dev"))
    dev = _dev_for(d)
    if not had:
        save(d)
    return dev


# ---------------------------------------------------------------- HTTP

def _http(method, url, body=None, timeout=8):
    data = None
    headers = {"X-Token": TOKEN}
    if body is not None:
        data = str(body).encode("utf-8")
        headers["Content-Type"] = "text/plain; charset=UTF-8"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        return e.code, ""


def _api_get(file):
    url = API_BASE + ("&" if "?" in API_BASE else "?") + \
        "file=" + urllib.parse.quote(str(file), safe="")
    st, body = _http("GET", url)
    if st == 404:
        return None
    if st != 200:
        raise RuntimeError("HTTP %d" % st)
    o = json.loads(body or "{}")
    if not o or not o.get("ok"):
        raise RuntimeError(str((o or {}).get("error") or "api error"))
    return o.get("data")


def _api_put(file, text):
    url = API_BASE + ("&" if "?" in API_BASE else "?") + \
        "file=" + urllib.parse.quote(str(file), safe="")
    st, body = _http("POST", url, text)
    if st != 200:
        raise RuntimeError("HTTP %d" % st)
    o = json.loads(body or "{}")
    if not o or not o.get("ok"):
        raise RuntimeError(str((o or {}).get("error") or "api error"))
    return True


def _check_sig(dev, end, active):
    return _md5("%s|%d|%d|%s" % (dev, int(end), 1 if active else 0, ACT_SECRET))


def _activate_sig(code, dev, end):
    return _md5("%s|%s|%d|%s" % (code, dev, int(end), ACT_SECRET))


# ---------------------------------------------------------------- 状态计算

def _make_state(d, now, time_bad=False, msg=""):
    dev = str(d.get("dev") or "")
    start = int(d.get("trial_start") or 0)
    act = int(d.get("activate_end") or 0)
    trial_end = start + TRIAL_DAYS * 24 * 3600 * 1000 if start else 0
    end = max(trial_end, act)
    left = end - now if end else 0
    mode = "unknown"
    ok = False
    if time_bad:
        mode = "error"
        msg = msg or "系统时间与服务器相差过大，请校准时间后重试"
    elif end <= 0:
        mode = "unknown"
        ok = True          # 还没同步过，先放行（启动后会立即同步）
        msg = msg or "授权状态尚未同步"
    elif left > 0:
        mode = "active" if (act > 0 and act >= trial_end) else "trial"
        ok = True
    else:
        mode = "expired"
        msg = msg or "试用已到期，请输入卡密激活"
    return {
        "ok": ok, "mode": mode, "dev": dev,
        "trial_start": start, "trial_end": trial_end,
        "activate_end": act, "end": end,
        "left_ms": max(0, left), "msg": msg,
    }


def local_state():
    """不联网的本地状态（用于启动任务前的快速门禁）。"""
    d = load()
    now = _now_ms()
    dev = _dev_for(d)
    last_seen = int(d.get("trial_last") or 0)
    time_bad = bool(last_seen and now < last_seen - TIME_TOLERANCE_MS)
    st = _make_state(d, now, time_bad=time_bad)
    st["checked"] = False
    return st


def status(force=False):
    """查询授权：试用记录 + 激活状态（10 分钟缓存，force=True 强制联网）。"""
    now = _now_ms()
    d = load()
    dev = _dev_for(d)
    cached = (not force
              and int(d.get("last_check") or 0) > 0
              and now - int(d.get("last_check") or 0) < CACHE_MS
              and bool(d.get("last_ok")))
    time_bad = False
    checked = False
    msg = ""

    if not cached:
        # ① 试用记录：服务器有就取更早的开始时间，没有就注册当前时间
        remote_start = 0
        try:
            txt = _api_get("trial/%s.json" % dev)
            if txt:
                ro = json.loads(txt) if isinstance(txt, str) else txt
                remote_start = int((ro or {}).get("start") or 0)
        except Exception:
            pass
        local_start = int(d.get("trial_start") or 0)
        if remote_start > 0:
            start = min(remote_start, local_start) if local_start > 0 else remote_start
        else:
            start = local_start if local_start > 0 else now
        if start > 0:
            d["trial_start"] = start
        if remote_start <= 0:
            try:
                _api_put("trial/%s.json" % dev,
                         json.dumps({"dev": dev, "start": start, "at": now},
                                    ensure_ascii=False))
            except Exception:
                pass

        # ② 激活状态（服务器验证 + 签名；时长只认服务器 end）
        try:
            url = ACT_BASE + "?" + urllib.parse.urlencode(
                {"action": "check", "dev": dev})
            st_code, body = _http("GET", url)
            if st_code == 200:
                o = json.loads(body or "{}")
                end = int(o.get("end") or 0)
                active = bool(o.get("active"))
                sv = int(o.get("server_time") or 0)
                if o.get("ok") and str(o.get("sig") or "").lower() == \
                        _check_sig(dev, end, active):
                    checked = True
                    if sv and abs(now - sv) > TIME_TOLERANCE_MS:
                        time_bad = True
                    else:
                        if active:
                            d["activate_end"] = max(int(d.get("activate_end") or 0), end)
                        else:
                            d["activate_end"] = 0
                else:
                    msg = "服务器授权校验失败"
        except Exception:
            pass

        # ③ 时间回拨检测
        last_seen = int(d.get("trial_last") or 0)
        if last_seen and now < last_seen - TIME_TOLERANCE_MS:
            time_bad = True
        d["trial_last"] = max(now, last_seen)
        if checked:
            d["last_check"] = now
        d["last_ok"] = checked
        save(d)
    else:
        checked = True

    st = _make_state(d, now, time_bad=time_bad, msg=msg)
    st["checked"] = checked
    st["server_time"] = 0
    return st


def activate(code):
    """提交卡密：服务器校验并绑定本机，返回的 end 必须签名正确才采纳。"""
    code = str(code or "").strip().upper()
    if not code:
        return {"ok": False, "msg": "请输入卡密"}
    dev = device_code()
    try:
        url = ACT_BASE + "?" + urllib.parse.urlencode(
            {"action": "activate", "code": code, "dev": dev})
        st_code, body = _http("GET", url)
        if st_code != 200:
            return {"ok": False, "msg": "服务器异常（%d）" % st_code}
        o = json.loads(body or "{}")
        if not o:
            return {"ok": False, "msg": "服务器返回异常"}
        end = int(o.get("end") or 0)
        if o.get("ok"):
            if str(o.get("sig") or "").lower() != _activate_sig(code, dev, end):
                return {"ok": False, "msg": "服务器校验失败，请重试"}
            d = load()
            d["activate_end"] = max(int(d.get("activate_end") or 0), end)
            d["last_check"] = _now_ms()
            d["last_ok"] = True
            save(d)
            return {"ok": True, "end": end,
                    "msg": str(o.get("msg") or "激活成功")}
        return {"ok": False, "msg": str(o.get("msg") or "激活码无效")}
    except Exception:
        return {"ok": False, "msg": "网络异常，请稍后再试"}
