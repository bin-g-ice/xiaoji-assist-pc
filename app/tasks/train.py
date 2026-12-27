# -*- coding: utf-8 -*-
"""熊熊果冻列车（移植 APK 功能/列车.js）：
绿色「全部交货」优先发车 → 月卡交货券补货（多模板+绿勾/数字证据+详情页）
→ 归来车头领奖（多皮肤模板）→ 读抵达时间记冷却。"""
import re
import time

import numpy as np

from .base import Task
from ..core import cooldown as CD, features as FEAT, gamecfg, nav, ocr, vision as V

RET_BOX = [0.42, 0.08, 0.98, 0.98]
RET_THR = 0.85
RET_TPLS = ["train_return.png", "train_return_blue.png", "train_return_red2.png"]
BTN_BOX = [0.50, 0.08, 0.98, 0.98]
BTN_THR = 0.85
DELIVER_GREEN_BOX = [0.73, 0.36, 0.84, 0.99]
USE_BOX = [0.55, 0.05, 1.0, 1.0]
USE_THR = 0.80
SHORT_UP = 0.078
MAX_STEP = 20
SAME_POS_MAX = 2
GREEN_CHECK_TPL = "train_green_check.png"
CAR_GRID = [0.2424, 0.3508, 0.4591, 0.5674, 0.6758]

# 「抵达时间」标签：列车界面固定格式，OCR 稳定（少个「抵」也认）
ARR_TAG = re.compile(r"抵达|达时间|到达时间")
# 购买/详情弹窗：读到这些说明时间被盖住，整帧不可信
# （不用单独的「立即购买」——商店类界面常有这个按钮，容易误判）
ARR_DLG = re.compile(r"确定要|持有数量|必须花费|是否花费|注意|优先使用一般交货券|今日不再显示")


def _area(img, nx, ny, rw, rh):
    return V._sub(img, nx, ny, rw, rh)[::2, ::2]


def red_count(img, nx, ny, rw=0.018, rh=0.011):
    roi = _area(img, nx, ny, rw, rh)
    if roi.size == 0:
        return 0
    b = roi[:, :, 0].astype(np.int32)
    g = roi[:, :, 1].astype(np.int32)
    r = roi[:, :, 2].astype(np.int32)
    mask = (r > 185) & (g < 180) & (b < 180) & (r - g > 55) & (r - b > 45)
    return int(np.count_nonzero(mask))


def white_count(img, nx, ny, rw=0.018, rh=0.011):
    roi = _area(img, nx, ny, rw, rh)
    if roi.size == 0:
        return 0
    b = roi[:, :, 0].astype(np.int32)
    g = roi[:, :, 1].astype(np.int32)
    r = roi[:, :, 2].astype(np.int32)
    return int(np.count_nonzero((r > 225) & (g > 225) & (b > 225)))


def green_check_count(img, nx, ny, rw=0.030, rh=0.030):
    roi = _area(img, nx, ny, rw, rh)
    if roi.size == 0:
        return 0
    b = roi[:, :, 0].astype(np.int32)
    g = roi[:, :, 1].astype(np.int32)
    r = roi[:, :, 2].astype(np.int32)
    return int(np.count_nonzero((g > 140) & (r < 175) & (b < 175) & (g - r > 45) & (g - b > 45)))


