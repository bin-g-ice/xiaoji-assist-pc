# -*- coding: utf-8 -*-
"""糖果擂台赛（赛季活动，每日清票一次；对齐手机版 功能/糖果擂台赛.js）：

主界面 →「冒险」→ 底部「全新模式」→ 左右滑动找「糖果擂台赛」卡片
→ 糖果擂台赛主界面（读赛季剩余时间：到期/下线就不做；读票：为 0 今日不再打）
→ 点右下角「挑战」→ 对手列表
→ 只点**最上面那一行**的绿色「战斗」（rank 1；绝不点下面排名低的）
→ 编队页「开始战斗」→（有配料/确认弹窗就按提示确认；出现购买类弹窗绝不点确认）
→ 等结算页（胜利/失败等）→ 点「离开」（点画面空白处露出按钮；绝不点「前往王国」）
→ 回到对手列表 → 再点最上方「战斗」→ 直到票清空 / 提示次数用完
→ 今日不再执行（daily）。

★ 安全闸（同星星塔，用户 2026-12-17：绝不能点到商店/乱消费）：
  所有点击/滑动走 _gtap / _gswipe：动作前先用 _classify 识别当前界面，
  只有处于白名单状态才真的执行；认不出/不在预期 → 记日志 + 存现场图 + 停手，绝不盲点。
  右上方货币/钻石栏区域 (x>0.74 且 y<0.13) 一律禁点。
  点击走 _tap_once（socket 单次发送，失败不补点，避免同一坐标点两次）。
  结算页认不出时只观察不点击；按钮没露出时只在画面中央空白处点，绝不碰
  「前往王国」/「离开」/货币栏；多次仍不出来就停手。
"""
import re
import time

from .base import Task
from ..core import features as FEAT, nav, ocr, vision as V

TPL = {
    "card": "candy_arena_card.png",
    "challenge": "candy_arena_challenge.png",
    "fight": "candy_arena_fight.png",
    "start": "candy_arena_start.png",
}

BOX = {
    "card": [0.0, 0.14, 1.0, 0.50],
    "challenge": [0.82, 0.82, 1.0, 0.97],
    "fight": [0.84, 0.12, 1.0, 0.98],
    "start": [0.82, 0.83, 1.0, 0.98],
}

# 「剩余时间：27天18:04」「13天16:04」「0天00:00」…
TIME_RE = re.compile(
    r"^(?:剩余时间\s*[:：]?\s*)?(?:(?P<d>\d+)\s*天)?\s*"
    r"(?P<h>\d{1,2})\s*[:：]\s*(?P<m>\d{2})(?:\s*[:：]\s*(?P<s>\d{2}))?$")
TICKET_FRAC_RE = re.compile(r"^(\d{1,2})/(\d{1,2})$")
TICKET_NUM_RE = re.compile(r"^\d{1,2}$")

# 状态中文名（只用于日志）
STATE_CN = {
    "main": "主界面", "adv": "冒险页", "ca_main": "糖果擂台赛主界面",
    "ca_list": "对手列表", "ca_team": "编队页", "ca_result": "结算页",
    "battle": "战斗中", "warn": "确认弹窗", "buyout": "次数用完提示",
    "notice": "提示弹窗（对手信息更新/正在被攻击）",
    "upgr": "升级/达成浮层（点击完成）",
    "confirm": "居中确认提示弹窗（排名变动等）",
    "unknown": "未识别界面", "none": "无画面",
}

# 结算页按钮未露出时点一下画面空白处（居中、避开 前往王国/离开/右上角）
RESULT_BLANK = (0.50, 0.35)


