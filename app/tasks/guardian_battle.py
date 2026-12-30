# -*- coding: utf-8 -*-
"""守护之战（赛季活动，每天一次清票）。

用户 2026-12-28 全流程需求：
  主界面 → 冒险 → 赛季 → 守护之战 → 右侧滑到底看专家/无限是否解锁 → 点最下面「进入」
  → 法宝右上角红点则进法宝页，按玩家勾选升级属性（最高 30 级，仅每天第一票检测）
  → 左下「队伍设置」→ 队伍1 → 全部解除 → 关掉「至少必须派出1个饼干」
  → 点宝物槽1开「装备宝物」弹窗，一次装 3 件指定宝物后返回
  → 点「搜寻」→ 逐只输入指定 5 只饼干名字、点结果卡上阵 → 退出回准备页
  → 开始战斗（未装配配料弹窗点确认、勇气烽火弹窗勾选不再显示后开始）
  → 挂机等结算 → 开文物箱（仅无限难度开第二个）→ 升阶点「点击完成」
  → 非无限难度点「下一阶段」，无限难度点「离开」再进入 → 补票弹窗点取消（默认不买票）。

裁剪规则：模板只保留稳定文字/小图标，不带边框、多余背景和会变的数字；
每张模板在自己的实机夹具上 1.000，详见 tests/test_guardian_battle.py 矩阵测试。
"""
import json
import os
import re
import time

from ..core import features as FEAT, nav, ocr, vision as V
from ..core.paths import DATA_DIR
from .base import Task
from .star_tower import StarTowerTask
from .yanshi import YanshiTask

# 指定阵容：5 只饼干 + 3 件宝物（2026-12-28 用户：不要「快速上阵」，按这套固定阵容手动配）
COOKIES = ["千年古树", "魔女饼干", "永恒砂糖", "火精灵饼干", "纯香草饼干"]
# 游戏内搜索词（「火精灵饼干」搜「火精灵」才出结果）
COOKIE_SEARCH = {"火精灵饼干": "火精灵"}
TREASURES = ["蕴含红色魔力的哨子", "老旅人的致胜秘籍", "做梦熊熊果冻的闪烁果冻钟表"]

# 法宝属性（与 features.py::GROUPS["guardian_treasure"] 一一对应，最高 +30）
TREASURE_ATTRS = [
    ("dark", "蚕食黑暗"),
    ("nature", "木之治愈"),
    ("gold", "百炼如金"),
    ("wave", "汹涌海浪"),
    ("holy", "神圣光辉"),
    ("flame", "炽热火团"),
    ("lightning", "飞坠闪电"),
    ("earth", "稳固桓土"),
    ("poison", "侵心猛毒"),
    ("ice", "凛冽寒冰"),
    ("wind", "掠影疾风"),
]
MAX_TREASURE_LV = 30

# 模板与识别 ROI（全部从 1920×1080 实机截图按裁剪规则紧包）
TPL = {
    "season_card": "gb_season_card.png",
    "list_title": "gb_list_title.png",
    "enter": "gb_enter_btn.png",
    "team_setup": "gb_team_setup.png",
    "treasure_btn": "gb_treasure_btn.png",
    "start": "gb_start_btn.png",
    "treasure_title": "gb_treasure_title.png",
    "upgrade": "gb_treasure_upgrade.png",
    "arrow": "gb_treasure_arrow.png",
    "ing_dlg": "gb_ing_dlg.png",
    "beacon_dlg": "gb_beacon_dlg.png",
    "beacon_noshow": "gb_beacon_noshow.png",
    "reward_title": "gb_reward_title.png",
    "chest": "gb_chest_btn.png",
    "next": "gb_result_next.png",
    "leave": "gb_result_leave.png",
    "rank_done": "gb_rank_done.png",
    "ticket_title": "gb_ticket_title.png",
    "ticket_buy": "gb_ticket_buy.png",
    "ticket_cancel": "gb_ticket_cancel.png",
}
BOX = {
    "season_card": [0.22, 0.16, 0.48, 0.72],
    "list_title": [0.58, 0.08, 0.80, 0.20],
    "enter": [0.78, 0.18, 0.99, 1.0],
    "team_setup": [0.0, 0.86, 0.16, 0.99],
    "treasure_btn": [0.52, 0.86, 0.70, 0.99],
    "start": [0.72, 0.84, 0.98, 0.99],
    "treasure_title": [0.40, 0.12, 0.62, 0.25],
    "upgrade": [0.72, 0.68, 0.96, 0.86],
    "arrow": [0.20, 0.22, 0.26, 0.95],
    "ing_dlg": [0.20, 0.24, 0.78, 0.44],
    "beacon_dlg": [0.34, 0.38, 0.68, 0.58],
    "beacon_noshow": [0.38, 0.78, 0.60, 0.90],
    "reward_title": [0.30, 0.10, 0.72, 0.26],
    "chest": [0.54, 0.56, 0.74, 0.72],
    "next": [0.82, 0.84, 1.0, 0.99],
    "leave": [0.68, 0.84, 0.83, 0.99],
    "rank_done": [0.36, 0.84, 0.64, 0.98],
    "ticket_title": [0.30, 0.22, 0.70, 0.40],
    "ticket_buy": [0.50, 0.70, 0.65, 0.86],
    "ticket_cancel": [0.34, 0.70, 0.50, 0.86],
    # 法宝弹窗左侧列表 / 右侧等级
    "attr_list": [0.07, 0.24, 0.25, 0.92],
    "attr_lv": [0.45, 0.25, 0.70, 0.35],
}

# 队伍设置页（2026-12-28 实机 16417 逐屏核对，截图 gb_s5 / gb_s12）：
# 「全部解除」清空后必弹「至少必须派出1个饼干 / 确认」（不关掉会挡住后面所有点击）；
# 点掉后按指定阵容手动配：宝物槽1 开「装备宝物」弹窗（3 槽坐标取自弹窗实机图 fixtures_treasure_page1）
# → 一次装 3 件宝物 → 底部「搜寻」→ 输入饼干名（ADBKeyboard 中文输入）→ 点左侧第一张结果卡上阵。
TEAM_TAB1 = (0.047, 0.150)
TEAM_TREASURE_SLOTS = ((0.058, 0.235), (0.122, 0.235), (0.186, 0.235))
DIALOG_TREASURE_SLOTS = ((0.159, 0.288), (0.264, 0.288), (0.370, 0.288))
SEARCH_BTN = (0.043, 0.895)        # 左下「搜寻」圆钮（实机 gb_s12：中心约 (0.046,0.872)）
SEARCH_INPUT = (0.26, 0.71)        # 搜寻态顶部输入框
SEARCH_CLEAR_X = (0.531, 0.719)    # 输入框右端 X（清空）
SEARCH_RESULT = (0.14, 0.88)       # 第一张结果卡（实机 gb_s5 命中，卡片 0.10~0.18 × 0.80~0.97）
SEARCH_CARD_BOX = [0.07, 0.78, 0.25, 1.0]   # 结果卡「等级 N」文字区（OCR scale=1.5）
TEAM_POWER_BOX = [0.84, 0.11, 0.99, 0.20]     # 右上队伍战力（如 7,063,096）
TEAM_COOKIE_BOX = [0.20, 0.40, 0.80, 0.72]    # 队伍展示区里每只饼干旁的「90级/100级」标签
# 大师/无限难度一关要多队接力：队伍1 全灭后弹「选择下一组战斗队伍」（实机 14:57 失败截图 OCR）：
# 三行队伍按钮列 x≈0.742，行 y=0.341(全军覆没) / 0.483 / 0.625，能出战的队伍右侧是绿色「战斗」
NEXT_TEAM_BTN_X = 0.742
NEXT_TEAM_ROWS = (0.341, 0.483, 0.625)
BATTLE_TIMEOUT = 700.0    # 多队接力一场可能 5~10 分钟，300 秒不够
ATTR_LIST_X = 0.150

