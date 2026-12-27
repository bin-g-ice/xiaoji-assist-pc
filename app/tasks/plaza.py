# -*- coding: utf-8 -*-
"""广场挂机：进广场 → 右上 X 打开「离开广场」面板 → 一次领回 → 结算层 → 离开广场。

对齐 APK 功能/广场奖励.js 的 claimIdle + leavePlaza（小狗邮箱 scanMail 后续接入）。
用户 2026-12-04：PC 也要有广场挂机流程，领完回主界面继续日常任务轮询。
"""
import json
import os
import time

from ..core import cooldown as CD, features as FEAT, gamecfg, nav, ocr, vision as V
from ..core.paths import DATA_DIR
from .base import Task

PLAZA_WORDS = ("中央广场", "东广场", "西广场", "南广场", "广场游乐场", "频道全部")
LEAVE_BTN_BOX = (0.35, 0.80, 0.65, 0.98)

# 小狗邮箱窗口内失败重试：同一窗口最多 6 次，每次间隔 60 秒
MAIL_TRIES_MAX = 6
MAIL_RETRY_SEC = 60
# scan_mail 能确认「邮箱真实状态」的结论：只有这些才把本窗口标记为已处理
MAIL_DEFINITIVE = ("ok", "claimed", "nomail", "nopick")
# ★ 2026-12-24 用户：小狗邮箱两小时刷一次，但一天只能领 3 次，领满后
#   当天就再也进不去邮箱小狗 → 必须只领物品库勾选的，把 3 次留给最想要的
MAIL_DAILY_MAX = 3


def is_last_mail_window():
    """当天最后一个邮箱窗口 = 22:00 轮次（21:40–21:59，偶数整点前 20 分钟）。

    这一轮若 3 次还没领完，就不再挑了，随便领一个把次数用掉，不浪费。
    """
    n = time.localtime()
    return n.tm_hour == 21 and n.tm_min >= 40


def match_offer_names(names, prefs):
    """按物品库勾选顺序匹配三选一卡片；完全一致优先，其次互相包含。都不中返回 -1。"""
    norm = [str(n or "").replace(" ", "") for n in names]
    for p in prefs:
        p = str(p).replace(" ", "")
        for i, n in enumerate(norm):
            if n and n == p:
                return i
    for p in prefs:
        p = str(p).replace(" ", "")
        for i, n in enumerate(norm):
            if n and (p in n or n in p):
                return i
    return -1


def pick_mail_offer(names, prefs, got, forced=False):
    """小狗邮箱三选一决策（纯函数，便于回归测试）。

    只领玩家物品库勾选的礼物；一天最多 MAIL_DAILY_MAX 次，领满不再进；
    22:00 轮次（forced=True）且未满时随便领一个，把次数用掉。
    返回 (卡序号, 原因)：原因 ∈ "full" / "pick" / "forced" / "nopick"。
    """
    if got >= MAIL_DAILY_MAX:
        return -1, "full"
    idx = match_offer_names(names, prefs)
    if idx >= 0:
        return idx, "pick"
    if forced:
        return 0, "forced"
    return -1, "nopick"


def mail_window():
    """小狗邮箱窗口：偶数整点前 20 分钟（每 2 小时一次）。"""
    now = time.localtime()
    return now.tm_hour % 2 == 0 and now.tm_min < 20


def _mail_slot():
    return time.strftime("%Y%m%d%H")