class TrainTask(Task):
    key = "train"
    label = "熊熊果冻列车"

    def __init__(self):
        self.T = gamecfg.screen("train")
        self.anchors = {a.get("name"): a.get("box") for a in self.T.get("anchors", [])}

    def _title_box(self):
        return self.anchors.get("train_title") or [0.012, 0.015, 0.205, 0.100]

    def _in_train(self, img):
        return V.find_tpl(img, "train_title.png", self._title_box(), 0.85) >= 0.85

    def _wait_train(self, dev, tries):
        for _ in range(tries):
            img = dev.cap()
            if img is not None and self._in_train(img):
                return True
            dev.sleep(0.8)
        return False

    # ---------------- 图色/按钮 ----------------
    def _find_green_deliver(self, dev, img):
        h, w = img.shape[:2]
        x0, x1 = int(DELIVER_GREEN_BOX[0] * w), int(np.ceil(DELIVER_GREEN_BOX[2] * w))
        y0, y1 = int(DELIVER_GREEN_BOX[1] * h), int(np.ceil(DELIVER_GREEN_BOX[3] * h))
        band = None
        picked = None
        for y in range(y0, y1, 2):
            row = img[y, x0:x1:2]
            if row.size == 0:
                continue
            b = row[:, 0].astype(int)
            g = row[:, 1].astype(int)
            r = row[:, 2].astype(int)
            mask = (g > 150) & (b < 100) & (g > b + 100) & (r > 50) & (r < 190) & (g > r + 40)
            cnt = int(mask.sum())
            if cnt >= 10:
                xs = (np.nonzero(mask)[0] * 2 + x0).sum()
                if band is None:
                    band = {"y0": y, "y1": y, "cnt": 0, "sx": 0, "rows": 0}
                band["y1"] = y
                band["cnt"] += cnt
                band["sx"] += xs
                band["rows"] += 1
            elif band is not None:
                if band["rows"] >= 10:
                    picked = band
                    break
                band = None
        if picked is None and band is not None and band["rows"] >= 10:
            picked = band
        if picked is None or picked["cnt"] < 600:
            return None
        cx = (picked["sx"] / picked["cnt"]) / w
        cy = ((picked["y0"] + picked["y1"]) / 2) / h
        dev.log("绿色「全部交货」图色命中（绿像素 %d，重心 %.3f,%.3f）"
                % (picked["cnt"], cx, cy))
        return {"cx": cx, "cy": cy, "score": 0.90}

    @staticmethod
    def _same_pos(last, p):
        return last is not None and abs(last[0] - p["cx"]) < 0.03 and abs(last[1] - p["cy"]) < 0.03

    # ---------------- 详情页 ----------------
    def _detail_still_open(self, dev):
        im = dev.cap()
        if im is None:
            return False
        return V.find_tpl(im, "train_ticket_btn.png", [0.20, 0.70, 0.80, 1.0], 0.72) >= 0.72

    # ★ 2026-12-15：月卡券详情页误点「立即购买」防护（PC/手机版同步）。
    #   用户实机截图：本该点中间的黄色「使用券」，落点偏右点到绿色「立即购买」，
    #   弹出「必需花费 3272 个水晶。确定要支付吗？」的二次确认框。
    #   铁律：① 任何购买/支付确认弹窗一律不点购买，改为点取消并返回 False；
    #        ② 「使用券」的点击落点必须在左侧按钮区（x<=USE_X_MAX），右侧购买区永不点。
    USE_X_MAX = 0.62
    # ★ 2026-12-25：去掉「立即购买」「购买确认」——缺货物品详情弹窗底部就有绿色
    #   「立即购买」按钮，旧判据把正常详情弹窗当成支付确认框 → 点「取消」把弹窗
    #   直接关掉，月卡券永远用不上（实机 05:53 / 07:15 反复「检测到购买/支付确认
    #   弹窗 → 取消」）。真正的支付确认框带「必需花费/确定要支付/是否花费…」。
    PAY_WORDS = ("立即支付", "确定要支付", "必需花费", "必须花费",
                 "是否花费", "支付吗", "确定支付", "花费水晶")

    def _is_pay_dialog(self, img):
        """购买/支付确认弹窗？命中就绝不能点购买区，只能取消。"""
        try:
            joined = "".join(re.sub(r"\s+", "", str(it.get("text") or ""))
                             for it in ocr.read_text(img))
            if (("持有数量" in joined or "立即购买" in joined)
                    and not any(w in joined for w in ("必需花费", "必须花费", "确定要支付",
                                                      "是否花费", "支付吗", "确定支付"))):
                return False   # 缺货物品详情弹窗，不是支付确认
            return any(w in joined for w in self.PAY_WORDS)
        except Exception:
            return False

    def _find_ticket_yellow(self, img):
        """缺货物品详情弹窗底部中间的黄色「月卡券」按钮（券图标 -1）。

        按颜色在中间区域找黄色大块取包围盒中心（实机 ≈0.46~0.50,0.80~0.84）；
        区域限定 x 0.40~0.62，右侧绿色「立即购买」里的黄色钻石不算、也永不点。
        """
        try:
            h, w = img.shape[:2]
            x0, x1 = int(0.40 * w), int(0.62 * w)
            y0, y1 = int(0.78 * h), int(0.92 * h)
            sub = img[y0:y1:4, x0:x1:4]
            b = sub[:, :, 0].astype(np.int16)
            g = sub[:, :, 1].astype(np.int16)
            r = sub[:, :, 2].astype(np.int16)
            m = (r > 200) & (g > 140) & (b < 110) & ((r - b) > 110)
            n = int(m.sum())
            if n < 120:
                return None
            ys, xs = np.nonzero(m)
            minx, maxx = int(xs.min()) * 4 + x0, int(xs.max()) * 4 + x0
            miny, maxy = int(ys.min()) * 4 + y0, int(ys.max()) * 4 + y0
            if maxx - minx < 0.06 * w or maxy - miny < 0.03 * h:
                return None
            cx = (minx + maxx) / 2.0 / w
            cy = (miny + maxy) / 2.0 / h
            if cx > self.USE_X_MAX:
                return None
            return {"cx": round(cx, 4), "cy": round(cy, 4)}
        except Exception:
            return None

    def _notice_dialog(self, dev, img):
        """「注意！持有多种种类交货券时，将优先使用一般交货券」弹窗 → 勾选「今日不再显示」+ 点「进行」。

        ★ 2026-12-25 用户：月卡券有 3/3 却一直没用来交缺的货物。
          根因：点「使用」后弹出这个提醒框，旧流程没认也没点「进行」，
          弹窗挡住缺货数字 → 3 次找不到就 skip_use，整轮没用券。
        """
        try:
            items = ocr.read_text(img)
        except Exception:
            items = []
        txt = "".join(re.sub(r"\s+", "", str(it.get("text") or "")) for it in items)
        if "注意" not in txt or "优先使用一般交货券" not in txt:
            return False
        # ★ 2026-12-27 v1.5.68：实机 OCR 常把相邻两个按钮合并读成「取消进行」，
        #   旧判据 t == "进行" 恒不成立 → 弹窗永不处理。
        #   在按钮行按绿度找绿色「进行」（实测绿度 41.5，蓝「取消」为负），
        #   合并框从 cx 扫到 cx+0.20，绝不会点到蓝色「取消」。
        go = None
        for it in items:
            t = re.sub(r"\s+", "", str(it.get("text") or ""))
            if "进行" not in t:
                continue
            cx, cy = float(it.get("cx") or 0), float(it.get("cy") or 0)
            if cy < 0.60 or cy > 0.82:
                continue
            if t == "进行" and cx > 0.50:
                if V.greenness(img, cx, cy, 0.03, 0.02) >= 18:
                    go = {"cx": cx, "cy": cy}
                    break
                continue
            xs = [float(v) / 100.0 for v in range(
                int(max(0.51, cx) * 100), int(min(0.90, cx + 0.20) * 100) + 1)]
            gxs = [gx for gx in xs if V.greenness(img, gx, cy, 0.03, 0.02) >= 18]
            if gxs:
                go = {"cx": round((min(gxs) + max(gxs)) / 2.0, 4), "cy": cy}
                break
        if go is None:
            return False
        hide = next((it for it in items if "今日不再显示" in str(it.get("text") or "")), None)
        if hide:
            dev.tap(float(hide["cx"]) + 0.066, float(hide["cy"]) - 0.005,
                    "图色:勾选「今日不再显示」")
            dev.sleep(0.35)
        dev.tap(go["cx"], go["cy"], "OCR:注意弹窗「进行」")
        dev.sleep(0.6)
        return True

    def _detail_use_ticket(self, dev, img):
        log = dev.log
        # ★ 购买确认弹窗：先取消，绝不继续找「使用」按钮（防误点花水晶）
        if self._is_pay_dialog(img):
            log("检测到购买/支付确认弹窗 → 不点购买，点「取消」关闭")
            cancel = None
            try:
                for it in ocr.read_text(img):
                    if "取消" in str(it.get("text") or ""):
                        cancel = it
                        break
            except Exception:
                pass
            if cancel:
                dev.tap(cancel["cx"], cancel["cy"], "OCR:购买确认弹窗取消")
            else:
                dev.back()
            dev.sleep(1.0)
            # 这是防误花水晶的正常拦截（已点取消关闭），不留失败截图刷屏
            return False
        # ★ 2026-12-25：优先点详情弹窗底部中间的黄色「月卡券」按钮
        #   （旧流程漏了这步，详情页只能落到模板/OCR，且被误判成支付弹窗取消）
        yb = self._find_ticket_yellow(img)
        if yb:
            log("物品详情页 → 点中间黄色「月卡券」按钮 @(%.3f,%.3f)" % (yb["cx"], yb["cy"]))
            dev.tap(yb["cx"], yb["cy"], "图色:弹窗中间月卡券")
            dev.sleep(1.4)
            if not self._detail_still_open(dev):
                return True
            im_y2 = dev.cap()
            if im_y2 is not None and not self._is_pay_dialog(im_y2):
                yb2 = self._find_ticket_yellow(im_y2)
                if yb2:
                    log("详情页还在 → 再点一次中间黄色「月卡券」按钮")
                    dev.tap(yb2["cx"], yb2["cy"], "图色:弹窗中间月卡券")
                    dev.sleep(1.3)
                    return True
            return False
        tp0 = V.find_tpl_pos(img, "train_ticket_btn.png", [0.20, 0.70, 0.80, 1.0], 0.72)
        if tp0["score"] >= 0.72 and tp0["cx"] > self.USE_X_MAX:
            # ★ 落点跑到右侧 = 命中了购买按钮而非使用券，绝不点
            log("月卡券模板落点 x=%.3f 在右侧购买区 → 不点" % tp0["cx"])
            tp0 = {"score": 0, "cx": 0, "cy": 0}
        if tp0["score"] >= 0.72:
            log("物品详情页 → 点黄色「使用月卡券」(模板 %.2f) @(%.3f,%.3f)"
                % (tp0["score"], tp0["cx"], tp0["cy"]))
            dev.tap(tp0["cx"], tp0["cy"], "模板:列车详情页用月卡券")
            dev.sleep(1.3)
            if not self._detail_still_open(dev):
                return True
            log("详情页还在 → 再点一次黄色「使用月卡券」")
            dev.tap(tp0["cx"], tp0["cy"], "模板:列车详情页用月卡券")
            dev.sleep(1.2)
            return True
        is_detail0 = False
        try:
            for it in ocr.read_text(img, [0.25, 0.10, 0.80, 0.95]):
                if "立即购买" in it["text"] or "持有数量" in it["text"]:
                    is_detail0 = True
                    break
        except Exception:
            pass
        if is_detail0:
            # ★ 2026-12-05 用户：不要盲点。黄色「使用月卡券」先认模板，认不出就不点
            # ★ 2026-12-15：模板落点也必须在左侧按钮区（x<=USE_X_MAX），右侧是购买，永不点
            u0 = None
            for nm, bx, th in (("train_use_btn.png", [0.28, 0.72, 0.62, 0.92], 0.78),
                               ("train_use_btn2.png", [0.28, 0.72, 0.62, 0.92], 0.78)):
                cand = V.find_tpl_pos(img, nm, bx, th)
                if cand["score"] >= th and cand["cx"] <= self.USE_X_MAX:
                    u0 = cand
                    log("物品详情页 → 模板命中「使用月卡券」(%s %.2f) @(%.3f,%.3f)"
                        % (nm, u0["score"], u0["cx"], u0["cy"]))
                    break
            if not u0:
                log("物品详情页没认出左侧「使用月卡券」按钮（或落点在右侧购买区）→ 不点")
                return False
            dev.tap(u0["cx"], u0["cy"], "模板:列车详情页用月卡券")
            dev.sleep(1.3)
            if not self._detail_still_open(dev):
                return True
            log("详情页还在 → 再点一次模板命中的黄色按钮")
            dev.tap(u0["cx"], u0["cy"], "模板:列车详情页用月卡券")
            dev.sleep(1.2)
            return True
        is_detail = False
        cancel_pt = use_pt = None
        try:
            for it in ocr.read_text(img, [0.08, 0.12, 0.96, 0.92]):
                t = it["text"]
                if "立即购买" in t or "持有数量" in t:
                    is_detail = True
                # ★ 2026-12-15：必须同时有「月卡」和「使用」语义，且落点在左侧按钮区；
                #   仅含「月卡」二字（如购买弹窗的月卡商品名）不再当使用按钮点。
                if "月卡" in t and "使用" in t and it["cx"] <= self.USE_X_MAX:
                    use_pt = it
                if "取消" in t:
                    cancel_pt = it
        except Exception:
            pass
        if not is_detail and not use_pt:
            return False
        if use_pt:
            log("物品详情页 → 点左侧文字「使用月卡券」@(%.3f,%.3f)" % (use_pt["cx"], use_pt["cy"]))
            dev.tap(use_pt["cx"], use_pt["cy"], "OCR:列车详情页用月卡券")
            dev.sleep(1.4)
            return True
        if cancel_pt:
            log("物品详情页 → 点「取消」关闭")
            dev.tap(cancel_pt["cx"], cancel_pt["cy"], "OCR:列车详情页取消")
            dev.sleep(1.2)
            return True
        return False

    # ---------------- 缺货识别 ----------------
    def _shortage_from(self, img, items, loose):
        for it in items or []:
            t = re.sub(r"\s+", "", it["text"])
            m = re.search(r"(\d{1,3})\s*[/|lI／丨]\s*(\d{1,3})", t)
            if not m:
                continue
            have, need = int(m.group(1)), int(m.group(2))
            if need <= 0 or have >= need:
                continue
            if it["cy"] < 0.10 or it["cy"] > 0.98:
                continue
            if it["cx"] < 0.08 or it["cx"] > 0.80:
                continue
            if have == 0:
                gc0 = green_check_count(img, it["cx"], it["cy"] - 0.055, 0.050, 0.045)
                if gc0 < 60:
                    gc0 = max(gc0, green_check_count(img, it["cx"], it["cy"] - 0.006, 0.050, 0.045))
                if gc0 >= 60:
                    continue
                return {"cx": it["cx"], "cy": it["cy"], "text": t, "red": 0, "green": gc0}
            rd = red_count(img, it["cx"], it["cy"])
            wh = white_count(img, it["cx"], it["cy"])
            if rd < 12 and wh > 30:
                if not loose:
                    continue
                gc = green_check_count(img, it["cx"], it["cy"] - 0.055, 0.050, 0.045)
                if gc < 60:
                    gc = max(gc, green_check_count(img, it["cx"], it["cy"] - 0.006, 0.050, 0.045))
                if gc >= 60:
                    continue
                return {"cx": it["cx"], "cy": it["cy"], "text": t, "red": rd, "green": gc}
            return {"cx": it["cx"], "cy": it["cy"], "text": t, "red": rd}
        return None

    @staticmethod
    def _median_gap(xs):
        ds = sorted(xs[i] - xs[i - 1] for i in range(1, len(xs)))
        if not ds:
            return 0.0
        return ds[(len(ds) - 1) // 2]

    def _scan_no_green_car(self, dev, img):
        log = dev.log
        tap_off = 0.05
        marks = V.find_tpl_all(img, GREEN_CHECK_TPL, [0.10, 0.15, 0.85, 0.90], 0.74, 10)
        log("月卡券：绿勾模板命中 %d 个%s"
            % (len(marks), (" " + ",".join("%.3f@%.3f" % (m["cx"], m["cy"]) for m in marks))
               if marks else ""))
        rows = []
        for mk in marks:
            placed = False
            for row in rows:
                if abs(row["y"] - mk["cy"]) < 0.05:
                    row["xs"].append(mk["cx"])
                    row["y"] = (row["y"] + mk["cy"]) / 2
                    placed = True
                    break
            if not placed:
                rows.append({"y": mk["cy"], "xs": [mk["cx"]]})
        for row in rows:
            row["xs"].sort()
        for ri, row in enumerate(rows):
            xs = row["xs"]
            if len(xs) < 2:
                continue
            d = self._median_gap(xs)
            if d <= 0.04:
                continue
            for gi in range(1, len(xs)):
                gap = xs[gi] - xs[gi - 1]
                if d * 1.55 < gap < d * 2.6:
                    gcx = (xs[gi - 1] + xs[gi]) / 2
                    log("月卡券：第%d行绿勾间隔 %.3f ≈ 缺 1 节 → 缺货车厢 x=%.3f → 点它"
                        % (ri + 1, gap, gcx))
                    return {"cx": gcx, "cy": row["y"] + tap_off, "text": "绿勾间缺货车厢", "green": 0}
        ys = [row["y"] for row in rows]
        if not ys:
            ys = [0.2755, 0.5625, 0.61, 0.84]
        for cy0 in ys:
            for xi, cx in enumerate(CAR_GRID):
                has_mark = any(abs(m["cx"] - cx) < 0.03 and abs(m["cy"] - cy0) < 0.05
                               for m in marks)
                if has_mark:
                    continue
                gc = green_check_count(img, cx, cy0, 0.050, 0.045)
                if gc >= 60:
                    continue
                wc = max(white_count(img, cx, cy0 + 0.050, 0.030, 0.014),
                         white_count(img, cx, cy0 + 0.006, 0.030, 0.014))
                rc = max(red_count(img, cx, cy0 + 0.050, 0.030, 0.014),
                         red_count(img, cx, cy0 + 0.006, 0.030, 0.014))
                log("月卡券：槽位%d x=%.3f y=%.3f 绿勾%d 白字%d 红字%d"
                    % (xi + 1, cx, cy0, gc, wc, rc))
                if wc > 8 or rc > 10:
                    return {"cx": cx, "cy": cy0 + tap_off, "text": "数字缺货车厢", "green": gc}
        log("月卡券：没有找到缺货车厢（绿勾齐全或数字读不出）")
        return None

    def _find_shortage_token(self, dev, img, loose):
        try:
            items = ocr.read_text(img)
        except Exception:
            items = []
        hit = self._shortage_from(img, items, loose)
        if hit:
            return hit
        try:
            hit = self._shortage_from(img, ocr.read_text(img, [0.05, 0.10, 0.80, 0.98], scale=2), loose)
            if hit:
                return hit
        except Exception:
            pass
        if loose:
            return self._scan_no_green_car(dev, img)
        return None

    def _find_return_head(self, img):
        best_tpl = ""
        best_score = 0.0
        for name in RET_TPLS:
            sc = V.find_tpl(img, name, RET_BOX, RET_THR)
            if sc > best_score:
                best_score = sc
                best_tpl = name
        if not best_tpl:
            return {"score": 0, "cx": 0, "cy": 0, "tpl": ""}
        p = V.find_tpl_pos(img, best_tpl, RET_BOX, RET_THR)
        if p["score"] < RET_THR:
            return {"score": 0, "cx": 0, "cy": 0, "tpl": ""}
        p["tpl"] = best_tpl
        return p

    # ---------------- 时间解析 ----------------
    @staticmethod
    def _parse_train_time(s):
        raw = re.sub(r"\s+", "", str(s or "")).replace("：", ":")
        # ★ 2026-12-04：千分位逗号是价格/数量（如「62,018」），列车时间是纯数字+冒号
        if re.search(r"\d,\d{3}", raw):
            return 0
        s = re.sub(r"[^\d:]", "", raw)
        if not s:
            return 0
        d6 = re.sub(r"[^\d]", "", s)
        if len(d6) == 6:
            hh, mm, ss = int(d6[0:2]), int(d6[2:4]), int(d6[4:6])
            if hh <= 12 and mm <= 59 and ss <= 59:
                sec = hh * 3600 + mm * 60 + ss
                if sec > 0:
                    return sec
        m3 = re.search(r"(\d{1,3}):(\d{1,2}):(\d{1,2})", s)
        if m3:
            h3, m3n, s3 = int(m3.group(1)), int(m3.group(2)), int(m3.group(3))
            # ★ 2026-12-04：只有原串以 0 开头才逐位去（「066:37:16」→ 6:37:16）。
            #   「429:39」不是前导 0 多读，去成 9:39 是瞎猜，直接作废。
            h_str = m3.group(1)
            zero_lead = h_str.startswith("0")
            while h3 > 12 and len(h_str) > 1 and zero_lead:
                h_str = h_str[1:]
                h3 = int(h_str)
            if h3 <= 12 and m3n <= 59 and s3 <= 59:
                sec = h3 * 3600 + m3n * 60 + s3
                if sec > 0:
                    return sec
        m2 = re.search(r"(\d{1,3}):(\d{1,2})", s)
        if m2:
            a, b = int(m2.group(1)), int(m2.group(2))
            # ★ 2026-12-04 用户：4 小时被识别成 40 分。
            #   列车抵达时间固定 6 位 HH:MM:SS，只读到两段一定是丢了段：
            #   · a ≤ 12 → 只能是 HH:MM（丢秒段），按小时算，误差 <1 分钟
            #   · a > 12 → 既不是合法小时，也不知道丢了几小时 → 作废，
            #     绝不按 MM:SS 猜成几十分钟
            if b <= 59:
                if a <= 12:
                    return a * 3600 + b * 60
                return 0
        if re.search(r"小时|分|秒", raw):
            return CD.parse_timer_safe(raw)
        digits = re.sub(r"[^\d]", "", s)

        def cap(h, m, ss):
            if h > 12 or m > 59 or ss > 59:
                return 0
            sec = h * 3600 + m * 60 + ss
            return sec if sec > 0 else 0

        if len(digits) == 6:
            h6 = int(digits[0:2])
            if h6 > 12:
                return 0
            return cap(h6, int(digits[2:4]), int(digits[4:6]))
        if len(digits) == 5:
            return cap(int(digits[0:1]), int(digits[1:3]), int(digits[3:5]))
        # 3 位按 H:MM（如 322 → 3小时22分，误差 <1 分钟）
        # ★ 2026-12-04：删掉 2 位按分钟猜（「43」→ 43 分）。
        #   日志实锤 23:01:33「原文「抵达时间43」→ 43分00秒」，真实 4:43:xx，
        #   猜成 43 分后这行被当成「读到了」，连行级放大重读都被跳过，
        #   于是 4 小时永远读不出来、43 分钟后就白跑一趟。
        if len(digits) == 3:
            a, b = int(digits[0]), int(digits[1:3])
            if a <= 12 and b <= 59:
                return a * 3600 + b * 60
        return 0

    def _read_arrival_rows(self, dev, items, quiet=False, img=None):
        """按行读「抵达时间」，返回 [{cy, sec}]。

        ★ 2026-12-04 用户：4 小时被识别成 40 分。日志实锤三处：
          · 「原文「抵达时间43」→ 43分00秒」← 2 位数字按分钟猜（真实 4:43:xx），
            猜出值后这行被当成「已读到」，连行级放大重读都被跳过。
          · 「原文「抵达时间322」→ 3小时22分」/「825」→ 8小时25分 ← 缺位就猜。
          · 「记录列车下一班抵达：23分00秒后」两次都是同一个值 —— 来自第二次
            （放大）调用把 z_its 和 its_last 混在一起取最小，且 quiet 模式不打印，
            日志里完全看不到这个值是怎么算出来的。
        现在：必须带「抵达时间」标签，逐行独立解析，不再在函数内取最小。
        """
        rows = []
        dlg = False
        for it in items or []:
            if not it.get("text") or it["cy"] > 0.97:
                continue
            if ARR_DLG.search(str(it["text"])):
                dlg = True
            row = None
            for r in rows:
                if abs(r["cy"] - it["cy"]) < 0.025:
                    row = r
                    break
            if row is None:
                row = {"cy": it["cy"], "parts": []}
                rows.append(row)
            row["parts"].append({"cx": it["cx"], "t": it["text"]})
        if dlg:
            if not quiet:
                dev.log("界面被购买/详情弹窗盖住 → 本帧时间不采信")
            return []
        out = []
        for row in rows:
            parts = sorted(row["parts"], key=lambda d: d["cx"])
            joined = "".join(p["t"] for p in parts)
            if not ARR_TAG.search(joined):
                if not quiet:
                    dev.log("列车时间行 y=%.2f 无「抵达时间」标签 → 跳过（原文「%s」）"
                            % (row["cy"], joined))
                continue
            sec = self._parse_train_time(joined)
            if sec > 12 * 3600:
                sec = 0
            if not quiet:
                dev.log("列车时间行 y=%.2f 原文「%s」→ %s"
                        % (row["cy"], joined, CD.fmt(sec * 1000) if sec > 0 else "?"))
            if sec <= 0 and img is not None:
                # 行级放大重读：时间数字方块很小，整图 OCR 常丢冒号/前导位
                try:
                    box = [0.15, max(0.0, row["cy"] - 0.035),
                           0.95, min(1.0, row["cy"] + 0.035)]
                    z_its = ocr.read_text(img, box, scale=5)
                    zj = "".join(p["text"] for p in sorted(z_its, key=lambda d: d["cx"]))
                    sec2 = self._parse_train_time(zj)
                    if sec2 > 12 * 3600:
                        sec2 = 0
                    if not quiet:
                        dev.log("列车时间行放大重读「%s」→ %s"
                                % (zj, CD.fmt(sec2 * 1000) if sec2 > 0 else "?"))
                    if sec2 > 0:
                        sec = sec2
                except Exception:
                    pass
            if sec > 0:
                out.append({"cy": row["cy"], "sec": sec})
        out.sort(key=lambda d: d["cy"])
        return out

    @staticmethod
    def _merge_arrival_rows(a, b):
        """整屏 / 放大两路按行合并：同一行（cy 差 <0.03）取较大值。

        误读几乎都是「丢段变小」（4:43:xx → 43 分），取较大能压掉；
        行与行之间仍取最早，不影响「下一班」语义。
        """
        out = [dict(r) for r in (a or [])]
        for r in b or []:
            hit = None
            for o in out:
                if abs(o["cy"] - r["cy"]) < 0.03:
                    hit = o
                    break
            if hit is None:
                out.append(dict(r))
            elif r["sec"] > hit["sec"]:
                hit["sec"] = r["sec"]
        out.sort(key=lambda d: d["cy"])
        return out

    @staticmethod
    def _earliest_arrival(rows):
        best = 0
        for r in rows or []:
            if not best or r["sec"] < best:
                best = r["sec"]
        return best

    # ---------------- 主流程 ----------------
    def run(self, dev):
        log = dev.log
        allow_deliver = FEAT.on("train", "deliver")
        allow_coupon = FEAT.on("train", "coupon")
        allow_claim = FEAT.on("train", "claim")
        if not (allow_deliver or allow_coupon or allow_claim):
            log("熊熊果冻列车：所有子功能均未勾选 → 跳过")
            return True
        cd = CD.Cooldown(dev.serial)
        if not cd.ready("train"):
            log("列车还在运输中（最早 %s后到站），跳过" % CD.fmt(cd.left_ms("train")))
            return True

        if not nav.back_to_main(dev):
            dev.save_fail_shot("train_back_main")
            return False

        eimg = dev.cap()
        ep = nav.tap_kingdom_event(dev, eimg) if eimg is not None else None
        if eimg is not None and not ep:
            dev.save_fail_shot("train_kingdom_entry", eimg)
        if not ep:
            log("没认出「王国活动」入口，跳过")
            nav.back_to_main(dev)
            return False
        dev.sleep(1.4)
        nav.tap_activity_entry(dev, ["熊熊果冻列车", "果冻列车"],
                               gamecfg.screen("kingdom_activity").get("buttons", {}).get("train"))
        dev.sleep(1.8)

        claimed = sent = used = 0
        last = None
        same_n = miss_n = no_green_n = 0
        left_green = skip_use = False
        use_miss_n = 0
        last_short_key = ""
        same_short_n = 0
        notice_hit = False
        # ★ 2026-12-27 v1.5.68：发车/领奖/用券后各记一次真实「抵达时间」倒计时，
        #   循环结束再读一次作准；末帧被弹窗挡住时沿用最近一次干净读数（扣已过秒数），
        #   绝不退化成 30 分钟兜底，保证按真实到点时间来收/发。
        arrival_sec = 0
        arrival_at = 0.0

        def _capture_arrival(tag):
            nonlocal arrival_sec, arrival_at
            im = dev.cap()
            if im is None:
                return
            try:
                rows = self._read_arrival_rows(dev, ocr.read_text(im), quiet=True, img=im)
                sec = self._earliest_arrival(rows)
                if sec > 0:
                    arrival_sec = sec
                    arrival_at = time.time()
                    log("%s → 记抵达时间 %s" % (tag, CD.fmt(sec * 1000)))
            except Exception:
                pass

        try:
            if not self._wait_train(dev, 4):
                log("没进到熊熊果冻列车 → 重新走一遍入口")
                retry_ok = False
                if nav.back_to_main(dev, 6):
                    re2 = dev.cap()
                    p2 = nav.tap_kingdom_event(dev, re2) if re2 is not None else None
                    if p2:
                        dev.sleep(2.0)
                        nav.tap_activity_entry(dev, ["熊熊果冻列车", "果冻列车"],
                                               gamecfg.screen("kingdom_activity")
                                               .get("buttons", {}).get("train"))
                        dev.sleep(2.0)
                        retry_ok = self._wait_train(dev, 6)
                if not retry_ok:
                    log("没进到熊熊果冻列车，跳过")
                    dev.save_fail_shot("train_enter")
                    return False

            _capture_arrival("进界面")

            for step in range(MAX_STEP):
                img = dev.cap()
                if img is None:
                    break
                if not self._in_train(img):
                    miss_n += 1
                    if miss_n > 2:
                        log("列车界面连续认不出，停手")
                        dev.save_fail_shot("train_lost")
                        break
                    if not nav.settle_done(dev, 1):
                        dev.sleep(0.8)
                    continue
                miss_n = 0

                # ★ 2026-12-27 v1.5.68：注意弹窗可能在点「使用」后、点缺货物品后
                #   才弹出；主循环统一先拦截，避免遮挡发车/领奖/时间识别。
                if allow_coupon and self._notice_dialog(dev, img):
                    log("月卡券：主循环拦截注意弹窗 → 勾选「今日不再显示」并点「进行」")
                    notice_hit = True
                    dev.sleep(0.8)
                    continue

                # ① 绿色「全部交货」
                btn = V.find_tpl_pos(img, "train_deliver.png", BTN_BOX, BTN_THR)
                if btn["score"] < BTN_THR:
                    gbtn = self._find_green_deliver(dev, img)
                    if gbtn:
                        btn = gbtn
                if btn["score"] < BTN_THR:
                    try:
                        for it in ocr.read_text(img):
                            t = re.sub(r"\s+", "", it["text"])
                            if "全部交" not in t:
                                continue
                            if it["cx"] < BTN_BOX[0] or it["cx"] > BTN_BOX[2]:
                                continue
                            if it["cy"] < BTN_BOX[1] or it["cy"] > BTN_BOX[3]:
                                continue
                            gb = V.greenness(img, it["cx"], it["cy"], 0.06, 0.032)
                            if gb >= 18:
                                btn = {"cx": it["cx"], "cy": it["cy"], "score": 0.86}
                                log("绿色「全部交货」模板未命中 → OCR+绿度兜底（原文「%s」绿度 %d）"
                                    % (t, round(gb)))
                                break
                    except Exception:
                        pass

                if btn["score"] >= BTN_THR and allow_deliver:
                    if self._same_pos(last, btn):
                        same_n += 1
                        if same_n >= SAME_POS_MAX:
                            log("同一列「全部交货」点了 %d 次没反应，收一下结算层再试" % same_n)
                            if not nav.settle_done(dev, 2):
                                log("这列发不出去，先跳过它去找别的列车")
                                dev.save_fail_shot("train_send_stuck")
                                left_green = True
                                break
                            same_n = 0
                            last = None
                            continue
                    else:
                        same_n = 0
                    last = [btn["cx"], btn["cy"]]
                    log("绿色「全部交货」(分%.2f) → 发车 @(%.3f,%.3f)"
                        % (btn["score"], btn["cx"], btn["cy"]))
                    dev.tap(btn["cx"], btn["cy"], "模板:全部交货")
                    dev.sleep(2.0)
                    sent += 1
                    no_green_n = 0
                    _capture_arrival("发车后")
                    continue

                # ② 月卡交货券
                use = {"score": 0, "cx": 0, "cy": 0}
                if not skip_use and allow_coupon:
                    for name in ("train_use_btn.png", "train_use_btn2.png"):
                        up = V.find_tpl_pos(img, name, USE_BOX, USE_THR)
                        if up["score"] >= USE_THR and up["score"] > use["score"]:
                            use = up
                            use["tpl"] = name
                if use["score"] >= USE_THR:
                    if used >= 8:
                        log("本轮用券已 %d 次，停止用券（防无限循环）" % used)
                        skip_use = True
                        continue
                    log("有月卡交货券 → 点「使用」(分%.2f %s) @(%.3f,%.3f)"
                        % (use["score"], use.get("tpl", ""), use["cx"], use["cy"]))
                    dev.tap(use["cx"], use["cy"], "模板:月卡交货券使用")
                    short_tok = None
                    # ★ 2026-12-15：点「使用」后可能直接弹「必须花费N颗水晶/立即购买」确认框。
                    #   此时弹窗白字会被 _scan_no_green_car 误当缺货数字，点下去=误点购买。
                    #   每一帧先拦截购买弹窗：取消 + 存证 + 本轮停止用券。
                    pay_blocked = False
                    for s_try in range(3):
                        dev.sleep(1.0 if s_try == 0 else 0.9)
                        im2 = dev.cap()
                        if im2 is None:
                            break
                        if self._is_pay_dialog(im2):
                            log("月卡券：点「使用」后弹出购买确认框 → 取消，本轮停止用券（绝不点购买）")
                            dev.save_fail_shot("train_pay_after_use", im2)
                            # 点弹窗自己的「取消」，不用返回键（返回可能关掉整个界面）
                            try:
                                for it in ocr.read_text(im2):
                                    if "取消" in str(it.get("text") or ""):
                                        dev.tap(it["cx"], it["cy"], "OCR:购买确认取消")
                                        break
                                else:
                                    dev.back()
                            except Exception:
                                dev.back()
                            dev.sleep(1.0)
                            pay_blocked = True
                            skip_use = True
                            break
                        if self._notice_dialog(dev, im2):
                            log("月卡券：注意弹窗 → 勾选「今日不再显示」并点「进行」")
                            notice_hit = True
                            dev.sleep(0.8)
                            im2 = dev.cap()
                            if im2 is None:
                                break
                        short_tok = self._find_shortage_token(dev, im2, True)
                    if pay_blocked:
                        continue
                    if short_tok:
                        short_key = "%.2f,%.2f" % (short_tok["cx"], short_tok["cy"])
                        if short_key == last_short_key:
                            same_short_n += 1
                            if same_short_n >= 2:
                                log("同一缺货位置连续 %d 次没交成功 → 本轮停止用券"
                                    % (same_short_n + 1))
                                skip_use = True
                                continue
                        else:
                            same_short_n = 0
                            last_short_key = short_key
                        log("红色缺货「%s」→ 点物品 @(%.3f,%.3f)"
                            % (short_tok["text"], short_tok["cx"], short_tok["cy"] - SHORT_UP))
                        dev.tap(short_tok["cx"], short_tok["cy"] - SHORT_UP,
                                "图色:列车缺货物品 " + short_tok["text"])
                        dev.sleep(1.4)
                        im_d = dev.cap()
                        if im_d is not None:
                            # ★ 实机：点缺货物品后可能直接弹「注意！」，必须先处理，
                            #   否则 _detail_use_ticket 把它当未知页静默吞掉（无日志）。
                            if self._notice_dialog(dev, im_d):
                                log("月卡券：点缺货物品后注意弹窗 → 勾选「今日不再显示」并点「进行」")
                                notice_hit = True
                                dev.sleep(0.8)
                                im_d2 = dev.cap()
                                if im_d2 is not None:
                                    self._detail_use_ticket(dev, im_d2)
                            else:
                                self._detail_use_ticket(dev, im_d)
                                im_after = dev.cap()
                                if im_after is not None and self._notice_dialog(dev, im_after):
                                    log("月卡券：详情用券后注意弹窗 → 勾选「今日不再显示」并点「进行」")
                                    notice_hit = True
                                    dev.sleep(0.8)
                        used += 1
                        use_miss_n = 0
                        no_green_n = 0
                        _capture_arrival("用券后")
                    else:
                        use_miss_n += 1
                        log("点了「使用」但没找到红色缺货数字（%d/3），本轮不再用券" % use_miss_n)
                        if use_miss_n >= 3:
                            skip_use = True
                    continue

                # ③ 归来车头
                back = self._find_return_head(img)
                if step == 0:
                    log("第一帧：绿色「全部交货」未命中，归来车头 " +
                        ("命中 %.2f（%s）" % (back["score"], back["tpl"])
                         if back["score"] >= RET_THR else "未命中（当前没有归来的列车）"))
                if back["score"] >= RET_THR and allow_claim:
                    if self._same_pos(last, back):
                        same_n += 1
                        if same_n >= SAME_POS_MAX:
                            log("同一处归来车头点了 %d 次没反应，收一下结算层" % same_n)
                            if not nav.settle_done(dev, 2):
                                dev.save_fail_shot("train_claim_stuck")
                                break
                            same_n = 0
                            last = None
                            continue
                    else:
                        same_n = 0
                    last = [back["cx"], back["cy"]]
                    log("有列车回来了（模板 %.2f %s）→ 点车头领奖励 @(%.3f,%.3f)"
                        % (back["score"], back["tpl"], back["cx"], back["cy"]))
                    dev.tap(back["cx"], back["cy"], "模板:归来车头")
                    dev.sleep(1.6)
                    nav.settle_done(dev, 2)
                    claimed += 1
                    no_green_n = 0
                    _capture_arrival("领归来奖励后")
                    continue

                no_green_n += 1
                if no_green_n < 2:
                    log("绿色「全部交货」暂未出现（可能运输中/界面刷新）→ 等 1.5 秒再确认一次")
                    dev.sleep(1.5)
                    continue
                log("没有绿色「全部交货」，也没有归来列车 → 本轮全部发车完成")
                break

            # 记录下次可来时间
            last_im = dev.cap()
            if last_im is not None:
                try:
                    its_last = ocr.read_text(last_im)
                except Exception:
                    its_last = []
                rows_all = self._read_arrival_rows(dev, its_last, img=last_im)
                try:
                    z_its = ocr.read_text(last_im, [0.20, 0.10, 0.90, 0.95], scale=3)
                    rows_z = self._read_arrival_rows(dev, z_its, True, img=last_im)
                    if rows_z:
                        rows_all = self._merge_arrival_rows(rows_all, rows_z)
                        log("放大 3 倍读到 %d 行时间：%s"
                            % (len(rows_z),
                               " / ".join(CD.fmt(r["sec"] * 1000) for r in rows_z)))
                except Exception:
                    pass
                sec_next = self._earliest_arrival(rows_all)
                if sec_next <= 0 and arrival_sec > 0:
                    sec_next = max(0, arrival_sec - int(time.time() - arrival_at))
                    log("末帧时间不可采信 → 沿用进界面时的真实抵达时间：" + CD.fmt(sec_next * 1000))
                if left_green:
                    cd.set_sec("train", 300)
                    log("还有列车没发出去，5 分钟后再试")
                elif notice_hit and sec_next <= 0:
                    cd.set_sec("train", 60)
                    log("本轮处理了注意弹窗但无可靠抵达时间 → 1 分钟后再看（不锁 30 分钟）")
                elif sec_next > 0:
                    cd.set_sec("train", sec_next)
                    log("记录列车下一班抵达：" + CD.fmt(sec_next * 1000) +
                        "后（共 %d 行）" % len(rows_all))
                else:
                    # ★ 2026-12-04：读不到带标签的时间时不再 clear()。
                    #   清冷却等于下一轮立刻再进，容易空转；30 分钟兜底。
                    cd.set_sec("train", 1800)
                    log("没读到带「抵达时间」的行 → 不按小时锁冷却，30 分钟后再看")
        finally:
            nav.back_to_main(dev)

        log("本轮：发车 %d 列，交货券补货 %d 次，领归来奖励 %d 列%s"
            % (sent, used, claimed, "（还有绿色按钮没发出去，已存现场）" if left_green else ""))
        return True
