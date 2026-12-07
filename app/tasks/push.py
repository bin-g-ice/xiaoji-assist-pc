# -*- coding: utf-8 -*-
"""推图：香脆世界普通难度找没满星区域 → 点未通关关卡。

2026-12-02 第一步（用户要求「先能点进去」）：
  ① 主界面 → 冒险 → 世界探险 → 区域地图 → 左下「世界地图」→ 香脆世界面板
  ② 面板每条区域横幅：「3.旅人小镇」+「普通 ⭐ 39/75」（不是 100% = 没满星）
     → 点区域标题进区域
  ③ 区域地图找未通关关卡的红色感叹号气泡（res/push_uncleared.png）
     → 点气泡下方关卡节点 → 到「准备战斗」详情页即算成功
  ④ 战斗/结算/连打下一关下一版再接；本版结束回主界面。

实测数据（2026-12-02 用户截图 1920x1080）：
  · 区域横幅标题 y=0.582 / 普通行 y=0.666（固定差 0.084）
  · 3-14 感叹号气泡中心 (0.701, 0.390)，关卡节点在气泡下方约 0.07~0.09
  · 模板 push_uncleared.png 35x78（只保留红色感叹号本体 + 描边）：
    1080p 1.00 / 720p 0.98 / 左侧UI·右侧UI·顶部·底部误匹配最高仅 0.43
"""
import math
import re
import time

from ..core import nav, ocr, vision as V
from .base import Task

ADV_BOX = (0.815, 0.855, 0.975, 0.975)
ADV_THR = 0.85

CARD_DOWN = 0.19

# 冒险抽屉「世界探险」卡片标题：白色艺术字，OCR 不稳且会误命中正文
# 「通过香脆世界探险4-1可解锁」（2026-12-02）→ 模板优先。
# push_explore.png 312x54，只含四个艺术字+黑描边。
EXPLORE_TPL = "push_explore.png"
EXPLORE_BOX = (0.02, 0.12, 0.42, 0.45)
EXPLORE_THR = 0.72

WORLD_BTN_BOX = (0.005, 0.78, 0.28, 1.00)
WORLD_BTN_TPLS = (
    ("push_world_map.png", 0.80),   # 2026-12-02 新 UI 文字紧裁 121x34：1080p 1.00 / 720p 0.89
    ("raid_world_map.png", 0.78),   # 2026-11-28 旧 UI
)

UNCLEARED_BOX = (0.04, 0.14, 0.96, 0.90)
UNCLEARED_THR = 0.80

# 已解锁关卡 = 绿色圆盘（普通难度）。圆盘下方 3 颗星：
#   满星 = 3 颗亮黄星（整条模板 push_stars_full.png 命中 >=0.85）；
#   未满星 = 灰星/少星（0 星实测 0.49）。
# 2026-12-02 用户：后面的感叹号是未开放的，不能点；优先识别星级没满的关卡。
NODE_BOX = (0.02, 0.10, 0.98, 0.92)
NODE_TPL = "push_level_node.png"
NODE_THR = 0.72
NODE_W = 79           # 1080p 绿盘模板尺寸
NODE_H = 44
STARS_TPL = "push_stars_full.png"
STARS_THR = 0.85
STARS_W = 110         # 1080p 满星整条模板尺寸
STARS_H = 34

PREP_BOX = (0.56, 0.80, 1.00, 1.00)
PREP_THR = 0.82

# 战斗准备按钮多模板：2026-12-02 实机新 UI「开始战斗」文字紧裁 169x46（1080p 1.00 / 720p 0.85）
# + 旧 UI「战斗开始」
FIGHT_START_TPLS = (
    ("raid_fight_start2.png", 0.80),
    ("raid_fight_start.png", 0.82),
)

TITLE_UP = 0.084
LEVEL_OFFSETS = (0.085, 0.130, 0.050)

# ---- 战斗相关（与 APK 刷图任务同一套实机常量 / 搜索区） ----
B_SETTLE_WIN = (0.28, 0.06, 0.72, 0.28)   # 结算页大字「胜利」
B_SETTLE_LOSE = (0.25, 0.06, 0.75, 0.30)  # 结算页「挑战失败」
B_AGAIN = (0.50, 0.80, 0.75, 0.99)        # 「再一次」
B_LEAVE = (0.72, 0.80, 0.92, 0.99)        # 「离开」
B_WARN = (0.20, 0.20, 0.80, 0.85)         # 「未装载配料」确认框
B_CONFIRM = (0.35, 0.65, 0.75, 0.92)      # 确认框绿色「确认」
B_NO_MORE = (0.30, 0.75, 0.90, 0.95)      # 勾选框「今日不再显示」
B_NEXT = (0.38, 0.80, 0.98, 0.99)         # 结算页「下一关」（有就优先点）
B_REWARD = (0.30, 0.65, 0.70, 0.85)       # 主线「王国故事」→「领取奖励」

SETTLE_TIMEOUT_S = 150                    # 单场等结算上限
MAX_LEVELS_PER_RUN = 6                    # 单次 run 最多打几关

# 本次 run 内「点了没反应」的感叹号（未开放），避免反复试探
_bubble_skip = set()
# 道具不足（清除/修复屏障的锤子 0/3 等）→ 暂停推图任务
_no_item = False

# 战斗顶部 AUTO 按钮（2026-12-02 实机）：
#   未开启 = 深色底白字；已开启 = 亮黄色高亮（采样 RGB≈250,250,83）。
#   剧情/战斗中没开才点，已开不再点（用户要求）。
AUTO_BOX = (0.575, 0.035, 0.660, 0.100)
AUTO_ON_HEX = "#fafa60"
AUTO_ON_TOL = 60

# 「点击画面继续」层（解锁困难模式等全屏动画，2026-12-02 用户截图）：
# 底部灰白字。模板 push_click_continue.png 195x33（只留文字+黑描边）；
# OCR 关键词兜底已在 _scene，模板用于 OCR 读不出时。
CONTINUE_BOX = (0.30, 0.86, 0.70, 0.99)
CONTINUE_TPL = "push_click_continue.png"
CONTINUE_THR = 0.72

# 区域满星后区域地图上的「前往区域N」浮标（2026-12-02 用户截图）：
# 点它直接进下一区域继续推图，不用回香脆世界面板重选。
# 模板 push_goto_area.png 59x38 只裁「前往」两字（数字是区域号，会变）。
GOTO_AREA_BOX = (0.28, 0.30, 0.78, 0.58)
GOTO_AREA_TPL = "push_goto_area.png"
GOTO_AREA_THR = 0.72

