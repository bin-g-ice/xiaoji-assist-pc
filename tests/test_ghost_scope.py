# -*- coding: utf-8 -*-
"""隐身窗口范围回归测试（2026-12-16）。

用户：小鸡辅助把「没连接的实例」窗口也隐藏了，应该只隐藏连接上的实例。
测：
  1. mumuwindow 的范围过滤：set_scope_provider 之后只隐藏范围内句柄；
     provider 异常时不隐藏任何窗口；未注册/返回 None 维持旧行为（全部）。
  2. MainWindow._ghost_scope_hwnds：只认账号列表里 adb 在线/连接中的实例；
     不在账号列表里的 MuMu 实例窗口一律不算；名字反查兜底仍须是真实窗口。
  3. _show_only_selected：切换只显示选中时，没连接的实例窗口不被隐藏。
"""
import os
import sys
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app.core import mumuwindow as MW
from app.ui.main_window import MainWindow


class _FakeAdb:
    def __init__(self, online):
        self._online = online

    def online(self):
        return self._online


class _FakeDev:
    def __init__(self, serial, online):
        self.serial = serial
        self.adb = _FakeAdb(online)


class _FakeRunner:
    def __init__(self, serial, online, status=""):
        self.dev = _FakeDev(serial, online)
        self.status = status


def test_mumuwindow_scope():
    old_iter, old_hide, old_fn = MW._iter_instance_windows, MW._hide, MW._scope_fn
    calls = []
    MW._iter_instance_windows = lambda: [11, 22, 33]
    MW._hide = lambda hws: (calls.append(list(hws)), len(list(hws)))[1]
    try:
        MW.set_scope_provider(lambda: {22})
        assert MW._apply(False) == 1 and calls[-1] == [22], calls

        def _boom():
            raise RuntimeError("provider failed")
        MW.set_scope_provider(_boom)
        assert MW._apply(False) == 0 and calls[-1] == [], calls

        MW.set_scope_provider(lambda: set())
        assert MW._apply(False) == 0

        MW.set_scope_provider(lambda: None)
        assert MW._apply(False) == 3 and calls[-1] == [11, 22, 33]

        MW.set_scope_provider(None)
        assert MW._apply(False) == 3 and calls[-1] == [11, 22, 33]
    finally:
        MW._iter_instance_windows, MW._hide, MW._scope_fn = old_iter, old_hide, old_fn
    print("PASS mumuwindow scope")


def test_scope_hwnds():
    old_info, old_wfs = MW.instance_window_info, None
    from app.core import mumusdk
    old_wfs = mumusdk.window_for_serial
    try:
        MW.instance_window_info = lambda: [
            (101, "小鸡-1", 1001), (102, "小鸡-2", 1002), (103, "私用实例", 1003)]
        r1 = _FakeRunner("127.0.0.1:16416", True)
        r2 = _FakeRunner("127.0.0.1:16448", False)
        fake = types.SimpleNamespace(
            cfg={"instances": [
                {"id": "a", "name": "小鸡-1", "serial": "127.0.0.1:16416"},
                {"id": "b", "name": "小鸡-2", "serial": "127.0.0.1:16448"},
            ]},
            runners={"a": r1, "b": r2},
            _ghost_connecting=set(),
            _ghost_online={},
        )
        got = MainWindow._ghost_scope_hwnds(fake)
        assert got == {101}, got            # 只藏在线的那一个，私用实例 103 不碰

        # 连接中（刚拉起、adb 还没上线）→ 也要藏，否则窗口会闪
        fake._ghost_connecting = {"127.0.0.1:16448"}
        got = MainWindow._ghost_scope_hwnds(fake)
        assert got == {101, 102}, got

        # 离线账号但状态是「连接中」→ 算连接中
        r2.status = "连接中"
        fake._ghost_connecting = set()
        fake._ghost_online = {}
        got = MainWindow._ghost_scope_hwnds(fake)
        assert got == {101, 102}, got

        # ★ 2026-12-28 用户：把用户自己的「饼干人 3」也隐藏了。
        #   名字对不上窗口标题 → serial 反查结果标题若与实例名不符 → 绝不收。
        fake.cfg["instances"][0]["name"] = "改过名的卡片"
        mumusdk.window_for_serial = lambda serial, mgr=None: 101
        got = MainWindow._ghost_scope_hwnds(fake)
        assert 101 not in got, got
        # 反查落到别人的窗口（实例名是别人标题的前缀，如「饼干人」vs「饼干人 3」）→ 绝不收
        fake.cfg["instances"][0]["name"] = "饼干人"
        MW.instance_window_info = lambda: [
            (101, "饼干人 3", 1001), (102, "私用实例", 1002)]
        mumusdk.window_for_serial = lambda serial, mgr=None: 101
        got = MainWindow._ghost_scope_hwnds(fake)
        assert got == set(), got
        # 反查结果标题与实例名一致（去空格）→ 收
        fake.cfg["instances"][0]["name"] = "饼干人 3"
        got = MainWindow._ghost_scope_hwnds(fake)
        assert got == {101}, got
        # 还原扫描表，继续测「反查句柄不在扫描结果里也不收」
        MW.instance_window_info = lambda: [
            (101, "小鸡-1", 1001), (102, "小鸡-2", 1002), (103, "私用实例", 1003)]
        fake.cfg["instances"][0]["name"] = "改过名的卡片"
        mumusdk.window_for_serial = lambda serial, mgr=None: 999
        r2.status = ""
        fake._ghost_online = {}
        r2.dev.adb._online = False
        fake.cfg["instances"] = [fake.cfg["instances"][0]]
        got = MainWindow._ghost_scope_hwnds(fake)
        assert got == set(), got           # 999 不在扫描结果里 → 绝不收
    finally:
        MW.instance_window_info = old_info
        mumusdk.window_for_serial = old_wfs
    print("PASS ghost scope hwnds")


