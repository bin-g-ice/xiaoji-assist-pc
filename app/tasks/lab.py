# -*- coding: utf-8 -*-
"""糖糖地精研究室（移植 APK 功能/研究室.js）：
快速选择研究 → 自动选择研究 → 确认面板绿色「研究」→ 记录冷却。"""
from .base import Task
from ..core import cooldown as CD, features as FEAT, gamecfg, nav, ocr, vision as V

QUICK_BOX = [0.610, 0.780, 0.910, 0.880]
CONFIRM_BOX = [0.610, 0.780, 0.790, 0.930]


class LabTask(Task):
    key = "lab"
    label = "糖糖地精研究室"

    def __init__(self):
        cfg = gamecfg.screen("lab")
        self.T = cfg
        self.B = cfg.get("buttons", {})
        self.TPL = cfg.get("tpl", {})
        self.THR = cfg.get("tpl_thr", 0.82)

    def _hit(self, img, name, box, thr):
        return V.find_tpl(img, name, box, thr) >= thr

    def _confirm_open(self, img):
        if self._hit(img, self.TPL.get("confirm", "lab_research_btn.png"), CONFIRM_BOX, self.THR):
            return "绿色研究按钮"
        if V.find_tpl(img, "lab_auto_title.png", [0.30, 0.02, 0.75, 0.14], 0.85) >= 0.85:
            return "标题模板"
        try:
            for it in ocr.read_text(img, [0, 0, 1.0, 0.30]):
                if "自动选择研究" in it["text"]:
                    return "OCR 标题"
        except Exception:
            pass
        try:
            for it in ocr.read_text(img, [0, 0.70, 1.0, 1.0]):
                if "所需材料" in it["text"] and it["cy"] > 0.72:
                    return "OCR 所需材料"
        except Exception:
            pass
        return ""

    def _close_panels(self, dev):
        b = self.B
        img = dev.cap()
        if img is not None and self._hit(img, self.TPL.get("confirm", "lab_research_btn.png"),
                                         CONFIRM_BOX, self.THR):
            pt = b.get("confirm_x", [0.77, 0.082])
            dev.tap(pt[0], pt[1], "图色:关闭确认面板")
            dev.sleep(1.0)
        img = dev.cap()
        if img is not None and self._hit(img, self.TPL.get("quick", "lab_auto_pick.png"),
                                         QUICK_BOX, self.THR):
            pt = b.get("quick_x", [0.948, 0.077])
            dev.tap(pt[0], pt[1], "图色:关闭快速选择面板")
            dev.sleep(1.0)

    def _enter_lab(self, dev, log):
        """王国活动 → 糖糖地精研究室（含重试一次）。返回 (bool, ok_img)。"""
        if not nav.back_to_main(dev, 8):
            return False
        eimg = dev.cap()
        ep = nav.tap_kingdom_event(dev, eimg) if eimg is not None else None
        if eimg is not None and not ep:
            dev.save_fail_shot("lab_kingdom_entry", eimg)
        if not ep:
            log("没认出「王国活动」入口，跳过")
            nav.back_to_main(dev)
            return False
        dev.sleep(2.2)
        nav.tap_activity_entry(dev, ["糖糖地精研究室", "地精研究室", "研究室"], None)
        dev.sleep(2.6)
        nav.settle_done(dev, 3)

        # 「研究完成」结算层：底部放大 OCR 兜底
        rimg = dev.cap()
        if rimg is not None:
            done_word = None
            try:
                for it in ocr.read_text(rimg, [0.30, 0.86, 0.70, 1.0], scale=2):
                    if "点击完成" in it["text"] or "点击继续" in it["text"]:
                        done_word = it
                        break
            except Exception:
                pass
            if done_word:
                log("「研究完成」结算层 → 点「点击完成」(放大 OCR) @(%.3f,%.3f)"
                    % (done_word["cx"], done_word["cy"]))
                dev.tap(done_word["cx"], done_word["cy"], "OCR:点击完成")
                dev.sleep(1.5)
                nav.settle_done(dev, 2)

        abox = [0.005, 0.010, 0.320, 0.105]
        for a in self.T.get("anchors", []):
            if a.get("name") == "lab_title":
                abox = a.get("box", abox)
                break
        img = dev.cap()
        ok = img is not None and V.find_tpl(img, "lab_title.png", abox, 0.85) >= 0.85
        if not ok:
            log("没进到糖糖地精研究室，重试一次入口")
            dev.save_fail_shot("lab_enter")
            if nav.back_to_main(dev, 6):
                e2 = dev.cap()
                p2 = nav.tap_kingdom_event(dev, e2) if e2 is not None else None
                if p2:
                    dev.sleep(2.2)
                    lab_pt = gamecfg.screen("kingdom_activity").get("buttons", {}).get("lab")
                    nav.tap_activity_entry(dev, ["糖糖地精研究室", "地精研究室", "研究室"], lab_pt)
                    dev.sleep(2.6)
                    nav.settle_done(dev, 3)
                    img = dev.cap()
                    ok = img is not None and V.find_tpl(img, "lab_title.png", abox, 0.85) >= 0.85
        if not ok:
            log("还是没进到糖糖地精研究室，跳过")
            nav.back_to_main(dev)
            return False
        return True

    def run(self, dev):
        log = dev.log
        if not FEAT.on("lab", "research"):
            log("糖糖地精研究室：自动研究未勾选 → 跳过")
            return True
        cd = CD.Cooldown(dev.serial)
        if not cd.ready("lab"):
            log("研究室还在研究中（%s后完成），跳过" % CD.fmt(cd.left_ms("lab")))
            return True

        if not self._enter_lab(dev, log):
            return False

        # 空闲判定：模板 + OCR（队列空不读时间）
        busy_img = dev.cap()
        lab_idle = False
        if busy_img is not None:
            if V.find_tpl(busy_img, "lab_no_research.png", [0.02, 0.10, 0.40, 0.25], 0.80) >= 0.80:
                lab_idle = True
            if not lab_idle:
                try:
                    for it in ocr.read_text(busy_img):
                        if "没有进行中" in it["text"]:
                            lab_idle = True
                            break
                except Exception:
                    pass
        sec_busy = 0
        if busy_img is not None and not lab_idle:
            try:
                sec_busy = CD.shortest_from_ocr(ocr.read_text(busy_img), None, 0.0, 0.25)
            except Exception:
                sec_busy = 0
            try:
                z_sec = CD.shortest_from_ocr(
                    ocr.read_text(busy_img, [0.08, 0.03, 0.95, 0.25], scale=2), None, 0.0, 0.25)
                pick = CD.pick_timer(sec_busy, z_sec)
                if pick > 0 and pick != sec_busy:
                    log("研究剩余时间修正：%s → %s" %
                        (CD.fmt(sec_busy * 1000) if sec_busy > 0 else "读不出", CD.fmt(pick * 1000)))
                sec_busy = pick
            except Exception:
                pass
        if lab_idle:
            log("研究室空闲（没有进行中的研究）→ 直接去选研究")
        if sec_busy > 0:
            sec_busy = min(sec_busy, 7 * 86400)
            cd.set_sec("lab", sec_busy)
            log("研究室正在研究，剩余 %s，到点再来" % CD.fmt(sec_busy * 1000))
            nav.back_to_main(dev)
            return True

        try:
            # ① 快速选择研究（不消耗）
            b = self.B
            quick_pt = b.get("quick_btn", [0.1, 0.945])
            dev.tap(quick_pt[0], quick_pt[1], "图色:快速选择研究")
            dev.sleep(1.8)
            img = dev.cap()
            q = img is not None and self._hit(img, self.TPL.get("quick", "lab_auto_pick.png"),
                                              QUICK_BOX, self.THR)
            if not q:
                if img is not None:
                    dev.save_fail_shot("lab_quick_missing", img)
                log("「快速选择研究」面板没打开 → 重试一次")
                dev.tap(quick_pt[0], quick_pt[1], "图色:快速选择研究")
                dev.sleep(2.2)
                img = dev.cap()
                q = img is not None and self._hit(img, self.TPL.get("quick", "lab_auto_pick.png"),
                                                  QUICK_BOX, self.THR)
                if not q:
                    log("「快速选择研究」重试后仍没打开，本轮未完成")
                    return False
                log("重试后打开「快速选择研究」")
            log("打开快速选择研究（类型=全部 / 高级研究优先，保持默认）")

            # ② 自动选择研究（不消耗，只弹确认面板）
            aimg = dev.cap()
            ap = None
            if aimg is not None:
                ap = V.find_tpl_pos(aimg, self.TPL.get("quick", "lab_auto_pick.png"),
                                    QUICK_BOX, self.THR)
                if ap["score"] < self.THR:
                    ap = None
                if not ap:
                    try:
                        for it in ocr.read_text(aimg):
                            if "自动选择" in it["text"]:
                                ap = {"cx": it["cx"], "cy": it["cy"], "score": 1}
                                break
                    except Exception:
                        pass
            auto_pt = b.get("auto_pick", [0.758, 0.828])
            ax = ap["cx"] if ap else auto_pt[0]
            ay = ap["cy"] if ap else auto_pt[1]
            how = ("OCR 文字" if ap and ap["score"] >= 1 else
                   ("模板 %.2f" % ap["score"] if ap else "配置坐标兜底"))
            log("点「自动选择研究」（%s）@(%.3f,%.3f)" % (how, ax, ay))
            dev.tap(ax, ay, "模板:自动选择研究" if ap else "图色:自动选择研究")
            # ★ 2026-12-27：固定等 2s 偶发确认面板尚未弹出；短轮询最多 3s
            img = None
            c_how = ""
            for _ in range(5):
                dev.sleep(0.6)
                img = dev.cap()
                c_how = self._confirm_open(img) if img is not None else ""
                if c_how:
                    break
            research_pt = b.get("research", [0.7, 0.855])
            g = V.greenness(img, research_pt[0], research_pt[1], 0.030, 0.025) if img is not None else 0
            if not c_how and img is not None:
                queue_empty = False
                try:
                    for it in ocr.read_text(img):
                        if "没有进行中的研究" in it["text"] or "没有可研究" in it["text"]:
                            queue_empty = True
                            break
                except Exception:
                    pass
                if queue_empty:
                    # ★ 2026-12-27：截图实为「快速选择研究」弹窗本身，候选清单 0/2，
                    #   属正常无可研究项目（任务仍判完成），不再存失败现场图污染分析。
                    log("快速选择清单无可选项（0/2 没有进行中的研究）→ 正常跳过")
                else:
                    dev.save_fail_shot("lab_confirm_missing", img)
            if not c_how:
                log("快速选择未弹确认面板（无可研究项目 / 材料不足）→ 本轮跳过")
                return True
            if c_how != "绿色研究按钮":
                log("确认面板已打开（%s 命中）" % c_how)
            if g < self.T.get("btn_green", 25):
                gimg = dev.cap()
                if gimg is not None:
                    dev.save_fail_shot("lab_btn_gray", gimg)
                log("「研究」按钮是灰的（绿度 %d），本轮未完成" % round(g))
                return False

            # ③ 绿色「研究」—— 唯一消耗点
            log("确认面板就绪（绿度 %d），点研究启动 1 项" % round(g))
            dev.tap(research_pt[0], research_pt[1], "图色:研究按钮")
            dev.sleep(2.5)

            # ④ 收结算，读剩余时间记冷却
            nav.settle_done(dev, 3)
            lim = dev.cap()
            sec_l = 0
            if lim is not None:
                try:
                    sec_l = CD.shortest_from_ocr(ocr.read_text(lim), None, 0.0, 0.55)
                    z_l = CD.shortest_from_ocr(
                        ocr.read_text(lim, [0.08, 0.03, 0.95, 0.60], scale=2), None, 0.0, 0.60)
                    pick = CD.pick_timer(sec_l, z_l)
                    if pick > 0 and pick != sec_l:
                        log("研究完成时间修正：%s → %s" %
                            (CD.fmt(sec_l * 1000) if sec_l > 0 else "读不出", CD.fmt(pick * 1000)))
                    sec_l = pick
                except Exception:
                    pass
            if sec_l > 0:
                cd.set_sec("lab", sec_l)
                log("研究完成倒计时：%s，到点再来" % CD.fmt(sec_l * 1000))
            else:
                cd.clear("lab")
            log("本轮启动 1 项研究（不加速）")
        finally:
            self._close_panels(dev)
            nav.back_to_main(dev)
        return True
