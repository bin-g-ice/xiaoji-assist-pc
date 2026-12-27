# -*- coding: utf-8 -*-
"""许愿树（移植 APK 功能/许愿树.js）：
四卡同帧识别 → 持有/需求数字（字形模板 + OCR 兜底）→ 低于 keep 刷新
→ 绿色交付 → 每日宝箱（进度 + 绿度双判据）→ 回主界面。

数字识别不依赖 OCR：白色中性像素 → 4 连通域 → 拼斜杠碎片 → 24x28 归一化
→ 与 23 个 0-9 字形模板做 IoU；任何一位认不出不猜、不误交。
"""
import re
import time

import cv2
import numpy as np

from .base import Task
from .digit_tpl import DIGIT_TPL, NUM_W, NUM_H
from ..config import DailyState
from ..core import features as FEAT, gamecfg, nav, ocr, settings, vision as V

MAX_ROUNDS = 30
GREEN = 25
GREEN_PIX = 60
OVERLAY = 85
# 每日宝箱皮肤模板（棕箱 / 红皇冠箱）。第三种粉紫皇冠箱模板对不上（实测 0.39~0.67），
# 改由 _chest_blob 按「弹层中间最亮大块」定位，任何皮肤都能点开。
CHEST_TPLS = ("wish_chest.png", "wish_chest_red.png")

_DIGIT_NP = {k: np.array([[1 if ch == "1" else 0 for ch in row] for row in rows], np.int32)
             for k, rows in DIGIT_TPL.items()}


# ---------------------------------------------------------------- 字形
def norm_glyph(M, g):
    gw = g["x1"] - g["x0"] + 1
    gh = g["y1"] - g["y0"] + 1
    mh, mw = M.shape
    out = np.zeros((NUM_H, NUM_W), np.int32)
    for ty in range(NUM_H):
        for tx in range(NUM_W):
            on = 0
            for sy in range(3):
                for sx in range(3):
                    fy = g["y0"] + (ty + (sy + 0.5) / 3.0) * gh / NUM_H
                    fx = g["x0"] + (tx + (sx + 0.5) / 3.0) * gw / NUM_W
                    iy = min(mh - 1, max(0, int(fy)))
                    ix = min(mw - 1, max(0, int(fx)))
                    on += int(M[iy, ix])
            out[ty, tx] = 1 if on / 9.0 > 0.40 else 0
    return out


def classify_glyph(M, g):
    """与 0-9 模板做 IoU；置信度不够返回 (None, dbg)。"""
    gm = norm_glyph(M, g).astype(bool)
    per = {}
    for key, t in _DIGIT_NP.items():
        tb = t.astype(bool)
        union = int(np.logical_or(gm, tb).sum())
        inter = int(np.logical_and(gm, tb).sum())
        iou = (inter / float(union)) if union else 0.0
        d = key[0]
        if d not in per or iou > per[d]:
            per[d] = iou
    ranked = sorted(per.items(), key=lambda kv: -kv[1])
    best, bs = ranked[0]
    second = ranked[1][1] if len(ranked) > 1 else -1
    if g["h"] and g["w"] / float(g["h"]) <= 0.58 and "1" in per and bs - per["1"] <= 0.06:
        return "1", ""
    diff_need = 0.06 if bs >= 0.72 else (0.08 if bs >= 0.60 else 0.12)
    if bs < 0.50 or bs - second < diff_need:
        return None, "字形%dx%d 最佳%s(%.2f) 次佳(%.2f)" % (g["w"], g["h"], best, bs, second)
    return best, ""


def is_slash_glyph(g):
    if g.get("slash"):
        return True
    if g["h"] >= 30 and g["w"] <= 14 and g["h"] / float(g["w"]) >= 2.2:
        return True
    return (22 <= g["h"] <= 29 and g["w"] <= 10 and g["h"] / float(g["w"]) >= 2.2)


def _components(mask):
    n, _, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=4)
    comps = []
    for i in range(1, n):
        x, y, w, h, area = (int(v) for v in stats[i])
        comps.append({"x0": x, "x1": x + w - 1, "y0": y, "y1": y + h - 1,
                      "w": w, "h": h, "area": area})
    return comps


# ---------------------------------------------------------------- 持有量识别
def parse_held_text(t, out, pairs=None):
    """从 OCR 文本里抠「持有/需求」。out 收持有值，pairs 收 (持有, 需求)。"""
    for m in re.finditer(r"([\d,]{1,9})\+?\s*[/／|丨Il]\s*([\d,]{1,9})",
                         re.sub(r"\s+", "", str(t or ""))):
        try:
            have = int(m.group(1).replace(",", ""))
            out.append(have)
            if pairs is not None:
                try:
                    pairs.append((have, int(m.group(2).replace(",", ""))))
                except ValueError:
                    pass
        except ValueError:
            pass


def read_held_by_ocr(img, cx):
    """OCR 兜底：读 (cx, 0.50~0.69) 这一列的「持有/需求」。返回 (nums, pairs, raw)。"""
    out = []
    pairs = []
    raw = ""
    try:
        items = ocr.read_text(img, [max(0.0, cx - 0.12), 0.50, min(1.0, cx + 0.12), 0.69])
        for it in items:
            if it["cx"] < cx - 0.11 or it["cx"] > cx + 0.11:
                continue
            if it["cy"] < 0.52 or it["cy"] > 0.67:
                continue
            raw += "[" + it["text"] + "]"
            parse_held_text(it["text"], out, pairs)
    except Exception:
        pass
    if not out:
        try:
            hx0 = max(0.0, cx - 0.10)
            hx1 = min(1.0, cx + 0.10)
            for it in ocr.read_text(img, [hx0, 0.545, hx1, 0.665], scale=4):
                raw += "{" + it["text"] + "}"
                parse_held_text(it["text"], out, pairs)
        except Exception:
            pass
    return out, pairs, raw


