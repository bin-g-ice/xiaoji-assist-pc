# -*- coding: utf-8 -*-
"""3周年纪念庆典（新赛季三合一活动；对齐手机版 功能/周年庆典.js）：

主界面右侧「周年庆典」→ 3周年纪念庆典大界面 → 三个可独立勾选的子功能
（默认全开，任务设置里逐项勾选）：

1) 特别热气球：点大界面中央热气球图标 →「3周年庆典探险基地」→「探险开始」；
   发车后大界面出现数小时倒计时（实测 8 小时），按倒计时到点自动回来收结算，
   不再写死「一天一次」。
2) 苹果糖饼干的幸运骰子：点左侧**上方骰子图标**（不是文字）→ 勾「一次使用所有骰子」
   → 点右下「掷骰子」（按钮有「免费」/「40/1」两种）→ 使用弹窗点「最多」+
   「一次使用所有骰子」→ 投掷完毕点「点击完成」→ 循环直到骰子用完。
3) 3周年纪念展：点右侧**上方画框图标** → 空白画卷点「一次回忆」→ 弹窗点「最多」+
   「回忆拼图」→「已获得 / 点击以继续」→ 可能弹「自选宝箱已移至仓库 / 确认」
   → 拼完进入动画点右上「跳过」→ 绿色「领取」→ 右侧箭头去下一个没拼完的；
   道具不足弹窗点「确认」→ 今日完成、明天再来。

★ 安全闸：所有点击前先 _classify 识别界面，只点明确界面上的已确认按钮；
  认不出只观察、超时存现场图停手，绝不盲点货币栏/商城。
"""
import re
import time

import cv2

from .base import Task
from ..core import cooldown as CD, nav, ocr, settings, vision as V

TPL = {
    "entry": "anniv_entry.png",
    "balloon": "anniv_hub_balloon.png",
    "dice": "anniv_hub_dice.png",
    "museum": "anniv_hub_museum.png",
    "skip": "anniv_story_skip.png",
}

BOX = {
    "entry": [0.75, 0.64, 0.98, 0.90],
    "balloon": [0.35, 0.05, 0.65, 0.55],
    "dice": [0.08, 0.20, 0.30, 0.50],
    "museum": [0.65, 0.25, 0.87, 0.56],
    "skip": [0.88, 0.00, 1.00, 0.15],
}

THR = {
    "entry": 0.72,     # 角标数字会变（38/47），核心「周年庆典」文字稳定
    "balloon": 0.86,
    "dice": 0.86,
    "museum": 0.86,
    "skip": 0.85,
}

# 复选框「一次使用所有骰子」绿色勾的 ROI 与绿色像素阈值
# ★ 2026-12-24：720p 下 ROI 只剩 1620 像素，绝对阈值 1150 永远达不到 → 一直判「未勾选」
#   → 反复点复选框把它来回开关。改为按 ROI 面积比例判定（1080p 实机 1150/3618≈0.318）。
CHECK_BOX = [0.585, 0.855, 0.620, 0.905]
CHECK_GREEN_PX = 1150
CHECK_GREEN_RATIO = 0.318
# OCR 在 720p 常把「一次使用所有骰子」的「一」漏掉（读成「次使用所有骰子」）→ 多写法匹配
DICE_USEALL_WORDS = ("一次使用所有骰子", "次使用所有骰子", "使用所有骰子", "所有骰子")

SUB_KEYS = (
    ("balloon", "特别热气球"),
    ("dice", "幸运骰子"),
    ("museum", "3周年纪念展"),
)


