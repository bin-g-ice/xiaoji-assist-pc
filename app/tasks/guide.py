# -*- coding: utf-8 -*-
"""王国向导（移植 APK 功能/王国向导.js）。

左侧指南针图标，右上角挂红数字 = 里面有东西能领。
面板左边四个标签，标签右上角挂红数字 = 这页有能领的：
  每周向导  任务卡横排，卡底亮绿「领取」；领完那张卡左移，露出下一张
            顶部积分进度 100/200/300/400/500 五个宝箱
  活动日历  经常卡「正在加载」，超时就跳过
  周末加码  中间亮绿「领取」= 周末甜蜜补给；底部在线时长 5 个宝箱
  王国前瞻  解锁进度一览，右侧宝箱点亮可点

★ 2026-12-05 用户要求：所有点击必须有模板 / OCR / 图色依据。
  入口不再用固定坐标，改成 OCR 找左侧「王国向导」文字；
  面板 X 用 btn_close_x.png 模板；标签/领取按钮全部 OCR 优先、绿色块兜底。
"""
import numpy as np

from .base import Task
from ..core import features as FEAT, nav, ocr, vision as V

TITLE_TPL = "guide_title.png"
TITLE_BOX = [0.008, 0.025, 0.125, 0.11]
TITLE_THR = 0.80
X_BOX = [0.86, 0.0, 1.0, 0.14]

TAB_WORDS = [
    ("weekly", "每周向导"),
    ("calendar", "活动日历"),
    ("weekend", "周末加码"),
    ("forward", "王国前瞻"),
]
CHEST_NEED = [100, 200, 300, 400, 500]
WEEKLY = {
    "claim_y": (0.500, 0.990),
    "max_claims": 12,
    "chest_y": 0.176,
    "chest_xs": [0.495, 0.575, 0.655, 0.735, 0.815],
    "chest_rw": 0.030,
    "chest_rh": 0.046,
    "score_box": [0.12, 0.17, 0.36, 0.30],
}
WEEKEND = {
    "claim_y": (0.500, 0.990),
    "boxes_y": 0.905,
    "boxes_xs": [0.328, 0.461, 0.597, 0.731, 0.864],
    "box_rw": 0.020,
    "box_rh": 0.018,
}


def _sub(img, box):
    h, w = img.shape[:2]
    x0 = max(0, int(box[0] * w))
    x1 = min(w, int(np.ceil(box[2] * w)))
    y0 = max(0, int(box[1] * h))
    y1 = min(h, int(np.ceil(box[3] * h)))
    if x1 <= x0 or y1 <= y0:
        return None
    return img[y0:y1, x0:x1]


def _red_mask(roi):
    b = roi[:, :, 0].astype(np.int32)
    g = roi[:, :, 1].astype(np.int32)
    r = roi[:, :, 2].astype(np.int32)
    return (r > 180) & (g < 95) & (b < 115)


def _green_mask(roi):
    b = roi[:, :, 0].astype(np.int32)
    g = roi[:, :, 1].astype(np.int32)
    r = roi[:, :, 2].astype(np.int32)
    return (g > 120) & ((g - r) > 35) & ((g - b) > 35)


def red_ratio(img, box):
    roi = _sub(img, box)
    if roi is None or roi.size == 0:
        return 0.0
    return float(_red_mask(roi[::2, ::2]).mean())


def red_pixels(img, box):
    roi = _sub(img, box)
    if roi is None or roi.size == 0:
        return 0
    return int(np.count_nonzero(_red_mask(roi[::2, ::2])))


def has_green(img, nx, ny, rw, rh):
    """一块小区域里有没有「明显的绿」—— 专判宝箱上的绿勾。"""
    h, w = img.shape[:2]
    x0 = max(0, int((nx - rw) * w))
    x1 = min(w, int(np.ceil((nx + rw) * w)))
    y0 = max(0, int((ny - rh) * h))
    y1 = min(h, int(np.ceil((ny + rh) * h)))
    if x1 <= x0 or y1 <= y0:
        return False
    roi = img[y0:y1:2, x0:x1:2]
    if roi.size == 0:
        return False
    return float(_green_mask(roi).mean()) >= 0.05


