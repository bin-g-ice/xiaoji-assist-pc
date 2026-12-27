# -*- coding: utf-8 -*-
"""刷图 · 世界探险（移植 APK 功能/刷图.js）。

链路：主界面「冒险」→ 冒险抽屉「世界探险」→ 区域地图（蛇形拖动找关卡）
→ 点关卡圆盘 →「准备战斗」→「战斗开始」→ 自动战斗 → 结算页
→「再一次」循环 /「离开」结束 → 区域地图「前往王国」→ 冒险抽屉
→「饼干王国」→ 主界面。

关卡配置：3-11 旅人小镇（默认）/ 8-24 醒悟殿堂。
关卡标签用模板（raid_lv_3_11.png / raid_lv_8_24.png）优先识别，
OCR 只做兜底 —— 这种小号数字整屏拖完 OCR 基本读不出。

★ 2026-12-05 用户要求：所有点击必须有模板 / OCR / 图色依据。
  入口、按钮、关卡全部走模板或 OCR；实在认不出就跳过该步，不盲点。
"""
import re
import time

from .base import Task
from ..core import features as FEAT, nav, ocr, vision as V

WORLD = "香脆世界"
CARD_DOWN = 0.19          # 冒险抽屉里卡片标题 → 卡片中心
LEVEL_UP = 0.045          # 关卡标签 → 圆盘中心
LV_THR = 0.82
# ★ 2026-12-05：左侧栏「限时增益」按钮上有「3·11」倒计时文字，和关卡标签
#   raid_lv_3_11.png 几乎同形，模板全屏搜索会误命中（实测误命中 @(0.120,0.492)），
#   反复点它把限时增益弹窗打开。关卡圆盘正常在 x≈0.50，收紧到 x≥0.18 排除左侧栏。
LV_BOX = [0.18, 0.16, 0.98, 0.90]
ADV_BOX = [0.815, 0.855, 0.975, 0.975]
ADV_THR = 0.85
SETTLE_TIMEOUT_S = 150
MAP_COLS, MAP_ROWS = 4, 4
MAP_STEP_X, MAP_STEP_Y = 0.36, 0.40

LEVELS = {
    "3-11": {"text": "3-11", "digits": "311", "sub": "11", "no": "3",
             "region": "旅人小镇", "tpl": "raid_lv_3_11.png"},
    "8-24": {"text": "8-24", "digits": "824", "sub": "24", "no": "8",
             "region": "醒悟殿堂", "tpl": "raid_lv_8_24.png"},
}

BOX = {
    "settle_win": [0.28, 0.06, 0.72, 0.28],
    "settle_lose": [0.25, 0.06, 0.75, 0.30],
    "again": [0.50, 0.80, 0.75, 0.99],
    "leave": [0.72, 0.80, 0.92, 0.99],
    "prepare": [0.56, 0.80, 1.00, 1.00],
    "fight_start": [0.60, 0.82, 1.00, 1.00],
    "warn": [0.20, 0.20, 0.80, 0.85],
    "confirm": [0.35, 0.65, 0.75, 0.92],
    "no_more": [0.30, 0.75, 0.90, 0.95],
    "sel_world_t": [0.25, 0.05, 0.75, 0.29],
    "sel_world_b": [0.02, 0.80, 0.32, 1.00],
    "world_map_b": [0.02, 0.80, 0.32, 1.00],
    "to_kingdom": [0.78, 0.86, 1.00, 1.00],
    "region_name": [0.00, 0.00, 0.42, 0.16],
    "difficulty": [0.20, 0.03, 0.45, 0.16],
    "wm_normal": [0.02, 0.10, 0.15, 0.19],
    "wm_banner": [0.06, 0.30, 0.98, 0.85],
    "tab_story": [0.02, 0.88, 0.40, 1.00],
    "tab_growth": [0.62, 0.88, 0.82, 1.00],
    "tab_special": [0.60, 0.88, 1.00, 1.00],
    "kingdom": [0.02, 0.08, 0.60, 0.40],
    "explore": [0.02, 0.08, 0.99, 0.40],
}


def _clean(t):
    return "".join(str(t or "").split())


