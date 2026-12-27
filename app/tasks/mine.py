# -*- coding: utf-8 -*-
"""矿山（移植 APK 功能/矿山.js）：王国活动→矿山
→ 矿山战斗清卡（黄色快转，不限轮数）
→ 解除洋菜冻（全部领取 / 配置空位 / 按最早完成时间冷却）
→ 勘查（含矿车强化）→ 开采（矿脉卡/饼干/开始开采/顶部倒计时读全）。
全部点击走模板 / OCR / 图色证据，认不出就不点。"""
import re

import numpy as np

from .base import Task
from ..core import cooldown as CD, features as FEAT, nav, ocr, vision as V

BOX = {
    "mineEntry": [0.0, 0.10, 1.0, 0.62],
    "prospectBtn": [0.66, 0.76, 0.92, 1.0],
    "digBtn": [0.90, 0.76, 1.0, 1.0],
    "title": [0.0, 0.0, 0.32, 0.13],
    "stopProspect": [0.25, 0.84, 0.75, 1.0],
    "infoStart": [0.30, 0.53, 0.75, 0.82],
    "stopConfirm": [0.45, 0.62, 0.78, 0.82],
    "startConfirm": [0.45, 0.62, 0.80, 0.82],
    "clickDone": [0.36, 0.86, 0.70, 1.0],
    "complete": [0.28, 0.02, 0.72, 0.20],
    "autoProspect": [0.25, 0.62, 0.55, 0.85],
    "prospectStart": [0.66, 0.82, 1.0, 1.0],
    "digStart": [0.70, 0.82, 1.0, 1.0],
    "digAuto": [0.80, 0.42, 0.97, 0.60],
    "digConfirm": [0.45, 0.62, 0.78, 0.82],
    "cookieConfirm": [0.33, 0.84, 0.72, 1.0],
    "cookieAuto": [0.78, 0.84, 1.0, 1.0],
    "cardList": [0.36, 0.0, 0.72, 0.15],
    "cardSelect": [0.0, 0.68, 0.35, 0.93],
    "closeX": [0.93, 0.0, 1.0, 0.13],
}
SLOT_BOX = [0.0, 0.08, 1.0, 0.46]
SLOT_X = [0.094, 0.289, 0.484, 0.680, 0.875, 0.952]
SLOT_Y = 0.272

CART_BTN = [0.284, 0.828]
CART_DOT_BTN = [0.431, 0.792]
CART_PARTS = [
    [0.081, 0.228], [0.081, 0.528], [0.081, 0.794],
    [0.916, 0.239], [0.916, 0.528], [0.916, 0.808],
]
CART_DOTS = [
    [0.130, 0.167], [0.130, 0.408], [0.130, 0.649],
    [0.974, 0.167], [0.974, 0.408], [0.974, 0.649],
]


def merge_rows(items, ymax):
    arr = []
    for it in items or []:
        if it["cy"] > ymax:
            continue
        arr.append({"text": re.sub(r"\s+", "", it["text"]), "cx": it["cx"], "cy": it["cy"]})
    arr.sort(key=lambda d: (d["cy"], d["cx"]))
    rows = []
    for it in arr:
        placed = False
        for r in rows:
            if abs(it["cy"] - r["cy"]) < 0.02 and abs(it["cx"] - r["x2"]) < 0.13:
                r["text"] += it["text"]
                r["x2"] = it["cx"]
                placed = True
                break
        if not placed:
            rows.append({"text": it["text"], "cy": it["cy"], "x2": it["cx"]})
    return rows