# 香脆世界面板左上标题「香脆世界」：白色艺术字，OCR 实测读不出
# （2026-12-02 卡在「进入香脆世界面板超时」）→ 模板兜底。
# push_world_title.png 169x49，只含四个艺术字+黑描边。
WORLD_TITLE_BOX = (0.005, 0.005, 0.25, 0.12)
WORLD_TITLE_TPL = "push_world_title.png"
WORLD_TITLE_THR = 0.72


def _txt(it):
    return re.sub(r"\s+", "", str(it.get("text") or ""))


def _hit(its, words, box=None, max_len=14):
    for it in its:
        t = _txt(it)
        if not t or len(t) > max_len:
            continue
        if box and not (box[0] <= it["cx"] <= box[2] and box[1] <= it["cy"] <= box[3]):
            continue
        for w in words:
            if w in t:
                return {"it": it, "text": t}
    return None


def _hit_exact(its, word, box=None):
    for it in its:
        t = re.sub(r"[^一-龥A-Za-z0-9]", "", str(it.get("text") or ""))
        if t != word:
            continue
        if box and not (box[0] <= it["cx"] <= box[2] and box[1] <= it["cy"] <= box[3]):
            continue
        return {"it": it, "text": t}
    return None


def _scene(dev, img):
    """当前界面：warn/settle/no_stamina/level_detail/battle_prep/loading/world/region/adventure/main/unknown。"""
    its = ocr.read_text(img)
    if _hit(its, ("未装载配料", "确定要开始战斗", "配料塔"), B_WARN, 40):
        return "warn", its
    if _hit(its, ("体力不足", "购买体力")):
        return "no_stamina", its
    # 清除/修复屏障的道具不足弹窗（用户规则：道具不足直接暂停推图）
    if _hit(its, ("以下道具不足", "道具不足")) or _hit(its, ("立即购买",), (0.35, 0.55, 0.65, 0.75)):
        return "no_item", its
    if _hit(its, ("领取奖励",), B_REWARD) or \
            (_hit(its, ("王国故事",), (0.30, 0.18, 0.80, 0.42)) and
             _hit(its, ("前往",), (0.68, 0.44, 0.92, 0.66))):
        # 任务完成面板（领取奖励）或新任务提示面板（通关3-24/前往）
        return "reward", its
    settle = bool(_hit(its, ("胜利",), B_SETTLE_WIN) or
                  _hit(its, ("失败",), B_SETTLE_LOSE) or
                  _hit(its, ("再一次",), B_AGAIN) or
                  _hit(its, ("离开",), B_LEAVE) or
                  _hit(its, ("下一关", "下个地区", "下一地区", "下一区域"), B_NEXT))
    if not settle:
        # 胜利横幅是美术字，OCR 读不出 → 模板兜底（与刷图任务一致）
        settle = V.find_tpl(img, "raid_settle_win.png", (0.30, 0.08, 0.70, 0.32), 0.75) >= 0.75
    if settle:
        return "settle", its
    # 王国升级 / 领取动画等「点击完成 / 点击画面继续」层
    if _hit(its, ("点击完成", "点击画面继续", "点击继续", "点击空白处"), None, 20):
        return "continue", its
    # 模板兜底：底部灰白字 OCR 读不出时（解锁困难模式等全屏动画，2026-12-02）
    if V.find_tpl(img, CONTINUE_TPL, CONTINUE_BOX, CONTINUE_THR) >= CONTINUE_THR:
        return "continue", its
    if _hit(its, ("准备战斗",), (0.40, 0.70, 1.00, 1.00)):
        return "level_detail", its
    # 实机按钮文字是「开始战斗」（2026-12-02 实测），刷图旧 UI 是「战斗开始」，两个都认
    if _hit(its, ("战斗开始", "开始战斗"), (0.50, 0.78, 1.00, 1.00)):
        return "battle_prep", its
    if _hit(its, ("读取中", "加载中", "下载数据", "加载画面")):
        return "loading", its
    if _hit(its, ("香脆世界",), (0.01, 0.02, 0.45, 0.13)):
        return "world", its
    # 标题是白色艺术字，OCR 不稳（2026-12-02 实测读不出）→ 模板兜底
    if V.find_tpl(img, WORLD_TITLE_TPL, WORLD_TITLE_BOX, WORLD_TITLE_THR) >= WORLD_TITLE_THR:
        return "world", its
    # 世界选择面板：「选择世界」标题在顶部 + 下方「香脆世界」条目
    if _hit_exact(its, "选择世界", (0.30, 0.10, 0.70, 0.22)) and \
            _hit(its, ("香脆世界",), (0.05, 0.30, 0.60, 0.80), 8):
        return "world_select", its
    # 当前世界地图（如野兽酵母世界）：顶部「xx世界」+ 左下「选择世界」
    top_world = any(("世界" in _txt(it) and "香脆" not in _txt(it))
                    for it in its if it["cy"] < 0.15 and it["cx"] < 0.40)
    if top_world and _hit_exact(its, "选择世界", (0.02, 0.82, 0.25, 1.00)):
        return "world_map", its
    if _hit(its, ("区域",), (0.00, 0.02, 0.40, 0.17)) or \
            _hit_exact(its, "世界地图", (0.02, 0.88, 0.22, 1.00)):
        return "region", its
    if _hit(its, ("世界探险",), (0.02, 0.08, 0.99, 0.60)) or \
            _hit(its, ("大事记",), (0.02, 0.88, 0.35, 1.00)) or \
            _hit(its, ("特别收录",), (0.55, 0.88, 1.00, 1.00)):
        return "adventure", its
    if nav.in_main(img):
        return "main", its
    return "unknown", its


def _open_adventure(dev, log):
    img = dev.cap()
    if img is None:
        return False
    p = V.find_tpl_pos(img, "btn_adv.png", ADV_BOX, ADV_THR)
    if p["score"] >= ADV_THR:
        log("点「冒险」(%.2f)" % p["score"])
        dev.tap(p["cx"], p["cy"], "模板:btn_adv")
        return True
    its = ocr.read_text(img)
    h = _hit(its, ("冒险",), (0.78, 0.88, 1.00, 1.00))
    if h:
        log("btn_adv 未命中 → 点 OCR「冒险」")
        dev.tap(h["it"]["cx"], h["it"]["cy"], "OCR:冒险")
        return True
    log("主界面没认出「冒险」入口")
    return False