MAX_STEPS = 800      # 含战斗中等待步数；真正收口靠票尽/无解锁/30 场上限


def _today(offset_hours=0):
    import datetime
    d = datetime.datetime.now() - datetime.timedelta(hours=offset_hours or 0)
    return d.strftime("%Y%m%d")


def _green_at(img, cx, cy, r=0.018):
    """按钮/箭头是否绿色（归一化中心，0~1）。"""
    if img is None:
        return False
    h, w = img.shape[:2]
    x0, x1 = max(0, int((cx - r) * w)), min(w, int((cx + r) * w))
    y0, y1 = max(0, int((cy - r) * h)), min(h, int((cy + r) * h))
    if x1 <= x0 or y1 <= y0:
        return False
    try:
        import cv2
        import numpy as np
        roi = img[y0:y1, x0:x1]
        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        m = cv2.inRange(hsv, np.array([35, 90, 90]), np.array([95, 255, 255]))
        return float(cv2.countNonZero(m)) / max(1, m.size) > 0.30
    except Exception:
        return False


def _red_at(img, cx, cy, r=0.012):
    """法宝按钮右上角小红点是否存在。"""
    if img is None:
        return False
    h, w = img.shape[:2]
    x0, x1 = max(0, int((cx - r) * w)), min(w, int((cx + r) * w))
    y0, y1 = max(0, int((cy - r) * h)), min(h, int((cy + r) * h))
    if x1 <= x0 or y1 <= y0:
        return False
    try:
        import cv2
        import numpy as np
        roi = img[y0:y1, x0:x1]
        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        m = cv2.inRange(hsv, np.array([0, 140, 120]), np.array([12, 255, 255]))
        return float(cv2.countNonZero(m)) / max(1, m.size) > 0.15
    except Exception:
        return False