def read_held_numbers(img, cx):
    """读展开卡片里的「持有/需求」。返回 {nums, low?, reason}。"""
    h, w = img.shape[:2]
    x0 = max(0, int(round((cx - 0.092) * w)))
    x1 = min(w, int(round((cx + 0.092) * w)))
    y0 = max(0, int(round(0.555 * h)))
    y1 = min(h, int(round(0.660 * h)))
    if x1 - x0 < 20 or y1 - y0 < 10:
        return {"nums": [], "reason": "区域太小"}
    roi = img[y0:y1, x0:x1]
    b = roi[:, :, 0].astype(np.int32)
    g = roi[:, :, 1].astype(np.int32)
    r = roi[:, :, 2].astype(np.int32)
    mx = np.maximum(np.maximum(r, g), b)
    mn = np.minimum(np.minimum(r, g), b)
    white = (r > 185) & (g > 185) & (b > 185) & (mx - mn < 28)
    M = white.astype(np.int32)

    # 红色数字 = 持有不足（排除实心红色物品图标）
    # ★ 2026-12-07 用户：明明够却判「持有不足」。物品图标底部伸到 0.567h，
    #   图标上的红色被当成红字了（实测槽位1 的 87/1 被判不够）。
    #   数字行在 0.58h 左右，所以红字检测从 0.570h 起，把图标区排除掉。
    ry0 = max(0, int(round(0.570 * h)))
    rroi = img[ry0:y1, x0:x1]
    rb = rroi[:, :, 0].astype(np.int32)
    rg = rroi[:, :, 1].astype(np.int32)
    rr = rroi[:, :, 2].astype(np.int32)
    red = (rr > 220) & (rg < 195) & (rb < 195) & (rr - rg > 50)
    for comp in _components(red):
        rw, rh = comp["w"], comp["h"]
        rfill = comp["area"] / float(rw * rh) if rw * rh else 1.0
        if (comp["area"] >= 20 and 7 <= rw <= 26 and 13 <= rh <= 40 and
                rw / float(rh) <= 0.75 and rfill <= 0.62):
            return {"nums": [], "pairs": [], "low": True,
                    "reason": "有红色数字（持有不足）"}

    comps = sorted(_components(white), key=lambda c: c["x0"])
    frags = []
    solids = []
    for gb in comps:
        if gb["area"] >= 30:
            solids.append(gb)
            continue
        if gb["w"] <= 6 and gb["h"] <= 10:
            hit = None
            for fg in frags:
                if (fg["x0"] - 4 <= gb["x0"] <= fg["x1"] + 4 and
                        gb["y0"] - fg["y1"] <= 10 and fg["y0"] - gb["y1"] <= 10):
                    hit = fg
                    break
            if hit:
                hit["x0"] = min(hit["x0"], gb["x0"])
                hit["x1"] = max(hit["x1"], gb["x1"])
                hit["y0"] = min(hit["y0"], gb["y0"])
                hit["y1"] = max(hit["y1"], gb["y1"])
                hit["w"] = hit["x1"] - hit["x0"] + 1
                hit["h"] = hit["y1"] - hit["y0"] + 1
                hit["area"] += gb["area"]
            else:
                frags.append(dict(gb))
    for f2 in frags:
        if f2["h"] >= 20 and f2["w"] <= 14 and f2["h"] / float(f2["w"]) >= 2.0:
            f2["slash"] = True
            solids.append(f2)
    comps = sorted(solids, key=lambda c: c["x0"])

    glyphs = []
    for gb in comps:
        if gb["area"] < 30 and not gb.get("slash"):
            continue
        if not gb.get("slash") and gb["area"] > gb["w"] * gb["h"] * 0.72:
            continue
        if not gb.get("slash") and gb["y0"] <= 2 and gb["h"] < 26:
            continue
        is_digit = 7 <= gb["w"] <= 30 and 13 <= gb["h"] <= 44
        if not is_digit and not is_slash_glyph(gb):
            continue
        glyphs.append(gb)

    glyphs2 = []
    for g1 in glyphs:
        if not is_slash_glyph(g1):
            glyphs2.append(g1)
            continue
        ovl = False
        for g2 in glyphs:
            if g2 is g1 or is_slash_glyph(g2):
                continue
            ox = min(g1["x1"], g2["x1"]) - max(g1["x0"], g2["x0"]) + 1
            oy = min(g1["y1"], g2["y1"]) - max(g1["y0"], g2["y0"]) + 1
            if ox >= 2 and oy >= min(g1["h"], g2["h"]) * 0.5:
                ovl = True
                break
        if not ovl:
            glyphs2.append(g1)
    glyphs = glyphs2
    if not glyphs:
        return {"nums": [], "pairs": [], "reason": "没有白色数字"}

    rows = []
    for gg in glyphs:
        gyc = (gg["y0"] + gg["y1"]) / 2.0
        row = None
        for rk in rows:
            if abs(rk["yc"] - gyc) <= 10:
                row = rk
                break
        if row is None:
            row = {"yc": gyc, "gs": []}
            rows.append(row)
        row["gs"].append(gg)
        row["yc"] = sum((x["y0"] + x["y1"]) / 2.0 for x in row["gs"]) / len(row["gs"])
    rows.sort(key=lambda r: r["yc"])

    nums = []
    pairs = []
    bad_reason = ""
    for row in rows:
        row_glyphs = sorted(row["gs"], key=lambda x: x["x0"])
        tokens = []
        tok = []
        prev_x1 = -1
        for g2 in row_glyphs:
            if prev_x1 >= 0 and g2["x0"] - prev_x1 > 11 and tok:
                tokens.append(tok)
                tok = []
            tok.append(g2)
            prev_x1 = g2["x1"]
        if tok:
            tokens.append(tok)
        merged = []
        for mi, tks in enumerate(tokens):
            has_slash = any(is_slash_glyph(x) for x in tks)
            if not has_slash and mi + 1 < len(tokens):
                tokens[mi + 1] = tks + tokens[mi + 1]
            else:
                merged.append(tks)
        tokens = merged
        for tk in tokens:
            slash = -1
            for k2, x in enumerate(tk):
                if is_slash_glyph(x):
                    slash = k2
                    break
            if slash <= 0:
                continue
            digits = ""
            bad = False
            for k3 in range(slash):
                d2, dbg = classify_glyph(M, tk[k3])
                if d2 is None:
                    bad = True
                    bad_reason = dbg
                    break
                digits += d2
            if bad:
                continue
            if len(digits) > 6:
                bad_reason = "疑似图标混入（%s）" % digits
                continue
            if digits:
                nums.append(int(digits))
                # ★ 2026-12-07 用户：物品不够也提交了。
                #   以前只收「/」前面的持有量，需求直接丢掉，交付判定只能比
                #   库存阈值 keep，根本不知道够不够。这里把需求一起读出来。
                need_d = ""
                for k4 in range(slash + 1, len(tk)):
                    d2, _dbg = classify_glyph(M, tk[k4])
                    if d2 is None:
                        need_d = ""
                        break
                    need_d += d2
                if need_d and len(need_d) <= 6:
                    pairs.append((int(digits), int(need_d)))
    if bad_reason:
        onums, opairs, raw = read_held_by_ocr(img, cx)
        if onums:
            return {"nums": onums, "pairs": opairs, "reason": ""}
        return {"nums": [], "pairs": [], "reason": "持有量有字形未读出（%s%s）"
                % (bad_reason, ("；OCR读成:" + raw[:70]) if raw else "")}
    if not nums:
        onums, opairs, raw = read_held_by_ocr(img, cx)
        if onums:
            return {"nums": onums, "pairs": opairs, "reason": ""}
        return {"nums": [], "pairs": [], "reason": "没读到完整的 持有/需求" + (("（OCR读成:%s）" % raw[:70]) if raw else "")}
    return {"nums": nums, "pairs": pairs, "reason": ""}


