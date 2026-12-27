# -*- coding: utf-8 -*-
"""王国竞技场（移植 APK 功能/竞技场.js）：
冒险 → 大事记 → 竞技场卡片 → 对手列表 → 点卡 → 准备页 → 战斗开始
→ 只安静等结算（不点暂停继续）→ 结算「离开」→ 循环清票。
门票 OCR 优先 + 0-9 字形兜底；买票弹窗/配料弹窗/段位弹窗/升段页全处理。"""
import math
import re
import time

from .base import Task
from .wish import read_digits
from ..core import features as FEAT, nav, ocr, settings, vision as V


class ArenaTask(Task):
    key = "arena"
    label = "王国竞技场"
    long_running = True       # 可能连跑 >10 分钟：优先时段活动快开放时先让路

    def __init__(self):
        self._refreshed_once = False
        self._settle_season = False
        # 单项刷场实时统计：局数 / 胜 / 负 / 平（由 runner 回调刷到状态栏）
        self.wins = 0
        self.losses = 0
        self.draws = 0
        self.progress_cb = None

    # ---------------- 基础判定 ----------------
    @staticmethod
    def _tpl(img, name, box, thr):
        return V.find_tpl(img, name, box, thr) >= thr

    @staticmethod
    def _is_floaty(it):
        return bool(it and it["cy"] > 0.84 and it["cx"] < 0.38)

    @staticmethod
    def _tap_cont(dev, what, img=None):
        """★ 2026-12-05 用户：不要盲点。结算/弹窗推进必须认出
        「点击继续 / 完成」的模板或文字，点它的真实位置；认不出就不点。"""
        if nav.tap_continue(dev, img):
            return True
        # ★ 2026-12-27：结算横幅（胜利/失败）展示阶段底部按钮还没露出，
        #   此时本就不该找「点击继续/完成」，别刷「没认出」误导日志。
        if img is not None:
            try:
                txt = "".join(str(it.get("text") or "")
                              for it in ocr.read_text(img, [0.0, 0.0, 1.0, 0.35], scale=0.75))
                if any(w in txt for w in ("胜利", "失败", "VICTORY", "DEFEAT")):
                    dev.log("%s：结算横幅展示中（底部按钮未露出）→ 不点，继续等" % what)
                    return False
            except Exception:
                pass
        dev.log("%s：没认出「点击继续/完成」→ 不点" % what)
        return False

    @staticmethod
    def _tap_green(dev, what, box, thr=0.78):
        """绿色确认/购买按钮：模板定位，认不出就不点。"""
        img = dev.cap()
        if img is None:
            return False
        p = V.find_tpl_pos(img, "btn_green_confirm.png", box, thr)
        if p["score"] >= thr:
            dev.tap(p["cx"], p["cy"], "模板:btn_green_confirm")
            return True
        dev.log("%s：没认出绿色按钮 → 不点" % what)
        return False

    @staticmethod
    def _ocr_fast(img, box=None):
        """★ 2026-12-15：竞技场大字判据统一走 0.75 缩略图 OCR。
        1920×1080 全屏从 ~2900ms 降到 ~680ms（实测），关键词召回不变。
        精确小字场景不调用本函数，仍用 read_text 默认 scale=1。"""
        try:
            return ocr.read_text(img, box, scale=0.75)
        except Exception:
            return []

    def _ocr_has(self, img, words, box=None):
        # 只判「有没有某关键词」，box 可限定区域（坐标仍归一到整图）。
        for it in self._ocr_fast(img, box):
            if self._is_floaty(it):
                continue
            if any(w in it["text"] for w in words):
                return True
        return False

    def _in_arena(self, img):
        if self._tpl(img, "arena_title.png", [0.005, 0.01, 0.20, 0.10], 0.82):
            return True
        if self._on_list(img):
            return True
        for it in self._ocr_fast(img):
            if "王国竞技场" in it["text"] and it["cy"] < 0.12 and it["cx"] < 0.35:
                return True
        return False

    def _on_prepare(self, img):
        if self._tpl(img, "arena_fight_btn2.png", [0.50, 0.80, 1.0, 1.0], 0.78):
            return True
        if self._tpl(img, "arena_fight_btn.png", [0.72, 0.80, 0.97, 0.93], 0.80):
            return True
        return self._ocr_has(img, ["战斗开始", "战斗快转"])

    def _in_vs_intro(self, img):
        try:
            for it in ocr.read_text(img, [0.36, 0.50, 0.68, 0.74]):
                t = it["text"]
                if any(w in t for w in ("审判", "即将开始", "斩断", "接受吧")):
                    return True
            for it in ocr.read_text(img, [0.44, 0.42, 0.58, 0.58]):
                if it["text"].upper() in ("VS", "V5", "V.S"):
                    return True
        except Exception:
            pass
        return False

    def _on_list(self, img):
        if self._tpl(img, "arena_list_btn.png", [0.30, 0.90, 0.50, 0.99], 0.80):
            return True
        if V.find_tpl(img, "arena_refresh_btn.png", [0.74, 0.80, 1.0, 0.95], 0.80) >= 0.80:
            return True
        return self._ocr_has(img, ["请选择对手", "免费刷新"])

    def _arena_settling(self, img):
        return self._ocr_has(img, ["竞技场结算中", "剩余结算时间", "下一赛季"])

    def _loading_page(self, img):
        # ★ 2026-12-15：加载页判据用 0.75 缩略图，避免点卡确认循环里
        #   每轮 ~2900ms 的全屏 OCR（实测这是 8 秒延迟的主因之一）。
        return self._ocr_has(img, ["读取中"])

    def _warn_open(self, img):
        if self._tpl(img, "arena_warn.png", [0.36, 0.28, 0.64, 0.40], 0.80):
            return True
        return self._ocr_has(img, ["未装载配料", "确定要开始战斗"])

    def _ticket_buy_open(self, img):
        if V.find_tpl(img, "arena_buy_btn.png", [0.50, 0.35, 0.82, 0.78], 0.82) >= 0.82:
            return True
        for it in self._ocr_fast(img):
            if self._is_floaty(it):
                continue
            t = it["text"]
            if "竞技场入场券" in t or "入场券" in t or "入场卷" in t:
                return True
            if "补充" in t and ("购买" in t or "券" in t or "票" in t):
                return True
            if "门票不足" in t or ("门票" in t and "不足" in t):
                return True
        return False

    def _close_ticket_buy(self, dev):
        dev.log("门票不足 → 关闭「补充竞技场入场券」弹窗")
        dev.back()
        dev.sleep(1.0)
        chk = dev.cap()
        if chk is not None and self._ticket_buy_open(chk):
            dev.log("购买弹窗还在 → 再按一次返回键")
            dev.back()
            dev.sleep(1.0)

    def _buy_one_ticket(self, dev):
        img = dev.cap()
        if img is None:
            return False
        best = None
        try:
            for it in ocr.read_text(img, [0.26, 0.32, 0.88, 0.84]):
                if self._is_floaty(it):
                    continue
                if "购买" in it["text"]:
                    if best is None or it["cy"] > best["cy"]:
                        best = it
        except Exception:
            pass
        if best and best["cy"] < 0.55:
            dev.log("买票：OCR 只读到上方「购买」(cy %.2f) → 改点下方（1 张 100 紫币）"
                    % best["cy"])
            best = None
        if best:
            dev.log("买票：点下方「购买」(%.2f,%.2f)" % (best["cx"], best["cy"]))
            dev.tap(best["cx"], best["cy"], "OCR:竞技场买1张票")
        else:
            # ★ 2026-12-05 用户：不要盲点。OCR 没读到「购买」→ 用绿色按钮模板定位
            self._tap_green(dev, "买票", [0.58, 0.62, 0.73, 0.70], 0.78)
        dev.sleep(1.8)
        chk = dev.cap()
        if chk is None:
            return True
        alive = self._ticket_buy_open(chk)
        confirm = None
        if alive:
            try:
                for it in ocr.read_text(chk):
                    if it["text"] in ("确认", "确定") or "确认购买" in it["text"]:
                        confirm = it
                        break
            except Exception:
                pass
        if alive:
            dev.save_fail_shot("arena_buy_still_open", chk)
        if confirm:
            dev.log("买票：点「%s」" % confirm["text"])
            dev.tap(confirm["cx"], confirm["cy"], "OCR:竞技场买票确认")
            dev.sleep(1.5)
            return True
        if alive:
            dev.log("买票后弹窗还在（没点中）→ 用模板再点一次购买按钮")
            self._tap_green(dev, "买票重试", [0.58, 0.62, 0.73, 0.70], 0.78)
            dev.sleep(2.0)
            chk2 = dev.cap()
            alive2 = chk2 is not None and self._ticket_buy_open(chk2)
            if alive2 and chk2 is not None:
                dev.save_fail_shot("arena_buy_fail", chk2)
            if alive2:
                dev.log("第二次买票后弹窗还在（可能真没票/紫币不足）→ 按失败处理")
                return False
            dev.log("第二次买票成功（弹窗消失，进入战斗）")
            return True
        dev.log("买票成功（弹窗已消失，进入战斗）")
        return True

    def _tap_warn_confirm(self, dev, img):
        no_more = confirm = None
        try:
            for it in ocr.read_text(img):
                if "今日不再显示" in it["text"]:
                    no_more = it
                if "确认" in it["text"]:
                    confirm = it
        except Exception:
            pass
        box_x = no_more["cx"] + 0.068 if no_more else 0.563
        box_y = no_more["cy"] + 0.017 if no_more else 0.901
        dev.log("配料弹窗 → 勾「今日不再显示」@(%.3f,%.3f)" % (box_x, box_y))
        dev.tap(box_x, box_y, "图色:今日不再显示勾选框")
        dev.sleep(0.35)
        vim = dev.cap()
        gp = bright = 0
        if vim is not None:
            gp = V.green_pixels(vim, box_x, box_y, 0.018, 0.022)
            bright = V.box_bright(vim, [box_x - 0.012, box_y - 0.015, box_x + 0.012, box_y + 0.015])
        if gp < 12 and bright < 90:
            dev.log("勾选框没变亮（绿点 %d / 亮度 %d），重点一次" % (gp, round(bright)))
            dev.tap(box_x, box_y, "图色:今日不再显示勾选框")
            dev.sleep(0.4)
        else:
            dev.log("「今日不再显示」已勾上（绿点 %d / 亮度 %d）" % (gp, round(bright)))
        if confirm:
            dev.log("配料弹窗 → 点「确认」@(%.3f,%.3f)" % (confirm["cx"], confirm["cy"]))
            dev.tap(confirm["cx"], confirm["cy"], "OCR:确认")
        else:
            # ★ 2026-12-05 用户：不要盲点。配料确认走绿色按钮模板
            self._tap_green(dev, "配料确认", [0.42, 0.66, 0.78, 0.88], 0.78)
        dev.sleep(1.2)
        chk = dev.cap()
        if chk is not None and self._warn_open(chk):
            dev.log("配料弹窗还在 → 再点一次「确认」")
            self._tap_green(dev, "配料确认重试", [0.42, 0.66, 0.78, 0.88], 0.78)
            dev.sleep(1.0)

    def _find_rank_click_done(self, img):
        best = None
        for name in ("arena_click_done.png", "arena_click_done2.png"):
            p = V.find_tpl_pos(img, name, [0.28, 0.80, 0.72, 1.0], 0.70)
            if p["score"] >= 0.70 and (best is None or p["score"] > best["score"]):
                best = p
                best["tpl"] = name
        return best

    def _rank_popup(self, img):
        try:
            joined = ""
            for it in ocr.read_text(img):
                if self._is_floaty(it):
                    continue
                joined += it["text"]
            joined = re.sub(r"\s+", "", joined)
            if "已成为" in joined:
                return True
            if "段位" in joined and "剩余" not in joined and "奖杯" not in joined:
                return True
        except Exception:
            pass
        return self._find_rank_click_done(img) is not None

    def _tickets_left(self, img):
        try:
            for it in ocr.read_text(img, [0.48, 0.00, 0.88, 0.13]):
                if it["cy"] > 0.12 or it["cx"] < 0.52 or it["cx"] > 0.88:
                    continue
                t = it["text"].replace("O", "0").replace("o", "0").replace("I", "1") \
                    .replace("l", "1").replace("|", "1").replace("!", "1")
                m = re.search(r"(^|[^\d,.])(\d{1,3})\s*/\s*(\d{1,3})(?![\d])", t)
                if m:
                    return int(m.group(2))
        except Exception:
            pass
        try:
            n = read_digits(img, [0.700, 0.010, 0.845, 0.100], "white", True)
            if n is not None:
                return n
        except Exception:
            pass
        return None

    def _tap_refresh(self, dev):
        img = dev.cap()
        p = None
        if img is not None:
            p = V.find_tpl_pos(img, "arena_refresh_btn.png", [0.75, 0.80, 1.0, 0.99], 0.78)
            if p["score"] < 0.78:
                try:
                    for it in ocr.read_text(img):
                        if "免费刷新" in it["text"]:
                            p = {"cx": it["cx"], "cy": it["cy"], "score": 1}
                            dev.log("「免费刷新」模板没命中 → OCR 命中 @(%.3f,%.3f)"
                                    % (p["cx"], p["cy"]))
                            break
                except Exception:
                    pass
        if p is None or p["score"] < 0.78:
            dev.log("「免费刷新」按钮没认出来（可能在冷却），不点")
            return False
        dev.log("点「免费刷新」(%s)" % ("OCR" if p["score"] >= 1 else "%.2f" % p["score"]))
        dev.tap(p["cx"], p["cy"], "OCR:免费刷新" if p["score"] >= 1 else "模板:免费刷新")
        dev.sleep(2.5)
        return True

    # ---------------- 界面状态 ----------------
    # ---------------- 暂停菜单（误触返回的后果） ----------------
    def _pause_menu(self, img):
        """★ 2026-12-08 用户：只认「继续」按钮的模板，别去识别别的东西。
        战斗里误触返回 → 弹出「继续 / 离开」，点中「继续」才回得到战斗。"""
        pos = V.find_tpl_pos(img, "pause_continue.png",
                             [0.25, 0.26, 0.75, 0.72], 0.86)
        if not pos or pos.get("score", 0) < 0.86:
            return None
        return {"cx": pos["cx"], "cy": pos["cy"], "score": pos["score"]}

    def _tap_pause_continue(self, dev, img=None):
        img = img if img is not None else dev.cap()
        it = self._pause_menu(img) if img is not None else None
        if not it:
            return False
        dev.tap(it["cx"], it["cy"], "模板:继续(暂停菜单)")
        return True

    def _in_battle(self, img):
        if self._on_prepare(img):
            return False
        if V.find_tpl(img, "arena_battle_flag.png", [0.93, 0.0, 1.0, 0.09], 0.85) >= 0.85:
            return True
        h, w = img.shape[:2]
        g = p = 0
        for yy in (0.010, 0.020, 0.030, 0.040, 0.050, 0.060):
            for xx in [0.02 + 0.02 * k for k in range(18)]:
                bx, by = min(w - 1, int(round(xx * w))), min(h - 1, int(round(yy * h)))
                b, gg, r = (int(v) for v in img[by, bx])
                if gg > 140 and gg - r > 30 and gg - b > 30:
                    g += 1
            for xx2 in [0.56 + 0.02 * k for k in range(18)]:
                bx, by = min(w - 1, int(round(xx2 * w))), min(h - 1, int(round(yy * h)))
                b, gg, r = (int(v) for v in img[by, bx])
                if r > 90 and b > 140 and b - gg > 30:
                    p += 1
        if g >= 6 and p >= 2:
            return True
        yel = 0
        for yy in (0.90, 0.92, 0.94, 0.96, 0.98):
            for xx in (0.01, 0.03, 0.05, 0.07, 0.09):
                bx, by = min(w - 1, int(round(xx * w))), min(h - 1, int(round(yy * h)))
                b, gg, r = (int(v) for v in img[by, bx])
                if r > 190 and gg > 160 and b < 110:
                    yel += 1
        return yel >= 4

    def _on_settle(self, img):
        if V.find_tpl(img, "arena_settle_title.png", [0.35, 0.07, 0.65, 0.23], 0.72) >= 0.72:
            return {"settleTitle": True}
        lv = V.find_tpl_pos(img, "arena_leave_btn.png", [0.82, 0.84, 1.0, 0.97], 0.78)
        if lv["score"] >= 0.78:
            return lv
        # ★ 2026-12-15：结算字样判据改走 0.75 缩略图 OCR（~680ms 替代 ~2900ms）。
        #   "王国竞技场" 限定上半屏，避免和列表页左上角标题串（cy<0.25, cx>=0.30）。
        if self._ocr_has(img, ["MVP", "前往王国", "快转进行中", "连接中",
                               "目前排名", "高等级"]):
            return True
        if self._ocr_has(img, ["王国竞技场"], box=[0.30, 0.0, 1.0, 0.25]):
            return True
        return None

    def _battle_btn(self, img):
        best = None
        try:
            for it in ocr.read_text(img, [0.20, 0.80, 0.68, 1.0]):
                if it["text"] != "对战":
                    continue
                if it["cy"] < 0.86 or it["cx"] < 0.28 or it["cx"] > 0.58:
                    continue
                if best is None or it["cy"] > best["cy"]:
                    best = it
        except Exception:
            pass
        return best

    @staticmethod
    def _card_centers(items):
        xs = []

        def add(cx):
            if cx < 0.33 or cx > 1.02:
                return
            for x in xs:
                if abs(x - cx) < 0.08:
                    return
            xs.append(cx)

        for it in items or []:
            t = re.sub(r"\s+", "", it["text"])
            if not re.search(r"\d", t):
                continue
            if it["cy"] < 0.53 or it["cy"] > 0.62:
                continue
            add(it["cx"])
        if not xs:
            for it in items or []:
                if len(re.sub(r"\s+", "", it["text"])) < 2:
                    continue
                if it["cy"] < 0.12 or it["cy"] > 0.30:
                    continue
                add(it["cx"])
        xs.sort()
        return xs

    @staticmethod
    def _won_at(items, nx):
        for it in items or []:
            t = re.sub(r"\s+", "", it["text"])
            played = any(w in t for w in ("胜利", "失败", "战败", "平局", "和局",
                                          "战平", "平手")) or t in ("利", "败", "平")
            if not played:
                continue
            if abs(it["cx"] - nx) < 0.095 and 0.36 < it["cy"] < 0.64:
                return t
        return ""

    @staticmethod
    def _settle_result(img):
        """结算页顶部横幅读胜负：真实截图「胜利」@(0.502,0.196)，只认这一带。

        返回 'win' / 'lose' / 'draw' / ''（没读出来就空，绝不猜）。
        """
        if img is None:
            return ""
        try:
            items = ocr.read_text(img, [0.30, 0.06, 0.70, 0.32])
        except Exception:
            return ""
        for it in items or []:
            if not (0.35 < it.get("cx", 0) < 0.65 and it.get("cy", 1) < 0.32):
                continue
            t = re.sub(r"\s+", "", it.get("text", ""))
            if any(w in t for w in ("胜利", "获胜", "赢了")):
                return "win"
            if any(w in t for w in ("失败", "战败", "落败", "输了")):
                return "lose"
            if any(w in t for w in ("平局", "和局", "战平", "平手")):
                return "draw"
        return ""

    def _record_result(self, dev, img):
        """读一次结算结果并计数；一场只记一次（由 _fight 的 result_read 保证）。"""
        r = self._settle_result(img)
        if not r:
            return ""
        if r == "win":
            self.wins += 1
        elif r == "lose":
            self.losses += 1
        else:
            self.draws += 1
        dev.log("本场结果：%s（累计 胜%d 负%d%s）" % (
            {"win": "胜利", "lose": "失败", "draw": "平局"}[r],
            self.wins, self.losses, (" 平%d" % self.draws) if self.draws else ""))
        self._report_progress()
        return r

    def _report_progress(self):
        """把实时进度推给 runner → 状态栏，避免界面一直显示 0/N 局。"""
        cb = getattr(self, "progress_cb", None)
        if not cb:
            return
        try:
            cb(int(self.battles_done), int(self.wins), int(self.losses), int(self.draws))
        except Exception:
            pass

    # ---------------- 恢复 / 列表 ----------------
    def _recover_to_list(self, dev, tag):
        back_n = 0
        for i in range(5):
            img = dev.cap()
            if img is None:
                return False
            if self._on_list(img):
                return True
            if nav.in_main(img):
                dev.log("恢复中止：已在主界面（竞技场已退出）")
                return False
            if self._tap_pause_continue(dev, img):
                dev.log("恢复：出现暂停菜单 → 点「继续」回到战斗")
                dev.sleep(1.5)
                continue
            if nav.dismiss_exit_dialog(dev, img):
                dev.sleep(1.0)
                continue
            lv = self._on_settle(img)
            if lv and isinstance(lv, dict) and lv.get("cx"):
                dev.log("结算页 → 点「离开」")
                dev.tap(lv["cx"], lv["cy"], "模板:离开")
                wait = 0
                while wait < 5000:
                    dev.sleep(0.8)
                    wait += 800
                    ck = dev.cap()
                    if ck is None:
                        continue
                    still = V.find_tpl(ck, "arena_leave_btn.png", [0.82, 0.84, 1.0, 0.97], 0.78) >= 0.78
                    ln = self._on_list(ck)
                    if ln or not still:
                        break
                continue
            if lv is True:
                dev.log("战斗快转中 → 等结算")
                dev.sleep(2.0)
                continue
            if nav.tap_continue(dev, img):
                dev.sleep(1.2)
                continue
            if self._rank_popup(img):
                rd = self._find_rank_click_done(img)
                if rd and rd["score"] >= 0.70:
                    dev.tap(rd["cx"], rd["cy"], "模板:段位点击完成")
                else:
                    self._tap_cont(dev, "段位弹窗推进")
                dev.sleep(1.4)
                continue
            adv_page = self._ocr_has(img, ["大事记", "王国竞技场", "全新模式"])
            if i < 2:
                dev.log((tag or "当前界面") + " → 暂未就绪，等 2 秒重判（不按返回）")
                dev.sleep(2.0)
                continue
            if adv_page:
                dev.log((tag or "当前界面") + " → 已退出到冒险界面，重新进入竞技场")
                return self._enter(dev)
            if not back_n:
                back_n += 1
                dev.log((tag or "当前界面") + " → 按返回键回对手列表")
                dev.back()
                dev.sleep(1.2)
                continue
            dev.log((tag or "当前界面") + " → 已按过返回仍未就绪，停止恢复")
            break
        im = dev.cap()
        ok = im is not None and self._on_list(im)
        if not ok:
            dev.save_fail_shot("arena_recover")
        return ok

    def _tap_battle_tab_if_arena_main(self, dev, img):
        if self._arena_settling(img):
            return False
        try:
            items = ocr.read_text(img)
        except Exception:
            return False
        for it in items:
            if self._is_floaty(it):
                continue
            t = it["text"]
            if any(w in t for w in ("快转进行中", "连接中", "MVP", "请选择对手",
                                    "免费刷新", "点击完成", "读取中")):
                return False
        has_fight = False
        tab_n = 0
        for it in items:
            if self._is_floaty(it):
                continue
            if it["cy"] < 0.86:
                continue
            t = it["text"]
            if "对战" in t:
                has_fight = True
                tab_n += 1
            elif any(w in t for w in ("防御记录", "排名", "奖励")):
                tab_n += 1
        if not has_fight or tab_n < 2:
            return False
        arena_main = V.find_tpl(img, "arena_title.png", [0.005, 0.01, 0.20, 0.10], 0.82) >= 0.82
        if not arena_main:
            for it in items:
                if "王国竞技场" in it["text"] and it["cy"] < 0.12 and it["cx"] < 0.35:
                    arena_main = True
                    break
        if not arena_main:
            return False
        dev.log("在竞技场主界面但不在对手列表（奖励/排名页）→ 点底部「对战」回列表")
        # ★ 2026-12-05 用户：不要盲点。先 OCR 找「对战」文字
        bat = self._word_hit(img, ["对战"], [0.30, 0.88, 0.55, 1.0])
        if bat:
            dev.tap(bat["cx"], bat["cy"], "OCR:对战")
        else:
            dev.log("没认出底部「对战」标签 → 不点")
            return False
        return True

    def _ensure_list(self, dev, max_try=4, buy_ticket=False):
        for _ in range(max_try or 4):
            img = dev.cap()
            if img is None:
                return False
            if self._on_list(img):
                return True
            if nav.in_main(img):
                dev.log("已回到主界面 → 竞技场本轮结束")
                return "main"
            if self._arena_settling(img):
                self._settle_season = True
                return False
            if self._tap_battle_tab_if_arena_main(dev, img):
                dev.sleep(1.5)
                continue
            if self._ticket_buy_open(img):
                if buy_ticket:
                    self._buy_one_ticket(dev)
                    continue
                dev.log("门票用完（弹出补充入场券）→ 竞技场今日打完，关闭弹窗收工")
                self._close_ticket_buy(dev)
                return "noticket"
            if self._on_prepare(img):
                dev.log("当前停在准备页 → 按返回键回对手列表")
                dev.back()
                dev.sleep(1.2)
                continue
            if nav.dismiss_exit_dialog(dev, img):
                dev.sleep(1.2)
                continue
            if nav.tap_continue(dev, img):
                dev.sleep(1.0)
                continue
            if self._on_settle(img):
                dev.log("残留结算页 → 点画面中点推进")
                self._tap_cont(dev, "竞技场结算推进")
                dev.sleep(2.0)
                continue
            if self._rank_popup(img):
                edone = self._find_rank_click_done(img)
                if edone and edone["score"] >= 0.70:
                    dev.log("段位弹窗 → 点「点击完成」(%.2f %s)" % (edone["score"], edone.get("tpl", "")))
                    dev.tap(edone["cx"], edone["cy"], "模板:段位点击完成")
                else:
                    dev.log("段位弹窗 → 点画面正中推进")
                    self._tap_cont(dev, "段位弹窗推进")
                dev.sleep(1.5)
                continue
            if nav.is_modal(img) and not self._warn_open(img):
                dev.log("出现弹窗（可能是结算页）→ 点画面正中推进")
                self._tap_cont(dev, "竞技场弹窗推进")
                dev.sleep(1.5)
                continue
            break
        dev.save_fail_shot("arena_list_lost")
        return False

    # ---------------- 进入竞技场 ----------------
    def _enter(self, dev):
        log = dev.log
        cur = dev.cap()
        if cur is not None and self._on_list(cur):
            log("已经在竞技场对手列表，跳过进入步骤")
            return True
        if not nav.back_to_main(dev):
            return False

        aimg = dev.cap()
        if aimg is None:
            return False
        adv = V.find_tpl_pos(aimg, "btn_adv.png", [0.815, 0.855, 0.975, 0.975], 0.85)
        adv_ocr = None
        if adv["score"] < 0.85:
            try:
                for it in ocr.read_text(aimg):
                    if "冒险" in it["text"] and it["cy"] > 0.82 and it["cx"] > 0.70:
                        adv_ocr = it
                        break
            except Exception:
                pass
        if adv["score"] >= 0.85:
            dev.tap(adv["cx"], adv["cy"], "模板:冒险")
            dev.sleep(2.2)
        elif adv_ocr:
            log("冒险入口用 OCR 兜底 @(%.3f,%.3f)" % (adv_ocr["cx"], adv_ocr["cy"]))
            dev.tap(adv_ocr["cx"], adv_ocr["cy"], "OCR:冒险")
            dev.sleep(2.2)
        else:
            dev.sleep(1.5)
            a3 = dev.cap()
            ok3 = False
            if a3 is not None:
                p3 = V.find_tpl_pos(a3, "btn_adv.png", [0.815, 0.855, 0.975, 0.975], 0.85)
                if p3["score"] >= 0.85:
                    dev.tap(p3["cx"], p3["cy"], "模板:冒险")
                    ok3 = True
                else:
                    try:
                        for it in ocr.read_text(a3):
                            if "冒险" in it["text"] and it["cy"] > 0.82 and it["cx"] > 0.70:
                                log("冒险入口重试用 OCR 兜底 @(%.3f,%.3f)" % (it["cx"], it["cy"]))
                                dev.tap(it["cx"], it["cy"], "OCR:冒险")
                                ok3 = True
                                break
                    except Exception:
                        pass
            if not ok3:
                z4 = dev.cap()
                closed = z4 is not None and nav.tap_close_x(dev, z4, log)
                if not closed:
                    log("没认出「冒险」入口（重试一次仍失败）")
                    return False
                log("关掉遮挡面板 → 重试「冒险」入口")
                dev.sleep(1.2)
                a5 = dev.cap()
                ok5 = False
                if a5 is not None:
                    p5 = V.find_tpl_pos(a5, "btn_adv.png", [0.815, 0.855, 0.975, 0.975], 0.85)
                    if p5["score"] >= 0.85:
                        dev.tap(p5["cx"], p5["cy"], "模板:冒险")
                        ok5 = True
                    else:
                        try:
                            for it in ocr.read_text(a5):
                                if "冒险" in it["text"] and it["cy"] > 0.82 and it["cx"] > 0.70:
                                    dev.tap(it["cx"], it["cy"], "OCR:冒险")
                                    ok5 = True
                                    break
                        except Exception:
                            pass
                if not ok5:
                    log("关掉遮挡面板后仍没认出「冒险」入口")
                    return False
            dev.sleep(2.2)

        # 冒险抽屉 → 底部「大事记」
        for _ in range(5):
            img = dev.cap()
            if img is None:
                return False
            tab = None
            try:
                for it in ocr.read_text(img):
                    if "大事记" in it["text"] and it["cy"] > 0.85:
                        tab = it
                        break
            except Exception:
                pass
            if tab:
                log("冒险界面 → 点底部「大事记」标签 @(%.3f,%.3f)" % (tab["cx"], tab["cy"]))
                dev.tap(tab["cx"], tab["cy"], "OCR:冒险大事记标签")
                dev.sleep(2.2)
                break
            log("冒险界面没有底部标签（停在子页面）→ 按返回键")
            dev.back()
            dev.sleep(1.6)

        # 找「王国竞技场」卡片
        card = card_hit = None
        for c in range(8):
            if card or card_hit:
                break
            im = dev.cap()
            if im is not None:
                ct = V.find_tpl_pos(im, "arena_card_title.png", [0.02, 0.15, 0.98, 0.80], 0.80)
                if ct["score"] >= 0.80:
                    card_hit = ct
                if not card_hit:
                    try:
                        for it in ocr.read_text(im):
                            if "王国竞技场" in it["text"] and it["cy"] < 0.60:
                                card = it
                                break
                    except Exception:
                        pass
            if card or card_hit:
                break
            if c in (2, 5):
                log("大事记没看到竞技场卡片 → 左滑一页再找")
                dev.swipe(0.78, 0.45, 0.22, 0.45, 600)
                dev.sleep(1.5)
            else:
                dev.sleep(1.0)
        if card_hit:
            log("模板命中「王国竞技场」卡片 (%.2f) @(%.3f,%.3f)"
                % (card_hit["score"], card_hit["cx"], card_hit["cy"]))
            dev.tap(card_hit["cx"], card_hit["cy"], "模板:王国竞技场卡片")
        elif card:
            log("点「王国竞技场」卡片 @(%.3f,%.3f)" % (card["cx"], card["cy"]))
            dev.tap(card["cx"], card["cy"], "OCR:王国竞技场卡片")
        else:
            log("没读到「王国竞技场」文字（活动卡片占位）→ 不盲点固定卡位，放弃本轮")
            dev.save_fail_shot("arena_card_missing")
            nav.back_to_main(dev)
            return False
        dev.sleep(2.6)

        for _ in range(5):
            img = dev.cap()
            if img is None:
                return False
            if self._in_arena(img):
                return True
            if nav.dismiss_exit_dialog(dev, img):
                dev.sleep(1.2)
                continue
            if self._rank_popup(img):
                log("进竞技场出现段位变化弹窗 → 点屏幕关闭")
                self._tap_cont(dev, "段位弹窗关闭")
                dev.sleep(1.5)
                continue
            if nav.is_modal(img):
                log("进竞技场出现弹窗 → 点屏幕关闭")
                self._tap_cont(dev, "竞技场弹窗关闭")
                dev.sleep(1.5)
                continue
            dev.sleep(1.5)
        log("没进到王国竞技场（已尝试大事记标签+文字卡片）")
        dev.save_fail_shot("arena_enter_retry")
        nav.back_to_main(dev)
        return False

    # ---------------- 点卡 ----------------
    def _open_any_card(self, dev, mode, allow_refresh=True, buy_ticket=False):
        log = dev.log
        xs = [0.36, 0.55, 0.73, 0.92]
        mine = None
        if mode == "higher":
            mimg = dev.cap()
            if mimg is not None:
                mine = read_digits(mimg, [0.10, 0.816, 0.27, 0.872], "cream")
            log("只打高杯：我的奖杯 %s" % ("读不出（退回全都打）" if mine is None else mine))

        for sweep in range(3):
            el0 = self._ensure_list(dev, 2, buy_ticket)
            if el0 == "noticket":
                return "noticket"
            if el0 == "main":
                log("扫对手：已在主界面 → 停止扫卡")
                return False
            if not el0:
                log("扫对手前不在列表，尝试恢复")
                if not self._recover_to_list(dev, "扫对手"):
                    return False

            theirs = []
            page_items = []
            timg = dev.cap()
            if timg is not None:
                try:
                    page_items = ocr.read_text(timg, [0.28, 0.08, 1.0, 0.68])
                except Exception:
                    page_items = []
                dyn = self._card_centers(page_items)
                if dyn:
                    xs = dyn
                    log("本页识别到 %d 张对手卡：%s"
                        % (len(xs), " / ".join("%.2f" % x for x in xs)))
                else:
                    log("没从奖杯数字认出卡位，用兜底坐标")
                theirs = [None] * len(xs)
                if mode == "higher" and mine is not None:
                    for t in range(len(xs)):
                        theirs[t] = read_digits(timg,
                                                [xs[t] - 0.055, 0.583, xs[t] + 0.080, 0.628],
                                                "pale")
            if mode == "higher" and mine is not None:
                log("这一页对手奖杯：" + " / ".join(str(v) if v is not None else "?" for v in theirs))

            played_any = False
            for i, x in enumerate(xs):
                if mode == "higher" and mine is not None and theirs[i] is not None and theirs[i] <= mine:
                    log("  x=%.2f 对手奖杯 %s ≤ 我 %s，跳过" % (x, theirs[i], mine))
                    continue
                played_mark = self._won_at(page_items, x)
                if played_mark:
                    log("  x=%.2f 这张卡已经打过（%s），跳过" % (x, played_mark))
                    continue

                if i == 0:
                    chk = dev.cap()
                    if chk is None:
                        return False
                    still_list = self._on_list(chk)
                    already_prep = self._on_prepare(chk)
                    if already_prep:
                        return True
                    if not still_list:
                        log("点卡前列表未就绪 → 等 1.2 秒重判")
                        dev.sleep(1.2)
                        chk_r = dev.cap()
                        prep_r = chk_r is not None and self._on_prepare(chk_r)
                        still2 = chk_r is not None and self._on_list(chk_r)
                        if prep_r:
                            return True
                        if not still2:
                            log("点卡前发现已经不在对手列表，先恢复")
                            if not self._recover_to_list(dev, "点卡前"):
                                return False
                            continue
                        log("列表刷新动画结束 → 继续点卡")

                played_any = True
                log("点对手卡 @(%.2f,0.450)" % x)
                dev.tap(x, 0.45, "图色:对手卡")
                prep = list_now = settle = None
                last_img = None
                load_wait = 0
                # ★ 2026-12-15 激进提速：模板判据 ~1ms/次，先跑完所有模板；
                #   命中即跳出，不为已能模板识别的页面付 OCR 钱（~680ms/次）。
                #   只有模板全没命中才做一次 0.75 缩略图 OCR，三个判据共享帧缓存。
                for _ in range(16):
                    dev.sleep(0.20)
                    img = dev.cap()
                    if img is None:
                        break
                    prep = (self._tpl(img, "arena_fight_btn2.png", [0.50, 0.80, 1.0, 1.0], 0.78)
                            or self._tpl(img, "arena_fight_btn.png", [0.72, 0.80, 0.97, 0.93], 0.80))
                    if prep:
                        last_img = img
                        break
                    list_now = (self._tpl(img, "arena_list_btn.png", [0.30, 0.90, 0.50, 0.99], 0.80)
                                or V.find_tpl(img, "arena_refresh_btn.png", [0.74, 0.80, 1.0, 0.95], 0.80) >= 0.80)
                    if list_now:
                        last_img = img
                        break
                    settle = (V.find_tpl(img, "arena_settle_title.png", [0.35, 0.07, 0.65, 0.23], 0.72) >= 0.72
                              or V.find_tpl_pos(img, "arena_leave_btn.png", [0.82, 0.84, 1.0, 0.97], 0.78)["score"] >= 0.78)
                    if settle:
                        last_img = img
                        break
                    # 模板都没命中 → 才走 OCR（同一帧只算一次，缓存复用）
                    if self._on_prepare(img):
                        prep = True
                    elif self._on_list(img):
                        list_now = True
                    elif self._on_settle(img):
                        settle = True
                    if prep or list_now or settle:
                        last_img = img
                        break
                    if (V.find_tpl(img, "emu_key_help.png", [0.25, 0.28, 0.75, 0.62], 0.78) >= 0.78
                            or self._loading_page(img)):
                        if load_wait < 5:
                            load_wait += 1
                            log("游戏加载中 → 等待 %d/5 秒…" % load_wait)
                            dev.sleep(0.6)
                            continue
                        log("加载页超过 5 秒 → 不再等待，继续识别")
                    last_img = img
                if not prep and not list_now and not settle and last_img is not None:
                    still_loading = (
                        V.find_tpl(last_img, "emu_key_help.png", [0.25, 0.28, 0.75, 0.62], 0.78) >= 0.78
                        or self._loading_page(last_img))
                    if still_loading:
                        log("点卡后仍在加载（按键说明页）→ 不截图，按已开战处理")
                        return True
                    dev.save_fail_shot("arena_after_card", last_img)
                if prep:
                    return True
                if not list_now:
                    if settle:
                        log("点卡后已进入战斗/结算页 → 继续等结算")
                        return True
                    dev.sleep(1.2)
                    chk2 = dev.cap()
                    if chk2 is not None:
                        l2 = self._on_list(chk2)
                        p2 = self._on_prepare(chk2)
                        s2 = self._on_settle(chk2)
                        if p2 or s2:
                            return True
                        if l2:
                            log("点卡没有生效，还在列表 → 换下一张")
                            continue
                    log("点卡后界面不在列表（可能在加载战斗）→ 按进入战斗处理，不按返回")
                    return True

                bimg = dev.cap()
                bb = self._battle_btn(bimg) if bimg is not None else None
                if bb:
                    log("点底部「对战」@(%.3f,%.3f)" % (bb["cx"], bb["cy"]))
                    dev.tap(bb["cx"], bb["cy"], "OCR:对战")
                    dev.sleep(1.2)
                    pimg = dev.cap()
                    p2 = pimg is not None and self._on_prepare(pimg)
                    if p2:
                        return True
                    if not self._recover_to_list(dev, "点对战后"):
                        return False

            if not played_any and allow_refresh is not False and FEAT.on("arena", "refresh") and not self._refreshed_once:
                self._refreshed_once = True
                log("这一页对手都打过了 → 点「免费刷新」换一批")
                if self._tap_refresh(dev):
                    dev.sleep(1.2)
                    return self._open_any_card(dev, mode, False, buy_ticket)

            if sweep < 2:
                before = xs[:]
                log("这一页没有能打的对手，左滑一页")
                dev.swipe(0.78, 0.45, 0.22, 0.45, 600)
                dev.sleep(1.4)
                simg = dev.cap()
                if simg is None:
                    return False
                sp = self._on_prepare(simg)
                sl = self._on_list(simg)
                s_items = []
                if sl:
                    try:
                        s_items = ocr.read_text(simg)
                    except Exception:
                        s_items = []
                if sp:
                    log("滑动后进入了准备页 → 继续打这一场")
                    return True
                if not sl:
                    log("滑动后界面异常，先恢复对手列表")
                    if not self._recover_to_list(dev, "滑动后"):
                        dev.save_fail_shot("arena_swipe")
                        return False
                else:
                    after = self._card_centers(s_items)
                    moved = len(after) != len(before)
                    for bx in before:
                        if moved:
                            break
                        if not any(abs(ax - bx) < 0.03 for ax in after):
                            moved = True
                    if after:
                        xs = after
                    if not moved:
                        log("左滑画面没变化（已到最右端）→ 改右滑")
                        dev.swipe(0.22, 0.45, 0.78, 0.45, 600)
                        dev.sleep(1.4)
                        rimg = dev.cap()
                        if rimg is None:
                            return False
                        rp = self._on_prepare(rimg)
                        rl = self._on_list(rimg)
                        r_items = []
                        if rl:
                            try:
                                r_items = ocr.read_text(rimg)
                            except Exception:
                                r_items = []
                        if rp:
                            log("右滑后进入了准备页 → 继续打这一场")
                            return True
                        if not rl:
                            if not self._recover_to_list(dev, "右滑后"):
                                dev.save_fail_shot("arena_swipe2")
                                return False
                        else:
                            rs = self._card_centers(r_items)
                            if rs:
                                xs = rs

        if allow_refresh is not False and FEAT.on("arena", "refresh") and not self._refreshed_once:
            self._refreshed_once = True
            if self._tap_refresh(dev):
                dev.sleep(1.5)
                return self._open_any_card(dev, mode, False, buy_ticket)
        return False

    # ---------------- 战斗 ----------------
    def _find_fight_start(self, img):
        fp = V.find_tpl_pos(img, "arena_fight_btn2.png", [0.50, 0.80, 1.0, 1.0], 0.78)
        if fp["score"] >= 0.78 and fp["cx"] > 0.55 and fp["cy"] > 0.82:
            return {"cx": fp["cx"], "cy": fp["cy"], "src": "模板:%.2f" % fp["score"]}
        try:
            for it in ocr.read_text(img):
                t = it["text"]
                if ("战斗开始" in t or "战斗开" in t) and len(t) <= 8 and \
                        it["cy"] > 0.78 and it["cx"] > 0.50:
                    return {"cx": it["cx"], "cy": it["cy"], "src": "OCR:" + t}
        except Exception:
            pass
        # 绿色按钮网格
        h, w = img.shape[:2]
        x0, x1 = int(0.58 * w), int(math.ceil(0.98 * w))
        y0, y1 = int(0.80 * h), int(math.ceil(0.96 * h))
        cols, rows = 12, 6
        cw, ch = (x1 - x0) / cols, (y1 - y0) / rows
        best = None
        best_n = 0
        for gy in range(rows):
            for gx in range(cols):
                n2 = 0
                for sy in range(2):
                    for sx in range(2):
                        px = int(x0 + (gx + (sx + 0.5) / 2) * cw)
                        py = int(y0 + (gy + (sy + 0.5) / 2) * ch)
                        if 0 <= px < w and 0 <= py < h:
                            b, gg, rr = (int(v) for v in img[py, px])
                            if gg > 120 and gg - rr > 40 and gg - b > 40:
                                n2 += 1
                if n2 > best_n:
                    best_n = n2
                    best = {"cx": (x0 + (gx + 0.5) * cw) / w, "cy": (y0 + (gy + 0.5) * ch) / h}
        if best and best_n >= 4:
            return {"cx": best["cx"], "cy": best["cy"], "src": "绿色按钮"}
        bp = V.blue_button(img, [0.58, 0.80, 0.98, 0.96])
        if bp and 0.82 <= bp["y"] <= 0.95 and bp["x"] >= 0.60:
            return {"cx": bp["x"], "cy": bp["y"], "src": "蓝色按钮"}
        return None

    def _fight(self, dev, mode, buy_ticket=False):
        log = dev.log
        pre = dev.cap()
        if pre is not None and self._in_battle(pre):
            log("上一场还在战斗 → 等待它打完（不做任何退出动作）")
            waited = 0
            while waited < 180000:
                dev.sleep(1.5)
                waited += 1500
                s2 = dev.cap()
                if s2 is None:
                    continue
                b2 = self._in_battle(s2)
                if not b2:
                    break
            log("战斗结束 → 进入结算处理")

        el = self._ensure_list(dev, 3, buy_ticket)
        if el == "noticket":
            return "noticket"
        if el == "main":
            log("已在主界面 → 竞技场本轮结束")
            return "main"
        if not el:
            log("当前不在对手列表，停手")
            return False
        oa = self._open_any_card(dev, mode, True, buy_ticket)
        if oa == "noticket":
            return "noticket"
        if not oa:
            chk = dev.cap()
            if chk is not None and nav.in_main(chk):
                log("已回主界面 → 竞技场打完，本轮结束")
                return True
            log("没有可点的对手卡（可能都打完了）")
            return False

        prep_img = dev.cap()
        fs = self._find_fight_start(prep_img) if prep_img is not None else None
        if fs:
            log("准备页 → 点「战斗开始」(%s) @(%.3f,%.3f)" % (fs["src"], fs["cx"], fs["cy"]))
            dev.tap(fs["cx"], fs["cy"], "模板:战斗开始")
            dev.sleep(1.2)
        else:
            log("没认出「战斗开始」按钮 → 不盲点固定坐标，先检查弹窗")
        img = dev.cap()
        if img is not None and self._ticket_buy_open(img):
            if buy_ticket:
                log("门票用完 → 买 1 张继续")
                if not self._buy_one_ticket(dev):
                    return "noticket_fail"
                log("买票成功 → 进入战斗，继续等结算")
            else:
                log("门票不足（弹出补充入场券）→ 关掉弹窗，结束竞技场")
                self._close_ticket_buy(dev)
                return "noticket"
        warn = img is not None and self._warn_open(img)
        if warn:
            self._tap_warn_confirm(dev, img)
            log("配料确认 → 战斗开始，等结算…")
        else:
            log("等结算看结果…")

        deadline = time.time() + 180
        settle_start = time.time()
        settle_snap = False
        battle_seen = False
        result_read = False       # 一场只记一次胜负，滚动结算不重复计数
        poll_n = 0
        last_push = 0.0
        load_since = 0.0
        prepare_n = 0
        prepare_since = 0.0        # 本次停在准备页的起始时间
        last_prepare_tap = time.time()   # 上次点「战斗开始」的时间（限流）
        while time.time() < deadline:
            s = dev.cap()
            if s is None:
                return False
            if self._on_list(s):
                return True
            if self._in_vs_intro(s):
                dev.sleep(1.2)
                continue
            if self._on_prepare(s):
                # ★ 2026-12-08 用户：加载慢多一点「战斗开始」没事，但**绝不能按返回**。
                #   点了返回会把已经进场的战斗弹出「继续/离开」暂停菜单，然后卡死。
                if self._tap_pause_continue(dev, s):
                    log("准备页出现暂停菜单（误触返回）→ 点「继续」")
                    dev.sleep(1.5)
                    prepare_since = 0.0
                    last_prepare_tap = time.time()
                    continue
                if not prepare_since:
                    prepare_since = time.time()
                    prepare_n = 0
                prepare_n += 1
                # 配料确认 / 段位弹窗依旧处理
                if self._warn_open(s):
                    self._tap_warn_confirm(dev, s)
                    dev.sleep(1.2)
                    prepare_since = 0.0
                    continue
                if self._rank_popup(s):
                    rd = self._find_rank_click_done(s)
                    if rd and rd["score"] >= 0.70:
                        dev.tap(rd["cx"], rd["cy"], "模板:段位点击完成")
                    else:
                        self._tap_cont(dev, "段位弹窗推进")
                    dev.sleep(1.2)
                    prepare_since = 0.0
                    continue
                held = time.time() - prepare_since
                # 每 4 秒补点一次「战斗开始」（加载慢就多点几下，但别按返回）
                if time.time() - last_prepare_tap >= 4.0:
                    last_prepare_tap = time.time()
                    pfs = self._find_fight_start(s)
                    if pfs:
                        log("准备页 → 再点「战斗开始」(%s) @(%.3f,%.3f)（已等 %ds）"
                            % (pfs["src"], pfs["cx"], pfs["cy"], held))
                        dev.tap(pfs["cx"], pfs["cy"], "模板:战斗开始")
                    else:
                        log("准备页没看到「战斗开始」（可能 VS 过场）→ 继续等，不按返回")
                if held > 45:
                    log("准备页卡了 %d 秒仍没进战斗 → 不按返回（会弹暂停菜单），"
                        "本轮先放弃，稍后重试" % int(held))
                    dev.save_fail_shot("arena_prepare_stuck")
                    return False
                dev.sleep(1.5)
                continue
            if self._in_battle(s):
                if not battle_seen:
                    battle_seen = True
                    log("战斗进行中，只等结算（不做多余识别）…")
                # 每隔几轮查一次：被误触返回弹出暂停菜单就点「继续」
                if poll_n % 3 == 0 and self._tap_pause_continue(dev, s):
                    log("战斗中出现暂停菜单 → 点「继续」恢复战斗")
                    dev.sleep(1.5)
                    continue
                poll_n += 1
                dev.sleep(1.2)
                continue
            if self._tap_battle_tab_if_arena_main(dev, s):
                dev.sleep(1.5)
                continue
            if (V.find_tpl(s, "emu_key_help.png", [0.25, 0.28, 0.75, 0.62], 0.78) >= 0.78
                    or self._loading_page(s)):
                if not load_since:
                    load_since = time.time()
                if time.time() - load_since < 5:
                    log("游戏加载中 → 等待加载（最多5秒）…")
                    dev.sleep(1.0)
                    continue
                log("加载页超过 5 秒 → 不再等待，继续识别")
            else:
                load_since = 0
            if self._ticket_buy_open(s):
                if buy_ticket:
                    log("门票用完（战斗中弹出补充入场券）→ 买 1 张继续")
                    if self._buy_one_ticket(dev):
                        log("买票成功 → 进入战斗，继续等结算")
                        settle_start = time.time()
                        battle_seen = False
                        load_since = 0
                        continue
                    return "noticket_fail"
                log("门票不足（战斗开始后弹出补充入场券）→ 关掉弹窗")
                self._close_ticket_buy(dev)
                return "noticket"
            if nav.dismiss_exit_dialog(dev, s):
                dev.sleep(1.0)
                continue
            # ★ 2026-12-05：竞技场专用「离开」必须先于通用 tap_continue。
            #   失败页没有「胜利」横幅，通用兜底会先读到「前往王国」而票没打完就退出。
            poll_n += 1
            settle0 = self._on_settle(s)
            lv = V.find_tpl_pos(s, "arena_leave_btn.png", [0.82, 0.84, 1.0, 0.97], 0.78)
            if lv["score"] < 0.78 and poll_n % 3 == 0:
                try:
                    for it in ocr.read_text(s, [0.20, 0.80, 0.80, 1.0], scale=2):
                        if "离开" in it["text"]:
                            lv = {"cx": it["cx"], "cy": it["cy"], "score": 1}
                            log("结算页「离开」放大 OCR 命中")
                            break
                except Exception:
                    pass
            # ★ 胜负统计：结算页顶部横幅「胜利/失败」读一次就够，一场只记一次；
            #   读不出不猜，下一轮继续认（不因为统计影响任何点击/推进流程）。
            # ★ 2026-12-23：16448 三场全记「胜0 负0」，日志里明明点了「胜利」横幅。
            #   原来要 battle_seen（认到战斗画面）才计数，这轮加载页直接跳结算就漏记。
            #   改成只要识别到结算页就读横幅计数（一场仍只记一次，读不出不猜）。
            if not result_read and settle0:
                result_read = bool(self._record_result(dev, s))
            if lv["score"] >= 0.78:
                log("结算页 → 点「离开」(%s)" % ("OCR" if lv["score"] == 1 else "%.2f" % lv["score"]))
                dev.tap(lv["cx"], lv["cy"], "模板:离开")
                wait = 0
                while wait < 5000:
                    dev.sleep(0.8)
                    wait += 800
                    chk = dev.cap()
                    if chk is None:
                        continue
                    still = V.find_tpl(chk, "arena_leave_btn.png", [0.82, 0.84, 1.0, 0.97], 0.78) >= 0.78
                    list_now = self._on_list(chk)
                    if list_now or not still:
                        break
                continue
            # 专用「离开」没命中才走通用结算推进（此时通用兜底已不认「前往王国」）
            if nav.tap_continue(dev, s):
                dev.sleep(1.0)
                continue
            rank = None if settle0 else self._rank_popup(s)
            settle = settle0
            modal = (not settle) and nav.is_modal(s)
            if not rank and modal and not settle_snap:
                settle_snap = True
                log("画面被判为弹窗（可能是结算层）→ 点画面中心推进")
            rank_done = rank_word = None
            if rank:
                rank_done = self._find_rank_click_done(s)
                if not rank_done or rank_done["score"] < 0.70:
                    try:
                        for it in ocr.read_text(s):
                            if self._is_floaty(it):
                                continue
                            if "点击完成" in it["text"] or "点击继续" in it["text"]:
                                rank_word = it
                                break
                    except Exception:
                        pass
            if rank:
                if rank_done and rank_done["score"] >= 0.70:
                    log("段位弹窗 → 点「点击完成」(%.2f)" % rank_done["score"])
                    dev.tap(rank_done["cx"], rank_done["cy"], "模板:段位点击完成")
                elif rank_word:
                    log("段位弹窗 → OCR 点「%s」" % rank_word["text"])
                    dev.tap(rank_word["cx"], rank_word["cy"], "OCR:" + rank_word["text"])
                else:
                    log("段位弹窗认不出「点击完成」→ 点屏幕下方")
                    self._tap_cont(dev, "段位弹窗关闭")
                dev.sleep(1.0)
            elif settle:
                if time.time() - last_push >= 1.5:
                    last_push = time.time()
                    self._tap_cont(dev, "竞技场结算推进")
                dev.sleep(1.2)
            elif modal:
                if time.time() - last_push >= 1.5:
                    last_push = time.time()
                    self._tap_cont(dev, "竞技场弹窗推进")
                dev.sleep(1.0)
            elif time.time() - settle_start < 20:
                if time.time() - last_push >= 2:
                    last_push = time.time()
                    self._tap_cont(dev, "竞技场结算推进")
                dev.sleep(2.0)
            else:
                poll_n += 1
                if poll_n % 15 == 0:
                    log("结算等待中（%ds），继续等…" % round(time.time() - settle_start))
                if poll_n % 8 == 0 and time.time() - last_push >= 3:
                    last_push = time.time()
                    self._tap_cont(dev, "竞技场结算推进")
                if time.time() - settle_start > 60 and not battle_seen:
                    log("60 秒都没看到战斗画面 → 尝试回对手列表恢复")
                    if self._recover_to_list(dev, "结算超时"):
                        return True
                    break
                dev.sleep(2.0)
        log("打了很久没回到对手列表，按失败处理")
        dev.save_fail_shot("arena_fight_settle")
        return False

    def _leave_arena(self, dev):
        log = dev.log
        for i in range(4):
            img = dev.cap()
            if img is None:
                return
            if nav.in_main(img):
                return
            if nav.dismiss_exit_dialog(dev, img):
                dev.sleep(1.0)
                continue
            # ★ 2026-12-23：退出后退到区域地图选关页时直接点「前往王国」，不再空按返回键
            wm = nav.world_map_btn(img)
            if wm:
                log("退出竞技场后到区域地图 → 点「前往王国」回主界面")
                dev.tap(wm["cx"], wm["cy"], "OCR:前往王国")
                dev.sleep(6.0)
                continue
            log("按返回键退出竞技场（第 %d 次）" % (i + 1))
            dev.back()
            dev.sleep(1.5)
        if not nav.back_to_main(dev):
            log("退出竞技场后仍没回主界面，保存现场")
            dev.save_fail_shot("arena_leave")

    # ---------------- 单项刷场（对齐手机版 runSolo）----------------
    def _in_arena_now(self, dev, img):
        """就地识别：当前截图是否已经在竞技场内（列表/准备/结算/买票/结算赛季）。

        单项启动时用户会自己停在竞技场，这里只认画面、不做任何导航，
        绝不调用 back_to_main / leave_arena 之类的退出动作。
        """
        if img is None:
            return False
        if self._on_list(img):
            return True
        if self._on_prepare(img):
            return True
        if self._on_settle(img):
            return True
        if self._ticket_buy_open(img):
            return True
        if self._warn_open(img):
            return True
        if self._arena_settling(img):
            self._settle_season = True
            return True
        return False

    def _run_solo(self, dev, max_battles=0):
        """单项功能：整轮留在竞技场反复打，不读票数；票完买 1 张继续。

        与手机版 功能/竞技场.js 的 runSolo 同款语义：
          · 不读门票剩余（少一次 OCR，也不会因为读不出/读到 0 就收工）
          · 票用完在「补充入场券」弹窗买 1 张（100 紫币）继续
          · 买票失败/没票/本场没打完/赛季结算 → 等待重试，绝不自己退出
          · 达到 max_battles 局（0=不限）才停，结束留在当前界面不按返回
        """
        log = dev.log
        self.battles_done = 0
        self.wins = 0
        self.losses = 0
        self.draws = 0
        self._report_progress()
        self._refreshed_once = False
        self._settle_season = False
        limit = int(max_battles) if max_battles and int(max_battles) > 0 else 9999

        # ★ 用户会自己停在竞技场再启动单项：先就地认画面，认到就直接开打，
        #   不调用 _enter（它会 back_to_main 再重进，等于乱退出）。
        cur = dev.cap()
        already = cur is not None and self._in_arena_now(dev, cur)
        if already:
            log("已在竞技场界面（就地识别）→ 直接开打，不做进入/退出动作")
        else:
            enter_n = 0
            while not self._enter(dev):
                enter_n += 1
                log("不在竞技场，进竞技场失败（第 %d 次）→ 等 5 秒重进，不结束刷场"
                    % enter_n)
                dev.sleep(5.0)
        log("单项·竞技场刷场：目标 %s，打法 %s（不读票数，票完买 1 张，失败自动重试不停）"
            % (("%d 局" % limit) if max_battles and int(max_battles) > 0 else "不限",
               "只打高杯" if settings.get("arena_mode", "all") == "higher" else "全部打"))

        mode = settings.get("arena_mode", "all")
        n = 0
        fail_n = 0
        noticket_n = 0
        while n < limit:
            fr = self._fight(dev, mode, buy_ticket=True)
            if fr == "noticket_fail":
                noticket_n += 1
                wait_s = min(30, 5 * noticket_n)
                log("买票失败（第 %d 次）→ 等 %d 秒后重试（不做退出动作）"
                    % (noticket_n, wait_s))
                dev.sleep(wait_s)
                continue
            if fr == "noticket":
                noticket_n += 1
                log("连续没票（第 %d 次）→ 等 2 秒重试（不做退出动作）" % noticket_n)
                dev.sleep(2.0)
                continue
            if fr == "main":
                # 先就地认画面：可能只是游戏自己回了主界面之外的竞技场页，
                # 认到就继续打，不做任何进入/退出导航（用户会自己停在竞技场）。
                mimg = dev.cap()
                if mimg is not None and self._in_arena_now(dev, mimg):
                    log("仍在竞技场界面（就地识别）→ 继续打，不退出")
                    continue
                log("确实已回主界面 → 重新进入竞技场继续刷场（不结束）")
                if not self._enter(dev):
                    dev.sleep(3.0)
                continue
            if not fr:
                fail_n += 1
                if self._settle_season:
                    self._settle_season = False
                    log("竞技场赛季结算中 → 等 60 秒再看（不结束刷场）")
                    dev.sleep(60.0)
                    continue
                log("本场没打完（第 %d 次）→ 等 3 秒，游戏会自己回列表（不做退出动作）"
                    % fail_n)
                dev.sleep(3.0)
                continue
            fail_n = 0
            noticket_n = 0
            n += 1
            # ★ 每打完一场就回写，界面状态栏立刻从 0/N 涨上来（原来只在全部结束才赋值）
            self.battles_done = n
            self._report_progress()
            log("已打 %d%s 局（胜%d 负%d%s）" % (
                n, ("/%d" % limit) if max_battles and int(max_battles) > 0 else "",
                self.wins, self.losses, (" 平%d" % self.draws) if self.draws else ""))
            dev.sleep(0.25)

        self.battles_done = n
        self._report_progress()
        log("单项·竞技场刷场结束，共打 %d 局，胜 %d 负 %d%s（留在当前界面，不退出）" % (
            n, self.wins, self.losses, (" 平 %d" % self.draws) if self.draws else ""))
        return n > 0

    # ---------------- 主流程 ----------------
    def run(self, dev, max_battles=0, solo=False):
        """max_battles>0 时限局数（单项功能「竞技场刷场」用），0 = 清完票为止。

        solo=True 走手机版同款单项刷场：不读票、票完买 1 张、失败重试不停。
        """
        if solo:
            return self._run_solo(dev, max_battles)
        if not FEAT.on("arena", "fight"):
            dev.log("竞技场：竞技场战斗未勾选 → 跳过")
            return True
        log = dev.log
        self.battles_done = 0
        self.wins = 0
        self.losses = 0
        self.draws = 0
        self._refreshed_once = False
        self._settle_season = False
        if not self._enter(dev):
            return False
        s_img0 = dev.cap()
        settling0 = s_img0 is not None and self._arena_settling(s_img0)
        if settling0:
            log("竞技场赛季结算中 → 本轮不打，等新赛季开始")
            return True

        mode = settings.get("arena_mode", "all")
        log("竞技场打法：" + ("只打奖杯比我高的" if mode == "higher" else "一直打（不读票，出买票弹窗=打完）"))

        n = 0
        no_ticket = False
        fail_n = 0
        # ★ 2026-12-24 用户：不再读「门票剩余」（OCR 经常读不出/读 0 就提前收工，剩一堆票不打）。
        #   有票就一直打，直到弹出「补充竞技场入场券」= 票用完 = 今天打完了，关弹窗结算任务。
        limit = int(max_battles) if max_battles and int(max_battles) > 0 else 30
        for _ in range(limit):
            # ★ 2026-12-24：每场之间是安全断点——优先时段活动（蛋糕犬）开放就先让路
            dev.yield_point()
            timg = dev.cap()
            if timg is not None and self._ticket_buy_open(timg):
                self._close_ticket_buy(dev)
                log("门票用完（弹出补充入场券）→ 今日竞技场打完，收工")
                no_ticket = True
                break

            fr = self._fight(dev, mode)
            if fr == "noticket":
                log("门票用完（补充入场券弹窗已关闭）→ 今日竞技场打完，收工")
                no_ticket = True
                break
            if fr == "main":
                log("竞技场已结束（已在主界面）→ 本轮收工")
                break
            if not fr:
                fail_n += 1
                log("本场没打完（第 %d 次）" % fail_n)
                if self._settle_season:
                    self._settle_season = False
                    log("竞技场赛季结算中 → 本轮结束，等新赛季开始")
                    return True
                if fail_n >= 3:
                    break
                el_r = self._ensure_list(dev, 4)
                if el_r == "noticket":
                    log("门票用完（补充入场券弹窗已关闭）→ 今日竞技场打完，收工")
                    no_ticket = True
                    break
                if el_r == "main":
                    log("已在主界面（竞技场已结束）→ 收工")
                    break
                if not el_r:
                    log("回不到对手列表 → 重新进入竞技场")
                    if not self._enter(dev):
                        log("重新进入竞技场失败，收工")
                        break
                dev.sleep(0.5)
                continue
            fail_n = 0
            n += 1
            log("已打 %d 场（胜%d 负%d）" % (n, self.wins, self.losses))
            dev.sleep(0.25)

        self.battles_done = n
        log("竞技场结束，共打 %d 场，胜 %d 负 %d%s" % (
            n, self.wins, self.losses, (" 平 %d" % self.draws) if self.draws else ""))
        self._leave_arena(dev)
        return n > 0 or no_ticket
