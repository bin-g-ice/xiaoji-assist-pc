# -*- coding: utf-8 -*-
"""王国通行证（移植 APK 功能/王国通行证.js）：每天一次。
右侧入口 → 每日签到三选一（默认金面团）→ 三页签「全部领取」→
右上「领取所有奖励」→ 退出。"""
from .base import Task
from ..core import features as FEAT, nav, ocr, settings, vision as V

ENTRY_BOX = [0.900, 0.170, 1.000, 0.330]
TITLE_BOX = [0.380, 0.280, 0.620, 0.400]
DAILY_CLAIM_BOX = [0.400, 0.600, 0.600, 0.720]
CLAIM_ALL_BOX = [0.800, 0.250, 1.000, 0.380]
TAB_CLAIM_BOX = [0.830, 0.920, 1.000, 1.000]
TABS_BOX = [0.300, 0.900, 0.720, 1.000]

CHOICE_PT = {1: [0.397, 0.520], 2: [0.500, 0.520], 3: [0.603, 0.520]}
CHOICE_NAME = {1: "水晶", 2: "彩虹方块", 3: "金面团"}
TABS = [
    {"name": "每日任务", "x": 0.375},
    {"name": "每周任务", "x": 0.505},
    {"name": "每季任务", "x": 0.632},
]


