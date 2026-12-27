# -*- coding: utf-8 -*-
"""收泉池 / 热带苏打群岛（移植 APK 功能/收泉池.js）。

链路：主界面左下绿勾 → 热带苏打群岛（白雾渐显 3~4s）
→ 底部金色「时间快转发条」→ 面板「使用时间快转发条」
→ 「最多」拉满 → 绿色「快转」→「时间快转完成」→「点击完成」
→ 底部绿色「领取奖励」→ 全屏「已获得」→ 点画面继续
→ 底部变「正在运送奖励至王国」= 本轮领完 → 右下「前往王国」回主界面。

★ 快转按钮领完就整个消失，所以判据一律用模板命中。
★ 2026-12-05 用户要求：所有点击必须有模板 / OCR 依据，认不出就不点。
"""
from .base import Task
from ..core import features as FEAT, nav, ocr, vision as V

THR = 0.85

TPL = {
    "title": ("qd_title.png", [0.004, 0.03, 0.235, 0.15]),
    "fast": ("qd_fast.png", [0.27, 0.83, 0.40, 1.0]),
    "claim": ("qd_claim.png", [0.42, 0.86, 0.63, 0.98]),
    "sent": ("qd_sent.png", [0.34, 0.84, 0.62, 0.98]),
    "panel": ("qd_panel.png", [0.40, 0.27, 0.64, 0.39]),
    "max": ("qd_max.png", [0.59, 0.59, 0.71, 0.69]),
    "go": ("qd_go.png", [0.40, 0.68, 0.62, 0.83]),
    "done": ("qd_done.png", [0.39, 0.06, 0.62, 0.20]),
}
HOOK_BOX = [0.060, 0.730, 0.175, 0.875]
ADV_BOX = [0.815, 0.855, 0.975, 0.975]


