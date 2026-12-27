# -*- coding: utf-8 -*-
"""每日悬赏（移植 APK 功能/每日悬赏.js）：
冒险 → 成长 → 今日悬赏令 → 选定关卡「进入」→ 准备战斗 → 战斗开始
→ 结算「再一次」循环刷票；买票/入场券/未装载配料/饼干详情页全部处理。"""
import re
import time

from .base import Task
from ..core import features as FEAT, nav, ocr, settings, vision as V

CARD_X = [0.207, 0.500, 0.793]
LEVELS = [
    {"boss": "迷宫审判作战指挥官", "reward": "技能粉末", "tpl": "bounty_lv1.png"},
    {"boss": "极硬黑糖泥人", "reward": "砂糖结晶", "tpl": "bounty_lv2.png"},
    {"boss": "堕落的森林魔法师", "reward": "经验星星糖", "tpl": "bounty_lv3.png"},
    {"boss": "银杏强盗精英狙击手", "reward": "钱币", "tpl": "bounty_lv4.png"},
    {"boss": "蛋糕犬洞窟", "reward": "混沌的蛋糕碎块", "tpl": "bounty_lv5.png"},
]

TICKET_TITLE_BOX = [0.30, 0.27, 0.70, 0.40]
TICKET_MAX_BOX = [0.50, 0.58, 0.78, 0.76]
TICKET_USE_BOX = [0.32, 0.68, 0.68, 0.90]
TICKET_THR = 0.82

# 悬赏金自选（2026-12-22 用户实机截图）：选技能粉末/砂糖结晶时，先点顶部
# 「持有悬赏金数量」读数量，再点「悬赏金清单」右边的切换按钮，选持有最少的那个。
# 数量弹窗：技能粉末前 8 个在顶部 4×2；砂糖结晶在弹窗滑到最底部后的 4 个。
# 选择弹窗：第 1 个是默认「?」项（不参与计数），后面图标顺序与数量顺序一一对应。
HOLD_BTN_BOX = [0.50, 0.0, 0.80, 0.12]
HOLD_TITLE_BOX = [0.30, 0.20, 0.72, 0.34]
HOLD_POWDER_SLOTS = [(0.381, 0.514), (0.460, 0.514), (0.540, 0.514), (0.618, 0.514),
                     (0.380, 0.656), (0.460, 0.656), (0.539, 0.656), (0.618, 0.656)]
HOLD_SUGAR_SLOTS = [(0.381, 0.700), (0.460, 0.700), (0.540, 0.700), (0.618, 0.700)]
SEL_POWDER_SLOTS = [(0.429, 0.390), (0.508, 0.390), (0.587, 0.390), (0.666, 0.390),
                    (0.349, 0.537), (0.429, 0.537), (0.508, 0.537), (0.587, 0.537)]
SEL_SUGAR_SLOTS = [(0.429, 0.390), (0.508, 0.390), (0.587, 0.390), (0.666, 0.390)]
SWITCH_BOX = [0.82, 0.54, 0.94, 0.66]
SELECT_BTN_BOX = [0.35, 0.80, 0.65, 0.94]