def _tap_explore(dev, its, log):
    # 模板优先：标题艺术字，换页签/不同分辨率都比 OCR 稳。
    img = dev.cap()
    if img is not None:
        p = V.find_tpl_pos(img, EXPLORE_TPL, EXPLORE_BOX, EXPLORE_THR)
        if p["score"] >= EXPLORE_THR:
            x = p["cx"]
            y = min(0.74, p["cy"] + CARD_DOWN)
            log("模板命中「世界探险」卡片 (%.2f) @(%.3f,%.3f)" % (p["score"], x, y))
            dev.tap(x, y, "模板:世界探险")
            return True
    # OCR 兜底：整词优先，短词再兜（<=6 字，排除「通过香脆世界探险4-1可解锁」长行）
    box = (0.02, 0.08, 0.99, 0.60)
    h = _hit_exact(its, "世界探险", box) or _hit(its, ("世界探险",), box, 6)
    if not h:
        return False
    x = h["it"]["cx"]
    y = min(0.74, h["it"]["cy"] + CARD_DOWN)
    log("点「世界探险」卡片 @(%.3f,%.3f)" % (x, y))
    dev.tap(x, y, "OCR:世界探险卡片")
    return True


def _find_explore_by_scroll(dev, log):
    """冒险抽屉：点底部页签逐页查找「世界探险」（用户 2026-12-02：不用滑动）。"""
    tabs = (
        ("大事记", 0.130), ("全新模式", 0.290), ("全新扭蛋", 0.450),
        ("赛季", 0.600), ("成长", 0.725), ("特别收录", 0.870),
    )
    for name, tx in tabs:
        log("冒险抽屉 → 切「%s」页签查找世界探险" % name)
        dev.tap(tx, 0.945, "图色:冒险页签" + name)
        dev.sleep(1.4)
        img = dev.cap()
        if img is None:
            continue
        its = ocr.read_text(img)
        if _tap_explore(dev, its, log):
            return True
    log("冒险抽屉六个页签里都没有「世界探险」")
    return False


def _tap_world_map_button(dev, log):
    img = dev.cap()
    if img is None:
        return False
    for name, thr in WORLD_BTN_TPLS:
        p = V.find_tpl_pos(img, name, WORLD_BTN_BOX, thr)
        if p["score"] >= thr:
            log("模板命中左下「世界地图」(%.2f) @(%.3f,%.3f)"
                % (p["score"], p["cx"], p["cy"]))
            dev.tap(p["cx"], p["cy"], "模板:" + name)
            return True
    its = ocr.read_text(img)
    h = _hit_exact(its, "世界地图", WORLD_BTN_BOX)
    if h:
        # 新 UI 文字中心贴屏幕最底部 → 点文字上方 0.045 = 蓝色圆台中心
        by = max(0.80, h["it"]["cy"] - 0.045)
        log("OCR 命中左下「世界地图」→ 点文字上方 @(%.3f,%.3f)"
            % (h["it"]["cx"], by))
        dev.tap(h["it"]["cx"], by, "OCR:世界地图按钮")
        return True
    log("区域地图没认出左下「世界地图」")
    return False


def _enter_world_panel(dev, log):
    for _ in range(30):
        img = dev.cap()
        if img is None:
            dev.sleep(1.2)
            continue
        sc, its = _scene(dev, img)
        if sc == "world":
            return True
        if sc == "world_select":
            h = _hit(its, ("香脆世界",), (0.05, 0.30, 0.60, 0.80), 8)
            if not h:
                log("世界选择面板没找到「香脆世界」")
                return False
            log("世界选择 → 点「香脆世界」@(%.3f,%.3f)"
                % (h["it"]["cx"], h["it"]["cy"]))
            dev.tap(h["it"]["cx"], h["it"]["cy"], "OCR:香脆世界")
            dev.sleep(3.2)
            continue
        if sc == "world_map":
            h = _hit_exact(its, "选择世界", (0.02, 0.82, 0.25, 1.00))
            if not h:
                log("当前世界地图没认出左下「选择世界」")
                return False
            by = max(0.80, h["it"]["cy"] - 0.034)
            log("当前世界地图 → 点「选择世界」上方 @(%.3f,%.3f)"
                % (h["it"]["cx"], by))
            dev.tap(h["it"]["cx"], by, "OCR:选择世界按钮")
            dev.sleep(2.4)
            continue
        if sc == "region":
            if not _tap_world_map_button(dev, log):
                return False
            dev.sleep(2.4)
            continue
        if sc == "main":
            if not _open_adventure(dev, log):
                return False
            dev.sleep(2.6)
            continue
        if sc == "adventure":
            if not _tap_explore(dev, its, log) and not _find_explore_by_scroll(dev, log):
                log("冒险抽屉里找不到「世界探险」")
                return False
            dev.sleep(3.0)
            continue
        if sc == "continue":
            _click_continue(dev, its, log)
            dev.sleep(1.5)
            continue
        if sc == "reward":
            _click_reward(dev, its, log)
            dev.sleep(2.0)
            continue
        if sc == "settle":
            # 上一次停在结算页：先点「离开」回区域地图
            _click_leave(dev, its, log)
            dev.sleep(2.2)
            continue
        if sc == "warn":
            _confirm_warn(dev, its, log)
            continue
        if sc == "no_stamina":
            log("体力不足 → 停止推图")
            return False
        if sc in ("level_detail", "battle_prep"):
            log("当前停在关卡界面 → 先按返回键退出")
            dev.back()
            dev.sleep(2.0)
            continue
        if sc == "loading":
            dev.sleep(2.2)
            continue
        dev.sleep(1.5)
    log("进入香脆世界面板超时")
    return False


def _progress_of(nr, its):
    """候选进度：自身/同行右侧的 x/y；斜杠被 OCR 吃掉时兼容「0/84→084」。"""
    m = re.search(r"(\d+)\s*[/／\\]\s*(\d+)", _txt(nr))
    if m:
        return {"it": nr, "a": int(m.group(1)), "b": int(m.group(2))}
    for p in its:
        if abs(p["cy"] - nr["cy"]) > 0.03:
            continue
        if p["cx"] < nr["cx"] - 0.05 or p["cx"] > nr["cx"] + 0.40:
            continue
        pt = _txt(p)
        mm = re.search(r"(\d+)\s*[/／\\]\s*(\d+)", pt)
        if mm:
            return {"it": p, "a": int(mm.group(1)), "b": int(mm.group(2))}
        # 「0/84」整块被读成「084」：前导 0 + 两位 → 0/84
        pd = re.match(r"^0(\d{2})$", pt)
        if pd:
            return {"it": p, "a": 0, "b": int(pd.group(1)), "loose": True}
    return None


def _title_of(nr, its):
    """普通行上方 TITLE_UP 处的区域标题（「4.英雄大门」）。"""
    for tq in its:
        if abs(tq["cy"] - (nr["cy"] - TITLE_UP)) > 0.035:
            continue
        if not re.match(r"^\d+[.．]", _txt(tq)):
            continue
        if abs(tq["cx"] - nr["cx"]) > 0.25:
            continue
        return tq
    return None