class SodaTask(Task):
    key = "soda"
    label = "收泉池"
    daily = False

    # ---------------- 识别 ----------------
    @staticmethod
    def _find(img, key, thr=None):
        name, box = TPL[key]
        return V.find_tpl_pos(img, name, box, thr or THR)

    def _on_soda(self, img):
        return self._find(img, "title")["score"] >= THR

    @staticmethod
    def _in_main(img):
        return V.find_tpl(img, "btn_adv.png", ADV_BOX, 0.85) >= 0.85

    # ---------------- 进群岛 ----------------
    def _ensure_soda(self, dev, tries=3):
        log = dev.log
        for i in range(tries or 3):
            nav.back_to_main(dev, log=log)
            img = dev.cap()
            if img is None:
                return False
            hook = V.find_tpl_pos(img, "daily_hook.png", HOOK_BOX, 0.80)
            if hook["score"] < 0.80:
                # ★ 2026-12-08 实机：绿勾会跑到左上聊天气泡上（实测 0.978 @0.193,0.199），
                # 旧框只看左下 0.06~0.175/0.73~0.875 必然 miss，补搜左上。
                hook = V.find_tpl_pos(img, "daily_hook.png", [0.0, 0.0, 0.45, 0.45], 0.80)
            if hook["score"] < 0.80:
                # 没有绿勾 = 温泉/喷泉奖励已领完，正常空状态（返回 "nohook"
                # 让 run 算完成跳过），不是进不去群岛的失败。
                log("第 %d/%d 次：主界面没认出绿勾(%.2f) → 没有可领的奖励"
                    % (i + 1, tries, hook["score"]))
                return "nohook"
            log("点绿勾进苏打群岛 @(%.3f,%.3f) 分%.2f"
                % (hook["cx"], hook["cy"], hook["score"]))
            dev.tap(hook["cx"], hook["cy"], "模板:daily_hook")
            dev.sleep(4.5)
            for _ in range(4):
                im = dev.cap()
                if im is not None and self._on_soda(im):
                    log("已进入热带苏打群岛")
                    return True
                dev.sleep(1.2)
            log("第 %d/%d 次没进群岛，重试" % (i + 1, tries))
        return False

    # ---------------- 快转 ----------------
    def _fast_forward(self, dev):
        log = dev.log
        img = dev.cap()
        if img is None:
            return False
        fb = self._find(img, "fast")
        if fb["score"] < THR:
            log("没认出「时间快转发条」按钮(%.2f) → 不快转" % fb["score"])
            return False
        log("点快转按钮 @(%.3f,%.3f) 分%.2f" % (fb["cx"], fb["cy"], fb["score"]))
        dev.tap(fb["cx"], fb["cy"], "模板:qd_fast")
        dev.sleep(1.6)

        pimg = dev.cap()
        if pimg is None:
            return False
        panel = self._find(pimg, "panel")
        if panel["score"] < THR:
            log("快转面板没弹出(分%.2f) → 退出快转" % panel["score"])
            return False

        mimg = dev.cap()
        mx = self._find(mimg, "max") if mimg is not None else {"score": 0}
        if mx["score"] >= THR:
            log("点「最多」拉满 @(%.3f,%.3f)" % (mx["cx"], mx["cy"]))
            dev.tap(mx["cx"], mx["cy"], "模板:qd_max")
            dev.sleep(1.0)
        else:
            log("没认出「最多」按钮(%.2f) → 不点，用当前数量" % mx["score"])

        gimg = dev.cap()
        go = self._find(gimg, "go") if gimg is not None else {"score": 0}
        if go["score"] >= THR:
            log("点「快转」@(%.3f,%.3f)" % (go["cx"], go["cy"]))
            dev.tap(go["cx"], go["cy"], "模板:qd_go")
        else:
            log("没认出绿色「快转」按钮(%.2f) → 不点" % go["score"])
            return False
        dev.sleep(3.0)

        for _ in range(3):
            d2 = dev.cap()
            if d2 is None:
                break
            dn = self._find(d2, "done")
            if dn["score"] < THR:
                break
            log("「时间快转完成」→ 点「点击完成」@(%.3f,%.3f)" % (dn["cx"], dn["cy"]))
            dev.tap(dn["cx"], dn["cy"], "模板:qd_done")
            dev.sleep(1.5)
        log("快转完成")
        return True

    # ---------------- 领奖 ----------------
    def _claim_once(self, dev):
        log = dev.log
        img = dev.cap()
        if img is None:
            return False
        c = self._find(img, "claim")
        if c["score"] < THR:
            log("没有「领取奖励」(分%.2f)" % c["score"])
            return False
        log("点「领取奖励」@(%.3f,%.3f) 分%.2f" % (c["cx"], c["cy"], c["score"]))
        dev.tap(c["cx"], c["cy"], "模板:qd_claim")
        dev.sleep(2.2)

        # 收「已获得」结算层：认「点击继续」模板/文字，认不出就不点
        for _ in range(4):
            im = dev.cap()
            if im is None:
                break
            if self._on_soda(im):
                break
            if nav.tap_continue(dev, im):
                dev.sleep(1.4)
                continue
            log("「已获得」结算层认不出「点击继续」→ 不点")
            break
        return True

    def _back_kingdom(self, dev):
        log = dev.log
        img = dev.cap()
        if img is not None:
            # 「前往王国」：OCR 优先，找不到不点（后续 back_to_main 兜底）
            hit = None
            try:
                for it in ocr.read_text(img, [0.78, 0.80, 1.0, 0.98]):
                    t = (it.get("text") or "").replace(" ", "")
                    if "前往王国" in t or "回王国" in t:
                        hit = it
                        break
            except Exception:
                pass
            if hit:
                log("点「%s」回王国 @(%.3f,%.3f)" % (hit["text"], hit["cx"], hit["cy"]))
                dev.tap(hit["cx"], hit["cy"], "OCR:" + hit["text"])
                dev.sleep(9.0)
            else:
                log("没认出「前往王国」→ 交给返回流程")
        img2 = dev.cap()
        if img2 is not None and not self._in_main(img2):
            nav.back_to_main(dev, 6, log)

    # ---------------- 主流程 ----------------
    def run(self, dev):
        log = dev.log
        allow_fast = FEAT.on("soda", "fast")
        allow_claim = FEAT.on("soda", "claim")
        if not (allow_fast or allow_claim):
            log("收泉池：所有子功能均未勾选 → 跳过")
            return True
        es = self._ensure_soda(dev, 3)
        if es == "nohook":
            # ★ 2026-12-06：没有绿勾 = 温泉/喷泉奖励已领完，是正常空状态，
            #   算任务完成（跳过），不要标成「未完成」误报失败。
            log("没有绿勾 → 没有可领的奖励，跳过")
            return True
        if not es:
            log("进不去苏打群岛，放弃")
            return False

        claimed = 0
        finished = False   # 底部「正在运送奖励至王国」= 今天已领完，是正常完成
        for r in range(1, 3):
            img = dev.cap()
            if img is None:
                break
            if not self._on_soda(img):
                log("已经不在群岛界面，收工")
                break
            sent = self._find(img, "sent")
            fast = self._find(img, "fast")

            if sent["score"] >= THR:
                log("第 %d 轮：奖励已在运送途中(分%.2f)，今天已领完，算完成" % (r, sent["score"]))
                finished = True
                break

            if fast["score"] >= THR and allow_fast:
                log("第 %d 轮：快转按钮在(分%.2f)，开始快速转条" % (r, fast["score"]))
                self._fast_forward(dev)
            else:
                log("第 %d 轮：%s" % (r, "时间快转未勾选，跳过" if not allow_fast
                                   else "没有快转按钮(分%.2f)，跳过" % fast["score"]))

            if not allow_claim:
                log("领取泉池奖励未勾选 → 不领")
                break
            if self._claim_once(dev):
                claimed += 1
                log("第 %d 轮：领到一轮奖励" % r)
            else:
                log("第 %d 轮：没东西可领" % r)
                break
            dev.sleep(1.2)

        log("收泉池结束，共领 %d 轮" % claimed)
        self._back_kingdom(dev)
        return claimed > 0 or finished
