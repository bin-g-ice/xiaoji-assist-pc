# -*- coding: utf-8 -*-
"""用户设置：全局默认值 + 按实例(serial)独立覆盖。

老配置（settings.json 顶层的键）继续作为所有账号的默认值；
每个账号改过的键存到 accounts[serial] 里，互不干扰。
"""
import json
import os
import threading

from .paths import DATA_DIR

PATH = os.path.join(DATA_DIR, "settings.json")
DEFAULTS = {
    "wallpaper": "",
    "dev_mode": False,
    "keep_stock": 50,
    "wish_stop_done": True,
    "pass_choice": 3,
    "bounty_buy": False,
    "bounty_level": 1,
    "bounty_max_fights": 6,      # 单轮悬赏最多打几场（0 = 不限）；防止把后面任务全挤掉
    "bounty_max_minutes": 7,     # 单轮悬赏时间上限（分钟，0 = 不限）
    "yanshi_level": 0,
    "arena_mode": "all",
    "arena_rounds": 20,        # 单项「竞技场刷场」局数，0 = 不限
    "pavilion_target": "",
    "mumu_manager": "",
    "shop_items": None,
    "shop_picks": None,
    "extra_items": "",
    "task_intervals": None,
    "dev_step_shots": False,
    "ghost_window": True,      # 隐身窗口：默认隐藏 MuMu 实例窗口
    # 3周年纪念庆典三个子功能（默认全部勾选）
    "anniv_balloon": True,
    "anniv_dice": True,
    "anniv_museum": True,
}

# 这些设置跟「整个程序」有关，不按账号拆
GLOBAL_KEYS = frozenset((
    "wallpaper", "dev_mode", "dev_step_shots", "ghost_window", "mumu_manager",
))

_ctx = threading.local()


def set_scope(serial):
    """设置当前线程的作用域（serial）；'' 表示全局。"""
    _ctx.serial = str(serial) if serial else ""


def scope():
    return getattr(_ctx, "serial", "")


def _read():
    try:
        with open(PATH, "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _write(data):
    """原子写：多开实例/并发保存时避免 settings.json 被写坏导致勾选丢失。"""
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = PATH + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, PATH)
    except Exception:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass


def load(serial=None):
    """返回「全局 + 指定账号覆盖」后的完整设置。

    结果里保留 accounts 原表，方便旧代码 load() → 改字段 → save() 的写法。
    """
    disk = _read()
    data = dict(DEFAULTS)
    data.update({k: v for k, v in disk.items() if k != "accounts"})
    s = str(serial) if serial is not None else scope()
    if s:
        acc = (disk.get("accounts") or {}).get(s)
        if isinstance(acc, dict):
            data.update(acc)
    data["accounts"] = disk.get("accounts") or {}
    return data


def get(key, default=None, serial=None):
    s = str(serial) if serial is not None else scope()
    disk = _read()
    if s:
        acc = (disk.get("accounts") or {}).get(s)
        if isinstance(acc, dict) and key in acc:
            return acc[key]
    if key in disk:
        return disk[key]
    return DEFAULTS.get(key, default)


def set_value(key, value, serial=None):
    """只改一个键，写入指定账号作用域（serial 为空则写全局）。"""
    s = str(serial) if serial is not None else scope()
    disk = _read()
    if s:
        accounts = dict(disk.get("accounts") or {})
        acc = dict(accounts.get(s) or {})
        acc[key] = value
        accounts[s] = acc
        disk["accounts"] = accounts
    else:
        disk[key] = value
    _write(disk)


def save(data, serial=None):
    """兼容旧的整体保存写法，同时把账号相关的键拆到 accounts[serial]。

    - GLOBAL_KEYS 永远写顶层；
    - 账号作用域下，值不同于全局默认（或账号本来就有该键）才写入账号，
      这样「没改过的项」可以继续跟随全局默认值。
    """
    s = str(serial) if serial is not None else scope()
    disk = _read()
    accounts = dict(disk.get("accounts") or {})
    for k, v in (data.get("accounts") or {}).items():
        if isinstance(v, dict):
            accounts[k] = dict(accounts.get(k) or {}, **v)
        else:
            accounts[k] = v
    base = {k: v for k, v in disk.items() if k != "accounts"}
    for k, v in data.items():
        if k == "accounts":
            continue
        if s and k not in GLOBAL_KEYS:
            acc = dict(accounts.get(s) or {})
            glob = disk.get(k, DEFAULTS.get(k))
            if k in acc or v != glob:
                acc[k] = v
                accounts[s] = acc
        else:
            base[k] = v
    base["accounts"] = accounts
    _write(base)