def _consider_region(best, nr, progress, its, tried):
    title = _title_of(nr, its)
    key = _txt(title) if title else ("y%.2f" % nr["cy"])
    if key in tried:
        return best
    num = 999
    if title:
        mn = re.search(r"(\d+)", _txt(title))
        if mn:
            num = int(mn.group(1))
    if best is None or num < best["num"] or \
            (num == best["num"] and nr["cy"] < best["nr"]["cy"]):
        return {"nr": nr, "progress": progress, "title": title, "key": key, "num": num}
    return best


def _find_uncleared_region(its, tried, log=None):
    """找普通没满星的区域；返回 {nr,progress,title,key,num} 或 None。"""
    normals = [it for it in its
               if "普通" in _txt(it) and len(_txt(it)) <= 12 and it["cy"] >= 0.25]
    best = None
    diag = []
    for nr in normals:
        pr = _progress_of(nr, its)
        diag.append("%s@y%.2f%s" % (_txt(nr), nr["cy"],
                                    ("=%d/%d" % (pr["a"], pr["b"])) if pr else "=?"))
        if not pr or pr["a"] >= pr["b"]:
            continue
        best = _consider_region(best, nr, pr, its, tried)
    # 兜底：普通行没读出时，直接找 a<b 的 x/y 进度块
    # （面板上困难/大师行都是「未解锁」，不会出现 x/y），配上方标题。
    if best is None:
        for pj in its:
            if pj["cy"] < 0.25:
                continue
            mm = re.search(r"(\d+)\s*[/／\\]\s*(\d+)", _txt(pj))
            if not mm:
                continue
            a, b = int(mm.group(1)), int(mm.group(2))
            if a >= b:
                continue
            ttl = _title_of(pj, its)
            if ttl is None:
                continue
            diag.append("兜底:%s→%s" % (_txt(pj), _txt(ttl)))
            best = _consider_region(best, pj, {"it": pj, "a": a, "b": b}, its, tried)
    if log:
        log("香脆世界未满星候选：%s | 普通行 %d 个%s" % (
            ("%s（%d/%d）" % (best["key"], best["progress"]["a"], best["progress"]["b"]))
            if best else "无",
            len(normals), ("（" + "；".join(diag) + "）") if diag else ""))
    return best


def _tap_region(dev, cand, log):
    if cand["title"] is not None:
        x, y = cand["title"]["cx"], cand["title"]["cy"]
    else:
        x, y = cand["nr"]["cx"] + 0.02, cand["nr"]["cy"]
    log("点未满星区域「%s」（普通 %d/%d）@(%.3f,%.3f)" % (
        _txt(cand["title"]) if cand["title"] else "?", cand["progress"]["a"],
        cand["progress"]["b"], x, y))
    dev.tap(x, y, "OCR:未满星区域")
    return True


def _find_uncleared_icon(img):
    if img is None:
        return None
    p = V.find_tpl_pos(img, "push_uncleared.png", UNCLEARED_BOX, UNCLEARED_THR)
    return p if p["score"] >= UNCLEARED_THR else None


def _node_gray_stars(img, nx, ny):
    """绿盘下方星条区域里的灰星命中（0-2 星才有的灰星）。"""
    h, w = img.shape[:2]
    scale = min(w, h) / 1080.0
    nw = NODE_W * scale
    nh = NODE_H * scale
    left = nx * w - nw / 2.0
    top = ny * h - nh / 2.0
    x0 = max(0, int(left - 25 * scale))
    x1 = min(w, int(math.ceil(left + nw + 35 * scale)))
    y0 = max(0, int(top + nh * 0.6))
    y1 = min(h, int(math.ceil(top + nh * 2.0 + 10 * scale)))
    if x1 <= x0 or y1 <= y0:
        return []
    box = (x0 / w, y0 / h, x1 / w, y1 / h)
    return V.find_tpl_all(img, "push_star_off.png", box, 0.70, 6)


def _find_incomplete_node(img, edge_ok=False):
    """找当前屏「已解锁且星级没满」的绿色圆盘关卡，返回 {cx,cy,score} 或 None。

    ★ 2026-12-02 用户：满星关卡绝不能点（3-10 在屏幕左缘被活动图标遮挡，
      整条满星模板误判过）。改成只认「星条区域检测到灰星」——
      满星=3 黄星没有灰星；0-2 星必有灰星。
    ★ 常规判断排除屏幕边缘/被 UI 叠住的位置；蛇形扫描时 edge_ok=True 稍微放宽，
      否则关卡正好卡在屏幕边缘会被漏掉（3-17 实测）。
    """
    if img is None:
        return None
    x_min, x_max = (0.05, 0.95) if edge_ok else (0.10, 0.90)
    y_min, y_max = (0.12, 0.88) if edge_ok else (0.14, 0.86)
    hits = V.find_tpl_all(img, NODE_TPL, NODE_BOX, NODE_THR, 20)
    cands = []
    for p in hits:
        if p["cx"] < x_min or p["cx"] > x_max or p["cy"] < y_min or p["cy"] > y_max:
            continue
        if _node_gray_stars(img, p["cx"], p["cy"]):
            cands.append(p)
    if not cands:
        return None
    # 地图从上到下 = 关卡编号从小到大，先推前面的；同屏有多个时优先靠上的
    cands.sort(key=lambda p: p["cy"])
    return cands[0]


def _tap_level_node(dev, p, log):
    """点未满星绿盘关卡 → 等关卡详情/战斗准备页。"""
    log("点未满星关卡圆盘 @(%.3f,%.3f)" % (p["cx"], p["cy"]))
    dev.tap(p["cx"], p["cy"], "模板:未满星关卡")
    dev.sleep(2.0)
    img = dev.cap()
    if img is None:
        return False
    sc, _ = _scene(dev, img)
    return sc in ("level_detail", "battle_prep")


def _advance_task_dialog(dev, log, max_steps=25):
    """推进主线/镇长对话：点画面下方 → 任务完成 → 领奖 → 回区域地图。"""
    for _ in range(max_steps):
        img = dev.cap()
        if img is None:
            dev.sleep(1.2)
            continue
        sc, its = _scene(dev, img)
        if sc == "continue":
            _click_continue(dev, its, log)
            dev.sleep(1.5)
            continue
        if sc == "reward":
            _click_reward(dev, its, log)
            dev.sleep(2.0)
            continue
        if sc in ("region", "level_detail", "battle_prep"):
            # 任务完成提示可能延迟弹奖励面板：再确认一帧
            dev.sleep(1.0)
            img2 = dev.cap()
            if img2 is not None:
                sc2, its2 = _scene(dev, img2)
                if sc2 == "reward":
                    _click_reward(dev, its2, log)
                    dev.sleep(2.0)
                    continue
            return True
        if sc == "loading":
            dev.sleep(1.8)
            continue
        # 对话/剧情：优先点右上角快进按钮直接跳过
        _click_skip_story(dev, log)
        dev.sleep(1.8)
    return False