def test_show_only_selected_touches_scope():
    old_wins, old_set = MW.instance_windows, MW.set_visible
    calls = []
    MW.instance_windows = lambda: [101, 102, 103]
    MW.set_visible = lambda h, v: (calls.append((h, v)), True)[1]
    try:
        fake = types.SimpleNamespace(
            _instance_hwnd=lambda: 101,
            _ghost_scope_hwnds=lambda: {102},   # 只有 102 是连接上的另一实例
        )
        assert MainWindow._show_only_selected(fake) is True
        assert calls == [(102, False), (101, True)], calls   # 未连接的 103 不碰
    finally:
        MW.instance_windows, MW.set_visible = old_wins, old_set
    print("PASS show_only_selected scope")


def test_instance_hwnd_title_fallback():
    """MuMu 管理器读不到时，按实例名匹配窗口标题，别误报「实例没有窗口」。"""
    from app.core import mumusdk
    old_wfs, old_info, old_show = (mumusdk.window_for_serial,
                                   MW.instance_window_info, mumusdk.show_window)
    try:
        mumusdk.window_for_serial = lambda serial, mgr=None, refresh=False: 0
        mumusdk.show_window = lambda serial, **k: 0
        MW.instance_window_info = lambda: [(777, "饼干人2", 123), (888, "饼干人", 456)]
        fake = types.SimpleNamespace(
            cfg={},
            _selected=types.SimpleNamespace(
                inst={"name": "饼干人2", "serial": "127.0.0.1:16416"}))
        assert MainWindow._instance_hwnd(fake) == 777
        fake._selected.inst["name"] = "其它实例"
        assert MainWindow._instance_hwnd(fake) == 0
    finally:
        mumusdk.window_for_serial, MW.instance_window_info, mumusdk.show_window = (
            old_wfs, old_info, old_show)
    print("PASS instance hwnd title fallback")


def test_instance_hwnd_rejects_other_instance_and_uses_cli_show_window():
    """★ 2026-12-22：切设备时「仅剩一个窗口」兜底不能再把饼干人当饼干人2；
    标题不符时拒绝复用，改由 mumu-cli show_window 按实例索引唤出本实例窗口。"""
    from app.core import mumusdk
    old_wfs, old_info, old_show = (mumusdk.window_for_serial,
                                   MW.instance_window_info, mumusdk.show_window)
    logs = []
    try:
        # 饼干人2 被隐藏后窗口变成无标题工具窗，扫描里只剩「饼干人」这一个命名窗口
        MW.instance_window_info = lambda: [(13044962, "饼干人", 1)]
        mumusdk.window_for_serial = lambda serial, mgr=None, refresh=False: 13044962
        calls = []
        mumusdk.show_window = lambda serial, **k: (calls.append(serial), 462884)[1]
        fake = types.SimpleNamespace(
            cfg={},
            detail_log=types.SimpleNamespace(appendPlainText=logs.append),
            _selected=types.SimpleNamespace(
                inst={"name": "饼干人2", "serial": "127.0.0.1:16416"}))
        assert MainWindow._instance_hwnd(fake) == 462884
        assert calls == ["127.0.0.1:16416"], calls
        assert any("不符" in s for s in logs), logs
    finally:
        mumusdk.window_for_serial, MW.instance_window_info, mumusdk.show_window = (
            old_wfs, old_info, old_show)
    print("PASS instance hwnd rejects wrong window and uses cli show_window")


