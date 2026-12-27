# -*- coding: utf-8 -*-
"""裂隙守护者（赛季活动，每日清票一次；用户 2026-12-20 需求）。

路径：主界面 →「冒险」→ 底部「全新模式」→「裂隙守护者」卡片
→ 活动页（普通 / 困难 / 无限，默认困难；困难没解锁回普通）
→ 炮塔设置（优先紫色毒塔，没有则用第一个电塔；已装好不换）
→「挑战」→ 战斗内自动强化 / 召唤 / 炮塔 / 三选一 / 回收 / 图鉴升级
→ 清完票或活动结束，第二天再来。

★ 安全闸：每步先识别当前界面；只点模板/OCR 命中的按钮，认不出就停手。
★ 数字读数：回合数、怪物数、人口、金币、炮塔次数、四个强化等级，
  都从固定区域 OCR 读取；四个强化顺序写死，不从数组推导。
"""
import re
import time

from .base import Task
from ..core import features as FEAT, nav, ocr, vision as V

TPL = {
    "entry": "rg_entry.png",
    "challenge": "rg_challenge.png",
    "equip": "rg_equip.png",
    "equipped": "rg_equipped.png",
    "combo": "rg_combo.png",
    "instant": "rg_instant.png",
    "reward_title": "rg_reward_title.png",
    "result_title": "rg_result_title.png",
    "leave": "rg_leave.png",
    "all_upgrade": "rg_all_upgrade.png",
    "confirm": "rg_confirm.png",
    "hard_sel": "rg_hard_sel.png",
}

BOX = {
    "entry": [0.24, 0.24, 0.48, 0.36],
    "challenge": [0.74, 0.85, 1.0, 0.99],
    "equip": [0.80, 0.73, 0.94, 0.90],
    "equipped": [0.62, 0.46, 0.75, 0.58],
    "combo": [0.02, 0.10, 0.98, 0.32],
    "instant": [0.0, 0.07, 0.18, 0.50],
    "reward_title": [0.24, 0.02, 0.76, 0.16],
    "result_title": [0.40, 0.12, 0.60, 0.22],
    "leave": [0.80, 0.84, 1.0, 0.99],
    "all_upgrade": [0.70, 0.86, 0.94, 0.98],
    "confirm": [0.48, 0.70, 0.72, 0.84],
    "hard_tab": [0.10, 0.22, 0.34, 0.34],
}

# 四个强化从左到右的固定顺序（用户截图实测；禁止从其他数组推导）
UPGRADE_ORDER = ("speed", "attack", "cooldown", "prob")
UPGRADE_LABEL = {
    "speed": "攻击速度", "attack": "攻击力",
    "cooldown": "冷却时间", "prob": "召唤机率",
}
# 箭头中心（归一化，1920x1080 实测；OCR 文字只做自检，不用来推坐标）
ARROW_POS = {
    "speed": (0.333, 0.833), "attack": (0.469, 0.833),
    "cooldown": (0.609, 0.833), "prob": (0.760, 0.833),
}
LEVEL_BAND = {
    "speed": (0.18, 0.31), "attack": (0.32, 0.45),
    "cooldown": (0.46, 0.59), "prob": (0.60, 0.74),
}

R_WAVE = [0.0, 0.0, 0.16, 0.10]
R_MONSTER = [0.70, 0.015, 0.94, 0.09]
R_POP = [0.72, 0.70, 0.98, 0.82]
R_TOWER = [0.01, 0.84, 0.12, 0.99]
R_LEVELS = [0.20, 0.90, 0.78, 0.98]
R_TOP_EVENT = [0.0, 0.0, 0.55, 0.22]
R_TICKET = [0.42, 0.02, 0.50, 0.09]
R_TOWER_TITLE = [0.18, 0.68, 0.32, 0.77]
R_TOWER_TAG = [0.55, 0.46, 0.78, 0.60]
R_RECYCLE_CARD = [0.20, 0.74, 0.78, 1.0]
# 场上候选格（归一化）；只在人口满时逐个点开卡片看是否出现「回收」
RECYCLE_CELLS = [
    (0.75, 0.57), (0.67, 0.57), (0.59, 0.57), (0.51, 0.57),
    (0.43, 0.57), (0.35, 0.57), (0.27, 0.57),
    (0.75, 0.45), (0.67, 0.45), (0.59, 0.45), (0.51, 0.45),
    (0.43, 0.45), (0.35, 0.45), (0.27, 0.45),
]


def new_battle_state():
    return {
        "heroes": 0, "summons": 0, "init_done": False,
        "prob_maxed": False, "after_reward": False,
        "boss_wave": -1, "last_tower": 0.0, "recycle_i": 0,
        "recycle_wait": 0.0, "wave": -1, "stop_summon": False,
        "summon_cost": -1, "cost_reached": False,
    }