def read_digits(img, box, mask="white", until_slash=False):
    """通用数字读取（竞技场奖杯/门票）。mask: white/yellow/pale/cream。"""
    if mask is True:
        mask = "yellow"
    elif not mask:
        mask = "white"
    h, w = img.shape[:2]
    x0 = max(0, int(round(box[0] * w)))
    x1 = min(w, int(round(box[2] * w)))
    y0 = max(0, int(round(box[1] * h)))
    y1 = min(h, int(round(box[3] * h)))
    if x1 - x0 < 10 or y1 - y0 < 10:
        return None
    roi = img[y0:y1, x0:x1]
    b = roi[:, :, 0].astype(np.int32)
    g = roi[:, :, 1].astype(np.int32)
    r = roi[:, :, 2].astype(np.int32)
    if mask == "yellow":
        on = (r > 195) & (g > 140) & (b < 150) & (r - g > 25)
    elif mask == "pale":
        on = (r > 200) & (g > 195) & (b < 190) & (np.minimum(r, g) - b > 40)
    elif mask == "cream":
        on = (r > 225) & (g > 220) & (b > 150) & (b < 245)
    else:
        on = (r > 198) & (g > 198) & (b > 198)
    M = on.astype(np.int32)
    comps = sorted(_components(on), key=lambda c: c["x0"])
    digits = ""
    for gb in comps:
        if gb["area"] < 25:
            continue
        if not (18 <= gb["h"] <= 44 and 8 <= gb["w"] <= 32):
            continue
        d, _ = classify_glyph(M, gb)
        if d is None:
            if until_slash and digits:
                break
            continue
        digits += d
    if not digits:
        return None
    return int(digits)


