# -*- coding: utf-8 -*-
"""2026-12-22 回归：定时重启找不到 MuMu 目录时不能把任务卡死。"""
import os
import sys
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app.core import mumusdk
from app.core import runner as R


def test_candidate_includes_mumu_player12():
    assert r"D:\MuMu Player 12" in mumusdk._INSTALL_CANDIDATES
    print("PASS candidate includes D:\\MuMu Player 12")


def test_from_drives_fallback():
    old_listdir, old_valid = os.listdir, mumusdk._valid_install
    try:
        os.listdir = lambda root: ["MuMu Player 12", "Python311", "mumu-edge"] \
            if str(root).lower().startswith("d:") else []
        mumusdk._valid_install = lambda p: str(p).endswith("MuMu Player 12")
        got = mumusdk._from_drives(roots=["D:\\"])
        assert got.endswith("MuMu Player 12"), got
    finally:
        os.listdir, mumusdk._valid_install = old_listdir, old_valid
    print("PASS drive scan fallback")


def test_restart_gives_up_after_three_failures():
    old_restart = R.mumusdk.restart_instance
    logs = []
    fake = types.SimpleNamespace(
        _boot_at=time.time() - R.RESTART_EVERY_SEC - 1,
        _restart_fail=0,
        name="饼干人2",
        dev=types.SimpleNamespace(
            serial="127.0.0.1:16448",
            adb=types.SimpleNamespace(wm_size=lambda: (1920, 1080)),
            ensure_game=lambda: True,
        ),
        status="",
        log=logs.append,
        _save_boot_at=lambda ts: None,
        _settle=lambda: None,
        _sleep_break=lambda s: None,
    )
    R.mumusdk.restart_instance = lambda *a, **k: False
    try:
        assert R.InstanceRunner._scheduled_restart(fake) is True
        assert fake.status == "定时重启模拟器"
        fake._boot_at = time.time() - R.RESTART_EVERY_SEC - 1
        assert R.InstanceRunner._scheduled_restart(fake) is True
        fake._boot_at = time.time() - R.RESTART_EVERY_SEC - 1
        assert R.InstanceRunner._scheduled_restart(fake) is False   # 放弃本轮，继续任务
        assert fake.status == "运行中", fake.status
        assert any("放弃本轮" in s for s in logs), logs
        assert any("第 2/3 次" in s for s in logs), logs
    finally:
        R.mumusdk.restart_instance = old_restart
    print("PASS restart retry cap")


def test_restart_success_resets_counter():
    old_restart = R.mumusdk.restart_instance
    logs = []
    fake = types.SimpleNamespace(
        _boot_at=time.time() - R.RESTART_EVERY_SEC - 1,
        _restart_fail=2,
        name="饼干人2",
        dev=types.SimpleNamespace(
            serial="127.0.0.1:16448",
            adb=types.SimpleNamespace(wm_size=lambda: (1920, 1080)),
            ensure_game=lambda: True,
        ),
        status="",
        log=logs.append,
        _save_boot_at=lambda ts: None,
        _settle=lambda: None,
        _sleep_break=lambda s: None,
    )
    R.mumusdk.restart_instance = lambda *a, **k: True
    try:
        assert R.InstanceRunner._scheduled_restart(fake) is True
        assert fake._restart_fail == 0 and fake.status == "运行中"
    finally:
        R.mumusdk.restart_instance = old_restart
    print("PASS restart success resets counter")


if __name__ == "__main__":
    test_candidate_includes_mumu_player12()
    test_from_drives_fallback()
    test_restart_gives_up_after_three_failures()
    test_restart_success_resets_counter()
    print("ALL PASS")
