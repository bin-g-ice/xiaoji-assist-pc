# -*- coding: utf-8 -*-
"""配置与每日状态存储（data/config.json / data/state_<serial>.json）。"""
import json
import os
import threading

from .core.paths import ADB_BUNDLED, DATA_DIR
from .core import paths as _paths

CONFIG_PATH = os.path.join(DATA_DIR, "config.json")

# 任务顺序与 APK 版主.js TASKS 对齐
TASK_ORDER = [
    ("production", "生产"),
    # ★ 2026-12-28 用户：赠送礼物 / 领取免费奖励 / 王国通行证 / 梦幻繁星岛
    #   合并为一个「日常签到任务」，四个模块作为它的子功能分别勾选；0 点换日。
    ("daily_checkin", "日常签到任务"),
    ("wish", "许愿树"),
    ("balloon", "热气球"),
    ("train", "熊熊果冻列车"),
    ("trade", "海上贸易中心"),
    ("arena", "王国竞技场"),
    ("chaos", "怪物大骚动"),
    ("lab", "糖糖地精研究室"),
    ("pavilion", "相约之亭"),
    ("bounty", "每日悬赏"),
    ("mine", "矿山"),
    ("daily_hook", "绿钩日常"),
    ("soda", "收泉池"),
    ("guide", "王国向导"),
    ("farm", "刷图·世界探险"),
    ("plaza", "广场挂机"),
    # ★ 2026-12-20 用户：赛季活动统一放在最后做（TASK_ORDER 末尾 = 调度最低优先级）
    ("star_tower", "共鸣星星塔"),
    ("guardian_battle", "守护之战"),
    ("candy_arena", "糖果擂台赛"),
    ("yanshi", "实证战场"),
    ("rift_guardian", "裂隙守护者"),
    # ★ 2026-12-23 用户：蛋糕犬大集合（每日 10:00-12:00、22:00-24:00 开放；
    #   开放时段调度排最前，见 runner._task_due / run_order）
    ("dog_party", "蛋糕犬大集合"),
    # ★ 2026-12-24 用户：3周年纪念庆典（热气球/幸运骰子/纪念展三个子功能可勾选）
    ("anniversary", "周年庆典"),
]

# 单项功能（不在日常任务列表里，只能从账号页「单项」按钮单独运行）
SOLO_KEYS = ["push"]

DEFAULT_CONFIG = {
    # 优先用随程序分发的 adb（安装目录\adb），没有才回落到系统 SDK
    "adb_path": ADB_BUNDLED or r"C:\Android\Sdk\platform-tools\adb.exe",
    "cycle_interval": 600,
    "instances": [
        {
            "name": "MuMu-1",
            "serial": "127.0.0.1:16448",
            "enabled": True,
            "tasks": [k for k, _ in TASK_ORDER],
        }
    ],
}

_lock = threading.Lock()


def load_config():
    os.makedirs(DATA_DIR, exist_ok=True)
    if not os.path.exists(CONFIG_PATH):
        save_config(DEFAULT_CONFIG)
        return json.loads(json.dumps(DEFAULT_CONFIG))
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg = json.load(f)
    except Exception:
        cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    cfg.setdefault("adb_path", DEFAULT_CONFIG["adb_path"])
    # 自带 adb 存在时无条件用它：程序内容是自己的，不该指向 C 盘 SDK
    try:
        bundled = _paths._find_bundled_adb() or ADB_BUNDLED
    except Exception:
        bundled = ADB_BUNDLED
    if bundled and cfg.get("adb_path") != bundled:
        cfg["adb_path"] = bundled
        try:
            save_config(cfg)
        except Exception:
            pass
    cfg.setdefault("cycle_interval", 600)
    cfg.setdefault("instances", [])
    try:
        if ensure_new_tasks(cfg):
            save_config(cfg)
    except Exception:
        pass
    try:
        if migrate_daily_checkin(cfg):
            save_config(cfg)
    except Exception:
        pass
    return cfg


# 合并进「日常签到任务」的旧任务 key
OLD_CHECKIN_KEYS = ("gift", "freereward", "pass", "star")


def migrate_daily_checkin(cfg):
    """把老配置里的四个签到任务合并成 daily_checkin（幂等，0 点换日）。

    老任务原本没勾选的，对应子功能分组按账号写成关闭，保留用户原意。
    """
    from .core import features, settings
    changed = False
    added = cfg.setdefault("added_tasks", [])
    for inst in cfg.get("instances") or []:
        ts = inst.setdefault("tasks", [])
        old = [k for k in OLD_CHECKIN_KEYS if k in ts]
        if not old:
            continue
        idx = min(ts.index(k) for k in old)
        before = set(ts)
        ts[:] = [k for k in ts if k not in OLD_CHECKIN_KEYS]
        if "daily_checkin" not in ts:
            ts.insert(idx, "daily_checkin")
        serial = str(inst.get("serial") or "")
        if serial:
            for k in OLD_CHECKIN_KEYS:
                if k not in before:
                    for it in features.items(k):
                        settings.set_value(
                            features.setting_key(k, it["key"]), False, serial=serial)
        changed = True
    if "daily_checkin" not in added:
        added.append("daily_checkin")
        changed = True
    return changed


# 新增任务：老配置里的实例 tasks 列表不含新 key，首次加载时默认补上（只补一次，
# 之后用户手动关掉不会被再次打开）。
NEW_DEFAULT_TASKS = ["star_tower", "candy_arena", "yanshi", "rift_guardian", "dog_party",
                     "anniversary", "guardian_battle"]


def ensure_new_tasks(cfg):
    """把新任务 key 补进各实例 tasks（幂等，靠 cfg["added_tasks"] 记账）。"""
    added = cfg.setdefault("added_tasks", [])
    valid = {k for k, _ in TASK_ORDER}
    changed = False
    for k in NEW_DEFAULT_TASKS:
        if k in added or k not in valid:
            continue
        for inst in cfg.get("instances") or []:
            ts = inst.setdefault("tasks", [])
            if k not in ts:
                ts.append(k)
        added.append(k)
        changed = True
    return changed


def save_config(cfg):
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CONFIG_PATH)


class DailyState:
    """每设备每日完成标记（王国通行证等 daily 任务）。"""

    def __init__(self, serial):
        safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in serial)
        self.path = os.path.join(DATA_DIR, "state_%s.json" % safe)
        self._data = {}
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                self._data = json.load(f)
        except Exception:
            self._data = {}

    @staticmethod
    def _day_key(offset_hours=0):
        import datetime
        d = datetime.datetime.now() - datetime.timedelta(hours=offset_hours or 0)
        return d.strftime("%Y%m%d")

    def is_done_today(self, key, offset_hours=0):
        return str(self._data.get(key, "")) == self._day_key(offset_hours)

    def mark_today(self, key, offset_hours=0):
        self._data[key] = self._day_key(offset_hours)
        self.save()

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(self._data, f, ensure_ascii=False, indent=2)
        except Exception:
            pass
