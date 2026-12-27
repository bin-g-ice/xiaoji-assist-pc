# -*- coding: utf-8 -*-
"""生产（移植 APK 功能/生产.js）：饼干活动 → 王国生产总览 → 一次填满。"""
from .base import Task
from ..core import features as FEAT, gamecfg, nav, ocr, vision as V

DIALOG_BRIGHT = 180
DIALOG_BOX = [0.31, 0.32, 0.69, 0.36]


class ProductionTask(Task):
    key = "production"
    label = "生产"

    def __init__(self):
        cfg = gamecfg.screen("production")
        self.B = cfg.get("buttons", {})

    def _in_production(self, img):
        anchors = gamecfg.screen("production").get("anchors", [])
        for a in anchors:
            if a.get("name") == "prod_title":
                if V.find_tpl(img, a.get("tpl", "prod_title.png"),
                              a.get("box", [0.015, 0.02, 0.285, 0.095]),
                              a.get("thr", 0.90)) >= 0.90:
                    return True
                break
        try:
            for it in ocr.read_text(img, [0, 0, 1, 0.15]):
                if it["cy"] < 0.15 and "王国生产总览" in it["text"]:
                    return True
        except Exception:
            pass
        return False

    @staticmethod
    def _dialog_open(img):
        return V.box_bright(img, DIALOG_BOX) >= DIALOG_BRIGHT

    @staticmethod
    def _tap_tab_by_text(dev, img, word):
        """底部 tab OCR 定位点击：返回 hit / no_hit / no_text。"""
        if img is None:
            return "no_text"
        try:
            items = ocr.read_text(img, [0, 0.86, 1.0, 1.0])
        except Exception:
            return "no_text"
        hit = None
        for it in items:
            if word in it["text"]:
                hit = it
                break
        if not hit or hit["cx"] <= 0.02 or hit["cy"] <= 0.02:
            return "no_hit" if items else "no_text"
        dev.tap(hit["cx"], hit["cy"], "OCR:" + word)
        return "hit"

    def _enter_overview(self, dev):
        log = dev.log
        if not nav.back_to_main(dev, 8):
            log("回不到主界面，放弃")
            return False

        ep = None
        for attempt in range(1, 4):
            eimg = dev.cap()
            ep = nav.tap_cookie_event(dev, eimg) if eimg is not None else None
            if ep:
                break
            log("「饼干活动」入口模板未命中 (第 %d/3 次)" % attempt)
            if attempt < 3:
                nav.settle_done(dev, 2)
                if not nav.back_to_main(dev, 5):
                    dev.sleep(1.0)
                dev.sleep(1.2)
        if not ep:
            log("没认出「饼干活动」入口，放弃")
            dev.save_fail_shot("production_entry")
            nav.back_to_main(dev)
            return False
        dev.sleep(3.0)

        tab = self.B.get("tab_overview", [0.454, 0.942])
        for i in range(3):
            img = dev.cap()
            if img is None:
                return False
            if self._in_production(img):
                return True
            tr = self._tap_tab_by_text(dev, img, "王国生产总览")
            if tr == "hit":
                log("切到「王国生产总览」tab (%d)" % (i + 1))
                dev.sleep(1.8)
                continue
            if tr == "no_text":
                log("切到「王国生产总览」tab（OCR 不可用，用配置坐标）(%d)" % (i + 1))
                mi = dev.cap()
                on_main = nav.in_main(mi) if mi is not None else True
                if not on_main:
                    dev.tap(tab[0], tab[1], "图色:生产总览tab")
                    dev.sleep(1.8)
                    continue
            log("没看到「王国生产总览」tab → 重新点「饼干活动」入口 (%d/3)" % (i + 1))
            if not nav.back_to_main(dev, 4):
                dev.sleep(1.0)
            rimg = dev.cap()
            rep = nav.tap_cookie_event(dev, rimg) if rimg is not None else None
            if not rep:
                log("重试仍没认出「饼干活动」入口 → 放弃")
                break
            dev.sleep(2.5)
        img2 = dev.cap()
        return img2 is not None and self._in_production(img2)

    def run(self, dev):
        log = dev.log
        if not FEAT.on("production", "fill"):
            log("生产：一次填满未勾选 → 跳过")
            return True
        B = self.B
        if not self._enter_overview(dev):
            log("进不去生产总览")
            dev.save_fail_shot("production")
            cl = B.get("close", [0.968, 0.053])
            dev.tap(cl[0], cl[1], "图色:生产关闭")
            dev.sleep(1.2)
            nav.back_to_main(dev, 6)
            return False

        done = False
        try:
            for attempt in range(1, 3):
                log("点「一次填满」(%d/2)" % attempt)
                pre = dev.cap()
                fp = V.find_tpl_pos(pre, "prod_fill_all.png", [0.75, 0.78, 1.0, 0.95], 0.82) \
                    if pre is not None else {"score": 0, "cx": 0, "cy": 0}
                if fp["score"] >= 0.82:
                    log("模板命中「一次填满」(%.2f)" % fp["score"])
                    dev.tap(fp["cx"], fp["cy"], "模板:一次填满")
                else:
                    pt = B.get("fill_all", [0.894, 0.849])
                    dev.tap(pt[0], pt[1], "图色:一次填满")
                dev.sleep(1.8)

                img = dev.cap()
                opened = self._dialog_open(img) if img is not None else False
                dfp = V.find_tpl_pos(img, "prod_dlg_fill.png", [0.45, 0.72, 0.75, 0.90], 0.82) \
                    if img is not None else {"score": 0, "cx": 0, "cy": 0}
                if not opened:
                    log("没有出现设置框，可能已经直接排产了")
                    if attempt == 1:
                        continue
                    done = True
                    break

                if dfp["score"] >= 0.82:
                    log("模板命中设置框「一次填满」(%.2f)" % dfp["score"])
                    dev.tap(dfp["cx"], dfp["cy"], "模板:设置框一次填满")
                else:
                    pt = B.get("dlg_fill", [0.583, 0.795])
                    dev.tap(pt[0], pt[1], "图色:设置框一次填满")
                dev.sleep(3.2)

                img = dev.cap()
                still = self._dialog_open(img) if img is not None else False
                if still:
                    log("设置框还在，用 X 关掉")
                    cimg = dev.cap()
                    dxp = V.find_tpl_pos(cimg, "prod_dlg_close.png", [0.64, 0.10, 0.76, 0.20], 0.82) \
                        if cimg is not None else {"score": 0, "cx": 0, "cy": 0}
                    if dxp["score"] >= 0.82:
                        dev.tap(dxp["cx"], dxp["cy"], "模板:关闭设置框")
                    else:
                        pt = B.get("dlg_close", [0.701, 0.153])
                        dev.tap(pt[0], pt[1], "图色:关闭设置框")
                    dev.sleep(1.2)
                log("一次填满完成")
                done = True
                break
        except Exception as e:
            log("生产异常: %s" % e)
        finally:
            cl = B.get("close", [0.968, 0.053])
            dev.tap(cl[0], cl[1], "图色:生产关闭")
            dev.sleep(1.2)
            nav.back_to_main(dev, 6)
        return done
