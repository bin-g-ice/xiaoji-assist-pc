# -*- coding: utf-8 -*-
"""实证战场（赛季常驻活动，每日清次数一次；用户 2026-12-19 需求）：

主界面 →「冒险」→ 底部「赛季」→「实证战场」卡片
→ 实证战场关卡列表（可上下滑动查找）→ 选定关卡点「进入」
→ 关卡详情页（第 N 阶）→ 点「准备战斗」
→ 队伍准备页 → 点「战斗开始」旁的黄色双箭头「快转」按钮
→ 「使用时间快转发条」弹窗 → 点「最多」→ 点绿色「快转」
→ 等「时间快转完成」结算层 → 点「点击完成」
→ 回关卡详情页读「可战斗次数 x/7」：>0 继续；=0 今日完成
→ 次数用完点「准备战斗」会弹「已用完所有战斗次数」通知：**绝不点补充**，
  按返回键关掉，今日不再做，明天再来。

★ 玩家可配置刷哪个关卡（5 个关卡），默认第 1 个：
  风箭手饼干的「富含生命力的甜点天堂」（settings: yanshi_level，0 起始下标）
★ 安全闸：所有点击都先识别当前界面，只点白名单里认识的按钮；
  认不出界面 → 记日志/存失败图/停手，不盲点固定坐标。
  右上角货币栏、弹窗里的「补充」一律不点。
"""
import re
import time

from .base import Task
from ..core import features as FEAT, nav, ocr, settings, vision as V

LEVELS = [
    {"owner": "风箭手饼干", "name": "富含生命力的甜点天堂"},
    {"owner": "月光魔法师饼干", "name": "永远的魔法师之城"},
    {"owner": "冰霜女王饼干", "name": "自然法则的冷酷雪原"},
    {"owner": "黑珍珠饼干", "name": "干渴的黑色大海"},
    {"owner": "海妖精饼干", "name": "对抗命运的冰冷大海"},
]

TPL = {
    "card": "yz_card.png",          # 赛季页「实证战场」卡片标题
    "enter": "yz_enter.png",        # 列表页绿色「进入」按钮
    "prep": "yz_prep_btn.png",      # 关卡详情页绿色「准备战斗」按钮
    "fast": "yz_fast_btn.png",      # 准备页黄色双箭头「快转」按钮
    "max": "yz_max.png",            # 快转弹窗「最多」按钮
    "fast_ok": "yz_fast_ok.png",    # 快转弹窗绿色「快转」确认按钮
    "done": "yz_done.png",          # 结算层「点击完成」按钮
}
BOX = {
    "card": [0.0, 0.12, 1.0, 0.86],
    "enter": [0.70, 0.14, 1.0, 1.0],
    "prep": [0.72, 0.84, 1.0, 1.0],
    "fast": [0.60, 0.80, 1.0, 1.0],
    "max": [0.50, 0.54, 0.78, 0.74],
    "fast_ok": [0.30, 0.66, 0.70, 0.88],
    "done": [0.25, 0.86, 0.75, 1.0],
}


