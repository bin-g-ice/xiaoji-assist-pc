# -*- coding: utf-8 -*-
"""游戏坐标配置（res/game.json，由 APK res/config.json 同步而来）。"""
import json
import os

from .vision import RES_DIR

_cache = None


def game():
    global _cache
    if _cache is None:
        with open(os.path.join(RES_DIR, "game.json"), "r", encoding="utf-8") as f:
            _cache = json.load(f)
    return _cache


def screen(name):
    g = game()
    sc = g.get("screens", {})
    if name in sc:
        return sc[name]
    # ★ 部分店铺（beads_shop）在 game.json 顶层，不在 screens 里。
    #   只查 screens 会读空，导致 cells=None、采集判「空」直接退出。
    return g.get(name, {})


def btn(name, key, default=None):
    return screen(name).get("buttons", {}).get(key, default)
