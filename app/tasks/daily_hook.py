# -*- coding: utf-8 -*-
"""绿钩日常（移植 APK 功能/绿钩日常.js）。

主界面左下角「白圆底 + 大绿勾」气泡 = 温泉/喷泉的奖励已经送回王国。
点它当场弹「已获得」结算层（钻石 / 金币 / 爱心），点完气泡消失。
也可能是喷泉的「领取奖励」界面，那就先领完再回主界面。

没有绿钩 = 没有可领的奖励，直接跳过。
★ 2026-12-05 用户要求：所有点击必须有模板 / OCR 依据，认不出就不点。
"""
from .base import Task
from ..core import features as FEAT, nav, ocr, vision as V

HOOK_BOX = [0.060, 0.730, 0.175, 0.875]
HOOK_THR = 0.80
ADV_BOX = [0.815, 0.855, 0.975, 0.975]


class DailyHookTask(Task):
    key = "daily_hook"
    label = "绿钩日常"
    daily = False

    @staticmethod
    def _in_main(img):
        return V.find_tpl(img, "btn_adv.png", ADV_BOX, 0.85) >= 0.85

    @staticmethod
    def _find(img):
        return V.find_tpl_pos(img, "daily_hook.png", HOOK_BOX, HOOK_THR)

    @staticmethod
    def _find_claim(img):
        """找「领取奖励 / 一键领取」按钮（喷泉收完的结算界面）。"""
        try:
            for it in ocr.read_text(img):
                t = (it.get("text") or "").replace(" ", "")
                if "领取奖励" in t or "一键领取" in t:
                    return {"x": it["cx"], "y": it["cy"], "text": t}
                if "领取" in t and "已领取" not in t and "领取记录" not in t:
                    return {"x": it["cx"], "y": it["cy"], "text": t}
        except Exception:
            pass
        return None

    def _collect(self, dev, max_n=8):
        """连收领奖/结算层：优先「领取奖励」，其次「点击继续」；都不认就不点。"""
        log = dev.log
        layers = 0
        for _ in range(max_n or 8):
            img = dev.cap()
            if img is None:
                break
            if self._in_main(img):
                break
            claim = self._find_claim(img)
            if claim:
                log("绿钩：识别到「%s」→ 点领取 @(%.3f,%.3f)"
                    % (claim["text"], claim["x"], claim["y"]))
                dev.tap(claim["x"], claim["y"], "OCR:" + claim["text"])
                layers += 1
                dev.sleep(1.6)
                continue
            if nav.dismiss_exit_dialog(dev, img, log):
                layers += 1
                dev.sleep(1.0)
                continue
            if nav.tap_continue(dev, img):
                layers += 1
                dev.sleep(1.2)
                continue
            log("绿钩：结算层认不出「领取奖励 / 点击继续」→ 不点")
            break
        return layers

    def run(self, dev):
        log = dev.log
        if not FEAT.on("daily_hook", "claim"):
            log("绿钩日常：领取绿钩奖励未勾选 → 跳过")
            return True
        # 玩家可能正停在喷泉「领取奖励」界面（上一轮点绿钩后没领到）
        pre = dev.cap()
        pre_claim = self._find_claim(pre) if pre is not None else None
        if pre_claim:
            log("绿钩：当前就在领奖界面（%s）→ 先领完再继续" % pre_claim["text"])
            n0 = self._collect(dev, 8)
            log("绿钩：领奖界面收了 %d 层" % n0)

        if not nav.back_to_main(dev, log=log):
            log("绿钩：回不到主界面")
            return False
        dev.sleep(1.0)

        img = dev.cap()
        if img is None:
            return False
        p = self._find(img)
        if p["score"] < HOOK_THR:
            # ★ 2026-12-06：没有绿钩 = 温泉/喷泉奖励已领完，是正常空状态，
            #   算任务完成（跳过），不要标成「未完成」误报失败。
            log("绿钩：主界面左下没有（分 %.2f），没有可领的奖励 → 跳过" % p["score"])
            return True

        log("绿钩：命中 %.2f @(%.3f,%.3f) → 点开领奖"
            % (p["score"], p["cx"], p["cy"]))
        dev.tap(p["cx"], p["cy"], "模板:daily_hook")
        dev.sleep(2.2)

        layers = self._collect(dev, 8)
        if layers:
            log("绿钩：收掉 %d 层奖励结算" % layers)

        if not nav.back_to_main(dev, log=log):
            log("绿钩：领完回不到主界面")
            return False
        log("绿钩：领取完成，已回主界面")
        return True

    def quick_check(self, dev):
        """主界面快速检查：已经是主界面且左下角有绿钩才跑。"""
        img = dev.cap()
        if img is None:
            return False
        if not self._in_main(img):
            return False
        p = self._find(img)
        if p["score"] < HOOK_THR:
            return False
        dev.log("绿钩：回主界面发现绿钩 → 直接领取")
        return self.run(dev)