class BountyTask(Task):
    key = "bounty"
    label = "每日悬赏"
    daily = True
    long_running = True       # 可能连跑 >10 分钟：优先时段活动快开放时先让路

    # ---------------- 文字 helpers ----------------
    @staticmethod
    def _word_hit(img, words, box=None):
        try:
            its = ocr.read_text(img, [max(0, box[0] - 0.02), max(0, box[1] - 0.02),
                                      min(1, box[2] + 0.02), min(1, box[3] + 0.02)]) if box else ocr.read_text(img)
            for it in its:
                t = it["text"]
                if not t or len(t) > 14:
                    continue
                if box and (it["cx"] < box[0] or it["cx"] > box[2] or
                            it["cy"] < box[1] or it["cy"] > box[3]):
                    continue
                for w in words:
                    if w in t:
                        return it
        except Exception:
            pass
        return None

    def _tap_word(self, dev, words, box=None):
        img = dev.cap()
        if img is None:
            return None
        hit = self._word_hit(img, words, box)
        if not hit:
            return None
        dev.tap(hit["cx"], hit["cy"], "OCR:" + hit["text"])
        return hit

    def _wait_word(self, dev, words, sec=10, box=None):
        deadline = time.time() + (sec or 10)
        while time.time() < deadline:
            img = dev.cap()
            if img is not None:
                hit = self._word_hit(img, words, box)
                if hit:
                    return hit
            dev.sleep(1.2)
        return None

    def _wait_tpl(self, dev, name, box, thr, sec=10):
        deadline = time.time() + (sec or 10)
        while time.time() < deadline:
            img = dev.cap()
            if img is not None:
                p = V.find_tpl_pos(img, name, box, thr)
                if p["score"] >= thr:
                    return p
            dev.sleep(1.2)
        return None

    def _tap_tpl(self, dev, name, box, thr):
        img = dev.cap()
        if img is None:
            return None
        p = V.find_tpl_pos(img, name, box, thr)
        if p["score"] < thr:
            return None
        dev.tap(p["cx"], p["cy"], "模板:" + name)
        return p

    # ---------------- 弹窗识别 ----------------
    def _bought_out_open(self, img):
        try:
            for it in ocr.read_text(img):
                t = it["text"]
                if any(w in t for w in ("已购买完所有战斗次数", "请等候明天", "购买完所有",
                                        "等候明天", "购买次数已", "无法再次购买",
                                        "购买上限", "次数已达上限")):
                    return True
        except Exception:
            pass
        return False

    def _confirm_bought_out(self, dev):
        img = dev.cap()
        if img is None:
            return
        hit = None
        try:
            for it in ocr.read_text(img):
                if it["text"] in ("确认", "确定", "确认！"):
                    hit = it
                    break
        except Exception:
            pass
        if hit:
            dev.log("已购买完提示 → 点「确认」@(%.3f,%.3f)" % (hit["cx"], hit["cy"]))
            dev.tap(hit["cx"], hit["cy"], "OCR:确认已购买完")
            dev.sleep(1.5)

    def _buy_popup_open(self, img):
        p = V.find_tpl_pos(img, "bounty_buy_btn.png", [0.35, 0.58, 0.65, 0.88], 0.80)
        if p["score"] >= 0.80:
            return p
        try:
            its = ocr.read_text(img)
            has_msg = False
            btn = None
            for it in its:
                t = it["text"]
                if "已用完所有战斗次数" in t or ("购买" in t and "次数" in t):
                    has_msg = True
                if "分钟后补充" in t or "分钟后恢复" in t:
                    continue
                if it["cy"] < 0.45 or it["cy"] > 0.92:
                    continue
                if it["cx"] < 0.25 or it["cx"] > 0.75:
                    continue
                if t in ("补充", "购买", "确认补充", "确认购买") or \
                        (t.startswith("补充") and len(t) <= 8) or \
                        (t.startswith("购买") and len(t) <= 8):
                    btn = it
                    break
            if has_msg and btn:
                return btn
        except Exception:
            pass
        return None

    def _handle_buy_popup(self, dev, img):
        btn = self._buy_popup_open(img)
        if not btn:
            return None
        if not settings.get("bounty_buy", False):
            return "no"
        dev.log("补充票弹窗 → 点补充按钮%s @(%.3f,%.3f)"
                % (("「%s」" % btn.get("text")) if btn.get("text") else "（模板）",
                   btn["cx"], btn["cy"]))
        dev.tap(btn["cx"], btn["cy"], "模板:悬赏补充票")
        dev.sleep(2.5)
        return "bought"

    def _ticket_popup_act(self, dev, img):
        title = V.find_tpl_pos(img, "bounty_ticket_title.png", TICKET_TITLE_BOX, TICKET_THR)
        if title["score"] < TICKET_THR:
            return False
        mx = V.find_tpl_pos(img, "bounty_ticket_max.png", TICKET_MAX_BOX, TICKET_THR)
        use = V.find_tpl_pos(img, "bounty_ticket_use.png", TICKET_USE_BOX, TICKET_THR)
        dev.log("识别到「今日悬赏通缉入场券」弹窗（最多 %.2f，使用 %.2f）"
                % (mx["score"], use["score"]))
        if mx["score"] >= TICKET_THR:
            dev.tap(mx["cx"], mx["cy"], "模板:入场券最多")
            dev.sleep(0.8)
            im2 = dev.cap()
            if im2 is not None:
                use = V.find_tpl_pos(im2, "bounty_ticket_use.png", TICKET_USE_BOX, TICKET_THR)
        if use["score"] >= TICKET_THR:
            dev.tap(use["cx"], use["cy"], "模板:入场券使用")
            dev.sleep(1.4)
        else:
            dev.log("入场券弹窗：没找到「使用」按钮")
        return True

    def _warn_open(self, img):
        try:
            for it in ocr.read_text(img):
                t = it["text"]
                if "未装载配料" in t or "未装配料" in t or "确定要开始战斗" in t:
                    return True
        except Exception:
            pass
        return False

    def _confirm_warn(self, dev, img):
        no_more = None
        confirm = None
        try:
            for it in ocr.read_text(img):
                t = it["text"]
                if "今日不再" in t and 0.30 < it["cx"] < 0.75 and 0.78 < it["cy"] < 0.95:
                    no_more = it
                if t in ("确认", "确定") and 0.55 < it["cy"] < 0.90:
                    confirm = it
        except Exception:
            pass
        if no_more:
            cys = no_more["cy"]
            ticked = False
            # ★ 2026-12-23：今天偏移 0.038/0.048/0.058 三次都没勾上（白点 3 下）。
            #   先看原位是否已勾上；再补 0.068 / 0.030 两个更宽偏移。
            base_img = dev.cap()
            if base_img is not None:
                for off in (0.048, 0.038, 0.058, 0.068, 0.030):
                    bx0 = min(0.95, no_more["cx"] + off)
                    if V.greenness(base_img, bx0, cys, 0.014, 0.014) >= 12:
                        ticked = True
                        dev.log("「今日不再显示」看起来已经勾上了 → 不再重复点")
                        break
            for off in (() if ticked else (0.048, 0.038, 0.058, 0.068, 0.030)):
                bx = min(0.95, no_more["cx"] + off)
                dev.log("勾选「今日不再显示」@(%.3f,%.3f)" % (bx, cys))
                dev.tap(bx, cys, "图色:今日不再显示勾选框")
                dev.sleep(0.45)
                chk = dev.cap()
                if chk is not None:
                    gv = V.greenness(chk, bx, cys, 0.012, 0.012)
                    if gv >= 12:
                        ticked = True
                        break
            if not ticked:
                dev.log("「今日不再显示」没勾上（方框位置可能又变了），继续点确认")
            else:
                dev.log("「今日不再显示」已勾上")
        if confirm:
            dev.log("点「确认」开始战斗")
            dev.tap(confirm["cx"], confirm["cy"], "OCR:配料确认")
        else:
            # ★ 2026-12-05 用户：不要盲点。配料弹窗的确认键是绿色按钮，
            #   先用模板定位；模板也不中就不点，让上层重试（误点会浪费配料）。
            p = self._tap_tpl(dev, "btn_green_confirm.png", [0.42, 0.66, 0.78, 0.88], 0.78)
            if p:
                dev.log("「确认」文字没读到 → 绿色确认按钮模板命中(%.2f) 已点" % p["score"])
            else:
                dev.log("配料弹窗没认出「确认」按钮 → 不盲点，跳过本次配料")
        dev.sleep(1.2)

    # ---------------- 结算 ----------------
    def _settle_buttons(self, img):
        again = leave = None
        tickets = -1
        try:
            for it in ocr.read_text(img, [0.10, 0.35, 0.90, 0.98]):
                t = it["text"]
                if "再一次" in t or "再—次" in t:
                    again = it
                    m = re.search(r"(\d+)\s*/\s*(\d+)", t)
                    if m:
                        tickets = int(m.group(1))
                if t in ("离开", "离开！", "离开!"):
                    leave = it
        except Exception:
            pass
        return {"again": again, "leave": leave, "tickets": tickets}

    def _result_banner(self, img):
        """顶部结算横幅「胜利 / 失败 / 战败」。"""
        try:
            for it in ocr.read_text(img, [0.30, 0.06, 0.70, 0.32]):
                t = re.sub(r"\s+", "", str(it.get("text", "")))
                if any(w in t for w in ("胜利", "失败", "战败")):
                    return True
        except Exception:
            pass
        return False

    def _in_battle(self, img):
        """战斗中：左下角「自动战斗」按钮，或顶部 MM:SS 倒计时。

        ★ 2026-12-05 失败截图：开战 5 秒后就开始点「结算画面」，20 秒盲点 4 次就放弃，
          而截图里倒计时还有 02:30、BOSS 满血 —— 战斗根本还没打完。
          战斗中盲点画面中部没有任何作用（不会弹结算），还可能误触暂停。
        ★ 2026-12-24 实机：胜利横幅出来后左上角仍显示 00:31.07 战斗计时，
          旧逻辑只看倒计时 → 判成「还在战斗」不点横幅，卡死在胜利画面到超时。
          结算横幅 / 离开·再一次按钮优先判为非战斗，再展示倒计时。
        """
        if img is None:
            return False
        # 1) 结算横幅（胜利/失败/战败）→ 已经打完，绝不是战斗中
        if self._result_banner(img):
            return False
        # 2) 结算页按钮已出现 → 绝不是战斗中
        try:
            if (V.find_tpl(img, "bounty_leave.png", [0.85, 0.85, 1.0, 0.99], 0.78) >= 0.78
                    or V.find_tpl(img, "bounty_again.png", [0.62, 0.85, 0.94, 0.99], 0.78) >= 0.78):
                return False
        except Exception:
            pass
        # 3) 左下角「自动战斗」按钮
        try:
            for it in ocr.read_text(img, [0.0, 0.70, 0.20, 0.99]):
                t = str(it["text"]).replace(" ", "")
                if "自动战斗" in t or "自动" in t:
                    return True
        except Exception:
            pass
        # 4) 倒计时（左上 + 顶部居中）；只在没有结算横幅/按钮时才算战斗中
        for box in ([0.0, 0.0, 0.16, 0.14], [0.30, 0.0, 0.70, 0.14]):
            try:
                for it in ocr.read_text(img, box):
                    if re.search(r"\d{1,2}[:：]\d{2}", str(it["text"])):
                        return True
            except Exception:
                pass
        return False

    def _in_fight_or_settle(self, img):
        """入场券使用后/开战后判断：已经在战斗或结算页吗（不用再找「准备战斗」）。

        ★ 2026-12-23：16448 实机，用入场券后游戏直接开打，旧流程又等「准备战斗」
          20 秒 + 盲点 2 次才靠 OCR 发现已经在打，白耗约 55 秒还存一张失败图。
        """
        if img is None:
            return False
        if self._in_battle(img):
            return True
        try:
            sp = self._settle_buttons(img)
            if sp.get("again") or sp.get("leave"):
                return True
        except Exception:
            pass
        return self._result_banner(img)

    def _wait_settle(self, dev, sec=90):
        log = dev.log
        deadline = time.time() + (sec or 90)
        last_tap = 0.0
        detail_n = 0
        detail_hit = 0      # 本次等结算里点开过详情页（说明盲点落在饼干头像上）
        prep_n = 0          # 准备页点「战斗开始」的次数（防死循环）
        blind_n = 0         # 盲点画面中部的次数
        battle_n = 0        # 连续判定「战斗中」的次数
        while time.time() < deadline:
            dev.sleep(2.0)
            img = dev.cap()
            if img is None:
                break
            # ★ 战斗中优先判断：不盲点、不累计盲点次数，等它自己打完
            if self._in_battle(img):
                battle_n += 1
                blind_n = 0
                last_tap = time.time()
                if battle_n == 1:
                    log("战斗进行中，等它打完（战斗中不盲点）")
                if battle_n > 140:      # 约 4.7 分钟还没结束，收手
                    log("战斗超过 %.0f 秒没结束，停手" % (battle_n * 2))
                    return None
                continue
            battle_n = 0
            # ★ 拦截式弹窗必须先处理：这类框盖在准备页上，底部「准备战斗」仍然可见，
            #   如果先认准备按钮就会一直点它，永远碰不到弹窗 → 90 秒超时。
            if self._bought_out_open(img):
                self._confirm_bought_out(dev)
                return {"buyNo": True}
            if self._warn_open(img):
                log("出现「未装载配料」确认框 → 勾选今日不再显示并确认")
                self._confirm_warn(dev, img)
                continue
            is_detail = V.find_tpl(img, "bounty_cookie_detail.png",
                                   [0.35, 0.82, 0.80, 0.99], 0.78) >= 0.78
            if not is_detail:
                try:
                    has_btn = has_power = False
                    for it in ocr.read_text(img, [0.10, 0.05, 0.90, 0.95]):
                        if "饼干详情" in it["text"]:
                            has_btn = True
                        if "战力" in it["text"]:
                            has_power = True
                    is_detail = has_btn and has_power
                except Exception:
                    pass
            if is_detail:
                detail_n += 1
                detail_hit += 1
                # ★ 2026-12-05 用户：不要盲点。详情页关闭也必须有识别依据：
                #   模板 X → 返回键 → 模板 X（换区域）。点空白不再使用。
                if (detail_n - 1) % 3 == 0:
                    px = self._tap_tpl(dev, "btn_close_x.png", [0.80, 0.02, 0.98, 0.16], 0.72)
                    if px:
                        log("打开了「饼干详情」页 → 点模板 X 关闭（第 %d 次）"
                            % ((detail_n - 1) // 3 + 1))
                    else:
                        log("打开了「饼干详情」页 → 没认出右上 X，改按返回键")
                        dev.back()
                elif (detail_n - 1) % 3 == 1:
                    log("详情页仍在 → 按返回键关闭")
                    dev.back()
                else:
                    px2 = self._tap_tpl(dev, "btn_close_x.png", [0.72, 0.00, 1.00, 0.20], 0.66)
                    if px2:
                        log("详情页仍在 → 放大区域后点模板 X 关闭")
                    else:
                        log("详情页仍在 → 还是没认出 X → 按返回键")
                        dev.back()
                dev.sleep(1.0)
                continue
            detail_n = 0
            # ★ 2026-12-05 用户截图：票 0 买票后回到「今日悬赏」准备页，并没有进
            #   战斗。下面「每 3 秒点画面中部」的盲点正好落在推荐阵容的饼干头像上
            #   → 打开饼干详情 → 关掉 → 再点 → 再弹，90 秒死循环，日志刷满
            #   「点击 图色:悬赏结算画面」。准备页底部一定有「战斗开始」（选关后）
            #   或「准备战斗」，先认这个：点了继续等真正的结算；点 3 次不进就收手。
            prep_btn = None
            pf = V.find_tpl_pos(img, "bounty_fight_btn.png", [0.78, 0.85, 1.0, 0.99], 0.80)
            if pf["score"] >= 0.80:
                prep_btn = pf
            if not prep_btn:
                prep_btn = self._word_hit(img, ["战斗开始", "准备战斗"],
                                          [0.60, 0.84, 1.0, 0.99])
            if prep_btn:
                if prep_n >= 3:
                    log("准备页点「战斗开始」%d 次仍没进战斗 → 放弃等结算" % prep_n)
                    return None
                prep_n += 1
                log("还停在准备页（没进战斗）→ 点「战斗开始」继续")
                dev.tap(prep_btn["cx"], prep_btn["cy"], "模板:战斗开始")
                dev.sleep(2.0)
                continue
            cont = None
            try:
                for it in ocr.read_text(img, [0.15, 0.20, 0.85, 0.82]):
                    t = it["text"]
                    if (t == "继续" or "继续战斗" in t) and 0.25 < it["cy"] < 0.78:
                        cont = it
                        break
            except Exception:
                pass
            if cont:
                log("战斗暂停菜单 → 点「继续」")
                dev.tap(cont["cx"], cont["cy"], "OCR:继续战斗")
                dev.sleep(1.5)
                continue
            sp = self._settle_buttons(img)
            if not sp["again"]:
                pa = V.find_tpl_pos(img, "bounty_again.png", [0.62, 0.85, 0.94, 0.99], 0.78)
                if pa["score"] >= 0.78:
                    sp["again"] = pa
            if not sp["leave"]:
                pl = V.find_tpl_pos(img, "bounty_leave.png", [0.85, 0.85, 1.0, 0.99], 0.78)
                if pl["score"] >= 0.78:
                    sp["leave"] = pl
            buy_act = self._handle_buy_popup(dev, img)
            if buy_act == "no":
                return {"buyNo": True}
            if buy_act == "bought":
                continue
            if sp["again"] or sp["leave"]:
                return sp
            if time.time() - last_tap > 3:
                # ★ 2026-12-05 用户（多次强调）：不要盲点、不要瞎猜动作。
                #   原来这里每 3 秒点一次屏幕中部 (0.50,0.40)，在准备页会正好落在
                #   推荐阵容的饼干头像上 → 打开详情 → 关掉 → 再点，死循环。
                #   现在只走通用结算层：认出「点击继续/完成」才点它的真实位置，
                #   认不出就继续等（战斗结束/过场播完会自己出按钮）。
                if detail_hit > 0:
                    log("之前点开过饼干详情（落点不对）→ 改点「战斗开始」重开")
                    sf2 = self._start_fight(dev)
                    if sf2 is True:
                        detail_hit = detail_n = blind_n = prep_n = 0
                        continue
                    if sf2 == "boughtout":
                        return {"buyNo": True}
                    return None
                last_tap = time.time()
                if nav.tap_continue(dev, img):
                    blind_n = 0
                    continue
                blind_n += 1
                if blind_n >= 8:
                    log("等结算：连续 %d 次没认出「点击继续/完成」→ 退出等结算" % blind_n)
                    return None
                # ★ 2026-12-27：结算横幅展示阶段按钮尚未露出，属正常等待
                banner = False
                try:
                    btxt = "".join(str(it.get("text") or "")
                                   for it in ocr.read_text(img, [0.0, 0.0, 1.0, 0.35], scale=0.75))
                    banner = any(w in btxt for w in ("胜利", "失败", "VICTORY", "DEFEAT"))
                except Exception:
                    pass
                if banner:
                    log("等结算：结算横幅展示中（按钮未露出）→ 继续等")
                else:
                    log("等结算：没认出「点击继续/完成」→ 不点，继续等")
        return None

    # ---------------- 进入关卡 ----------------
    def _reset_cards(self, dev):
        for _ in range(3):
            dev.swipe(0.15, 0.50, 0.85, 0.50, 400)
            dev.sleep(0.5)

    def _enter_picked_level(self, dev, level_id):
        idx = max(0, min(len(LEVELS) - 1, (level_id or 1) - 1))
        self._reset_cards(dev)
        for _ in range(idx // 3):
            dev.swipe(0.85, 0.50, 0.15, 0.50, 500)
            dev.sleep(0.9)
        img = dev.cap()
        if img is None:
            return False
        p = V.find_tpl_pos(img, LEVELS[idx]["tpl"], [0.0, 0.40, 1.0, 0.68], 0.80)
        if p["score"] < 0.80:
            bx = CARD_X[idx % 3]
            dev.log("关卡%d 名字模板没中 → 按固定卡位 @(%.3f,0.930)" % (idx + 1, bx))
            dev.tap(bx, 0.93, "图色:悬赏进入%d" % (idx + 1))
            return True
        box = [max(0, p["cx"] - 0.13), 0.86, min(1, p["cx"] + 0.13), 1.0]
        b = V.find_tpl_pos(img, "bounty_enter.png", box, 0.78)
        if b["score"] >= 0.78:
            dev.log("关卡%d「%s」→ 点「进入」(模板 %.2f) @(%.3f,%.3f)"
                    % (idx + 1, LEVELS[idx]["boss"], b["score"], b["cx"], b["cy"]))
            dev.tap(b["cx"], b["cy"], "模板:悬赏进入")
        else:
            cx = max(0.13, min(0.87, p["cx"]))
            dev.log("关卡%d → 点进入(卡片中心) @(%.3f,0.930)" % (idx + 1, cx))
            dev.tap(cx, 0.93, "图色:悬赏进入%d" % (idx + 1))
        return True

    def _read_tickets(self, img):
        try:
            for it in ocr.read_text(img, [0.55, 0, 1.0, 0.20]):
                m = re.search(r"(\d+)\s*/\s*(\d+)", it["text"])
                if m and it["cy"] < 0.18 and it["cx"] > 0.60:
                    return int(m.group(1))
        except Exception:
            pass
        return -1

    def _in_bounty(self, img):
        return V.find_tpl(img, "bounty_title.png", [0.0, 0.0, 0.36, 0.13], 0.80) >= 0.80

    # ---------------- 悬赏金自选 ----------------
    @staticmethod
    def _parse_count(txt):
        t = str(txt).strip().replace(" ", "").replace("，", ",")
        if not re.match(r"^[\d,]{1,9}$", t):
            return None
        d = re.sub(r"\D", "", t)
        return int(d) if d else None

    def _read_counts(self, img, slots, box):
        if img is None:
            return None
        toks = []
        try:
            for it in ocr.read_text(img, box):
                v = self._parse_count(it["text"])
                if v is not None:
                    toks.append((it["cx"], it["cy"], v))
        except Exception:
            return None
        vals = []
        used = set()
        for sx, sy in slots:
            bi, bd = -1, 9.0
            for i, (cx, cy, v) in enumerate(toks):
                if i in used:
                    continue
                if abs(cx - sx) <= 0.05 and abs(cy - sy) <= 0.04:
                    d = abs(cx - sx) + abs(cy - sy)
                    if d < bd:
                        bi, bd = i, d
            if bi < 0:
                return None
            used.add(bi)
            vals.append(toks[bi][2])
        return vals

    @staticmethod
    def _min_slot(vals, slots):
        if not vals or len(vals) != len(slots):
            return None
        mi = min(range(len(vals)), key=lambda i: (vals[i], i))
        return mi, slots[mi]

    def _close_hold_popup(self, dev, img=None):
        hit = None
        if img is not None:
            try:
                for it in ocr.read_text(img, [0.60, 0.18, 0.74, 0.32]):
                    if it["text"].strip() in ("X", "x", "×"):
                        hit = it
                        break
            except Exception:
                hit = None
        if hit:
            dev.tap(hit["cx"], hit["cy"], "OCR:关闭持有悬赏金")
        else:
            p = self._tap_tpl(dev, "btn_close_x.png", [0.58, 0.16, 0.76, 0.34], 0.65)
            if not p:
                dev.tap(0.664, 0.254, "图色:关闭持有悬赏金")
        dev.sleep(0.8)

    def _pick_least_reward(self, dev, reward):
        log = dev.log
        if reward == "技能粉末":
            kind = "powder"
        elif reward == "砂糖结晶":
            kind = "sugar"
        else:
            return True
        hit = self._wait_word(dev, ["持有悬赏金数量"], 6, HOLD_BTN_BOX)
        if not hit:
            log("悬赏金自选：没找到顶部「持有悬赏金数量」→ 按默认悬赏金继续")
            return True
        dev.tap(hit["cx"], hit["cy"], "OCR:持有悬赏金数量")
        if not self._wait_word(dev, ["持有悬赏金数量"], 5, HOLD_TITLE_BOX):
            log("悬赏金自选：数量弹窗没打开 → 按默认悬赏金继续")
            return True
        dev.sleep(0.5)
        vals = None
        if kind == "powder":
            for _ in range(3):
                img = dev.cap()
                vals = self._read_counts(img, HOLD_POWDER_SLOTS, [0.33, 0.44, 0.67, 0.70])
                if vals:
                    break
                dev.sleep(0.6)
            slots = SEL_POWDER_SLOTS
        else:
            for _ in range(6):
                img = dev.cap()
                if img is None:
                    break
                if self._word_hit(img, ["砂糖结晶"], [0.30, 0.48, 0.60, 0.62]):
                    vals = self._read_counts(img, HOLD_SUGAR_SLOTS, [0.33, 0.66, 0.67, 0.75])
                    if vals:
                        break
                dev.swipe(0.50, 0.72, 0.50, 0.34, 500)
                dev.sleep(0.8)
            slots = SEL_SUGAR_SLOTS
        pick = self._min_slot(vals, slots)
        if not pick:
            log("悬赏金自选：%s 数量没读全 %s → 按默认悬赏金继续" % (reward, vals))
            self._close_hold_popup(dev, dev.cap())
            return True
        mi, (tx, ty) = pick
        log("悬赏金自选：%s 持有 %s → 选最少的第 %d 个 %d"
            % (reward, "/".join(str(v) for v in vals), mi + 1, vals[mi]))
        self._close_hold_popup(dev, dev.cap())
        img = dev.cap()
        sw = V.find_tpl_pos(img, "bounty_switch.png", SWITCH_BOX, 0.72) if img is not None else {"score": 0}
        if sw.get("score", 0) < 0.72 and img is not None:
            if self._word_hit(img, ["赏金清单", "悬赏金清单"], [0.60, 0.50, 0.86, 0.66]):
                sw = {"cx": 0.880, "cy": 0.596, "score": 0.72}
        if sw.get("score", 0) < 0.72:
            log("悬赏金自选：没找到悬赏清单切换按钮 → 按默认悬赏金继续")
            return True
        dev.tap(sw["cx"], sw["cy"], "模板:悬赏金清单切换")
        if not self._wait_word(dev, ["选择悬赏金"], 5, [0.30, 0.10, 0.72, 0.24]):
            log("悬赏金自选：没弹出「选择悬赏金」→ 按默认悬赏金继续")
            return True
        dev.sleep(0.4)
        for _ in range(2):
            dev.tap(tx, ty, "图色:选择最少悬赏金%d" % (mi + 1))
            dev.sleep(0.5)
            img2 = dev.cap()
            btn = self._word_hit(img2, ["选择"], SELECT_BTN_BOX) if img2 is not None else None
            if btn:
                dev.tap(btn["cx"], btn["cy"], "OCR:选择悬赏金")
            else:
                p = V.find_tpl_pos(img2, "btn_green_confirm.png", SELECT_BTN_BOX, 0.70) if img2 is not None else {"score": 0}
                if p.get("score", 0) >= 0.70:
                    dev.tap(p["cx"], p["cy"], "模板:选择悬赏金")
                else:
                    dev.tap(0.50, 0.861, "图色:选择悬赏金确定")
            dev.sleep(1.2)
            img3 = dev.cap()
            if img3 is None or not self._word_hit(img3, ["选择悬赏金"], [0.30, 0.10, 0.72, 0.24]):
                break
        return True

    # ---------------- 开战 ----------------
    def _start_fight(self, dev):
        """返回 True / "boughtout" / "noticket" / False。"""
        log = dev.log
        prep = self._wait_tpl(dev, "bounty_prep_btn.png", [0.62, 0.85, 1.0, 0.99], 0.80, 20)
        if not prep:
            prep = self._wait_word(dev, ["准备战斗"], 6)
        if not prep:
            # ★ 2026-12-16：买票（钻石补充次数）后回到准备页时按钮是「战斗开始」
            #   而不是「准备战斗」→ 旧逻辑存 bounty_prep_missing 后任务失败一次。
            pf = self._wait_tpl(dev, "bounty_fight_btn.png", [0.62, 0.85, 1.0, 0.99], 0.80, 6)
            if pf:
                prep = pf
        if not prep:
            prep = self._wait_word(dev, ["战斗开始"], 3)
        if not prep:
            dev.save_fail_shot("bounty_prep_missing")
            log("没认出「准备战斗」")
            return False
        log("点「准备战斗」@(%.3f,%.3f)" % (prep["cx"], prep["cy"]))
        dev.tap(prep["cx"], prep["cy"], "模板:准备战斗" if "score" in prep else "OCR:准备战斗")

        deadline = time.time() + 25
        re_prepped = 0
        while time.time() < deadline:
            dev.sleep(1.5)
            img = dev.cap()
            if img is None:
                return False
            if self._bought_out_open(img):
                log("提示「已购买完所有战斗次数，请等候明天」→ 点确认，今日结束")
                self._confirm_bought_out(dev)
                return "boughtout"
            if self._warn_open(img):
                log("「未装载配料」确认框 → 勾选今日不再显示并确认")
                self._confirm_warn(dev, img)
                continue
            if self._ticket_popup_act(dev, img):
                log("已使用悬赏入场券 → 确认是否直接开打")
                # ★ 2026-12-23：使用入场券后游戏直接进战斗，不再停在准备页。
                #   先看几秒是不是已经在战斗/结算，是就直接等结果，别再找准备按钮。
                went = False
                for _ in range(6):
                    dev.sleep(1.2)
                    im = dev.cap()
                    if self._in_fight_or_settle(im):
                        log("使用入场券后已在战斗/结算 → 直接等结果")
                        return True
                    pb0 = self._word_hit(im, ["准备战斗", "战斗开始"], [0.60, 0.84, 1.0, 0.99]) if im is not None else None
                    if pb0:
                        went = True
                        break
                if went:
                    pb = self._wait_tpl(dev, "bounty_prep_btn.png", [0.62, 0.85, 1.0, 0.99], 0.80, 4)
                    if not pb:
                        pb = self._wait_word(dev, ["准备战斗", "战斗开始"], 2)
                    if pb:
                        dev.tap(pb["cx"], pb["cy"], "模板:准备战斗")
                        deadline = time.time() + 25
                        re_prepped = 0
                continue
            fight_txt = ""
            try:
                for it in ocr.read_text(img):
                    fight_txt += it["text"]
            except Exception:
                pass
            if "X2.5" in fight_txt or ("自动" in fight_txt and "战斗" in fight_txt):
                log("已经在战斗中（看到 自动/X2.5）→ 直接等结算")
                return True
            act = self._handle_buy_popup(dev, img)
            start_btn = None
            if not act:
                p = V.find_tpl_pos(img, "bounty_fight_btn.png", [0.78, 0.85, 1.0, 0.99], 0.80)
                if p["score"] >= 0.80:
                    start_btn = p
                else:
                    start_btn = self._word_hit(img, ["战斗开始", "战斗开"])
            if not start_btn and not act and nav.is_modal(img):
                ok = self._word_hit(img, ["确认", "确定"])
                if ok:
                    log("未知提示弹窗 → 点「%s」@(%.3f,%.3f)" % (ok["text"], ok["cx"], ok["cy"]))
                    dev.tap(ok["cx"], ok["cy"], "OCR:" + ok["text"])
                    dev.sleep(1.5)
                    continue
            if start_btn:
                log("点「战斗开始」@(%.3f,%.3f)" % (start_btn["cx"], start_btn["cy"]))
                dev.tap(start_btn["cx"], start_btn["cy"], "模板:战斗开始")
                return True
            if act == "no":
                log("出现补充票弹窗，未勾选买票 → 结束任务")
                return "noticket"
            if act == "bought":
                log("买票成功 → 回准备页继续")
                pb2 = self._wait_tpl(dev, "bounty_prep_btn.png", [0.62, 0.85, 1.0, 0.99], 0.80, 6)
                if not pb2:
                    pb2 = self._wait_word(dev, ["准备战斗"], 3)
                if pb2:
                    dev.tap(pb2["cx"], pb2["cy"], "模板:准备战斗")
                    deadline = time.time() + 25
                    re_prepped = 0
                continue
            if self._in_fight_or_settle(img):
                log("已经在战斗/结算画面 → 不再点准备战斗，直接等结果")
                return True
            if re_prepped < 1:
                re_prepped += 1
                log("还没出现「战斗开始」→ 再点一次准备战斗")
                dev.tap(prep["cx"], prep["cy"], "模板:准备战斗")
        dbg = []
        img = dev.cap()
        if img is not None:
            try:
                for it in ocr.read_text(img):
                    if it["text"]:
                        dbg.append(it["text"])
                    if len(dbg) >= 12:
                        break
            except Exception:
                pass
        log("没认出「战斗开始」，当前画面 OCR：" + (" | ".join(dbg) if dbg else "无文字"))
        dev.save_fail_shot("bounty_no_fight_btn")
        return False

    def _buy_ticket(self, dev):
        for _ in range(5):
            dev.sleep(0.8)
            img = dev.cap()
            if img is None:
                return False
            hit = None
            try:
                for it in ocr.read_text(img):
                    t = it["text"]
                    if (("补充" in t or "购买" in t) and len(t) <= 6):
                        hit = it
                        break
            except Exception:
                pass
            if hit:
                dev.log("买票弹窗 → 点「%s」@(%.3f,%.3f)" % (hit["text"], hit["cx"], hit["cy"]))
                dev.tap(hit["cx"], hit["cy"], "OCR:" + hit["text"])
                dev.sleep(2.5)
                return True
            img2 = dev.cap()
            prep = False
            if img2 is not None:
                try:
                    for it in ocr.read_text(img2):
                        if "准备战斗" in it["text"] or "战斗开始" in it["text"]:
                            prep = True
                except Exception:
                    pass
            if prep:
                return True
        return False

    def _try_buy_from_prep(self, dev):
        log = dev.log
        img = dev.cap()
        lv = None
        if img is not None:
            lv = V.find_tpl_pos(img, "bounty_leave.png", [0.85, 0.85, 1.0, 0.99], 0.80)
        if lv and lv["score"] >= 0.80:
            log("回准备页：点「离开」")
            dev.tap(lv["cx"], lv["cy"], "模板:离开")
            dev.sleep(2.5)
        pb = self._wait_tpl(dev, "bounty_prep_btn.png", [0.62, 0.85, 1.0, 0.99], 0.80, 8)
        if not pb:
            pb = self._wait_word(dev, ["准备战斗"], 4)
        if not pb:
            log("没回到准备页，买票失败")
            return False
        log("点「准备战斗」尝试触发补充弹窗")
        dev.tap(pb["cx"], pb["cy"], "模板:准备战斗")
        dev.sleep(2.0)
        timg = dev.cap()
        if timg is not None and self._ticket_popup_act(dev, timg):
            dev.sleep(1.2)
            # ★ 2026-12-23：使用入场券后直接开打（不再回准备页）。先看几秒：
            #   已在战斗/结算 → 直接交给上层等结算；还在准备页才点开始。
            for _ in range(6):
                im = dev.cap()
                if self._in_fight_or_settle(im):
                    log("使用入场券后已进入战斗/结算 → 直接等结果")
                    return True
                pb0 = self._word_hit(im, ["准备战斗", "战斗开始"], [0.60, 0.84, 1.0, 0.99]) if im is not None else None
                if pb0:
                    self._start_fight(dev)
                    return True
                dev.sleep(1.5)
            return True
        if not self._buy_ticket(dev):
            log("没出现「补充」弹窗（可能钻石不足/次数上限）")
            return False
        dev.sleep(2.5)
        img2 = dev.cap()
        need = False
        if img2 is not None:
            try:
                for it in ocr.read_text(img2):
                    # ★ 2026-12-05：选关后按钮叫「战斗开始」，旧代码只认「准备战斗」，
                    #   买完票就以为已经开打了 → 回 _wait_settle 干等 90 秒。
                    if "准备战斗" in it["text"] or "战斗开始" in it["text"]:
                        need = True
            except Exception:
                pass
        if not need and img2 is not None:
            fb = V.find_tpl_pos(img2, "bounty_fight_btn.png", [0.78, 0.85, 1.0, 0.99], 0.80)
            if fb["score"] >= 0.80:
                need = True
        if need:
            self._start_fight(dev)
        return True

    def _leave_bounty(self, dev):
        log = dev.log
        img = dev.cap()
        lv = to_k = None
        if img is not None:
            to_k = V.find_tpl_pos(img, "settle_to_kingdom.png", [0.00, 0.84, 0.18, 1.0], 0.80)
            if to_k["score"] >= 0.80:
                log("结算页 → 点「前往王国」直接回主界面")
                dev.tap(to_k["cx"], to_k["cy"], "模板:前往王国")
                dev.sleep(3.0)
                return nav.back_to_main(dev)
            lv = V.find_tpl_pos(img, "bounty_leave.png", [0.85, 0.85, 1.0, 0.99], 0.80)
            if lv["score"] < 0.80:
                lv = self._settle_buttons(img)["leave"]
        if lv:
            log("结算页 → 点「离开」@(%.3f,%.3f)" % (lv["cx"], lv["cy"]))
            dev.tap(lv["cx"], lv["cy"], "模板:离开")
            dev.sleep(2.5)
        return nav.back_to_main(dev)

    # ---------------- 主流程 ----------------
    def run(self, dev):
        log = dev.log
        allow_fight = FEAT.on("bounty", "fight")
        allow_reward = FEAT.on("bounty", "reward_pick")
        if not allow_fight:
            log("每日悬赏：悬赏战斗未勾选 → 跳过")
            return True
        buy_diamond = FEAT.on("bounty", "buy")
        cur = dev.cap()
        at_bounty = cur is not None and self._in_bounty(cur)
        if at_bounty:
            log("当前已在今日悬赏令界面 → 直接继续")
            pop = dev.cap()
            if pop is not None:
                if self._ticket_popup_act(dev, pop):
                    log("已使用悬赏入场券，继续刷")
                elif self._bought_out_open(pop):
                    self._confirm_bought_out(dev)
                    log("已购买完所有战斗次数 → 今日结束")
                    self._leave_bounty(dev)
                    return True
                else:
                    pop_act = self._handle_buy_popup(dev, pop)
                    if pop_act == "no":
                        log("补充票弹窗且未勾选买票 → 今日结束")
                        self._leave_bounty(dev)
                        return True
                    if pop_act == "bought":
                        log("已补充战斗次数，继续刷")
            dev.sleep(1.5)
        else:
            if not nav.back_to_main(dev):
                return False
            adv = self._tap_tpl(dev, "btn_adv.png", [0.815, 0.855, 0.975, 0.975], 0.85)
            if not adv:
                # ★ 2026-12-08 实机：新按钮 btn_adv_new.png 命中 0.983，
                # 旧 btn_adv.png 0.000，别再直接判「没有冒险入口」。
                adv = self._tap_tpl(dev, "btn_adv_new.png", [0.74, 0.82, 1.0, 1.0], 0.82)
            if not adv:
                dev.save_fail_shot("bounty_adv_missing")
                log("没认出「冒险」入口，跳过")
                return False
            dev.sleep(2.2)
            if not self._tap_word(dev, ["成长"], [0.10, 0.90, 0.95, 1.0]):
                log("没找到「成长」入口")
                nav.back_to_main(dev)
                return False
            dev.sleep(2.5)
            if not self._tap_word(dev, ["今日悬赏令"], None):
                log("没找到「今日悬赏令」卡片")
                dev.save_fail_shot("bounty_card")
                nav.back_to_main(dev)
                return False
            ok = False
            for _ in range(10):
                dev.sleep(1.0)
                im = dev.cap()
                if im is not None:
                    ok = self._in_bounty(im)
                if ok:
                    break
            if not ok:
                log("没进到今日悬赏令界面")
                dev.save_fail_shot("bounty_enter")
                nav.back_to_main(dev)
                return False

        timg = dev.cap()
        left = self._read_tickets(timg) if timg is not None else -1
        log("可战斗次数：" + ("读不出" if left < 0 else str(left)))
        if left == 0 and not buy_diamond:
            log("今日次数已用完（未勾选钻石买票）→ 明天再来")
            return True

        pick = int(settings.get("bounty_level", 1) or 1)
        pick = max(1, min(len(LEVELS), pick))
        log("本次刷：第 %d 关「%s」（%s）" % (pick, LEVELS[pick - 1]["boss"], LEVELS[pick - 1]["reward"]))
        entered = self._enter_picked_level(dev, pick)
        if not entered:
            log("没找到第 %d 关，回退到第一个「进入」按钮" % pick)
            if not self._tap_tpl(dev, "bounty_enter.png", [0.0, 0.82, 0.95, 1.0], 0.78):
                log("没认出「进入」按钮")
                dev.save_fail_shot("bounty_enter_btn")
                nav.back_to_main(dev)
                return False

        reward = LEVELS[pick - 1]["reward"]
        if allow_reward and reward in ("技能粉末", "砂糖结晶"):
            try:
                self._pick_least_reward(dev, reward)
            except Exception as e:
                log("悬赏金自选异常，按默认悬赏金继续：%s" % e)

        sf = self._start_fight(dev)
        if sf == "boughtout":
            log("今日悬赏次数已全部买完 → 结束")
            self._leave_bounty(dev)
            return True
        if sf == "noticket":
            log("次数用完且未勾选买票 → 今日结束")
            self._leave_bounty(dev)
            return True
        if not sf:
            dev.save_fail_shot("bounty_fight")
            nav.back_to_main(dev)
            return False

        fought = 0
        tickets = left
        # ★ 2026-12-23：悬赏今天占了整轮 1/3~1/2 时间（16416 521s / 16448 849s），
        #   把后面的任务全挤掉。加可配置预算（场次 / 分钟，0 = 不限），到点收工。
        try:
            max_fights = int(settings.get("bounty_max_fights", 6) or 0)
        except Exception:
            max_fights = 6
        try:
            max_min = float(settings.get("bounty_max_minutes", 7) or 0)
        except Exception:
            max_min = 7
        t_start = time.time()
        for _ in range(40):
            if max_fights > 0 and fought >= max_fights:
                log("本次悬赏已打 %d 场（达到上限 %d 场）→ 收工，剩余 %s 张票下次再打"
                    % (fought, max_fights, "?" if tickets < 0 else tickets))
                break
            if max_min > 0 and time.time() - t_start >= max_min * 60:
                log("本次悬赏已用时 %.1f 分钟（达到上限 %.0f 分钟）→ 收工，剩余 %s 张票下次再打"
                    % ((time.time() - t_start) / 60.0, max_min,
                       "?" if tickets < 0 else tickets))
                break
            # ★ 2026-12-24：16416/16448 实机两次战斗都打了约 3 分 15 秒才出「胜利」
            #   横幅，旧值 200s 刚好卡在边界 → 判失败、白耗 10 分钟重试。放宽到 280s，
            #   总预算仍由 bounty_max_minutes=7 兜住，不会无限等。
            sp = self._wait_settle(dev, 280)
            if sp is None:
                log("等结算超时，停手（不标记完成，下次轮询再试）")
                dev.save_fail_shot("bounty_settle")
                return False
            if sp.get("buyNo"):
                log("出现补充票弹窗且未勾选买票 → 结束任务")
                break
            if sp.get("tickets", -1) >= 0:
                tickets = sp["tickets"]
            fought += 1
            log("第 %d 场结束，剩余次数 %s" % (fought, "?" if tickets < 0 else tickets))

            if not sp.get("again"):
                if buy_diamond:
                    log("结算页没有「再一次」→ 勾选了钻石买票，回准备页补充次数")
                    if self._try_buy_from_prep(dev):
                        continue
                else:
                    log("结算页没有「再一次」，次数已用完（未勾选买票）→ 退出")
                break
            if tickets > 0 or tickets < 0:
                again = sp["again"]
                dev.tap(again["cx"], again["cy"], "OCR:再一次")
                dev.sleep(3.0)
                continue
            if not buy_diamond:
                log("次数用完，未勾选钻石买票 → 退出")
                break
            log("次数用完，勾选钻石买票 → 点「再一次」尝试买票")
            again = sp["again"]
            dev.tap(again["cx"], again["cy"], "OCR:再一次")
            dev.sleep(2.5)
            if not self._buy_ticket(dev):
                log("买不了票（钻石不足/次数上限）→ 退出")
                break
            log("买票成功 → 继续刷")
            im2 = dev.cap()
            need_start = False
            if im2 is not None:
                try:
                    for it in ocr.read_text(im2):
                        if "准备战斗" in it["text"] or "战斗开始" in it["text"]:
                            need_start = True
                except Exception:
                    pass
            if need_start:
                self._start_fight(dev)
            dev.sleep(3.0)

        log("每日悬赏结束，共打 %d 场" % fought)
        self._leave_bounty(dev)
        return True