class CandyArenaTask(Task):
    key = "candy_arena"
    label = "糖果擂台赛"
    daily = True
    long_running = True       # 可能连跑 >10 分钟：优先时段活动快开放时先让路

    def __init__(self):
        self._season_logged = False
        self.completed_today = None

    # ---------------- 基础 helpers ----------------
    @staticmethod
    def _ocr(img, box=None, scale=1.0):
        try:
            return ocr.read_text(img, box, scale=scale)
        except Exception:
            return []

    @staticmethod
    def _txt(its):
        return "".join(it["text"] for it in (its or []))

    @staticmethod
    def _has(its, words, box=None):
        for it in its or []:
            t = it["text"]
            if box is not None and not (box[0] <= it["cx"] <= box[2] and box[1] <= it["cy"] <= box[3]):
                continue
            for w in words:
                if w in t:
                    return it
        return None

    @staticmethod
    def _norm_num(t):
        return (t.replace("O", "0").replace("o", "0").replace("I", "1")
                .replace("l", "1").replace("|", "1"))

    # ---------------- 界面识别 ----------------
    def _on_adv(self, its):
        n = 0
        for it in its or []:
            if it["cy"] < 0.88:
                continue
            t = it["text"]
            for w in ("大事记", "全新模式", "全新扭蛋", "赛季", "成长", "特别收录"):
                if w in t:
                    n += 1
                    break
        hdr = any("冒险" in it["text"] and it["cy"] < 0.12 and it["cx"] < 0.22 for it in (its or []))
        return n >= 2 or (hdr and n >= 1)

    def _on_ca_main(self, img, its=None):
        its = its if its is not None else self._ocr(img)
        title = any(it["text"].strip() == "糖果擂台赛" and it["cy"] < 0.10 and it["cx"] < 0.25
                    for it in its)
        if not title:
            return False
        p = V.find_tpl_pos(img, TPL["challenge"], BOX["challenge"], 0.85)
        if p["score"] >= 0.85:
            return True
        return bool(self._has(its, ["挑战"], BOX["challenge"]))

    def _on_ca_team(self, img, its=None):
        its = its if its is not None else self._ocr(img)
        p = V.find_tpl_pos(img, TPL["start"], BOX["start"], 0.85)
        if p["score"] >= 0.85:
            return True
        w = self._has(its, ["开始战斗"], BOX["start"])
        team = self._has(its, ["队伍设置", "快速上阵", "物遣上阵"])
        return bool(w and team)

    def _on_ca_result(self, its):
        """结算页：顶部中央「糖果擂台赛」+ 胜利/失败/每日奖励/最高等级/当前区域排名。"""
        title = any(it["text"].strip() == "糖果擂台赛" and 0.35 < it["cx"] < 0.65
                    and 0.05 < it["cy"] < 0.18 for it in (its or []))
        if not title:
            return False
        return bool(self._has(its, ["胜利", "失败", "平局", "战败", "战平"])
                    or self._has(its, ["每日奖励", "最高等级", "当前区域排名"]))

    @staticmethod
    def _find_leave(its):
        """结算页「离开」：在右下角（cx>0.86）。左侧的「前往王国」绝不点。"""
        for it in its or []:
            t = it["text"].strip()
            if t in ("离开", "离开！", "离开!") and it["cy"] > 0.84 and 0.86 < it["cx"] < 0.98:
                return it
        return None

    def _fight_buttons(self, img, thr=0.85):
        """对手列表里所有绿色「战斗」按钮，按 cy 从小到大（最上面优先）。

        实测（1920x1080）：第1名按钮中心 (0.899,0.259)，第2名 (0.899,0.467)，
        第3名 (0.899,0.674)，匹配分 0.99~1.00。
        """
        try:
            hits = V.find_tpl_all(img, TPL["fight"], BOX["fight"], thr, 8)
        except Exception:
            hits = []
        hits = [h for h in hits if 0.84 <= h["cx"] <= 1.0 and h["cy"] >= 0.10]
        hits.sort(key=lambda h: h["cy"])
        return hits

    def _on_ca_list(self, img, its=None):
        its = its if its is not None else self._ocr(img)
        cnt = 0
        for w in ("请选择对手", "免费刷新", "我的位置"):
            if self._has(its, [w]):
                cnt += 1
        if cnt >= 2:
            return True
        return bool(cnt >= 1 and self._fight_buttons(img))

    def _in_battle(self, img):
        its = self._ocr(img, [0.0, 0.68, 0.24, 0.99])
        if self._has(its, ["自动战斗"]):
            return True
        for it in self._ocr(img, [0.30, 0.0, 0.70, 0.14]):
            if re.search(r"\d{1,2}\s*[:：]\s*\d{2}(?!\.)", it["text"]):
                return True
        return False

    def _warn_open(self, its, img=None):
        if self._has(its, ["未装载配料", "未装配料", "确定要开始战斗", "未安装配料"]):
            return True
        if img is not None and V.find_tpl(img, "arena_warn.png", [0.34, 0.24, 0.66, 0.44], 0.80) >= 0.80:
            return True
        return False

    @staticmethod
    def _bought_out_open(its):
        s = CandyArenaTask._txt(its)
        for w in ("购买完所有", "已购买完", "等候明天", "次数已用完", "次数已全部用完",
                  "票已用完", "门票已用完", "挑战次数不足", "次数不足", "明天再来", "明天再战"):
            if w in s:
                return True
        return False

    def _notice_open(self, its):
        """列表上的提示弹窗：「对手信息更新且正在被攻击，请稍后挑战或刷新对手」+「确认」。"""
        s = self._txt(its)
        if not any(w in s for w in ("对手信息更新", "正在被攻击", "稍后挑战", "刷新对手",
                                    "已被攻击", "排名发生变化", "对手已更新", "已被挑战")):
            return False
        return bool(self._find_notice_confirm(its))

    @staticmethod
    def _overlay_done(its):
        """「已升级…区域」等达成浮层：底部中央有「点击完成」（实机 (0.501,0.919)）。"""
        for it in its or []:
            t = it["text"].strip()
            if t in ("点击完成", "点击继续") and 0.30 < it["cx"] < 0.70 and 0.80 < it["cy"] < 0.995:
                return it
        return None

    @staticmethod
    def _find_notice_confirm(its):
        for it in its or []:
            t = it["text"].strip()
            if t in ("确认", "确定", "确认！", "确定！") and 0.40 < it["cx"] < 0.62 \
                    and 0.58 < it["cy"] < 0.82:
                return it
        return None

    def _classify(self, img, its=None):
        """识别当前界面 → 状态字符串（见 STATE_CN）。识别不出返回 "unknown"。"""
        if img is None:
            return "none"
        its = its if its is not None else self._ocr(img)
        if self._in_battle(img):
            return "battle"
        if self._warn_open(its, img):
            return "warn"
        if self._bought_out_open(its):
            return "buyout"
        if self._notice_open(its):
            return "notice"
        if self._overlay_done(its):
            return "upgr"
        # ★ 2026-12-24：排名变动弹窗盖在擂台赛主界面上，但背景的「糖果擂台赛」
        #   标题和右下「挑战」仍在 → 旧逻辑误判 ca_main 直接点「挑战」被弹窗挡住。
        #   这类居中无 X 确认弹窗先识别并点绿色「确认」，安全闸也拦住其他点击。
        if nav.confirm_modal_open(img, its):
            return "confirm"
        if self._on_ca_result(its):
            return "ca_result"
        if self._on_ca_team(img, its):
            return "ca_team"
        if self._on_ca_list(img, its):
            return "ca_list"
        if self._on_ca_main(img, its):
            return "ca_main"
        if self._on_adv(its):
            return "adv"
        try:
            if nav.in_main(img):
                return "main"
        except Exception:
            pass
        return "unknown"

    # ---------------- 安全闸 ----------------
    def _safety_stop(self, dev, msg):
        try:
            dev.log("安全闸：" + msg + " → 不点击，停手")
        except Exception:
            pass
        try:
            dev.save_fail_shot("candy_arena_safety_stop")
        except Exception:
            pass

    def _tap_once(self, dev, x, y, src):
        """只点一次（替代 dev.tap）：socket 单次发送；失败也不补点，避免同一坐标点两次。"""
        try:
            dev.claim(x, y, src)
        except Exception:
            pass
        try:
            dev.log("点击 %s @(%.3f,%.3f)" % (src or "固定点", x, y))
        except Exception:
            pass
        w, h = int(getattr(dev, "w", 1920) or 1920), int(getattr(dev, "h", 1080) or 1080)
        px, py = int(round(x * w)), int(round(y * h))
        adb = getattr(dev, "adb", None)
        ok = False
        used_sock = False
        if adb is None:
            try:
                dev.tap(x, y, src)
                ok = True
            except Exception:
                ok = False
            return ok
        try:
            sock = getattr(adb, "_sock", None)
            if (sock is not None and getattr(adb, "_sock_ok", False)
                    and getattr(adb, "_sock_miss", 0) < 6):
                used_sock = True
                good, _ = sock.shell("input tap %d %d" % (px, py), 8)
                ok = bool(good)
        except Exception:
            ok = False
        if not used_sock and adb is not None:
            try:
                ok = bool(adb.tap_px(px, py))
            except Exception:
                ok = False
        try:
            dev.invalidate()
        except Exception:
            pass
        if not ok:
            try:
                dev.log("点击命令未确认送达（不重复点，交由后续画面判断）")
            except Exception:
                pass
        return ok

    def _gtap(self, dev, x, y, src, why, allow, img=None, its=None):
        """带安全闸的点击：只有当前界面属于 allow 才点，否则记日志停手返回 False。"""
        if img is None:
            img = dev.cap()
        if img is None:
            self._safety_stop(dev, "想点「%s」但截不到画面" % why)
            return False
        st = self._classify(img, its)
        if st not in allow:
            self._safety_stop(dev, "想点「%s」但当前界面是「%s」，不在预期[%s]"
                              % (why, STATE_CN.get(st, st), "/".join(STATE_CN.get(a, a) for a in allow)))
            return False
        if not (0.0 < x < 1.0 and 0.0 < y < 1.0):
            self._safety_stop(dev, "想点「%s」但坐标越界 (%.3f,%.3f)" % (why, x, y))
            return False
        # 右上角货币/钻石栏区域一律禁止点
        if x > 0.74 and y < 0.13:
            self._safety_stop(dev, "想点「%s」@(%.3f,%.3f) 位于右上角货币栏，禁止点击" % (why, x, y))
            return False
        self._tap_once(dev, x, y, src)
        return True

    def _gswipe(self, dev, x1, y1, x2, y2, ms, why, allow, img=None, its=None):
        """带安全闸的滑动：只有当前界面属于 allow 才滑。"""
        if img is None:
            img = dev.cap()
        if img is None:
            self._safety_stop(dev, "想滑动「%s」但截不到画面" % why)
            return False
        st = self._classify(img, its)
        if st not in allow:
            self._safety_stop(dev, "想滑动「%s」但当前界面是「%s」，不在预期[%s]"
                              % (why, STATE_CN.get(st, st), "/".join(STATE_CN.get(a, a) for a in allow)))
            return False
        dev.swipe(x1, y1, x2, y2, ms)
        return True

    # ---------------- 数值读取 ----------------
    def _read_tickets(self, img):
        """顶部票数：主界面/列表页是「5」，编队页是「5/5」→ 剩余张数；读不出返回 -1。"""
        if img is None:
            return -1
        for it in self._ocr(img, [0.70, 0.0, 0.85, 0.115]):
            t = self._norm_num(it["text"].strip().replace(" ", ""))
            if not (it["cy"] < 0.105 and 0.72 < it["cx"] < 0.83):
                continue
            m = TICKET_FRAC_RE.match(t)
            if m:
                left, total = int(m.group(1)), int(m.group(2))
                if 0 <= left <= 30 and 1 <= total <= 30 and left <= total:
                    return left
                continue
            if TICKET_NUM_RE.match(t):
                return int(t)
        return -1

    @staticmethod
    def _parse_time(t):
        """解析单个时间文本 → 秒；不匹配返回 None。"""
        s = (t or "").strip().replace(" ", "")
        if not s:
            return None
        if any(w in s for w in ("已结束", "活动结束", "已过期")):
            return 0
        m = TIME_RE.match(s)
        if not m:
            return None
        d = int(m.group("d") or 0)
        h, mi, sec = int(m.group("h")), int(m.group("m")), int(m.group("s") or 0)
        if d == 0 and h > 24:
            return None
        return d * 86400 + h * 3600 + mi * 60 + sec

    def _season_left(self, its):
        """在「糖果擂台赛主界面」等页面读带「剩余时间」的赛季时间；读不出返回 None。"""
        for it in its or []:
            t = it["text"]
            if "剩余时间" not in t:
                continue
            sec = self._parse_time(t)
            if sec is not None:
                return sec
        return None

    @staticmethod
    def _card_season_left(its, card_cx):
        """在「冒险 → 全新模式」抽屉里读糖果擂台赛卡片上的剩余时间。

        实机截图：标题 (0.603,0.292)、「S8赛季」(0.607,0.396)、「5/5」(0.566,0.650)、
        「13天16:04」(0.567,0.733) —— 卡片上只写「13天16:04」，不带「剩余时间」前缀。
        """
        best = None
        for it in its or []:
            if abs(it["cx"] - card_cx) > 0.16 or not (0.48 < it["cy"] < 0.88):
                continue
            sec = CandyArenaTask._parse_time(it["text"])
            if sec is not None:
                # 同一张卡片区域优先取最靠下的时间文本
                if best is None or it["cy"] > best[0]:
                    best = (it["cy"], sec)
        return best[1] if best else None

    def _season_gate(self, its, log):
        """读取当前界面赛季剩余时间；到点 → 标记今日完成并返回 True。"""
        sl = self._season_left(its)
        if sl is None:
            return False
        if sl <= 0:
            log("糖果擂台赛剩余时间已到（活动结束）→ 今日不再执行")
            self.completed_today = True
            return True
        if not self._season_logged:
            self._season_logged = True
            log("糖果擂台赛剩余时间约 %d天%d小时" % (sl // 86400, (sl % 86400) // 3600))
        return False

    # ---------------- 入口 ----------------
    def _tap_adv(self, dev, img=None, its=None):
        if img is None:
            img = dev.cap()
        if img is None:
            return False
        if its is None:
            its = self._ocr(img)
        p = V.find_tpl_pos(img, "btn_adv_new.png", [0.74, 0.82, 1.0, 1.0], 0.82)
        if p["score"] >= 0.82:
            return self._gtap(dev, p["cx"], p["cy"], "模板:冒险", "主界面「冒险」",
                              ("main",), img=img, its=its)
        p = V.find_tpl_pos(img, "btn_adv.png", [0.815, 0.855, 0.975, 0.975], 0.85)
        if p["score"] >= 0.85:
            return self._gtap(dev, p["cx"], p["cy"], "模板:冒险", "主界面「冒险」",
                              ("main",), img=img, its=its)
        h = self._has(its, ["冒险"], [0.78, 0.84, 1.0, 1.0])
        if h:
            return self._gtap(dev, h["cx"], h["cy"], "OCR:冒险", "主界面「冒险」",
                              ("main",), img=img, its=its)
        return False

    @staticmethod
    def _find_card_title(its):
        """全新模式抽屉里的「糖果擂台赛」卡片标题。

        ★ 2026-12-20 12-21 排查：OCR 把「糖」认成「唐」→ 读成「唐果擂台赛」，
          原代码只匹配「糖果擂台赛」子串 → 明明卡片在（左缘半露）却判成活动下线。
          这里放宽：含「擂台赛」/「擂+台」的卡片区域文本都认。
        """
        box = BOX["card"]
        for it in its or []:
            if not (box[0] <= it["cx"] <= box[2] and box[1] <= it["cy"] <= box[3]):
                continue
            t = str(it.get("text") or "").replace(" ", "")
            if "擂台赛" in t or ("擂" in t and "台" in t) or "糖唐果擂台" in t:
                return it
        return None

    def _tap_card(self, dev, log):
        """在「冒险 → 全新模式」抽屉里找「糖果擂台赛」卡片并点进去。

        返回 "ok"（已进入糖果擂台赛界面）/ "season_end"（到期/下线）/
        "not_found"（滑动整圈没找到：不标记完成，稍后重试）/ False。
        """
        tab_tried = False
        edge_swipes = 0
        for sw in range(7):
            img = dev.cap()
            if img is None:
                return False
            if nav.dismiss_net_dialog(dev, img, log):
                dev.sleep(0.8)
                continue
            its = self._ocr(img)
            if not self._on_adv(its):
                st = self._classify(img, its)
                if st in ("ca_main", "ca_list", "ca_result"):
                    return "ok"
                log("不在「冒险」抽屉界面 → 停止找卡片")
                return False
            tp = V.find_tpl_pos(img, TPL["card"], BOX["card"], 0.85)
            tit = self._find_card_title(its) or self._has(its, ["糖果擂台赛"], BOX["card"])
            if tp["score"] < 0.85 and not tit:
                # 还没切到「全新模式」页签（默认停在「大事记」）：底部有页签且页面不像
                # 全新模式抽屉 → 切一次；已切过就不再点，免得反复点页签。
                # 注意：抽屉顶部也有「大事记/全新模式」分组标题（cy≈0.13），不能拿它当已切换依据。
                in_new = bool(self._has(its, ["S8赛季", "进行中", "佳节广场", "蛋糕犬"]))
                tab = self._has(its, ["全新模式"], [0.10, 0.88, 0.95, 1.0])
                if tab and not in_new and not tab_tried:
                    tab_tried = True
                    if not self._gtap(dev, tab["cx"], tab["cy"], "OCR:全新模式页签",
                                      "「全新模式」页签", ("adv",), img=img, its=its):
                        return False
                    dev.sleep(1.6)
                    continue
            if tp["score"] >= 0.85:
                cx, cy, src, tcx = tp["cx"], tp["cy"] + 0.22, "模板:糖果擂台赛卡片", tp["cx"]
            elif tit:
                if tit["cx"] < 0.16 and edge_swipes < 2:
                    # 卡片半露在左边缘（点击容易点歪/点到边缘）→ 先往右滑把它拖进屏幕
                    edge_swipes += 1
                    if self._gswipe(dev, 0.22, 0.52, 0.72, 0.52, 600,
                                    "全新模式卡片右滑（把左缘半露卡片拖进屏）",
                                    ("adv",), img=img, its=its):
                        dev.sleep(1.2)
                        continue
                cx, cy, src, tcx = max(0.10, tit["cx"]), tit["cy"] + 0.22, "OCR:糖果擂台赛卡片", tit["cx"]
            else:
                if sw % 2 == 0:
                    sx1, sx2 = 0.78, 0.22
                else:
                    sx1, sx2 = 0.22, 0.78
                if not self._gswipe(dev, sx1, 0.52, sx2, 0.52, 600,
                                    "全新模式卡片左右滑动", ("adv",), img=img, its=its):
                    return False
                dev.sleep(1.4)
                continue
            # 赛季剩余时间（卡片上的倒计时）；到期/已结束 → 今日不再执行
            cl = self._card_season_left(its, tcx)
            if cl is not None:
                if cl <= 0:
                    log("糖果擂台赛卡片剩余时间已到（活动结束）→ 今日不再执行")
                    self.completed_today = True
                    return "season_end"
                if not self._season_logged:
                    self._season_logged = True
                    log("糖果擂台赛剩余时间约 %d天%d小时" % (cl // 86400, (cl % 86400) // 3600))
            cx = min(0.95, max(0.05, cx))
            cy = min(0.90, max(0.15, cy))
            log("全新模式 → 点「糖果擂台赛」卡片 @(%.3f,%.3f)（%s）" % (cx, cy, src))
            if not self._gtap(dev, cx, cy, src, "「糖果擂台赛」卡片", ("adv",), img=img, its=its):
                return False
            dev.sleep(2.8)
            for _ in range(8):
                im2 = dev.cap()
                if im2 is not None:
                    if nav.dismiss_net_dialog(dev, im2, log):
                        dev.sleep(0.8)
                        continue
                    its2 = self._ocr(im2)
                    st2 = self._classify(im2, its2)
                    if st2 in ("ca_main", "ca_list", "ca_result", "buyout"):
                        return "ok"
                dev.sleep(0.8)
            log("点了糖果擂台赛卡片 → 等待活动界面超时")
            return False

        log("全新模式里左右滑动都没有识别到「糖果擂台赛」卡片"
            "（可能识别失败/被遮挡，或活动已下线）→ 本轮不标记完成，稍后重试")
        return "not_found"

    def _to_arena(self, dev, log, max_step=14):
        """从任意界面安全地走到糖果擂台赛（主界面或对手列表）。

        成功返回 (img, its, state)；失败返回 (None, None, None)（到期/下线则 completed_today=True）。
        """
        self._season_logged = False
        unknown_n = 0
        for _ in range(max_step + 10):
            img = dev.cap()
            if img is None:
                dev.sleep(0.8)
                continue
            its = self._ocr(img)
            st = self._classify(img, its)
            if st == "confirm":
                if nav.dismiss_confirm_modal(dev, img, log):
                    dev.sleep(0.8)
                continue
            if st in ("ca_main", "ca_list"):
                return img, its, st
            if st == "adv":
                r = self._tap_card(dev, log)
                if r != "ok":
                    return None, None, None
                dev.sleep(0.8)
                continue
            if st == "main":
                if not self._tap_adv(dev, img, its):
                    log("主界面没有可点的「冒险」入口 → 停手")
                    return None, None, None
                dev.sleep(2.4)
                continue
            if st == "ca_team":
                log("当前停在编队页（未开战）→ 返回键退回")
                dev.back()
                dev.sleep(1.3)
                continue
            if st == "ca_result":
                log("当前停在结算页 → 先处理结算（点「离开」）")
                r = self._wait_result(dev, log, 90)
                if r == "left":
                    continue
                if r == "no_ticket":
                    return None, None, None
                log("结算页未能离开（%s）→ 停手" % r)
                return None, None, None
            if st == "notice":
                log("出现「对手信息更新/正在被攻击」提示 → 点「确认」")
                if not self._confirm_notice(dev, log, img, its):
                    return None, None, None
                dev.sleep(1.0)
                continue
            if st == "upgr":
                log("出现升阶/达成浮层 → 点「点击完成」")
                self._tap_done(dev, log, img, its)
                dev.sleep(0.5)
                continue
            if st == "unknown":
                unknown_n += 1
                if unknown_n <= 6:
                    if unknown_n == 1:
                        log("当前画面像是过渡帧/未识别 → 等 1 秒再看（不点击）")
                    dev.sleep(1.0)
                    continue
                unknown_n = 0
                log("连续多帧未识别当前界面 → 交由通用返回回主界面（不点固定坐标）")
                if not nav.back_to_main(dev):
                    log("回不到主界面 → 停手")
                    return None, None, None
                dev.sleep(0.8)
                continue
            unknown_n = 0
            log("当前停在「%s」界面（流程中）→ 不盲点，停手" % STATE_CN.get(st, st))
            dev.save_fail_shot("candy_arena_stop_" + st)
            return None, None, None
        return None, None, None

    # ---------------- 各步骤动作 ----------------
    def _tap_challenge(self, dev, log):
        """糖果擂台赛主界面 → 点右下角「挑战」。"""
        for _ in range(4):
            img = dev.cap()
            if img is None:
                return False
            its = self._ocr(img)
            if self._classify(img, its) != "ca_main":
                log("不在糖果擂台赛主界面 → 不点「挑战」")
                return False
            p = V.find_tpl_pos(img, TPL["challenge"], BOX["challenge"], 0.85)
            if p["score"] >= 0.85:
                x, y, src = p["cx"], p["cy"], "模板:挑战"
            else:
                h = self._has(its, ["挑战"], BOX["challenge"])
                if not h:
                    dev.sleep(0.8)
                    continue
                x, y, src = h["cx"], h["cy"], "OCR:挑战"
            if not self._gtap(dev, x, y, src, "糖果擂台赛主界面「挑战」",
                              ("ca_main",), img=img, its=its):
                return False
            log("糖果擂台赛主界面 → 点「挑战」@(%.3f,%.3f)" % (x, y))
            dev.sleep(2.2)
            return True
        return False

    def _dismiss_buyout(self, dev, img, its, log):
        """次数/票用完提示：只按返回键关闭，绝不点「购买」/「确认」（防止误消费）。"""
        log("提示今日次数/票已用完 → 按返回键关闭（不点购买、不点确认）")
        try:
            dev.back()
        except Exception:
            pass
        dev.sleep(1.0)

    def _confirm_warn(self, dev, img, its, allow=("warn",)):
        """确认弹窗处理（同星星塔的配料弹窗逻辑）；疑似购买/消费弹窗一律不点。"""
        log = dev.log
        s = self._txt(its)
        if "今日不再" not in s and any(w in s for w in ("购买", "花费", "消耗", "钻石", "宝石", "糖果币")):
            self._safety_stop(dev, "疑似购买/消费弹窗，禁止点确认")
            return
        no_more = confirm = None
        for it in its or []:
            t = it["text"]
            if "今日不再" in t:
                no_more = it
            if t.strip() in ("确认", "确定") and 0.46 < it["cy"] < 0.93:
                confirm = it
        if no_more:
            bx = min(0.95, no_more["cx"] + 0.068)
            by = min(0.95, no_more["cy"] + 0.017)
            log("确认弹窗 → 勾「今日不再显示」@(%.3f,%.3f)" % (bx, by))
            if not self._gtap(dev, bx, by, "图色:今日不再显示勾选框", "「今日不再显示」勾选框",
                              allow, img=img, its=its):
                return
            dev.sleep(0.4)
            vim = dev.cap()
            gp = V.green_pixels(vim, bx, by, 0.018, 0.022) if vim is not None else 0
            if gp < 12:
                vit = self._ocr(vim) if vim is not None else []
                if not self._gtap(dev, bx, by, "图色:今日不再显示勾选框", "补勾「今日不再显示」",
                                  allow, img=vim, its=vit):
                    return
                dev.sleep(0.4)
            else:
                log("「今日不再显示」已勾上（绿点 %d）" % gp)
        if confirm:
            log("确认弹窗 → 点「%s」" % confirm["text"])
            self._gtap(dev, confirm["cx"], confirm["cy"], "OCR:确认",
                       "确认弹窗「%s」" % confirm["text"], allow, img=img, its=its)
        else:
            p = V.find_tpl_pos(img, "btn_green_confirm.png", [0.42, 0.66, 0.78, 0.88], 0.78)
            if p["score"] >= 0.78:
                self._gtap(dev, p["cx"], p["cy"], "模板:确认", "确认弹窗确认按钮",
                           allow, img=img, its=its)
            else:
                log("确认弹窗按钮 OCR 与模板均未读出 → 不盲点")
        dev.sleep(1.2)

    def _tap_top_fight(self, dev, log):
        """对手列表 → 只点**最上面一行**的绿色「战斗」按钮。

        成功返回点击信息 dict（cx/cy/score/n/rank），失败返回 None。
        """
        for _ in range(4):
            p = self._probe_list(dev)
            if p is None:
                dev.sleep(0.8)
                continue
            img, its, hits = p
            top = hits[0]  # 已按 cy 升序 → 最上面（排名最高），绝不点下面排名低的
            rank = ""
            for it in its:
                t = it["text"].strip()
                if "第" in t and "名" in t and it["cy"] < top["cy"] and top["cy"] - it["cy"] < 0.16:
                    rank = t
            log("对手列表 → 点最上方「战斗」@(%.3f,%.3f)（%s；共 %d 个战斗按钮，取最上面第 1 个）"
                % (top["cx"], top["cy"], rank or "最上面一行", len(hits)))
            if not self._gtap(dev, top["cx"], top["cy"], "模板:最上方战斗",
                              "对手列表最上方「战斗」", ("ca_list",), img=img, its=its):
                return None
            return {"cx": top["cx"], "cy": top["cy"], "score": top["score"],
                    "n": len(hits), "rank": rank}
        return None

    def _probe_list(self, dev):
        """cap + OCR + 分类，确认在对手列表后返回 (img, its, 战斗按钮列表[按 cy 升序])。"""
        img = dev.cap()
        if img is None:
            return None
        its = self._ocr(img)
        st = self._classify(img, its)
        if st != "ca_list":
            dev.log("不在对手列表（当前=%s）→ 不点「战斗」" % STATE_CN.get(st, st))
            return None
        hits = self._fight_buttons(img)
        if not hits:
            return None
        return img, its, hits

    def _confirm_notice(self, dev, log, img=None, its=None):
        """「对手信息更新且正在被攻击…」提示弹窗 → 点「确认」（用户 2026-12-17：点确认后继续点战斗）。"""
        if img is None:
            img = dev.cap()
        if img is None:
            return False
        if its is None:
            its = self._ocr(img)
        h = self._find_notice_confirm(its)
        if not h:
            log("提示弹窗没有识别到「确认」按钮 → 不盲点")
            return False
        msg = ""
        for it in its:
            if "对手" in it["text"] or "攻击" in it["text"] or "挑战" in it["text"]:
                msg = it["text"]
                break
        log("提示弹窗（%s）→ 点「确认」@(%.3f,%.3f)" % (msg or "对手信息更新/正在被攻击",
                                                     h["cx"], h["cy"]))
        if not self._gtap(dev, h["cx"], h["cy"], "OCR:确认", "提示弹窗「确认」",
                          ("notice",), img=img, its=its):
            return False
        dev.sleep(1.2)
        return True

    def _tap_done(self, dev, log, img=None, its=None):
        """升阶/达成动画浮层 → 点下方「点击完成」（实机 (0.501,0.919)）。"""
        if img is None:
            img = dev.cap()
        if img is None:
            return False
        if its is None:
            its = self._ocr(img)
        h = self._overlay_done(its)
        if not h:
            log("升阶浮层没有识别到「点击完成」→ 不盲点")
            return False
        log("升阶/达成浮层 → 点「%s」@(%.3f,%.3f)" % (h["text"], h["cx"], h["cy"]))
        if not self._gtap(dev, h["cx"], h["cy"], "OCR:" + h["text"],
                          "升阶浮层「%s」" % h["text"], ("upgr",), img=img, its=its):
            return False
        dev.sleep(1.4)
        return True

    def _wait_after_fight(self, dev, log):
        """点了最上方「战斗」后等编队页。

        返回 team / no_ticket / notice（弹出对手信息更新提示，交由上层点确认后再点战斗）/ fail。
        """
        for i in range(18):
            dev.sleep(0.7)
            img = dev.cap()
            if img is None:
                continue
            its = self._ocr(img)
            st = self._classify(img, its)
            if st == "ca_team":
                return "team"
            if st == "notice":
                return "notice"
            if st == "upgr":
                log("出现升阶/达成浮层 → 点「点击完成」")
                self._tap_done(dev, log, img, its)
                dev.sleep(0.6)
                continue
            if st == "buyout":
                self._dismiss_buyout(dev, img, its, log)
                return "no_ticket"
            if st == "warn":
                log("出现确认弹窗 → 按提示确认")
                self._confirm_warn(dev, img, its, ("warn",))
                dev.sleep(0.8)
                continue
            if st == "unknown":
                if nav.is_modal(img) and nav.net_dialog_open(img):
                    if nav.dismiss_net_dialog(dev, img, log):
                        dev.sleep(0.8)
                continue
            if st == "ca_list" and i < 6:
                continue   # 点了还在列表：多半是过场/没点上，再等等看
            if st in ("ca_list", "ca_main", "ca_result"):
                log("点了「战斗」后停在「%s」→ 停手" % STATE_CN.get(st, st))
                return "fail"
        log("点了「战斗」后编队页未出现 → 停手")
        dev.save_fail_shot("candy_arena_team_missing")
        return "fail"

    def _fight_top(self, dev, log):
        """对手列表点最上方「战斗」并等编队页出现。

        弹出「对手信息更新且正在被攻击…」→ 点「确认」→ 继续点最上方「战斗」
        （连续多次弹同一提示就停手）。返回 "team" / "no_ticket" / "fail"。
        """
        notices = 0
        for _ in range(4):
            img = dev.cap()
            if img is None:
                dev.sleep(0.8)
                continue
            its = self._ocr(img)
            st = self._classify(img, its)
            if st == "notice":
                notices += 1
                if notices > 3:
                    log("连续 %d 次出现「对手信息更新/正在被攻击」提示 → 停手" % notices)
                    dev.save_fail_shot("candy_arena_notice_loop")
                    return "fail"
                if not self._confirm_notice(dev, log, img, its):
                    return "fail"
                dev.sleep(1.0)
                continue
            if st == "buyout":
                self._dismiss_buyout(dev, img, its, log)
                return "no_ticket"
            if st == "warn":
                log("出现确认弹窗 → 按提示确认")
                self._confirm_warn(dev, img, its, ("warn",))
                dev.sleep(0.8)
                continue
            if st != "ca_list":
                log("不在对手列表（当前=%s）→ 不点「战斗」" % STATE_CN.get(st, st))
                return "fail"
            r = self._tap_top_fight(dev, log)
            if r is None:
                dev.sleep(0.8)
                continue
            w = self._wait_after_fight(dev, log)
            if w == "team":
                return "team"
            if w == "no_ticket":
                return "no_ticket"
            if w == "notice":
                notices += 1
                if notices > 3:
                    log("连续 %d 次出现「对手信息更新/正在被攻击」提示 → 停手" % notices)
                    dev.save_fail_shot("candy_arena_notice_loop")
                    return "fail"
                log("点「战斗」后弹出「对手信息更新/正在被攻击」提示 → 点确认，然后继续点最上方「战斗」")
                if not self._confirm_notice(dev, log):
                    return "fail"
                dev.sleep(1.0)
                continue
            return "fail"
        return "fail"

    def _start_battle(self, dev, log):
        """编队页点「开始战斗」并处理确认弹窗。返回 started / no_ticket / fail。"""
        started = False
        for _ in range(5):
            img = dev.cap()
            if img is None:
                dev.sleep(0.8)
                continue
            its = self._ocr(img)
            st = self._classify(img, its)
            if st == "warn":
                log("出现确认弹窗 → 按提示确认")
                self._confirm_warn(dev, img, its, ("warn",))
                continue
            if st == "buyout":
                self._dismiss_buyout(dev, img, its, log)
                return "no_ticket"
            if st == "unknown":
                dev.sleep(0.9)
                continue
            if st != "ca_team":
                log("编队页已不在（当前=%s）→ 不开战" % STATE_CN.get(st, st))
                return "fail"
            p = V.find_tpl_pos(img, TPL["start"], BOX["start"], 0.85)
            if p["score"] >= 0.85:
                log("编队页 → 点「开始战斗」@(%.3f,%.3f)（%.2f）" % (p["cx"], p["cy"], p["score"]))
                if not self._gtap(dev, p["cx"], p["cy"], "模板:开始战斗", "编队页「开始战斗」",
                                  ("ca_team",), img=img, its=its):
                    return "fail"
                started = True
                break
            h = self._has(its, ["开始战斗"], BOX["start"])
            if h:
                log("编队页 → 点「开始战斗」@(%.3f,%.3f)" % (h["cx"], h["cy"]))
                if not self._gtap(dev, h["cx"], h["cy"], "OCR:开始战斗", "编队页「开始战斗」",
                                  ("ca_team",), img=img, its=its):
                    return "fail"
                started = True
                break
            dev.sleep(0.9)
        if not started:
            dev.save_fail_shot("candy_arena_start_missing")
            return "fail"
        deadline = time.time() + 25
        while time.time() < deadline:
            dev.sleep(1.4)
            img = dev.cap()
            if img is None:
                continue
            its = self._ocr(img)
            st = self._classify(img, its)
            if st == "warn":
                log("出现确认弹窗 → 按提示确认")
                self._confirm_warn(dev, img, its, ("warn",))
                continue
            if st == "buyout":
                self._dismiss_buyout(dev, img, its, log)
                return "no_ticket"
            if st == "upgr":
                log("出现升阶/达成浮层 → 点「点击完成」")
                self._tap_done(dev, log, img, its)
                continue
            if st in ("battle", "ca_result", "ca_list", "ca_main"):
                return "started"
            if st != "ca_team":
                return "started"
        img = dev.cap()
        if img is not None and self._on_ca_team(img, self._ocr(img)):
            log("点了开始战斗 25 秒仍停在编队页")
            dev.save_fail_shot("candy_arena_start_stuck")
            return "fail"
        return "started"

    def _wait_result(self, dev, log, sec=300):
        """等结算页并点「离开」：返回 left / no_ticket / team / stuck / unknown / timeout。

        只认明确界面；认不出 → 不点击（长时间认不出才停手）。
        结算页按钮未露出（截图 E 帧）→ 在中央空白处点一下露出按钮，绝不碰
        「前往王国」「离开」位置和右上角货币栏。
        """
        deadline = time.time() + sec
        nav.reset_cont_stick()
        unknown = 0
        noleave = 0
        reveal = 0
        while time.time() < deadline:
            dev.sleep(1.5)
            img = dev.cap()
            if img is None:
                continue
            its = self._ocr(img)
            st = self._classify(img, its)
            if st == "battle":
                unknown = 0
                noleave = 0
                continue
            if st == "warn":
                unknown = 0
                log("出现确认弹窗 → 按提示确认")
                self._confirm_warn(dev, img, its, ("warn",))
                continue
            if st == "buyout":
                self._dismiss_buyout(dev, img, its, log)
                return "no_ticket"
            if st == "notice":
                unknown = 0
                if not self._confirm_notice(dev, log, img, its):
                    return "stuck"
                continue
            if st == "upgr":
                unknown = 0
                if not self._tap_done(dev, log, img, its):
                    return "stuck"
                continue
            if st == "ca_result":
                unknown = 0
                leave = self._find_leave(its)
                if leave:
                    noleave = 0
                    log("结算页 → 点「离开」@(%.3f,%.3f)" % (leave["cx"], leave["cy"]))
                    if not self._gtap(dev, leave["cx"], leave["cy"], "OCR:离开", "结算页「离开」",
                                      ("ca_result",), img=img, its=its):
                        return "stuck"
                    dev.sleep(1.8)
                    return "left"
                noleave += 1
                if noleave <= 2:
                    continue   # 按钮淡入中，先等
                if noleave <= 5 and reveal < 3:
                    reveal += 1
                    log("结算页暂无「离开」按钮 → 点画面中央空白处露出按钮（第 %d 次）" % reveal)
                    if not self._gtap(dev, RESULT_BLANK[0], RESULT_BLANK[1], "图色:结算空白处",
                                      "结算页空白处（露出按钮）", ("ca_result",), img=img, its=its):
                        return "stuck"
                    dev.sleep(1.2)
                    continue
                log("结算页多次尝试仍未出现「离开」按钮 → 停手（不盲点）")
                dev.save_fail_shot("candy_arena_no_leave")
                return "stuck"
            if st in ("ca_list", "ca_main", "main", "adv"):
                log("结算流程后已回到「%s」（不再点击）" % STATE_CN.get(st, st))
                return "left"
            if st == "ca_team":
                log("等待结算时回到了编队页 → 视为开战未成功")
                return "team"
            if st == "unknown":
                if nav.is_modal(img) and nav.net_dialog_open(img):
                    if nav.dismiss_net_dialog(dev, img, log):
                        dev.sleep(1.0)
                    continue
                if nav.dismiss_exit_dialog(dev, img):
                    continue
                unknown += 1
                if unknown == 1:
                    log("当前界面未识别 → 不点击，先观察")
                if unknown >= 90:
                    log("连续 90 次未识别到战斗/结算界面 → 停手（不盲点）")
                    dev.save_fail_shot("candy_arena_result_unknown")
                    return "unknown"
                continue
            unknown += 1
            if unknown >= 90:
                log("连续 90 次未识别到结算页 → 停手（不盲点）")
                dev.save_fail_shot("candy_arena_result_unknown")
                return "unknown"
        return "timeout"

    # ---------------- 主流程 ----------------
    def run(self, dev):
        log = dev.log
        if not FEAT.on("candy_arena", "fight"):
            log("糖果擂台赛：挑战清票未勾选 → 跳过")
            return True
        self.completed_today = None
        img, its, st = self._to_arena(dev, log)
        if img is None:
            if self.completed_today is True:
                return True
            log("没有到达糖果擂台赛界面 → 本轮停手")
            return False

        tk = self._read_tickets(img)
        log("糖果擂台赛当前票：%s（界面=%s）" % (str(tk) if tk >= 0 else "未读出", STATE_CN.get(st, st)))
        if tk == 0:
            log("糖果擂台赛今日票已清空 → 今日完成")
            self.completed_today = True
            nav.back_to_main(dev)
            return True

        done = 0
        max_rounds = 30
        for rnd in range(max_rounds):
            # ★ 2026-12-24：每场之间是安全断点——优先时段活动（蛋糕犬）开放就先让路
            dev.yield_point()
            img, its, st = self._to_arena(dev, log)
            if img is None:
                if self.completed_today is True:
                    return True
                if done > 0:
                    log("第 %d 轮后没能回到糖果擂台赛界面 → 结束（已打 %d 场）" % (rnd + 1, done))
                    return True
                log("第 %d 轮开始时没有到达糖果擂台赛界面 → 停手" % (rnd + 1))
                return False
            if self._season_gate(its, log):
                break
            tk = self._read_tickets(img)
            if tk == 0:
                log("糖果擂台赛票已清空（共打 %d 场）→ 今日完成" % done)
                self.completed_today = True
                break

            if st == "ca_main":
                if not self._tap_challenge(dev, log):
                    log("糖果擂台赛主界面没有可点的「挑战」→ 停手")
                    dev.save_fail_shot("candy_arena_challenge")
                    return False
                dev.sleep(0.6)
                limg = lits = None
                for _ in range(16):
                    im2 = dev.cap()
                    if im2 is None:
                        dev.sleep(0.7)
                        continue
                    i2 = self._ocr(im2)
                    s2 = self._classify(im2, i2)
                    if s2 == "ca_list":
                        limg, lits = im2, i2
                        break
                    if s2 == "buyout":
                        self._dismiss_buyout(dev, im2, i2, log)
                        log("提示今日次数已用完 → 今日完成")
                        self.completed_today = True
                        break
                    if s2 == "warn":
                        self._confirm_warn(dev, im2, i2, ("warn",))
                        dev.sleep(0.8)
                        continue
                    if s2 == "confirm" and nav.dismiss_confirm_modal(dev, im2, log):
                        dev.sleep(0.8)
                        continue
                    if s2 == "unknown" and nav.is_modal(im2) and nav.net_dialog_open(im2):
                        if nav.dismiss_net_dialog(dev, im2, log):
                            dev.sleep(0.8)
                    dev.sleep(0.7)
                if self.completed_today is True:
                    break
                if limg is None:
                    log("点了「挑战」后没有进入对手列表 → 停手")
                    dev.save_fail_shot("candy_arena_list_missing")
                    return False
                img, its, st = limg, lits, "ca_list"

            if st != "ca_list":
                log("当前是「%s」不是对手列表 → 不点「战斗」，停手" % STATE_CN.get(st, st))
                return False
            tk = self._read_tickets(img)
            if tk == 0:
                log("糖果擂台赛票已清空（共打 %d 场）→ 今日完成" % done)
                self.completed_today = True
                break

            res = self._fight_top(dev, log)
            if res == "no_ticket":
                log("提示今日次数已用完 → 今日完成")
                self.completed_today = True
                break
            if res != "team":
                log("点最上方「战斗」后未进入编队页（%s）→ 停手（不标记完成）" % res)
                return False

            res = self._start_battle(dev, log)
            if res == "no_ticket":
                log("提示今日次数已用完 → 今日完成")
                self.completed_today = True
                break
            if res != "started":
                log("糖果擂台赛开战未成功（%s）→ 停手（不标记完成，稍后重试）" % res)
                return False

            res = self._wait_result(dev, log, 300)
            if res == "no_ticket":
                log("提示今日次数已用完 → 今日完成")
                self.completed_today = True
                break
            if res != "left":
                log("糖果擂台赛等结算未完成（%s）→ 停手（不标记完成，稍后重试）" % res)
                return False
            done += 1
            log("第 %d 场打完 → 已点「离开」" % done)
            dev.sleep(1.6)
        else:
            log("已达到最大轮数 %d → 结束本轮" % max_rounds)

        log("糖果擂台赛本轮结束：共打 %d 场" % done)
        nav.back_to_main(dev)
        return True
