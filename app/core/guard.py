# -*- coding: utf-8 -*-
"""启动自检：完整性 + 授权门禁。

这个文件刻意保持很小，确保 PyArmor 试用版也能整体深度混淆。
主窗口 / runner 都是大文件、试用版无法混淆，所以真正生效的判断放这里。
"""
import hashlib
import hmac
import json
import os
import sys

from . import license

# 校验完整性清单用的静态密钥（混淆后藏在 .pyc 里）
_KEY = b"xj-guard-2026-12-18-integrity-key"
_Filenames = (
    "小鸡辅助.exe",
    "_internal/pyarmor_runtime_000000/pyarmor_runtime.pyd",
    "_internal/base_library.zip",
)


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(blk)
    return h.hexdigest()


def _base_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _integrity_path(base):
    # 打包目录里 res 会被 PyInstaller 放进 _internal/res；源码目录则直接在 res/。
    if os.path.isdir(os.path.join(base, "_internal")):
        return os.path.join(base, "_internal", "res", "integrity.json")
    return os.path.join(base, "res", "integrity.json")


def write_integrity(base_dir):
    """打包后由 build_exe.py 调用，生成带 HMAC 的完整性清单。"""
    d = {"files": {}}
    for rel in _Filenames:
        p = os.path.join(base_dir, rel.replace("/", os.sep))
        d["files"][rel] = _sha(p)
    body = json.dumps(d, sort_keys=True, separators=(",", ":")).encode("utf-8")
    d["sig"] = hmac.new(_KEY, body, hashlib.sha256).hexdigest()
    out = _integrity_path(base_dir)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, separators=(",", ":"))
    return out


def _verify_integrity():
    base = _base_dir()
    try:
        with open(_integrity_path(base), "r", encoding="utf-8") as f:
            d = json.load(f)
        sig = str(d.pop("sig") or "")
        body = json.dumps(d, sort_keys=True, separators=(",", ":")).encode("utf-8")
        if not hmac.compare_digest(sig, hmac.new(_KEY, body, hashlib.sha256).hexdigest()):
            return False
        for rel, want in (d.get("files") or {}).items():
            p = os.path.join(base, rel.replace("/", os.sep))
            if not os.path.exists(p) or _sha(p) != str(want):
                return False
        return True
    except Exception:
        return False


def allowed():
    """唯一的授权判定入口；大文件里不许自己重写这份逻辑。"""
    try:
        return bool(license.local_state().get("ok", True))
    except Exception:
        return False


def _fail(msg):
    if os.environ.get("XJ_GUARD_NO_UI", "") != "1":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, msg, "小鸡辅助", 0x10)
        except Exception:
            pass
    os._exit(2)


def verify_or_die():
    """启动自检：非打包环境直接放行，打包环境必须文件完整 + 授权有效。"""
    if not getattr(sys, "frozen", False):
        return True
    if not _verify_integrity():
        _fail("程序文件校验失败，可能已被修改。请重新下载安装。")
    if not allowed():
        _fail("授权已到期或异常，请输入卡密激活。")
    return True