def _tap_bubble_entry(dev, b, log):
    """感叹号入口：返回 "level"（进关卡）/ "task"（任务对话已处理）/ ""（没反应）。

    3-18 这种已开放关卡：点下方 → 关卡详情；
    镇长任务：点下方 → 剧情对话 → 任务完成 → 领奖；
    3-22 未开放：点几下都留在区域地图 → 返回 ""。
    """
    for off in (0.06, 0.10, 0.13):
        x, y = b["cx"], b["cy"] + off
        dev.tap(x, y, "模板:push_uncleared")
        dev.sleep(1.8)
        img = dev.cap()
        if img is None:
            continue
        sc, _ = _scene(dev, img)
        if sc in ("level_detail", "battle_prep"):
            log("感叹号入口可进入（+%.2f）→ 已打开关卡详情" % off)
            return "level"
        if sc == "region":
            continue
        log("感叹号入口触发任务/剧情（+%.2f）→ 推进对话" % off)
        _advance_task_dialog(dev, log)
        return "task"
    _bubble_skip.add((round(b["cx"], 2), round(b["cy"], 2)))
    log("感叹号点了没反应（未开放）→ 本次跳过")
    return ""


def _find_bubble(img):
    if img is None:
        return None
    hits = V.find_tpl_all(img, "push_uncleared.png", (0.08, 0.14, 0.82, 0.86), 0.80, 6)
    if not hits:
        return None
    hits.sort(key=lambda b: b["cy"])
    for b in hits:
        if (round(b["cx"], 2), round(b["cy"], 2)) in _bubble_skip:
            continue
        return b
    return None


def _in_level_detail(dev, log):
    img = dev.cap()
    if img is None:
        return False
    p = V.find_tpl_pos(img, "raid_prepare_btn.png", PREP_BOX, PREP_THR)
    if p["score"] >= PREP_THR:
        log("模板命中「准备战斗」(%.2f) → 已进入关卡详情" % p["score"])
        return True
    if _hit(ocr.read_text(img, (0.40, 0.70, 1.00, 1.00)), ("准备战斗",)):
        log("OCR 命中「准备战斗」→ 已进入关卡详情")
        return True
    return False


def _tap_uncleared(dev, p, log):
    for off in LEVEL_OFFSETS:
        x, y = p["cx"], p["cy"] + off
        log("点未通关关卡（气泡中心 +%.3f）@(%.3f,%.3f)" % (off, x, y))
        dev.tap(x, y, "模板:push_uncleared")
        dev.sleep(1.8)
        if _in_level_detail(dev, log):
            return True
    return False


def _drag_map(dev, dx, dy, ms=650):
    # ★ 2026-12-02 实机：起点 (0.52,0.50) 经常落在角色/宝箱等不可拖动元素上，
    #   整个拖动被吞掉（3-17 永远扫不到）。改到地图空白处 (0.30,0.55)，
    #   水平拖动按方向选左右起点，避免拖出屏幕。
    sx, sy = 0.30, 0.55
    if abs(dx) >= abs(dy):
        sx = 0.30 if dx > 0 else 0.70
    dev.swipe(sx, sy, sx + dx, sy + dy, ms)


def _scan_region_map(dev, log):
    log("区域地图蛇形扫描找未满星关卡")
    # 步长 0.30 屏、5x5：比旧 4x4 更密，避免关卡正好卡在屏幕边缘被漏掉
    step_x, step_y, cols, rows = 0.30, 0.32, 5, 5
    for _ in range(3):
        _drag_map(dev, -step_x, step_y)
        dev.sleep(0.35)
    for row in range(rows):
        for _ in range(cols):
            img = dev.cap()
            p = _find_incomplete_node(img, edge_ok=True)
            if p is not None and _tap_level_node(dev, p, log):
                return True
            _drag_map(dev, step_x if row % 2 == 0 else -step_x, 0)
            dev.sleep(0.35)
        _drag_map(dev, 0, -step_y)
        dev.sleep(0.35)
    return False


def _click_prepare(dev, its, log):
    img = dev.cap()
    if img is not None:
        p = V.find_tpl_pos(img, "raid_prepare_btn.png", (0.56, 0.80, 1.00, 1.00), 0.82)
        if p["score"] >= 0.82:
            log("模板命中「准备战斗」(%.2f)" % p["score"])
            dev.tap(p["cx"], p["cy"], "模板:raid_prepare_btn")
            return True
    h = _hit(its, ("准备战斗",), (0.40, 0.70, 1.00, 1.00))
    if h:
        log("点「准备战斗」")
        dev.tap(h["it"]["cx"], h["it"]["cy"], "OCR:准备战斗")
        return True
    log("OCR/模板都没读出「准备战斗」→ 不点，等下一轮重认")
    return False


def _click_fight_start(dev, its, log):
    img = dev.cap()
    if img is not None:
        for name, thr in FIGHT_START_TPLS:
            p = V.find_tpl_pos(img, name, (0.60, 0.82, 1.00, 1.00), thr)
            if p["score"] >= thr:
                log("模板命中「开始战斗」(%.2f)" % p["score"])
                dev.tap(p["cx"], p["cy"], "模板:" + name)
                return True
    h = _hit(its, ("战斗开始", "开始战斗", "战斗开"), (0.60, 0.82, 1.00, 0.99))
    if h:
        log("点「开始战斗」")
        dev.tap(h["it"]["cx"], h["it"]["cy"], "OCR:战斗开始")
        return True
    log("OCR/模板都没读出「战斗开始」→ 不点，等下一轮重认")
    return False


def _click_leave(dev, its, log):
    h = _hit(its, ("离开",), B_LEAVE)
    if h:
        log("点「离开」")
        dev.tap(h["it"]["cx"], h["it"]["cy"], "OCR:离开")
        return True
    img = dev.cap()
    if img is not None:
        p = V.find_tpl_pos(img, "raid_leave.png", B_LEAVE, 0.82)
        if p["score"] >= 0.82:
            log("模板命中「离开」(%.2f)" % p["score"])
            dev.tap(p["cx"], p["cy"], "模板:raid_leave")
            return True
    log("OCR/模板都没有「离开」→ 不点，等下一轮重认")
    return False