class FarmTask(Task):
    key = "farm"
    label = "刷图·世界探险"
    long_running = True       # 可能连跑 >10 分钟：优先时段活动快开放时先让路

    def __init__(self, level="3-11", times=6):
        L = LEVELS.get(level) or LEVELS["3-11"]
        self.level_text = L["text"]
        self.level_digits = L["digits"]
        self.level_sub = L["sub"]
        self.region_no = L["no"]
        self.region = L["region"]
        self.lv_tpl = L["tpl"]
        self.times = max(1, int(times or 6))
        self._map_zoomed = False
        self._sel_world_tries = 0
        self._tpl_reject = ""       # 模板误匹配被 OCR 拒绝时读到的关卡号

    # ---------------- OCR 工具 ----------------
    def _hit(self, its, words, box=None, max_len=14):
        """在一帧 OCR 结果里找包含任一关键词的短句。"""
        for it in its:
            t = _clean(it["text"])
            if not t or len(t) > max_len:
                continue
            if box and not (box[0] <= it["cx"] <= box[2] and box[1] <= it["cy"] <= box[3]):
                continue
            if any(w in t for w in words):
                return {"it": it, "text": t}
        return None

    def _hit_exact(self, its, word, box=None):
        """整词命中（忽略标点/空格），排除浮层日志里被拆出来的句子碎片。"""
        for it in its:
            t = _clean(it["text"]).strip("。，,、!！?？")
            if t != word:
                continue
            if box and not (box[0] <= it["cx"] <= box[2] and box[1] <= it["cy"] <= box[3]):
                continue
            return {"it": it, "text": t}
        return None

    def _dump_its(self, its, tag, log):
        try:
            txt = " | ".join(_clean(i["text"]) for i in its if _clean(i["text"]))
            log("刷图：%s 当屏文字 → %s" % (tag, txt[:300]))
        except Exception:
            pass

    # ---------------- 关卡识别 ----------------
    def _level_tpl(self, img):
        p = V.find_tpl_pos(img, self.lv_tpl, LV_BOX, LV_THR)
        if p["score"] < LV_THR:
            return None
        # ★ 2026-12-06 用户反馈「刷图跑去 3-21」：模板只有 50x31 像素，
        #   TM_CCOEFF_NORMED 会把相邻关卡号（3-21 / 3-1x）误认成 3-11，
        #   点下去就进了别的关卡。命中后用 OCR 复核该位置的数字：
        #   读到了别的关卡号就拒绝，宁可不刷也不打错关。
        got = self._tpl_digits(img, p["cx"], p["cy"])
        if got and self.level_digits not in got:
            self._tpl_reject = got[0]
            return None
        self._tpl_reject = ""
        return {"cx": p["cx"], "cy": p["cy"], "raw": self.level_text,
                "src": "模板", "score": p["score"]}

    def _tpl_digits(self, img, cx, cy):
        """在模板命中位置附近 OCR，返回读到的数字串列表（读不到返回空）。"""
        try:
            box = [max(0.0, cx - 0.085), max(0.0, cy - 0.035),
                   min(1.0, cx + 0.085), min(1.0, cy + 0.050)]
            out = []
            for it in ocr.read_text(img, box=box, scale=2.0):
                d = re.sub(r"[^\d]", "", _clean(it["text"]))
                if d:
                    out.append(d)
            return out
        except Exception:
            return []

    def _detail_level_ok(self, img):
        """关卡详情页兜底校验：读到关卡号且都不是目标关卡 → False；读不到放行。"""
        try:
            its = ocr.read_text(img)
        except Exception:
            return True
        nums = []
        for it in its:
            t = _clean(it["text"])
            if not t or len(t) > 26:
                continue
            for m in re.finditer(r"(\d)\s*[-—–.．]\s*(\d{1,2})", t):
                nums.append(m.group(1) + m.group(2))
        if not nums:
            return True
        return self.level_digits in nums

    def _level_tag(self, its):
        for it in its:
            raw = _clean(it["text"])
            if not raw or len(raw) > 8:
                continue
            if re.sub(r"[^\d]", "", raw) != self.level_digits:
                continue
            if not (0.15 <= it["cx"] <= 0.95 and 0.18 <= it["cy"] <= 0.88):
                continue
            return {"cx": it["cx"], "cy": it["cy"], "raw": raw, "src": "OCR"}
        return None

    def _stand_tag(self, its):
        """角色站位牌子「3-11 关卡名」：圆盘被角色挡住时只有这块牌子可读。"""
        pat = re.compile(r"^(%s)\s*[-—–.．]\s*(\d{1,2})" % self.region_no)
        for it in its:
            raw = _clean(it["text"])
            if not raw or len(raw) < 5 or len(raw) > 24:
                continue
            if "区域" in raw:
                continue
            m = pat.match(raw)
            if not m or int(m.group(2)) != int(self.level_sub):
                continue
            if not (0.05 <= it["cx"] <= 0.95 and 0.20 <= it["cy"] <= 0.94):
                continue
            return {"cx": it["cx"], "cy": it["cy"], "raw": raw, "src": "站位牌", "tap_dy": -0.10}
        return None

    def _find_level(self, img, its):
        t = self._level_tpl(img)
        if t:
            return t
        return self._stand_tag(its) or self._level_tag(its)

    def _region_banner(self, its):
        h = self._hit(its, [self.region], BOX["wm_banner"])
        if h:
            return h
        pat = re.compile(r"^%s[.．]" % self.region_no)
        for it in its:
            t = _clean(it["text"])
            if not (3 <= len(t) <= 16):
                continue
            b = BOX["wm_banner"]
            if not (b[0] <= it["cx"] <= b[2] and b[1] <= it["cy"] <= b[3]):
                continue
            if pat.match(t):
                return {"it": it, "text": t}
        return None

    # ---------------- 场景扫描 ----------------
    def _scan(self, img):
        its = []
        try:
            its = ocr.read_text(img) or []
        except Exception:
            pass
        s = {
            "its": its,
            "win": self._hit(its, ["胜利"], BOX["settle_win"]),
            "lose": self._hit(its, ["失败"], BOX["settle_lose"]),
            "again": self._hit(its, ["再一次"], BOX["again"]),
            "leave": self._hit(its, ["离开"], BOX["leave"]),
            "prepare": self._hit(its, ["准备战斗"], BOX["prepare"]),
            "fight_start": self._hit(its, ["战斗开始", "战斗开"], BOX["fight_start"]),
            "prep_hint": self._hit(its, ["队伍设置", "快速上阵", "登场敌人"]),
            "warn": self._hit(its, ["未装载配料", "未装配料", "确定要开始战斗", "配料塔"],
                              BOX["warn"], 40),
            "confirm": self._hit(its, ["确认", "确定"], BOX["confirm"]),
            "no_more": self._hit(its, ["今日不再"], BOX["no_more"]),
            "sel_world_t": self._hit(its, ["选择世界"], BOX["sel_world_t"]),
            "crisp_world": self._hit(its, [WORLD], [0.15, 0.33, 0.60, 0.82]),
            "world_title": self._hit(its, [WORLD], [0.02, 0.02, 0.40, 0.14]),
            "sel_world_b": self._hit(its, ["选择世界"], BOX["sel_world_b"]),
            "world_map_b": self._hit_exact(its, "世界地图", BOX["world_map_b"]),
            "to_kingdom": self._hit(its, ["前往王国"], BOX["to_kingdom"]),
            "region_name": self._hit(its, [self.region, "第" + self.region_no + "区域"],
                                     BOX["region_name"]),
            "region_banner": self._region_banner(its),
            "difficulty": self._hit(its, ["普通", "困难", "大师"], BOX["difficulty"]),
            "tab_story": self._hit(its, ["大事记"], BOX["tab_story"]),
            "tab_growth": self._hit(its, ["成长"], BOX["tab_growth"]),
            "tab_special": self._hit(its, ["特别收录"], BOX["tab_special"]),
            "kingdom": self._hit(its, ["饼干王国"], BOX["kingdom"]),
            "explore": self._hit(its, ["世界探险"], BOX["explore"]),
            "loading": self._hit(its, ["读取中"]),
            "no_stamina": self._hit(its, ["体力不足", "购买体力"]),
        }
        s["level"] = self._find_level(img, its)
        # 「战斗开始」贴底时 OCR 读不出：有准备页特征 + 右下绿色按钮绿度够就判战斗准备
        s["green_start"] = False
        if s["prep_hint"]:
            s["green_start"] = V.greenness(img, 0.880, 0.940, 0.045, 0.020) >= 25
        # 胜利横幅是美术字，OCR 读不出 → 模板兜底
        if not s["win"] and not s["lose"]:
            try:
                w = V.find_tpl(img, "settle_win.png", [0.30, 0.08, 0.70, 0.32], 0.75)
                if w >= 0.75:
                    s["win"] = {"score": w, "src": "模板", "it": {"cx": 0.5, "cy": 0.2}}
            except Exception:
                pass
        return s

    def _scene(self, s, img):
        if s["warn"]:
            return "warn"
        if s["win"] or s["lose"]:
            return "settle"
        if s["again"] or s["leave"]:
            return "settle"
        if s["no_stamina"]:
            return "no_stamina"
        if s["fight_start"]:
            return "battle_prep"
        if s["green_start"]:
            return "battle_prep"
        if s["prepare"]:
            return "level_detail"
        if s["sel_world_t"] or s["crisp_world"]:
            return "world_select"
        if s["sel_world_b"]:
            return "world_map"
        if s["to_kingdom"]:
            return "region_map"
        if s["tab_story"] or s["tab_special"] or s["tab_growth"]:
            return "adventure"
        if s["loading"]:
            return "loading"
        if nav.in_main(img):
            return "main"
        return "unknown"

    # ---------------- 点击封装 ----------------
    def _tap_it(self, dev, h, why, dy=0.0):
        """点 OCR 命中项（文字本身是证据）。"""
        it = h["it"]
        dev.tap(it["cx"], it["cy"] + dy, "OCR:" + why)
        return True

    def _tap_tpl(self, dev, img, tpl, box, thr, why):
        p = V.find_tpl_pos(img, tpl, box, thr)
        if p["score"] >= thr:
            dev.tap(p["cx"], p["cy"], "模板:" + why)
            return True
        return False

    # ---------------- 进入世界探险 ----------------
    def _open_adventure(self, dev):
        img = dev.cap()
        if img is not None:
            p = V.find_tpl_pos(img, "btn_adv.png", ADV_BOX, ADV_THR)
            if p["score"] >= ADV_THR:
                dev.log("刷图：点「冒险」(%.2f)" % p["score"])
                dev.tap(p["cx"], p["cy"], "模板:冒险")
                return True
            s = self._scan(img)
            it = self._hit(s["its"], ["冒险"], [0.78, 0.88, 1.00, 1.00])
            if it:
                dev.log("刷图：btn_adv 未命中 → OCR「冒险」")
                self._tap_it(dev, it, "冒险")
                return True
        dev.save_fail_shot("map_adv_missing")
        dev.log("刷图：主界面没认出「冒险」入口")
        return False

    def _tap_explore_card(self, dev, s):
        if not s or not s["explore"]:
            return False
        it = s["explore"]["it"]
        x = it["cx"]
        y = min(0.74, it["cy"] + CARD_DOWN)
        dev.log("刷图：点「世界探险」卡片 @(%.3f,%.3f)" % (x, y))
        dev.tap(x, y, "OCR:世界探险卡片")
        return True

    def _find_explore_by_scroll(self, dev):
        img = dev.cap()
        if img is not None:
            p = V.find_tpl_pos(img, "adv_tab_story.png", BOX["tab_story"], 0.72)
            s = self._scan(img)
            if p["score"] >= 0.72:
                dev.log("刷图：冒险抽屉 → 模板命中「大事记」页签(%.2f)" % p["score"])
                dev.tap(p["cx"], p["cy"], "模板:大事记页签")
            elif s["tab_story"]:
                self._tap_it(dev, s["tab_story"], "大事记页签")
            else:
                dev.log("刷图：没认出「大事记」页签 → 不点")
        dev.sleep(1.5)

        for _ in range(3):
            if self._tap_explore_if_any(dev):
                return True
            dev.swipe(0.30, 0.50, 0.86, 0.50, 700)
            dev.sleep(1.4)
        if self._tap_explore_if_any(dev):
            return True
        for _ in range(6):
            dev.swipe(0.86, 0.50, 0.30, 0.50, 700)
            dev.sleep(1.4)
            if self._tap_explore_if_any(dev):
                return True
        return False

    def _tap_explore_if_any(self, dev):
        img = dev.cap()
        if img is None:
            return False
        s = self._scan(img)
        if not s["explore"]:
            return False
        return self._tap_explore_card(dev, s)

    # ---------------- 世界/区域选择 ----------------
    def _pick_region(self, dev):
        img = dev.cap()
        s = self._scan(img) if img is not None else None
        if not s:
            return "retry"

        if not s["world_title"]:
            self._sel_world_tries += 1
            if self._sel_world_tries > 6:
                dev.log("刷图：连续 %d 次点「选择世界」都没换到%s → 停手"
                        % (self._sel_world_tries, WORLD))
                self._dump_its(s["its"], "选择世界卡住", dev.log)
                dev.save_fail_shot("raid_world_pick_stuck")
                self._sel_world_tries = 0
                return "fail"
            dev.log("刷图：当前不是%s → 选择世界（第 %d 次）"
                    % (WORLD, self._sel_world_tries))
            # 点文字上面一点（帽子图标区）才能打开
            if s["sel_world_b"]:
                it = s["sel_world_b"]["it"]
                dev.tap(it["cx"], max(0.80, it["cy"] - 0.045), "OCR:选择世界上方")
            else:
                dev.log("刷图：没认出「选择世界」按钮 → 不点")
            dev.sleep(2.0)
            return "retry"
        self._sel_world_tries = 0

        nor = self._hit(s["its"], ["普通"], BOX["wm_normal"])
        if nor:
            dev.log("刷图：世界地图 → 切「普通」难度")
            self._tap_it(dev, nor, "普通难度")
            dev.sleep(1.6)
        else:
            dev.log("刷图：世界地图没读到顶部「普通」标签")

        for rnd in range(10):
            im = dev.cap()
            if im is None:
                break
            st = self._scan(im)
            if st["region_banner"]:
                dev.log("刷图：点区域横幅「%s」" % st["region_banner"]["text"])
                self._tap_it(dev, st["region_banner"], self.region + "横幅")
                return "ok"
            if rnd < 4:
                dev.swipe(0.30, 0.50, 0.88, 0.50, 700)
            else:
                dev.swipe(0.88, 0.50, 0.30, 0.50, 700)
            dev.sleep(1.3)
        dev.log("刷图：世界地图里找不到「%s」区域" % self.region)
        return "fail"

    # ---------------- 区域地图找关卡 ----------------
    def _drag_map(self, dev, dx, dy, ms=650):
        dev.swipe(0.52, 0.50, 0.52 + dx, 0.50 + dy, ms)

    def _scan_level_now(self, dev):
        img = dev.cap()
        if img is None:
            return None
        t = self._level_tpl(img)
        if t:
            return t
        s = self._scan(img)
        return s["level"]

    def _search_on_map(self, dev):
        lv = self._scan_level_now(dev)
        if lv:
            return lv
        dev.log("刷图：区域地图蛇形扫描：先拖到右上角")
        for _ in range(3):
            self._drag_map(dev, -0.36, 0.36)
            dev.sleep(0.35)
        for row in range(MAP_ROWS):
            lv = self._scan_level_now(dev)
            if lv:
                return lv
            for _ in range(MAP_COLS):
                self._drag_map(dev, MAP_STEP_X if row % 2 == 0 else -MAP_STEP_X, 0)
                dev.sleep(0.35)
                lv = self._scan_level_now(dev)
                if lv:
                    return lv
            self._drag_map(dev, 0, -MAP_STEP_Y)
            dev.sleep(0.35)
        return None

    def _tap_level(self, dev, lv):
        dy = lv.get("tap_dy", -LEVEL_UP)
        dev.log("刷图：点关卡「%s」圆盘 @(%.3f,%.3f)（%s）"
                % (lv["raw"], lv["cx"], lv["cy"] + dy, lv.get("src", "?")))
        dev.tap(lv["cx"], lv["cy"] + dy, "识别:关卡" + self.level_text)
        return True

    # ---------------- 确认框 ----------------
    def _confirm_warn(self, dev, s):
        dev.log("刷图：出现「未装载配料」确认框 → 勾今日不再显示并确认")
        if s["no_more"]:
            it = s["no_more"]["it"]
            bx = min(0.97, it["cx"] + 0.065)
            dev.tap(bx, it["cy"], "OCR:今日不再显示")
            dev.sleep(0.45)
        img = dev.cap()
        done = False
        if img is not None:
            done = self._tap_tpl(dev, img, "raid_warn_confirm.png",
                                 [0.35, 0.55, 0.75, 0.85], 0.80, "配料确认")
        if not done and s["confirm"] and 0.55 < s["confirm"]["it"]["cy"] < 0.82:
            self._tap_it(dev, s["confirm"], "配料确认")
            done = True
        if not done:
            dev.log("刷图：没认出有效「确认」→ 不点，等下一轮重认")
        dev.sleep(1.2)

    # ---------------- 收敛到关卡 ----------------
    def _ensure_level(self, dev):
        last = ""
        world_list_wait = 0
        world_sel_tries = 0
        unknown_n = 0
        for _ in range(90):
            img = dev.cap()
            if img is None:
                dev.sleep(1.2)
                continue
            # ★ 2026-12-05：限时增益弹窗（误点「限时增益」按钮打开）盖住地图时，
            #   先关掉再继续，否则「前往王国」被遮罩拦着点了没用、死循环。
            if nav.dismiss_buff_popup(dev, img):
                dev.sleep(0.8)
                continue
            s = self._scan(img)
            sc = self._scene(s, img)
            prev = last
            if sc != last:
                dev.log("刷图：进入 %s" % sc)
                last = sc
            if sc != "unknown":
                world_list_wait = 0

            if sc == "unknown":
                # 刚从世界地图点了「选择世界」→ 弹窗动画期间认不出，
                # 这时绝不能再去点一次「选择世界」（会把弹窗关掉，来回死循环）
                if prev == "world_map":
                    world_list_wait += 1
                    if world_list_wait <= 3:
                        dev.log("刷图：「选择世界」后过渡界面，等弹窗稳定（第 %d 次）"
                                % world_list_wait)
                        dev.sleep(2.0)
                        continue
                    if s["crisp_world"]:
                        dev.log("刷图：世界列表里读到「%s」→ 点它" % WORLD)
                        self._tap_it(dev, s["crisp_world"], WORLD)
                        world_list_wait = 0
                        dev.sleep(2.5)
                        continue
                    dev.log("刷图：世界列表弹窗认不出 → 存现场截图")
                    self._dump_its(s["its"], "世界列表弹窗", dev.log)
                    dev.save_fail_shot("raid_world_list_unknown")
                    world_list_wait = 0
                    dev.sleep(2.5)
                    continue
                unknown_n += 1
                if unknown_n > 20:
                    dev.log("刷图：连续 20 次认不出界面，停手")
                    return False
                dev.sleep(1.2)
                continue
            unknown_n = 0

            if sc in ("battle_prep", "level_detail"):
                # ★ 2026-12-06：进关卡前再核一次关卡号。模板误匹配时上一道
                #   OCR 复核可能没读到字，这里在详情页兜底：读到别的关卡号就退出。
                if sc == "level_detail" and not self._detail_level_ok(img):
                    dev.log("刷图：详情页关卡号不是「%s」→ 退出重找（防止打错关）"
                            % self.level_text)
                    dev.save_fail_shot("raid_wrong_level")
                    dev.back()
                    dev.sleep(1.8)
                    continue
                return True
            if sc == "loading":
                dev.sleep(2.0)
                continue
            if sc == "main":
                if not self._open_adventure(dev):
                    dev.log("刷图：打不开冒险抽屉")
                    return False
                dev.sleep(2.5)
                continue
            if sc == "adventure":
                if not self._tap_explore_card(dev, s):
                    dev.log("刷图：冒险抽屉没直接看到「世界探险」→ 滑动查找")
                    if not self._find_explore_by_scroll(dev):
                        dev.log("刷图：滑动后仍找不到「世界探险」")
                        return False
                dev.sleep(2.8)
                continue
            if sc == "world_select":
                if s["crisp_world"]:
                    dev.log("刷图：选择世界 → %s" % WORLD)
                    self._tap_it(dev, s["crisp_world"], WORLD)
                    dev.sleep(2.8)
                    continue
                world_sel_tries += 1
                dev.log("刷图：选择世界弹窗里没读到「%s」→ 存图（第 %d 次）"
                        % (WORLD, world_sel_tries))
                self._dump_its(s["its"], "选择世界", dev.log)
                dev.save_fail_shot("raid_world_select")
                if world_sel_tries > 3:
                    dev.log("刷图：弹窗里 3 次没认出「%s」→ 停手" % WORLD)
                    return False
                dev.sleep(2.5)
                continue
            if sc == "world_map":
                world_sel_tries = 0
                pr = self._pick_region(dev)
                if pr == "fail":
                    return False
                dev.sleep(3.0 if pr == "ok" else 2.0)
                continue
            if sc == "region_map":
                in_region = bool(s["region_name"])
                is_normal = bool(s["difficulty"] and "普通" in s["difficulty"]["text"])
                if not in_region or not is_normal:
                    wm_img = dev.cap()
                    done = False
                    if wm_img is not None:
                        done = self._tap_tpl(dev, wm_img, "raid_world_map.png",
                                             [0.005, 0.78, 0.28, 1.00], 0.78, "世界地图")
                    if not done and s["world_map_b"]:
                        dev.log("刷图：%s → 点左下「世界地图」切换"
                                % ("当前难度不是普通" if in_region else
                                   "当前不在「%s」" % self.region))
                        self._tap_it(dev, s["world_map_b"], "世界地图")
                        done = True
                    if not done:
                        dev.log("刷图：没认出左下「世界地图」→ 不点，等下一轮")
                    dev.sleep(2.2)
                    continue
                if s["level"]:
                    self._tap_level(dev, s["level"])
                    dev.sleep(2.2)
                    continue
                if self._tpl_reject:
                    dev.log("刷图：模板误命中「%s」→ OCR 拒绝，继续找 %s"
                            % (self._tpl_reject, self.level_text))
                    self._tpl_reject = ""
                lv = self._search_on_map(dev)
                if not lv:
                    dev.log("刷图：区域地图里找不到「%s」关卡" % self.level_text)
                    return False
                self._tap_level(dev, lv)
                dev.sleep(2.2)
                continue
            if sc == "settle":
                if not self._click_settle(dev, s["leave"], "leave"):
                    dev.log("刷图：结算页没认出「离开」→ 不点")
                dev.sleep(2.5)
                continue
            if sc == "warn":
                self._confirm_warn(dev, s)
                continue
            if sc == "no_stamina":
                dev.log("刷图：体力不足 → 停止刷图")
                return False
            dev.sleep(1.5)
        return False

    # ---------------- 结算按钮 ----------------
    def _click_settle(self, dev, h, which):
        """点结算页按钮：OCR 命中优先，其次模板。"""
        if h:
            self._tap_it(dev, h, "再一次" if which == "again" else "离开")
            return True
        tpl = "raid_again.png" if which == "again" else "raid_leave.png"
        box = BOX["again"] if which == "again" else BOX["leave"]
        img = dev.cap()
        if img is None:
            return False
        return self._tap_tpl(dev, img, tpl, box, 0.82,
                             "再一次" if which == "again" else "离开")

    # ---------------- 战斗循环 ----------------
    def _fight_loop(self, dev):
        battles = 0
        counted = False
        entered = time.time()
        standby = 0
        last = ""
        prep_tries = 0
        for _ in range(600):
            if time.time() - entered > SETTLE_TIMEOUT_S:
                dev.log("刷图：等结算超时（%ds），停手" % SETTLE_TIMEOUT_S)
                dev.save_fail_shot("raid_settle_timeout")
                break
            img = dev.cap()
            if img is None:
                dev.sleep(1.5)
                continue
            s = self._scan(img)
            sc = self._scene(s, img)
            if sc != "battle_prep":
                prep_tries = 0
            if sc != last:
                dev.log("刷图：战斗流程 %s" % sc)
                last = sc

            if sc == "settle":
                standby = 0
                btn_shown = bool(s["again"] or s["leave"])
                if not btn_shown:
                    bimg = dev.cap()
                    if bimg is not None:
                        btn_shown = V.find_tpl(bimg, "raid_leave.png", BOX["leave"], 0.82) >= 0.82
                if btn_shown:
                    if not counted:
                        counted = True
                        battles += 1
                        dev.log("刷图：第 %d/%d 场%s"
                                % (battles, self.times,
                                   "失败（挑战失败）" if s["lose"] else "打完"))
                    if battles >= self.times:
                        dev.log("刷图：次数已满 → 点「离开」")
                        if not self._click_settle(dev, s["leave"], "leave"):
                            dev.log("刷图：没认出「离开」→ 不点")
                        dev.sleep(2.5)
                        return battles
                    if s["lose"]:
                        dev.log("刷图：挑战失败 → 点「离开」结束本轮")
                        if not self._click_settle(dev, s["leave"], "leave"):
                            dev.log("刷图：没认出「离开」→ 不点")
                        dev.sleep(2.5)
                        return battles
                    dev.log("刷图：点「再一次」继续（第 %d/%d 场）"
                            % (battles + 1, self.times))
                    if not self._click_settle(dev, s["again"], "again"):
                        if self._click_settle(dev, s["leave"], "leave"):
                            dev.sleep(2.5)
                            return battles
                        dev.log("刷图：既没认出「再一次」也没认出「离开」→ 停手")
                        return battles
                    counted = False
                    entered = time.time()
                    dev.sleep(2.2)
                    continue
                # 底部按钮还没出来：点胜利横幅 / OCR「胜利」推进
                if standby == 0 or standby % 3 == 0:
                    wimg = dev.cap()
                    done = False
                    if wimg is not None:
                        done = self._tap_tpl(dev, wimg, "raid_settle_win.png",
                                             BOX["settle_win"], 0.82, "胜利横幅")
                    if not done and s["win"] and isinstance(s["win"].get("it"), dict):
                        it = s["win"]["it"]
                        dev.tap(it["cx"], it["cy"], "识别:胜利")
                        done = True
                    if not done and s["lose"] and isinstance(s["lose"].get("it"), dict):
                        it = s["lose"]["it"]
                        dev.tap(it["cx"], it["cy"], "识别:失败")
                        done = True
                    if not done:
                        dev.log("刷图：结算页没认出「胜利/失败」→ 不点")
                standby += 1
                dev.sleep(1.4)
                continue

            if sc == "battle_prep":
                standby = 0
                prep_tries += 1
                if prep_tries > 12:
                    dev.log("刷图：准备页点了 %d 次「战斗开始」仍未进战斗 → 停手" % prep_tries)
                    self._dump_its(s["its"], "战斗准备卡住", dev.log)
                    dev.save_fail_shot("raid_prep_stuck")
                    break
                fimg = dev.cap()
                done = False
                if fimg is not None:
                    done = self._tap_tpl(dev, fimg, "raid_fight_start.png",
                                         BOX["fight_start"], 0.82, "战斗开始")
                if not done and s["fight_start"] and s["fight_start"]["it"]["cy"] < 0.975:
                    dev.log("刷图：点「战斗开始」（第 %d 次）" % prep_tries)
                    self._tap_it(dev, s["fight_start"], "战斗开始")
                    done = True
                if not done:
                    dev.log("刷图：没认出「战斗开始」→ 不点，等下一轮")
                if prep_tries == 1:
                    entered = time.time()
                dev.sleep(2.2)
                continue

            if sc == "warn":
                self._confirm_warn(dev, s)
                continue

            if sc == "level_detail":
                standby = 0
                dev.log("刷图：点「准备战斗」")
                pimg = dev.cap()
                done = False
                if pimg is not None:
                    done = self._tap_tpl(dev, pimg, "raid_prepare_btn.png",
                                         BOX["prepare"], 0.82, "准备战斗")
                if not done and s["prepare"]:
                    self._tap_it(dev, s["prepare"], "准备战斗")
                    done = True
                if not done:
                    dev.log("刷图：没认出「准备战斗」→ 不点，等下一轮")
                dev.sleep(2.2)
                continue

            if sc == "region_map":
                standby = 0
                if battles >= self.times:
                    return battles
                lv = s["level"] or self._search_on_map(dev)
                if not lv:
                    dev.log("刷图：回到区域地图但找不到 %s" % self.level_text)
                    break
                self._tap_level(dev, lv)
                dev.sleep(2.2)
                continue

            if sc == "loading":
                standby = 0
                dev.sleep(2.0)
                continue
            if sc == "no_stamina":
                dev.log("刷图：体力不足 → 停止刷图")
                break

            standby += 1
            if standby > 60:
                dev.log("刷图：连续 %d 次认不出画面，停手" % standby)
                self._dump_its(s["its"], "战斗认不出", dev.log)
                dev.save_fail_shot("raid_unknown")
                break
            dev.sleep(1.5)
        return battles

    # ---------------- 退出世界探险 ----------------
    def _exit_to_kingdom(self, dev):
        adv_miss = 0
        for _ in range(50):
            img = dev.cap()
            if img is None:
                dev.sleep(1.2)
                continue
            # ★ 2026-12-05：限时增益弹窗盖住区域地图时先关掉，避免点「前往王国」死循环
            if nav.dismiss_buff_popup(dev, img):
                dev.sleep(0.8)
                continue
            s = self._scan(img)
            sc = self._scene(s, img)
            if sc == "main":
                return True
            if sc == "loading":
                dev.sleep(2.0)
                continue
            if sc == "settle":
                kim = dev.cap()
                done = False
                if kim is not None:
                    done = self._tap_tpl(dev, kim, "settle_to_kingdom.png",
                                         [0.00, 0.84, 0.18, 1.0], 0.80, "前往王国")
                if done:
                    dev.log("刷图：结算页 → 点「前往王国」直接回主界面")
                    dev.sleep(3.0)
                    continue
                if not self._click_settle(dev, s["leave"], "leave"):
                    dev.log("刷图：结算页没认出「离开」→ 不点")
                dev.sleep(2.5)
                continue
            if sc == "region_map":
                dev.log("刷图：区域地图 → 点「前往王国」")
                if s["to_kingdom"]:
                    self._tap_it(dev, s["to_kingdom"], "前往王国")
                else:
                    dev.log("刷图：没认出「前往王国」→ 不点")
                dev.sleep(3.0)
                continue
            if sc == "adventure":
                if s["kingdom"]:
                    it = s["kingdom"]["it"]
                    x = it["cx"]
                    y = min(0.74, it["cy"] + CARD_DOWN)
                    dev.log("刷图：冒险抽屉 → 点「饼干王国」卡片 @(%.3f,%.3f)" % (x, y))
                    dev.tap(x, y, "OCR:饼干王国卡片")
                    dev.sleep(3.2)
                    continue
                if not (s["explore"] or s["kingdom"] or s["tab_story"]
                        or s["tab_special"] or s["tab_growth"]):
                    adv_miss += 1
                    if adv_miss > 3:
                        dev.log("刷图：冒险抽屉根本没打开 → 回主界面")
                        return nav.back_to_main(dev, 4, dev.log)
                    dev.sleep(1.2)
                    continue
                adv_miss += 1
                if adv_miss > 3:
                    dev.log("刷图：冒险抽屉连续 %d 次没找到「饼干王国」→ 退抽屉" % adv_miss)
                    return nav.back_to_main(dev, 4, dev.log)
                dev.log("刷图：当前页签无「饼干王国」→ 切「成长」页签（%d/5）" % adv_miss)
                gimg = dev.cap()
                done = False
                if gimg is not None:
                    done = self._tap_tpl(dev, gimg, "adv_tab_growth.png",
                                         BOX["tab_growth"], 0.72, "成长页签")
                if not done and s["tab_growth"]:
                    self._tap_it(dev, s["tab_growth"], "成长页签")
                    done = True
                if not done:
                    dev.log("刷图：没认出「成长」页签 → 不点")
                dev.sleep(1.0)
                dev.swipe(0.30, 0.50, 0.86, 0.50, 700)
                dev.sleep(1.5)
                continue
            if sc == "world_map":
                dev.log("刷图：世界地图面板 → 按返回关闭")
                dev.back()
                dev.sleep(1.5)
                continue
            if sc == "world_select":
                if s["crisp_world"]:
                    self._tap_it(dev, s["crisp_world"], WORLD)
                else:
                    dev.log("刷图：世界列表没认出「%s」→ 不点" % WORLD)
                dev.sleep(2.2)
                continue
            if sc == "level_detail":
                dev.log("刷图：关卡详情 → 按返回关闭")
                dev.back()
                dev.sleep(1.5)
                continue
            if sc == "battle_prep":
                dev.log("刷图：战斗准备 → 按返回关闭")
                dev.back()
                dev.sleep(1.5)
                continue
            if sc == "warn":
                self._confirm_warn(dev, s)
                continue
            if sc == "no_stamina":
                if s["confirm"]:
                    self._tap_it(dev, s["confirm"], "体力弹窗确认")
                dev.sleep(1.5)
                continue
            dev.sleep(1.5)
        dev.log("刷图：退出世界探险失败 → 通用回主界面")
        return nav.back_to_main(dev, 6, dev.log)

    # ---------------- 主流程 ----------------
    def run(self, dev):
        if not FEAT.on("farm", "fight"):
            dev.log("刷图：自动刷图未勾选 → 跳过")
            return True
        self._map_zoomed = False
        self._sel_world_tries = 0

        # 玩家可能手动停在世界探险界面：不强制回主界面
        inside_world = False
        img0 = dev.cap()
        if img0 is not None:
            sc0 = self._scene(self._scan(img0), img0)
            inside_world = sc0 in ("region_map", "world_map", "world_select",
                                   "level_detail", "battle_prep")
            if inside_world:
                dev.log("刷图：当前已在世界探险界面（%s），直接开始" % sc0)
        if not inside_world and not nav.back_to_main(dev, 8, dev.log):
            dev.log("刷图：回不到主界面，放弃")
            return False

        dev.log("刷图：本轮计划刷 %d 次（%s %s）" % (self.times, self.region, self.level_text))

        battles = 0
        try:
            if not self._ensure_level(dev):
                dev.log("刷图：进入 %s %s 失败" % (self.region, self.level_text))
                dev.save_fail_shot("raid_enter")
                self._exit_to_kingdom(dev)
                return False
            battles = self._fight_loop(dev)
        except Exception as e:
            dev.log("刷图异常: %r" % (e,))
        finally:
            if not self._exit_to_kingdom(dev):
                dev.log("刷图：退出世界探险失败，尝试通用回主界面")
                nav.back_to_main(dev, 6, dev.log)

        dev.log("刷图结束：完成 %d/%d 次" % (battles, self.times))
        return battles >= 1
