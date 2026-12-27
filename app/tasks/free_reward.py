# -*- coding: utf-8 -*-
"""领取每日免费奖励（移植 APK 功能/免费奖励.js）。

主界面底部「扭蛋」→ 左侧「免费奖励」tab（OCR 优先/模板兜底/下滑）
→ 绿色「领取免费奖励」→「已获得」结算层 → 回主界面。每天一次。
"""
import re

from .base import Task
from ..core import features as FEAT, nav, ocr, vision as V

GACHA_BOX = [0.470, 0.860, 0.610, 1.000]
FREE_BOX = [0.000, 0.580, 0.120, 0.980]
CLAIM_BOX = [0.700, 0.800, 1.000, 1.000]
FREE_TPLS = ["gacha_free_tab2.png", "gacha_free_tab.png"]


class FreeRewardTask(Task):
    key = "freereward"
    label = "领取免费奖励"
    daily = True

    def _scroll_tabs(self, dev):
        dev.adb.swipe_px(int(0.040 * dev.w), int(0.780 * dev.h),
                         int(0.040 * dev.w), int(0.460 * dev.h), 400)
        dev.sleep(0.9)

    def run(self, dev):
        log = dev.log
        if not FEAT.on("freereward", "claim"):
            log("领取免费奖励：未勾选 → 跳过")
            return True
        nav.back_to_main(dev, 8)
        dev.sleep(0.8)

        # ① 主界面底部「扭蛋」
        img = dev.cap()
        if img is None:
            return False
        g = V.find_tpl_pos(img, "gacha_entry.png", GACHA_BOX, 0.80)
        if g["score"] < 0.80:
            log("找不到底部「扭蛋」入口（分%.2f）" % g["score"])
            dev.save_fail_shot("gacha_entry", img)
            return False
        log("点「扭蛋」入口(%.2f) @(%.3f,%.3f)" % (g["score"], g["cx"], g["cy"]))
        dev.tap(g["cx"], g["cy"], "模板:扭蛋入口")
        dev.sleep(2.2)

        # ② 左侧「免费奖励」tab
        tab_ok = False
        for i in range(4):
            im = dev.cap()
            if im is None:
                break
            pt = None
            try:
                for it in ocr.read_text(im, [0.00, 0.55, 0.12, 0.98]):
                    tx = it["text"]
                    if ("免费奖励" in tx or
                            ("免费" in tx and it["cx"] < 0.12 and it["cy"] > 0.78)):
                        pt = {"cx": it["cx"], "cy": it["cy"]}
                        break
            except Exception:
                pass
            tpl_score = 0.0
            if not pt:
                for name in FREE_TPLS:
                    t = V.find_tpl_pos(im, name, FREE_BOX, 0.72)
                    tpl_score = max(tpl_score, t["score"])
                    if t["score"] >= 0.72:
                        pt = {"cx": t["cx"], "cy": t["cy"]}
                        log("「免费奖励」tab 模板 %s 兜底(%.2f)" % (name, t["score"]))
                        break
            if pt:
                log("点左侧「免费奖励」tab @(%.3f,%.3f)" % (pt["cx"], pt["cy"]))
                dev.tap(pt["cx"], pt["cy"], "OCR:免费奖励tab")
                tab_ok = True
                dev.sleep(2.0)
                break
            if i < 3:
                log("左侧没看到「免费奖励」（模板%.2f）→ 列表下滑" % tpl_score)
                self._scroll_tabs(dev)
        if not tab_ok:
            log("找不到「免费奖励」tab，退出")
            dev.save_fail_shot("gacha_tab")
            nav.back_to_main(dev, 6)
            return False

        # ③ 按钮状态：亮绿=可领；灰按钮/倒计时=今天已领
        claimed = False
        already = False
        timer_text = ""
        for _ in range(3):
            im2 = dev.cap()
            if im2 is None:
                break
            c = V.find_tpl_pos(im2, "gacha_free_claim.png", CLAIM_BOX, 0.80)
            green = V.greenness(im2, 0.893, 0.897, 0.085, 0.035)
            tm = ""
            try:
                for it in ocr.read_text(im2, [0.78, 0.84, 1.00, 1.00]):
                    if re.search(r"\d{1,2}[:：]\d{2}[:：]\d{2}", it["text"]):
                        tm = it["text"]
                        break
            except Exception:
                pass
            if green >= 25:
                cx = c["cx"] if c["score"] >= 0.80 else 0.893
                cy = c["cy"] if c["score"] >= 0.80 else 0.897
                log("绿色「领取免费奖励」在（绿度 %d，模板 %.2f）@(%.3f,%.3f)"
                    % (round(green), c["score"], cx, cy))
                dev.tap(cx, cy, "图色:绿色领取免费奖励")
                claimed = True
                dev.sleep(2.0)
                break
            if tm or c["score"] >= 0.60:
                already = True
                timer_text = tm
                log("识别到「已领取」界面" +
                    ("（距第二天刷新 %s）" % tm if tm else "（领取按钮已变灰）"))
                break
            log("领取按钮状态不明（绿度 %d 模板 %.2f）" % (round(green), c["score"]))
            dev.sleep(1.0)

        if claimed:
            nav.settle_done(dev, 3)
            log("免费奖励已领取并收掉结算层")
        elif already:
            log("今天已领过免费奖励" + ("（倒计时 %s）" % timer_text if timer_text else "") + "，明天再来")
        else:
            log("既没看到绿色领取按钮，也没识别到已领取界面 → 本次不标记，稍后再试")
            dev.save_fail_shot("gacha_claim")
            nav.back_to_main(dev, 6)
            return False

        nav.back_to_main(dev, 8)
        return True