def _close_no_item(dev, its, log):
    """关闭「以下道具不足 / 立即购买」弹窗（不购买）。"""
    log("道具不足 → 关闭弹窗并暂停推图")
    h = _hit(its, ("确认", "确定", "取消"), (0.30, 0.60, 0.70, 0.92))
    if h is not None:
        dev.tap(h["it"]["cx"], h["it"]["cy"], "OCR:" + h["text"])
    else:
        # ★ 2026-12-05 用户：不要盲点。先认右上 X 模板，认不出就不点
        img = dev.cap()
        p = (V.find_tpl_pos(img, "btn_close_x.png", (0.60, 0.18, 0.80, 0.34), 0.70)
             if img is not None else {"score": 0.0, "cx": 0.0, "cy": 0.0})
        if p["score"] >= 0.70:
            log("道具不足弹窗 → 模板命中右上 X(%.2f)" % p["score"])
            dev.tap(p["cx"], p["cy"], "模板:btn_close_x")
        else:
            log("道具不足弹窗 → 没认出关闭按钮 → 不点")
    dev.sleep(1.2)


def _click_skip_story(dev, log):
    """剧情界面：点右上角最右的快进按钮直接跳过（用户 2026-12-02）。"""
    img = dev.cap()
    if img is not None:
        p = V.find_tpl_pos(img, "push_skip_btn.png", (0.84, 0.02, 1.00, 0.12), 0.80)
        if p["score"] >= 0.80:
            log("剧情 → 点右上角快进按钮跳过")
            dev.tap(p["cx"], p["cy"], "模板:push_skip_btn")
            return True
    log("剧情 → 快进模板未命中 → 不点，等下一轮重认")
    return False


def _find_next_area(dev, its):
    """结算页「下个地区」：OCR 优先，文字模板兜底（实机按钮文字是「下个地区」）。"""
    h = _hit(its, ("下个地区", "下一地区", "下一区域"), B_NEXT)
    if h is not None:
        return {"cx": h["it"]["cx"], "cy": h["it"]["cy"],
                "text": h["text"], "src": "OCR:下个地区"}
    img = dev.cap()
    if img is not None:
        p = V.find_tpl_pos(img, "push_next_area.png", B_NEXT, 0.80)
        if p["score"] >= 0.80:
            return {"cx": p["cx"], "cy": p["cy"], "text": "下个地区",
                    "src": "模板:push_next_area"}
    return None


def _find_goto_area(img, its):
    """区域地图「前往区域N」浮标（区域打完出现）：模板「前往」两字 + OCR 兜底。"""
    p = V.find_tpl_pos(img, GOTO_AREA_TPL, GOTO_AREA_BOX, GOTO_AREA_THR)
    if p["score"] >= GOTO_AREA_THR:
        return {"cx": p["cx"], "cy": p["cy"], "score": p["score"], "src": "模板:前往区域"}
    h = _hit(its, ("前往区域",), GOTO_AREA_BOX)
    if h is not None:
        return {"cx": h["it"]["cx"], "cy": h["it"]["cy"], "score": 1.0, "src": "OCR:前往区域"}
    return None


def _tap_goto_area(dev, g, log):
    log("区域地图出现「前往区域」→ 进入下一区域继续推图")
    dev.tap(g["cx"], g["cy"], g["src"])
    return True


def _click_continue(dev, its, log):
    # 模板优先：底部灰白字 OCR 读不出时也能点（解锁困难模式等全屏动画）
    img = dev.cap()
    if img is not None:
        p = V.find_tpl_pos(img, CONTINUE_TPL, CONTINUE_BOX, CONTINUE_THR)
        if p["score"] >= CONTINUE_THR:
            log("模板「点击画面继续」→ 点击 (%.2f)" % p["score"])
            dev.tap(p["cx"], p["cy"], "模板:点击画面继续")
            return True
    h = _hit(its, ("点击完成", "点击画面继续", "点击继续", "点击空白处"), None, 20)
    if h is not None:
        log("点「%s」继续" % h["text"])
        dev.tap(h["it"]["cx"], h["it"]["cy"], "OCR:" + h["text"])
        return True
    # ★ 2026-12-05 用户：不要盲点。模板和 OCR 都没认出「点击继续」就不点
    log("没认出「点击画面继续」→ 不点，等下一轮重认")
    return False


def _click_reward(dev, its, log):
    """主线「王国故事」面板：有「领取奖励」就领；新任务提示（前往）就返回键关闭。"""
    h = _hit(its, ("领取奖励",), B_REWARD)
    if h is None:
        # 新任务提示面板（通关3-24 / 前往）：用户说返回键就能关掉
        log("任务面板没有「领取奖励」→ 按返回键关闭")
        dev.back()
        dev.sleep(1.2)
        return False
    img = dev.cap()
    if img is not None:
        p = V.find_tpl_pos(img, "push_claim_reward.png", B_REWARD, 0.80)
        if p["score"] >= 0.80:
            log("模板命中「领取奖励」(%.2f)" % p["score"])
            dev.tap(p["cx"], p["cy"], "模板:push_claim_reward")
            return True
    log("点「领取奖励」")
    dev.tap(h["it"]["cx"], h["it"]["cy"], "OCR:领取奖励")
    return True


