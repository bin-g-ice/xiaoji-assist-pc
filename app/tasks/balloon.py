# -*- coding: utf-8 -*-
"""熊熊果冻热气球（移植 APK 功能/热气球.js）：
结算层 → 自动选择 → 探险开始 → 新区域确认 → 探险中记冷却。
禁止点取消/加速；退出只点右上 X。"""
import re

from .base import Task
from ..core import cooldown as CD, features as FEAT, gamecfg, nav, ocr, vision as V

THR = 0.85
SETTLE_TRIES = 6


class BalloonTask(Task):
    key = "balloon"
    label = "热气球"

    def __init__(self):
        cfg = gamecfg.screen("balloon")
        self.T = cfg
        self.B = cfg.get("buttons", {})
        self.ANCHORS = {a.get("name"): a.get("box") for a in cfg.get("anchors", [])}

    # ---------------- 按钮定位 ----------------
    @staticmethod
    def _word_btn(img, words, box):
        if img is None:
            return None
        bx0 = max(0.0, box[0] - 0.02)
        by0 = max(0.0, box[1] - 0.02)
        bx1 = min(1.0, box[2] + 0.02)
        by1 = min(1.0, box[3] + 0.02)
        try:
            items = ocr.read_text(img, [bx0, by0, bx1, by1])
        except Exception:
            return None
        best = None
        for it in items:
            if it["cx"] < box[0] or it["cx"] > box[2]:
                continue
            if it["cy"] < box[1] or it["cy"] > box[3]:
                continue
            for w in words:
                if w in it["text"] and (best is None or len(it["text"]) < len(best["text"])):
                    best = {"cx": it["cx"], "cy": it["cy"], "text": it["text"]}
        return best

    def _find_auto_btn(self, img):
        p = V.find_tpl_pos(img, "bal_auto_select.png", [0.22, 0.78, 0.62, 1.0], 0.82)
        if p["score"] >= 0.82:
            return {"cx": p["cx"], "cy": p["cy"], "text": "模板自动选择", "tpl": True}
        return self._word_btn(img, ["自动选择", "自动派遣"], [0.22, 0.78, 0.62, 1.0])

    def _find_start_btn(self, img):
        p = V.find_tpl_pos(img, "bal_start_btn.png", [0.60, 0.78, 1.0, 1.0], 0.82)
        if p["score"] >= 0.82:
            return {"cx": p["cx"], "cy": p["cy"], "text": "模板探险开始", "tpl": True}
        return self._word_btn(img, ["探险开始", "开始探险"], [0.60, 0.78, 1.0, 1.0])

    def _clear_storage_dialog(self, dev, img):
        p = V.find_tpl_pos(img, "bal_storage_confirm.png", [0.25, 0.50, 0.85, 0.92], 0.82)
        if p["score"] >= 0.82:
            dev.log("保管所栏位不足 → 点弹窗「探险开始」继续")
            dev.tap(p["cx"], p["cy"], "模板:保管所弹窗探险开始")
            dev.sleep(1.5)
            return True
        return False

    @staticmethod
    def _limit_reached(img):
        try:
            joined = re.sub(r"\s+", "", "".join(it["text"] for it in ocr.read_text(img)))
            if "探险次数" in joined and ("用完" in joined or "已用完" in joined):
                return True
            if re.search(r"每日可探险次数[（(]?0\s*/\s*\d+", joined):
                return True
        except Exception:
            pass
        return False

    def _state(self, img):
        if V.find_tpl(img, "balloon_cancel_btn.png", [0.30, 0.78, 0.70, 0.99], 0.80) >= 0.80:
            return "exploring"
        if V.find_tpl(img, "balloon_settle_new.png", [0.20, 0.00, 0.80, 0.20], 0.80) >= 0.80:
            return "settle"
        if V.find_tpl(img, "bal_settle.png", self.ANCHORS.get("bal_settle") or [0.35, 0.02, 0.65, 0.15],
                      0.80) >= 0.80:
            return "settle"
        be = self.ANCHORS.get("bal_exploring")
        bt = self.ANCHORS.get("bal_title")
        if be and V.find_tpl(img, "bal_exploring.png", be, THR) >= THR:
            return "exploring"
        if bt and V.find_tpl(img, "bal_title.png", bt, THR) >= THR:
            return "ready"
        try:
            if (V.greenness(img, 0.47, 0.805, 0.030, 0.022) >= 25 or
                    V.greenness(img, 0.585, 0.790, 0.032, 0.024) >= 25 or
                    V.greenness(img, 0.585, 0.855, 0.032, 0.024) >= 25):
                return "exploring"
        except Exception:
            pass
        try:
            exploring = title = finish = False
            for it in ocr.read_text(img):
                t = it["text"]
                if any(w in t for w in ("探险中", "探险进行", "剩余时间", "预计到达",
                                        "到达时间", "取消热气球", "取消探险")):
                    exploring = True
                if it["cy"] < 0.15 and "热气球" in t:
                    title = True
                if it["cy"] < 0.25 and ("探险完成" in t or "探险大成功" in t):
                    finish = True
                if it["cy"] > 0.82 and "点击完成" in t:
                    finish = True
            if finish:
                return "settle"
            if exploring:
                return "exploring"
            if title:
                return "ready"
        except Exception:
            pass
        return "settle" if nav.is_modal(img) else "unknown"

    def _clear_late_settle(self, dev):
        im = dev.cap()
        if im is None:
            return False
        acted = nav.tap_continue(dev, im)
        if acted:
            dev.log("可派遣界面弹出结算层 → 已点掉，重试派遣")
            dev.sleep(1.6)
        return acted

    def _cd_settle_seconds(self, img):
        sec = CD.shortest_from_ocr(ocr.read_text(img), None, 0.0, 1.0) if img is not None else 0
        z = 0
        if img is not None:
            try:
                z = CD.shortest_from_ocr(ocr.read_text(img, [0.20, 0.15, 0.80, 0.80], scale=2), None, 0.0, 1.0)
            except Exception:
                z = 0
        pick = CD.pick_timer(sec, z)
        return pick

    def run(self, dev):
        log = dev.log
        allow_claim = FEAT.on("balloon", "claim")
        allow_dispatch = FEAT.on("balloon", "dispatch")
        if not (allow_claim or allow_dispatch):
            log("热气球：所有子功能均未勾选 → 跳过")
            return True
        B = self.B
        cd = CD.Cooldown(dev.serial)
        if not cd.ready("balloon"):
            log("热气球还在探险中（%s后结束），跳过" % CD.fmt(cd.left_ms("balloon")))
            return True

        if not nav.back_to_main(dev):
            log("回不到主界面，放弃")
            return False

        eimg = dev.cap()
        ep = nav.tap_kingdom_event(dev, eimg) if eimg is not None else None
        if eimg is not None and not ep:
            dev.save_fail_shot("balloon_kingdom_entry", eimg)
        if not ep:
            log("没认出「王国活动」入口，跳过")
            nav.back_to_main(dev)
            return False
        dev.sleep(2.2)
        pt = gamecfg.screen("kingdom_activity").get("buttons", {}).get("balloon")
        nav.tap_activity_entry(dev, ["热气球"], pt)
        dev.sleep(2.8)

        try:
            # 进界面先等延迟结算
            st = "unknown"
            for ws in range(4):
                dev.sleep(1.5)
                wimg = dev.cap()
                if wimg is None:
                    break
                st = self._state(wimg)
                if st == "settle":
                    log("进入后检测到结算层 → 先点掉（第 %d 次）" % (ws + 1))
                    self._clear_late_settle(dev)
                    continue
                if ws >= 1:
                    break
            img = dev.cap()
            if img is None:
                log("截不到画面，停手")
                return False
            st = self._state(img)
            for ur in range(6):
                if st != "unknown":
                    break
                if ur < 2:
                    log("热气球界面认不出 → 可能在加载，等 2 秒重试 (%d)" % (ur + 1))
                    dev.sleep(2.0)
                else:
                    # ★ 2026-12-20：重试中间态，别触发兜底失败截图
                    log("热气球界面暂未显示 → 可能在加载，先收结算层重试 (%d)" % (ur + 1))
                    nav.settle_done(dev, 1)
                    dev.sleep(1.2)
                    reimg = dev.cap()
                    if reimg is not None:
                        rep = nav.tap_kingdom_event(dev, reimg)
                        if rep:
                            dev.sleep(2.0)
                            nav.tap_activity_entry(dev, ["热气球"], pt)
                            dev.sleep(3.0)
                img = dev.cap()
                if img is None:
                    break
                st = self._state(img)
            if st == "unknown":
                log("认不出热气球界面（已重试 5 次），停手不点任何位置")
                dev.save_fail_shot("balloon_unknown")
                return False

            # ① 结算页：点掉收获展示
            if not allow_claim and st == "settle":
                log("领取探险奖励未勾选 → 不点结算层")
                return True
            for i in range(SETTLE_TRIES):
                if st != "settle":
                    break
                log("探险完成，点掉收获展示 (%d)" % (i + 1))
                acted = False
                im_s = dev.cap()
                if im_s is not None:
                    acted = nav.tap_continue(dev, im_s)
                if not acted:
                    # ★ 2026-12-05 用户：不要盲点。认不出「点击继续/完成」就不点
                    log("结算层认不出「点击继续/完成」→ 不点（第 %d 次）" % (i + 1))
                dev.sleep(1.6)
                img = dev.cap()
                if img is None:
                    log("截不到画面，停手")
                    return False
                st = self._state(img)
                if st == "unknown":
                    dev.save_fail_shot("balloon_settle_unknown", img)
                    log("结算层退完后认不出界面，停手不点")
                    return False
            if st == "settle":
                log("结算页一直没退干净，放弃")
                dev.save_fail_shot("balloon_settle")
                return False

            # ② 探险中：读剩余时间记冷却
            if st == "exploring":
                eim = dev.cap()
                sec = self._cd_settle_seconds(eim)
                if sec > 0:
                    cd.set_sec("balloon", sec)
                    log("正在探险中，剩余 %s，到点再来" % CD.fmt(sec * 1000))
                else:
                    log("正在探险中，剩余时间读不出，直接退出")
                return True

            # 次数用完
            lim_img = dev.cap()
            limited = lim_img is not None and self._limit_reached(lim_img)
            if limited:
                cimg = dev.cap()
                ok_btn = self._word_btn(cimg, ["确认", "确定"], [0.30, 0.55, 0.70, 0.90]) \
                    if cimg is not None else None
                if ok_btn:
                    log("热气球：今日探险次数已用完 → 点「%s」关闭提示" % ok_btn["text"])
                    dev.tap(ok_btn["cx"], ok_btn["cy"], "OCR:" + ok_btn["text"])
                    dev.sleep(1.0)
                else:
                    log("热气球：今日探险次数已用完（0/3）")
                cd.set_sec("balloon", 8 * 3600)
                return True

            # ③ 可派遣
            if not allow_dispatch:
                log("派遣新探险未勾选 → 不派遣")
                return True
            dispatched = False
            for d_try in range(3):
                if dispatched:
                    break
                log("可派遣 → 自动选择")
                aimg = dev.cap()
                if aimg is not None and self._clear_storage_dialog(dev, aimg):
                    dev.sleep(1.0)
                    aimg = dev.cap()
                ab = self._find_auto_btn(aimg) if aimg is not None else None
                if ab is None and aimg is not None:
                    dev.save_fail_shot("balloon_auto_missing", aimg)
                if ab is None:
                    log("没认出「自动选择」按钮 → 不盲点")
                    if self._clear_late_settle(dev):
                        continue
                    return False
                log("点「%s」@(%.3f,%.3f)" % (ab["text"], ab["cx"], ab["cy"]))
                dev.tap(ab["cx"], ab["cy"], "模板:自动选择" if ab.get("tpl") else "OCR:" + ab["text"])
                dev.sleep(1.6)

                log("→ 探险开始")
                simg = dev.cap()
                sb = self._find_start_btn(simg) if simg is not None else None
                can_start = False
                if simg is not None and sb:
                    if sb.get("tpl"):
                        can_start = True
                    else:
                        can_start = V.greenness(simg, sb["cx"], sb["cy"], 0.06, 0.035) >= 18
                        if not can_start:
                            can_start = V.blue_button(simg, [0.60, 0.82, 1.0, 1.0]) is not None
                if sb and not can_start:
                    log("「探险开始」按钮是灰的（饼干没配好）→ 再点一次「自动选择」")
                    aimg2 = dev.cap()
                    ab2 = self._find_auto_btn(aimg2) if aimg2 is not None else None
                    if ab2 is None:
                        if aimg2 is not None:
                            dev.save_fail_shot("balloon_auto_missing2", aimg2)
                        log("没认出「自动选择」按钮 → 本轮放弃派遣")
                        if self._clear_late_settle(dev):
                            continue
                        return False
                    dev.tap(ab2["cx"], ab2["cy"], "OCR:" + ab2["text"])
                    dev.sleep(2.0)
                    simg2 = dev.cap()
                    sb3 = self._find_start_btn(simg2) if simg2 is not None else None
                    ok_start = False
                    if simg2 is not None and sb3:
                        if sb3.get("tpl"):
                            ok_start = True
                        else:
                            ok_start = V.greenness(simg2, sb3["cx"], sb3["cy"], 0.06, 0.035) >= 18
                            if not ok_start:
                                ok_start = V.blue_button(simg2, [0.60, 0.82, 1.0, 1.0]) is not None
                    if not ok_start:
                        log("重新自动选择后「探险开始」仍是灰的 → 本轮放弃派遣")
                        if self._clear_late_settle(dev):
                            continue
                        return False
                    sb = sb3
                if not sb:
                    bimg = dev.cap()
                    bp = V.blue_button(bimg, [0.60, 0.82, 1.0, 1.0]) if bimg is not None else None
                    if bp:
                        sb = {"cx": bp["x"], "cy": bp["y"], "text": "蓝色按钮"}
                    else:
                        if bimg is not None:
                            dev.save_fail_shot("balloon_start_missing", bimg)
                if not sb:
                    log("没认出「探险开始」按钮 → 不盲点，本轮放弃派遣")
                    if self._clear_late_settle(dev):
                        continue
                    return False
                log("点「探险开始」(%s) @(%.3f,%.3f)" % (sb["text"], sb["cx"], sb["cy"]))
                dev.tap(sb["cx"], sb["cy"], "模板:探险开始" if sb.get("tpl") else "OCR:" + sb["text"])
                dev.sleep(2.0)
                dispatched = True
            if not dispatched:
                return False

            img = dev.cap()
            if img is not None and V.center_bright(img) > self.T.get("confirm_center_bright", 190):
                log("新区域提示 → 点确认保持当前区域")
                cf = B.get("confirm", [0.596, 0.706])
                dev.tap(cf[0], cf[1], "图色:新区域确认")
                dev.sleep(2.2)

            img = dev.cap()
            if img is not None and self._clear_storage_dialog(dev, img):
                dev.sleep(1.0)
                img = dev.cap()
            if img is None:
                return False
            st = self._state(img)

            waited = 0
            while st == "ready" and waited < 5:
                dev.sleep(2.0)
                waited += 1
                img = dev.cap()
                if img is None:
                    return False
                if self._clear_storage_dialog(dev, img):
                    img = dev.cap()
                    if img is None:
                        return False
                    st = self._state(img)
                    continue
                if self._limit_reached(img):
                    c2 = self._word_btn(img, ["确认", "确定"], [0.30, 0.55, 0.70, 0.90])
                    if c2:
                        log("热气球：弹「已用完今日探险次数」→ 点「%s」，明天再跑" % c2["text"])
                        dev.tap(c2["cx"], c2["cy"], "OCR:" + c2["text"])
                        dev.sleep(1.0)
                    else:
                        log("热气球：弹「已用完今日探险次数」→ 明天再跑")
                    cd.set_sec("balloon", 8 * 3600)
                    return True
                try:
                    for ci in ocr.read_text(img, [0.15, 0.48, 0.85, 0.96]):
                        if ci["text"] in ("确认", "确定") and ci["cy"] > 0.55:
                            log("派遣确认弹窗 → 点「%s」@(%.3f,%.3f)"
                                % (ci["text"], ci["cx"], ci["cy"]))
                            dev.tap(ci["cx"], ci["cy"], "OCR:" + ci["text"])
                            dev.sleep(1.5)
                            img = dev.cap()
                            break
                except Exception:
                    pass
                if img is None:
                    return False
                st = self._state(img)

            if st == "ready":
                sb2 = self._find_start_btn(img)
                if sb2:
                    log("派遣后仍是可派遣 → 再点一次「探险开始」@(%.3f,%.3f)" % (sb2["cx"], sb2["cy"]))
                    dev.tap(sb2["cx"], sb2["cy"], "模板:探险开始")
                    dev.sleep(2.5)
                    img = dev.cap()
                    if img is None:
                        return False
                    st = self._state(img)

            if st == "exploring":
                sec = self._cd_settle_seconds(img)
                if sec > 0:
                    cd.set_sec("balloon", sec)
                    log("探险已开始，剩余 %s，到点再来" % CD.fmt(sec * 1000))
            log("派遣后状态: " + st)
            return st == "exploring"
        finally:
            # 只点右上 X 退出；绝不碰取消/加速
            cl = B.get("close", [0.968, 0.055])
            dev.tap(cl[0], cl[1], "图色:关闭热气球")
            dev.sleep(1.5)
            nav.back_to_main(dev)