def green_buttons(img, y0, y1):
    """按列扫描亮绿块，返回 [{cx, cy}]（按 x 排序）。"""
    h, w = img.shape[:2]
    py0 = max(0, int(y0 * h))
    py1 = min(h, int(np.ceil(y1 * h)))
    if py1 <= py0:
        return []
    band = img[py0:py1:6, ::6]
    if band.size == 0:
        return []
    mask = _green_mask(band)              # rows x cols
    rows = mask.shape[0]
    need = max(2, int(rows * 0.35))
    col_cnt = mask.sum(axis=0)
    out = []
    cur = None
    for ci, cnt in enumerate(col_cnt):
        if cnt >= need:
            ys = np.nonzero(mask[:, ci])[0]
            mean_y = float(ys.mean()) if ys.size else 0.0
            if cur is None:
                cur = {"c0": ci, "c1": ci, "ys": [mean_y]}
            else:
                cur["c1"] = ci
                cur["ys"].append(mean_y)
        elif cur is not None:
            out.append(cur)
            cur = None
    if cur is not None:
        out.append(cur)

    res = []
    for s in out:
        wn = (s["c1"] - s["c0"]) * 6 / float(w)
        if wn < 0.035 or wn > 0.14:
            continue
        cx = ((s["c0"] + s["c1"]) * 6 / 2.0) / w
        cy = (py0 + float(np.mean(s["ys"])) * 6) / float(h)
        res.append({"cx": cx, "cy": cy})
    res.sort(key=lambda o: o["cx"])
    return res