class YanshiTask(Task):
    key = "yanshi"
    label = "实证战场"
    daily = True

    def __init__(self):
        self.completed_today = None

    # ---------------- 基础 helpers ----------------
    @staticmethod
    def _ocr(img, box=None):
        try:
            return ocr.read_text(img, box)
        except Exception:
            return []

    @staticmethod
    def _has(its, words, box=None):
        for it in its or []:
            if box is not None and not (box[0] <= it["cx"] <= box[2]
                                        and box[1] <= it["cy"] <= box[3]):
                continue
            for w in words:
                if w in it["text"]:
                    return it
        return None

    @staticmethod
    def _norm(t):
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
        hdr = any("冒险" in it["text"] and it["cy"] < 0.12 and it["cx"] < 0.22
                  for it in (its or []))
        return n >= 2 or (hdr and n >= 1)

    def _on_season_page(self, its):
        """冒险 → 赛季 页：卡片区有 公会讨伐战 / 守护之战 / 今日悬赏令 等。"""
        return bool(self._has(its, ["公会讨伐战", "守护之战", "今日悬赏令"],
                              [0.0, 0.12, 1.0, 0.86]))

    def _on_list(self, img, its=None):
        """实证战场关卡列表：顶部居中标题「实证战场」+ 副标题/可战斗次数。"""
        its = its if its is not None else self._ocr(img)
        title = self._has(its, ["实证战场"], [0.30, 0.04, 0.70, 0.17])
        if not title:
            return False
        return bool(self._has(its, ["赋予饼干", "生命原石", "可战斗次数", "进入"]))

    def _on_stage(self, img, its):
        """关卡详情页：底部右侧绿色「准备战斗」+ 第 N 阶。"""
        btn = V.find_tpl_pos(img, TPL["prep"], BOX["prep"], 0.82)
        if btn["score"] < 0.82:
            btn = self._has(its, ["准备战斗"], [0.72, 0.84, 1.0, 1.0])
        if not btn:
            return False
        return bool(self._has(its, ["果酱宝石成长效果", "奖励信息", "阶"]))

    def _on_prep(self, its):
        """队伍准备页：底部右侧「战斗开始」+ 左下队伍设置/快速上阵。"""
        return bool(self._has(its, ["战斗开始"], [0.78, 0.84, 1.0, 1.0])
                    or (self._has(its, ["快速上阵"], [0.0, 0.88, 0.5, 1.0])
                        and self._has(its, ["队伍设置"], [0.0, 0.88, 0.5, 1.0])))

    def _on_fast_dialog(self, img, its):
        p = V.find_tpl_pos(img, TPL["fast_ok"], BOX["fast_ok"], 0.82)
        if p["score"] >= 0.82:
            return True
        return bool(self._has(its, ["使用时间快转发条"])
                    or (self._has(its, ["使用/持有数量"])
                        and self._has(its, ["最多"])))

    def _on_settle(self, img, its):
        p = V.find_tpl_pos(img, TPL["done"], BOX["done"], 0.82)
        if p["score"] >= 0.82:
            return True
        return bool(self._has(its, ["时间快转完成"])
                    or self._has(its, ["点击完成"], [0.30, 0.88, 0.70, 1.0]))

    def _on_no_count(self, its):
        s = "".join(it["text"] for it in (its or []))
        return ("已用完所有战斗次数" in s) or ("补充战斗次数" in s) or ("入场券" in s and "补充" in s)

    def _classify(self, img, its):
        if self._on_no_count(its):
            return "no_count"
        if self._on_fast_dialog(img, its):
            return "fast_dialog"
        if self._on_settle(img, its):
            return "settle"
        if self._on_stage(img, its):
            return "stage"
        if self._on_prep(its):
            return "prep"
        if self._on_list(img, its):
            return "list"
        if self._on_season_page(its):
            return "season"
        if self._on_adv(its):
            return "adv"
        if nav.in_main(img):
            return "main"
        return "unknown"

    # ---------------- 读数 ----------------
    def _read_counts(self, its):
        """读「x/7」可战斗次数；读不出返回 -1。"""
        for it in its or []:
            if it["cy"] < 0.84 or it["cx"] < 0.58:
                continue
            t = self._norm(it["text"])
            m = re.search(r"(\d{1,2})\s*/\s*(\d{1,2})", t)
            if m:
                try:
                    return int(m.group(1))
                except Exception:
                    pass
        return -1

    # ---------------- 各步骤动作 ----------------
    def _tap_adv(self, dev, img, its, log):
        p = V.find_tpl_pos(img, "btn_adv_new.png", [0.74, 0.82, 1.0, 1.0], 0.82)
        if p["score"] >= 0.82:
            log("主界面 → 点「冒险」@(%.3f,%.3f)" % (p["cx"], p["cy"]))
            dev.tap(p["cx"], p["cy"], "模板:冒险")
            return True
        p = V.find_tpl_pos(img, "btn_adv.png", [0.815, 0.855, 0.975, 0.975], 0.85)
        if p["score"] >= 0.85:
            log("主界面 → 点「冒险」@(%.3f,%.3f)" % (p["cx"], p["cy"]))
            dev.tap(p["cx"], p["cy"], "模板:冒险")
            return True
        h = self._has(its, ["冒险"], [0.78, 0.84, 1.0, 1.0])
        if h:
            log("主界面 → 点「冒险」@(%.3f,%.3f)" % (h["cx"], h["cy"]))
            dev.tap(h["cx"], h["cy"], "OCR:冒险")
            return True
        return False

    def _tap_season_tab(self, dev, its, log):
        tab = self._has(its, ["赛季"], [0.20, 0.88, 0.95, 1.0])
        if not tab:
            return False
        log("冒险页 → 点底部「赛季」页签 @(%.3f,%.3f)" % (tab["cx"], tab["cy"]))
        dev.tap(tab["cx"], tab["cy"], "OCR:赛季页签")
        return True

    def _tap_card(self, dev, img, its, log, swipe_state):
        """在赛季页找「实证战场」卡片并点进去。返回 "ok" / "swipe" / False。"""
        tp = V.find_tpl_pos(img, TPL["card"], BOX["card"], 0.85)
        t = None
        if tp["score"] >= 0.85:
            t = {"cx": tp["cx"], "cy": tp["cy"]}
        else:
            t = self._has(its, ["实证战场"], [0.0, 0.12, 1.0, 0.86])
        if not t:
            n = swipe_state.get("n", 0)
            if n >= 6:
                return False
            swipe_state["n"] = n + 1
            if n % 2 == 0:
                dev.swipe(0.80, 0.46, 0.24, 0.46, 550)
            else:
                dev.swipe(0.24, 0.46, 0.80, 0.46, 550)
            log("赛季页 → 左右滑动找「实证战场」卡片（第 %d 次）" % (n + 1))
            return "swipe"
        cx = min(0.95, max(0.05, t["cx"]))
        cy = min(0.60, max(0.20, t["cy"] + 0.18))
        log("赛季页 → 点「实证战场」卡片 @(%.3f,%.3f)" % (cx, cy))
        dev.tap(cx, cy, "OCR:实证战场卡片")
        return "ok"

    def _find_level_enter(self, its, name, owner):
        """在列表里找目标关卡（关卡名/饼干名）所在行最近的「进入」按钮。
        返回 (btn, partial)：btn 找到的进入按钮；partial 看到了关卡但按钮没露出
        （卡片被顶部/底部裁切），调用方据此小幅调整滑动。"""
        rows = [it for it in (its or [])
                if (name in it["text"] or owner in it["text"])
                and it["cx"] < 0.72 and 0.0 < it["cy"] < 0.92]
        if not rows:
            return None, None
        enters = [it for it in (its or []) if "进入" in it["text"]
                  and it["cx"] > 0.74 and 0.14 < it["cy"] < 0.95]
        best = None
        for r in rows:
            for e in enters:
                d = abs(e["cy"] - r["cy"])
                if d <= 0.13 and (best is None or d < best[0]):
                    best = (d, e)
        if best is not None:
            return best[1], None
        rows.sort(key=lambda r: abs(r["cy"] - 0.5))
        return None, rows[0]

    def _enter_level(self, dev, log, lv):
        """在实证战场列表里滑到目标关卡并点「进入」。返回是否点到。"""
        sw = 0
        nudges = 0
        for i in range(14):
            img = dev.cap()
            if img is None:
                dev.sleep(0.8)
                continue
            its = self._ocr(img)
            if not self._on_list(img, its):
                log("找关卡时不在实证战场列表页 → 停手")
                return False
            btn, partial = self._find_level_enter(its, lv["name"], lv["owner"])
            if btn:
                log("实证战场列表 → 点「%s」的进入 @(%.3f,%.3f)"
                    % (lv["name"], btn["cx"], btn["cy"]))
                dev.tap(btn["cx"], btn["cy"], "OCR:实证战场进入")
                return True
            if partial is not None and nudges < 3:
                if partial["cy"] < 0.34:
                    # 卡片被顶部裁切（进按钮被遮住）→ 内容下移一点
                    dev.swipe(0.48, 0.30, 0.48, 0.44, 450)
                    nudges += 1
                    log("看到「%s」但卡片太靠上 → 小幅下滑（第 %d 次）"
                        % (lv["name"], nudges))
                    dev.sleep(1.0)
                    continue
                if partial["cy"] > 0.74:
                    dev.swipe(0.48, 0.68, 0.48, 0.54, 450)
                    nudges += 1
                    log("看到「%s」但卡片太靠下 → 小幅上滑（第 %d 次）"
                        % (lv["name"], nudges))
                    dev.sleep(1.0)
                    continue
            if sw < 5:
                dev.swipe(0.48, 0.78, 0.48, 0.30, 500)
                sw += 1
                log("列表里没看到「%s」→ 向下滑动（第 %d 次）" % (lv["name"], sw))
                dev.sleep(1.2)
                continue
            log("滑到底仍没找到关卡「%s」→ 停手" % lv["name"])
            return False
        return False

    def _tap_prep(self, dev, img, its, log):
        p = V.find_tpl_pos(img, TPL["prep"], BOX["prep"], 0.82)
        if p["score"] >= 0.82:
            log("关卡详情页 → 点「准备战斗」(模板 %.2f) @(%.3f,%.3f)"
                % (p["score"], p["cx"], p["cy"]))
            dev.tap(p["cx"], p["cy"], "模板:准备战斗")
            return True
        b = self._has(its, ["准备战斗"], [0.72, 0.84, 1.0, 1.0])
        if not b:
            return False
        log("关卡详情页 → 点「准备战斗」@(%.3f,%.3f)" % (b["cx"], b["cy"]))
        dev.tap(b["cx"], b["cy"], "OCR:准备战斗")
        return True

    # ---------------- 快转一轮 ----------------
    def _do_fast_dialog(self, dev, log):
        """在快转弹窗里：读条数 → 点「最多」→ 点「快转」。返回 "ok" / "noitem" / False。"""
        img = dev.cap()
        if img is None:
            return False
        its = self._ocr(img)
        img2 = img
        # 读「使用/持有数量 1/7,134」：斜杠右侧是持有数，为 0 说明没快转发条
        held = -1
        for it in its or []:
            t = self._norm(it["text"])
            m = re.search(r"(\d+)\s*/\s*(\d[\d,]*)", t)
            if m and it["cy"] < 0.56:
                try:
                    held = int(m.group(2).replace(",", ""))
                except Exception:
                    pass
                break
        if held == 0:
            log("时间快转发条已用完（持有 0）→ 关掉弹窗，本轮不做")
            return "noitem"
        mx = V.find_tpl_pos(img, TPL["max"], BOX["max"], 0.82)
        if mx["score"] >= 0.82:
            log("快转弹窗 → 点「最多」(模板 %.2f) @(%.3f,%.3f)"
                % (mx["score"], mx["cx"], mx["cy"]))
            dev.tap(mx["cx"], mx["cy"], "模板:快转最多")
            dev.sleep(0.7)
            img2 = dev.cap()
            if img2 is not None:
                its = self._ocr(img2)
        else:
            mx = self._has(its, ["最多"], [0.52, 0.54, 0.76, 0.72])
            if mx:
                log("快转弹窗 → 点「最多」@(%.3f,%.3f)" % (mx["cx"], mx["cy"]))
                dev.tap(mx["cx"], mx["cy"], "OCR:快转最多")
                dev.sleep(0.7)
                img2 = dev.cap()
                if img2 is not None:
                    its = self._ocr(img2)
        btn = None
        if img2 is not None:
            p = V.find_tpl_pos(img2, TPL["fast_ok"], BOX["fast_ok"], 0.82)
            if p["score"] >= 0.82:
                log("快转弹窗 → 点绿色「快转」(模板 %.2f) @(%.3f,%.3f)"
                    % (p["score"], p["cx"], p["cy"]))
                dev.tap(p["cx"], p["cy"], "模板:快转确认")
                return "ok"
        for it in its or []:
            if it["text"].strip() == "快转" and it["cy"] > 0.66:
                btn = it
                break
        if not btn:
            btn = self._has(its, ["快转"], [0.30, 0.66, 0.70, 0.86])
        if not btn:
            log("快转弹窗里没认出绿色「快转」按钮")
            return False
        log("快转弹窗 → 点绿色「快转」@(%.3f,%.3f)" % (btn["cx"], btn["cy"]))
        dev.tap(btn["cx"], btn["cy"], "OCR:快转确认")
        return "ok"

    def _close_dialog_by_back(self, dev, log, why):
        log("%s → 按返回键关闭弹窗（不点补充/不点购买）" % why)
        dev.back()
        dev.sleep(1.2)

    # ---------------- 主流程 ----------------
    def run(self, dev):
        log = dev.log
        if not FEAT.on("yanshi", "fight"):
            log("实证战场：快转战斗未勾选 → 跳过")
            self.completed_today = True
            return True
        self.completed_today = None
        pick = int(settings.get("yanshi_level", 0) or 0)
        pick = max(0, min(len(LEVELS) - 1, pick))
        lv = LEVELS[pick]
        log("实证战场本次目标：%s · %s" % (lv["owner"], lv["name"]))

        # 若上一轮停在活动内弹窗（次数不足通知 / 快转弹窗 / 结算层）先按状态收尾
        img = dev.cap()
        if img is not None:
            its = self._ocr(img)
            st = self._classify(img, its)
            if st == "no_count":
                self._close_dialog_by_back(dev, log, "停在「已用完所有战斗次数」通知")
                log("可战斗次数已用完 → 今天已完成，明天再来")
                self.completed_today = True
                nav.back_to_main(dev)
                return True
            if st == "fast_dialog":
                self._close_dialog_by_back(dev, log, "停在快转弹窗")
            if st == "settle":
                b = self._has(its, ["点击完成"])
                if b:
                    dev.tap(b["cx"], b["cy"], "OCR:点击完成")
                    dev.sleep(1.8)

        # 1) 走到实证战场（主界面/冒险/赛季页/列表/关卡页都能接上）
        state = None
        swipe_state = {}
        unknown = 0
        for step in range(20):
            img = dev.cap()
            if img is None:
                dev.sleep(0.8)
                continue
            its = self._ocr(img)
            st = self._classify(img, its)
            if st != "unknown":
                unknown = 0
            if st == "list":
                state = "list"
                break
            if st in ("stage", "prep"):
                state = st
                break
            if st == "no_count":
                self._close_dialog_by_back(dev, log, "出现「已用完所有战斗次数」通知")
                log("可战斗次数已用完 → 今天已完成，明天再来")
                self.completed_today = True
                nav.back_to_main(dev)
                return True
            if st == "settle":
                b = self._has(its, ["点击完成"])
                if b:
                    dev.tap(b["cx"], b["cy"], "OCR:点击完成")
                    dev.sleep(1.6)
                continue
            if st == "fast_dialog":
                self._close_dialog_by_back(dev, log, "出现未处理的快转弹窗")
                continue
            if st == "main":
                if not self._tap_adv(dev, img, its, log):
                    log("主界面没有可点的「冒险」入口 → 停手")
                    return False
                dev.sleep(2.4)
                continue
            if st == "adv":
                if not self._tap_season_tab(dev, its, log):
                    log("冒险页没认出底部「赛季」页签 → 停手")
                    return False
                dev.sleep(2.2)
                continue
            if st == "season":
                r = self._tap_card(dev, img, its, log, swipe_state)
                if r == "swipe":
                    dev.sleep(1.4)
                    continue
                if not r:
                    log("赛季页找不到「实证战场」卡片（活动下线？）→ 停手")
                    dev.save_fail_shot("yanshi_card")
                    return False
                dev.sleep(2.6)
                continue
            # unknown
            if nav.dismiss_net_dialog(dev, img, log):
                dev.sleep(0.8)
                continue
            unknown += 1
            if unknown <= 5:
                if unknown == 1:
                    log("当前画面未识别（过渡帧？）→ 等 1 秒再看（不点击）")
                dev.sleep(1.0)
                continue
            unknown = 0
            log("连续多帧未识别界面 → 交给通用返回回主界面（不盲点）")
            if not nav.back_to_main(dev):
                log("回不到主界面 → 停手")
                return False
            dev.sleep(0.8)

        if state is None:
            log("没走到实证战场界面 → 本轮停手")
            dev.save_fail_shot("yanshi_nav")
            return False

        # 2) 若在列表页：读次数、选关卡进入
        if state == "list":
            img = dev.cap()
            its = self._ocr(img) if img is not None else []
            cnt = self._read_counts(its)
            log("实证战场列表可战斗次数：%s" % (str(cnt) if cnt >= 0 else "未读出"))
            if cnt == 0:
                log("可战斗次数为 0 → 今天已完成，明天再来")
                self.completed_today = True
                nav.back_to_main(dev)
                return True
            if not self._enter_level(dev, log, lv):
                dev.save_fail_shot("yanshi_level")
                nav.back_to_main(dev)
                return False
            dev.sleep(2.4)
            # 确认进入关卡详情页
            ok = False
            for _ in range(8):
                im2 = dev.cap()
                if im2 is None:
                    dev.sleep(0.8)
                    continue
                i2 = self._ocr(im2)
                if self._on_no_count(i2):
                    self._close_dialog_by_back(dev, log, "出现「已用完所有战斗次数」通知")
                    self.completed_today = True
                    nav.back_to_main(dev)
                    return True
                if self._on_stage(im2, i2) or self._on_prep(i2):
                    ok = True
                    break
                dev.sleep(0.8)
            if not ok:
                log("点进入后没到关卡详情页 → 停手")
                dev.save_fail_shot("yanshi_stage_missing")
                nav.back_to_main(dev)
                return False

        # 3) 循环：准备战斗 → 快转 → 结算 → 点击完成 → 读次数
        rounds = 0
        while rounds < 12:
            img = dev.cap()
            if img is None:
                dev.sleep(0.8)
                continue
            its = self._ocr(img)
            st = self._classify(img, its)

            if st == "no_count":
                self._close_dialog_by_back(dev, log, "出现「已用完所有战斗次数」通知")
                log("可战斗次数已用完（共快转 %d 次）→ 今日完成，明天再来" % rounds)
                self.completed_today = True
                break

            if st == "fast_dialog":
                log("出现快转弹窗（未处理）→ 先按返回关闭")
                self._close_dialog_by_back(dev, log, "快转弹窗")
                continue

            if st == "settle":
                p = V.find_tpl_pos(img, TPL["done"], BOX["done"], 0.82)
                if p["score"] >= 0.82:
                    log("「时间快转完成」结算层 → 点「点击完成」(模板 %.2f) @(%.3f,%.3f)"
                        % (p["score"], p["cx"], p["cy"]))
                    dev.tap(p["cx"], p["cy"], "模板:点击完成")
                    rounds += 1
                    dev.sleep(1.8)
                    continue
                b = self._has(its, ["点击完成"], [0.25, 0.86, 0.75, 1.0])
                if not b:
                    b = self._has(its, ["点击完成"])
                if b:
                    log("「时间快转完成」结算层 → 点「点击完成」@(%.3f,%.3f)" % (b["cx"], b["cy"]))
                    dev.tap(b["cx"], b["cy"], "OCR:点击完成")
                    rounds += 1
                    dev.sleep(1.8)
                else:
                    log("结算层没认出「点击完成」→ 等 1 秒再看")
                    dev.sleep(1.2)
                continue

            if st == "prep":
                p = V.find_tpl_pos(img, TPL["fast"], BOX["fast"], 0.80)
                if p["score"] < 0.80:
                    log("准备页没认出黄色「快转」按钮（最高分 %.2f）→ 停手" % p["score"])
                    dev.save_fail_shot("yanshi_fast_btn")
                    nav.back_to_main(dev)
                    return False
                log("队伍准备页 → 点「快转」按钮 @(%.3f,%.3f)" % (p["cx"], p["cy"]))
                dev.tap(p["cx"], p["cy"], "模板:快转按钮")
                dev.sleep(1.6)
                r = self._do_fast_dialog(dev, log)
                if r == "noitem":
                    self._close_dialog_by_back(dev, log, "快转弹窗（快转发条不足）")
                    nav.back_to_main(dev)
                    return False
                if r != "ok":
                    log("快转弹窗操作失败 → 停手（不标记完成，稍后重试）")
                    dev.save_fail_shot("yanshi_fast_dialog")
                    nav.back_to_main(dev)
                    return False
                # 等结算层出现
                got = False
                for _ in range(12):
                    dev.sleep(1.0)
                    im2 = dev.cap()
                    if im2 is None:
                        continue
                    i2 = self._ocr(im2)
                    if self._on_settle(im2, i2):
                        got = True
                        break
                    if self._on_no_count(i2):
                        got = True
                        break
                if not got:
                    log("点快转后没等到「时间快转完成」结算层 → 停手，下次重试")
                    dev.save_fail_shot("yanshi_settle_missing")
                    nav.back_to_main(dev)
                    return False
                continue

            if st == "stage":
                cnt = self._read_counts(its)
                log("关卡详情页可战斗次数：%s" % (str(cnt) if cnt >= 0 else "未读出"))
                if cnt == 0:
                    log("可战斗次数已为 0（共快转 %d 次）→ 今日完成，明天再来" % rounds)
                    self.completed_today = True
                    break
                if not self._tap_prep(dev, img, its, log):
                    log("关卡详情页没认出「准备战斗」→ 停手")
                    dev.save_fail_shot("yanshi_prep_btn")
                    nav.back_to_main(dev)
                    return False
                dev.sleep(2.4)
                # 等准备页或次数不足通知
                ok = False
                for _ in range(8):
                    im2 = dev.cap()
                    if im2 is None:
                        dev.sleep(0.8)
                        continue
                    i2 = self._ocr(im2)
                    if self._on_no_count(i2):
                        ok = "none"
                        break
                    if self._on_prep(i2):
                        ok = True
                        break
                    dev.sleep(0.8)
                if ok == "none":
                    self._close_dialog_by_back(dev, log, "出现「已用完所有战斗次数」通知")
                    log("可战斗次数已用完 → 今日完成，明天再来")
                    self.completed_today = True
                    break
                if not ok:
                    log("点「准备战斗」后没进队伍准备页 → 停手")
                    dev.save_fail_shot("yanshi_prep_missing")
                    nav.back_to_main(dev)
                    return False
                continue

            if st == "list":
                # 意外退回列表 → 重新读次数
                cnt = self._read_counts(its)
                if cnt == 0:
                    log("回到列表且可战斗次数为 0 → 今日完成")
                    self.completed_today = True
                    break
                if not self._enter_level(dev, log, lv):
                    nav.back_to_main(dev)
                    return False
                dev.sleep(2.4)
                continue

            if st == "unknown":
                if nav.dismiss_net_dialog(dev, img, log):
                    dev.sleep(0.8)
                    continue
                log("循环中出现未识别画面 → 等 1 秒再看（不点击）")
                dev.sleep(1.2)
                continue

            log("循环中停在意外界面（%s）→ 停手" % st)
            dev.save_fail_shot("yanshi_stop_" + st)
            nav.back_to_main(dev)
            return False

        log("实证战场本轮结束：快转结算 %d 次，今日完成=%s"
            % (rounds, bool(self.completed_today)))
        nav.back_to_main(dev)
        return True
