# -*- coding: utf-8 -*-
"""开跑前自动统一分辨率 1920×1080 回归（mumusdk.maybe_fix_resolution / ensure_resolution）。"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import types

from app.core import mumusdk  # noqa: E402


class _FakeAdb:
    def __init__(self, sizes):
        self.serial = "127.0.0.1:16416"
        self._sizes = list(sizes)
        self.set_calls = []

    def wm_size(self):
        v = self._sizes.pop(0) if len(self._sizes) > 1 else self._sizes[0]
        if isinstance(v, Exception):
            raise v
        return v

    def set_serial(self, s):
        self.serial = s
        self.set_calls.append(s)


class _FakeRun:
    def __init__(self, rc=0, out=b""):
        self.returncode = rc
        self.stdout = out
        self.calls = []

    def __call__(self, args, **kw):
        self.calls.append(list(args))
        return self


def _patch(**over):
    saved = {}
    keys = ("find_install", "_cli_path", "resolve_serial", "restart_instance",
            "subprocess", "_hidden_kwargs")
    for k in keys:
        saved[k] = getattr(mumusdk, k)
    mumusdk.find_install = over.get("find_install", lambda refresh=False: "D:/MuMu")
    mumusdk._cli_path = over.get("_cli_path", lambda install: "D:/MuMu/mumu-cli.exe")
    mumusdk.resolve_serial = over.get("resolve_serial",
                                      lambda serial, name=None, install=None, log=None: (serial, 1))
    mumusdk.restart_instance = over.get("restart_instance",
                                        lambda *a, **k: True)
    mumusdk._hidden_kwargs = lambda: {}
    return saved


def _restore(saved):
    for k, v in saved.items():
        setattr(mumusdk, k, v)


def test_already_1920x1080_no_change():
    adb = _FakeAdb([(1920, 1080)])
    logs = []
    saved = _patch()
    try:
        ok, changed = mumusdk.maybe_fix_resolution(adb, adb.serial, log=logs.append, name="饼干人2")
        assert (ok, changed) == (True, False), (ok, changed)
        assert logs == [], "已是目标分辨率不应有任何动作/日志：%r" % logs
    finally:
        _restore(saved)


def test_720p_changes_config_and_restarts():
    adb = _FakeAdb([(720, 1280), (1920, 1080)])
    logs = []
    restarts = []

    def fake_restart(serial, a, timeout=240, log=None, name=None, tag="定时重启"):
        restarts.append((serial, tag))
        return True

    saved = _patch(restart_instance=fake_restart)
    run = _FakeRun(0)
    mumusdk.subprocess = types.SimpleNamespace(run=run)
    try:
        ok, changed = mumusdk.maybe_fix_resolution(adb, adb.serial, log=logs.append, name="饼干人2")
        assert (ok, changed) == (True, True), (ok, changed)
        assert len(run.calls) == 1, run.calls
        args = run.calls[0]
        assert "setting" in args and "-v" in args, args
        kv = {args[i]: args[i + 1] for i in range(len(args) - 1)}
        assert kv.get("-k") is not None
        # 逐对检查 -k/-val：分辨率按竖屏存 1080×1920 / dpi 480（横屏 1920×1080）
        pairs = {}
        for i, a in enumerate(args):
            if a == "-k":
                pairs[args[i + 1]] = args[i + 3]
        assert pairs.get("resolution_mode") == "custom", pairs
        assert pairs.get("resolution_width.custom") == "1080", pairs
        assert pairs.get("resolution_height.custom") == "1920", pairs
        assert pairs.get("resolution_dpi.custom") == "480", pairs
        assert restarts and restarts[0][1] == "改分辨率", restarts
        assert any("当前 1280×720" in m for m in logs), logs
        assert any("已切换为 1920×1080" in m for m in logs), logs
    finally:
        _restore(saved)


def test_setting_failure_does_not_restart():
    adb = _FakeAdb([(720, 1280)])
    logs = []
    restarts = []
    saved = _patch(restart_instance=lambda *a, **k: restarts.append(1) or True)
    mumusdk.subprocess = types.SimpleNamespace(run=_FakeRun(1, b"error"))
    try:
        ok, changed = mumusdk.maybe_fix_resolution(adb, adb.serial, log=logs.append)
        assert (ok, changed) == (False, False), (ok, changed)
        assert restarts == [], "写配置失败不应重启实例"
        assert any("未能自动切换" in m for m in logs), logs
    finally:
        _restore(saved)


def test_restart_failure_keeps_going():
    adb = _FakeAdb([(720, 1280)])
    logs = []
    saved = _patch(restart_instance=lambda *a, **k: False)
    mumusdk.subprocess = types.SimpleNamespace(run=_FakeRun(0))
    try:
        ok, changed = mumusdk.maybe_fix_resolution(adb, adb.serial, log=logs.append)
        assert (ok, changed) == (False, True), (ok, changed)
        assert any("按当前分辨率继续" in m for m in logs), logs
    finally:
        _restore(saved)


def test_wm_size_error_skips():
    adb = _FakeAdb([RuntimeError("offline")])
    saved = _patch()
    try:
        ok, changed = mumusdk.maybe_fix_resolution(adb, adb.serial)
        assert (ok, changed) == (False, False), (ok, changed)
    finally:
        _restore(saved)


def test_setting_retries_once_on_transient_failure():
    """★ 2026-12-25：mumu-cli setting 偶发瞬时失败（stdout 空）→ 刷新路径重试一次。"""
    adb = _FakeAdb([(720, 1280), (1920, 1080)])
    logs = []
    restarts = []
    saved = _patch(restart_instance=lambda *a, **k: restarts.append(1) or True)
    calls = []

    class _FlakyRun:
        returncode = 0
        stdout = b"ok"
        stderr = b""

        def __call__(self, args, **kw):
            calls.append(list(args))
            if len(calls) == 1:
                self.returncode, self.stdout, self.stderr = 1, b"", b"busy"
                return self
            self.returncode, self.stdout, self.stderr = 0, b"ok", b""
            return self

    mumusdk.subprocess = types.SimpleNamespace(run=_FlakyRun())
    try:
        ok, changed = mumusdk.maybe_fix_resolution(adb, adb.serial, log=logs.append)
        assert (ok, changed) == (True, True), (ok, changed)
        assert len(calls) == 2, len(calls)
        assert any("第 1 次失败" in m and "busy" in m for m in logs), logs
        assert restarts == [1], restarts
        assert any("已切换为 1920×1080" in m for m in logs), logs
    finally:
        _restore(saved)


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items())
           if k.startswith("test_") and callable(v)]
    failed = 0
    for fn in fns:
        try:
            fn()
            print("PASS", fn.__name__)
        except Exception as e:
            failed += 1
            print("FAIL", fn.__name__, "::", e)
    print("%d/%d PASS" % (len(fns) - failed, len(fns)))
    sys.exit(1 if failed else 0)