class AnniversaryTask(Task):
    key = "anniversary"
    label = "周年庆典"
    daily = True

    def __init__(self):
        self.completed_today = None
        self.defer_until = None   # 特别热气球按真实倒计时约到点再跑（runner 机制）

    # ---------------- 基础 helpers ----------------
    @staticmethod
    def _norm(s):
        # OCR 常把「骰」认成「般」（幸运般子 / 掷般子）→ 统一归一
        return re.sub(r"\s+", "", str(s or "")).replace("般子", "骰子")

    def _its(self, img, box=None, scale=1.0):
        try:
            return ocr.read_text(img, box, scale=scale) if box else ocr.read_text(img)
        except Exception:
            return []

    def _has(self, its, words, box=None):
        for it in its or []:
            t = self._norm(it.get("text"))
            if not t:
                continue
            if box is not None:
                if not (box[0] <= it.get("cx", -1) <= box[2]
                        and box[1] <= it.get("cy", -1) <= box[3]):
                    continue
            if any(w in t for w in words):
                return it
        return None

    def _find(self, its, words, box=None):
        """返回命中项列表（按 y 排序）。"""
        out = []
        for it in its or []:
            t = self._norm(it.get("text"))
            if not t:
                continue
            if box is not None:
                if not (box[0] <= it.get("cx", -1) <= box[2]
                        and box[1] <= it.get("cy", -1) <= box[3]):
                    continue
            if any(w in t for w in words):
                out.append(it)
        return sorted(out, key=lambda x: x.get("cy", 0))

    def _tpl(self, img, name, thr=None):
        return V.find_tpl_pos(img, TPL[name], BOX[name],
                              THR[name] if thr is None else thr)

    def _tap(self, dev, x, y, why, log):
        log("点击 %s @(%.3f,%.3f)" % (why, x, y))
        dev.tap(x, y, why)
        dev.sleep(0.8)

    def _tap_item(self, dev, it, why, log, dy=0.0):
        if it is None:
            return False
        self._tap(dev, float(it["cx"]), float(it["cy"]) + dy, why, log)
        return True

    def _classify(self, img, its=None):
        """只做界面识别，不产生任何点击。"""
        if img is None:
            return "none"
        its = its if its is not None else self._its(img)
        txt = " ".join(self._norm(it.get("text")) for it in its)
        # 过场动画
        if self._has(its, ["AUTO"], [0.55, 0.00, 0.68, 0.13]) or \
                self._tpl(img, "skip")["score"] >= THR["skip"]:
            return "story"
        # 热气球探险基地
        if self._has(its, ["3周年庆典探险基地", "探险开始"]) or \
                self._has(its, ["3周年特别热气球"]):
            return "balloon_base"
        # ★ 2026-12-28 16448 实机：骰子 0/1 时弹「以下道具不足 / 0/1 骰子 / 前往商城 / 右上 X」
        #   模态弹窗，背景「苹果糖饼干的幸运骰子」「掷骰子」仍可读 → 旧逻辑判 dice_main →
        #   死循环反复点「掷骰子」（弹窗挡住复选框又判未勾上）。必须先于 dice_main 判出来：
        #   带「前往商城」或背景是骰子页 = 骰子道具不足；否则是纪念展道具不足（绿色「确认」）。
        if self._has(its, ["以下道具不足"], [0.20, 0.25, 0.80, 0.52]):
            if self._has(its, ["前往商城"], [0.28, 0.58, 0.74, 0.84]) \
                    or self._has(its, ["掷骰子"], [0.75, 0.68, 0.99, 0.92]) \
                    or self._has(its, ["苹果糖饼", "幸运骰子", "幸运般子"], [0.10, 0.08, 0.90, 0.25]):
                return "dice_shortage"
            return "museum_shortage"
        # 幸运骰子：投掷结算 / 使用弹窗 / 主界面
        if self._has(its, ["投掷完毕"], [0.25, 0.08, 0.75, 0.25]):
            return "dice_result"
        if self._has(its, ["使用免费机会", "使用翻滚吧幸运骰子", "翻滚吧幸运骰子",
                           "使用骰子投掷", "使用骰子"], [0.20, 0.22, 0.80, 0.50]):
            return "dice_use"
        if self._has(its, ["苹果糖饼", "幸运骰子", "幸运般子"], [0.10, 0.08, 0.90, 0.25]) \
                and self._has(its, ["掷骰子"], [0.75, 0.68, 0.99, 0.92]):
            return "dice_main"
        # 纪念展：自选宝箱 / 已获得 / 回忆弹窗 / 主界面
        if self._has(its, ["所获得的自选宝箱", "已移动至仓库"], [0.20, 0.30, 0.80, 0.62]):
            return "museum_chest"
        if self._has(its, ["已获得"], [0.05, 0.04, 0.35, 0.20]) \
                and self._has(its, ["点击以继续"]):
            return "museum_get"
        if self._has(its, ["确定要一次回忆所选的记忆吗"], [0.20, 0.28, 0.80, 0.50]):
            return "museum_recall"
        if self._has(its, ["3周年纪念展活动", "3周年纪念屏活动"], [0.00, 0.02, 0.30, 0.12]):
            return "museum_main"
        # ★ 2026-12-25：特别热气球「探险完成！」奖励结算层盖在大界面上，
        #   大界面标题与「剩余时间」仍可见 → 旧逻辑当 hub 直接返回，后续骰子/纪念展
        #   对着遮罩空点。必须先识别并点「点击画面继续」收掉。
        if self._has(its, ["探险完成"], [0.10, 0.10, 0.75, 0.50]):
            return "balloon_result"
        # 大界面
        if self._has(its, ["3周年纪念庆典"], [0.00, 0.02, 0.30, 0.14]) \
                and self._has(its, ["剩余时间"]):
            return "hub"
        # 主界面
        if self._tpl(img, "entry")["score"] >= THR["entry"] \
                and self._has(its, ["冒险", "商城"]):
            return "main"
        return "unknown"

    def _wait_state(self, dev, log, wants, sec=12, tick=0.7, hub_grace=2.5):
        """等目标界面（wants 可为 str 或 tuple），返回 (state, img, its)。

        ★ 2026-12-24：点完子功能图标后画面切换要 1~2 秒，期间还停在 hub。旧逻辑把
          刚点完看到的 hub 当成「没进去」立刻返回 → 骰子/纪念展每次都判「主界面
          未出现」，一个道具都没用就标记今日完成。hub 只在宽限期过后才算结果。
        """
        deadline = time.time() + sec
        if isinstance(wants, str):
            wants = (wants,)
        t_start = time.time()
        while time.time() < deadline:
            img = dev.cap()
            if img is not None:
                its = self._its(img)
                st = self._classify(img, its)
                if st in wants:
                    if st == "hub" and (time.time() - t_start) < hub_grace:
                        pass
                    else:
                        return st, img, its
            dev.sleep(tick)
        img = dev.cap()
        its = self._its(img) if img is not None else []
        return (self._classify(img, its) if img is not None else "none"), img, its

    def _back_hub(self, dev, log, sec=12):
        """从任意子界面安全退回大界面（只按返回键/X，不乱点坐标）。"""
        for _ in range(6):
            img = dev.cap()
            if img is None:
                dev.sleep(0.7)
                continue
            st = self._classify(img, None)
            if st == "hub":
                return True
            if st == "balloon_result":
                # 探险完成结算层：先点「点击画面继续」，不要点右上 X（会退出整个大界面）
                self._handle_generic(dev, log, st, max_steps=3)
                continue
            if st in ("main", "unknown"):
                dev.back()
                dev.sleep(1.0)
                continue
            # 子界面右上角 X
            self._tap(dev, 0.968, 0.055, "关闭周年庆子界面", log)
            dev.sleep(1.0)
        return self._classify(dev.cap()) == "hub"

    def _ensure_hub(self, dev, log):
        """进入周年庆典大界面。

        ★ 2026-12-27 用户：遇到剧情/认不出的界面一律用返回键退出到主界面再重试，
          不新增专门识别；主界面「各种活动进行中！」类提示挡住入口时也能靠重试进入。
        """
        for _ in range(8):
            img = dev.cap()
            if img is None:
                dev.sleep(0.8)
                continue
            its = self._its(img)
            st = self._classify(img, its)
            if st == "hub":
                return True
            if st == "balloon_result":
                self._handle_generic(dev, log, st, max_steps=3)
                continue
            if st == "main":
                r = self._tpl(img, "entry")
                if r["score"] >= THR["entry"]:
                    self._tap(dev, r["cx"], r["cy"], "主界面「周年庆典」", log)
                else:
                    hit = self._has(its, ["周年"], [0.75, 0.64, 0.98, 0.90])
                    if hit:
                        self._tap(dev, hit["cx"], hit["cy"] + 0.012, "主界面「周年庆典」", log)
                    else:
                        # 入口被提示条遮挡时，返回键清场后重试，不直接判失败
                        log("主界面没认出周年庆典入口 → 返回键清场后重试")
                        nav.back_to_main(dev, log=log)
                        continue
                dev.sleep(2.0)
                continue
            # 剧情/认不出/其他深层界面：一律返回键回主界面再试，不急着停手
            log("周年庆典：当前状态 %s → 返回键回主界面重试" % st)
            nav.back_to_main(dev, log=log)
        return False

    @staticmethod
    def _green_checked(img):
        b = CHECK_BOX
        h, w = img.shape[:2]
        c = img[int(b[1] * h):int(b[3] * h), int(b[0] * w):int(b[2] * w)]
        if c.size == 0:
            return False
        g = ((c[:, :, 1].astype(int) > c[:, :, 2].astype(int) + 40)
             & (c[:, :, 1].astype(int) > c[:, :, 0].astype(int) + 20)).sum()
        area = max(1, c.shape[0] * c.shape[1])
        # 比例判定：1080p 与 720p 一致（旧绝对阈值 1150 在 720p 永远不达标）
        return int(g) >= max(1, int(CHECK_GREEN_RATIO * area))

    # ---------------- 子功能 1：特别热气球 ----------------
    def _balloon_wait(self, its):
        """读大界面中央特别热气球倒计时（HH:MM:SS）→ 秒数；读不出返回 0。

        ★ 2026-12-25：实测发车后是 08:02:13（数小时）而非一天。旧逻辑把倒计时
          直接当「一天一次，明天再来」并标今日完成 → 到达后当天不再进。
          现在按真实秒数设 defer_until，到点自动回来收结算/再发车。
          注意：这是周年庆典里的「特别热气球」，与普通热气球任务 balloon.py
          完全独立，不用 balloon 的冷却键，也不混用其状态。
        """
        cd = self._has(its, [":"], [0.38, 0.42, 0.62, 0.65])
        txt = self._norm(cd["text"]) if cd else ""
        m = re.search(r"(\d{1,2})\s*:\s*(\d{2})\s*:\s*(\d{2})", txt)
        if m:
            return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
        m = re.search(r"(\d{1,2})\s*:\s*(\d{2})", txt)
        if m:
            return int(m.group(1)) * 60 + int(m.group(2))
        return 0

    def _defer_balloon(self, log, sec, txt=""):
        self.defer_until = int((time.time() + sec + 20) * 1000)
        log("特别热气球 已发车，倒计时 %s（约 %s）→ 到点自动再来"
            % (txt or CD.fmt(sec * 1000), CD.fmt(sec * 1000)))
        return False

    def _sub_balloon(self, dev, log):
        img = dev.cap()
        if img is None:
            return False
        its = self._its(img)
        if self._classify(img, its) == "balloon_result":
            log("特别热气球 探险完成结算层 → 点「点击画面继续」")
            self._handle_generic(dev, log, "balloon_result", max_steps=4)
            return True
        r = self._tpl(img, "balloon")
        if r["score"] < THR["balloon"]:
            # 已发车 → 大界面中央显示数小时倒计时（实测 08:02:13），按真实时间约到点
            cd = self._has(its, [":"], [0.38, 0.42, 0.62, 0.65])
            sec = self._balloon_wait(its)
            if sec > 0:
                return self._defer_balloon(log, sec, self._norm(cd["text"]) if cd else "")
            # ★ 2026-12-24：图标没找到、也没有倒计时 = 没发车/没认出 → 不能算完成，
            #   否则三个子功能全跳过也被标记「今日已完成」，一整天不再重试。
            log("特别热气球 图标未出现且没有倒计时 → 本轮未完成，稍后重试")
            return False
        log("周年庆典：进入特别热气球（模板 %.2f）" % r["score"])
        self._tap(dev, r["cx"], r["cy"], "热气球图标", log)
        st, bimg, bits = self._wait_state(dev, log, ("balloon_base", "hub"), sec=10)
        if st != "balloon_base":
            log("特别热气球 探险基地未出现（%s）→ 跳过" % st)
            return False
        # 基地页「探险开始」
        hit = self._has(bits, ["探险开始"])
        if hit:
            self._tap_item(dev, hit, "探险开始", log)
        else:
            self._tap(dev, 0.727, 0.917, "探险开始", log)
        st2, _, its2 = self._wait_state(
            dev, log, ("hub", "balloon_result", "museum_get", "dice_result"), sec=14)
        if st2 == "hub":
            cd = self._has(its2, [":"], [0.38, 0.42, 0.62, 0.65])
            sec = self._balloon_wait(its2)
            if sec > 0:
                return self._defer_balloon(log, sec,
                                           self._norm(cd["text"]) if cd else "")
            log("特别热气球 探险已发车（倒计时读不出）→ 稍后重试")
            return False
        if st2 == "balloon_result":
            log("特别热气球 探险完成 → 点「点击画面继续」收掉结算层")
            self._handle_generic(dev, log, st2, max_steps=4)
            return True
        log("特别热气球 发车后界面=%s，按完成流程处理" % st2)
        return self._handle_generic(dev, log, st2, max_steps=8)

    # ---------------- 子功能 2：苹果糖饼干的幸运骰子 ----------------
    @staticmethod
    def _brief(its, n=8):
        return " / ".join((it.get("text") or "") for it in (its or [])[:n])

    def _dice_popup(self, its):
        """未分类界面是否像骰子「使用/确认」弹窗（OCR 标题与旧写法不同导致 dice_use 没命中）。"""
        txt = " ".join(self._norm(it.get("text")) for it in its or [])
        if not txt:
            return False
        if any(w in txt for w in ("苹果糖饼", "掷骰子")):
            return False
        if not any(w in txt for w in ("骰子", "般子")):
            return False
        return any(w in txt for w in ("使用", "投掷", "最多", "确定", "确认", "购买"))

    def _close_shortage(self, dev, log):
        """关掉骰子「以下道具不足 / 前往商城」弹窗（点右上 X，兜底返回键）；已关掉返回 True。"""
        for _ in range(3):
            img = dev.cap()
            if img is None:
                return False
            its = self._its(img)
            if self._classify(img, its) != "dice_shortage":
                return True
            x = self._has(its, ["X", "x", "×", "✕"], [0.60, 0.16, 0.78, 0.36])
            if x is not None:
                self._tap(dev, float(x["cx"]), float(x["cy"]), "道具不足弹窗 X", log)
            else:
                self._tap(dev, 0.688, 0.266, "道具不足弹窗 X", log)
            dev.sleep(1.2)
        try:
            dev.back()
            dev.sleep(1.0)
        except Exception:
            pass
        img = dev.cap()
        return img is None or self._classify(img, self._its(img)) != "dice_shortage"

    def _dice_check_all(self, dev, img, its, log):
        """勾选「一次使用所有骰子」并复核（最多点 2 次）；返回是否已勾上。"""
        for _ in range(2):
            if self._green_checked(img):
                return True
            cb = self._has(its, DICE_USEALL_WORDS, [0.54, 0.82, 0.90, 0.95])
            cx, cy = (0.611, 0.880)
            if cb:
                # 复选框紧贴文字左侧：用文字左边界定位（比中心偏移稳，720p 漏字也不偏）
                cx = max(0.02, float(cb.get("x0", cb.get("cx", 0.71) - 0.10)) - 0.030)
                cy = float(cb.get("cy", 0.88))
            self._tap(dev, cx, cy, "勾选「一次使用所有骰子」", log)
            dev.sleep(0.7)
            img = dev.cap()
            if img is None:
                return False
            its = self._its(img)
        return self._green_checked(img)

    def _sub_dice(self, dev, log):
        img = dev.cap()
        if img is None:
            return False
        r = self._tpl(img, "dice")
        if r["score"] < THR["dice"]:
            log("周年庆典：未找到幸运骰子图标（%.2f）" % r["score"])
            return False
        log("周年庆典：进入苹果糖饼干的幸运骰子（点上方骰子图标 %.2f）" % r["score"])
        self._tap(dev, r["cx"], r["cy"], "幸运骰子图标", log)
        st, _, _ = self._wait_state(dev, log, ("dice_main", "dice_use", "dice_result",
                                               "dice_shortage", "hub"), sec=12)
        if st == "hub":
            log("幸运骰子 主界面未出现（hub）")
            return False

        rolls = 0
        no_progress = 0
        stall = 0
        prev_st = ""
        last_sig = None
        shot_once = False
        for _ in range(30):
            img = dev.cap()
            if img is None:
                dev.sleep(0.8)
                continue
            its = self._its(img)
            st = self._classify(img, its)
            if st == "dice_shortage":
                # ★ 2026-12-28：骰子 0/1 弹「以下道具不足 / 前往商城」→ 骰子已用完，关弹窗收工
                log("幸运骰子 弹「以下道具不足」（骰子 0/1）→ 骰子已用完，关弹窗收工")
                self._close_shortage(dev, log)
                break
            if st == "dice_main":
                sig = self._sig(img)
                if prev_st == "dice_main" and last_sig is not None \
                        and float(abs(sig - last_sig).mean()) < 0.8:
                    stall += 1
                    if stall >= 2:
                        # 点掷骰子画面完全没变（正常会弹使用层/投掷动画）→ 多半是被 OCR 漏读的
                        # 「以下道具不足」弹窗挡住 → 按弹窗 X 关掉收工，绝不死循环
                        log("幸运骰子 点掷骰子画面没变化（第 %d 次）→ 按道具不足弹窗关掉收工" % stall)
                        self._close_shortage(dev, log)
                        break
                else:
                    stall = 0
                last_sig = sig
                # ★ 2026-12-24：先勾选「一次使用所有骰子」并复核；720p OCR 漏「一」字 +
                #   绿勾绝对阈值过高曾导致复选框没勾上/被来回开关，只掷了免费次数就停。
                checked = self._dice_check_all(dev, img, its, log)
                if not checked:
                    log("幸运骰子 「一次使用所有骰子」未勾上（继续尝试）")
                # 掷骰子按钮（文字「掷骰子」在按钮上半，按钮中心在其下方 ~0.05）
                roll = self._has(its, ["掷骰子"], [0.75, 0.68, 0.99, 0.92])
                if roll:
                    btn = self._norm(roll.get("text", ""))
                    log("幸运骰子 点「掷骰子」（%s）" % btn)
                    self._tap(dev, float(roll["cx"]), min(0.88, float(roll["cy"]) + 0.055),
                              "掷骰子", log)
                else:
                    log("幸运骰子 没找到掷骰子按钮 → 结束")
                    break
            elif st == "dice_use" or (st == "unknown" and self._dice_popup(its)):
                if st == "unknown":
                    log("幸运骰子 未分类弹窗 → 按使用弹窗处理（OCR：%s）" % self._brief(its))
                # 使用弹窗：点「最多」，再点「一次使用所有骰子」（OCR 漏字用 DICE_USEALL_WORDS）
                more = self._has(its, ["最多"], [0.48, 0.44, 0.82, 0.72])
                if more:
                    self._tap_item(dev, more, "最多", log)
                    dev.sleep(0.5)
                useall = self._has(its, DICE_USEALL_WORDS, [0.28, 0.58, 0.76, 0.84])
                if useall:
                    self._tap_item(dev, useall, "一次使用所有骰子", log)
                else:
                    # 找不到复选框就找确认/使用类按钮（排除复选框文字本身）
                    btn = None
                    for it in self._find(its, ["确定", "确认", "投掷", "购买", "使用"],
                                         [0.26, 0.45, 0.76, 0.92]):
                        if "骰子" in self._norm(it.get("text")):
                            continue
                        btn = it
                        break
                    if btn is not None:
                        self._tap_item(dev, btn, "弹窗「%s」" % self._norm(btn.get("text")), log)
                    else:
                        self._tap(dev, 0.50, 0.721, "一次使用所有骰子", log)
                dev.sleep(1.5)
            elif st == "dice_result":
                rolls += 1
                no_progress = 0
                log("幸运骰子 第 %d 次投掷完毕 → 点「点击完成」" % rolls)
                done = self._has(its, ["点击完成"], [0.30, 0.87, 0.70, 0.99])
                if done:
                    self._tap_item(dev, done, "点击完成", log)
                else:
                    self._tap(dev, 0.50, 0.946, "点击完成", log)
                dev.sleep(1.2)
            elif st in ("museum_chest", "museum_get", "museum_recall", "museum_shortage",
                        "story", "balloon_result"):
                if not self._handle_generic(dev, log, st, max_steps=4):
                    break
            else:
                no_progress += 1
                log("幸运骰子 等待弹出使用/结算（%s，第 %d 次，OCR：%s）"
                    % (st, no_progress, self._brief(its)))
                if not shot_once:
                    shot_once = True
                    dev.save_fail_shot("anniv_dice_no_popup")
                if no_progress >= 4:
                    break
                dev.sleep(1.2)
            prev_st = st
            if rolls >= 12:
                log("幸运骰子 已达单轮 %d 次上限 → 收工" % rolls)
                break
        log("幸运骰子 本轮共投掷 %d 次 → 回大界面" % rolls)
        self._back_hub(dev, log)
        return True

    # ---------------- 子功能 3：3周年纪念展 ----------------
    def _sub_museum(self, dev, log):
        img = dev.cap()
        if img is None:
            return False
        r = self._tpl(img, "museum")
        if r["score"] < THR["museum"]:
            log("周年庆典：未找到3周年纪念展图标（%.2f）" % r["score"])
            return False
        log("周年庆典：进入3周年纪念展（点上方画框图标 %.2f）" % r["score"])
        self._tap(dev, r["cx"], r["cy"], "3周年纪念展图标", log)
        st, _, _ = self._wait_state(
            dev, log,
            ("museum_main", "museum_get", "museum_recall", "museum_chest",
             "museum_shortage", "story", "hub"), sec=12)
        if st == "hub":
            log("3周年纪念展 主界面未出现（hub）")
            return False

        recalls = 0
        stalls = 0
        for _ in range(60):
            img = dev.cap()
            if img is None:
                dev.sleep(0.8)
                continue
            its = self._its(img)
            st = self._classify(img, its)
            if st == "museum_shortage":
                hit = self._has(its, ["确认"], [0.30, 0.58, 0.70, 0.80])
                self._tap_item(dev, hit, "道具不足「确认」", log)
                log("3周年纪念展 道具不足 → 今日完成，明天再来")
                self._back_hub(dev, log)
                return True
            if st == "museum_recall":
                more = self._has(its, ["最多"], [0.55, 0.52, 0.72, 0.66])
                if more:
                    self._tap_item(dev, more, "最多", log)
                    dev.sleep(0.5)
                go = self._has(its, ["回忆拼图"], [0.30, 0.62, 0.70, 0.78])
                if go:
                    self._tap_item(dev, go, "回忆拼图", log)
                else:
                    self._tap(dev, 0.50, 0.686, "回忆拼图", log)
                dev.sleep(1.6)
                continue
            if st == "museum_get":
                done = self._has(its, ["点击以继续"], [0.30, 0.85, 0.70, 0.99])
                self._tap_item(dev, done, "点击以继续", log)
                dev.sleep(1.5)
                continue
            if st == "museum_chest":
                ok = self._has(its, ["确认"], [0.30, 0.58, 0.70, 0.80])
                self._tap_item(dev, ok, "自选宝箱「确认」", log)
                dev.sleep(1.2)
                continue
            if st == "story":
                for _s in range(8):
                    simg = dev.cap()
                    if simg is None or self._classify(simg) != "story":
                        break
                    sr = self._tpl(simg, "skip")
                    if sr["score"] >= THR["skip"]:
                        self._tap(dev, sr["cx"], sr["cy"], "动画右上「跳过」", log)
                    else:
                        self._tap(dev, 0.935, 0.066, "动画右上「跳过」", log)
                    dev.sleep(0.8)
                continue
            if st == "museum_main":
                # 有「一次回忆」→ 点它补全当前画卷
                once = self._has(its, ["一次回忆"], [0.40, 0.62, 0.78, 0.76])
                if once:
                    self._tap_item(dev, once, "一次回忆", log)
                    dev.sleep(1.2)
                    continue
                # 拼完 → 若有绿色「领取」先领取
                claim = self._has(its, ["领取"], [0.08, 0.18, 0.22, 0.30])
                if claim and self._is_green_btn(img, [0.10, 0.21, 0.20, 0.30]):
                    self._tap_item(dev, claim, "领取拼图奖励", log)
                    dev.sleep(1.2)
                    continue
                # ★ 2026-12-25 用户：拼完的画卷右下角有绿色奖励气泡（5+5 图标）
                #   必须点一下领取，不会自动给；领取后再切下一个画卷
                if self._is_green_reward_bubble(img):
                    self._tap(dev, 0.828, 0.800, "领取拼图完成奖励(绿色气泡)", log)
                    dev.sleep(1.2)
                    continue
                # 右边箭头去下一个没拼完的
                before = self._sig(img)
                self._tap(dev, 0.946, 0.412, "右侧箭头→下一个画卷", log)
                dev.sleep(1.0)
                after_img = dev.cap()
                after = self._sig(after_img) if after_img is not None else before
                if abs(after - before).mean() < 2.0:
                    stalls += 1
                    log("右侧箭头未切换画卷（第 %d 次）" % stalls)
                    if stalls >= 2:
                        log("3周年纪念展 已无更多可拼/奖励可领 → 今日结束")
                        break
                else:
                    stalls = 0
                continue
            # 其他界面（如热气球/骰子的通用结算）
            if not self._handle_generic(dev, log, st, max_steps=3):
                break
        self._back_hub(dev, log)
        return True

    @staticmethod
    def _sig(img):
        g = cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (96, 54))
        return g.astype(float)

    @staticmethod
    def _is_green_btn(img, box):
        h, w = img.shape[:2]
        c = img[int(box[1] * h):int(box[3] * h), int(box[0] * w):int(box[2] * w)]
        if c.size == 0:
            return False
        g = ((c[:, :, 1].astype(int) > c[:, :, 2].astype(int) + 45)
             & (c[:, :, 1].astype(int) > c[:, :, 0].astype(int) + 30)).sum()
        return g > c.shape[0] * c.shape[1] * 0.35

    @staticmethod
    def _is_green_reward_bubble(img):
        """纪念展拼完画卷右下角的绿色奖励气泡（5+5 图标）是否出现。

        ★ 2026-12-25：实测气泡底色 BGR≈(66,203,143)，占 [0.76,0.73,0.90,0.86]
        约 11%（图标/数字占掉一部分）；背景墙与角色均不满足高亮绿条件。
        """
        h, w = img.shape[:2]
        c = img[int(0.73 * h):int(0.86 * h), int(0.76 * w):int(0.90 * w)]
        if c.size == 0:
            return False
        m = ((c[:, :, 1] > 170)
             & (c[:, :, 1].astype(int) > c[:, :, 2].astype(int) + 40)
             & (c[:, :, 1].astype(int) > c[:, :, 0].astype(int) + 80))
        return float(m.sum()) / c.size > 0.06

    # ---------------- 通用结算/弹窗 ----------------
    def _handle_generic(self, dev, log, st, max_steps=8):
        """处理非本子任务但可能出现的通用结算层/弹窗。"""
        for _ in range(max_steps):
            img = dev.cap()
            if img is None:
                dev.sleep(0.8)
                continue
            its = self._its(img)
            st = self._classify(img, its)
            if st in ("hub", "dice_main", "museum_main", "balloon_base"):
                return True
            if st == "balloon_result":
                cont = self._has(its, ["点击画面继续", "点击继续", "点击完成"])
                if cont:
                    self._tap_item(dev, cont, "探险完成「点击画面继续」", log)
                else:
                    self._tap(dev, 0.50, 0.87, "探险完成「点击画面继续」", log)
            elif st == "dice_result":
                self._tap_item(dev, self._has(its, ["点击完成"]), "点击完成", log)
            elif st == "museum_get":
                self._tap_item(dev, self._has(its, ["点击以继续"]), "点击以继续", log)
            elif st in ("museum_chest", "museum_shortage"):
                self._tap_item(dev, self._has(its, ["确认"]), "确认", log)
            elif st == "dice_shortage":
                self._close_shortage(dev, log)
                return True
            elif st == "story":
                self._tap(dev, 0.935, 0.066, "动画右上「跳过」", log)
            elif st == "main":
                return True
            else:
                return False
            dev.sleep(1.2)
        return False

    # ---------------- 主流程 ----------------
    def run(self, dev):
        log = dev.log
        self.completed_today = None
        self.defer_until = None
        enabled = [(k, name) for k, name in SUB_KEYS
                   if bool(settings.get("anniv_" + k, True))]
        if not enabled:
            log("周年庆典：三个子功能均未勾选 → 跳过")
            self.completed_today = True
            return True
        log("周年庆典开始（已勾选：%s）" % "、".join(n for _, n in enabled))
        if not self._ensure_hub(dev, log):
            log("周年庆典：无法进入活动大界面 → 停手")
            dev.save_fail_shot("anniv_hub_failed")
            nav.back_to_main(dev, log=log)
            return False
        results = []
        for k, name in enabled:
            ok = False
            try:
                if k == "balloon":
                    ok = bool(self._sub_balloon(dev, log))
                elif k == "dice":
                    ok = bool(self._sub_dice(dev, log))
                elif k == "museum":
                    ok = bool(self._sub_museum(dev, log))
            except Exception as e:
                log("周年庆典「%s」异常：%s" % (name, e))
                dev.save_fail_shot("anniv_%s_error" % k)
                ok = False
            results.append((name, ok))
            self._ensure_hub(dev, log)
        failed = [name for name, ok in results if not ok]
        if failed:
            # ★ 2026-12-24 用户：骰子/纪念展一个道具都没用却标记「今日完成」。
            #   现在只要有一个勾选的子功能没做成就不写今日完成，10 分钟后自动重试。
            log("周年庆典本轮结束：%s 未完成 → 今日不标记完成，稍后重试"
                % "、".join(failed))
            self.completed_today = False
            nav.back_to_main(dev, log=log)
            return False
        log("周年庆典本轮结束：%s 全部完成" % "、".join(n for n, _ in results))
        self.completed_today = True
        nav.back_to_main(dev, log=log)
        return True
