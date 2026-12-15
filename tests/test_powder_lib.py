# -*- coding: utf-8 -*-
"""粉末清单缺失回归测试（2026-12-15）。

背景：采集库里 8 种粉末 × 3 品质 = 24 条齐全，但 8x8 灰度图标指纹不看颜色，
多组粉末共用同一指纹（闪亮奇袭 / 闪亮射击 / 闪亮支援 → ico001018183c7c7e7e），
旧版「图标同指纹去重」不看名字，把后一条整条隐藏，面板上只剩 17 种粉末。

测三处：
  1. main_window._shop_lib_entries：指纹相同但名字不同 → 各自保留；
     归一化名相同（闪亮射击粉末 / 闪亮射击型粉末）或含 ico# 占位名 → 仍去重。
  2. shop_collect.sim_merge_idx：一轮扫描里图像相似但名字不同 → 不合并。
  3. 真实采集库（若本机存在）：parrot_item 的 24 条粉末全部能出现在面板里。
"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app.core import paths
from app.tasks import shop_collect as SC
from app.ui.main_window import MainWindow

POWDERS = ["%s%s型粉末" % (q, c)
           for q in ("", "闪亮", "神秘")
           for c in ("突击", "射击", "支援", "奇袭", "爆破", "防御", "恢复", "魔法")]


def _write(p, text):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)


def _entry(name, icon):
    return {"name": name, "soldout": False, "page": 0, "slot": 0,
            "x": 0.1, "y": 0.7, "icon": icon}


def test_ui_keeps_distinct_names_same_sig():
    tmp = tempfile.mkdtemp(prefix="xiaoji_powder_ui_")
    data_dir = os.path.join(tmp, "data")
    res_dir = os.path.join(tmp, "res")
    os.makedirs(res_dir, exist_ok=True)
    icons = os.path.join(data_dir, "shop_icons")
    os.makedirs(icons, exist_ok=True)
    for fn in ("a_sigico001018183c7c7e7e.png", "b_sigico001018183c7c7e7e.png",
               "c_sigico001018183c7c7e7e.png", "d_sigico001018183c7c7e7e.png"):
        _write(os.path.join(icons, fn), "x")
    stock = {"shops": {"parrot_item": {"label": "海滩", "items": [
        # 两个不同名字共用同一指纹 → 都该留在面板
        _entry("闪亮奇袭型粉末", "a_sigico001018183c7c7e7e.png"),
        _entry("闪亮射击型粉末", "b_sigico001018183c7c7e7e.png"),
        _entry("闪亮支援型粉末", "c_sigico001018183c7c7e7e.png"),
        # 归一化名相同（少一个「型」）→ 仍是一条
        _entry("闪亮奇袭粉末", "d_sigico001018183c7c7e7e.png"),
        # 占位名与真实名撞指纹 → 合并成真实名那一条
        _entry("ico#001018183c7c7e7e", "e_sigico001018183c7c7e7e.png"),
    ]}}}
    _write(os.path.join(data_dir, "shop_stock.json"),
           json.dumps(stock, ensure_ascii=False))
    _write(os.path.join(icons, "e_sigico001018183c7c7e7e.png"), "x")

    old_data, old_res, old_stock = paths.DATA_DIR, paths.RES_DIR, SC.STOCK_PATH
    paths.DATA_DIR, paths.RES_DIR = data_dir, res_dir
    SC.STOCK_PATH = os.path.join(data_dir, "shop_stock.json")
    try:
        got = [x[0] for x in MainWindow._shop_lib_entries(None, "parrot_item")]
    finally:
        paths.DATA_DIR, paths.RES_DIR, SC.STOCK_PATH = old_data, old_res, old_stock

    print("面板条目：", got)
    for nm in ("闪亮奇袭型粉末", "闪亮射击型粉末", "闪亮支援型粉末"):
        assert nm in got, "不同名字同指纹被隐藏了：%s" % nm
    assert "闪亮奇袭粉末" not in got, "归一化同名的变体没有去重"
    assert "ico#001018183c7c7e7e" not in got, "占位名没有合并成真实名"
    # 归一化同名的变体和占位名都在 groups 阶段并进「闪亮奇袭型粉末」这一条
    assert "闪亮奇袭型粉末" in got
    assert len(got) == 3, got


def test_scan_sim_merge_respects_name():
    out = [{"name": "闪亮奇袭型粉末"}, {"name": "闪亮射击型粉末"}]
    feat = [0.0] * 256
    seen_sig = [([0.0] * 256, 0), ([0.1] * 256, 1)]

    # 名字不同 → 不能合并到 0（否则「闪亮射击型粉末」的名字会覆盖掉奇袭）
    assert SC.sim_merge_idx(SC.name_key("闪亮支援型粉末"), out, seen_sig, feat, 4) == -1
    # 归一化名相同（少个「型」）→ 合并
    assert SC.sim_merge_idx(SC.name_key("闪亮奇袭粉末"), out, seen_sig, feat, 4) == 0
    # 一方没名字（OCR 没读到）→ 允许按图像合并
    assert SC.sim_merge_idx("", out, seen_sig, feat, 4) == 0
    # 图像距离不够近（与 0 差 0、与 1 差 0.1，仍然近；换一个远特征应不命中）
    assert SC.sim_merge_idx(SC.name_key("木材"), [{"name": "木材"}],
                            [([100.0] * 256, 0)], feat, 4) == -1
    print("sim_merge_idx OK")


def test_real_stock_all_powders():
    src = r"D:\小鸡辅助\data\shop_stock.json"
    if not os.path.exists(src):
        print("本机没有真实采集库，跳过真实数据检查")
        return
    with open(src, "r", encoding="utf-8") as f:
        stock = json.load(f)
    items = ((stock.get("shops") or {}).get("parrot_item") or {}).get("items") or []
    have = {SC.name_key(it.get("name")) for it in items}
    missing = [p for p in POWDERS if SC.name_key(p) not in have]
    print("采集库粉末应有 %d 种，缺 %d 种：%s" % (len(POWDERS), len(missing), missing))

    tmp = tempfile.mkdtemp(prefix="xiaoji_powder_real_")
    data_dir = os.path.join(tmp, "data")
    icons = os.path.join(data_dir, "shop_icons")
    os.makedirs(icons, exist_ok=True)
    for it in items:
        fn = str(it.get("icon") or "")
        if fn:
            _write(os.path.join(icons, fn), "x")
    _write(os.path.join(data_dir, "shop_stock.json"),
           json.dumps(stock, ensure_ascii=False))

    old_data, old_res, old_stock = paths.DATA_DIR, paths.RES_DIR, SC.STOCK_PATH
    paths.DATA_DIR, paths.RES_DIR = data_dir, os.path.join(tmp, "res")
    os.makedirs(paths.RES_DIR, exist_ok=True)
    SC.STOCK_PATH = os.path.join(data_dir, "shop_stock.json")
    try:
        got = [x[0] for x in MainWindow._shop_lib_entries(None, "parrot_item")]
    finally:
        paths.DATA_DIR, paths.RES_DIR, SC.STOCK_PATH = old_data, old_res, old_stock

    got_nk = {SC.name_key(n) for n in got}
    hidden = [p for p in POWDERS if SC.name_key(p) in have and SC.name_key(p) not in got_nk]
    print("采集库 %d 条，面板显示 %d 条；本机库里没有的粉末 %s；被面板隐藏的粉末 %s"
          % (len(items), len(got), missing, hidden))
    assert not hidden, "这些粉末在库里却被面板隐藏了：%s" % hidden


if __name__ == "__main__":
    test_scan_sim_merge_respects_name()
    test_ui_keeps_distinct_names_same_sig()
    test_real_stock_all_powders()
    print("ALL OK")