# ---------------------------------------------------------------- 任务
class WishTask(Task):
    key = "wish"
    label = "许愿树"

    def __init__(self):
        self.W = gamecfg.screen("wish")
        self.B = self.W.get("buttons", {})
        self.cards = self.W.get("cards", [0.278, 0.459, 0.634, 0.811])
        self.card_y = self.W.get("card_y", 0.42)
        self.btn_y = self.W.get("btn_y", 0.789)
        self.refresh_y = self.W.get("refresh_y", 0.215)
        self.got_box = self.W.get("got_box", [0.02, 0.77, 0.17, 0.84])

    # ---------------- 界面 ----------------
    @staticmethod
    def _is_main(img):
        # 复用通用主界面判定（模板 + 底部标签 OCR），避免 btn_adv 换皮肤后失效
        if not nav.in_main(img):
            return False
        try:
            n = 0
            for it in ocr.read_text(img, [0.0, 0.10, 0.13, 0.72]):
                if it["text"] in ("世界", "好友", "公会", "私信"):
                    n += 1
            if n >= 3:
                return False
        except Exception:
            pass
        return True

    @staticmethod
    def _title_or_ocr(img, tpl, box, word, cy_max=0.2):
        if V.find_tpl(img, tpl, box, 0.85) > 0:
            return True
        try:
            zc = min(1.0, cy_max + 0.05)
            for it in ocr.read_text(img, [0, 0, 1.0, zc]):
                if it["cy"] < cy_max and word in it["text"]:
                    return True
        except Exception:
            pass
        return False

    def _in_wish(self, img):
        return self._title_or_ocr(img, "wish_title.png",
                                  [0.415, 0.035, 0.585, 0.105], "许愿树", 0.15)

    def _in_ka(self, img):
        return self._title_or_ocr(img, "ka_title.png",
                                  [0.42, 0.15, 0.58, 0.23], "王国活动", 0.30)

    def _dismiss_overlay(self, dev):
        for _ in range(5):
            img = dev.cap()
            if img is None:
                return
            v = V.overall(img)
            if v >= OVERLAY:
                return
            # ★ 2026-12-05 用户：领完宝箱回到许愿树就该停手。
            #   原来只认整体亮度，许愿树页亮度不够就一路按返回，把面板关掉后卡死。
            if self._in_wish(img) or self._in_ka(img) or self._is_main(img):
                return
            dev.back()
            dev.sleep(0.8)

    def _shortage_open(self, img):
        """「以下道具不足 / 立即购买」弹窗判定（道具不足时会弹，漏读被游戏拦下）。

        ★ 2026-12-15：原判据要求同时 OCR 到「不足」且「购买/立即」，实机
        04:01:24–04:02:11 漏判后退回 nav.tap_close_x 只点右上角 X，连点 9 次
        关不掉，且 tap_close_x 每次返回成功 → 静默失败、连失败截图都没存。
        放宽：「道具不足 / 以下道具」单词即判；「不足」单字仅在弹窗中上部
        才算，避免别处的「不足」（体力等）误判；跳过左下悬浮日志区防自指。
        """
        if img is None:
            return False
        try:
            for it in ocr.read_text(img):
                t = it["text"] or ""
                # 左下角是辅助自己的悬浮日志，里面的字不能当界面证据
                if it["cy"] > 0.84 and it["cx"] < 0.38:
                    continue
                if "道具不足" in t or "以下道具" in t:
                    return True
                if "不足" in t and 0.25 < it["cx"] < 0.75 and 0.25 < it["cy"] < 0.62:
                    return True
            return False
        except Exception:
            return False

    def _close_shortage(self, dev, tries=6):
        """关「道具不足/立即购买」弹窗：点弹窗自己的右上角 X（short_close 坐标），
        每点一次都验证弹窗是否消失，直到关掉为止。绝不去点「立即购买」（会花钻石）。"""
        for i in range(tries):
            img = dev.cap()
            if img is None:
                return True
            if not self._shortage_open(img):
                return True
            sc = self.B.get("short_close", [0.681, 0.271])
            dev.log("许愿树：道具不足弹窗 → 点右上 X 关闭（%d/%d）" % (i + 1, tries))
            dev.tap(sc[0], sc[1], "图色:道具不足弹窗X")
            dev.sleep(0.9)
        dev.log("许愿树：道具不足弹窗点了 %d 次没关掉，先停手（不点「立即购买」）" % tries)
        return False

    def _to_main(self, dev):
        log = dev.log
        try:
            if nav.back_to_main(dev, 8):
                return True
        except Exception:
            pass
        for _ in range(8):
            img = dev.cap()
            if img is None:
                return False
            # 道具不足弹窗叠在许愿树上方，nav.tap_close_x 只认最右上角 X 会点空。
            # 先关掉这个弹窗，再走正常的离开面板流程。
            if self._shortage_open(img):
                self._close_shortage(dev)
                continue
            main = self._is_main(img)
            wish = self._in_wish(img)
            ka = self._in_ka(img)
            if wish or ka:
                # ★ 2026-12-15：tap_close_x 只认最右上角 X，道具不足弹窗自己的 X
                #   在 (0.681,0.271)。原逻辑点完就 sleep 继续，界面没变也当成功，
                #   实机连点 9 次关不掉且零失败截图（静默失败）。这里点后复判界面，
                #   没关掉就存失败图 + 按返回键，不再空转。
                before = wish or ka   # 上面刚判过，别重复跑 OCR
                if nav.tap_close_x(dev, img):
                    dev.sleep(2.0)
                    after = dev.cap()
                    if after is not None:
                        still = self._in_wish(after) or self._in_ka(after)
                        if before and still and not self._is_main(after):
                            dev.save_fail_shot("wish_close_x_noop", after)
                            log("点了右上角 X 界面没变（弹窗没关掉）→ 改按返回键，不再空点")
                            dev.back()
                            dev.sleep(1.5)
                    continue
                log("没找到面板的 X → 只按返回键，不猜坐标")
                dev.back()
                dev.sleep(1.5)
                continue
            if main:
                return True
            ca = nav.close_any(dev, img, log)
            if ca == "back":
                log("弹窗关不掉，停手放弃，不再点坐标")
                return False
            if ca:
                continue
            self._dismiss_overlay(dev)
            dev.sleep(1.5)
        return False

    # ---------------- 领完判定 ----------------
    def _finished(self, dev):
        self._dismiss_overlay(dev)
        img = dev.cap()
        if img is None:
            return False
        try:
            if any("已获得" in it["text"] for it in ocr.read_text(img)):
                return True
        except Exception:
            pass
        if V.find_tpl(img, self.W.get("got_tpl", "wish_got.png"), self.got_box, 0.85) >= 0.85:
            return True
        stage_x = self.W.get("stage_x", [0.044, 0.092, 0.14])
        stage_y = self.W.get("stage_y", 0.914)
        return all(V.green_pixels(img, x, stage_y) > GREEN_PIX for x in stage_x)

    # ---------------- 单条委托 ----------------
    def _refresh(self, dev, cx):
        """刷新单条委托；点后校验，卡片没进入倒计时（绿键还在/没倒计时）就补点一次。

        ★ 2026-12-23：今天 16416 槽位4 连续 3 轮、16448 槽位4 连续 4 轮都「点了没变化」，
          模板命中只有 0.78~0.84（偏低易点到按钮边缘），每轮白耗 4~5 秒。
          阈值提到 0.85；点后等 1.1 秒看是否已进入刷新倒计时，没生效补点一次。
        """
        for attempt in range(2):
            img = dev.cap()
            p = None
            if img is not None:
                p = V.find_tpl_pos(img, "wish_refresh_btn.png",
                                   [cx - 0.075, 0.18, cx + 0.075, 0.26], 0.85)
            if p and p["score"] >= 0.85:
                dev.log("刷新这条委托（模板命中 %.2f）" % p["score"])
                dev.tap(p["cx"], p["cy"], "模板:许愿树刷新")
            else:
                dev.log("刷新按钮模板没命中（%.2f）→ 按实机位置点一次"
                        % (p["score"] if p else 0))
                dev.tap(cx - 0.020, self.refresh_y, "图色:许愿树刷新列表")
            dev.sleep(1.1)
            chk = dev.cap()
            if chk is None:
                return
            if cx in self._slot_waits(chk) or V.greenness(chk, cx + 0.004, self.btn_y) < GREEN:
                return       # 已进入刷新倒计时（或绿键已消失）→ 生效
            if attempt == 0:
                dev.log("槽位刷新后仍是绿键（可能点击被吞）→ 补点一次")

    def _slot_waits(self, img):
        """读每个槽位的「距离下个愿望 X分Y秒」，返回 {cx: 剩余秒}。

        只包含**还在刷新**的槽位；有愿望的槽位不返回。冷却槽位点了没反应，
        以前每轮四个都点一遍，看着就是「一张一张点开」还白点三下。
        """
        out = {}
        if img is None:
            return out
        try:
            its = ocr.read_text(img, [0.0, 0.27, 1.0, 0.42])
        except Exception:
            return out
        for cx in self.cards:
            txt = ""
            for it in its:
                if abs(it["cx"] - cx) <= 0.09:
                    txt += str(it["text"]).replace(" ", "")
            if not txt:
                continue
            # 「辣椒素饼干的愿望」也带「愿望」两字，不能只看这个词
            if "距离" not in txt and not re.search(r"\d+\s*(?:分|秒|小时)", txt):
                continue
            # 三个关键字分别找：整串可选的正则会在开头匹配空串，永远解析出 0
            sec = 0
            mh = re.search(r"(\d+)\s*小时", txt)
            mm = re.search(r"(\d+)\s*分", txt)
            ms = re.search(r"(\d+)\s*秒", txt)
            if mh:
                sec += int(mh.group(1)) * 3600
            if mm:
                sec += int(mm.group(1)) * 60
            if ms:
                sec += int(ms.group(1))
            out[cx] = sec if sec > 0 else 300
        return out

    @staticmethod
    def _fmt_left(sec):
        sec = max(0, int(sec))
        if sec >= 3600:
            return "%d 小时 %d 分" % (sec // 3600, (sec % 3600) // 60)
        if sec >= 60:
            return "%d 分 %d 秒" % (sec // 60, sec % 60)
        return "%d 秒" % sec

    @staticmethod
    def _in_chest_view(img):
        tl = V.box_bright(img, [0.00, 0.00, 0.16, 0.16])
        br = V.box_bright(img, [0.84, 0.84, 1.00, 1.00])
        card = V.box_bright(img, [0.20, 0.45, 0.30, 0.60])
        ct = V.box_bright(img, [0.42, 0.42, 0.58, 0.62])
        return tl < 30 and br < 30 and card < 60 and ct > 60

    def _chest_blob(self, img):
        """弹层里「最亮最彩的中间大块」定位箱子，不依赖皮肤模板。

        ★ 2026-12-08 实机：宝箱皮肤不止两种（棕箱 / 红皇冠箱 / 粉紫皇冠箱），
          模板对第三种只有 0.61~0.67，低于阈值就整轮领不到。
          弹层背景是纯黑遮罩，箱子必然是中间那块亮的、有颜色的大连通域，
          所以按几何位置兜底，任何新皮肤都能点开。
        """
        h, w = img.shape[:2]
        bx = [0.30, 0.18, 0.72, 0.92]
        x0, y0 = int(bx[0] * w), int(bx[1] * h)
        x1, y1 = int(bx[2] * w), int(bx[3] * h)
        roi = img[y0:y1, x0:x1]
        if roi.size == 0:
            return None
        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        s = hsv[:, :, 1].astype(np.int16)
        v = hsv[:, :, 2].astype(np.int16)
        mask = (((v > 80) & (s > 70)) | (v > 175)).astype(np.uint8)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((11, 11), np.uint8))
        ah, aw = roi.shape[:2]
        need = 0.02 * ah * aw
        n, _lab, stats, cents = cv2.connectedComponentsWithStats(mask, 8)
        best = None
        for i in range(1, n):
            _x, _y, ww, hh, area = stats[i]
            if area < need:
                continue
            ratio = area / float(ah * aw or 1)
            if ratio > 0.55:
                # 整屏都亮 → 不是黑遮罩弹层，宁可返回 None 也不盲点
                return None
            if not (0.45 <= ww / float(hh or 1) <= 2.0):
                continue
            cx, cy = cents[i]
            nx, ny = (x0 + cx) / w, (y0 + cy) / h
            d = ((nx - 0.50) ** 2 + (ny - 0.55) ** 2) ** 0.5
            if d > 0.22:
                continue
            if best is None or d < best[0]:
                best = (d, {"score": 0.99, "cx": nx, "cy": ny})
        return best[1] if best else None

    def _chest_tpl(self, img):
        """宝箱外观有多种皮肤（棕箱 / 红皇冠 / 粉紫皇冠…）：
        先按模板定位；模板都不中再按「弹层中间最亮大块」兜底。"""
        for name in CHEST_TPLS:
            p = V.find_tpl_pos(img, name, [0.33, 0.30, 0.67, 0.75], 0.72)
            if p and p.get("score", 0) >= 0.72:
                return name, p
        b = self._chest_blob(img)
        if b:
            return "亮块定位", b
        return None, None

    def _clear_chest_view(self, dev, max_rounds=3):
        opened = False
        for _ in range(max_rounds):
            img = dev.cap()
            if img is None:
                return opened
            if not self._in_chest_view(img):
                return opened
            dev.log("检测到每日宝箱界面 → 点中间箱子打开")
            name, ch = self._chest_tpl(img)
            if ch is None:
                dev.log("没认出宝箱位置（模板+亮块定位都没命中）→ 不点")
                dev.save_fail_shot("wish_chest_missing", img)
                return opened
            dev.tap(ch["cx"], ch["cy"], "图色:宝箱(%s)" % name)
            opened = True
            dev.sleep(1.0)
            im2 = dev.cap()
            if im2 is not None and nav.tap_continue(dev, im2):
                dev.sleep(1.0)
        return opened

    @staticmethod
    def _parse_have(left, need):
        s = re.sub(r"[^\d]", "", str(left))
        if not s:
            return None
        raw = int(s)
        cap = max(need * 3, need + 5)
        if raw <= cap:
            return raw
        cut = int(s[1:]) if s[1:] else None
        if cut is not None and cut <= cap:
            return cut
        return raw

    def _daily_progress(self, items):
        best = None
        for it in items or []:
            if it["cx"] > 0.25 or it["cy"] < 0.55 or it["cy"] > 0.92:
                continue
            t = re.sub(r"\s", "", it["text"]).replace("／", "/").replace("｜", "/")
            m = re.search(r"(\d+)\s*/\s*(\d+)", t)
            if not m:
                continue
            need = int(m.group(2))
            if not need:
                continue
            have = self._parse_have(int(m.group(1)), need)
            if have is None:
                continue
            best = {"have": have, "need": need}
        return best

    def _try_claim(self, dev):
        log = dev.log
        # ★ 2026-12-05 用户：奖励溢出时宝箱按钮会继续亮绿，能接着领下一个。
        #   领完一个必须回到许愿树重新判定，不能只领一个就退。
        for claim_i in range(1, 6):
            img = dev.cap()
            if img is None:
                return
            items0 = []
            try:
                items0 = ocr.read_text(img, [0, 0.40, 0.42, 1.0])
            except Exception:
                pass
            prog = self._daily_progress(items0)
            prog_z = None
            try:
                prog_z = self._daily_progress(ocr.read_text(img, [0.0, 0.55, 0.30, 0.95], scale=2))
            except Exception:
                pass
            if not prog:
                try:
                    prog_z = self._daily_progress(
                        ocr.read_text(img, [0.030, 0.812, 0.180, 0.858], scale=3)) or prog_z
                except Exception:
                    pass
            if prog_z and (not prog or prog_z["have"] > prog["have"]):
                prog = prog_z
            if any("已获得" in it["text"] or "己获得" in it["text"] for it in items0):
                log("每日宝箱今天已领取（面板显示已获得）")
                return
            if not prog and claim_i == 1:
                dbg = [it["text"] for it in items0
                       if it["cx"] < 0.30 and 0.50 < it["cy"] < 0.95]
                log("读不到每日宝箱进度；左下角 OCR：" + (" | ".join(dbg) if dbg else "无文字"))

            gimg = dev.cap()
            chest_green = V.greenness(gimg, 0.060, 0.830, 0.022, 0.012) if gimg is not None else 0
            if not prog:
                if chest_green < 30:
                    log("读不到每日宝箱进度，按钮也不亮（绿度 %d），先不领" % round(chest_green))
                    return
                log("读不到每日宝箱进度，但按钮亮绿（绿度 %d）→ 尝试领取" % round(chest_green))
            elif prog["have"] < prog["need"]:
                if chest_green < 30:
                    log("每日宝箱未满（OCR %d/%d，按钮绿度 %d），先不领"
                        % (prog["have"], prog["need"], round(chest_green)))
                    return
                log("每日宝箱 OCR 读数 %d/%d，但按钮亮绿（绿度 %d）→ 按可领取处理"
                    % (prog["have"], prog["need"], round(chest_green)))
            else:
                log("每日宝箱已满（%d/%d）→ 领取第 %d 个"
                    % (prog["have"], prog["need"], claim_i))

            dp = self.B.get("daily", [0.088, 0.74])
            dev.tap(dp[0], dp[1], "图色:每日宝箱")
            dev.sleep(1.6)
            opened = self._clear_chest_view(dev, 3)
            if not opened:
                # 没点开箱子：按钮可能被别的东西盖住，别再重复点
                log("宝箱弹层没认出来 → 本轮停止领取，不重复点按钮")
                dev.save_fail_shot("wish_chest_stuck")
                return
            # ★ 2026-12-16：每个宝箱结算层都是同一个「点击画面继续」位置，
            #   不清熔断的话第 4 个宝箱会被 _stick 当成连点卡住而误判认不出。
            nav.reset_cont_stick()
            for _ in range(2):
                im = dev.cap()
                if im is None:
                    break
                acted = nav.tap_continue(dev, im)
                if not acted:
                    # ★ 2026-12-14：许愿树四张卡都显示「距离下个愿望 9分钟」= 宝箱已领完，
                    #   这是正常空状态，不是卡死；别再刷失败截图。
                    waiting = False
                    try:
                        waiting = any("距离下个愿望" in (it.get("text") or "")
                                      for it in ocr.read_text(im))
                    except Exception:
                        pass
                    if waiting:
                        log("许愿树显示下次愿望倒计时 → 宝箱已领完，收手")
                        break
                    # ★ 2026-12-05 用户：不要盲点。认不出「点击继续」就不点
                    dev.log("宝箱结算层认不出「点击继续」→ 不点")
                    dev.save_fail_shot("wish_chest_settle", im)
                dev.sleep(1.8)
            # 不用 settle_done：它认不出许愿树页会一路按返回，把面板关掉
            self._dismiss_overlay(dev)
            dev.sleep(0.8)
        log("宝箱已连续领取 5 个 → 达到上限，收手")

    # ---------------- 入口 ----------------
    def _enter_wish(self, dev):
        log = dev.log
        entered = False
        try:
            mi = dev.cap()
            direct = None
            if mi is not None:
                if self._is_main(mi):
                    for it in ocr.read_text(mi, [0.0, 0.90, 0.45, 1.0]):
                        if "许愿树" in it["text"] and len(it["text"]) <= 6 and \
                                it["cy"] > 0.90 and it["cx"] < 0.40:
                            direct = it
                            break
                else:
                    log("画面不在主界面（有面板/弹窗挡着）→ 不点底部「许愿树」入口")
            if direct:
                log("主界面底部「许愿树」入口 @(%.3f,%.3f)" % (direct["cx"], direct["cy"]))
                dev.tap(direct["cx"], direct["cy"], "OCR:主界面许愿树入口")
                dev.sleep(2.0)
                dimg = dev.cap()
                entered = dimg is not None and self._in_wish(dimg)
                if not entered:
                    log("底部「许愿树」入口没进去 → 改走王国活动")
        except Exception:
            pass

        if entered:
            return True

        eimg = dev.cap()
        ep = nav.tap_kingdom_event(dev, eimg) if eimg is not None else None
        if not ep:
            log("没认出「王国活动」入口，放弃")
            self._to_main(dev)
            return False
        dev.sleep(1.8)
        ok = False
        for _ in range(4):
            im = dev.cap()
            if im is not None:
                ok = self._in_ka(im)
            if ok:
                break
            dev.sleep(1.0)
        if not ok:
            log("没进王国活动，放弃")
            self._to_main(dev)
            return False

        card = None
        wimg = dev.cap()
        if wimg is not None:
            try:
                for it in ocr.read_text(wimg):
                    if "许愿树" in it["text"] and len(it["text"]) <= 8:
                        card = it
                        break
            except Exception:
                pass
        if card:
            log("王国活动 → 点「许愿树」@(%.3f,%.3f)" % (card["cx"], card["cy"]))
            dev.tap(card["cx"], card["cy"], "OCR:王国活动许愿树")
        else:
            # 老号主界面底部没有许愿树入口，只能走王国活动；
            # 卡片文字没认出来时绝不盲点固定坐标（会点进建筑/其他活动）
            log("王国活动面板里没认出「许愿树」卡片 → 不盲点，回主界面")
            self._to_main(dev)
            return False
        dev.sleep(2.0)
        img2 = dev.cap()
        ok2 = img2 is not None and self._in_wish(img2)
        if not ok2:
            log("没进许愿树，放弃")
            self._to_main(dev)
            return False
        return True

    # ---------------- 主流程 ----------------
    def run(self, dev):
        log = dev.log
        allow_deliver = FEAT.on("wish", "deliver")
        allow_refresh = FEAT.on("wish", "refresh")
        allow_claim = FEAT.on("wish", "claim")
        if not (allow_deliver or allow_refresh or allow_claim):
            log("许愿树：所有子功能均未勾选 → 跳过")
            return True
        state = DailyState(dev.serial)
        if settings.get("wish_stop_done", True) and state.is_done_today("wish"):
            log("许愿树今天已完成，按设置不再进入")
            return True

        if not self._to_main(dev):
            log("回不到主界面，放弃")
            return False
        if not self._enter_wish(dev):
            return False

        keep = settings.get("keep_stock", 50)
        stop_when_done = settings.get("wish_stop_done", True)
        log("库存阈值 keep_stock = %d，领完每日奖励%s" % (keep, "就停" if stop_when_done else "后继续提交"))

        delivered = 0
        refreshed = 0
        round_complete = False
        bad_slots = {}

        def _do_refresh(cx):
            if not allow_refresh:
                return False
            self._refresh(dev, cx)
            return True

        try:
            if self._finished(dev) and stop_when_done:
                log("每日奖励今天已领完，不提交任何委托")
                state.mark_today("wish")
                return True
            if self._finished(dev):
                log("每日奖励已领完，但设置是「继续提交」，接着交委托")

            for rnd in range(1, MAX_ROUNDS + 1):
                if not allow_deliver:
                    break
                alive = 0
                waiting = 0
                tried_slots = set()
                refreshed0 = refreshed
                unread_this_round = False
                log("—— 第 %d 轮 ——" % rnd)

                self._clear_chest_view(dev, 2)
                pre = dev.cap()
                if pre is None:
                    log("截不到画面，结束")
                    break
                waits = self._slot_waits(pre)
                ready = [cx for cx in self.cards if cx not in waits]
                if not ready:
                    # ★ 2026-12-05 用户：四个槽位都在刷新时它直接退出，还当成
                    #   今天做完了 → 明天才回来。改成按最近的刷新倒计时安排下次
                    #   到点（面板/日志都能看到还有多久），不标记今日完成。
                    remain = min(waits.values()) if waits else 300
                    log("四个槽位都在刷新：最近 %s 后 → 到点自动回来交"
                        % self._fmt_left(remain))
                    self.completed_today = False
                    clk = getattr(dev, "clock", None)
                    if clk is not None:
                        try:
                            clk.set_due("wish", time.time() * 1000 + (remain + 20) * 1000)
                        except Exception:
                            pass
                    round_complete = True
                    break
                if len(ready) < len(self.cards):
                    log("跳过 %d 个还在刷新的槽位，只点开 %d 个有愿望的"
                        % (len(self.cards) - len(ready), len(ready)))
                # ★ 2026-12-17 用户：要把待完成的卡一次性全展开，别一张一张展开。
                #   实机：连续快点多张卡时游戏只展开最后点的那张（前一张的展开动画被
                #   打断），看着就是「一个一个展开」，其余槽位一直判成刷新等待。
                #   改成逐张点开、每张等展开动画完成（约 0.9s），全部点完再统一截帧判定。
                for k, cx in enumerate(ready):
                    dev.tap(cx, self.card_y, "图色:许愿树卡片")
                    if k + 1 < len(ready):
                        dev.sleep(0.9)
                dev.sleep(1.6)

                scan = dev.cap()
                if scan is None:
                    log("截不到画面，结束")
                    break
                # 兜底：点了却没展开的卡（既没绿键也没有刷新倒计时）单独补点，确保全部展开
                for _retry in range(2):
                    if scan is None:
                        break
                    wscan = self._slot_waits(scan)
                    miss = [cx1 for cx1 in ready
                            if V.greenness(scan, cx1 + 0.004, self.btn_y) < GREEN
                            and cx1 not in wscan]
                    if not miss:
                        break
                    log("有 %d 张卡没展开 → 逐张补点" % len(miss))
                    for cx1 in miss:
                        dev.tap(cx1, self.card_y, "图色:许愿树卡片")
                        dev.sleep(1.0)
                    dev.sleep(1.2)
                    scan = dev.cap()
                states = []
                any_unread = False
                for cx1 in self.cards:
                    green1 = V.greenness(scan, cx1 + 0.004, self.btn_y) >= GREEN
                    held1 = read_held_numbers(scan, cx1) if green1 else {"nums": [], "reason": "不可交付"}
                    if green1 and not held1["nums"] and not held1.get("low"):
                        any_unread = True
                    states.append({"cx": cx1, "green": green1, "held": held1})
                if any_unread:
                    log("许愿树有槽位数字未读出（读不出就不交付，免得物品不够白交）")

                for idx, st in enumerate(states):
                    cx = st["cx"]
                    if not st["green"]:
                        waiting += 1
                        log("槽位%d 已进入刷新等待" % (idx + 1))
                        continue
                    held = st["held"]
                    if held.get("low"):
                        log("槽位%d %s → 刷新单条" % (idx + 1, held["reason"]))
                        if _do_refresh(cx):
                            refreshed += 1
                        continue
                    if not held["nums"]:
                        # ★ 2026-12-07 用户：物品不够也提交了。
                        #   原来这里「数字读不出但绿键亮 → 直接交付」，等于拿
                        #   库存去赌；游戏对不够的委托也会把按钮画成绿的，赌输
                        #   就白交一次（还弹道具不足框）。改成读不出就不交。
                        unread_this_round = True
                        log("槽位%d 数字未读出（%s）→ 为防物品不够，本轮不交付"
                            % (idx + 1, held["reason"]))
                        continue
                    if idx in bad_slots:
                        if not bad_slots[idx].get("refreshed"):
                            bad_slots[idx]["refreshed"] = True
                            log("槽位%d 上轮交付被游戏拦下 → 刷新单条，避免反复点" % (idx + 1))
                            self._refresh(dev, cx)
                            refreshed += 1
                        else:
                            log("槽位%d 已刷新仍不可交 → 本轮跳过" % (idx + 1))
                        continue
                    holds = held["nums"][:]
                    pairs = held.get("pairs") or []
                    low = [v for v in holds if v < keep]
                    short = [(h, n) for h, n in pairs if h < n]
                    log("槽位%d 持有量 %s%s" % (
                        idx + 1, holds,
                        ("（需求 %s）" % [n for _h, n in pairs]) if pairs else ""))
                    # ★ 2026-12-07：先判「持有 < 需求」，这才是交不了的直接原因；
                    #   以前没有需求值，只能比库存阈值 keep，物品不够也照交。
                    if short:
                        log("槽位%d 持有 %d < 需求 %d → 交不了，刷新单条"
                            % (idx + 1, short[0][0], short[0][1]))
                        if _do_refresh(cx):
                            refreshed += 1
                        continue
                    if low:
                        log("槽位%d 持有量 %s < %d → 刷新单条" % (idx + 1, low, keep))
                        if _do_refresh(cx):
                            refreshed += 1
                        continue
                    # ★ 2026-12-20 用户：左边三个一直没动，一直在交一个，应该同时处理四个才下一轮。
                    #   根因：同一秒内连点 4 个交付按钮，中间没有等待，游戏动画没走完就点下一个，
                    #   点击被吞 → 下一轮读到同样的数字又点一遍，死循环。
                    #   改：点前先确认按钮还是绿的（动画/弹层期间不点），点后等一下再找下一个。
                    cur = dev.cap()
                    if cur is not None and V.greenness(cur, cx + 0.004, self.btn_y) < GREEN:
                        log("槽位%d 交付按钮已变灰（可能已交）→ 跳过" % (idx + 1))
                        continue
                    dev.tap(cx + 0.004, self.btn_y, "图色:许愿树交付")
                    tried_slots.add(idx)
                    delivered += 1
                    alive += 1
                    log("槽位%d 交付（累计 %d）" % (idx + 1, delivered))
                    dev.sleep(1.1)

                chk = dev.cap()
                if chk is not None:
                    buy_all = self._shortage_open(chk) or V.greenness(chk, 0.508, 0.673) > GREEN
                    if buy_all:
                        log("交付后有「道具不足/购买」框 → 关掉（绝不点「立即购买」花钻石）")
                        self._close_shortage(dev)
                        for bs in tried_slots:
                            bad_slots[bs] = bad_slots.get(bs) or {}
                        log("本轮被拦下的槽位 → 下一轮刷新（共 %d 个）" % len(tried_slots))

                # ★ 2026-12-20：交付后验证。被点过的槽位如果还是绿键且数字没变
                #   → 说明游戏没受理（动画/吞点击），标成 bad_slot，下一轮刷新单条，
                #   避免同一张卡被无限重复点。
                if tried_slots and chk is not None and not self._shortage_open(chk):
                    for idx in sorted(tried_slots):
                        cx1 = self.cards[idx]
                        still_green = V.greenness(chk, cx1 + 0.004, self.btn_y) >= GREEN
                        if not still_green:
                            continue
                        held1 = read_held_numbers(chk, cx1)
                        prev = states[idx]["held"]
                        same = (held1.get("nums") == prev.get("nums")
                                and bool(held1.get("nums")))
                        if same:
                            log("槽位%d 交付后数字没变 → 下一轮刷新单条" % (idx + 1))
                            bad_slots[idx] = bad_slots.get(idx) or {}
                            bad_slots[idx]["refreshed"] = False
                        else:
                            log("槽位%d 交付成功（持有量 %s → %s）"
                                % (idx + 1, prev.get("nums"), held1.get("nums")))

                self._dismiss_overlay(dev)

                round_done = waiting >= len(self.cards)
                if round_done:
                    round_complete = True
                if stop_when_done and self._finished(dev):
                    log("每日奖励已领完 → 本轮完成，今天不再进入许愿树")
                    state.mark_today("wish")
                    round_complete = True
                    break
                if self._finished(dev) and not stop_when_done:
                    log("每日奖励已领完，继续交（设置没勾「领完就停」）")
                if round_done:
                    # ★ 2026-12-17：四张卡都不亮绿、又读不到刷新倒计时 → 别再空转 30 轮，
                    #   10 分钟后再回来试（不标记今日完成）
                    if not waits and alive == 0 and refreshed == refreshed0:
                        log("四个槽位都不可交、也读不到刷新倒计时 → 10 分钟后再试")
                        from ..core import cooldown as CD
                        CD.Cooldown(dev.serial).set_sec("wish", 600)
                        break
                    # 交给下一轮开头：读刷新倒计时 → 安排到点回来交
                    continue
                if alive == 0 and refreshed == refreshed0:
                    if unread_this_round:
                        log("这一轮数字未读出且没有可交付/可刷新 → 30 分钟后再试")
                        from ..core import cooldown as CD
                        CD.Cooldown(dev.serial).set_sec("wish", 1800)
                    else:
                        log("这一轮既没有可交付的委托，也没有刷新成功，结束")
                    break
                if rnd >= MAX_ROUNDS:
                    log("达到安全轮次上限 %d，先退出" % MAX_ROUNDS)
                    break

            if allow_claim:
                self._try_claim(dev)
        finally:
            self._dismiss_overlay(dev)
            self._to_main(dev)

        log("许愿结束：交付 %d 次，刷新 %d 条%s"
            % (delivered, refreshed, "（本轮已完成）" if round_complete else ""))
        return delivered > 0 or round_complete