class PlazaTask(Task):
    key = "plaza"
    label = "广场挂机"

    def __init__(self):
        self.T = gamecfg.screen("plaza")
        self.B = self.T.get("buttons", {})
        self.TPL = self.T.get("tpl", {})
        self.BOXES = self.T.get("tpl_boxes", {})
        self.THR = float(self.T.get("tpl_thr", 0.80))
        # ★ 2026-12-07：本轮 scan_mail 的结论。以前不管成功失败都写 mail_slot，
        #   一次「没打开广场地图」就把整段 20 分钟窗口作废，一天 12 个窗口
        #   全靠运气。现在只有「确实看到邮箱状态」才标记已处理，其余窗口内重试。
        self.last_mail_reason = ""

    # ---------- 判定 / 进入 ----------
    def _plaza_title(self, img):
        """左上「中央广场/东广场…」标题模板是否在 → 用来区分「广场」和「广场地图」。"""
        if img is None:
            return False
        try:
            box = None
            for a in self.T.get("anchors", []):
                if a.get("name") == "plaza_title":
                    box = a.get("box")
                    break
            if box is None:
                box = [0.005, 0.015, 0.165, 0.10]
            return V.find_tpl(img, self.TPL.get("title", "plaza_title.png"),
                              box, 0.80) >= 0.80
        except Exception:
            return False

    def _in_plaza(self, dev):
        img = dev.cap()
        if img is None:
            return False
        if self._plaza_title(img):
            return True
        try:
            joined = "".join(it["text"] for it in ocr.read_text(img))
            return any(w in joined for w in PLAZA_WORDS)
        except Exception:
            return False

    def _tap_entry(self, dev):
        img = dev.cap()
        if img is not None:
            try:
                for it in ocr.read_text(img, [0.0, 0.84, 1.0, 1.0]):
                    t = it["text"].replace(" ", "")
                    if it["cy"] > 0.88 and len(t) <= 4 and "广场" in t:
                        dev.tap(it["cx"], it["cy"], "OCR:广场入口")
                        return True
            except Exception:
                pass
        if img is not None and not nav.in_main(img):
            return False
        p = self.B.get("enter", [0.376, 0.956])
        dev.tap(p[0], p[1], "图色:广场入口坐标兜底")
        return True

    def _ensure_plaza(self, dev):
        if self._in_plaza(dev):
            return True
        tries = int(self.T.get("enter_wait_s", 16) / 2) + 6
        for attempt in range(2):
            if not nav.back_to_main(dev, 8):
                dev.log("回不到主界面，广场这轮跳过")
                return False
            if not self._tap_entry(dev):
                dev.log("广场入口点不下去（第 %d/2 次）" % (attempt + 1))
                dev.save_fail_shot("plaza_enter")
                dev.sleep(1.2)
                continue
            dev.log("进入广场，等整场景加载…")
            re_clicked = False
            tries = max(tries, 10)
            for i in range(tries):
                dev.sleep(1.6)
                if self._in_plaza(dev):
                    dev.log("已在广场")
                    return True
                # ★ 2026-12-16：进广场中途弹「网络联机状态不稳定」会吃掉入口点击，
                #   旧逻辑干等 16 秒超时 → 3 次 plaza_enter_wait。弹一次确认一次再重试。
                im = dev.cap()
                if im is not None and nav.dismiss_net_dialog(dev, im, dev.log):
                    dev.log("进广场被网络提示挡住 → 点确认后重点入口")
                    dev.sleep(0.8)
                    self._tap_entry(dev)
                    continue
                if not re_clicked and i >= 2:
                    re_clicked = True
                    dev.log("还没进广场，再点一次入口")
                    self._tap_entry(dev)
            dev.log("进广场超时（第 %d/2 次）" % (attempt + 1))
            dev.save_fail_shot("plaza_enter_wait")
        return False

    # ---------- 面板 / 按钮 ----------
    def _find_leave_btn(self, img):
        p = V.find_tpl_pos(img, "plaza_leave_btn.png", LEAVE_BTN_BOX, 0.85)
        if p["score"] >= 0.85:
            return p
        try:
            for it in ocr.read_text(img):
                t = it["text"].replace(" ", "")
                if t in ("离开", "离开！", "离开!"):
                    return {"cx": it["cx"], "cy": it["cy"], "score": 1.0}
        except Exception:
            pass
        return None

    def _panel_open(self, img):
        if img is None:
            return False
        try:
            if V.find_tpl(img, self.TPL.get("leave", "plaza_leave.png"),
                          self.BOXES.get("leave", [0.38, 0.05, 0.62, 0.17]),
                          self.THR) >= self.THR:
                return True
        except Exception:
            pass
        try:
            return any("离开广场" in it["text"] for it in ocr.read_text(img))
        except Exception:
            return False

    def _tap_got_layer(self, dev, img):
        try:
            for it in ocr.read_text(img):
                t = it["text"].replace(" ", "")
                if t in ("点击画面继续", "点击画面", "点击继续", "点击完成",
                         "点击屏幕继续", "点击空白处继续"):
                    dev.tap(it["cx"], it["cy"], "OCR:" + t)
                    return True
        except Exception:
            pass
        p = self.B.get("settle_tap", [0.5, 0.88])
        dev.tap(p[0], p[1], "图色:广场奖励结算层")
        return False

    # ---------- 广场默认往来：猫薄荷 / 小狗邮箱 ----------
    def _state_path(self, dev):
        safe = "".join(ch if ch.isalnum() or ch in "-_" else "_"
                       for ch in str(dev.serial))
        return os.path.join(DATA_DIR, "plaza_state_%s.json" % safe)

    def _load_state(self, dev):
        try:
            with open(self._state_path(dev), "r", encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}

    def _save_state(self, dev, d):
        try:
            os.makedirs(DATA_DIR, exist_ok=True)
            tmp = self._state_path(dev) + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False)
            os.replace(tmp, self._state_path(dev))
        except Exception:
            pass

    def _open_map(self, dev, tpl="mail_box.png", thr=0.75):
        """打开广场上方地图；返回已打开的那一帧（调用方不用回收 numpy）。

        ★ 2026-12-07：用户反馈整点邮箱经常「没打开广场地图」（16:00 / 18:00 两轮
          都是）。实测那两次点地图前刚点过「一次领回」和「点击画面继续」，
          结算层/离开面板还没收干净，三次点击全被吃掉。这里先收面板，
          并把判定放宽（地图标题 OCR 或红礼盒模板），最后一次仍认不出时
          返回最后一帧交给 _map_find 继续拖找，不再直接判整轮失败。
        """
        roi = self.T.get("map_roi", [0.08, 0.08, 0.92, 0.95])
        last = None
        for k in range(3):
            b = self.B.get("map", [0.692, 0.057])
            # 每次点之前先确认没有面板/结算层盖着地图按钮
            img0 = dev.cap()
            if img0 is not None and self._panel_open(img0):
                dev.log("小狗邮箱：离开面板还开着 → 先关掉再点地图")
                xp = V.find_tpl_pos(img0, "btn_close_x.png",
                                    [0.94, 0.01, 1.0, 0.13], 0.78)
                if xp["score"] >= 0.78:
                    dev.tap(xp["cx"], xp["cy"], "模板:btn_close_x")
                else:
                    dev.tap(0.05, 0.3, "图色:点空白收面板")
                dev.sleep(1.4)
            dev.tap(b[0], b[1], "图色:广场地图")
            dev.sleep(2.6 if k == 0 else 2.2)
            img = dev.cap()
            if img is None:
                continue
            last = img
            try:
                for it in ocr.read_text(img, [0.0, 0.0, 1.0, 0.30]):
                    t = str(it.get("text") or "").replace(" ", "")
                    if "广场地图" in t:
                        return img
            except Exception:
                pass
            try:
                sc = V.find_tpl(img, tpl, roi, thr)
            except Exception:
                sc = 0.0
            if sc >= thr:
                return img
            # 红礼盒可能被拖出视野，但地图确实开了 → 降阈值再确认一次
            low = max(0.55, thr * 0.82)
            if sc >= low:
                dev.log("小狗邮箱：地图已开，红礼盒在当前视野（低分确认 %.2f）" % sc)
                return img
            # ★ 2026-12-20 用户：失败截图太多噪音。这里只是重试中间态（点被吞/动画
            #   还没完），下一次往往就成功了；措辞避开 UI_UNRECOG 关键词，不触发
            #   统一兜底失败截图（免得每次重试都存一张图）。
            dev.log("小狗邮箱：第 %d 次点地图暂未打开（礼盒分 %.2f / 需 %.2f），重试"
                    % (k + 1, sc, thr))
        if last is not None:
            dev.log("小狗邮箱：没认出「广场地图」，仍交给找礼盒流程再试")
            try:
                dev.save_fail_shot("mail_map_unclear")
            except Exception:
                pass
        return last

    def _map_find(self, dev, img, tpl, direction="down", tries=4, thr=0.75):
        roi = self.T.get("map_roi", [0.08, 0.08, 0.92, 0.95])
        p = V.find_tpl_pos(img, tpl, roi, thr)
        n = 0
        while p["score"] < thr and n < tries:
            if direction == "left":
                dev.swipe(0.72, 0.50, 0.30, 0.50, 900)
            elif direction == "right":
                dev.swipe(0.28, 0.50, 0.70, 0.50, 900)
            elif direction == "up":
                dev.swipe(0.50, 0.32, 0.50, 0.70, 900)
            else:
                dev.swipe(0.50, 0.72, 0.50, 0.30, 900)
            dev.sleep(1.1)
            img = dev.cap()
            if img is None:
                return {"score": 0.0, "cx": 0.0, "cy": 0.0}, None
            p = V.find_tpl_pos(img, tpl, roi, thr)
            n += 1
            dev.log("地图上没找到，按「%s」拖动第 %d 次再找（当前 %.2f）"
                    % (direction, n, p["score"]))
        return p, img

    def _close_map(self, dev):
        """只在确认「广场地图」界面时点关闭；不在就什么都不做（避免在广场里按返回）。"""
        img = dev.cap()
        if img is None:
            return
        try:
            if any("广场地图" in it["text"] for it in ocr.read_text(img)):
                mc = self.B.get("map_close", [0.883, 0.075])
                dev.tap(mc[0], mc[1], "图色:关闭广场地图")
                dev.sleep(1.2)
        except Exception:
            pass

    def _gift_panel_open(self, img):
        try:
            for it in ocr.read_text(img):
                t = it["text"].replace(" ", "")
                if any(w in t for w in ("选择礼物", "三选一", "选择奖励",
                                        "请选择下面", "个礼物")):
                    return True
        except Exception:
            pass
        return False

    def scan_mail(self, dev, state=None, forced=False):
        """整点小狗邮箱：红礼盒 → 浮层 → 蓝色前往 → 领取 → 三选一（只领勾选的）。

        state 传入时由本方法累加今日领取次数与明细；forced=True 表示 22:00 轮次兜底，
        不再挑礼物，随便领一个把剩余次数用掉。
        """
        log = dev.log
        dm = self.T.get("dog_mail", {})
        tpl_box = self.TPL.get("box", "mail_box.png")
        thr = float(dm.get("box_thr", 0.75))
        img = self._open_map(dev, tpl_box, thr)
        if img is None:
            log("小狗邮箱：没打开广场地图")
            self.last_mail_reason = "map"
            self._close_map(dev)
            return False
        # _open_map 认不出地图时会返回最后一帧赌一把；如果画面左上还是广场标题，
        # 说明地图压根没开（点击被面板/结算层吃掉），别再对广场拖屏找礼盒。
        if self._plaza_title(img):
            log("小狗邮箱：点地图后仍在广场 → 地图没打开")
            self.last_mail_reason = "map"
            self._close_map(dev)
            return False
        p, img = self._map_find(dev, img, tpl_box, "down", 4, thr)
        if img is None or p["score"] < thr:
            log("小狗邮箱：地图上没有可领取的红礼盒（最高 %.2f）" % p["score"])
            self.last_mail_reason = "nomail"
            self._close_map(dev)
            return False
        cx, cy = p["cx"], p["cy"]
        log("地图命中红礼盒 %.2f @(%.3f,%.3f)" % (p["score"], cx, cy))
        hit_npc = False
        blue = None
        for attempt in range(3):
            dev.tap(cx, cy, "模板:mail_box")
            dev.sleep(1.7)
            img = dev.cap()
            if img is None:
                continue
            try:
                if any("邮筒小狗" in it["text"] for it in ocr.read_text(img)):
                    hit_npc = True
                    blue = V.blue_button(img, dm.get("arrow_roi", [0.28, 0.38, 0.78, 0.60]))
                    break
            except Exception:
                pass
            p2 = V.find_tpl_pos(img, tpl_box,
                                self.T.get("map_roi", [0.08, 0.08, 0.92, 0.95]), thr)
            if p2["score"] >= thr:
                cx, cy = p2["cx"], p2["cy"]
            log("第%d次点礼盒没出「邮筒小狗」浮层，重试" % (attempt + 1))
        if not hit_npc or not blue:
            log("小狗邮箱：没点出浮层或没找到蓝色前往箭头")
            self.last_mail_reason = "npc"
            dev.save_fail_shot("mail_npc_missing")
            self._close_map(dev)
            return False
        log("点蓝色前往 @(%.3f,%.3f)" % (blue["x"], blue["y"]))
        dev.tap(blue["x"], blue["y"], "图色:邮箱前往")
        dev.sleep(float(dm.get("arrive_wait_s", 7.0)))
        claim_tpl = self.TPL.get("claim_btn", "mail_claim_btn.png")
        claim_box = dm.get("claim_box", [0.60, 0.46, 0.99, 0.68])
        claim_thr = float(dm.get("claim_thr", 0.72))
        img = dev.cap()
        for _ in range(6):
            if img is None:
                break
            if V.find_tpl_pos(img, claim_tpl, claim_box, claim_thr)["score"] >= claim_thr:
                break
            dev.sleep(1.5)
            img = dev.cap()
        items = []
        try:
            items = ocr.read_text(img) if img is not None else []
        except Exception:
            pass
        if any("下个奖励" in it["text"] for it in items):
            log("小狗邮箱：这个邮箱已经领过（显示下个奖励）")
            self.last_mail_reason = "claimed"
            self._close_map(dev)
            return True
        cp = V.find_tpl_pos(img, claim_tpl, claim_box, claim_thr) if img is not None \
            else {"score": 0.0}
        target = None
        if cp["score"] >= claim_thr:
            target = (cp["cx"], cp["cy"], "模板:领取奖励")
        else:
            for it in items:
                if "领取奖励" in it["text"]:
                    target = (it["cx"], it["cy"], "OCR:领取奖励")
                    break
        if target is None:
            log("小狗邮箱：到场没找到「领取奖励」")
            self.last_mail_reason = "claim"
            dev.save_fail_shot("mail_claim_missing")
            self._close_map(dev)
            return False
        dev.tap(target[0], target[1], target[2])
        dev.sleep(1.2)
        opened = False
        for _ in range(10):
            img = dev.cap()
            if img is not None and self._gift_panel_open(img):
                opened = True
                break
            dev.sleep(0.8)
        if not opened:
            log("小狗邮箱：三选一面板没打开")
            self.last_mail_reason = "offer"
            dev.save_fail_shot("mail_offer_not_open")
            self._close_map(dev)
            return False
        # ---------- 三选一：读名字 → 采集入库 → 只领勾选的 ----------
        xs = dm.get("cards_x", [0.275, 0.500, 0.725])
        chk_y = float(dm.get("check_y", 0.65))
        choose = dm.get("choose", [0.5, 0.787])
        img = dev.cap()
        cards = self._offer_names(img, dm, xs) if img is not None else []
        names = [c["name"] for c in cards]
        shown = [n for n in names if n]
        log("小狗邮箱三选一读到：%s（%d/%d）"
            % (" / ".join(shown) if shown else "无", len(shown), len(xs)))
        if len(shown) < 2:
            # 名字读不出多半是「领取奖励」没弹面板，按面板误判处理，不采集不领
            log("小狗邮箱：三选一有效名字不足 2 张 → 疑似面板误判，不采集不领")
            self.last_mail_reason = "suspect"
            dev.save_fail_shot("mail_offer_suspect")
            self._close_map(dev)
            return False
        # 图标必须赶在点选之前裁：勾完面板就关了，再想裁没画面
        self._collect_gifts(dev, img, cards, dm)

        prefs = self._picked_gifts()
        got, got_items = self._mail_day_state(state) if state is not None else (0, [])
        idx, why = pick_mail_offer(names, prefs, got, forced)
        if why == "full":
            log("小狗邮箱：今日 %d/%d 次已领满，本次不领" % (got, MAIL_DAILY_MAX))
            self.last_mail_reason = "nopick"
            self._close_map(dev)
            return True
        if why == "nopick":
            log("小狗邮箱：三选一里没有勾选的礼物（%s）→ 今日 %d/%d，不领，留着次数等下个窗口"
                % ("、".join(prefs) if prefs else "物品库未勾选", got, MAIL_DAILY_MAX))
            self.last_mail_reason = "nopick"
            self._close_map(dev)
            return True
        if why == "forced":
            log("小狗邮箱：22:00 轮次兜底，今日 %d/%d 未领满，随便领「%s」"
                % (got, MAIL_DAILY_MAX, names[idx] or "未知礼物"))
        else:
            log("小狗邮箱：命中勾选礼物「%s」（今日 %d/%d）"
                % (names[idx], got + 1, MAIL_DAILY_MAX))

        # 落点用该卡名字的 OCR 中心 x（识别结果），y 用勾选点高度
        tx = cards[idx]["cx"] if cards and cards[idx]["cx"] else xs[idx]
        log("勾选第 %d 张「%s」@(%.3f,%.3f)" % (idx + 1, names[idx], tx, chk_y))
        dev.tap(tx, chk_y, "OCR:礼物卡%d" % (idx + 1))
        dev.sleep(1.3)
        chk = dev.cap()
        g = V.greenness(chk, tx, chk_y, 0.012, 0.012) if chk is not None else 0.0
        if g < float(dm.get("check_green", 40)):
            log("第 %d 张没勾上（绿度 %d）→ 重点一次" % (idx + 1, round(g)))
            dev.tap(tx, chk_y, "OCR:礼物卡%d" % (idx + 1))
            dev.sleep(1.3)
        else:
            log("已勾上第 %d 张（绿度 %d）" % (idx + 1, round(g)))

        # ★ 2026-12-05 用户确认：勾上了但没点到底部「选择」按钮。
        #   固定 choose 坐标 y=0.72 点在按钮上方空白处（按钮实际中心 0.787）。
        #   用模板 plaza_choose.png 定位，OCR 兜底，最后才用配置坐标兜底。
        cp = None
        if chk is not None:
            cp = V.find_tpl_pos(chk, self.TPL.get("choose", "plaza_choose.png"),
                                [0.30, 0.65, 0.72, 0.95], 0.80)
        bx, by = choose[0], choose[1]
        tag = "图色:选择礼物"
        if cp is not None and cp.get("score", 0) >= 0.80:
            bx, by = cp["cx"], cp["cy"]
            tag = "模板:选择礼物"
        elif chk is not None:
            try:
                for it in ocr.read_text(chk, [0.28, 0.68, 0.74, 0.95]):
                    if it["text"] in ("选择", "选择礼物", "确定", "确认", "领取"):
                        bx, by = it["cx"], it["cy"]
                        tag = "OCR:选择礼物"
                        break
            except Exception:
                pass
        dev.tap(bx, by, tag)
        dev.sleep(1.5)
        for _ in range(6):
            img = dev.cap()
            if img is None:
                break
            got = False
            try:
                got = any("已获得" in it["text"] for it in ocr.read_text(img))
            except Exception:
                pass
            if not got and V.find_tpl(
                    img, self.TPL.get("got", "plaza_got.png"),
                    self.BOXES.get("got", [0.15, 0.18, 0.42, 0.38]),
                    self.THR) < self.THR:
                break
            self._tap_got_layer(dev, img)
            dev.sleep(0.8)
        got_name = names[idx] or "未知礼物"
        log("小狗邮箱领取完成，本次选「%s」（今日 %d/%d）"
            % (got_name, got + 1, MAIL_DAILY_MAX))
        if state is not None:
            got, got_items = self._mail_day_state(state)
            state["mail_got"] = got + 1
            got_items.append({"t": time.strftime("%H:%M"), "name": got_name})
            state["mail_got_items"] = got_items[-MAIL_DAILY_MAX:]
        self.last_mail_reason = "ok"
        self._close_map(dev)
        return True

    # ---------- 三选一辅助 ----------
    def _offer_names(self, img, dm, xs):
        """读三张卡的名字：名字条 y 带内按最近卡心分桶，每桶取最长文本。"""
        y0 = float(dm.get("name_y0", 0.295))
        y1 = float(dm.get("name_y1", 0.400))
        skip = dm.get("gift_skip", []) or []
        buckets = [[] for _ in xs]
        try:
            items = ocr.read_text(img)
        except Exception:
            items = []
        for it in items:
            cy, cx = it["cy"], it["cx"]
            if cy < y0 or cy > y1:
                continue
            t = it["text"]
            if any(s and s in t for s in skip):
                continue
            bi, bd = 0, 9.0
            for k, x in enumerate(xs):
                d = abs(x - cx)
                if d < bd:
                    bd, bi = d, k
            if bd > 0.09:
                continue
            nm = t.replace(" ", "").strip()
            if nm:
                buckets[bi].append((nm, cx))
        out = []
        for b in buckets:
            if not b:
                out.append({"name": "", "cx": 0.0})
            else:
                b.sort(key=lambda p: len(p[0]), reverse=True)
                out.append({"name": b[0][0], "cx": b[0][1]})
        return out

    def _picked_gifts(self):
        """物品库里勾选的礼物名（settings.shop_picks.mail_gift）。"""
        try:
            from ..core import settings as st
            picks = st.get("shop_picks") or {}
            return [str(n).strip() for n in (picks.get("mail_gift") or []) if str(n).strip()]
        except Exception:
            return []

    def _match_offer(self, names, prefs):
        """返回命中的卡序号；完全一致优先，其次互相包含。都不中返回 -1。"""
        return match_offer_names(names, prefs)

    def _collect_gifts(self, dev, img, cards, dm):
        """裁三张卡图标 + 记名字，合并进本机 mail_gift 清单（供界面勾选）。"""
        try:
            from .shop_collect import merge_shop, save_stock, load_stock
            import os
            from ..core import paths
        except Exception:
            return
        box = dm.get("icon_box", [-0.031, 0.395, 0.031, 0.505])
        h, w = img.shape[:2]
        fresh = []
        saved = 0
        for i, c in enumerate(cards):
            if not c["name"]:
                continue
            cx = c["cx"] or dm.get("cards_x", [0.275, 0.500, 0.725])[i]
            x1 = max(0, int(round((cx + box[0]) * w)))
            x2 = min(w, int(round((cx + box[2]) * w)))
            y1 = max(0, int(round(box[1] * h)))
            y2 = min(h, int(round(box[3] * h)))
            if x2 - x1 < 10 or y2 - y1 < 10:
                continue
            icon = img[y1:y2, x1:x2]
            try:
                sig = V.icon_key_stable(icon)
            except Exception:
                sig = ""
            fn = ("mail_gift_%s.png" % sig.replace("ico#", "sigico")) if sig else ""
            if fn:
                try:
                    d = os.path.join(paths.DATA_DIR, "shop_icons")
                    os.makedirs(d, exist_ok=True)
                    import cv2
                    p = os.path.join(d, fn)
                    cv2.imencode(".png", icon)[1].tofile(p)
                    saved += 1
                except Exception:
                    fn = ""
            fresh.append({"name": c["name"], "icon": fn, "page": 0, "slot": i})
        if not fresh:
            return
        try:
            merge_shop("mail_gift", "小狗邮箱礼物", fresh)
            save_stock(load_stock())
            dev.log("小狗邮箱：礼物清单入库 %d 种（图标 %d 张），可在物品库勾选"
                    % (len(fresh), saved))
        except Exception as e:
            dev.log("小狗邮箱：礼物清单入库失败 %r" % (e,))

    def claim_mint(self, dev):
        """猫薄荷商店（每天一次）：地图左边找小摊 → 前往 → 交易 → 买魔法饼干模具。"""
        log = dev.log
        dm = self.T.get("mint_shop", {})
        if not dm:
            return False
        tpl = self.TPL.get("mint_stall", "mint_stall.png")
        thr = float(dm.get("stall_thr", 0.72))
        img = self._open_map(dev, tpl, thr)
        if img is None:
            log("猫薄荷：没打开广场地图")
            self._close_map(dev)
            return False
        p, img = self._map_find(dev, img, tpl, "left", 4, thr)
        if img is None or p["score"] < thr:
            log("猫薄荷：地图左边 4 屏没找到小摊")
            dev.save_fail_shot("mint_stall")
            self._close_map(dev)
            return False
        cx, cy = p["cx"], p["cy"]
        log("地图命中猫薄荷小摊 %.2f @(%.3f,%.3f)" % (p["score"], cx, cy))
        found = False
        blue = None
        offs = [(0, 0), (0, 0.022), (0, -0.022), (-0.025, 0), (0.025, 0), (0, 0.045)]
        for attempt, (ox, oy) in enumerate(offs):
            dev.tap(cx + ox, cy + oy, "模板:mint_stall")
            dev.sleep(2.0)
            img = dev.cap()
            if img is None:
                continue
            ok = False
            try:
                ok = any("猫薄荷" in it["text"] for it in ocr.read_text(img))
            except Exception:
                pass
            bb = V.blue_button(img, dm.get("arrow_roi", [0.28, 0.32, 0.78, 0.55]))
            if ok or bb:
                found = True
                blue = bb
                break
            p2 = V.find_tpl_pos(img, tpl,
                                self.T.get("map_roi", [0.08, 0.08, 0.92, 0.95]), thr)
            if p2["score"] >= thr:
                cx, cy = p2["cx"], p2["cy"]
            log("第%d次点小摊没出浮层，重试" % (attempt + 1))
        if not found or not blue:
            log("猫薄荷：没点出浮层或没找到前往箭头")
            dev.save_fail_shot("mint_popup")
            self._close_map(dev)
            return False
        dev.tap(blue["x"], blue["y"], "图色:猫薄荷前往")
        dev.sleep(float(dm.get("arrive_wait_s", 9.0)))
        trade = None
        yellow = None
        deadline = time.time() + float(dm.get("trade_wait_s", 30))
        while time.time() < deadline:
            img = dev.cap()
            if img is None:
                dev.sleep(1.0)
                continue
            try:
                for it in ocr.read_text(img):
                    t = it["text"].replace(" ", "")
                    if 0.68 <= it["cx"] and 0.40 <= it["cy"] <= 0.70 and len(t) <= 5 \
                            and ("交易" in t or ("交" in t and "易" in t)):
                        trade = it
                        break
            except Exception:
                pass
            if trade:
                break
            yellow = V.yellow_button(img, dm.get("trade_roi", [0.78, 0.48, 1.0, 0.66]))
            if yellow:
                break
            dev.sleep(1.5)
        if not trade and not yellow:
            log("猫薄荷：没看到「交易」按钮")
            dev.save_fail_shot("mint_trade")
            return False
        shop_ok = False
        for _ in range(2):
            if trade:
                dev.tap(trade["cx"], trade["cy"], "OCR:交易")
            else:
                dev.tap(yellow["x"], yellow["y"], "图色:交易")
            dev.sleep(2.6)
            img = dev.cap()
            if img is None:
                continue
            shop_ok = V.find_tpl(img, "mint_shop_title.png",
                                 [0.38, 0.10, 0.62, 0.20], 0.78) >= 0.78
            if not shop_ok:
                try:
                    shop_ok = any("广场商店" in it["text"] or "进货时间" in it["text"]
                                  for it in ocr.read_text(img))
                except Exception:
                    pass
            if shop_ok:
                break
            trade = None
            yellow = None
            try:
                for it in ocr.read_text(img):
                    t = it["text"].replace(" ", "")
                    if 0.68 <= it["cx"] and 0.40 <= it["cy"] <= 0.70 \
                            and "交" in t and "易" in t:
                        trade = it
                        break
            except Exception:
                pass
            if not trade:
                yellow = V.yellow_button(img, dm.get("trade_roi", [0.78, 0.48, 1.0, 0.66]))
        if not shop_ok:
            log("猫薄荷：没进入广场商店")
            dev.save_fail_shot("mint_shop_open")
            return False
        idx = int(dm.get("target_index", 1))
        tname = dm.get("target_name", "魔法饼干模具")
        xs = dm.get("card_x", [0.310, 0.494, 0.685, 0.855])
        cardx = xs[idx] if idx < len(xs) else xs[-1]
        cardy = float(dm.get("card_y", 0.386))
        bought = 0
        for _ in range(int(dm.get("max_buys", 8))):
            img = dev.cap()
            if img is None:
                break
            try:
                shop_open = any("广场商店" in it["text"] for it in ocr.read_text(img))
            except Exception:
                shop_open = False
            if not shop_open and V.find_tpl(img, "mint_shop_title.png",
                                            [0.38, 0.10, 0.62, 0.20], 0.78) < 0.78:
                break
            sold = V.red_ratio(img, dm.get("soldout_roi", [0.44, 0.40, 0.56, 0.52]))
            if sold >= float(dm.get("soldout_red", 0.03)):
                log("猫薄荷：目标已售罄")
                break
            dev.tap(cardx, cardy, "图色:猫薄荷商品")
            dev.sleep(1.8)
            img = dev.cap()
            if img is None:
                break
            detail_ok = False
            try:
                detail_ok = any(tname in it["text"] for it in ocr.read_text(img))
            except Exception:
                pass
            if not detail_ok:
                log("猫薄荷：没打开「%s」详情" % tname)
                break
            buy = None
            try:
                for it in ocr.read_text(img):
                    if "购买" in it["text"] and float(dm.get("buy_y0", 0.62)) <= it["cy"] \
                            <= float(dm.get("buy_y1", 0.78)):
                        buy = it
                        break
            except Exception:
                pass
            bx = buy["cx"] if buy else float(dm.get("buy_x", 0.507))
            by = buy["cy"] if buy else float(dm.get("buy_y", 0.712))
            dev.tap(bx, by, "OCR:购买" if buy else "图色:购买")
            dev.sleep(2.2)
            bought += 1
        sc = dm.get("shop_close", [0.951, 0.153])
        dev.tap(sc[0], sc[1], "图色:关闭猫薄荷商店")
        dev.sleep(1.2)
        self._close_map(dev)
        log("猫薄荷商店完成：买了 %d 个「%s」" % (bought, tname))
        return True

    def _mail_try_state(self, state, slot):
        """本窗口的重试计数 {slot, tries, at}；换窗口自动归零。"""
        t = state.get("mail_try")
        if not isinstance(t, dict) or str(t.get("slot") or "") != str(slot):
            return {"slot": slot, "tries": 0, "at": 0}
        return t

    def _mail_pending(self, state):
        """窗口内且本窗口还没确认处理过 → True（失败后 60 秒才允许再试）。"""
        slot = _mail_slot()
        if state.get("mail_slot") == slot:
            return False
        t = self._mail_try_state(state, slot)
        try:
            if int(t.get("tries") or 0) >= MAIL_TRIES_MAX:
                return False
        except Exception:
            pass
        try:
            at = float(t.get("at") or 0)
        except Exception:
            at = 0
        if at and time.time() - at < MAIL_RETRY_SEC:
            return False
        return True

    def _mail_day_state(self, state):
        """当日邮箱领取次数与明细（跨天自动归零，避免读旧数据）。"""
        today = time.strftime("%Y-%m-%d")
        if state.get("mail_day") != today:
            state["mail_day"] = today
            state["mail_got"] = 0
            state["mail_got_items"] = []
        try:
            got = int(state.get("mail_got") or 0)
        except Exception:
            got = 0
        items = state.get("mail_got_items")
        if not isinstance(items, list):
            items = []
        return got, items

    def mail_due(self, dev):
        """当前是否处于整点邮箱窗口、本窗口没处理过且今日未满 3 次。"""
        if not FEAT.on("plaza", "mail"):
            return False
        if not mail_window():
            return False
        st = self._load_state(dev)
        got, _ = self._mail_day_state(st)
        if got >= MAIL_DAILY_MAX:
            return False
        return self._mail_pending(st)

    def visit_tasks(self, dev):
        """广场里的默认往来：猫薄荷（每天一次）+ 偶数整点小狗邮箱。"""
        state = self._load_state(dev)
        today = time.strftime("%Y-%m-%d")
        if FEAT.on("plaza", "mint") and state.get("mint_day") != today:
            try:
                if self.claim_mint(dev):
                    state["mint_day"] = today
                    self._save_state(dev, state)
            except Exception as e:
                dev.log("猫薄荷异常：%s" % e)
        if not FEAT.on("plaza", "mail"):
            return
        got, _ = self._mail_day_state(state)
        if mail_window():
            slot = _mail_slot()
            if got >= MAIL_DAILY_MAX:
                dev.log("小狗邮箱：今日 %d/%d 次已领完，不再进入邮箱小狗"
                        % (got, MAIL_DAILY_MAX))
            elif self._mail_pending(state):
                self.last_mail_reason = ""
                ok = False
                # ★ 22:00 轮次（当天最后一个窗口）没领满 3 次 → 不挑，随便领一个
                forced = is_last_mail_window() and got < MAIL_DAILY_MAX
                try:
                    ok = self.scan_mail(dev, state=state, forced=forced)
                except Exception as e:
                    dev.log("小狗邮箱异常：%s" % e)
                reason = self.last_mail_reason
                definitive = reason in MAIL_DEFINITIVE
                t = self._mail_try_state(state, slot)
                t["tries"] = int(t.get("tries") or 0) + 1
                t["at"] = time.time()
                if definitive:
                    # 确实看到「领完了 / 下个奖励 / 地图上没红礼盒 / 采集未领」才作废本窗口
                    state["mail_slot"] = slot
                    state.pop("mail_try", None)
                else:
                    state["mail_try"] = t
                self._save_state(dev, state)
                got, _ = self._mail_day_state(state)
                if ok:
                    dev.log("小狗邮箱窗口已处理（%s，今日 %d/%d）"
                            % (slot, got, MAIL_DAILY_MAX))
                elif definitive:
                    dev.log("小狗邮箱：本窗口确认无信/已领过（%s，%s）→ 不再重试"
                            % (reason, slot))
                else:
                    dev.log("小狗邮箱：本轮没走通（%s）→ %d 秒后在窗口内重试（第 %d/%d 次）"
                            % (reason or "异常", MAIL_RETRY_SEC,
                               t["tries"], MAIL_TRIES_MAX))

    # ---------- 领挂机奖励 ----------
    def _claim_idle(self, dev, keep_panel=True):
        """keep_panel=True 保留「离开广场」面板（任务模式直接离开）；
        False 则领完/按钮灰时关掉面板，让画面回到广场场景（驻留模式）。"""
        img = dev.cap()
        if not self._panel_open(img):
            xp = V.find_tpl_pos(img, "btn_close_x.png", [0.94, 0.01, 1.0, 0.13], 0.78) \
                if img is not None else {"score": 0.0}
            if xp["score"] < 0.78:
                dev.log("没认出广场右上 X，跳过领奖")
                return False
            dev.log("点广场右上 X 调出「离开广场」面板 (分%.2f)" % xp["score"])
            dev.tap(xp["cx"], xp["cy"], "模板:btn_close_x")
            dev.sleep(2.0)
            img = dev.cap()
            if not self._panel_open(img):
                dev.log("没弹出「离开广场」面板，跳过领奖")
                return False

        cp = V.find_tpl_pos(img, self.TPL.get("claim", "plaza_claim.png"),
                            self.BOXES.get("claim", [0.1, 0.82, 0.9, 0.97]),
                            self.THR)
        has_cp = cp["score"] >= self.THR
        cx = cp["cx"] if has_cp else self.B.get("claim_all", [0.594, 0.893])[0]
        cy = cp["cy"] if has_cp else self.B.get("claim_all", [0.594, 0.893])[1]
        g = V.greenness(img, cx, cy, 0.030, 0.022)
        if g < float(self.T.get("claim_green", 25)):
            if keep_panel:
                dev.log("「一次领回」按钮是灰的（绿度 %d）→ 不领，保留面板" % round(g))
            else:
                dev.log("「一次领回」按钮是灰的（绿度 %d）→ 关面板回广场驻留" % round(g))
                p = self.B.get("leave_panel_x", [0.758, 0.07])
                dev.tap(p[0], p[1], "图色:关闭离开广场面板")
                dev.sleep(1.2)
            return True
        dev.log("点「一次领回」%s @(%.3f,%.3f)"
                % ("（模板 %.2f）" % cp["score"] if has_cp else "（配置坐标）", cx, cy))
        dev.tap(cx, cy, "模板:一次领回" if has_cp else "图色:一次领回")
        dev.sleep(1.0)
        gone = 0
        for _ in range(10):
            dev.sleep(0.9)
            img = dev.cap()
            if img is None:
                break
            got = V.find_tpl(img, self.TPL.get("got", "plaza_got.png"),
                             self.BOXES.get("got", [0.15, 0.18, 0.42, 0.38]),
                             self.THR) >= self.THR
            if not got:
                try:
                    got = any("已获得" in it["text"] for it in ocr.read_text(img))
                except Exception:
                    got = False
            if not got:
                gone += 1
                if gone >= 2:
                    break
                continue
            gone = 0
            self._tap_got_layer(dev, img)
        return True

    # ---------- 离开广场 ----------
    def _leave_plaza(self, dev):
        for _ in range(4):
            if not self._in_plaza(dev):
                return nav.back_to_main(dev, 8)
            img = dev.cap()
            # 点「离开」时可能弹「目前无法使用广场服务器/网络联机不稳定」：先点确认
            if img is not None and nav.dismiss_net_dialog(dev, img, dev.log):
                dev.sleep(0.8)
                continue
            panel = self._panel_open(img)
            lp = self._find_leave_btn(img) if panel else None
            if panel and lp:
                dev.log("点「离开」(%.2f) @(%.3f,%.3f)"
                        % (lp["score"], lp["cx"], lp["cy"]))
                dev.tap(lp["cx"], lp["cy"], "模板:离开广场")
                dev.sleep(float(self.T.get("leave_wait_s", 20)))
                return nav.back_to_main(dev, 8)
            if panel:
                dev.log("离开弹窗已开但没认出「离开」按钮，重试")
                dev.sleep(1.5)
                continue
            dev.log("离开广场：按返回键打开「离开广场」弹窗")
            dev.back()
            dev.sleep(1.5)
            if not self._in_plaza(dev):
                return nav.back_to_main(dev, 8)
        return nav.back_to_main(dev, 8)

    def run(self, dev):
        if not FEAT.on("plaza", "idle"):
            dev.log("广场挂机：领取挂机奖励未勾选 → 跳过")
            return True
        cd = CD.Cooldown(dev.serial)
        if not cd.ready("plaza"):
            dev.log("广场挂机还在冷却（%s后），跳过" % CD.fmt(cd.left_ms("plaza")))
            return True
        if not self._ensure_plaza(dev):
            return False
        try:
            self._claim_idle(dev)
        finally:
            self._leave_plaza(dev)
        cd.set("plaza", CD.now_ms() + 30 * 60 * 1000)
        dev.log("广场挂机完成，下次 30 分钟后再进广场")
        return True
