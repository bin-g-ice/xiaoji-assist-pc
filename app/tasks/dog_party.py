# -*- coding: utf-8 -*-
"""蛋糕犬大集合（赛季活动，每日清票；用户 2026-12-23 需求，对齐手机版 功能/蛋糕犬大集合.js）：

主界面 →「冒险」→ 底部「全新模式」→「蛋糕犬大集合」卡片
→（自动走过去）两个小游戏选择页 → 点左边「蛋糕犬大集合」
→ 活动页（票 x/7，顶部小倒计时是 0 点重置）→ 点「游戏开始」（-1 票）
→ 匹配（正在搜寻一起玩游戏的饼干…）→ 游戏内挂机
→ 结算页「游戏结果」→ 点「离开」→ 回到活动页 → 再点「游戏开始」…
  直到票清空（或绿色按钮消失/次数已用完）→ 当日完成，第二天再来。

★ 开放时间（用户口径）：每天 10:00–12:00、22:00–24:00 各 2 小时；
  未开放时在全新模式点卡片只进广场、不会走到小游戏。
  → 窗口外 run() 把下次执行约到下一个开放时段（defer_until = 不计失败）；
    窗口内 in_priority_window()=True，runner 会把本任务排到所有任务最前面。
★ 安全闸：每步先用模板识别当前界面（结算 / 匹配 / 选机 / 活动页 / 冒险页 / 主界面），
  只点已确认界面上的按钮；认不出只观察，超时就存现场图停手，不盲点。
"""
import re
import time

from .base import Task
from ..core import features as FEAT, nav, ocr, vision as V

TPL = {
    "card": "dog_party_card.png",
    "select": "dog_party_select.png",
    "start": "dog_party_start.png",
    "title": "dog_party_title.png",
    "matching": "dog_party_matching.png",
    "leave": "dog_party_leave.png",
}

BOX = {
    "card": [0.0, 0.16, 1.0, 0.48],
    "select": [0.24, 0.80, 0.56, 0.97],
    "start": [0.62, 0.84, 0.95, 0.99],
    "title": [0.0, 0.0, 0.25, 0.12],
    "matching": [0.36, 0.49, 0.64, 0.67],
    "leave": [0.78, 0.84, 1.0, 0.99],
}

THR = 0.86

# 每天开放时段（开始小时, 结束小时），左闭右开：10:00-12:00、22:00-24:00
OPEN_WINDOWS = ((10, 12), (22, 24))
# 每天最多几场（票上限 7；多留 1 场余量）
MAX_GAMES = 8
# 单次匹配最长等待（秒）
MATCH_TIMEOUT_S = 120
# 点「游戏开始」后等匹配出现的总超时（秒）；游戏内约 90 秒
PLAY_TIMEOUT_S = 420
# 点「游戏开始」后仍停在活动页，等多久算这次点击没生效（秒）
START_WAIT_S = 10


def in_window(ts=None):
    """当前是否在开放时段（每天 10:00–12:00、22:00–24:00）。"""
    if ts is None:
        ts = time.time()
    h = time.localtime(ts).tm_hour
    return any(a <= h < b for a, b in OPEN_WINDOWS)


def next_window_ts(ts=None):
    """下一个开放时段的开始时间（毫秒时间戳）；当前就在窗口内返回 0。"""
    if ts is None:
        ts = time.time()
    if in_window(ts):
        return 0
    lt = time.localtime(ts)
    for day_off in (0, 1):
        for hh, _mm in OPEN_WINDOWS:
            cand = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday + day_off,
                                hh, 0, 0, 0, 0, -1))
            if cand > ts:
                return int(cand * 1000)
    return 0


def _fmt_ts(ms):
    return time.strftime("%m-%d %H:%M", time.localtime(ms / 1000.0))