def _auto_on(img):
    """AUTO 是否已开启：按钮变亮黄色（实机采样 RGB≈250,250,83）。"""
    p = V.color_point(img, AUTO_ON_HEX, AUTO_ON_TOL, AUTO_BOX)
    if not p:
        return False
    h, w = img.shape[:2]
    x0 = max(0, int(AUTO_BOX[0] * w))
    x1 = min(w, int(math.ceil(AUTO_BOX[2] * w)))
    y0 = max(0, int(AUTO_BOX[1] * h))
    y1 = min(h, int(math.ceil(AUTO_BOX[3] * h)))
    total = max(1, (x1 - x0) // 2) * max(1, (y1 - y0) // 2)
    return p["n"] >= max(50, total * 0.06)


def _click_auto_if_off(dev, log):
    """战斗剧情：AUTO 没开才点；已开启返回 False（不重复点）。"""
    img = dev.cap()
    if img is None:
        return False
    if _auto_on(img):
        log("AUTO 已开启 → 不重复点击")
        return False
    p = V.find_tpl_pos(img, "push_auto.png", AUTO_BOX, 0.80)
    if p["score"] >= 0.80:
        log("点顶部 AUTO 开自动推进 (%.2f)" % p["score"])
        dev.tap(p["cx"], p["cy"], "模板:push_auto")
        return True
    # ★ 2026-12-05 用户：不要盲点。AUTO 模板没命中就不点
    log("AUTO 模板未命中 → 不点")
    return False


def _confirm_warn(dev, its, log):
    log("出现「未装载配料」确认框 → 勾选今日不再显示并确认")
    nm = _hit(its, ("今日不再",), B_NO_MORE)
    if nm:
        bx = min(0.97, nm["it"]["cx"] + 0.065)
        dev.tap(bx, nm["it"]["cy"], "OCR:今日不再显示")
        dev.sleep(0.45)
    img = dev.cap()
    p = (V.find_tpl_pos(img, "raid_warn_confirm.png", (0.35, 0.55, 0.75, 0.85), 0.80)
         if img is not None else {"score": 0.0, "cx": 0.0, "cy": 0.0})
    if p["score"] >= 0.80:
        log("模板命中「确认」(%.2f)" % p["score"])
        dev.tap(p["cx"], p["cy"], "模板:raid_warn_confirm")
    else:
        cf = _hit(its, ("确认", "确定"), B_CONFIRM)
        if cf:
            dev.tap(cf["it"]["cx"], cf["it"]["cy"], "OCR:确认")
        else:
            # ★ 2026-12-05 用户：不要盲点。模板和 OCR 都没认出「确认」就不点
            log("模板/OCR 都没认出「确认」→ 不点，等下一轮重认")
    dev.sleep(1.2)


def _wait_after_next_area(dev, log):
    """点「下一区域」后等新区域地图 / 下一关准备页（最多约 25 秒）。"""
    for _ in range(15):
        img = dev.cap()
        if img is None:
            dev.sleep(1.2)
            continue
        sc, its = _scene(dev, img)
        if sc in ("region", "level_detail", "battle_prep"):
            return True
        if sc == "continue":
            _click_continue(dev, its, log)
            dev.sleep(1.5)
            continue
        if sc == "reward":
            _click_reward(dev, its, log)
            dev.sleep(1.5)
            continue
        if sc == "loading":
            dev.sleep(1.8)
            continue
        if sc == "unknown":
            # 通关后可能接剧情对话：点右上角快进按钮直接跳过
            _click_skip_story(dev, log)
            dev.sleep(2.0)
            continue
        if sc == "main":
            return False
        dev.sleep(1.5)
    return False


def _wait_region_map(dev, log):
    """点「离开」后等加载回到区域地图（最多约 30 秒）。失败保存现场。"""
    for _ in range(18):
        img = dev.cap()
        if img is None:
            dev.sleep(1.2)
            continue
        sc, its = _scene(dev, img)
        if sc == "region":
            return True
        if sc == "continue":
            _click_continue(dev, its, log)
            dev.sleep(1.5)
            continue
        if sc == "reward":
            # 通关后「王国故事」奖励面板：领取后才能回区域地图
            _click_reward(dev, its, log)
            dev.sleep(2.0)
            continue
        if sc == "settle":
            _click_leave(dev, its, log)
            dev.sleep(2.2)
            continue
        if sc == "loading":
            dev.sleep(1.8)
            continue
        if sc == "unknown":
            # 通关后可能接剧情对话：点右上角快进按钮直接跳过
            _click_skip_story(dev, log)
            dev.sleep(2.0)
            continue
        if sc in ("main", "world"):
            return False
        dev.sleep(1.5)
    img = dev.cap()
    if img is not None:
        log("等待区域地图超时（现场截图已保存）")
        dev.save_fail_shot("push_wait_region_fail", img)
    return False


def _fight_level(dev, log, max_battles):
    """关卡详情 → 准备战斗 → 开始战斗 → 战斗/剧情（AUTO）→ 结算页。

    结算页有「下一关」且未达上限就优先点，否则点「离开」回区域地图。
    返回 (结果, 本函数内打完场数)：结果 "ok" / "no_stamina" / "no_item" / "fail"。
    """
    global _no_item
    entered = time.time()
    standby = 0
    prep_tries = 0
    battles = 0
    counted = False
    auto_tries = 0          # 本场最多点 2 次 AUTO，避免检测不准时反复开关
    last = ""
    for _ in range(240):
        img = dev.cap()
        if img is None:
            dev.sleep(1.5)
            continue
        sc, its = _scene(dev, img)
        if sc != last:
            log("战斗：%s" % sc)
            last = sc

        if sc == "settle":
            next_area = _find_next_area(dev, its)
            nxt = _hit(its, ("下一关",), B_NEXT)
            shown = bool(next_area or nxt or _hit(its, ("再一次",), B_AGAIN) or
                         _hit(its, ("离开",), B_LEAVE))
            if not shown:
                win = _hit(its, ("胜利",), B_SETTLE_WIN)
                lose = _hit(its, ("失败",), B_SETTLE_LOSE)
                if win:
                    log("结算页 → 点「胜利」继续")
                    dev.tap(win["it"]["cx"], win["it"]["cy"], "OCR:胜利")
                elif lose:
                    log("结算页 → 点「失败」继续")
                    dev.tap(lose["it"]["cx"], lose["it"]["cy"], "OCR:失败")
                else:
                    # ★ 2026-12-05 用户：不要盲点。结算页也要认出「点击继续」才点
                    log("结算页没认出「胜利/失败/点击继续」→ 不点")
                standby += 1
                dev.sleep(1.4)
                continue
            if not counted:
                counted = True
                battles += 1
            # 2026-12-02 用户：结算页优先「下一区域」，其次「下一关」，都没有才「离开」。
            if next_area:
                log("结算页 → 点「下个地区」")
                dev.tap(next_area["cx"], next_area["cy"], next_area["src"])
                dev.sleep(3.0)
                ok = _wait_after_next_area(dev, log)
                return ("ok" if ok else "fail"), battles
            if nxt and battles < max_battles:
                log("结算页 → 点「下一关」继续（本函数第 %d 场）" % (battles + 1))
                dev.tap(nxt["it"]["cx"], nxt["it"]["cy"], "OCR:下一关")
                dev.sleep(2.5)
                counted = False
                prep_tries = 0
                entered = time.time()
                last = ""
                continue
            log("本场结束 → 点「离开」回区域地图（本次已打 %d 场）" % battles)
            _click_leave(dev, its, log)
            dev.sleep(2.5)
            return ("ok" if _wait_region_map(dev, log) else "fail"), battles

        if sc == "warn":
            _confirm_warn(dev, its, log)
            continue

        if sc == "battle_prep":
            prep_tries += 1
            if prep_tries > 12:
                log("战斗准备页点了 %d 次仍未进战斗 → 停手" % prep_tries)
                dev.save_fail_shot("push_prep_stuck", img)
                return "fail", battles
            _click_fight_start(dev, its, log)
            if prep_tries == 1:
                entered = time.time()
            dev.sleep(2.2)
            continue

        if sc == "level_detail":
            _click_prepare(dev, its, log)
            dev.sleep(2.2)
            continue

        if sc == "no_stamina":
            log("体力不足 → 停止推图")
            return "no_stamina", battles
        if sc == "no_item":
            _close_no_item(dev, its, log)
            _no_item = True
            return "no_item", battles

        if sc == "region":
            return "ok", battles

        if time.time() - entered > SETTLE_TIMEOUT_S:
            log("等结算超时（%ss），停手" % SETTLE_TIMEOUT_S)
            dev.save_fail_shot("push_settle_timeout", img)
            return "fail", battles

        # 战斗动画 / 剧情：长时间认不出时先尝试开 AUTO（已开启就不点），
        # AUTO 已开则补点画面下方推进剧情。
        standby += 1
        if standby % 10 == 0 and standby <= 60:
            clicked = False
            if auto_tries < 2:
                clicked = _click_auto_if_off(dev, log)
                if clicked:
                    auto_tries += 1
            if not clicked:
                # ★ 2026-12-05 用户：不要盲点。战斗/剧情推进必须有识别依据
                cimg = dev.cap()
                cp = (V.find_tpl_pos(cimg, CONTINUE_TPL, CONTINUE_BOX, CONTINUE_THR)
                      if cimg is not None else {"score": 0.0, "cx": 0.0, "cy": 0.0})
                if cp["score"] >= CONTINUE_THR:
                    log("连续 %d 次认不出画面 → 模板命中「点击画面继续」→ 点它" % standby)
                    dev.tap(cp["cx"], cp["cy"], "模板:点击画面继续")
                else:
                    log("连续 %d 次认不出画面，也没认出「点击画面继续」→ 不点" % standby)
        dev.sleep(1.5)
    log("战斗流程超时")
    return "fail", battles


def _enter_uncleared_level(dev, log):
    global _no_item
    last = ""
    goto_tries = 0   # 「前往区域N」最多点 2 次，防点击无效时死循环
    for _ in range(40):
        img = dev.cap()
        if img is None:
            dev.sleep(1.2)
            continue
        sc, its = _scene(dev, img)
        if sc != last:
            log("进入：%s" % sc)
            last = sc
        if sc in ("level_detail", "battle_prep"):
            return True
        if sc == "no_item":
            _close_no_item(dev, its, log)
            _no_item = True
            return False
        if sc == "continue":
            _click_continue(dev, its, log)
            dev.sleep(1.5)
            continue
        if sc == "reward":
            _click_reward(dev, its, log)
            dev.sleep(2.0)
            continue
        if sc == "region":
            # 区域已满星：地图上出现「前往区域N」浮标 → 点它进下一区域继续推图
            if goto_tries < 2:
                g = _find_goto_area(img, its)
                if g is not None:
                    goto_tries += 1
                    _tap_goto_area(dev, g, log)
                    _wait_after_next_area(dev, log)
                    continue
            p = _find_incomplete_node(img)
            if p is not None:
                if _tap_level_node(dev, p, log):
                    return True
                continue
            # 没有灰星绿盘 → 试探感叹号（已开放关卡 / 镇长类任务 / 未开放跳过）
            b = _find_bubble(img)
            if b is not None:
                r = _tap_bubble_entry(dev, b, log)
                if r == "level":
                    return True
                if r == "task":
                    continue
            if _scan_region_map(dev, log):
                return True
            log("本区域全图没有可打关卡")
            return False
        if sc == "loading":
            dev.sleep(2.0)
            continue
        if sc in ("main", "world"):
            log("没进到区域地图（%s）→ 本轮放弃" % sc)
            return False
        dev.sleep(1.5)
    log("进入区域/找关卡超时")
    return False


class PushTask(Task):
    key = "push"
    label = "推图"

    def run(self, dev):
        global _no_item
        log = dev.log
        tried = {}
        _bubble_skip.clear()
        _no_item = False

        if not nav.back_to_main(dev, max_tries=8, log=log):
            log("推图：回不到主界面，放弃")
            return False

        done = 0
        abort = False
        try:
            for round_n in range(3):
                if done >= MAX_LEVELS_PER_RUN or abort:
                    break
                if not _enter_world_panel(dev, log):
                    log("推图：进不了香脆世界面板")
                    break

                img = dev.cap()
                if img is None:
                    dev.sleep(1.5)
                    continue
                its = ocr.read_text(img)
                cand = _find_uncleared_region(its, tried, log)
                if cand is None:
                    log("香脆世界：没有「普通没满星」的区域了" +
                        ("" if round_n == 0 else "（已跳过 %d 个区域）" % len(tried)))
                    break

                _tap_region(dev, cand, log)
                dev.sleep(3.0)

                # 在这个区域里一关一关往后打，直到没有感叹号 / 打满本次上限
                region_empty = False
                while done < MAX_LEVELS_PER_RUN:
                    if not _enter_uncleared_level(dev, log):
                        if _no_item:
                            abort = True
                            break
                        region_empty = True
                        break
                    log("开始打第 %d/%d 关" % (done + 1, MAX_LEVELS_PER_RUN))
                    fr, got = _fight_level(dev, log, MAX_LEVELS_PER_RUN - done)
                    done += got
                    if fr != "ok":
                        if fr == "no_stamina":
                            log("体力不足 → 结束本次推图")
                        elif fr == "no_item":
                            log("道具不足 → 暂停推图")
                        else:
                            log("战斗未完成 → 结束本次推图")
                        abort = True
                        break
                    log("推图进度：已完成 %d/%d 关（%s）" % (done, MAX_LEVELS_PER_RUN, cand["key"]))
                    dev.sleep(1.5)
                if abort:
                    break
                if not region_empty:
                    break

                tried[cand["key"]] = True
                log("区域「%s」没有可继续的未通关关卡 → 换下一个未满星区域" % cand["key"])
                if not nav.back_to_main(dev, max_tries=6, log=log):
                    break
                dev.sleep(1.5)
        except Exception as e:
            log("推图异常: %s" % e)
        finally:
            # ★ 2026-12-02 用户：推图结束停在现场，不回主界面，
            #   方便直接看到是哪个界面导致结束（下次 run 开头会先回主界面）。
            try:
                img = dev.cap()
                if img is not None:
                    sc, _ = _scene(dev, img)
                    log("推图结束，停在：%s" % sc)
            except Exception:
                pass
        log("推图结束：本次完成 %d 关" % done)
        return done > 0