class GuideTask(Task):
    key = "guide"
    label = "王国向导"
    daily = False

    # ---------------- 面板开没开 ----------------
    @staticmethod
    def _panel_open(img):
        p = V.find_tpl_pos(img, TITLE_TPL, TITLE_BOX, TITLE_THR)
        return p["score"] >= TITLE_THR

    # ---------------- 开面板：OCR 找左侧「王国向导」 ----------------
    def _open_panel(self, dev):
        log = dev.log
        for i in range(2):
            img = dev.cap()
            if img is None:
                return False
            hit = None
            try:
                for it in ocr.read_text(img, [0.0, 0.10, 0.22, 0.98]):
                    t = (it.get("text") or "").replace(" ", "")
                    if "王国向导" in t:
                        hit = it
                        break
            except Exception:
                pass
            if not hit:
                log("第 %d/2 次：左侧没认出「王国向导」入口 → 不点" % (i + 1))
                return False
            log("点「王国向导」入口 @(%.3f,%.3f)" % (hit["cx"], hit["cy"]))
            dev.tap(hit["cx"], hit["cy"], "OCR:王国向导")
            dev.sleep(2.2)
            for _ in range(3):
                im = dev.cap()
                if im is not None and self._panel_open(im):
                    log("王国向导面板已打开")
                    return True
                dev.sleep(0.9)
            log("第 %d/2 次点图标没打开" % (i + 1))
        return False

    # ---------------- 关面板 ----------------
    def _close_panel(self, dev):
        log = dev.log
        for _ in range(2):
            img = dev.cap()
            if img is None or not self._panel_open(img):
                return
            x = V.find_tpl_pos(img, "btn_close_x.png", X_BOX, 0.68)
            if x["score"] >= 0.68:
                log("点右上 X 关面板 (%.2f) @(%.3f,%.3f)"
                    % (x["score"], x["cx"], x["cy"]))
                dev.tap(x["cx"], x["cy"], "模板:btn_close_x")
                dev.sleep(1.2)
                im = dev.cap()
                if im is None or not self._panel_open(im):
                    return
                continue
            log("没认出右上 X → 按返回键")
            dev.back()
            dev.sleep(1.2)
            im = dev.cap()
            if im is None or not self._panel_open(im):
                return
        img = dev.cap()
        if img is not None and self._panel_open(img):
            nav.back_to_main(dev, 4, log)

    # ---------------- 标签 ----------------
    def _find_tabs(self, img):
        out = []
        try:
            its = ocr.read_text(img, [0.0, 0.10, 0.26, 0.98])
        except Exception:
            its = []
        for key, word in TAB_WORDS:
            best = None
            for it in its:
                t = (it.get("text") or "").replace(" ", "")
                if word not in t:
                    continue
                if it["cx"] > 0.22:
                    continue
                if best is None or it["cx"] < best["cx"]:
                    best = it
            if best:
                out.append({"key": key, "cx": best["cx"], "cy": best["cy"], "src": "ocr"})
        out.sort(key=lambda o: o["cy"])
        return out

    @staticmethod
    def _tab_badge(img, tab):
        box = [tab["cx"] + 0.040, tab["cy"] - 0.125, tab["cx"] + 0.080, tab["cy"] - 0.085]
        return red_pixels(img, box)

    # ---------------- 领取按钮 ----------------
    def _claim_buttons(self, img, y0, y1):
        out = []
        try:
            its = ocr.read_text(img, [0.10, max(0.0, y0 - 0.04), 1.0, min(1.0, y1 + 0.04)])
        except Exception:
            its = []
        for it in its:
            t = (it.get("text") or "").replace(" ", "")
            if len(t) > 4:
                continue
            if "领取" not in t:
                continue
            if it["cy"] < y0 or it["cy"] > y1:
                continue
            if it["cx"] < 0.12 or it["cx"] > 0.99:
                continue
            dup = any(abs(o["cx"] - it["cx"]) < 0.025 and abs(o["cy"] - it["cy"]) < 0.04
                      for o in out)
            if not dup:
                out.append({"cx": it["cx"], "cy": it["cy"], "src": "ocr"})
        if not out:
            for g in green_buttons(img, y0, y1):
                out.append({"cx": g["cx"], "cy": g["cy"], "src": "green"})
        out.sort(key=lambda o: o["cx"])
        return out

    # ---------------- 每周向导 ----------------
    @staticmethod
    def _weekly_score(items):
        box = WEEKLY["score_box"]
        best = None
        for it in items:
            t = (it.get("text") or "").replace(" ", "")
            if not t.isdigit():
                continue
            if not (box[0] <= it["cx"] <= box[2] and box[1] <= it["cy"] <= box[3]):
                continue
            v = int(t)
            if best is None or v > best:
                best = v
        return best

    def _claim_chests(self, dev):
        log = dev.log
        img = dev.cap()
        if img is None:
            return 0
        sbx = WEEKLY["score_box"]
        items = []
        try:
            items = ocr.read_text(img, [max(0, sbx[0] - 0.03), max(0, sbx[1] - 0.03),
                                        min(1, sbx[2] + 0.03), min(1, sbx[3] + 0.03)])
        except Exception:
            pass
        score = self._weekly_score(items)
        log("  本周积分：%s" % ("读不出（不点宝箱）" if score is None else score))
        if score is None:
            return 0
        cy = WEEKLY["chest_y"]
        rw, rh = WEEKLY["chest_rw"], WEEKLY["chest_rh"]
        for i, x in enumerate(WEEKLY["chest_xs"]):
            if i >= len(CHEST_NEED):
                break
            if score < CHEST_NEED[i]:
                continue
            if has_green(img, x, cy, rw, rh):
                continue
            log("  积分 %d ≥ %d，点第 %d 个宝箱 @(%.3f,%.3f)"
                % (score, CHEST_NEED[i], i + 1, x, cy))
            dev.tap(x, cy, "图色:积分宝箱(%d)" % (i + 1))
            dev.sleep(2.4)
            self._dismiss_celebration(dev)
            return 1
        log("  没有可领的积分宝箱（积分 %d）" % score)
        return 0

    def _dismiss_celebration(self, dev):
        log = dev.log
        for _ in range(3):
            img = dev.cap()
            if img is None or self._panel_open(img):
                return
            # 全屏庆祝：认「点击继续/完成」才点
            if nav.tap_continue(dev, img):
                log("  庆祝动画 → 点「点击继续」")
                dev.sleep(1.6)
                continue
            log("  庆祝动画认不出「点击继续」→ 不点")
            return

    def _claim_weekly(self, dev):
        log = dev.log
        y0, y1 = WEEKLY["claim_y"]
        n = 0
        last = (-9.0, -9.0)
        same_n = 0
        skip = set()
        for _ in range(WEEKLY["max_claims"]):
            img = dev.cap()
            if img is None:
                break
            btns = self._claim_buttons(img, y0, y1)
            if not btns:
                log("  任务卡已无可领（领了 %d 张）" % n)
                break
            b = None
            for cand in btns:
                key = "%.2f,%.2f" % (cand["cx"], cand["cy"])
                if key in skip:
                    continue
                b = cand
                break
            if b is None:
                log("  剩下的领取按钮都点过没反应，停手")
                break
            if abs(b["cx"] - last[0]) < 0.012 and abs(b["cy"] - last[1]) < 0.02:
                same_n += 1
            else:
                same_n = 0
            if same_n >= 2:
                skip.add("%.2f,%.2f" % (b["cx"], b["cy"]))
                log("  同一领取点连点 2 次没变化，跳过它")
                same_n = 0
                last = (-9.0, -9.0)
                continue
            last = (b["cx"], b["cy"])
            log("  点任务卡「领取」@(%.3f,%.3f)（%s）第 %d 张"
                % (b["cx"], b["cy"], b["src"], n + 1))
            dev.tap(b["cx"], b["cy"], "OCR:领取" if b["src"] == "ocr" else "图色:亮绿领取")
            n += 1
            dev.sleep(1.1)
        n += self._claim_chests(dev)
        return n

    # ---------------- 周末加码 ----------------
    def _claim_weekend(self, dev):
        log = dev.log
        y0, y1 = WEEKEND["claim_y"]
        n = 0
        img = dev.cap()
        if img is not None:
            btns = self._claim_buttons(img, y0, y1)
            if btns:
                b = btns[0]
                log("  周末甜蜜补给 → 点「领取」@(%.3f,%.3f)" % (b["cx"], b["cy"]))
                dev.tap(b["cx"], b["cy"], "OCR:领取" if b["src"] == "ocr" else "图色:亮绿领取")
                n += 1
                dev.sleep(1.6)
                self._dismiss_celebration(dev)
            else:
                log("  周末甜蜜补给没有可领按钮")
        # 底部在线时长宝箱：有绿勾=已领，不点
        img = dev.cap()
        if img is not None:
            for i, x in enumerate(WEEKEND["boxes_xs"]):
                if has_green(img, x, WEEKEND["boxes_y"], WEEKEND["box_rw"], WEEKEND["box_rh"]):
                    continue
                log("  在线时长宝箱第 %d 个没打勾 → 点它 @(%.3f,%.3f)"
                    % (i + 1, x, WEEKEND["boxes_y"]))
                dev.tap(x, WEEKEND["boxes_y"], "图色:在线宝箱(%d)" % (i + 1))
                dev.sleep(1.8)
                self._dismiss_celebration(dev)
                n += 1
                break
        return n

    # ---------------- 主流程 ----------------
    def run(self, dev):
        log = dev.log
        enabled = {k for k in ("weekly", "calendar", "weekend", "forward")
                   if FEAT.on("guide", k)}
        if not enabled:
            log("王国向导：所有子功能均未勾选 → 跳过")
            return True
        if not nav.back_to_main(dev, log=log):
            log("王国向导：回不到主界面")
            return False
        dev.sleep(0.8)

        img = dev.cap()
        if img is None:
            return False
        # 入口角标：有红点才有东西可领；没红点直接跳过，不白开面板
        badge = None
        try:
            for it in ocr.read_text(img, [0.0, 0.10, 0.22, 0.98]):
                t = (it.get("text") or "").replace(" ", "")
                if "王国向导" in t:
                    badge = it
                    break
        except Exception:
            pass
        if badge:
            ratio = red_ratio(img, [badge["cx"] + 0.005, badge["cy"] - 0.036,
                                    badge["cx"] + 0.031, badge["cy"] - 0.002])
            log("王国向导入口红点占比 %.3f（阈值 0.15）" % ratio)
            if ratio < 0.15:
                # ★ 2026-12-06：入口没有红点 = 没有可领的，是正常空状态，
                #   算任务完成（跳过），不要标成「未完成」误报失败。
                log("王国向导：入口没有红点 → 没有可领的，跳过")
                return True

        if not self._open_panel(dev):
            log("王国向导：面板打不开")
            return False

        total = 0
        had_badge = False
        img = dev.cap()
        tabs = self._find_tabs(img) if img is not None else []
        if not tabs:
            log("王国向导：没认出任何标签文字 → 不盲点标签，直接关面板")
            self._close_panel(dev)
            return False
        log("王国向导：认出 %d 个标签（%s）"
            % (len(tabs), "/".join(t["key"] for t in tabs)))

        for tab in tabs:
            if tab["key"] not in enabled:
                log("标签「%s」未勾选 → 跳过" % tab["key"])
                continue
            img = dev.cap()
            if img is None:
                break
            if not self._panel_open(img):
                log("面板意外关闭，重开一次")
                if not self._open_panel(dev):
                    break
                img = dev.cap()
                if img is None:
                    break
            npix = self._tab_badge(img, tab)
            log("标签「%s」红点像素 %d" % (tab["key"], npix))
            if npix < 80:
                continue
            had_badge = True
            log("切到标签「%s」@(%.3f,%.3f)" % (tab["key"], tab["cx"], tab["cy"]))
            dev.tap(tab["cx"], tab["cy"], "OCR:" + tab["key"])
            dev.sleep(1.8)
            if tab["key"] == "weekly":
                total += self._claim_weekly(dev)
            elif tab["key"] == "weekend":
                total += self._claim_weekend(dev)
            else:
                # 活动日历 / 王国前瞻：领按钮同样走 OCR / 绿色块
                y0, y1 = WEEKLY["claim_y"]
                im = dev.cap()
                btns = self._claim_buttons(im, y0, y1) if im is not None else []
                if not btns:
                    log("  标签「%s」没有可领按钮" % tab["key"])
                for b in btns[:6]:
                    log("  标签「%s」点「领取」@(%.3f,%.3f)" % (tab["key"], b["cx"], b["cy"]))
                    dev.tap(b["cx"], b["cy"], "OCR:领取")
                    dev.sleep(1.2)
                    self._dismiss_celebration(dev)
                    total += 1

        log("王国向导：本轮共领 %d 项" % total)
        self._close_panel(dev)
        nav.back_to_main(dev, log=log)
        return total > 0 or not had_badge