def test_show_only_selected_missing_logs_diag():
    """拿不到窗口时给出 serial / adb 在线状态 / 扫到的标题，别只说「未启动」。"""
    old_wins, old_set = MW.instance_windows, MW.set_visible
    MW.instance_windows = lambda: [101]
    MW.set_visible = lambda h, v: True
    logs = []
    try:
        fake = types.SimpleNamespace(
            _instance_hwnd=lambda: 0,
            _ghost_scope_hwnds=lambda: {101},
            detail_log=types.SimpleNamespace(appendPlainText=logs.append),
            runners={"a": _FakeRunner("127.0.0.1:16416", True)},
            _selected=types.SimpleNamespace(
                inst={"id": "a", "name": "饼干人2", "serial": "127.0.0.1:16416"}),
        )
        old_info = MW.instance_window_info
        MW.instance_window_info = lambda: [(101, "饼干人2", 1)]
        assert MainWindow._show_only_selected(fake) is False
        line = logs[-1]
        assert "饼干人2" in line and "127.0.0.1:16416" in line and "adb在线=是" in line, line
        MW.instance_window_info = old_info
    finally:
        MW.instance_windows, MW.set_visible = old_wins, old_set
    print("PASS show_only_selected diagnostics")


def test_toggle_ghost_off_autoselects_account():
    """没选中账号时按「显示」应自动挑一个在线实例，而不是把开关弹回去。"""
    import app.ui.main_window as MWMod
    old_load, old_save = MWMod.settings.load, MWMod.settings.save
    MWMod.settings.load = lambda: {}
    MWMod.settings.save = lambda d: None
    logs = []

    class _Btn:
        checked = False   # QPushButton 已经在 toggled(False) 里变成未选中

        def setText(self, s):
            pass

        def blockSignals(self, b):
            pass

        def setChecked(self, b):
            self.checked = b

    card = types.SimpleNamespace(inst={"id": "a", "name": "饼干人2"})
    runner = _FakeRunner("127.0.0.1:16416", True)
    fake = types.SimpleNamespace(
        cards=[card], runners={"a": runner}, _selected=None,
        btn_ghost=_Btn(),
        detail_log=types.SimpleNamespace(appendPlainText=logs.append),
    )
    fake._select_card = lambda c: setattr(fake, "_selected", c)
    fake._show_only_selected = lambda: True
    try:
        MainWindow._toggle_ghost(fake, False)
        assert fake._selected is card, logs
        assert any("自动选中" in s for s in logs), logs
        assert not fake.btn_ghost.checked
    finally:
        MWMod.settings.load, MWMod.settings.save = old_load, old_save
    print("PASS ghost off autoselect")


def test_window_by_name_no_prefix_cross_match():
    """★ 2026-12-28：实例名「饼干人」不能子串匹配到用户自己的「饼干人 3」窗口。"""
    from app.core import mumusdk
    old_info = MW.instance_window_info
    MW.instance_window_info = lambda: [
        (101, "饼干人 3", 1), (102, "明日方舟", 2), (103, "小鸡-3 (1)", 3)]
    try:
        assert mumusdk._window_by_name("饼干人") == 0
        assert mumusdk._window_by_name("饼干人 3") == 101
        assert mumusdk._window_by_name("明日方舟") == 102
        assert mumusdk._window_by_name("小鸡-3") == 103
        MW.instance_window_info = lambda: [(104, "饼干人2", 4), (105, "饼干人-3", 5)]
        assert mumusdk._window_by_name("饼干人") == 0
        assert mumusdk._window_by_name("饼干人2") == 104
        assert mumusdk._window_by_name("饼干人-3") == 105
    finally:
        MW.instance_window_info = old_info
    print("PASS window_by_name no prefix cross match")


if __name__ == "__main__":
    test_mumuwindow_scope()
    test_scope_hwnds()
    test_show_only_selected_touches_scope()
    test_instance_hwnd_title_fallback()
    test_instance_hwnd_rejects_other_instance_and_uses_cli_show_window()
    test_show_only_selected_missing_logs_diag()
    test_toggle_ghost_off_autoselects_account()
    test_window_by_name_no_prefix_cross_match()
    print("ALL PASS")