class MineTask(Task):
    key = "mine"
    label = "矿山"
    long_running = True       # 可能连跑 >10 分钟：优先时段活动快开放时先让路

    def __init__(self):
        self._cart_checked = False

    # ---------------- 基础识别 ----------------
    @staticmethod
    def _hit_tpl(img, name, box, thr):
        p = V.find_tpl_pos(img, name, box, thr)
        return p if p["score"] >= thr else None

    def _green_hit(self, img, name, box, thr):
        p = self._hit_tpl(img, name, box, thr)
        if not p:
            return None
        g = V.greenness(img, p["cx"], p["cy"], 0.050, 0.030)
        return p if g >= 15 else None

    @staticmethod
    def _plus_at(img, cx, cy):
        h, w = img.shape[:2]
        px, py = int(round(cx * w)), int(round(cy * h))
        rx, ry = int(round(w * 0.015)), int(round(h * 0.022))

        def orange(x, y):
            x = min(w - 1, max(0, x))
            y = min(h - 1, max(0, y))
            b, g, r = (int(v) for v in img[y, x])
            return r > 150 and 70 < g < 165 and b < 135 and (r - b) > 55

        hit = total = 0
        for d in range(-ry, ry + 1, 3):
            total += 1
            if orange(px, py + d):
                hit += 1
        for d in range(-rx, rx + 1, 3):
            total += 1
            if orange(px + d, py):
                hit += 1
        return hit / float(total) if total else 0.0

    def _find_plus(self, img):
        p = self._hit_tpl(img, "mine_slot_empty.png", [0.0, 0.05, 1.0, 0.50], 0.80)
        if p:
            return p
        best = None
        best_score = 0.45
        for x in SLOT_X:
            sc = self._plus_at(img, x, SLOT_Y)
            if sc > best_score:
                best_score = sc
                best = {"cx": x, "cy": SLOT_Y, "score": sc, "src": "空槽加号"}
        return best

    @staticmethod
    def _word_hit(img, words, box=None):
        try:
            region = None
            if box:
                region = [max(0, box[0] - 0.02), max(0, box[1] - 0.02),
                          min(1, box[2] + 0.02), min(1, box[3] + 0.02)]
            items = ocr.read_text(img, region) if region else ocr.read_text(img)
            for it in items:
                t = it["text"]
                if not t or len(t) > 12:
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

    @staticmethod
    def _word_hit_zoom(img, words, box=None):
        try:
            for it in ocr.read_text(img, box or [0, 0, 1, 1], scale=2):
                t = it["text"]
                if not t or len(t) > 16:
                    continue
                if any(w in t for w in words):
                    return {"cx": it["cx"], "cy": it["cy"], "score": 0.8}
        except Exception:
            pass
        return None

    def _bright_stop_btn(self, img):
        p = V.color_point(img, "#0da6df", 55, [0.25, 0.84, 0.72, 1.0])
        if p and p["n"] >= 120:
            return p
        return None

    def _stop_candidate(self, img):
        p = self._hit_tpl(img, "mine_stop_prospect.png", BOX["stopProspect"], 0.70)
        if p:
            return p
        o = self._word_hit(img, ["停止勘查", "停止勘察"], BOX["stopProspect"])
        if o:
            return o
        z = self._word_hit_zoom(img, ["停止勘查", "停止勘察"], BOX["stopProspect"])
        if z:
            return z
        bp = self._bright_stop_btn(img)
        if bp:
            return {"cx": bp["cx"], "cy": bp["cy"], "score": 0.85, "text": "亮蓝停止按钮"}
        return None

    def _in_mine(self, img):
        return self._hit_tpl(img, "mine_title.png", BOX["title"], 0.84) is not None

    def _in_prospect(self, img):
        return self._hit_tpl(img, "mine_prospect_title.png", BOX["title"], 0.82) is not None

    def _in_dig(self, img):
        return self._hit_tpl(img, "mine_dig_title.png", BOX["title"], 0.82) is not None

    def _wait_screen(self, dev, fn, tries=8, gap=1.0):
        for i in range(tries or 8):
            if i:
                dev.sleep(gap or 1.0)
            im = dev.cap()
            if im is None:
                continue
            if nav.dismiss_net_dialog(dev, im):
                continue
            if nav.tap_story(dev, im):
                continue
            try:
                if fn(im):
                    return True
            except Exception:
                pass
        return False

    # ---------------- 入口 ----------------
    def _enter_via_kingdom_event(self, dev):
        log = dev.log
        img = dev.cap()
        if img is None:
            return False
        panel_words = ("许愿树", "热气球", "熊熊果冻列车", "研究室", "地精",
                       "矿山", "相约之亭", "竞技场", "大骚动", "通行证")
        card = None
        panel_seen = False
        for attempt in range(3):
            cur = dev.cap() if attempt else img
            if cur is None:
                return False
            ep = nav.tap_kingdom_event(dev, cur)
            if not ep:
                if attempt == 0:
                    dev.save_fail_shot("mine_kingdom_entry", cur)
                    log("没认出「王国活动」入口")
                return False
            if attempt:
                log("王国活动面板没打开 → 再点一次入口（第 %d 次）" % (attempt + 1))
            dev.sleep(1.0)
            panel_seen = False
            miss = 0
            for _ in range(5):
                im = dev.cap()
                if im is not None:
                    if nav.dismiss_net_dialog(dev, im):
                        dev.sleep(1.0)
                        continue
                    try:
                        its = ocr.read_text(im)
                        for it in its:
                            s = it["text"]
                            if ("地底矿山" in s or s == "矿山") and it["cy"] > 0.30:
                                card = it
                                break
                        if not card:
                            for it in its:
                                s = it["text"]
                                if any(w in s for w in panel_words) and \
                                        0.16 <= it["cx"] <= 0.84 and \
                                        0.22 <= it["cy"] <= 0.86:
                                    panel_seen = True
                                    break
                    except Exception:
                        pass
                if card:
                    break
                if panel_seen:
                    miss = 0
                else:
                    miss += 1
                    if miss >= 2:
                        # 两次都没看到任何活动卡片 → 面板没打开，马上重点入口
                        break
                dev.sleep(0.7)
            if card or panel_seen:
                break
        if not card:
            dev.save_fail_shot("mine_card_missing")
            log("王国活动面板里没找到「矿山」入口")
            return False
        log("王国活动 → 点「未知的地底矿山」@(%.3f,%.3f)" % (card["cx"], card["cy"]))
        dev.tap(card["cx"], card["cy"], "OCR:王国活动矿山入口")
        ok = self._wait_screen(dev, lambda im: self._in_mine(im) or self._in_prospect(im) or self._in_dig(im),
                               25, 1.0)
        if not ok:
            dev.save_fail_shot("mine_enter_fail")
            log("王国活动入口没进到矿山")
            return False
        return True

    def _enter_mine(self, dev):
        log = dev.log
        if not nav.back_to_main(dev):
            return False
        dev.sleep(0.6)
        if self._enter_via_kingdom_event(dev):
            return True
        log("王国活动入口没进去 → 改走「冒险→成长→矿山」")
        if not nav.back_to_main(dev):
            return False
        dev.sleep(0.6)
        img = dev.cap()
        if img is not None and nav.dismiss_net_dialog(dev, img):
            dev.sleep(0.6)
            img = dev.cap()
        if img is None:
            return False
        adv = self._hit_tpl(img, "btn_adv.png", [0.815, 0.855, 0.975, 0.975], 0.85)
        if not adv:
            dev.save_fail_shot("mine_adv_missing", img)
        if not adv:
            log("没认出「冒险」入口")
            return False
        dev.tap(adv["cx"], adv["cy"], "模板:冒险")
        dev.sleep(1.2)
        g = None
        for _ in range(4):
            im = dev.cap()
            if im is not None:
                if nav.dismiss_net_dialog(dev, im):
                    dev.sleep(1.0)
                    continue
                g = self._word_hit(im, ["成长"], [0.10, 0.90, 0.95, 1.0])
            if g:
                break
            dev.sleep(0.8)
        if not g:
            log("没找到「成长」入口")
            nav.back_to_main(dev)
            return False
        dev.tap(g["cx"], g["cy"], "OCR:成长")
        dev.sleep(1.2)

        card = None
        locked = False
        for _ in range(10):
            if card or locked:
                break
            img2 = dev.cap()
            if img2 is not None:
                if nav.dismiss_net_dialog(dev, img2):
                    dev.sleep(1.0)
                    continue
                try:
                    all_txt = "".join(it["text"] for it in ocr.read_text(img2))
                    if "饼干城堡达到" in all_txt or ("饼干城堡" in all_txt and "解锁" in all_txt):
                        locked = True
                except Exception:
                    pass
                if not locked:
                    p = self._hit_tpl(img2, "mine_entry.png", BOX["mineEntry"], 0.80)
                    if p:
                        card = p
                    else:
                        w = self._word_hit(img2, ["矿山"], BOX["mineEntry"])
                        if w:
                            card = w
            if not card and not locked:
                dev.sleep(1.0)
        if locked:
            log("矿山未解锁（饼干城堡达到Lv.6后解锁）→ 3 小时后再看")
            cd = CD.Cooldown(dev.serial)
            cd.set_sec("mine_prospect", 3 * 3600)
            cd.set_sec("mine_dig", 3 * 3600)
            nav.back_to_main(dev)
            return "skip"
        if not card:
            log("没找到「矿山」卡片")
            dev.save_fail_shot("mine_card")
            nav.back_to_main(dev)
            return False
        log("点「矿山」卡片 @(%.3f,%.3f)" % (card["cx"], card["cy"]))
        dev.tap(card["cx"], card["cy"], "模板:矿山卡片")
        ok = self._wait_screen(dev, lambda im: self._in_mine(im) or self._in_prospect(im) or self._in_dig(im),
                               25, 1.0)
        if not ok:
            log("没进到矿山界面")
            dev.save_fail_shot("mine_enter")
            nav.back_to_main(dev)
            return False
        return True

    def _tap_mine_btn(self, dev, name, box, words):
        img = dev.cap()
        if img is None:
            return False
        p = self._hit_tpl(img, name, box, 0.80)
        if not p:
            w = self._word_hit(img, words, box)
            p = w
        if not p:
            return False
        dev.tap(p["cx"], p["cy"], "模板:" + name if "score" in p else "OCR:" + words[0])
        return True

    # ---------------- X 与点击完成 ----------------
    @staticmethod
    def _sys_close_btn(img):
        """右上角系统蓝色 X：返回蓝色像素重心 {cx,cy,score}，没有返回 None。
        ★ 2026-12-05：原来只返回 True/False 再去点固定坐标，现在直接把识别到的
          蓝色 X 重心当落点，不再猜位置。"""
        h, w = img.shape[:2]
        x0, x1 = int(round(0.955 * w)), w - 1
        y0, y1 = int(round(0.018 * h)), int(round(0.105 * h))
        roi = img[y0:y1 + 1, x0:x1 + 1]
        if roi.size == 0:
            return None
        b = roi[:, :, 0].astype(int)
        g = roi[:, :, 1].astype(int)
        r = roi[:, :, 2].astype(int)
        mask = (b > 180) & (g > 110) & (r < 130) & ((b - r) > 90)
        n = int(np.count_nonzero(mask))
        if n < (roi.shape[0] * roi.shape[1]) * 0.22:
            return None
        ys, xs = np.nonzero(mask)
        return {"cx": (x0 + float(xs.mean())) / w,
                "cy": (y0 + float(ys.mean())) / h,
                "score": 1.0}

    def _find_click_done(self, img):
        if self._word_hit(img, ["停止勘查", "勘查第", "勘查进行", "矿车管理", "强化矿车"], [0.0, 0.10, 1.0, 1.0]):
            return None
        for name, box, thr in (
                ("mine_click_done9.png", [0.30, 0.86, 0.80, 1.0], 0.72),
                ("mine_click_done10.png", [0.30, 0.86, 0.80, 1.0], 0.72),
                ("mine_click_done11.png", [0.30, 0.86, 0.80, 1.0], 0.72),
                ("mine_click_done8.png", [0.30, 0.86, 0.80, 1.0], 0.72),
                ("mine_click_done7.png", [0.30, 0.86, 0.80, 1.0], 0.74),
                ("mine_click_done6.png", [0.28, 0.86, 0.80, 1.0], 0.70),
                ("mine_click_done5.png", [0.28, 0.86, 0.80, 1.0], 0.72),
                ("mine_click_done4.png", [0.28, 0.86, 0.80, 1.0], 0.72),
                ("mine_click_done3.png", [0.28, 0.86, 0.74, 1.0], 0.72),
                ("mine_click_done2.png", [0.28, 0.86, 0.74, 1.0], 0.68),
                ("mine_click_done.png", [0.28, 0.86, 0.74, 1.0], 0.70)):
            tp = V.find_tpl_pos(img, name, box, thr)
            if tp["score"] >= thr:
                return {"cx": tp["cx"], "cy": tp["cy"], "text": "点击完成(" + name + ")"}
        w = self._word_hit(img, ["点击完成", "点击继续", "点击画面"], [0.20, 0.82, 0.80, 1.0])
        if w and len(w["text"]) <= 8:
            return w
        w2 = self._word_hit_zoom(img, ["点击完成", "点击继续"], [0.20, 0.82, 0.80, 1.0])
        if w2:
            return w2
        bt = V.bright_text(img, [0.36, 0.90, 0.66, 0.965], 0.003)
        if bt["score"] > 0:
            return {"cx": 0.500, "cy": 0.930, "text": "底部亮字(固定点)"}
        bt2 = V.bright_text(img, [0.43, 0.90, 0.57, 0.96], 0.002)
        if bt2["score"] > 0:
            return {"cx": bt2["cx"], "cy": bt2["cy"], "text": "小区域亮字"}
        h, w = img.shape[:2]
        wx0, wx1 = int(round(0.42 * w)), int(round(0.60 * w))
        wy0, wy1 = int(round(0.90 * h)), int(round(0.965 * h))
        roi = img[wy0:wy1:2, wx0:wx1:2]
        if roi.size:
            b = roi[:, :, 0].astype(int)
            g = roi[:, :, 1].astype(int)
            r = roi[:, :, 2].astype(int)
            mn = np.minimum(np.minimum(r, g), b)
            mxx = np.maximum(np.maximum(r, g), b)
            mask = (mn > 155) & ((mxx - mn) < 85)
            total = mask.size
            wm = int(mask.sum())
            if wm > 0 and total > 0 and wm / float(total) > 0.003:
                ys, xs = mask.nonzero()
                return {"cx": (xs.mean() * 2 + wx0) / w, "cy": (ys.mean() * 2 + wy0) / h,
                        "text": "暖白字(固定区)"}
        return None

    def _close_sub(self, dev):
        log = dev.log
        img = dev.cap()
        if img is not None:
            cont = self._find_click_done(img)
            if cont:
                log("残留界面是结算页 → 点「%s」" % cont.get("text", "点击完成"))
                dev.tap(cont["cx"], cont["cy"], "模板:矿山结算点击完成")
                dev.sleep(1.4)
                return
            x = self._hit_tpl(img, "btn_close_x.png", BOX["closeX"], 0.68)
            if x:
                log("点右上 X 返回矿山主界面")
                dev.tap(x["cx"], x["cy"], "模板:关闭矿山子界面")
                dev.sleep(1.4)
                return
            sys_x = self._sys_close_btn(img)
            if sys_x:
                log("右上系统 X（红角标干扰模板）→ 按蓝色像素重心点它 @(%.3f,%.3f)"
                    % (sys_x["cx"], sys_x["cy"]))
                dev.tap(sys_x["cx"], sys_x["cy"], "图色:矿山右上系统X(重心)")
                dev.sleep(1.4)
                return
        log("认不出 X，按返回键")
        dev.back()
        dev.sleep(1.4)
        chk = dev.cap()
        if chk is not None and not self._in_mine(chk):
            log("按返回键后没回矿山主界面 → 再按一次返回键")
            dev.back()
            dev.sleep(1.4)

    # ---------------- 矿山战斗（2026-12-05 从 APK 移植） ----------------
    #   流程：矿山主界面 → 右下「矿山战斗」→ 面板里有战斗卡就点黄色快转
    #   →「使用时间快转发条」弹窗 →「最多」→ 绿色「快转」→ 结算「点击完成」
    #   → 回面板继续，直到没有快转按钮（卡已清空）。
    #   ★ 用户要求：全部走模板 / OCR / 图色证据，认不出就不点。
    def _yellow_ratio(self, img, nx, ny):
        """快转按钮的黄色像素比例（模板失效时的图色证据，实测 RGB≈255,209,0）。"""
        h, w = img.shape[:2]
        x0 = max(0, int(round((nx - 0.022) * w)))
        x1 = min(w - 1, int(round((nx + 0.022) * w)))
        y0 = max(0, int(round((ny - 0.030) * h)))
        y1 = min(h - 1, int(round((ny + 0.030) * h)))
        if x1 <= x0 or y1 <= y0:
            return 0.0
        roi = img[y0:y1:3, x0:x1:3]
        if roi.size == 0:
            return 0.0
        b = roi[:, :, 0].astype(np.int32)
        g = roi[:, :, 1].astype(np.int32)
        r = roi[:, :, 2].astype(np.int32)
        hit = (r > 200) & (g > 150) & (b < 80) & ((r - b) > 130)
        return float(hit.mean())

    def _find_fast_btn(self, img):
        """找黄色快转按钮：模板优先，认不出退回黄色像素判据。"""
        p = self._hit_tpl(img, "mine_fast_forward.png", [0.28, 0.80, 0.47, 0.98], 0.72)
        if p:
            return p
        ratio = self._yellow_ratio(img, 0.372, 0.878)
        if ratio > 0.15:
            return {"cx": 0.372, "cy": 0.878, "score": ratio, "src": "黄色快转"}
        return None

    def _battle_panel_open(self, img):
        if self._word_hit(img, ["矿山战斗"], [0.35, 0.03, 0.65, 0.17]):
            return True
        # 面板底部按钮：老版本叫「进入战斗」，新版关卡准备页叫「战斗开始」
        if self._word_hit(img, ["进入战斗", "战斗开始"]):
            return True
        # 快转弹窗/结算层开着时也算面板已打开，避免被 _ensure_mine_main 当残留界面关掉
        if self._word_hit(img, ["使用时间快转发条", "时间快转完成", "快转发条"]):
            return True
        if self._word_hit(img, ["未持有矿山战斗卡", "请进行勘查获得卡片"]):
            return True
        return False

    def _battle_empty(self, img):
        return self._word_hit(img, ["未持有矿山战斗卡", "请进行勘查获得卡片"]) is not None

    def _ensure_mine_main(self, dev, tries=3):
        """确保回到矿山主界面；不在（战斗/解冻面板还开着）就先关掉。"""
        log = dev.log
        for _ in range(tries or 3):
            im = dev.cap()
            if im is None:
                return False
            ok = self._in_mine(im)
            modal = self._battle_panel_open(im)
            if ok and not modal:
                return True
            log("当前不在矿山主界面 → 先关闭残留界面")
            self._close_sub(dev)
            dev.sleep(0.8)
        im = dev.cap()
        return im is not None and self._in_mine(im)

    def _run_battle(self, dev):
        """矿山战斗：快转清卡直到没有快转按钮。返回 "ok" / "fail"。"""
        log = dev.log
        img = dev.cap()
        if img is None:
            return "fail"
        entry = self._hit_tpl(img, "mine_battle_entry.png", [0.85, 0.62, 1.0, 0.88], 0.80)
        if entry:
            log("矿山战斗入口 @(%.3f,%.3f) 模板(%.2f)"
                % (entry["cx"], entry["cy"], entry.get("score", 0)))
            dev.tap(entry["cx"], entry["cy"], "模板:mine_battle_entry")
        else:
            hit = self._word_hit(img, ["矿山战斗", "进入战斗"])
            if hit:
                log("矿山战斗入口 → OCR「%s」" % hit["text"])
                dev.tap(hit["cx"], hit["cy"], "OCR:" + hit["text"])
            else:
                log("没认出「矿山战斗」入口（模板/OCR 都没中）→ 不点，跳过战斗（正常空状态）")
                return "skip"
        dev.sleep(2.0)

        opened = False
        for _ in range(8):
            im = dev.cap()
            if im is None:
                break
            if nav.dismiss_net_dialog(dev, im, log):
                dev.sleep(1.0)
                continue
            if self._battle_panel_open(im):
                opened = True
                break
            dev.sleep(0.9)
        if not opened:
            # 点了入口但没面板：实测多数是「没有战斗卡」的 toast 一闪而过，
            # 画面仍停在矿山主界面。这是正常空状态，不必存失败截图。
            last = dev.cap()
            if last is not None and self._in_mine(last):
                log("矿山战斗入口点了没开面板，仍在矿山主界面 → 跳过战斗（无卡）")
                return "skip"
            log("没进到矿山战斗面板")
            return "fail"

        # 不限制轮数：没有快转按钮就是卡清空了（80 轮只是防死循环）
        rounds = 0
        for _ in range(80):
            frame = dev.cap()
            if frame is None:
                return "fail"
            if nav.dismiss_net_dialog(dev, frame, log):
                continue
            if nav.tap_story(dev, frame, log):
                continue
            fast = self._find_fast_btn(frame)
            no_card = self._battle_empty(frame)
            if not fast:
                log("矿山战斗卡已清空（未持有战斗卡）" if no_card
                    else "战斗面板已无快转按钮，结束清卡")
                break
            rounds += 1
            log("点快转（第 %d 轮）%s" % (rounds, "（" + fast["src"] + "）" if fast.get("src") else ""))
            dev.tap(fast["cx"], fast["cy"], "模板:矿山快转")
            dev.sleep(0.6)

            # 等「使用时间快转发条」弹窗：OCR 文字 → 绿色「快转」按钮判据
            win = False
            for _ in range(5):
                di = dev.cap()
                if di is None:
                    break
                if self._word_hit(di, ["使用时间快转发条", "快转发条"]):
                    win = True
                else:
                    win = V.greenness(di, 0.500, 0.749, 0.060, 0.030) >= 25
                if win:
                    break
                dev.sleep(0.8)
            if not win:
                log("快转弹窗没出现（可能时间快转发条用完了）→ 结束清卡")
                break

            # 「最多」：OCR 找文字，认不出就不点（默认就是最大数量）
            dimg = dev.cap()
            if dimg is not None:
                mx = self._word_hit(dimg, ["最多"], [0.52, 0.55, 0.78, 0.70])
                if mx:
                    log("点「最多」@(%.3f,%.3f)" % (mx["cx"], mx["cy"]))
                    dev.tap(mx["cx"], mx["cy"], "OCR:最多")
                    dev.sleep(0.8)
                else:
                    log("没认出「最多」按钮 → 不点（默认数量）")
            # 绿色「快转」：OCR 文字优先，其次绿色判据定位
            goimg = dev.cap()
            go = None
            if goimg is not None:
                go = self._word_hit(goimg, ["快转"], [0.38, 0.68, 0.66, 0.84])
            if go:
                log("点绿色「快转」@(%.3f,%.3f)" % (go["cx"], go["cy"]))
                dev.tap(go["cx"], go["cy"], "OCR:快转")
            else:
                log("没认出「快转」按钮 → 不点，结束清卡")
                break
            dev.sleep(1.6)

            # 结算层「时间快转完成」→「点击完成」
            settled = False
            for _ in range(3):
                simg = dev.cap()
                if simg is None:
                    break
                sc = self._find_click_done(simg)
                if not sc:
                    dev.sleep(0.9)
                    continue
                log("快转结算 → 点「%s」" % sc.get("text", "点击完成"))
                dev.tap(sc["cx"], sc["cy"], "模板:快转结算点击完成")
                dev.sleep(1.3)
                settled = True
                break
            if not settled:
                nav.settle_done(dev, 2, log)
            dev.sleep(0.6)

        # 关面板回矿山主界面（面板内嵌白色 X），确认真的关掉
        for ct in range(3):
            cm = dev.cap()
            if cm is None:
                break
            if not self._battle_panel_open(cm):
                break
            # ★ 2026-12-08 实机：矿山战斗面板的 X 是蓝色圆钮，位置比旧框低，
            # 旧框 [0.82,0.04,0.98,0.18] 两个模板都 0.000；放宽后 btn_close_x 命中 0.856。
            xp = self._hit_tpl(cm, "mine_white_x.png", [0.75, 0.0, 1.0, 0.30], 0.80)
            if not xp:
                xp = self._hit_tpl(cm, "btn_close_x.png", [0.75, 0.0, 1.0, 0.30], 0.80)
            if xp:
                log("关闭矿山战斗面板（第 %d 次）" % (ct + 1))
                dev.tap(xp["cx"], xp["cy"], "模板:矿山战斗面板X")
            else:
                log("没认出战斗面板 X → 按返回键")
                dev.back()
            dev.sleep(1.2)
        return "ok"

    # ---------------- 解除洋菜冻（2026-12-05 从 APK 移植） ----------------
    #   完成的 → 「全部领取」→ 收「已获得」结算层；
    #   空位 →「配置」→ 弹窗「选择」→ 开始 12 小时解冻；
    #   最后读三个槽最早完成时间设冷却 mine_agar。
    def _agar_no_item(self, img):
        try:
            for it in ocr.read_text(img, [0.05, 0.15, 0.95, 0.98]):
                t = (it.get("text") or "").replace(" ", "")
                if "未持有洋菜冻" in t or ("洋菜冻道具" in t and "未持有" in t):
                    return True
        except Exception:
            pass
        return False

    def _agar_config_btns(self, img):
        """解冻面板上所有「配置」按钮（空位），按 x 排序。"""
        out = []
        try:
            for it in ocr.read_text(img, [0.0, 0.52, 1.0, 0.88]):
                t = (it.get("text") or "").replace(" ", "")
                if t != "配置":
                    continue
                if it["cy"] < 0.55 or it["cy"] > 0.85:
                    continue
                out.append(it)
        except Exception:
            pass
        # OCR 偶尔读不到蓝底白字「配置」→ 按三个槽位分别用模板补
        if img is not None and len(out) < 3:
            for bx in ([0.15, 0.62, 0.40, 0.76],
                       [0.40, 0.62, 0.65, 0.76],
                       [0.65, 0.62, 0.90, 0.76]):
                tp = self._hit_tpl(img, "mine_agar_config.png", bx, 0.82)
                if not tp:
                    continue
                if any(abs(o["cx"] - tp["cx"]) < 0.10 for o in out):
                    continue
                out.append({"cx": tp["cx"], "cy": tp["cy"], "text": "配置", "src": "tpl"})
        out.sort(key=lambda o: o["cx"])
        return out

    def _read_agar_remain(self, img, log=None):
        """读三个槽里最早的解冻剩余秒数；读不出返回 0。"""
        best = 0
        dbg = []
        try:
            rows = merge_rows(ocr.read_text(img, [0.0, 0.15, 1.0, 0.90]), 0.85)
        except Exception:
            return 0
        for r in rows:
            t = CD.norm_timer_text(r.get("text") or "")
            if not t or "天" in t:
                continue
            if "小时" not in t and "分" not in t:
                continue
            # 「小时」出现但小时数缺数字 → 只读「X分」会严重低估，丢弃
            if "小时" in t and not re.search(r"(\d+)\s*小时", t):
                continue
            sec = CD.parse_seconds(t)
            if sec > 0:
                if len(dbg) < 5:
                    dbg.append("%s=%d" % (t, sec))
                if not best or sec < best:
                    best = sec
        if dbg and log:
            log("洋菜冻倒计时候选：" + " | ".join(dbg))
        return best

    def _run_agar(self, dev):
        """解除洋菜冻：领完成的 + 配置空位 + 按最快完成时间设冷却。"""
        log = dev.log
        img = dev.cap()
        if img is None:
            return "fail"
        entry = self._hit_tpl(img, "mine_agar_entry.png", [0.17, 0.78, 0.36, 1.0], 0.80)
        if entry:
            log("解除洋菜冻入口 @(%.3f,%.3f) 模板(%.2f)"
                % (entry["cx"], entry["cy"], entry.get("score", 0)))
            dev.tap(entry["cx"], entry["cy"], "模板:mine_agar_entry")
        else:
            hit = self._word_hit(img, ["解除洋菜冻", "洋菜冻"])
            if hit:
                log("解除洋菜冻入口 → OCR「%s」" % hit["text"])
                dev.tap(hit["cx"], hit["cy"], "OCR:" + hit["text"])
            else:
                log("没认出「解除洋菜冻」入口（模板/OCR 都没中）→ 不点，跳过解冻")
                return "fail"
        dev.sleep(0.7)

        opened = False
        for _ in range(12):
            im = dev.cap()
            if im is None:
                break
            if nav.dismiss_net_dialog(dev, im, log):
                dev.sleep(0.8)
                continue
            if self._word_hit(im, ["解除洋菜冻"], [0.35, 0.04, 0.68, 0.20]):
                opened = True
                break
            dev.sleep(0.55)
        if not opened:
            log("没进到解除洋菜冻面板")
            return "fail"

        # ① 有完成的 → 全部领取 → 收「已获得」结算层
        f0 = dev.cap()
        has_done = f0 is not None and self._word_hit(
            f0, ["洋菜冻解除完成", "解除完成", "领取奖励"]) is not None
        if has_done:
            log("有解冻完成的洋菜冻 → 点「全部领取」")
            aimg = dev.cap()
            ap = (self._hit_tpl(aimg, "mine_agar_claim_all.png",
                                [0.60, 0.75, 0.90, 0.90], 0.82) if aimg is not None else None)
            if ap:
                log("模板命中「全部领取」(%.2f)" % ap.get("score", 0))
                dev.tap(ap["cx"], ap["cy"], "模板:mine_agar_claim_all")
            else:
                cw = self._word_hit(aimg, ["全部领取", "一次领回"], [0.55, 0.72, 0.95, 0.94]) if aimg is not None else None
                if cw:
                    log("OCR 命中「%s」" % cw["text"])
                    dev.tap(cw["cx"], cw["cy"], "OCR:" + cw["text"])
                else:
                    log("没认出「全部领取」按钮 → 不点")
            dev.sleep(1.6)
            for _ in range(6):
                si = dev.cap()
                if si is None:
                    break
                cont = self._word_hit(si, ["点击画面继续", "点击完成"])
                if not cont:
                    break
                log("「已获得」结算层 → 点「%s」" % cont["text"])
                dev.tap(cont["cx"], cont["cy"], "OCR:" + cont["text"])
                dev.sleep(1.4)
        else:
            log("没有解冻完成的洋菜冻")

        # ② 依次配置空位（最多 3 个）
        cfg_fail = 0
        no_item = False
        tried = set()
        for _ in range(3):
            im2 = dev.cap()
            if im2 is None:
                break
            if self._agar_no_item(im2):
                no_item = True
                log("未持有洋菜冻道具 → 空位无法配置（需要先在游戏里补充道具）")
                break
            cfgs = self._agar_config_btns(im2)
            if not cfgs:
                log("没有待配置的空位")
                break
            cb = None
            for c in cfgs:
                key = "%.3f,%.3f" % (c["cx"], c["cy"])
                if key not in tried:
                    cb = c
                    tried.add(key)
                    break
            if cb is None:
                log("本轮空位都试过了，剩下的下次再配")
                break
            log("空位「配置」@(%.3f,%.3f)" % (cb["cx"], cb["cy"]))
            dev.tap(cb["cx"], cb["cy"], "模板:mine_agar_config" if cb.get("src") == "tpl"
                    else "OCR:配置")
            dev.sleep(1.7)

            # 配置弹窗 → 绿色「选择」
            dlg = False
            pick = None
            for _ in range(5):
                di = dev.cap()
                if di is None:
                    break
                if self._agar_no_item(di):
                    no_item = True
                    log("未持有洋菜冻道具 → 空位无法配置（需要先在游戏里补充道具）")
                    dev.sleep(1.5)
                    break
                if self._word_hit(di, ["配置洋菜冻"], [0.25, 0.05, 0.75, 0.32]):
                    dlg = True
                else:
                    # 标题漏读时用底部「选择」按钮当弹窗已开的判据
                    try:
                        for it in ocr.read_text(di):
                            t = (it.get("text") or "").replace(" ", "")
                            if (t == "选择" and 0.40 < it["cx"] < 0.78
                                    and 0.62 < it["cy"] < 0.94):
                                dlg = True
                                pick = it
                                break
                    except Exception:
                        pass
                if dlg:
                    break
                dev.sleep(0.6)
            if no_item:
                break
            if not dlg:
                cfg_fail += 1
                log("配置弹窗没打开，跳过该空位（30 分钟内再试）")
                continue
            if pick:
                log("配置洋菜冻 → 点绿色「选择」@(%.3f,%.3f)" % (pick["cx"], pick["cy"]))
                dev.tap(pick["cx"], pick["cy"], "OCR:选择")
            else:
                sel = None
                pimg = dev.cap()
                if pimg is not None:
                    sel = self._word_hit(pimg, ["选择"], [0.40, 0.62, 0.78, 0.94])
                if sel:
                    log("配置洋菜冻 → 点「选择」@(%.3f,%.3f)" % (sel["cx"], sel["cy"]))
                    dev.tap(sel["cx"], sel["cy"], "OCR:选择")
                else:
                    log("没认出绿色「选择」按钮 → 不点，跳过该空位")
                    cfg_fail += 1
                    continue
            dev.sleep(1.8)

        # ③ 读倒计时 → 设下次进入时间
        cd = CD.Cooldown(dev.serial)
        f1 = dev.cap()
        if f1 is not None:
            sec = self._read_agar_remain(f1, log)
            if no_item:
                cd.set_sec("mine_agar", 3600)
                log("未持有洋菜冻道具：空位先空着，1 小时后再看（请先在游戏里补充道具）")
            elif cfg_fail > 0:
                cd.set_sec("mine_agar", 1800)
                log("有空位没配置成功 → 30 分钟后再试")
            elif sec > 0:
                cd.set_sec("mine_agar", sec, 60)
                log("洋菜冻最快 %s 后完成，下次到点再进" % CD.fmt(sec * 1000))
            else:
                cd.set_sec("mine_agar", 1800)
                log("没读到解冻倒计时，30 分钟后再看")

        # ④ X 退出（面板内嵌白色 X）
        cm = dev.cap()
        if cm is not None:
            xp = self._hit_tpl(cm, "mine_white_x.png", [0.76, 0.08, 0.92, 0.22], 0.80)
            if not xp:
                xp = self._hit_tpl(cm, "btn_close_x.png", [0.76, 0.08, 0.92, 0.22], 0.68)
            if xp:
                log("关闭解除洋菜冻面板")
                dev.tap(xp["cx"], xp["cy"], "模板:解除洋菜冻面板X")
            else:
                log("没认出解冻面板 X → 按返回键")
                dev.back()
            dev.sleep(1.4)
        return "ok"

    # ---------------- 矿车强化 ----------------
    @staticmethod
    def _red_pixels(img, nx, ny):
        h, w = img.shape[:2]
        x0 = max(0, int(round((nx - 0.010) * w)))
        x1 = min(w - 1, int(round((nx + 0.010) * w)))
        y0 = max(0, int(round((ny - 0.012) * h)))
        y1 = min(h - 1, int(round((ny + 0.012) * h)))
        roi = img[y0:y1 + 1:2, x0:x1 + 1:2]
        if roi.size == 0:
            return 0
        b = roi[:, :, 0].astype(int)
        g = roi[:, :, 1].astype(int)
        r = roi[:, :, 2].astype(int)
        return int(np.count_nonzero((r > 200) & (g < 85) & (b < 85)))

    def _cart_red_dots(self, img):
        return [i for i, (x, y) in enumerate(CART_DOTS) if self._red_pixels(img, x, y) >= 12]

    @staticmethod
    def _cart_dialog_open(img):
        try:
            for it in ocr.read_text(img, [0, 0, 1.0, 0.32]):
                if it["cy"] < 0.30 and "强化矿车" in it["text"]:
                    return True
        except Exception:
            pass
        return False

    def _upgrade_part_once(self, dev):
        im = dev.cap()
        if im is None or not self._cart_dialog_open(im):
            return "notopen"
        g = V.greenness(im, 0.50, 0.80, 0.050, 0.020)
        if g < 30:
            return "nomaterial"
        dev.log("零件材料充足（绿度 %d）→ 点「升级」" % round(g))
        up = self._word_hit(im, ["升级"], [0.38, 0.72, 0.62, 0.88])
        if up:
            dev.tap(up["cx"], up["cy"], "OCR:升级")
        else:
            dev.log("没认出「升级」文字 → 不点")
            return "notopen"
        dev.sleep(1.2)
        nav.settle_done(dev, 3)
        dev.sleep(0.6)
        return "upgraded"

    def _close_cart_dialog(self, dev):
        im = dev.cap()
        if im is None:
            return
        # 强化后可能先弹「点击完成」结算页（实测 04:17 就卡在这里，
        # 旧代码认不出 X 直接按返回，还刷了一张失败图）。先把结算点掉。
        if nav.tap_continue(dev, im):
            dev.log("强化矿车上盖着结算层 → 先点「点击完成」")
            dev.sleep(1.0)
            im = dev.cap()
            if im is None:
                return
        if not self._cart_dialog_open(im):
            return
        p = V.find_tpl_pos(im, "btn_close_x.png", [0.72, 0.10, 0.84, 0.22], 0.70)
        if p["score"] >= 0.70:
            dev.tap(p["cx"], p["cy"], "模板:关闭强化矿车")
        else:
            # ★ 2026-12-05 用户：不要盲点。模板没认出 X 就按返回键
            dev.log("强化矿车弹窗没认出 X → 按返回键关闭")
            dev.back()
        dev.sleep(1.2)

    def _strengthen_cart(self, dev):
        log = dev.log
        im = dev.cap()
        if im is None:
            return
        dot = self._red_pixels(im, CART_DOT_BTN[0], CART_DOT_BTN[1])
        if dot < 12:
            log("矿车管理无红点，跳过强化")
            return
        log("矿车管理有红点（%d）→ 进入强化" % dot)
        dev.tap(CART_BTN[0], CART_BTN[1], "图色:矿车管理按钮")
        dev.sleep(0.8)
        in_cart = False
        for _ in range(7):
            ci = dev.cap()
            if ci is None:
                break
            try:
                for it in ocr.read_text(ci):
                    if it["cy"] < 0.15 and "矿车管理" in it["text"]:
                        in_cart = True
                        break
            except Exception:
                pass
            if in_cart:
                break
            dev.sleep(0.8)
        if not in_cart:
            log("没进到矿车管理界面，跳过强化")
            return
        tried = set()
        for _ in range(10):
            img = dev.cap()
            if img is None:
                break
            dots = self._cart_red_dots(img)
            idx = next((d for d in dots if d not in tried), -1)
            if idx < 0:
                log("矿车红点零件都已尝试过，结束强化" if dots else "矿车零件已无红点")
                break
            log("矿车零件第 %d 格有红点 → 点开强化" % (idx + 1))
            dev.tap(CART_PARTS[idx][0], CART_PARTS[idx][1], "图色:矿车零件")
            dev.sleep(1.2)
            ups = 0
            st = ""
            for _ in range(6):
                st = self._upgrade_part_once(dev)
                if st != "upgraded":
                    break
                ups += 1
            if ups == 0 and st == "notopen":
                log("第 %d 格没打开强化弹窗，补点一次" % (idx + 1))
                dev.tap(CART_PARTS[idx][0], CART_PARTS[idx][1], "图色:矿车零件")
                dev.sleep(1.2)
                for _ in range(6):
                    st = self._upgrade_part_once(dev)
                    if st != "upgraded":
                        break
                    ups += 1
            if ups > 0:
                log("第 %d 格零件强化 %d 级%s" % (idx + 1, ups, "（材料不足，停止）" if st == "nomaterial" else ""))
            else:
                tried.add(idx)
                log("第 %d 格%s，跳过" % (idx + 1, "材料不足" if st == "nomaterial" else "点不开强化弹窗"))
            self._close_cart_dialog(dev)
        for _ in range(2):
            gim = dev.cap()
            if gim is None:
                break
            if not self._cart_dialog_open(gim):
                break
            log("强化弹窗残留 → 补关一次")
            self._close_cart_dialog(dev)
            dev.sleep(0.8)
        cim = dev.cap()
        if cim is not None:
            if nav.tap_continue(dev, cim):
                log("矿车管理上盖着结算层 → 先点「点击完成」")
                dev.sleep(1.0)
                cim = dev.cap()
            xp = V.find_tpl_pos(cim, "btn_close_x.png", [0.94, 0.01, 1.0, 0.13], 0.70) if cim is not None else {"score": 0}
            if xp["score"] >= 0.70:
                dev.tap(xp["cx"], xp["cy"], "模板:关闭矿车管理")
            else:
                # ★ 2026-12-05 用户：不要盲点。模板没认出 X 就按返回键
                log("矿车管理没认出 X → 按返回键关闭")
                dev.back()
            dev.sleep(1.5)

    # ---------------- 勘查 ----------------
    @staticmethod
    def _read_layer(img):
        try:
            for it in ocr.read_text(img, [0.13, 0.11, 0.68, 0.36]):
                if it["cy"] < 0.13 or it["cy"] > 0.34:
                    continue
                if it["cx"] < 0.15 or it["cx"] > 0.65:
                    continue
                m = re.search(r"第\s*(\d+)\s*层", it["text"])
                if m:
                    return int(m.group(1))
        except Exception:
            pass
        return -1

    @staticmethod
    def _tick_no_remind(dev, img):
        try:
            for it in ocr.read_text(img):
                if "今日不再显示" in it["text"]:
                    dev.tap(min(0.95, it["cx"] + 0.068), it["cy"] + 0.017,
                            "图色:今日不再显示勾选框")
                    dev.sleep(0.3)
                    return
        except Exception:
            pass

    def _run_prospect(self, dev):
        log = dev.log
        self._cart_checked = False
        ok = self._wait_screen(dev, lambda im: (
            self._in_prospect(im)
            or self._hit_tpl(im, "mine_complete.png", BOX["complete"], 0.80) is not None
            or self._hit_tpl(im, "mine_info_start.png", BOX["infoStart"], 0.80) is not None
            or self._hit_tpl(im, "mine_stop_confirm.png", BOX["stopConfirm"], 0.80) is not None), 10, 1.0)
        if not ok:
            log("没进到矿山勘查界面")
            return "fail"
        cd = CD.Cooldown(dev.serial)
        last_act = ""
        same_n = settle_push_n = settle_fixed_n = 0
        for step in range(20):
            img = dev.cap()
            if img is None:
                return "fail"
            if nav.dismiss_net_dialog(dev, img):
                continue
            if nav.tap_story(dev, img):
                continue
            act = ""
            stop = None
            settle_tpl = self._hit_tpl(img, "mine_complete.png", BOX["complete"], 0.80)
            fd = None
            if settle_tpl:
                settle_fixed_n += 1
                if settle_fixed_n <= 2:
                    fd = {"cx": 0.500, "cy": 0.940, "text": "结算固定点"}
                else:
                    fd = self._find_click_done(img)
            if settle_tpl or fd:
                dw = fd
                if not dw:
                    try:
                        for it in ocr.read_text(img, [0.25, 0.82, 0.75, 1.0], scale=2):
                            if "点击完成" in it["text"] or "点击继续" in it["text"] or "点击画面" in it["text"]:
                                dw = {"cx": it["cx"], "cy": it["cy"], "text": "放大重读"}
                                log("勘查结算「%s」放大重读命中" % it["text"])
                                break
                    except Exception:
                        pass
                if not dw:
                    bt = V.bright_text(img, [0.38, 0.90, 0.65, 0.99], 0.003)
                    if bt["score"] > 0:
                        dw = {"cx": bt["cx"], "cy": bt["cy"], "text": "亮字"}
                if dw:
                    log("勘查结算 → 点「%s」收菜 @(%.3f,%.3f)"
                        % (dw.get("text", "点击完成"), dw["cx"], dw["cy"]))
                    dev.tap(dw["cx"], dw["cy"], "模板:矿山结算点击完成")
                    act = "done"
                else:
                    # ★ 2026-12-05 用户：不要盲点。认不出「点击完成」就不点
                    log("勘查结算页认不出「点击完成」→ 不点（不退出）")
                    act = "donewait"
                dev.sleep(1.2)
            elif (st := self._hit_tpl(img, "mine_info_start.png", BOX["infoStart"], 0.80)):
                log("勘查资讯 → 点绿色「勘查开始」")
                dev.tap(st["cx"], st["cy"], "模板:勘查开始")
                act = "start"
                dev.sleep(2.0)
            elif (cf := self._hit_tpl(img, "mine_stop_confirm.png", BOX["stopConfirm"], 0.80)):
                log("确认停止勘查 → 点橙色「停止勘查」")
                dev.tap(cf["cx"], cf["cy"], "模板:停止勘查确认")
                act = "stopconfirm"
                dev.sleep(1.4)
            elif (scf := self._hit_tpl(img, "mine_confirm_start.png", BOX["startConfirm"], 0.80)):
                self._tick_no_remind(dev, img)
                log("确认开始勘查 → 点绿色「确认」")
                dev.tap(scf["cx"], scf["cy"], "模板:确认开始勘查")
                act = "startconfirm"
                dev.sleep(2.0)
            elif (stop := self._stop_candidate(img)):
                layer = self._read_layer(img)
                if layer >= 6:
                    log("勘查已到第%d层（≥6）→ 停止勘查收菜（%s）"
                        % (layer, stop.get("text", "模板")))
                    dev.tap(stop["cx"], stop["cy"], "模板:停止勘查")
                    act = "stop"
                    dev.sleep(1.4)
                else:
                    log("勘查进行中：第%s层（未到 6 层）→ 继续等"
                        % (layer if layer >= 0 else "?"))
                    cd.set_sec("mine_prospect", 300 if layer < 0 else 600)
                    return "waiting"
            elif self._hit_tpl(img, "mine_auto_select.png", BOX["autoProspect"], 0.80):
                if not self._cart_checked:
                    self._cart_checked = True
                    if FEAT.on("mine", "cart"):
                        self._strengthen_cart(dev)
                        dev.sleep(0.6)
                    else:
                        log("强化矿车未勾选 → 跳过")
                    continue
                start_on = self._green_hit(img, "mine_prospect_start_on.png", BOX["prospectStart"], 0.85)
                au = None if start_on else self._hit_tpl(img, "mine_auto_select.png", BOX["autoProspect"], 0.80)
                if start_on:
                    log("勘查饼干已就位 → 点绿色「勘查开始」")
                    dev.tap(start_on["cx"], start_on["cy"], "模板:勘查开始")
                    act = "startbtn"
                elif au:
                    log("勘查空闲 → 点「自动选择」添加饼干")
                    dev.tap(au["cx"], au["cy"], "模板:自动选择")
                    act = "auto"
                else:
                    dev.sleep(1.0)
                    continue
                dev.sleep(2.0 if act == "startbtn" else 1.2)
            elif self._in_prospect(img):
                log("勘查界面没有可点按钮（可能没有可用饼干），30 分钟后再看")
                cd.set_sec("mine_prospect", 1800)
                return "waiting"
            else:
                dc2 = None
                for name, thr in (("mine_click_done5.png", 0.72), ("mine_click_done4.png", 0.72),
                                  ("mine_click_done2.png", 0.68)):
                    dc2 = V.find_tpl_pos(img, name, BOX["clickDone"], thr)
                    if dc2["score"] >= thr:
                        break
                    dc2 = None
                if dc2 and dc2["score"] >= 0.68:
                    log("结算层（标题未命中）→ 模板命中「点击完成」(%.2f)" % dc2["score"])
                    dev.tap(dc2["cx"], dc2["cy"], "模板:矿山点击完成")
                    act = "done2"
                    dev.sleep(1.2)
                else:
                    bt = V.bright_text(img, [0.36, 0.90, 0.66, 0.99], 0.003)
                    if bt["score"] > 0 and settle_push_n < 3:
                        settle_push_n += 1
                        log("结算层（标题未命中）→ 点亮字重心「点击完成」（第 %d 次）@(%.3f,%.3f)"
                            % (settle_push_n, bt["cx"], bt["cy"]))
                        dev.tap(bt["cx"], bt["cy"], "图色:勘查结算亮字重心")
                        act = "push%d" % settle_push_n
                        dev.sleep(1.5)
                    else:
                        dev.sleep(1.0)
                        continue
            if act == last_act:
                same_n += 1
                if same_n >= 3:
                    if act == "auto":
                        log("「自动选择」没有反应（可能没有可用饼干），30 分钟后再看")
                        cd.set_sec("mine_prospect", 1800)
                        return "waiting"
                    log("「%s」连续 3 次画面没变化，停手" % act)
                    dev.save_fail_shot("mine_prospect_stuck")
                    return "fail"
            else:
                same_n = 0
            last_act = act
        log("勘查步骤过多，停手")
        dev.save_fail_shot("mine_prospect_loop")
        return "fail"

    # ---------------- 开采 ----------------
    @staticmethod
    def _read_top_timers(img):
        rows = None
        try:
            rows = merge_rows(ocr.read_text(img, [0, 0.10, 1.0, 0.22], scale=2), 0.30)
        except Exception:
            rows = None
        if not rows:
            try:
                rows = merge_rows(ocr.read_text(img, [0, 0.08, 1.0, 0.42]), 0.36)
            except Exception:
                rows = []
        n = 0
        min_sec = 0
        names = []
        for r in rows or []:
            t = CD.norm_timer_text(r["text"])
            if not t or "天" in t:
                continue
            if "小时" in t and not re.search(r"(\d+)\s*小时", t):
                continue
            sec = 0
            m = re.search(r"(\d+)\s*小时\s*(?:(\d+)\s*分)?", t)
            if m:
                sec = int(m.group(1)) * 3600 + (int(m.group(2)) * 60 if m.group(2) else 0)
            else:
                m = re.search(r"(\d+)\s*分\s*(?:(\d+)\s*秒)?", t)
                if m:
                    sec = int(m.group(1)) * 60 + (int(m.group(2)) if m.group(2) else 0)
                else:
                    m = re.search(r"(\d{1,2}):(\d{1,2}):(\d{1,2})", t)
                    if m:
                        sec = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
                    else:
                        sec = CD.parse_timer_safe(r["text"])
            if sec > 0:
                n += 1
                if len(names) < 8:
                    names.append("%s=%d" % (t, sec))
                if not min_sec or sec < min_sec:
                    min_sec = sec
        return {"n": n, "minSec": min_sec, "list": names}

    def _run_dig(self, dev):
        log = dev.log
        cd = CD.Cooldown(dev.serial)
        ok = self._wait_screen(dev, lambda im: (
            self._in_dig(im)
            or self._hit_tpl(im, "mine_card_list_title.png", BOX["cardList"], 0.80) is not None
            or self._hit_tpl(im, "mine_cookie_confirm.png", BOX["cookieConfirm"], 0.80) is not None
            or self._hit_tpl(im, "mine_confirm_start.png", BOX["digConfirm"], 0.80) is not None
            or self._word_hit(im, ["点击画面继续"]) is not None), 12, 1.0)
        if not ok:
            log("没进到开采矿脉界面")
            return "fail"
        last_act = ""
        same_n = cont_n = filled = slot_probe = 0
        for _ in range(60):
            img = dev.cap()
            if img is None:
                return "fail"
            if nav.dismiss_net_dialog(dev, img):
                continue
            if nav.tap_story(dev, img):
                continue
            act = ""
            cont = self._word_hit(img, ["点击画面继续"])
            if cont:
                cont_n += 1
                if cont_n > 8:
                    log("奖励层连续 8 次点不掉，停手")
                    return "fail"
                log("开采奖励结算 → 点「点击画面继续」")
                dev.tap(cont["cx"], cont["cy"], "OCR:点击画面继续")
                act = "continue"
                dev.sleep(1.0)
            elif self._hit_tpl(img, "mine_card_list_title.png", BOX["cardList"], 0.80):
                sel = self._hit_tpl(img, "mine_card_select.png", BOX["cardSelect"], 0.78)
                if not sel:
                    log("矿脉卡清单里没有可选的卡（可能已用完）")
                    cd.set_sec("mine_dig", 3600)
                    return "waiting"
                log("矿脉卡清单 → 选第一张")
                dev.tap(sel["cx"], sel["cy"], "模板:选择矿脉卡")
                act = "pick"
                dev.sleep(1.2)
            elif (self._hit_tpl(img, "mine_cookie_confirm.png", BOX["cookieConfirm"], 0.80) or
                  self._hit_tpl(img, "mine_cookie_auto.png", BOX["cookieAuto"], 0.80) or
                  self._word_hit(img, ["选择开采饼干"])):
                conf = self._hit_tpl(img, "mine_cookie_confirm.png", BOX["cookieConfirm"], 0.80)
                auto = self._hit_tpl(img, "mine_cookie_auto.png", BOX["cookieAuto"], 0.80)
                if conf:
                    log("饼干已选满 4/4 → 点「选择饼干」确认")
                    dev.tap(conf["cx"], conf["cy"], "模板:选择饼干确认")
                    act = "cookieok"
                    dev.sleep(1.2)
                elif auto:
                    log("选择饼干界面 → 点「自动选择」")
                    dev.tap(auto["cx"], auto["cy"], "模板:自动选择饼干")
                    act = "cookieauto"
                    dev.sleep(1.0)
                else:
                    log("选择饼干界面认不出按钮，停手")
                    dev.save_fail_shot("mine_cookie_ui")
                    return "fail"
            elif (cf := self._hit_tpl(img, "mine_confirm_start.png", BOX["digConfirm"], 0.80)):
                self._tick_no_remind(dev, img)
                log("确认弹窗 → 点绿色「确认」开始开采")
                dev.tap(cf["cx"], cf["cy"], "模板:确认开始开采")
                act = "digconfirm"
                filled += 1
                dev.sleep(1.4)
            elif self._in_dig(img):
                start_btn = self._green_hit(img, "mine_start_dig.png", BOX["digStart"], 0.80)
                dig_auto = self._hit_tpl(img, "mine_dig_auto.png", BOX["digAuto"], 0.80)
                done_word = self._word_hit(img, ["完成"], SLOT_BOX)
                slot = self._find_plus(img)
                if start_btn:
                    log("饼干已就位 → 点绿色「开始开采」")
                    dev.tap(start_btn["cx"], start_btn["cy"], "模板:开始开采")
                    act = "digstart"
                    dev.sleep(1.2)
                elif dig_auto:
                    log("开采卡已选中 → 点「自动选择」配饼干")
                    dev.tap(dig_auto["cx"], dig_auto["cy"], "模板:自动选择")
                    act = "digauto"
                    dev.sleep(1.2)
                elif done_word:
                    log("卡槽有已完成的矿脉 → 点「完成」领奖励")
                    dev.tap(done_word["cx"], done_word["cy"], "OCR:完成")
                    act = "claim"
                    dev.sleep(1.2)
                elif slot:
                    log("空槽「+」→ 打开矿脉卡清单" +
                        ("（%s）" % slot["src"] if slot.get("src") else ""))
                    dev.tap(slot["cx"], slot["cy"], "图色:空槽加号")
                    act = "slot"
                    dev.sleep(1.2)
                elif slot_probe < len(SLOT_X):
                    timers = self._read_top_timers(img)
                    if timers["n"] >= 4 and timers["minSec"] > 0:
                        log("顶部卡槽有 %d 个倒计时（无空槽/完成项）→ 都在开采，最早 %s后完成（不逐个点检查）"
                            % (timers["n"], CD.fmt(timers["minSec"] * 1000)))
                        cd.set_sec("mine_dig", timers["minSec"], 90)
                        return "waiting"
                    px = SLOT_X[slot_probe]
                    log("检查第 %d 个矿脉卡槽" % (slot_probe + 1))
                    dev.tap(px, SLOT_Y, "图色:检查矿脉卡槽")
                    act = "probe%d" % slot_probe
                    slot_probe += 1
                    dev.sleep(1.8)
                else:
                    timers = self._read_top_timers(img)
                    if timers["minSec"] > 0:
                        log("开采全部进行中，最早 %s后完成" % CD.fmt(timers["minSec"] * 1000))
                        cd.set_sec("mine_dig", timers["minSec"], 90)
                    else:
                        log("开采界面没有可操作项，30 分钟后再看")
                        cd.set_sec("mine_dig", 1800)
                    return "waiting"
            else:
                dev.sleep(1.0)
                continue
            if act == last_act:
                same_n += 1
                if same_n >= 3:
                    if act == "digstart":
                        ra_img = dev.cap()
                        ra = self._hit_tpl(ra_img, "mine_dig_auto.png", BOX["digAuto"], 0.80) \
                            if ra_img is not None else None
                        if ra:
                            log("「开始开采」点了没反应 → 回退点「自动选择」补饼干再试")
                            dev.tap(ra["cx"], ra["cy"], "模板:自动选择")
                            same_n = 0
                            last_act = ""
                            dev.sleep(1.2)
                            continue
                    log("「%s」连续 3 次画面没变化，停手" % act)
                    dev.save_fail_shot("mine_dig_stuck")
                    return "fail"
            else:
                same_n = 0
            last_act = act
        log("开采步骤过多，停手（本次启动 %d 条）" % filled)
        dev.save_fail_shot("mine_dig_loop")
        return "fail"

    # ---------------- 主流程 ----------------
    def run(self, dev):
        log = dev.log
        allow_battle = FEAT.on("mine", "battle")
        allow_agar = FEAT.on("mine", "agar")
        allow_prospect = FEAT.on("mine", "prospect")
        allow_dig = FEAT.on("mine", "dig")
        if not (allow_battle or allow_agar or allow_prospect or allow_dig):
            log("矿山：所有子功能均未勾选 → 跳过")
            return True
        cd = CD.Cooldown(dev.serial)
        p_ready = allow_prospect and cd.ready("mine_prospect")
        d_ready = allow_dig and cd.ready("mine_dig")
        a_ready = allow_agar and cd.ready("mine_agar")
        if not p_ready and not d_ready and not a_ready and not allow_battle:
            log("矿山：已勾选子功能都在冷却，跳过")
            return True

        em = self._enter_mine(dev)
        if em == "skip":
            return True
        if not em:
            return False

        # ⓪ 矿山战斗清卡：每次进矿山都看一眼，有卡就一直快转清空
        if allow_battle:
            br = self._run_battle(dev)
            if br == "fail":
                dev.save_fail_shot("mine_battle")
            elif br == "skip":
                log("矿山战斗跳过（空状态，不算失败）")
        else:
            log("矿山战斗未勾选 → 跳过")
        dev.sleep(0.8)
        # 战斗面板没关干净就做解冻会卡死：先确认回矿山主界面
        self._ensure_mine_main(dev, 3)

        # ⓪b 解除洋菜冻：按最早解冻完成时间冷却，到点再进
        if a_ready:
            ar = self._run_agar(dev)
            if ar == "fail":
                dev.save_fail_shot("mine_agar")
            dev.sleep(0.8)
            self._ensure_mine_main(dev, 3)
        else:
            log("解除洋菜冻未勾选" if not allow_agar else
                "洋菜冻解冻中（剩 %s），本轮不进" % CD.fmt(cd.left_ms("mine_agar")))

        if p_ready:
            if self._tap_mine_btn(dev, "mine_prospect_btn.png", BOX["prospectBtn"], ["勘查"]):
                log("进入「勘查」")
                dev.sleep(1.8)
                pr = self._run_prospect(dev)
                if pr == "fail":
                    dev.save_fail_shot("mine_prospect")
                self._close_sub(dev)
            else:
                dev.save_fail_shot("mine_prospect_btn_missing")
                log("没认出「勘查」按钮，跳过勘查")
        else:
            log("勘查未勾选" if not allow_prospect else
                "勘查冷却中（剩 %s），本轮不勘查" % CD.fmt(cd.left_ms("mine_prospect")))

        if d_ready:
            if self._tap_mine_btn(dev, "mine_dig_btn.png", BOX["digBtn"], ["开采"]):
                log("进入「开采」")
                dev.sleep(1.8)
                dr = self._run_dig(dev)
                if dr == "fail":
                    dev.save_fail_shot("mine_dig")
                self._close_sub(dev)
            else:
                dev.save_fail_shot("mine_dig_btn_missing")
                log("没认出「开采」按钮，跳过开采")
        else:
            log("开采未勾选" if not allow_dig else
                "开采冷却中（剩 %s），本轮不开采" % CD.fmt(cd.left_ms("mine_dig")))

        nav.back_to_main(dev)
        return True