class GuardianBattleTask(YanshiTask):
    """守护之战：复用 YanshiTask 的冒险/赛季导航与 OCR helpers。"""

    key = "guardian_battle"
    label = "守护之战"
    daily = True
    day_offset_hours = 0

    def __init__(self):
        super().__init__()
        self.state_path = os.path.join(DATA_DIR, "guardian_battle_state.json")
        self._state_all = self._load_state()
        self._season = ""
        self._infinite = False
        self._chest_opened = 0
        self._battle_rounds = 0
        self._unknown_streak = 0
        self._unknown_cycles = 0
        # 2026-12-28 实机：点开始后弹出「队伍设置确认」（队伍未满提示），
        # 之前判成 prep 导致反复点开始战斗 176 次。
        self._in_battle = False
        self._in_fight = False
        self._battle_unknown = 0
        self._battle_start = 0.0
        self._battle_last_log = -10.0
        self._prep_stall = 0
        self._no_level = False
        self._grace_until = 0.0
        self._team_count = len(COOKIES)   # 本次配好几只饼干；_setup_team 开头清零
        self._team_tried = False

    # ---------------- 状态持久化（按账号，0 点换日） ----------------
    def _load_state(self):
        try:
            with open(self.state_path, "r", encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}

    def _save_state(self):
        try:
            os.makedirs(DATA_DIR, exist_ok=True)
            tmp = self.state_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self._state_all, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.state_path)
        except Exception:
            pass

    def _account(self, dev):
        s = str(getattr(dev, "serial", "") or "")
        st = self._state_all.get(s)
        if not isinstance(st, dict):
            st = {}
            self._state_all[s] = st
        return st

    @staticmethod
    def _day():
        return _today(0)

    # ---------------- 界面分类 ----------------
    def _tpl(self, img, key, thr=0.88):
        return V.find_tpl_pos(img, TPL[key], BOX[key], thr)

    def _on_list(self, img, its=None):
        its = its if its is not None else self._ocr(img)
        if self._tpl(img, "list_title", 0.85)["score"] >= 0.85:
            return True
        return bool(self._has(its, ["战斗清单"], [0.55, 0.08, 0.82, 0.22])
                    and self._has(its, ["守护之战第"]))

    def _on_season_page(self, img, its):
        # 必须赛季页卡片模板命中，或同时读出两个赛季卡片标题；
        # 只凭单个「守护之战」字样会在战斗画面 OCR 噪声时误判成赛季页。
        if self._tpl(img, "season_card", 0.85)["score"] >= 0.85:
            return True
        box = [0.0, 0.12, 1.0, 0.86]
        hits = sum(1 for w in ("公会讨伐战", "守护之战", "实证战场")
                   if self._has(its, [w], box))
        return hits >= 2

    @staticmethod
    def _on_team_setup(its):
        """守护之战队伍设置页：标题「守护之战队伍设置」+ 右侧「全部解除」。"""
        s = " ".join(it["text"] for it in its or [])
        return "全部解除" in s and ("队伍设置" in s or "队伍设定" in s)

    @staticmethod
    def _on_cookie_search(its):
        """队伍设置页的搜寻态：底部输入框占位文字或左下「上一页」。"""
        s = " ".join(it["text"] for it in its or [])
        if "请输入欲搜寻" in s or "欲搜寻的饼干名字" in s:
            return True
        return "上一页" in s and ("队伍设置" in s or "队伍设定" in s)

    @staticmethod
    def _on_treasure_pick(its):
        return any("装备宝物" in it["text"] for it in its or [])

    def _on_team_confirm(self, its):
        """队伍未满提示弹窗：标题「队伍设置确认」+ 正文「确定要开始吗？」。"""
        return bool(self._has(its, ["队伍设置确认"], [0.25, 0.28, 0.75, 0.48])
                    or self._has(its, ["确定要开始吗"], [0.25, 0.45, 0.75, 0.65]))

    @staticmethod
    def _on_next_team(its):
        """大师/无限难度一关多队接力：队伍1 覆没后弹「选择下一组战斗队伍」。"""
        s = " ".join(it.get("text") or "" for it in its or [])
        if "选择下一组" in s or "下一组战斗队伍" in s:
            return True
        return "全军覆没" in s and "最终分数" not in s

    def _on_prep(self, img, its=None):
        its = its if its is not None else self._ocr(img)
        if self._tpl(img, "start", 0.85)["score"] >= 0.85:
            return True
        # ★ 2026-12-30 实机 16416：无限难度准备页按钮文案由「开始战斗」变成
        #   「战斗开始」，旧 gb_start_btn 模板 0.00、OCR 也只认「开始战斗」→
        #   判 unknown → 连续按返回键回清单再点「无限进入」死循环 1 小时（9794 行日志）。
        #   用「战斗开始/开始战斗」+ 左下队伍设置（模板或 OCR）双证据稳认准备页。
        if self._has(its, ["开始战斗", "战斗开始"], [0.72, 0.82, 1.0, 1.0]):
            if (self._tpl(img, "team_setup", 0.85)["score"] >= 0.85
                    or self._has(its, ["队伍设置"], [0.0, 0.85, 0.20, 1.0])):
                return True
        return False

    def _on_treasure(self, img, its=None):
        its = its if its is not None else self._ocr(img)
        if self._tpl(img, "treasure_title", 0.85)["score"] >= 0.85:
            return True
        return bool(self._has(its, ["强化阶段"], [0.20, 0.20, 0.75, 0.40])
                    and self._has(its, ["强化法宝"]))

    def _on_ticket(self, img, its=None):
        its = its if its is not None else self._ocr(img)
        if self._tpl(img, "ticket_title", 0.85)["score"] >= 0.85:
            return True
        return bool(self._has(its, ["入场券"], [0.30, 0.20, 0.72, 0.42])
                    and self._has(its, ["补充"]))

    def _classify(self, img, its=None):
        its = its if its is not None else self._ocr(img)
        s = " ".join(it["text"] for it in its)
        # 弹窗优先于底层页面
        if self._on_ticket(img, its):
            return "ticket"
        if self._tpl(img, "rank_done", 0.85)["score"] >= 0.85:
            return "rankup"
        if ("已升至" in s and "点击完成" in s):
            return "rankup"
        if self._on_treasure(img, its):
            return "treasure"
        if self._on_treasure_pick(its):
            return "treasure_pick"
        if self._on_cookie_search(its):
            return "cookie_search"
        if self._on_team_setup(its):
            return "team_setup"
        if self._on_team_confirm(its):
            return "team_confirm"
        if self._on_next_team(its):
            return "next_team"
        if self._tpl(img, "ing_dlg", 0.85)["score"] >= 0.85 or "未装载配料" in s:
            return "ing_dlg"
        if self._tpl(img, "beacon_dlg", 0.85)["score"] >= 0.85 or "勇气烽火尚未启用" in s:
            return "beacon_dlg"
        if "已获得" in s and ("开启箱子" in s or "奖励" in s or "获得物品" in s):
            return "item"
        if self._tpl(img, "reward_title", 0.85)["score"] >= 0.85 or "获得关卡" in s:
            return "chest"
        if (self._tpl(img, "next", 0.85)["score"] >= 0.85
                or self._tpl(img, "leave", 0.85)["score"] >= 0.85
                or ("最终分数" in s and ("下一阶段" in s or "离开" in s))):
            return "result"
        if self._on_list(img, its):
            return "list"
        if self._on_prep(img, its):
            return "prep"
        if self._on_season_page(img, its):
            return "season"
        if self._on_adv(its):
            return "adv"
        if nav.in_main(img):
            return "main"
        return "unknown"

    # ---------------- 导航 ----------------
    def _tap_season_card(self, dev, img, its, log):
        p = self._tpl(img, "season_card", 0.85)
        if p["score"] >= 0.85:
            log("守护之战：赛季页命中卡片标题 @(%.3f,%.3f)" % (p["cx"], p["cy"]))
            dev.tap(p["cx"], p["cy"] + 0.16, "模板:守护之战卡片")
            return True
        h = self._has(its, ["守护之战"], [0.0, 0.12, 1.0, 0.86])
        if h:
            log("守护之战：OCR 命中卡片标题 @(%.3f,%.3f)" % (h["cx"], h["cy"]))
            dev.tap(h["cx"], min(0.62, h["cy"] + 0.16), "OCR:守护之战卡片")
            return True
        return False

    @staticmethod
    def _read_season(its):
        for it in its or []:
            m = re.search(r"守护之战第\s*([0-9]+)\s*-\s*([0-9]+)\s*季", it["text"])
            if m:
                return "%s-%s" % (m.group(1), m.group(2))
        return ""

    @staticmethod
    def _read_tickets(its):
        """右上票券 x/y；读不出返回 -1。"""
        for it in its or []:
            if it["cy"] > 0.12 or not (0.42 < it["cx"] < 0.68):
                continue
            m = re.search(r"(\d{1,2})\s*/\s*(\d{1,2})", YanshiTask._norm(it["text"]))
            if m:
                return int(m.group(1))
        return -1

    def _wait_state_change(self, dev, prev, timeout=12.0):
        """点击后等待画面切到新状态（过渡帧/加载帧不算，继续等）。

        返回 (state, img, its)；超时返回最后一次分类结果。
        """
        t0 = time.time()
        last = (prev, None, [])
        while time.time() - t0 < timeout:
            dev.sleep(1.0)
            img = dev.cap()
            if img is None:
                continue
            its = self._ocr(img)
            st = self._classify(img, its)
            last = (st, img, its)
            if st in ("unknown", prev):
                continue
            return last
        return last

    @staticmethod
    def _same_frame(a, b):
        if a is None or b is None:
            return False
        if a.shape[:2] != b.shape[:2]:
            return False
        try:
            import cv2
            ga = cv2.resize(cv2.cvtColor(a, cv2.COLOR_BGR2GRAY), (32, 18))
            gb = cv2.resize(cv2.cvtColor(b, cv2.COLOR_BGR2GRAY), (32, 18))
            return float(abs(ga.astype("int16") - gb.astype("int16")).mean()) < 2.5
        except Exception:
            return False

    def _swipe_list(self, dev):
        """在卡片文字列（x≈0.50，避开右侧「进入」按钮）上滑一屏。"""
        dev.swipe(0.50, 0.80, 0.50, 0.30, 420)
        dev.sleep(0.7)

    def _find_green_enter(self, img, its):
        """返回 (最下面的绿色进入按钮, 去重后的全部进入按钮)。"""
        hits = []
        p = self._tpl(img, "enter", 0.85)
        if p["score"] >= 0.85:
            hits.append({"cx": p["cx"], "cy": p["cy"]})
        try:
            for it in ocr.read_text(img, BOX["enter"]):
                if "进入" in it["text"]:
                    hits.append({"cx": it["cx"], "cy": it["cy"]})
        except Exception:
            pass
        uniq = []
        for h in hits:
            if not any(abs(h["cy"] - u["cy"]) < 0.05 and abs(h["cx"] - u["cx"]) < 0.06
                       for u in uniq):
                uniq.append(h)
        greens = [h for h in uniq if _green_at(img, h["cx"], h["cy"], 0.020)]
        greens.sort(key=lambda h: h["cy"], reverse=True)
        return (greens[0] if greens else None), uniq, greens

    @staticmethod
    def _difficulty_status(its, greens):
        """按难度从低到高逐个看：返回 [(难度, 是否已解锁)]。

        「已解锁」= 该难度行右侧有绿色「进入」按钮（行的难度标签 y 与按钮 y 大致同高）。
        """
        out = []
        for w in ("简单", "普通", "困难", "专家", "大师", "无限"):
            for it in its or []:
                if w in YanshiTask._norm(it["text"]) and 0.30 < it["cx"] < 0.66:
                    unlocked = any(abs(g["cy"] - it["cy"]) < 0.10 for g in greens)
                    out.append((w, unlocked))
                    break
        return out

    @staticmethod
    def _difficulty_of(img, btn):
        """读按钮上方卡片的难度标签（简单/普通/困难/专家/大师/无限）。"""
        box = [0.34, max(0.0, btn["cy"] - 0.26), 0.68, min(1.0, btn["cy"] - 0.01)]
        try:
            txt = " ".join(it["text"] for it in ocr.read_text(img, box))
        except Exception:
            txt = ""
        for w in ("无限", "大师", "专家", "困难", "普通", "简单"):
            if w in txt:
                return w
        return ""

    def _pick_and_enter(self, dev, img, its, log):
        """先看当前画面（上方难度）有没有已解锁的绿色「进入」，没有再一屏屏下滑。"""
        self._no_level = False
        if self._classify(img, its) != "list":
            log("守护之战：已不在战斗清单（已进关）→ 跳过选关")
            return True

        log("守护之战：战斗清单 → 先看当前画面有没有已解锁的绿色「进入」，没有再下滑")
        cur, cur_its = img, its
        best, all_hits = None, []
        prev = cur
        swiped = 0
        for i in range(7):
            best, all_hits, greens = self._find_green_enter(cur, cur_its)
            stat = self._difficulty_status(cur_its, greens)
            if stat:
                log("守护之战：难度逐个看（第 %d 屏）→ %s"
                    % (i + 1, "，".join("%s:%s" % (d, "可进入" if ok else "未解锁")
                                        for d, ok in stat)))
            if best is not None:
                if swiped:
                    log("守护之战：下滑 %d 次后找到已解锁的绿色「进入」" % swiped)
                break
            if i == 6:
                break
            self._swipe_list(dev)
            nxt = dev.cap()
            if nxt is None:
                return False
            if self._same_frame(prev, nxt):
                log("守护之战：列表已滑到底（第 %d 次后画面不再变化），仍没有绿色「进入」" % (i + 1))
                cur = nxt
                cur_its = self._ocr(cur)
                break
            # 画面变了：确认还是清单页（切到准备/补票页就直接算成功）
            nxt_its = self._ocr(nxt)
            st = self._classify(nxt, nxt_its)
            if st != "list":
                if st == "unknown":
                    st, nxt, nxt_its = self._wait_state_change(dev, "list", timeout=15.0)
                if st in ("prep", "ticket"):
                    log("守护之战：列表已切到%s页 → 无需继续选关"
                        % ("准备" if st == "prep" else "补票"))
                    return True
                if st != "list":
                    return True
                nxt = dev.cap() or nxt
                nxt_its = self._ocr(nxt)
                if self._classify(nxt, nxt_its) != "list":
                    return True
            prev = nxt
            cur, cur_its = nxt, nxt_its
            swiped += 1

        if best is None:
            # 复核一次，排除滑屏/动画未稳造成的假阴性
            dev.sleep(1.2)
            again = dev.cap()
            if again is not None:
                again_its = self._ocr(again)
                st_again = self._classify(again, again_its)
                if st_again in ("prep", "ticket"):
                    log("守护之战：复核时已切到%s页" % ("准备" if st_again == "prep" else "补票"))
                    return True
                if st_again == "list":
                    best, all_hits, _g = self._find_green_enter(again, again_its)
                    if best is not None:
                        cur, cur_its = again, again_its
            if best is None:
                self._no_level = True
                log("守护之战：今日没有已解锁的「进入」按钮（全部上锁或票=0）→ 今天不再进")
                return False

        for attempt in range(2):
            level = self._difficulty_of(cur, best)
            self._infinite = (level == "无限")
            self._chest_opened = 0
            log("守护之战：点击「%s」难度的进入 @(%.3f,%.3f)（无限难度=%s，共 %d 个进入）"
                % (level or "未知", best["cx"], best["cy"], self._infinite, len(all_hits)))
            dev.tap(best["cx"], best["cy"], "模板:守护之战进入")
            st, nimg, nits = self._wait_state_change(dev, "list", timeout=15.0)
            if st not in ("list", "unknown"):
                if st == "prep":
                    log("守护之战：已进入关卡准备页（难度=%s）" % (level or "认不出"))
                elif st == "ticket":
                    log("守护之战：进入时弹出入场券补充弹窗")
                return True
            if st == "list" and attempt == 0:
                # 点击可能被加载/动画吃掉：在当前画面重新定位再点一次
                log("守护之战：点击进入后仍在战斗清单 → 重新定位再点一次")
                cur = dev.cap()
                if cur is None:
                    return False
                cur_its = self._ocr(cur)
                best, all_hits, _g = self._find_green_enter(cur, cur_its)
                if best is None:
                    rev = dev.cap()
                    if rev is not None:
                        rits = self._ocr(rev)
                        if self._classify(rev, rits) != "list":
                            return True
                    self._no_level = True
                    return False
                continue
            if st == "unknown":
                log("守护之战：点击进入后仍在加载（无画面变化）→ 交回主循环等待")
                return True
            log("守护之战：点击进入后仍在战斗清单（已重试一次）→ 本轮停手")
            return False
        return False

    # ---------------- 法宝升级（每天第一票，勾选属性，最高 30） ----------------
    def _upgrade_treasures(self, dev, log):
        img = dev.cap()
        if img is None:
            return False
        p = self._tpl(img, "treasure_btn", 0.85)
        cx, cy = (p["cx"], p["cy"]) if p["score"] >= 0.85 else (0.615, 0.930)
        # 用户：看法宝右上角有没有小红点，有的话才进
        if not _red_at(img, 0.678, 0.892):
            log("守护之战：法宝按钮无红点 → 不进法宝界面")
            return True
        log("守护之战：法宝有红点 → 进入法宝升级")
        dev.tap(cx, cy, "模板:法宝按钮")
        dev.sleep(1.4)
        picked = [k for k, _ in TREASURE_ATTRS if FEAT.on("guardian_treasure", k)]
        if not picked:
            log("守护之战：法宝属性一项未勾选 → 退出法宝界面")
            dev.back()
            dev.sleep(0.8)
            return True
        # 先滑到列表顶
        dev.swipe(0.15, 0.34, 0.15, 0.84, 360)
        dev.sleep(0.5)
        upgrades = 0
        seen_scan = 0
        while seen_scan < 4 and upgrades < 120:
            cur = dev.cap()
            if cur is None:
                break
            if self._classify(cur) != "treasure":
                break
            its = self._ocr(cur, BOX["attr_list"])
            matched = []
            for it in its:
                for k, nm in TREASURE_ATTRS:
                    if k in picked and nm in it["text"].replace(" ", ""):
                        matched.append((it["cy"], k, nm))
            advanced = False
            for cy_i, k, nm in matched:
                cur = dev.cap()
                if cur is None or self._classify(cur) != "treasure":
                    break
                dev.tap(ATTR_LIST_X, cy_i, "OCR:法宝属性" + nm)
                dev.sleep(0.5)
                chk = dev.cap()
                if chk is None:
                    continue
                lv = self._read_attr_level(chk)
                if lv is None or lv >= MAX_TREASURE_LV:
                    log("守护之战：法宝「%s」%s → 已满级，跳过"
                        % (nm, ("+%d" % lv) if lv is not None else ""))
                    continue
                up = self._tpl(chk, "upgrade", 0.85)
                ux = up["cx"] if up["score"] >= 0.85 else 0.835
                uy = up["cy"] if up["score"] >= 0.85 else 0.782
                if not _green_at(chk, ux, uy, 0.030):
                    log("守护之战：法宝「%s」强化按钮灰/材料不足 → 跳过" % nm)
                    continue
                dev.tap(ux, uy, "模板:强化法宝")
                dev.sleep(0.6)
                upgrades += 1
                advanced = True
                log("守护之战：法宝「%s」升级 +%d" % (nm, min(lv + 1, MAX_TREASURE_LV)))
            if advanced:
                seen_scan = 0
            else:
                seen_scan += 1
            dev.swipe(0.15, 0.82, 0.15, 0.30, 400)
            dev.sleep(0.5)
        log("守护之战：法宝升级检查结束，共升级 %d 次" % upgrades)
        dev.back()
        dev.sleep(0.8)
        return True

    @staticmethod
    def _read_attr_level(img):
        try:
            its = ocr.read_text(img, BOX["attr_lv"])
        except Exception:
            return None
        for it in its:
            m = re.search(r"目前\s*\+?\s*(\d{1,2})\s*/\s*最大\s*\+?\s*(\d{1,2})",
                          it["text"].replace(" ", ""))
            if m:
                return int(m.group(1))
        return None

    # ---------------- 队伍配置（每账号每赛季一次） ----------------
    @staticmethod
    def _find_text(its, sub, box=None):
        """在 OCR 结果里找含 sub 的那一项；box=[x0,y0,x1,y1] 限定时只看框内。"""
        for it in its or []:
            if sub in (it.get("text") or ""):
                if box is None or (box[0] <= it["cx"] <= box[2]
                                   and box[1] <= it["cy"] <= box[3]):
                    return it
        return None

    @staticmethod
    def _count_team_cookies(its):
        """数队伍展示区里的「90级/100级」标签 = 已上阵饼干数（实机 5 只各 1 个）。"""
        box = TEAM_COOKIE_BOX
        n = 0
        for it in its or []:
            if not (box[0] <= it["cx"] <= box[2] and box[1] <= it["cy"] <= box[3]):
                continue
            if re.fullmatch(r"\d{1,3}\s*级", (it["text"] or "").replace(" ", "")):
                n += 1
        return n

    @staticmethod
    def _read_team_power(its):
        """读右上角队伍战力（如 7,063,096）；读不出返回 0。"""
        for it in its or []:
            if not (TEAM_POWER_BOX[0] <= it["cx"] <= TEAM_POWER_BOX[2]
                    and TEAM_POWER_BOX[1] <= it["cy"] <= TEAM_POWER_BOX[3]):
                continue
            m = re.findall(r"\d[\d,]{4,}", it["text"] or "")
            if m:
                try:
                    return int(m[0].replace(",", ""))
                except ValueError:
                    pass
        return 0

    def _dismiss_empty_warn(self, dev, log):
        """关掉「至少必须派出1个饼干」提示弹窗（清空队伍后必弹，模态挡住所有点击）。"""
        for _ in range(3):
            cur = dev.cap()
            if cur is None:
                break
            its = self._ocr(cur)
            if self._find_text(its, "至少必须派出") is None:
                break
            okb = self._find_text(its, "确认", [0.42, 0.63, 0.58, 0.79])
            dev.tap(okb["cx"] if okb is not None else 0.50,
                    okb["cy"] if okb is not None else 0.704, "OCR:空队提示确认")
            log("守护之战：关掉「至少必须派出1个饼干」提示")
            dev.sleep(1.0)

    def _setup_team(self, dev, log):
        """守护之战队伍设置：按指定阵容手动配（2026-12-28 用户：不要「快速上阵」）。

        准备页左下「队伍设置」→ 队伍1 → 全部解除（清空旧阵容）
        → 关掉「至少必须派出1个饼干」确认弹窗（不点掉会挡住后面所有点击）
        → 点宝物槽1 开「装备宝物」弹窗，一次装 3 件指定宝物（用星星塔 _find_visible_treasure 找图标）
        → 点「搜寻」→ 逐只：清空输入框 → 输入名字（ADBKeyboard 中文）→ 回车 → 校验结果卡 → 点第一张卡上阵
        → 返回键退出搜寻/队伍设置回准备页。
        self._team_count 记实际配进队伍的饼干数（5 只全到才写本赛季已配置）。
        """
        self._team_count = 0
        hit_n = 0
        img = dev.cap()
        if img is None:
            return False
        p = self._tpl(img, "team_setup", 0.85)
        dev.tap(p["cx"] if p["score"] >= 0.85 else 0.075,
                p["cy"] if p["score"] >= 0.85 else 0.924, "模板:队伍设置")
        dev.sleep(1.8)
        # 1) 等队伍设置页（读到「全部解除」才算）
        setup_its = None
        for _ in range(12):
            cur = dev.cap()
            if cur is None:
                continue
            its = self._ocr(cur)
            if self._on_team_setup(its):
                setup_its = its
                break
            dev.sleep(0.8)
        if setup_its is None:
            log("守护之战：队伍设置页没就绪 → 取消开战")
            dev.back()
            return False
        # 2) 选队伍 1
        dev.tap(TEAM_TAB1[0], TEAM_TAB1[1], "图色:队伍页签1")
        dev.sleep(0.8)
        # 3) 全部解除（清空旧阵容）
        cur = dev.cap()
        its = self._ocr(cur) if cur is not None else setup_its
        hit = self._find_text(its, "全部解除")
        if hit is not None:
            dev.tap(hit["cx"], hit["cy"], "OCR:全部解除")
        else:
            dev.tap(0.882, 0.240, "图色:全部解除")
        log("守护之战：队伍设置 → 点「全部解除」清空旧阵容")
        dev.sleep(1.5)
        # 4) 关掉「至少必须派出1个饼干」提示（清空后必弹；不关会挡住后面所有点击）
        self._dismiss_empty_warn(dev, log)
        # 5) 三个指定宝物：点槽1 开一次「装备宝物」弹窗，三件装完才关
        st = StarTowerTask()
        cur = dev.cap()
        if cur is not None:
            dev.tap(TEAM_TREASURE_SLOTS[0][0], TEAM_TREASURE_SLOTS[0][1], "图色:宝物槽1")
            dev.sleep(1.8)
            chk = dev.cap()
            opened = bool(chk is not None and self._on_treasure_pick(self._ocr(chk)))
            if not opened:
                log("守护之战：宝物槽1 没打开「装备宝物」弹窗 → 跳过三个宝物")
                self._dismiss_empty_warn(dev, log)
            for i, tname in enumerate(TREASURES[:3]):
                if not opened:
                    break
                cp = dev.cap()
                if cp is None or not self._on_treasure_pick(self._ocr(cp)):
                    log("守护之战：装第%d件宝物时弹窗已关闭 → 停止装宝物" % (i + 1))
                    break
                pos = st._find_visible_treasure(dev, tname, log)
                if pos is None:
                    log("守护之战：宝物「%s」没在列表找到 → 跳过" % tname)
                    continue
                cp = dev.cap()
                if cp is not None and self._on_treasure_pick(self._ocr(cp)):
                    ds = DIALOG_TREASURE_SLOTS[i]
                    dev.tap(ds[0], ds[1], "图色:弹窗宝物槽%d" % (i + 1))
                log("守护之战：宝物 %s → 装备到槽%d" % (tname, i + 1))
                dev.sleep(0.8)
            if opened:
                dev.back()        # 三件都装完 → 只关一次弹窗，回队伍设置页
                dev.sleep(1.0)
        # 6) 切 ADBKeyboard 输中文（记下原输入法，结束恢复）
        orig_ime = ""
        try:
            orig_ime = (dev.adb.shell("settings get secure default_input_method")[1] or "").strip()
        except Exception:
            pass
        if not st._ensure_adb_keyboard(dev, log):
            log("守护之战：中文输入法不可用 → 放弃配置队伍并取消开战")
            if orig_ime and "adbkeyboard" not in orig_ime:
                try:
                    dev.adb.shell("ime set %s" % orig_ime)
                except Exception:
                    pass
            return False
        try:
            # 7) 点「搜寻」开搜索态
            cur = dev.cap()
            its = self._ocr(cur) if cur is not None else []
            in_search = self._on_cookie_search(its)
            if not in_search:
                sb = self._find_text(its, "搜寻", [0.0, 0.80, 0.12, 0.99])
                dev.tap(sb["cx"] if sb is not None else SEARCH_BTN[0],
                        sb["cy"] if sb is not None else SEARCH_BTN[1], "OCR/图色:搜寻")
                dev.sleep(1.5)
                cur = dev.cap()
                its = self._ocr(cur) if cur is not None else []
                in_search = self._on_cookie_search(its)
                if not in_search:
                    log("守护之战：点「搜寻」后没进搜寻态 → 停止配饼干")
            # 8) 逐只搜 5 个指定饼干：清空 → 输入 → 回车 → 有结果卡才点
            for cname in (COOKIES if in_search else []):
                q = COOKIE_SEARCH.get(cname, cname)   # 火精灵饼干 → 游戏内搜「火精灵」
                dev.tap(SEARCH_CLEAR_X[0], SEARCH_CLEAR_X[1], "图色:清空搜索框")
                dev.sleep(0.45)
                dev.tap(SEARCH_INPUT[0], SEARCH_INPUT[1], "图色:搜索输入框")
                dev.sleep(0.6)
                st._adb_input_text(dev, q)
                dev.sleep(0.6)
                try:
                    dev.adb.shell("input keyevent 66")
                except Exception:
                    pass
                dev.sleep(1.6)
                res = dev.cap()
                if res is None:
                    continue
                r_its = self._ocr(res)
                if not self._on_cookie_search(r_its):
                    log("守护之战：搜索「%s」后不在搜寻态 → 停止配饼干" % q)
                    break
                card_its = st._ocr(res, SEARCH_CARD_BOX, scale=1.5)
                if not any(("等级" in it["text"] or "级" in it["text"]) for it in card_its):
                    log("守护之战：饼干「%s」没有搜索结果 → 跳过" % cname)
                    continue
                dev.tap(SEARCH_RESULT[0], SEARCH_RESULT[1], "图色:搜寻结果卡")
                dev.sleep(1.3)
                hit_n += 1
                log("守护之战：饼干 %s → 配置进队伍（%d/%d）"
                    % (cname, hit_n, len(COOKIES)))
        finally:
            # 9) 恢复原输入法
            if orig_ime and "adbkeyboard" not in orig_ime:
                try:
                    dev.adb.shell("ime set %s" % orig_ime)
                except Exception:
                    pass
        # 10) 还在搜寻态（队伍区和右上战力仍显示）时先读队伍饼干数 + 战力，再退出
        cur = dev.cap()
        its = self._ocr(cur) if cur is not None else []
        cookies = self._count_team_cookies(its)
        power = self._read_team_power(its)
        if self._on_cookie_search(its):
            dev.back()            # 一次返回：退出搜寻态 → 回准备页
            dev.sleep(1.0)
        # 11) 核对（OCR 漏字时以点卡成功数兜底）
        cookies = max(cookies, hit_n)
        self._team_count = cookies
        log("守护之战：手动配队后上阵 %d/%d 只饼干，战力 %s"
            % (cookies, len(COOKIES), format(power, ",") if power else "读不出"))
        # 12) 关队伍设置页回准备页（多按一两次直到认出 prep）
        for _ in range(4):
            cur = dev.cap()
            if cur is None:
                break
            if self._classify(cur, self._ocr(cur)) == "prep":
                break
            dev.back()
            dev.sleep(1.0)
        log("守护之战：本次队伍配置完成（%d/%d 只饼干，战力 %s）"
            % (self._team_count, len(COOKIES), format(power, ",") if power else "0"))
        return True

    # ---------------- 主流程 ----------------
    def run(self, dev):
        log = dev.log
        if not (FEAT.any_on("guardian_battle") or FEAT.any_on("guardian_treasure")):
            log("守护之战：所有子功能均未勾选 → 跳过")
            self.completed_today = True
            return True
        acc = self._account(dev)
        today = self._day()
        if acc.get("done_day") == today and FEAT.on("guardian_battle", "fight"):
            log("守护之战：今日已完成，跳过")
            self.completed_today = True
            return True
        self._season = str(acc.get("season") or "")
        self._unknown_streak = 0
        self._unknown_cycles = 0
        self._in_battle = False
        self._in_fight = False
        self._battle_unknown = 0
        self._battle_start = 0.0
        self._battle_last_log = -10.0
        self._prep_stall = 0
        self._no_level = False
        self._grace_until = 0.0
        self._team_tried = False
        self._battle_rounds = 0

        def _finish(ok=True):
            acc["done_day"] = today
            self._save_state()
            self.completed_today = ok
            return ok

        for _step in range(MAX_STEPS):
            img = dev.cap()
            if img is None:
                log("守护之战：截不到画面 → 本轮停手")
                return False
            its = self._ocr(img)
            st = self._classify(img, its)
            # 2026-12-28 实机：战斗打了 3 分钟以上，中途 OCR 把战斗画面误判成赛季页，
            # 结果点屏幕中央 + 按返回键把战斗打断。已确认进入战斗后只认结算类状态。
            if self._in_fight:
                elapsed = time.time() - self._battle_start
                if st in ("chest", "result", "item", "rankup", "ticket"):
                    self._in_fight = False
                    self._in_battle = False
                elif st == "next_team":
                    # 一关多队接力：交回主循环处理（保留 _in_battle，继续等下一队打完）
                    self._in_fight = False
                elif elapsed > BATTLE_TIMEOUT:
                    log("守护之战：战斗等待 %.0f 秒仍无结算 → 返回键" % elapsed)
                    self._in_fight = False
                    self._in_battle = False
                    dev.back()
                    dev.sleep(1.0)
                    continue
                else:
                    if elapsed - self._battle_last_log >= 10.0:
                        log("守护之战：战斗中/结算加载中（%.0f 秒）→ 继续等待" % elapsed)
                        self._battle_last_log = elapsed
                    dev.sleep(2.0)
                    continue
            if st == "unknown":
                # 战斗/结算动画期间认不出画面很正常：耐心等，不能按返回键
                if self._in_battle:
                    self._battle_unknown += 1
                    if self._battle_unknown >= 2:
                        self._in_fight = True
                    elapsed = time.time() - self._battle_start
                    if elapsed > BATTLE_TIMEOUT:
                        log("守护之战：战斗等待 %.0f 秒仍无结算 → 返回键" % elapsed)
                        self._in_battle = False
                        self._in_fight = False
                        dev.back()
                        dev.sleep(1.0)
                    else:
                        if elapsed - self._battle_last_log >= 10.0:
                            log("守护之战：战斗中/结算加载中（%.0f 秒）→ 继续等待" % elapsed)
                            self._battle_last_log = elapsed
                        dev.sleep(2.0)
                    continue
                if time.time() < self._grace_until:
                    dev.sleep(1.0)
                    continue
                # 过渡/加载帧：先等，不立刻按返回键（避免把刚进的页面退回去）
                self._unknown_streak += 1
                if self._unknown_streak <= 2:
                    log("守护之战：过渡/加载画面（第 %d 次）→ 等待" % self._unknown_streak)
                    dev.sleep(1.2)
                elif self._unknown_streak == 3:
                    log("守护之战：连续 3 次认不出画面 → 返回键")
                    dev.back()
                    dev.sleep(1.0)
                    self._unknown_streak = 0
                    # 兜底：连续 3 轮「认不出→返回→又被清单拉回」= 卡在某个未识别界面
                    # （如按钮文案变化），当天收手交回主循环，别占死调度一小时。
                    self._unknown_cycles += 1
                    if self._unknown_cycles >= 3:
                        log("守护之战：连续 %d 轮认不出界面 → 今日收手，避免死循环" % self._unknown_cycles)
                        dev.save_fail_shot("guardian_unknown_cycle")
                        return _finish(True)
                else:
                    log("守护之战：连续 %d 次认不出画面 → 本轮停手" % self._unknown_streak)
                    dev.save_fail_shot("guardian_unknown")
                    return False
                continue
            self._unknown_streak = 0
            # 只有真正推进到准备/结算/补票才清零循环计数；退回清单.reload 不算进展
            if st in ("prep", "chest", "result", "item", "rankup", "ticket"):
                self._unknown_cycles = 0
            if st in ("main", "adv", "season", "list", "prep", "chest", "result",
                      "item", "rankup", "ticket"):
                # 刚点开始/关完弹窗后 8 秒内又拍到准备页 = 闪帧，不清 _in_battle，交给 prep 分支等待
                if not (st == "prep" and self._in_battle
                        and time.time() - self._battle_start < 8.0):
                    self._in_battle = False
                    self._battle_unknown = 0

            if st == "main":
                if not self._tap_adv(dev, img, its, log):
                    dev.save_fail_shot("guardian_adv")
                    return False
                self._wait_state_change(dev, "main", timeout=10.0)
            elif st == "adv":
                if not self._tap_season_tab(dev, its, log):
                    return False
                self._wait_state_change(dev, "adv", timeout=10.0)
            elif st == "season":
                if not self._tap_season_card(dev, img, its, log):
                    return False
                self._wait_state_change(dev, "season", timeout=12.0)
            elif st == "list":
                se = self._read_season(its)
                if se and se != self._season:
                    self._season = se
                    acc["season"] = se
                    self._save_state()
                    log("守护之战：赛季 %s" % se)
                if not self._pick_and_enter(dev, img, its, log):
                    if self._no_level:
                        # 账号所有关卡上锁 / 没票：今天不再轮询，明天 0 点后重试
                        return _finish(True)
                    return False
            elif st == "prep":
                # 刚点开始/关完弹窗 8 秒内又拍到准备页 = 闪帧（实机 14:46 配料确认后约 2 秒）：
                # 等待加载，不重复点「开始战斗」（之前会多记一场，还可能点进刚开的战斗）
                if self._in_battle and time.time() - self._battle_start < 8.0:
                    self._battle_unknown += 1
                    if self._battle_unknown >= 2:
                        self._in_fight = True
                    if self._battle_unknown == 1:
                        log("守护之战：刚开战仍拍到准备页（闪帧）→ 等待加载")
                    dev.sleep(1.5)
                    continue
                # 每天第一票检测法宝升级
                if acc.get("treasure_day") != today and FEAT.any_on("guardian_treasure"):
                    self._upgrade_treasures(dev, log)
                    acc["treasure_day"] = today
                    self._save_state()
                    continue
                # 每账号每赛季配置一次队伍：必须 全部解除 → 3 宝物 → 5 只饼干全部到位才记完成；
                # 只配到部分（例如搜索漏了）不写 team_season，下次进来重新全部解除再配。
                team_ready = (acc.get("team_season") == self._season
                              and int(acc.get("team_count") or 0) >= len(COOKIES))
                if (self._season and not team_ready and not self._team_tried
                        and FEAT.on("guardian_battle", "team")):
                    self._team_tried = True
                    if not self._setup_team(dev, log):
                        log("守护之战：配置失败 → 取消开战")
                        return False
                    if self._team_count >= len(COOKIES):
                        acc["team_season"] = self._season
                        acc["team_count"] = self._team_count
                        self._save_state()
                        log("守护之战：阵容已全部解除并重配完成（%d/%d）→ 本次记为本赛季已配置"
                            % (self._team_count, len(COOKIES)))
                    else:
                        acc.pop("team_season", None)
                        acc.pop("team_count", None)
                        self._save_state()
                        log("守护之战：阵容只配好 %d/%d 只饼干 → 本次先这样开打，下次进来重新全部解除再配"
                            % (self._team_count, len(COOKIES)))
                    continue
                if not FEAT.on("guardian_battle", "fight"):
                    log("守护之战：战斗清票未勾选 → 结束")
                    return _finish(True)
                if self._battle_rounds >= 30:
                    log("守护之战：本轮已打 30 场 → 收手，明天再来")
                    return _finish(True)
                p = self._tpl(img, "start", 0.85)
                if p["score"] >= 0.85:
                    sx, sy = p["cx"], p["cy"]
                else:
                    h = self._has(its, ["战斗开始", "开始战斗"], [0.72, 0.82, 1.0, 1.0])
                    sx, sy = (h["cx"], h["cy"]) if h else (0.900, 0.905)
                dev.tap(sx, sy, "模板:开始战斗")
                self._battle_rounds += 1
                self._in_battle = True
                self._in_fight = False
                self._battle_unknown = 0
                self._battle_start = time.time()
                self._battle_last_log = -10.0
                log("守护之战：第 %d 场开始战斗（挂机等待结算）" % self._battle_rounds)
                st2, _, nits2 = self._wait_state_change(dev, "prep", timeout=12.0)
                if st2 == "prep":
                    # 点了没反应：可能是票=0 或点击被吃。连两次无变化 → 视为今天已清票
                    self._in_battle = False
                    self._prep_stall += 1
                    tk = self._read_tickets(nits2)
                    if self._prep_stall >= 2:
                        log("守护之战：点开始战斗无反应（余票 %s）→ 视为今日已清票，明天再来"
                            % (tk if tk >= 0 else "?"))
                        return _finish(True)
                else:
                    self._prep_stall = 0
            elif st == "team_confirm":
                # 队伍未满（少于 5 只饼干）→「队伍设置确认」弹窗，点绿色「开始」继续
                btns = [it for it in ocr.read_text(img, [0.50, 0.64, 0.70, 0.79])
                        if "开始" in it["text"]]
                if btns:
                    dev.tap(btns[0]["cx"], btns[0]["cy"], "OCR:队伍设置确认开始")
                else:
                    dev.tap(0.597, 0.703, "图色:队伍设置确认开始")
                self._in_battle = True
                self._in_fight = False
                self._battle_unknown = 0
                self._battle_start = time.time()
                self._battle_last_log = -10.0
                log("守护之战：队伍未满提示弹窗 → 点开始继续")
                dev.sleep(0.8)
            elif st == "ing_dlg":
                self._battle_unknown = 0
                p = self._tpl(img, "ing_dlg", 0.85)
                btns = [it for it in ocr.read_text(img, [0.28, 0.65, 0.72, 0.85])
                        if "确认" in it["text"]] if p["score"] >= 0.85 else []
                if btns:
                    dev.tap(btns[0]["cx"], btns[0]["cy"], "OCR:未装配配料确认")
                else:
                    dev.tap(0.585, 0.755, "图色:未装配配料确认")
                self._in_battle = True
                self._in_fight = False
                self._battle_start = time.time()
                self._battle_last_log = -10.0
                log("守护之战：未装配配料弹窗 → 点确认")
                dev.sleep(1.0)
            elif st == "beacon_dlg":
                self._battle_unknown = 0
                # 勾选「不再显示该讯息」，再点「开始战斗」
                cb = self._tpl(img, "beacon_noshow", 0.80)
                if cb["score"] >= 0.80:
                    dev.tap(cb["cx"], cb["cy"], "模板:不再显示该讯息")
                    dev.sleep(0.4)
                btns = [it for it in ocr.read_text(img, [0.48, 0.62, 0.72, 0.78])
                        if "开始战斗" in it["text"]]
                if btns:
                    dev.tap(btns[0]["cx"], btns[0]["cy"], "OCR:勇气烽火开始战斗")
                else:
                    dev.tap(0.595, 0.700, "图色:勇气烽火开始战斗")
                self._in_battle = True
                self._in_fight = False
                self._battle_start = time.time()
                self._battle_last_log = -10.0
                log("守护之战：勇气烽火弹窗 → 不再显示并开始战斗")
                dev.sleep(2.0)
            elif st == "next_team":
                # 大师/无限难度一关多队接力：队伍1 全灭弹「选择下一组战斗队伍」→
                # 点能出战队伍行右侧的绿色「战斗」继续；全部队伍都覆没才返回键退出
                row_y = next((cy for cy in NEXT_TEAM_ROWS
                              if _green_at(img, NEXT_TEAM_BTN_X, cy, 0.030)), None)
                tap_x = NEXT_TEAM_BTN_X
                if row_y is None:
                    cand = [it for it in its
                            if "战斗" in (it.get("text") or "")
                            and "战斗力" not in (it.get("text") or "")
                            and 0.66 <= it["cx"] <= 0.86 and 0.28 <= it["cy"] <= 0.70]
                    if cand:
                        hit = min(cand, key=lambda it: it["cy"])
                        row_y, tap_x = hit["cy"], hit["cx"]
                if row_y is not None:
                    dev.tap(tap_x, row_y, "图色:下一组战斗队伍")
                    self._battle_start = time.time()
                    self._battle_last_log = -10.0
                    self._battle_unknown = 0
                    self._in_battle = True
                    self._in_fight = False
                    log("守护之战：上一队覆没 → 点下一组战斗队伍 @(%.3f,%.3f) 继续接力"
                        % (tap_x, row_y))
                    dev.sleep(1.0)
                else:
                    log("守护之战：所有队伍均覆没、没有可接力队伍 → 返回键退出本场")
                    dev.back()
                    self._in_battle = False
                    self._in_fight = False
                    dev.sleep(1.0)
            elif st == "chest":
                if not FEAT.on("guardian_battle", "chest"):
                    log("守护之战：开启文物箱未勾选 → 返回")
                    dev.back()
                    dev.sleep(0.8)
                    continue
                limit = 2 if self._infinite else 1
                if self._chest_opened < limit:
                    p = self._tpl(img, "chest", 0.85)
                    cx = p["cx"] if p["score"] >= 0.85 else 0.635
                    cy = p["cy"] if p["score"] >= 0.85 else 0.640
                    dev.tap(cx, cy, "模板:开启箱子")
                    self._chest_opened += 1
                    log("守护之战：开第 %d 个文物箱（本难度上限 %d）"
                        % (self._chest_opened, limit))
                    dev.sleep(5.0)
                    dev.tap(0.50, 0.50, "图色:收起获得物品")
                    dev.sleep(0.8)
                else:
                    log("守护之战：非无限难度/已开满 → 返回键退出箱子层")
                    dev.back()
                    dev.sleep(0.8)
            elif st == "item":
                dev.sleep(4.0)
                dev.tap(0.50, 0.50, "图色:收起获得物品")
                dev.sleep(0.8)
            elif st == "rankup":
                p = self._tpl(img, "rank_done", 0.85)
                if p["score"] >= 0.85:
                    dev.tap(p["cx"], p["cy"], "模板:点击完成")
                else:
                    h = self._has(its, ["点击完成"], [0.30, 0.84, 0.70, 1.0])
                    if h:
                        dev.tap(h["cx"], h["cy"], "OCR:点击完成")
                log("守护之战：升阶提示 → 点击完成")
            elif st == "result":
                is_inf = self._infinite
                self._chest_opened = 0
                p_next = self._tpl(img, "next", 0.85)
                p_leave = self._tpl(img, "leave", 0.85)
                if is_inf:
                    if p_leave["score"] >= 0.85:
                        dev.tap(p_leave["cx"], p_leave["cy"], "模板:离开")
                        log("守护之战：无限难度结果页 → 离开后再进入")
                    else:
                        dev.back()
                elif p_next["score"] >= 0.85:
                    dev.tap(p_next["cx"], p_next["cy"], "模板:下一阶段")
                    log("守护之战：非无限难度结果页 → 下一阶段")
                elif p_leave["score"] >= 0.85:
                    dev.tap(p_leave["cx"], p_leave["cy"], "模板:离开")
                    log("守护之战：无下一阶段 → 离开")
                else:
                    dev.back()
                # 下一阶段/离开都要重新加载页面，给 6 秒宽限别把过渡帧当认不出按返回键
                self._grace_until = time.time() + 6.0
                dev.sleep(1.0)
            elif st == "ticket":
                if FEAT.on("guardian_battle", "buy") and acc.get("bought_day") != today:
                    p = self._tpl(img, "ticket_buy", 0.85)
                    if p["score"] >= 0.85:
                        dev.tap(p["cx"], p["cy"], "模板:钻石补票")
                        acc["bought_day"] = today
                        self._save_state()
                        log("守护之战：入场券用尽 → 钻石补票一次")
                        continue
                p = self._tpl(img, "ticket_cancel", 0.85)
                if p["score"] >= 0.85:
                    dev.tap(p["cx"], p["cy"], "模板:补票取消")
                else:
                    dev.back()
                log("守护之战：补票弹窗 → 取消，今日任务完成")
                return _finish(True)
            elif st in ("team_setup", "cookie_search", "treasure_pick"):
                if self._in_battle:
                    # 战斗/加载中 OCR 噪声误判成队伍设置层（实机 14:46 连按 6 次返回键，幸好加载帧忽略）：
                    # 已点开始就只等结算，绝不按返回键
                    self._battle_unknown += 1
                    if self._battle_unknown >= 2:
                        self._in_fight = True
                    elapsed = time.time() - self._battle_start
                    if elapsed - self._battle_last_log >= 10.0:
                        log("守护之战：战斗中误判为队伍设置层（%s）→ 继续等待" % st)
                        self._battle_last_log = elapsed
                    dev.sleep(2.0)
                    continue
                log("守护之战：停在队伍设置层（%s）→ 返回键退回准备页" % st)
                dev.back()
                dev.sleep(1.0)
            else:
                dev.sleep(0.8)
        log("守护之战：达到最大步数 → 本轮收手")
        return False