class DogPartyTask(Task):
    key = "dog_party"
    label = "蛋糕犬大集合"
    daily = True

    def __init__(self):
        self.completed_today = None
        self.defer_until = None

    # ---------------- 优先时段钩子（runner 调度用） ----------------
    def in_priority_window(self):
        return in_window()

    def next_priority_at(self):
        return next_window_ts()

    # ---------------- 基础 helpers ----------------
    @staticmethod
    def _ocr(img, box=None, scale=1.0):
        try:
            return ocr.read_text(img, box, scale=scale)
        except Exception:
            return []

    def _tpl(self, img, key, thr=THR):
        return V.find_tpl_pos(img, TPL[key], BOX[key], thr)

    def _read_tickets(self, img):
        """活动页右上角票数「6/7」→ 6；读不出返回 -1。"""
        for it in self._ocr(img, [0.62, 0.0, 0.82, 0.12], scale=1.6):
            t = str(it.get("text") or "").replace(" ", "")
            m = re.search(r"(\d{1,2})\s*/\s*(\d{1,2})", t)
            if m:
                return int(m.group(1))
        return -1

    def _classify(self, img):
        """按模板识别当前界面（实测 8 张截图互不串分，命中 1.0 / 未命中 0.0）。"""
        # ★ 2026-12-24 实机：结算「游戏结果」页被异常提示弹窗（「似乎发生了意想不到的问题…」）
        #   盖住时，右下「离开」模板仍 0.97 命中。不先排除会被当成正常结算页，
        #   反复点被弹窗吃掉的「离开」还虚增场次 → 这里先判弹窗。
        try:
            if nav.net_dialog_open(img):
                return "popup"
        except Exception:
            pass
        if self._tpl(img, "leave")["score"] >= THR:
            return "result"
        if self._tpl(img, "matching")["score"] >= THR:
            return "matching"
        if self._tpl(img, "select")["score"] >= THR:
            return "select"
        if self._tpl(img, "start")["score"] >= THR:
            return "activity"
        if self._tpl(img, "title")["score"] >= THR:
            return "activity_title"
        if self._tpl(img, "card")["score"] >= THR:
            return "adv"
        if any("全新模式" in str(it.get("text") or "") and it.get("cy", 0) > 0.84
               for it in self._ocr(img, [0.0, 0.84, 1.0, 1.0], scale=1.4)):
            return "adv"
        try:
            if nav.in_main(img):
                return "main"
        except Exception:
            pass
        return "unknown"

    # ---------------- 导航动作 ----------------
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
        for it in its or []:
            if ("冒险" in str(it.get("text") or "")
                    and 0.78 <= it.get("cx", 0) <= 1.0 and 0.84 <= it.get("cy", 0) <= 1.0):
                log("主界面 → 点「冒险」@(%.3f,%.3f)" % (it["cx"], it["cy"]))
                dev.tap(it["cx"], it["cy"], "OCR:冒险")
                return True
        return False

    def _tap_card(self, dev, log):
        """在「冒险 → 全新模式」抽屉里找「蛋糕犬大集合」卡片并点进去。
        返回 True（已点/已在活动内）/ "end"（赛季结束/活动下线）/ False（停手）。"""
        tab_tried = False
        for sw in range(6):
            img = dev.cap()
            if img is None:
                return False
            if nav.dismiss_net_dialog(dev, img, log):
                dev.sleep(0.8)
                continue
            st = self._classify(img)
            if st in ("select", "activity", "activity_title", "matching", "result"):
                return True
            if st == "main":
                return False
            if st != "adv":
                log("不在冒险/全新模式页面（%s）→ 停止找蛋糕犬卡片" % st)
                return False
            p = self._tpl(img, "card")
            if p["score"] >= THR:
                cx = min(0.95, max(0.05, p["cx"]))
                cy = min(0.86, max(0.18, p["cy"] + 0.18))
                log("全新模式 → 点「蛋糕犬大集合」卡片 @(%.3f,%.3f)" % (cx, cy))
                dev.tap(cx, cy, "模板:蛋糕犬大集合卡片")
                dev.sleep(2.6)
                return True
            # 可能停在别的页签（大事记等）→ 先点底部「全新模式」
            in_new = any("全新模式" in str(it.get("text") or "") and it.get("cy", 0) < 0.20
                         for it in self._ocr(img, [0.0, 0.0, 0.5, 0.22], scale=1.4))
            its_b = self._ocr(img, [0.0, 0.84, 1.0, 1.0], scale=1.4)
            tab = None
            for it in its_b:
                t = str(it.get("text") or "").replace(" ", "")
                if "全新模式" in t and 0.10 <= it.get("cx", 0) <= 0.95:
                    tab = it
                    break
            if tab and not in_new and not tab_tried:
                tab_tried = True
                log("冒险页 → 点底部「全新模式」页签 @(%.3f,%.3f)" % (tab["cx"], tab["cy"]))
                dev.tap(tab["cx"], tab["cy"], "OCR:全新模式页签")
                dev.sleep(1.8)
                continue
            # 当前屏没这张卡 → 左右滑动找
            if sw % 2 == 0:
                sx1, sx2 = 0.78, 0.22
            else:
                sx1, sx2 = 0.22, 0.78
            log("全新模式当前屏没有「蛋糕犬大集合」卡片 → 滑动找卡")
            dev.swipe(sx1, 0.52, sx2, 0.52, 600)
            dev.sleep(1.4)
        log("全新模式左右滑动都找不到「蛋糕犬大集合」卡片（赛季结束/活动下线）→ 今日不再执行")
        return "end"

    # ---------------- 主流程 ----------------
    def run(self, dev):
        log = dev.log
        if not FEAT.on("dog_party", "play"):
            log("蛋糕犬大集合：参与清票未勾选 → 跳过")
            self.completed_today = True
            return True
        self.completed_today = None
        self.defer_until = None
        now = time.time()
        if not in_window(now):
            self.defer_until = next_window_ts(now)
            log("蛋糕犬大集合未到开放时间（每天 10:00-12:00、22:00-24:00）→ 约到 %s 再来清票"
                % _fmt_ts(self.defer_until))
            return False
        run_day = time.strftime("%Y-%m-%d")
        log("蛋糕犬大集合：当前在开放时段 → 优先清票（票清空即当天完成）")

        games = 0
        finished = False
        phase = "goto"          # goto → activity → clicked → playing
        phase_t = time.monotonic()
        click_t = 0.0
        click_guard = 0.0
        click_tries = 0
        title_frames = 0
        match_logged = False
        match_since = 0.0
        popup_tries = 0
        popup_frames = 0

        for _step in range(1600):
            img = dev.cap()
            if img is None:
                dev.sleep(0.8)
                continue
            if nav.dismiss_net_dialog(dev, img, log):
                dev.sleep(0.8)
                continue
            st = self._classify(img)
            nowm = time.monotonic()

            # ---- 异常提示弹窗（「意想不到的问题…请重启游戏再试一把」）：点确认关掉 ----
            if st == "popup":
                popup_frames += 1
                if popup_frames > 6:
                    log("异常提示弹窗（意想不到的问题）连续 %d 次关不掉 → 存图停手" % popup_frames)
                    dev.save_fail_shot("dog_party_err_popup")
                    nav.back_to_main(dev)
                    return False
                if nav.dismiss_confirm_modal(dev, img, log):
                    dev.sleep(0.8)
                    continue
                log("异常提示弹窗 → 第 %d 次重试识别「确认」按钮" % popup_frames)
                dev.sleep(0.8)
                continue
            popup_frames = 0

            # ---- 结算页：任何阶段看到都优先点「离开」----
            if st == "result":
                p = self._tpl(img, "leave")
                if p["score"] >= THR:
                    log("结算页 → 点「离开」@(%.3f,%.3f)" % (p["cx"], p["cy"]))
                    dev.tap(p["cx"], p["cy"], "模板:离开结算")
                    dev.sleep(2.2)
                    games += 1
                    log("第 %d 场打完 → 已点离开，回活动页继续清票" % games)
                    if games >= MAX_GAMES:
                        log("已打 %d 场（达到每日票数上限）→ 今日结束" % games)
                        finished = True
                        break
                    phase = "goto"
                    phase_t = time.monotonic()
                    click_tries = 0
                    match_logged = False
                    match_since = 0.0
                    continue

            # ---- 入口阶段：主界面 → 冒险 → 卡片 → 选机 → 活动页 ----
            if phase == "goto":
                if st in ("activity", "activity_title"):
                    phase = "activity"
                    phase_t = nowm
                    title_frames = 0
                    continue
                if st == "select":
                    p = self._tpl(img, "select")
                    log("小游戏选择 → 选左边「蛋糕犬大集合」@(%.3f,%.3f)" % (p["cx"], p["cy"]))
                    dev.tap(p["cx"], p["cy"], "模板:蛋糕犬大集合（左）")
                    dev.sleep(2.4)
                    continue
                if st == "matching":
                    phase = "playing"
                    phase_t = nowm
                    match_since = nowm
                    continue
                if st == "main":
                    its = self._ocr(img, [0.0, 0.78, 1.0, 1.0], scale=1.5)
                    if not self._tap_adv(dev, img, its, log):
                        # ★ 2026-12-24 实机：主界面有时被活动/服装广告弹窗（如「传奇服装」
                        #   大图）盖住，「冒险」按钮模板/OCR 都被挡 → 以前直接停手，10:00
                        #   窗口白跑一次。这里先点弹窗右上角 X 关掉再重试。
                        fx = nav.find_x(img)
                        if fx and popup_tries < 5:
                            popup_tries += 1
                            log("主界面被弹窗遮挡（没认出「冒险」）→ 点右上 X 关闭 (%d/5)"
                                % popup_tries)
                            dev.tap(fx["cx"], fx["cy"], "图色:关闭主界面弹窗X")
                            dev.sleep(1.2)
                            continue
                        log("主界面没认出「冒险」→ 停手")
                        return False
                    popup_tries = 0
                    dev.sleep(2.4)
                    continue
                if st == "adv":
                    popup_tries = 0
                    r = self._tap_card(dev, log)
                    if r == "end":
                        self.completed_today = True
                        nav.back_to_main(dev)
                        return True
                    if not r:
                        log("找「蛋糕犬大集合」卡片失败 → 停手")
                        return False
                    continue
                if nowm - phase_t > 90:
                    log("从主界面/冒险页进入蛋糕犬大集合超时（%.0fs）→ 停手"
                        % (nowm - phase_t))
                    dev.save_fail_shot("dog_party_enter")
                    nav.back_to_main(dev)
                    return False
                dev.sleep(0.8)
                continue

            # ---- 活动页：清票循环 ----
            if phase == "activity":
                tk = self._read_tickets(img)
                if tk == 0:
                    log("活动页票数 0/7 → 票已清空，今日完成")
                    finished = True
                    break
                if st == "activity":
                    if nowm < click_guard:
                        dev.sleep(0.6)
                        continue
                    title_frames = 0
                    p = self._tpl(img, "start")
                    log("活动页（票 %s）→ 点「游戏开始」@(%.3f,%.3f)"
                        % (str(tk) if tk >= 0 else "?", p["cx"], p["cy"]))
                    dev.tap(p["cx"], p["cy"], "模板:游戏开始")
                    click_t = time.monotonic()
                    click_guard = click_t + 2.5
                    click_tries += 1
                    phase = "clicked"
                    dev.sleep(0.8)
                    continue
                if st == "activity_title":
                    if tk > 0:
                        title_frames += 1
                        if title_frames >= 6:
                            log("活动页票还有 %d 张但没认出绿色「游戏开始」按钮 → 停手（稍后重试）" % tk)
                            dev.save_fail_shot("dog_party_no_start")
                            nav.back_to_main(dev)
                            return False
                        dev.sleep(0.7)
                        continue
                    # 票读不出/为 0：等活动页动画收尾，仍没有按钮 → 当作票已用完
                    title_frames += 1
                    if title_frames >= 6:
                        log("活动页没有绿色「游戏开始」按钮（票 %s）→ 票已用完，今日完成"
                            % (str(tk) if tk >= 0 else "未读出"))
                        finished = True
                        break
                    dev.sleep(0.7)
                    continue
                if st == "main" or st == "adv" or st == "select":
                    phase = "goto"
                    phase_t = nowm
                    continue
                if nowm - phase_t > 20:
                    log("活动页上连续 20 秒认不出界面（%s）→ 停手" % st)
                    dev.save_fail_shot("dog_party_activity_unknown")
                    nav.back_to_main(dev)
                    return False
                dev.sleep(0.8)
                continue

            # ---- 刚点过「游戏开始」：等匹配遮罩 / 离开活动页 ----
            if phase == "clicked":
                if st == "matching":
                    phase = "playing"
                    phase_t = nowm
                    match_since = nowm
                    match_logged = False
                    continue
                if st == "activity":
                    if nowm - click_t > START_WAIT_S:
                        if click_tries >= 3:
                            log("连续 %d 次点「游戏开始」都没进入匹配（票已用完/按钮不可用）→ 今日结束"
                                % click_tries)
                            finished = True
                            break
                        log("点了「游戏开始」%.0fs 仍停在活动页 → 重点一次"
                            % (nowm - click_t))
                        phase = "activity"
                        click_guard = 0.0
                        continue
                    dev.sleep(0.6)
                    continue
                if nowm - click_t < 3.5:
                    # 过渡动画（活动页标题/加载中）→ 稍等再看
                    dev.sleep(0.5)
                    continue
                log("点「游戏开始」后已离开活动页（界面 %s）→ 进入匹配/游戏" % st)
                phase = "playing"
                phase_t = nowm
                match_since = 0.0
                continue

            # ---- 匹配 + 游戏内挂机：只等结算页「离开」----
            if phase == "playing":
                if st == "matching":
                    if not match_logged:
                        log("匹配中（正在搜寻一起玩游戏的饼干）→ 挂机等待")
                        match_logged = True
                    if not match_since:
                        match_since = nowm
                    if nowm - match_since > MATCH_TIMEOUT_S:
                        log("匹配超过 %d 秒仍未开始 → 停手（稍后重试）" % MATCH_TIMEOUT_S)
                        dev.save_fail_shot("dog_party_match_timeout")
                        nav.back_to_main(dev)
                        return False
                    dev.sleep(1.5)
                    continue
                if st == "activity" and nowm - phase_t > 3:
                    log("匹配结束但还停在活动页（没进游戏）→ 回活动页重新点「游戏开始」")
                    phase = "activity"
                    click_guard = 0.0
                    continue
                if st in ("adv", "main", "select"):
                    log("游戏/匹配途中回到 %s 界面 → 重新走入口流程" % st)
                    phase = "goto"
                    phase_t = nowm
                    match_since = 0.0
                    continue
                if nowm - phase_t > PLAY_TIMEOUT_S:
                    log("等待游戏结算超过 %d 秒 → 停手（可能被踢出/卡住）" % PLAY_TIMEOUT_S)
                    dev.save_fail_shot("dog_party_play_timeout")
                    nav.back_to_main(dev)
                    return False
                # 游戏内 / 加载中：挂机等待，不点任何东西
                dev.sleep(1.2)
                continue

        log("蛋糕犬大集合本轮结束：共打 %d 场%s"
            % (games, "，票已清空" if finished else ""))
        nav.back_to_main(dev)
        if finished:
            if time.strftime("%Y-%m-%d") == run_day:
                self.completed_today = True
                log("蛋糕犬大集合今日票已清空 → 标记今日完成，明天再来")
                return True
            # 清票时跨过 0 点：新一天的票已重置 → 不写今日完成，约到 10:00 再来
            self.defer_until = next_window_ts()
            log("清票时跨过 0 点（新一天票已重置）→ 约到 %s 再清"
                % _fmt_ts(self.defer_until or 0))
            return False
        log("蛋糕犬大集合本轮未清完票（异常结束）→ 稍后重试")
        return False