class PassTask(Task):
    key = "pass"
    label = "王国通行证"
    daily = True

    def _choice(self):
        try:
            v = int(settings.get("pass_choice", 3))
            if 1 <= v <= 3:
                return v
        except Exception:
            pass
        return 3

    def _daily_popup_open(self, img):
        if V.find_tpl(img, "pass_daily_title.png", TITLE_BOX, 0.78) >= 0.78:
            return True
        if V.find_tpl(img, "pass_daily_claim.png", DAILY_CLAIM_BOX, 0.78) >= 0.78:
            return True
        try:
            for it in ocr.read_text(img, [0.35, 0.30, 0.65, 0.42]):
                if "每日签到奖励" in it["text"]:
                    return True
        except Exception:
            pass
        return False

    def _in_pass(self, img):
        if V.find_tpl(img, "pass_claim_all.png", CLAIM_ALL_BOX, 0.76) >= 0.76:
            return True
        if V.find_tpl(img, "pass_tab_claim.png", TAB_CLAIM_BOX, 0.76) >= 0.76:
            return True
        try:
            for it in ocr.read_text(img, TABS_BOX):
                if any(w in it["text"] for w in ("每日任务", "每周任务", "每季任务")):
                    return True
        except Exception:
            pass
        return False

    def _handle_daily_popup(self, dev):
        log = dev.log
        im = dev.cap()
        if im is None or not self._daily_popup_open(im):
            return False
        choice = self._choice()
        pt = CHOICE_PT[choice]
        log("每日签到弹窗 → 选择「%s」(第 %d 项) @(%.3f,%.3f)"
            % (CHOICE_NAME[choice], choice, pt[0], pt[1]))
        dev.tap(pt[0], pt[1], "图色:签到选项" + CHOICE_NAME[choice])
        dev.sleep(0.8)

        im2 = dev.cap()
        c = V.find_tpl_pos(im2, "pass_daily_claim.png", DAILY_CLAIM_BOX, 0.78) \
            if im2 is not None else {"score": 0, "cx": 0, "cy": 0}
        cx = c["cx"] if c["score"] >= 0.78 else 0.500
        cy = c["cy"] if c["score"] >= 0.78 else 0.666
        log("签到 → 点「领取奖励」(模板 %.2f) @(%.3f,%.3f)" % (c["score"], cx, cy))
        dev.tap(cx, cy, "模板:签到领取奖励")
        dev.sleep(2.0)
        nav.settle_done(dev, 4)
        return True

    def _claim_all_rewards(self, dev):
        log = dev.log
        for _ in range(3):
            im = dev.cap()
            if im is None:
                break
            ca = V.find_tpl_pos(im, "pass_claim_all.png", CLAIM_ALL_BOX, 0.76)
            gr = V.greenness(im, ca["cx"], ca["cy"], 0.060, 0.030) if ca["score"] >= 0.76 else 0
            if ca["score"] < 0.76 or gr < 25:
                log("「领取所有奖励」不在或已灰（模板 %.2f 绿度 %d）"
                    % (ca["score"], round(gr)))
                return
            log("点「领取所有奖励」(模板 %.2f 绿度 %d) @(%.3f,%.3f)"
                % (ca["score"], round(gr), ca["cx"], ca["cy"]))
            dev.tap(ca["cx"], ca["cy"], "模板:领取所有奖励")
            dev.sleep(2.0)
            nav.settle_done(dev, 4)

    @staticmethod
    def _tap_tab(dev, tab):
        log = dev.log
        im = dev.cap()
        hit = None
        if im is not None:
            try:
                for it in ocr.read_text(im, TABS_BOX):
                    t = it["text"]
                    if tab["name"] in t or (len(t) >= 2 and t in tab["name"]):
                        hit = it
                        break
            except Exception:
                pass
        if hit:
            log("切页签「%s」@(%.3f,%.3f)" % (tab["name"], hit["cx"], hit["cy"]))
            dev.tap(hit["cx"], hit["cy"], "OCR:" + tab["name"] + "页签")
        else:
            log("页签文字未读出 → 固定点「%s」@(%.3f,0.952)" % (tab["name"], tab["x"]))
            dev.tap(tab["x"], 0.952, "图色:" + tab["name"] + "页签")
        dev.sleep(1.4)

    def _claim_tab_rewards(self, dev, tab_name):
        log = dev.log
        for _ in range(2):
            im = dev.cap()
            if im is None:
                break
            tc = V.find_tpl_pos(im, "pass_tab_claim.png", TAB_CLAIM_BOX, 0.76)
            gr = V.greenness(im, tc["cx"], tc["cy"], 0.060, 0.030) if tc["score"] >= 0.76 else 0
            if tc["score"] < 0.76 or gr < 25:
                log("%s：「全部领取」不在或已灰（模板 %.2f 绿度 %d）→ 该页没有可领"
                    % (tab_name, tc["score"], round(gr)))
                return
            log("%s：点「全部领取」(模板 %.2f 绿度 %d) @(%.3f,%.3f)"
                % (tab_name, tc["score"], round(gr), tc["cx"], tc["cy"]))
            dev.tap(tc["cx"], tc["cy"], "模板:全部领取")
            dev.sleep(2.0)
            nav.settle_done(dev, 4)

    def run(self, dev):
        log = dev.log
        allow_daily = FEAT.on("pass", "daily")
        allow_all = FEAT.on("pass", "claim_all")
        allow_tabs = FEAT.on("pass", "tabs")
        if not (allow_daily or allow_all or allow_tabs):
            log("王国通行证：所有子功能均未勾选 → 跳过")
            return True
        nav.back_to_main(dev, 8)
        dev.sleep(0.6)

        img = dev.cap()
        if img is None:
            return False
        g = {"score": 0, "cx": 0, "cy": 0}
        for name in ("pass_entry.png", "pass_entry2.png"):
            gp = V.find_tpl_pos(img, name, ENTRY_BOX, 0.80)
            if gp["score"] >= 0.80 and gp["score"] > g["score"]:
                g = gp
                g["tpl"] = name
        if g["score"] < 0.80:
            # OCR 兜底：赛季皮肤换样式后模板 0.00，但右侧「王国通行证」文字稳定
            try:
                for it in ocr.read_text(img, [0.84, 0.10, 1.0, 0.42]):
                    t = it["text"]
                    if "王国通行证" in t and it["cx"] > 0.80 and 0.15 < it["cy"] < 0.36:
                        g = {"score": 1, "cx": it["cx"], "cy": it["cy"], "tpl": "OCR入口"}
                        break
            except Exception:
                pass
        if g["score"] < 0.80:
            log("找不到右侧「王国通行证」入口（分%.2f）" % g["score"])
            dev.save_fail_shot("pass_entry")
            return False
        log("点「王国通行证」入口(%.2f %s) @(%.3f,%.3f)"
            % (g["score"], g.get("tpl", ""), g["cx"], g["cy"]))
        dev.tap(g["cx"], g["cy"], "模板:王国通行证入口")
        dev.sleep(2.2)

        ready = False
        for _ in range(6):
            im = dev.cap()
            if im is None:
                break
            ready = self._in_pass(im) or self._daily_popup_open(im)
            if ready:
                break
            dev.sleep(1.2)
        if not ready:
            log("没进到王国通行证界面")
            dev.save_fail_shot("pass_enter")
            nav.back_to_main(dev, 6)
            return False

        popup_n = 0
        if allow_daily:
            for _ in range(2):
                if not self._handle_daily_popup(dev):
                    break
                popup_n += 1
                dev.sleep(0.8)
            if popup_n == 0:
                log("没有每日签到弹窗（今天可能已领过）→ 继续任务奖励")
        else:
            pim = dev.cap()
            if pim is not None and self._daily_popup_open(pim):
                log("每日签到未勾选 → 不领签到弹窗，退出通行证")
                nav.back_to_main(dev, 6)
                return True

        if allow_all:
            self._claim_all_rewards(dev)
        if allow_tabs:
            for tab in TABS:
                self._tap_tab(dev, tab)
                self._claim_tab_rewards(dev, tab["name"])

        nav.back_to_main(dev, 8)
        log("王国通行证已完成（签到 %d 次 + 领取所有奖励 %s + 三页签 %s）"
            % (popup_n, "✓" if allow_all else "跳过", "✓" if allow_tabs else "跳过"))
        return True