class RiftGuardianTask(Task):
    key = "rift_guardian"
    label = "裂隙守护者"
    daily = True
    long_running = True       # 可能连跑 >10 分钟：优先时段活动快开放时先让路

    def __init__(self):
        self.completed_today = False

    # ---------------- OCR helpers ----------------
    @staticmethod
    def _ocr(img, box=None, scale=1.0, min_score=0.45):
        try:
            return ocr.read_text(img, box, scale=scale, min_score=min_score)
        except Exception:
            return []

    @staticmethod
    def _norm(t):
        return (str(t or "").replace("O", "0").replace("o", "0")
                .replace("I", "1").replace("l", "1").replace("|", "1"))

    @classmethod
    def _find(cls, items, words, box=None):
        for it in items or []:
            if box is not None and not (box[0] <= it["cx"] <= box[2]
                                        and box[1] <= it["cy"] <= box[3]):
                continue
            for w in words:
                if w in it["text"]:
                    return it
        return None

    @staticmethod
    def _first_int(text, words=()):
        t = "".join(str(x) for x in (text or "").split())
        for w in words:
            t = t.replace(w, "")
        m = re.search(r"\d+", t)
        return int(m.group(0)) if m else -1

    # ---------------- 读数（公开给回归测试） ----------------
    def read_header(self, img):
        # ★ 2026-12-20 用户：开场识别太慢导致上来就失败。
        #   原来是整条顶部 [0,0,1,0.10] 全宽 OCR（实测 2.06s/次，每帧都跑）。
        #   拆成左右两个小框各一次 OCR：左框 WAVE+模式 0.42s，右框怪数 0.38s，
        #   合计 ~0.8s，快 2.6 倍；两框内容互补，结果与全宽等价。
        its = self._ocr(img, [0.0, 0.0, 0.30, 0.10], scale=2.0)
        its2 = self._ocr(img, [0.70, 0.0, 1.0, 0.10], scale=2.0)
        wave = monsters = -1
        mode = ""
        for it in its + its2:
            t = self._norm(it["text"])
            if "WAVE" in t.upper():
                v = self._first_int(t, ("WAVE",))
                if v >= 0:
                    wave = v
            if re.search(r"\d+\s*/\s*\d+", t) and it["cx"] > 0.70:
                monsters = int(re.match(r"(\d+)", t).group(1))
            if "普通" in t:
                mode = "normal"
            elif "困难" in t:
                mode = "hard"
            elif "无限" in t:
                mode = "infinite"
        return {"wave": wave, "monsters": monsters, "mode": mode}

    def read_bottom(self, img):
        its = self._ocr(img, [0.72, 0.70, 0.98, 0.82], scale=3.0)
        pop = cash = -1
        for it in its:
            t = self._norm(it["text"])
            m = re.search(r"(\d+)\s*/\s*(\d+)", t)
            if m and 0.77 <= it["cx"] <= 0.89:
                pop = int(m.group(1))
            elif t.isdigit() and it["cx"] > 0.90:
                cash = int(t)
        return {"pop": pop, "cash": cash}

    def read_dock(self, img):
        """一次 OCR 同时读右下：人口 x/18、金币、召唤费用。"""
        its = self._ocr(img, [0.72, 0.70, 1.0, 0.99], scale=2.0)
        pop = cash = cost = -1
        for it in its:
            t = self._norm(it["text"])
            m = re.search(r"(\d+)\s*/\s*(\d+)", t)
            if m and 0.77 <= it["cx"] <= 0.89 and it["cy"] < 0.82:
                pop = int(m.group(1))
                continue
            if t.isdigit():
                v = int(t)
                if it["cx"] > 0.90 and it["cy"] < 0.82:
                    cash = v
                elif 0.82 <= it["cx"] <= 0.97 and it["cy"] >= 0.86:
                    cost = v
        return {"pop": pop, "cash": cash, "summon_cost": cost}

    def read_tower(self, img):
        its = self._ocr(img, R_TOWER, scale=3.0)
        for it in its:
            t = self._norm(it["text"])
            m = re.search(r"(\d+)\s*/\s*(\d+)", t)
            if m:
                return int(m.group(1))
        return -1

    def read_levels(self, img):
        its = self._ocr(img, R_LEVELS, scale=4.0, min_score=0.35)
        out = {k: -1 for k in UPGRADE_ORDER}
        costs = {k: -1 for k in UPGRADE_ORDER}
        for it in its:
            t = self._norm(it["text"]).upper()
            m = re.search(r"L\.?V\.?\s*(\d+)", t)
            if m:
                for key, (x0, x1) in LEVEL_BAND.items():
                    if x0 <= it["cx"] <= x1:
                        out[key] = int(m.group(1))
                        break
                continue
            if t.isdigit():
                for key, (x0, x1) in LEVEL_BAND.items():
                    ax, _ = ARROW_POS[key]
                    if abs(it["cx"] - ax) <= 0.06:
                        costs[key] = int(t)
                        break
        return {"levels": out, "costs": costs}

    def read_event(self, img):
        its = self._ocr(img, R_TOP_EVENT, scale=1.5)
        ticket = -1
        has_time = False
        for it in its:
            t = self._norm(it["text"])
            m = re.search(r"(\d+)\s*/\s*(\d+)", t)
            if m and 0.40 <= it["cx"] <= 0.52:
                ticket = int(m.group(1))
            if "剩余时间" in t or re.search(r"\d+天\d+:\d+", t):
                has_time = True
        return {"ticket": ticket, "has_time": has_time}

    # ---------------- 状态识别 ----------------
    def _on_text(self, img, words, box):
        return bool(self._find(self._ocr(img, box, scale=1.5), words))

    def _paused_continue(self, img):
        """暂停菜单（继续 / 储存并返回大厅 / 放弃）：返回「继续」按钮或 None。
        先用两个按钮位置的色差做便宜预检，命中才 OCR 确认，避免拖慢战斗帧。"""
        if (V.chroma(img, 0.50, 0.382, 0.06, 0.03) < 90
                or V.chroma(img, 0.50, 0.625, 0.06, 0.03) < 90):
            return None
        its = self._ocr(img, [0.34, 0.32, 0.66, 0.68], scale=1.5)
        cont = self._find(its, ["继续"])
        quit_ = self._find(its, ["放弃", "储存", "返回大厅"])
        if cont and quit_:
            return cont
        return None

    def _instant_button(self, img):
        """左列「立即召唤！」按钮：按文字识别（不同英雄头像都能认），模板兜底。"""
        its = self._ocr(img, BOX["instant"], scale=1.5)
        hits = [it for it in its if "立即召唤" in self._norm(it["text"])]
        hits.sort(key=lambda it: it["cy"])
        if hits:
            return hits[0]
        p = V.find_tpl_pos(img, TPL["instant"], BOX["instant"], 0.86)
        return p if p["score"] >= 0.86 else None

    def _classify(self, img):
        # 快速路径：先走便宜的模板判断，再识别战斗顶部；
        # 避免战斗里每帧都做多次整屏 OCR 兜底（实测一次 3~5 秒，升级/召唤被拖慢）
        if V.find_tpl(img, TPL["confirm"], BOX["confirm"], 0.86) >= 0.86:
            return "level_dialog"
        if V.find_tpl(img, TPL["all_upgrade"], BOX["all_upgrade"], 0.86) >= 0.86:
            return "codex"
        if V.find_tpl(img, TPL["reward_title"], BOX["reward_title"], 0.82) >= 0.82:
            return "reward"
        if V.find_tpl(img, TPL["result_title"], BOX["result_title"], 0.86) >= 0.86:
            return "result"
        if V.find_tpl(img, TPL["challenge"], BOX["challenge"], 0.84) >= 0.84:
            return "event"
        hdr = self.read_header(img)
        if hdr["wave"] > 0:
            self._hdr_img = img
            self._hdr_val = hdr
            if self._paused_continue(img):
                return "paused"
            return "battle"
        # OCR 兜底：模板没命中时再逐项文字确认
        if (self._on_text(img, ["确认"], [0.45, 0.70, 0.70, 0.84])
                and self._on_text(img, ["全部升级"], [0.40, 0.14, 0.60, 0.26])):
            return "level_dialog"
        # 图鉴页可能已经没有「全部升级」按钮（已升完）→ 只要标题在就按返回
        if self._on_text(img, ["图鉴"], [0.42, 0.04, 0.58, 0.14]):
            return "codex"
        if self._on_text(img, ["快速击败BOSS奖励", "击败BOSS奖励"],
                         [0.24, 0.02, 0.76, 0.16]):
            return "reward"
        if self._on_text(img, ["挑战结果"], [0.40, 0.12, 0.60, 0.22]):
            return "result"
        if self._on_text(img, ["设定炮塔"], [0.0, 0.02, 0.20, 0.12]):
            return "tower"
        if (self._on_text(img, ["挑战"], [0.80, 0.86, 0.98, 0.99])
                and self._on_text(img, ["炮塔"], [0.60, 0.86, 0.75, 0.99])):
            return "event"
        if self._on_text(img, ["全新模式", "大事记", "赛季"], [0.0, 0.86, 1.0, 1.0]):
            return "adv"
        if V.find_tpl(img, TPL["entry"], BOX["entry"], 0.84) >= 0.84:
            return "adv"
        if nav.in_main(img):
            return "main"
        return "unknown"

    # ---------------- 导航与页面动作 ----------------
    def _tap_adv(self, dev, img, its, log):
        p = V.find_tpl_pos(img, "btn_adv_new.png", [0.74, 0.82, 1.0, 1.0], 0.82)
        thr = 0.82
        if p["score"] < thr:
            p = V.find_tpl_pos(img, "btn_adv.png", [0.815, 0.855, 0.975, 0.975], 0.85)
            thr = 0.85
        if p["score"] >= thr:
            log("主界面 → 点「冒险」@(%.3f,%.3f)" % (p["cx"], p["cy"]))
            dev.tap(p["cx"], p["cy"], "模板:冒险")
            return True
        h = self._find(its, ["冒险"], [0.78, 0.84, 1.0, 1.0])
        if h:
            log("主界面 → 点「冒险」@(%.3f,%.3f)" % (h["cx"], h["cy"]))
            dev.tap(h["cx"], h["cy"], "OCR:冒险")
            return True
        return False

    def _tap_entry(self, dev, img, log):
        p = V.find_tpl_pos(img, TPL["entry"], BOX["entry"], 0.84)
        if p["score"] >= 0.84:
            log("全新模式 → 点「裂隙守护者」卡片 @(%.3f,%.3f)" % (p["cx"], p["cy"]))
            dev.tap(p["cx"], p["cy"], "模板:裂隙守护者入口")
            return "ok"
        for it in self._ocr(img, [0.20, 0.15, 0.52, 0.40], scale=2.0):
            t = it["text"]
            if "守护者" in t and ("裂隙" in t or "裂缝" in t):
                log("全新模式 → 点「%s」卡片 @(%.3f,%.3f)" % (t, it["cx"], it["cy"]))
                dev.tap(it["cx"], it["cy"], "OCR:裂隙守护者入口")
                return "ok"
        # 上次可能停在「大事记」等标签页 → 先切底部「全新模式」再找卡片
        tab = self._find(self._ocr(img, [0.20, 0.86, 0.38, 1.0], scale=2.0),
                         ["全新模式"])
        if tab:
            log("冒险页 → 点底部「全新模式」标签 @(%.3f,%.3f)"
                % (tab["cx"], tab["cy"]))
            dev.tap(tab["cx"], tab["cy"], "OCR:全新模式标签")
            return "tab"
        return False

    @staticmethod
    def _find_tab(its, word):
        """在活动页难度标签行里找标签（精确匹配）。

        ★ 2026-12-21 用户：困难已解锁但一直没点到。
          实机截图（16448）：无限模式上面有锁+提示文字「通过困难模式」，OCR 先读到它
          （cx≈0.342, cy≈0.239），_find 子串匹配到它 → 点到锁提示上 → 模板判定没选中
          → 回普通模式。所以这里要求文本就是「困难模式」本身，排除带「通过/解锁/通关」的提示。"""
        cand = None
        for it in its or []:
            t = str(it.get("text") or "").replace(" ", "").strip()
            if word not in t:
                continue
            if any(bad in t for bad in ("通过", "解锁", "通关", "需要", "完成", "开启")):
                continue
            if t == word:
                return it
            if cand is None:
                cand = it
        return cand

    def _ensure_mode(self, dev, img, log):
        its = self._ocr(img, [0.02, 0.22, 0.40, 0.33], scale=1.5)
        hard = self._find_tab(its, "困难模式")
        normal = self._find_tab(its, "普通模式")
        if hard:
            log("活动页 → 尝试选「困难模式」@(%.3f,%.3f)" % (hard["cx"], hard["cy"]))
            dev.tap(hard["cx"], hard["cy"], "OCR:困难模式")
            dev.sleep(1.0)
            im2 = dev.cap()
            if im2 is not None:
                p = V.find_tpl_pos(im2, TPL["hard_sel"], BOX["hard_tab"], 0.88)
                if p["score"] >= 0.88:
                    log("困难模式已选中 → 本轮刷困难")
                    return "hard"
                log("困难模式没解锁/没选中 → 回普通模式")
        if normal:
            dev.tap(normal["cx"], normal["cy"], "OCR:普通模式")
            dev.sleep(0.8)
            return "normal"
        return ""

    def _handle_tower(self, dev, img, log):
        title_its = self._ocr(img, R_TOWER_TITLE, scale=2.0)
        cur = self._find(title_its, ["毒之精华", "电之精华"])
        tag_its = self._ocr(img, R_TOWER_TAG, scale=2.0)
        tag = self._find(tag_its, ["装备中"])
        equipped_poison = bool(tag and tag["cx"] > 0.60)
        if cur and "毒之精华" in cur["text"] and equipped_poison:
            log("炮塔页 → 毒塔已装备，不更换")
            nav.tap_close_x(dev, img, log) or dev.back()
            return True
        # 先试毒塔槽位（右中）；没毒塔时 OCR 标题不会变成毒之精华 → 退回电塔槽位
        dev.tap(0.677, 0.444, "图色:毒塔槽位")
        dev.sleep(0.9)
        img2 = dev.cap()
        if img2 is None:
            return False
        title2 = self._find(self._ocr(img2, R_TOWER_TITLE, scale=2.0),
                            ["毒之精华", "电之精华"])
        if not title2 or "毒之精华" not in title2["text"]:
            log("没有紫色毒塔 → 用第一个电塔")
            dev.tap(0.260, 0.176, "图色:电塔槽位")
            dev.sleep(0.9)
            img2 = dev.cap()
            title2 = self._find(self._ocr(img2, R_TOWER_TITLE, scale=2.0),
                                ["电之精华"])
            if not title2:
                log("炮塔页认不出可用精华 → 停手")
                return False
        else:
            log("炮塔页 → 选中紫色毒塔")
        p = V.find_tpl_pos(img2, TPL["equip"], BOX["equip"], 0.86)
        if p["score"] >= 0.86:
            log("炮塔页 → 点「装备」@(%.3f,%.3f)" % (p["cx"], p["cy"]))
            dev.tap(p["cx"], p["cy"], "模板:装备精华")
        else:
            b = self._find(self._ocr(img2, BOX["equip"], scale=2.0), ["装备"])
            if not b:
                log("炮塔页没认出「装备」→ 停手")
                return False
            log("炮塔页 → 点「装备」@(%.3f,%.3f)" % (b["cx"], b["cy"]))
            dev.tap(b["cx"], b["cy"], "OCR:装备精华")
        dev.sleep(1.2)
        nav.tap_close_x(dev, None, log) or dev.back()
        return True

    def reward_choice(self, img):
        """返回三选一按钮下标 0/1/2：有「可组合！」优先，否则最右。"""
        hits = V.find_tpl_all(img, TPL["combo"], BOX["combo"], 0.90, 3)
        if not hits:
            return 2
        # 多个「可组合！」时优先中间英雄卡，其次按从左到右
        hits.sort(key=lambda h: abs(h["cx"] - 0.50))
        cx = hits[0]["cx"]
        return 0 if cx < 0.34 else (2 if cx > 0.66 else 1)

    def _handle_reward(self, dev, img, log):
        idx = self.reward_choice(img)
        hits = V.find_tpl_all(img, TPL["combo"], BOX["combo"], 0.90, 3)
        if hits:
            hits.sort(key=lambda h: abs(h["cx"] - 0.50))
            log("BOSS 奖励 → 发现「可组合！」@x=%.3f，选第 %d 个"
                % (hits[0]["cx"], idx + 1))
        else:
            log("BOSS 奖励 → 没有「可组合！」，默认选最右")
        sels = [it for it in self._ocr(img, [0.05, 0.78, 0.95, 0.90], scale=2.0)
                if it["text"].strip() in ("选择", "选择！", "选择!")]
        sels.sort(key=lambda it: it["cx"])
        if len(sels) < 3:
            log("BOSS 奖励页没认出三个「选择」→ 停手")
            return False
        # ★ 2026-12-20 用户：没有「可组合！」时应该选最右，有时点到了中间。
        #   原写法 sels[idx] 依赖「三个选择都在且顺序对」；OCR 多认/少认一个
        #   就会索引错位点到中间。改成按 x 固定取：0=最左 1=中间 2=最右，
        #   不再用下标。
        if idx >= 2:
            b = max(sels, key=lambda it: it["cx"])
        elif idx == 0:
            b = min(sels, key=lambda it: it["cx"])
        else:
            b = min(sels, key=lambda it: abs(it["cx"] - 0.50))
        log("BOSS 奖励选择 @(%.3f,%.3f)（%s）"
            % (b["cx"], b["cy"], "最右" if idx >= 2 else ("最左" if idx == 0 else "中间")))
        dev.tap(b["cx"], b["cy"], "OCR:BOSS奖励选择")
        dev.sleep(1.5)
        return True

    def _handle_codex(self, dev, img, log, dialog):
        if dialog:
            b = V.find_tpl_pos(img, TPL["confirm"], BOX["confirm"], 0.86)
            if b["score"] >= 0.86:
                log("图鉴「全部升级」确认弹窗 → 点「确认」")
                dev.tap(b["cx"], b["cy"], "模板:全部升级确认")
                dev.sleep(1.2)
                return "confirm"
            it = self._find(self._ocr(img, [0.45, 0.70, 0.70, 0.84], scale=2.0), ["确认"])
            if it:
                log("图鉴「全部升级」确认弹窗 → 点「确认」@(%.3f,%.3f)"
                    % (it["cx"], it["cy"]))
                dev.tap(it["cx"], it["cy"], "OCR:全部升级确认")
                dev.sleep(1.2)
                return "confirm"
            return ""
        p = V.find_tpl_pos(img, TPL["all_upgrade"], BOX["all_upgrade"], 0.86)
        if p["score"] >= 0.86:
            g = V.greenness(img, p["cx"], p["cy"], 0.055, 0.02)
            if g > 12:
                log("图鉴 → 点「全部升级」(绿度 %.0f)" % g)
                dev.tap(p["cx"], p["cy"], "模板:全部升级")
                dev.sleep(1.2)
                return "all_upgrade"
            log("图鉴「全部升级」已灰 → 返回活动页")
        dev.back()
        dev.sleep(1.2)
        return "back"

    # ---------------- 战斗动作 ----------------
    def _tap_upgrade(self, dev, img, key, levels, costs, cash, log, target=None):
        """绿色箭头就连续点，直到目标等级或箭头变灰（金币不够/满级）。"""
        if levels.get(key, -1) < 0:
            return False
        if target is not None and levels[key] >= target:
            return False
        x, y = ARROW_POS[key]
        start = levels[key]
        cost0 = costs.get(key, -1)
        clicked = 0
        cur_img = img
        while clicked < 12:
            if target is not None and levels[key] >= target:
                break
            if V.green_pixels(cur_img, x, y, 0.02, 0.02) < 200:
                break
            dev.tap(x, y, "图色:强化箭头-" + key)
            clicked += 1
            levels[key] += 1
            dev.sleep(0.32)
            cur_img = dev.cap()
            if cur_img is None:
                break
        if not clicked:
            return False
        log("战斗 → 强化 %s Lv.%d→Lv.%d（连点 %d 次，首级花费 %s）"
            % (UPGRADE_LABEL[key], start, levels[key], clicked,
               cost0 if cost0 > 0 else "?"))
        return True

    def _tap_sync_pair(self, dev, img, levels, log, target):
        """攻速/攻击力等级同步：每次点当前等级更低的那一项，绿色就继续。

        ★ 2026-12-20 用户补充：攻速到 10 级就不再升级，只升级攻击力
          （攻速到顶后攻击力继续往上点，不再等同步）。
        """
        s0, a0 = levels["speed"], levels["attack"]
        SPEED_CAP = 10
        clicked = 0
        cur_img = img
        counts = {"speed": 0, "attack": 0}
        while clicked < 12:
            s, a = levels["speed"], levels["attack"]
            # 攻速封顶 10：达到后不再点，强制只升攻击力
            speed_done = s >= min(target, SPEED_CAP)
            if speed_done and a >= target:
                break
            if not speed_done and a < target:
                key = "speed" if s <= a else "attack"
            elif not speed_done:
                key = "speed"
            elif a < target:
                key = "attack"
            else:
                break
            x, y = ARROW_POS[key]
            if V.green_pixels(cur_img, x, y, 0.02, 0.02) < 200:
                break
            dev.tap(x, y, "图色:同步强化-" + key)
            levels[key] += 1
            counts[key] += 1
            clicked += 1
            dev.sleep(0.32)
            cur_img = dev.cap()
            if cur_img is None:
                break
        if not clicked:
            return False
        log("战斗 → 同步强化 攻速 Lv.%d→%d / 攻击力 Lv.%d→%d（%d/%d 次）"
            % (s0, levels["speed"], a0, levels["attack"],
               counts["speed"], counts["attack"]))
        return True

    def _try_recycle(self, dev, img, st, log):
        now = time.monotonic()
        if now < st["recycle_wait"]:
            return False
        n = len(RECYCLE_CELLS)
        for k in range(min(4, n)):
            i = (st["recycle_i"] + k) % n
            x, y = RECYCLE_CELLS[i]
            dev.tap(x, y, "图色:满人口选低品质单位")
            dev.sleep(0.45)
            im2 = dev.cap()
            if im2 is None:
                continue
            card = self._ocr(im2, R_RECYCLE_CARD, scale=2.0)
            btn = self._find(card, ["回收"])
            high = self._find(card, ["英雄", "精英", "传说", "史诗", "超越"])
            if btn and not high:
                log("人口 18/18 → 点低品质单位「回收」@(%.3f,%.3f)"
                    % (btn["cx"], btn["cy"]))
                dev.tap(btn["cx"], btn["cy"], "OCR:回收低品质")
                dev.sleep(0.8)
                st["recycle_i"] = (i + 1) % n
                st["recycle_wait"] = now + 2.0
                return True
        st["recycle_i"] = (st["recycle_i"] + 4) % n
        st["recycle_wait"] = now + 2.5
        log("人口满但没找到可回收的低品质单位 → 稍后再试")
        return False

    def _battle_tick(self, dev, img, st, log):
        head = getattr(self, "_hdr_val", None)
        if head is None or getattr(self, "_hdr_img", None) is not img:
            head = self.read_header(img)
        wave = head["wave"]
        if wave > 0:
            st["wave"] = wave

        # ① 立即召唤：每局最多 2 个；左列文字识别（不同英雄头像都能认），模板兜底
        if st["heroes"] < 2:
            b = self._instant_button(img)
            if b:
                log("战斗 → 点「立即召唤」(第 %d 个英雄) @(%.3f,%.3f)"
                    % (st["heroes"] + 1, b["cx"], b["cy"]))
                dev.tap(b["cx"], b["cy"], "OCR/模板:立即召唤")
                dev.sleep(0.9)
                st["heroes"] += 1
                return True

        # ② 炮塔紧急响应：先只看顶部怪数和炮塔次数，不等右下/强化 OCR
        boss_now = wave > 0 and wave % 10 == 0 and st["boss_wave"] != wave
        now = time.monotonic()
        # ★ 2026-12-20 用户：怪物数改成 45 放炮（原来 50 太晚，等不及就被打崩）
        monster_now = ((not boss_now) and head["monsters"] > 45
                       and now - st["last_tower"] >= 5.0)
        if boss_now or monster_now:
            tower = self.read_tower(img)
            if tower > 0 and boss_now:
                st["last_tower"] = now
                log("WAVE %d 是 boss 回合 → 炮塔连续释放，剩 %d/5" % (wave, tower))
                left = tower
                clicks = 0
                while left > 0 and clicks < 5:
                    dev.tap(0.066, 0.886, "OCR:炮塔图标-boss全放")
                    clicks += 1
                    dev.sleep(0.32)
                    im2 = dev.cap()
                    t2 = self.read_tower(im2) if im2 is not None else -1
                    if t2 >= 0 and t2 < left:
                        left = t2
                    else:
                        break
                if left < tower:
                    if left == 0:
                        st["boss_wave"] = wave
                    log("boss 炮塔释放：%d/5 → %d/5（共 %d 次）" % (tower, left, clicks))
                    return True
                log("boss 炮塔点击后次数没变 → 先继续强化，稍后再试")
            elif tower > 0 and monster_now:
                st["last_tower"] = now
                log("怪物数 %d>45 → 释放一次炮塔（%d/5）"
                    % (head["monsters"], tower))
                dev.tap(0.066, 0.886, "OCR:炮塔图标-怪物阈值")
                dev.sleep(0.4)
                im2 = dev.cap()
                t2 = self.read_tower(im2) if im2 is not None else -1
                if t2 >= 0 and t2 < tower:
                    log("炮塔释放成功：%d/5 → %d/5" % (tower, t2))
                    return True
                log("炮塔点击后次数没变（%d/5 → %s）→ 先继续强化，稍后再试"
                    % (tower, str(t2) if t2 >= 0 else "未读出"))
            elif tower == 0:
                if boss_now:
                    st["boss_wave"] = wave
                else:
                    st["last_tower"] = now

        # ③ 右下人口/金币/召唤费用：一次 OCR 读完
        dock = self.read_dock(img)
        pop, cash, cost = dock["pop"], dock["cash"], dock["summon_cost"]
        if cost >= 0:
            st["summon_cost"] = cost
        if cost >= 60 and not st["cost_reached"]:
            st["cost_reached"] = True
            log("召唤费用已到 %d 块（≥60）→ 停止普通召唤，转把召唤机率升到 10" % cost)

        # 人口满先回收到 17/18，留一个空位等三选一；此后不再普通召唤，转强化
            if pop >= 18 and 0 <= st["heroes"] < 2:
                if not st["stop_summon"]:
                    st["stop_summon"] = True
                    log("人口已满 18/18 → 停止普通召唤，回收后转升攻速/攻击")
                if getattr(self, "_feat_recycle", True) and self._try_recycle(dev, img, st, log):
                    return True

        # 强化优先级：初始 → boss 奖励后攻速/攻击同步到 4
        # → 召唤费用到 60 块后停止普通召唤，把召唤机率升到 10
        # → 双英雄/满人口后攻速与攻击力按“哪个低点哪个”同步继续升
        targets = {}
        sync_target = None
        need_levels = (not st["init_done"] or st["after_reward"]
                       or (st["cost_reached"] and not st["prob_maxed"])
                       or st["heroes"] >= 2 or st["stop_summon"])
        if need_levels and getattr(self, "_feat_upgrade", True):
            info = self.read_levels(img)
            levels, costs = info["levels"], info["costs"]
            if not st["init_done"]:
                targets = {"attack": 4, "cooldown": 3, "prob": 3}
                if all(levels[k] >= v for k, v in targets.items()):
                    st["init_done"] = True
                    log("初始强化完成：攻击力 4 / 冷却 3 / 召唤机率 3")
            elif st["after_reward"]:
                if levels["speed"] >= 4 and levels["attack"] >= 4:
                    st["after_reward"] = False
                    log("boss 奖励后强化完成：攻击速度/攻击力 同步到 4")
                else:
                    sync_target = 4
            elif st["summons"] >= 1 and st["cost_reached"] and not st["prob_maxed"]:
                targets = {"prob": 10}
                if levels["prob"] >= 10:
                    st["prob_maxed"] = True
                    log("召唤机率已满级（10）→ 继续召唤")
            elif st["heroes"] >= 2 or st["stop_summon"]:
                sync_target = 99
            if sync_target is not None:
                if self._tap_sync_pair(dev, img, levels, log, sync_target):
                    return True
            if targets:
                for key in UPGRADE_ORDER:
                    if key not in targets:
                        continue
                    # ★ 目标等级已到必须跳过，否则会一直点到金币不够（实测多升了攻击 Lv5）
                    if levels.get(key, -1) < 0 or levels[key] >= targets[key]:
                        continue
                    if self._tap_upgrade(dev, img, key, levels, costs, cash, log,
                                         target=targets[key]):
                        return True

        # 普通召唤：初始强化完成后，未满人口且按钮绿、金币够当前召唤费用。
        # 首次只点一次；之后绿色连续点，直到召唤费用涨到 60 块。
        if (st["init_done"] and st["heroes"] < 2 and not st["stop_summon"]
                and not (st["cost_reached"] and not st["prob_maxed"])
                and pop >= 0 and pop < 18 and cash >= 60):
            need_cash = max(60, st["summon_cost"] if st["summon_cost"] > 0 else 60)
            if cash >= need_cash:
                summon = self._find(self._ocr(img, [0.78, 0.82, 0.98, 0.96], scale=2.0),
                                    ["召唤"])
                if summon and V.greenness(img, 0.88, 0.86, 0.06, 0.07) > 18:
                    if st["summons"] == 0 and not st["prob_maxed"]:
                        maxn = 1
                    else:
                        maxn = max(1, min(12, 18 - pop))
                    clicked = 0
                    cur_img = img
                    while clicked < maxn:
                        if V.greenness(cur_img, 0.88, 0.86, 0.06, 0.07) <= 18:
                            break
                        if clicked and V.find_tpl(cur_img, TPL["instant"],
                                                  BOX["instant"], 0.86) >= 0.86:
                            break
                        dev.tap(0.88, 0.88, "图色/OCR:召唤按钮(绿)")
                        clicked += 1
                        st["summons"] += 1
                        dev.sleep(0.32)
                        cur_img = dev.cap()
                        if cur_img is None:
                            break
                    if clicked:
                        log("战斗 → 召唤 ×%d（起始人口 %d/18，金币 %d）"
                            % (clicked, pop, cash))
                        return True
        return False

    # ---------------- 主流程 ----------------
    def run(self, dev, max_battles=0):
        log = dev.log
        allow_fight = FEAT.on("rift_guardian", "fight")
        allow_tower = FEAT.on("rift_guardian", "tower")
        allow_upgrade = FEAT.on("rift_guardian", "upgrade")
        allow_recycle = FEAT.on("rift_guardian", "recycle")
        allow_reward = FEAT.on("rift_guardian", "reward")
        allow_codex = FEAT.on("rift_guardian", "codex")
        if not (allow_fight or allow_tower or allow_upgrade or allow_recycle
                or allow_reward or allow_codex):
            log("裂隙守护者：所有子功能均未勾选 → 跳过")
            self.completed_today = True
            return True
        self._feat_upgrade = allow_upgrade
        self._feat_recycle = allow_recycle
        self.completed_today = False
        log("裂隙守护者开始：默认困难（没解锁回普通），优先毒塔，清完票停")

        st = new_battle_state()
        need_codex = False
        mode_checked = False
        battle_pending_until = 0.0
        end_frames = 0
        battle_steps = 0
        unknown = 0
        rounds = 0
        challenge_tries = 0   # ★ 2026-12-20：连续点挑战没进战斗的死循环保护

        for _ in range(1800):
            img = dev.cap()
            if img is None:
                dev.sleep(0.8)
                continue
            state = self._classify(img)

            if state != "unknown":
                unknown = 0
            if state == "level_dialog":
                if not allow_codex:
                    dev.back()
                    dev.sleep(0.8)
                    continue
                r = self._handle_codex(dev, img, log, True)
                if not r:
                    dev.back()
                    dev.sleep(0.8)
                continue
            if state == "codex":
                if not allow_codex:
                    dev.back()
                    dev.sleep(0.8)
                    need_codex = False
                    mode_checked = False
                    continue
                r = self._handle_codex(dev, img, log, False)
                if r == "back":
                    need_codex = False
                    mode_checked = False
                continue
            if state == "paused":
                b = self._paused_continue(img)
                if b:
                    log("检测到暂停菜单 → 点「继续」@(%.3f,%.3f)"
                        % (b["cx"], b["cy"]))
                    dev.tap(b["cx"], b["cy"], "OCR:暂停菜单继续")
                    dev.sleep(1.0)
                    continue
                dev.sleep(0.8)
                continue
            if state == "reward":
                if not allow_reward:
                    log("BOSS奖励选择未勾选 → 不点奖励，退出")
                    nav.back_to_main(dev)
                    return True
                if not self._handle_reward(dev, img, log):
                    dev.save_fail_shot("rg_reward")
                    nav.back_to_main(dev)
                    return False
                st["after_reward"] = True
                continue
            if state == "result":
                log("战斗结束 → 找「离开」回活动页")
                b = V.find_tpl_pos(img, TPL["leave"], BOX["leave"], 0.86)
                if b["score"] < 0.86:
                    it = self._find(self._ocr(img, BOX["leave"], scale=2.0), ["离开"])
                    if it:
                        b = it
                if b["score"] < 0.86 and not b.get("text"):
                    # 刚弹出「挑战结果」时按钮还在动画里，等它出现（最多 10 秒）
                    for _ in range(10):
                        dev.sleep(1.0)
                        im2 = dev.cap()
                        if im2 is None:
                            continue
                        b2 = V.find_tpl_pos(im2, TPL["leave"], BOX["leave"], 0.86)
                        if b2["score"] < 0.86:
                            it2 = self._find(self._ocr(im2, BOX["leave"], scale=2.0),
                                             ["离开"])
                            if it2:
                                b2 = it2
                        if b2["score"] >= 0.86 or b2.get("text"):
                            b = b2
                            img = im2
                            break
                if b["score"] < 0.86 and not b.get("text"):
                    log("结算页等待后仍没认出「离开」→ 停手")
                    dev.save_fail_shot("rg_leave")
                    return False
                log("结算页 → 点「离开」@(%.3f,%.3f)" % (b["cx"], b["cy"]))
                dev.tap(b["cx"], b["cy"], "模板/OCR:离开挑战结果")
                dev.sleep(2.0)
                st = new_battle_state()
                need_codex = True
                mode_checked = False
                battle_steps = 0
                rounds += 1
                continue
            if state == "tower":
                if not allow_tower:
                    log("炮塔精华装备未勾选 → 关闭炮塔页")
                    nav.tap_close_x(dev, img, log) or dev.back()
                    dev.sleep(1.0)
                    continue
                if not self._handle_tower(dev, img, log):
                    dev.save_fail_shot("rg_tower")
                    nav.back_to_main(dev)
                    return False
                dev.sleep(1.5)
                continue
            if state == "event":
                if need_codex and allow_codex:
                    it = self._find(self._ocr(img, [0.84, 0.50, 0.99, 0.64], scale=2.0),
                                    ["图鉴"])
                    if it:
                        log("活动页 → 点右侧「图鉴」做全部升级")
                        dev.tap(it["cx"], it["cy"], "OCR:图鉴入口")
                        dev.sleep(1.5)
                        continue
                    need_codex = False
                if max_battles and rounds >= max_battles:
                    log("测试上限：已打完 %d 局并完成图鉴升级 → 停在活动页" % rounds)
                    self.completed_today = False
                    return True
                ev = self.read_event(img)
                if not ev["has_time"]:
                    end_frames += 1
                    if end_frames >= 3:
                        log("活动页没有剩余时间 → 赛季活动已结束，今天不再做")
                        self.completed_today = False
                        nav.back_to_main(dev)
                        return True
                    dev.sleep(1.0)
                    continue
                end_frames = 0
                if not allow_fight:
                    log("挑战清票未勾选 → 不挑战")
                    nav.back_to_main(dev)
                    return True
                if ev["ticket"] == 0:
                    log("挑战票 0/5 → 今日完成，明天再来")
                    self.completed_today = True
                    nav.back_to_main(dev)
                    return True
                if time.monotonic() < battle_pending_until:
                    dev.sleep(0.8)
                    continue
                # ★ 2026-12-24：两场战斗之间是安全断点——优先时段活动（蛋糕犬）开放就
                #   让路先做活动，活动做完 runner 会立刻回来继续清票（不浪费已开的战斗）
                dev.yield_point()
                if not mode_checked:
                    self._ensure_mode(dev, img, log)
                    mode_checked = True
                    dev.sleep(0.5)
                    continue
                p = V.find_tpl_pos(img, TPL["challenge"], BOX["challenge"], 0.84)
                challenge_tries += 1
                if challenge_tries > 6:
                    # ★ 2026-12-20 实机：16448 那个号困难没解锁回普通后点挑战 100+ 次
                    #   都没进战斗（一直在活动页），死循环 16 分钟。加上限，停手存图。
                    log("连续 %d 次点「挑战」都没进战斗 → 停手（可能被弹窗挡了）"
                        % challenge_tries)
                    dev.save_fail_shot("rg_challenge_stuck")
                    nav.back_to_main(dev)
                    return False
                if p["score"] >= 0.84:
                    log("活动页 → 点「挑战」开始游戏（票 %d/5）" % ev["ticket"])
                    dev.tap(p["cx"], p["cy"], "模板:挑战")
                else:
                    it = self._find(self._ocr(img, BOX["challenge"], scale=2.0), ["挑战"])
                    if not it:
                        log("活动页没认出「挑战」→ 停手")
                        dev.save_fail_shot("rg_challenge")
                        return False
                    log("活动页 → 点「挑战」@(%.3f,%.3f)" % (it["cx"], it["cy"]))
                    dev.tap(it["cx"], it["cy"], "OCR:挑战")
                battle_pending_until = time.monotonic() + 3.0
                st = new_battle_state()
                battle_steps = 0
                dev.sleep(2.5)
                continue
            if state == "battle":
                battle_steps += 1
                if battle_steps > 1100:
                    log("单局战斗超过 1100 帧仍未结束 → 停手")
                    dev.save_fail_shot("rg_battle_timeout")
                    nav.back_to_main(dev)
                    return False
                challenge_tries = 0   # 进了战斗 → 重置连续挑战计数
                self._battle_tick(dev, img, st, log)
                dev.sleep(0.12)
                continue
            if state == "adv":
                r = self._tap_entry(dev, img, log)
                if r == "tab":
                    dev.sleep(2.0)
                    continue
                if not r:
                    log("全新模式页没认出「裂隙守护者」卡片 → 停手")
                    dev.save_fail_shot("rg_entry")
                    return False
                dev.sleep(2.5)
                mode_checked = False
                continue
            if state == "main":
                its = self._ocr(img, [0.0, 0.78, 1.0, 1.0], scale=1.5)
                if not self._tap_adv(dev, img, its, log):
                    log("主界面没认出「冒险」→ 停手")
                    return False
                dev.sleep(2.5)
                continue
            # unknown
            if nav.dismiss_net_dialog(dev, img, log):
                dev.sleep(0.8)
                continue
            unknown += 1
            if unknown <= 5:
                dev.sleep(1.0)
                continue
            log("连续未识别界面 → 返回主界面后停手")
            dev.save_fail_shot("rg_unknown")
            nav.back_to_main(dev)
            return False

        log("裂隙守护者达到流程上限 → 停手（本轮完成 %d 局）" % rounds)
        dev.save_fail_shot("rg_limit")
        nav.back_to_main(dev)
        return False
