# -*- coding: utf-8 -*-
"""商店自动采集：大嘴鹦鹉海滩交易所 + 璀璨贝艺廊。

移植 APK 功能/沙滩交易所.js、功能/贝艺廊.js 的核心采集流程：
  贸易中心 → 点商店入口 → 切道具页 → 复位到第一屏 → 逐屏逐格点开详情
  → OCR 物品名 + 从详情弹窗裁图标（110x110）→ 按图标指纹去重
  → 存本地采集库 data/shop_stock.json + data/shop_icons/
  物品库勾选（设置里的 shop_items）命中的物品顺手购买；不勾不花钱。

采集本身不消耗任何货币；只有绿色「购买」按钮才花货币。
「以下道具不足」弹窗只关闭，绝不点钻石购买。
"""
import json
import os
import re
import time

import cv2

from ..core import cooldown as CD, features as FEAT, gamecfg, nav, ocr, settings
from ..core.paths import DATA_DIR
from ..core.vision import (
    crop_icon, crop_icon_auto, find_tpl, find_tpl_pos, green_pixels, greenness,
    icon_key_stable, icon_sig, imwrite_unicode, red_ratio, sig_dist,
)

STOCK_PATH = os.path.join(DATA_DIR, "shop_stock.json")
ICON_DIR = os.path.join(DATA_DIR, "shop_icons")


# ---------------------------------------------------------------- 名字规范

# 详情弹窗里会 OCR 到的界面词，绝不能当物品名写库
_UI_WORDS = (
    "购买", "最多", "最大", "剩余", "库存", "价格", "刷新", "关闭", "详情",
    "出售", "兑换", "获得", "数量", "持有", "稀有", "材料", "描述", "等级",
    "限购", "今日", "售罄", "已售", "上架", "下架", "确认", "取消", "返回",
    "钻石", "货币", "总计", "合计", "需要", "道具不足", "选择", "数量选择",
)


def name_ok(t):
    """物品名是否可信：至少 2 个汉字、不含界面词/纯数字/符号。"""
    t = str(t or "").strip()
    if len(t) < 2 or len(t) > 14:
        return False
    if any(w in t for w in _UI_WORDS):
        return False
    cjk = sum(1 for ch in t if "\u4e00" <= ch <= "\u9fff")
    if cjk < 2:
        return False
    # 纯数字/价格（1,200 / x3 / 12.5万）直接丢
    if re.fullmatch(r"[0-9０-９\s,，.．:：xX×*％%万千百十+-]+", t):
        return False
    if re.search(r"[×xX]\s*\d", t) or re.search(r"\d+\s*[个件张枚包袋盒]$", t):
        return False
    if t.lower().startswith("ico#"):
        return False
    return True


def name_key(n):
    """物品名归一化键：去空白/标点、统一常见 OCR 变体，用于去重。"""
    n = str(n or "").strip()
    if not n:
        return ""
    n = re.sub(r"[\s\u3000·・.,，。、:：;；!！?？'\"“”‘’()（）\[\]【】<>《》\-—_/\\|]+", "", n)
    n = (n.replace("閃", "闪").replace("遠", "速").replace("暈", "型")
          .replace("褲", "神").replace("支缓", "支援").replace("玻犁", "玻璃")
          .replace("快遠", "快速"))
    if "粉末" in n:
        n = n.replace("型粉末", "粉末")
    if "砂糖" in n:
        n = n.replace("结晶", "")
    if "加速" in n or "加券" in n or "加速卷" in n:
        n = n.replace("分钟", "分").replace("小时", "时")
        n = "加速券_" + re.sub(r"[^0-9分时天]", "", n)
    return n.lower()


# ---------------------------------------------------------------- 本地采集库

def load_stock():
    """读本地采集库；没有/损坏时返回空结构。"""
    try:
        with open(STOCK_PATH, "r", encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get("shops"), dict):
            return d
    except Exception:
        pass
    return {"shops": {}}


def save_stock(d):
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = STOCK_PATH + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        os.replace(tmp, STOCK_PATH)
    except Exception:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass


def _sig_of(fn):
    """从指纹命名的图标文件名里取稳定指纹：xxx_sigico0012...png → ico0012..."""
    m = re.search(r"_sig(ico[0-9A-Za-z]+)\.png$", str(fn or ""), re.I)
    return m.group(1).lower() if m else ""


def _popup_open(img):
    """详情弹窗是否真的打开。

    弹窗打开时四周有暗化遮罩、中心是亮面板，所以「中心 - 四周」亮度差很大；
    货架列表状态四周和中心亮度接近，靠绿色按钮判定会假阳性（货架价格条本身
    就是亮绿色），必须再加这一层才能不把货架卡片当弹窗截图标。
    """
    try:
        import numpy as np
        h, w = img.shape[:2]
        g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
        k = max(6, int(min(h, w) * 0.045))
        edge = np.concatenate([
            g[:k, :].ravel(), g[-k:, :].ravel(),
            g[:, :k].ravel(), g[:, -k:].ravel()]).mean()
        c = g[int(h * 0.30):int(h * 0.70), int(w * 0.35):int(w * 0.65)]
        return float(c.mean() - edge) > 32.0
    except Exception:
        return False


def _center_diff(a, b):
    """点击前后中心区域的平均灰度差（弹窗真弹出会很大）。"""
    try:
        import numpy as np
        if a is None or b is None:
            return 999.0
        h, w = a.shape[:2]
        y0, y1 = int(h * 0.08), int(h * 0.48)
        x0, x1 = int(w * 0.26), int(w * 0.74)
        ga = cv2.cvtColor(a[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY).astype(np.float32)
        gb = cv2.cvtColor(b[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY).astype(np.float32)
        return float(np.abs(ga - gb).mean())
    except Exception:
        return 999.0


def icon_name_by_sig(key, sig):
    s = re.sub(r"[^0-9A-Za-z]", "", str(sig or ""))
    if len(s) > 28:
        s = s[:28]
    return (key + "_sig" + s + ".png") if s else ""


def sim_merge_idx(nk, out, seen_sig, feat, thr):
    """按 16x16 图标特征在一轮扫描结果里找「同一件」的下标；找不到返回 -1。

    ★ 2026-12-15：图像相似但名字明确不同 → 不是同一件物品。
      8x8 灰度指纹不看颜色，粉末 8 种×3 品质里好几组撞车（闪亮奇袭 /
      闪亮射击 / 闪亮支援 共用 ico001018183c7c7e7e），旧版直接合并，
      后一种粉末的名字会把前一种覆盖掉，清单里就少了一种。
      只有名字归一化后相同、或有一方没名字时才允许按图像合并。
    """
    if not feat:
        return -1
    for old_feat, old_idx in seen_sig:
        if sig_dist(feat, old_feat) < thr:
            old_nk = ""
            if 0 <= old_idx < len(out):
                old_nk = name_key(out[old_idx].get("name"))
            if nk and old_nk and nk != old_nk:
                continue
            return old_idx
    return -1


def merge_shop(key, label, fresh):
    """把本轮采集合并进已有清单（旧物品永久保留，同指纹更新位置/图标）。"""
    d = load_stock()
    shops = d.setdefault("shops", {})
    shop = shops.setdefault(key, {"label": label, "items": []})
    shop["label"] = label
    old = shop.get("items") or []
    by_sig = {}
    by_name = {}
    for it in old:
        sg = _sig_of(it.get("icon"))
        if sg and sg not in by_sig:
            by_sig[sg] = it
        nm = str(it.get("name") or "")
        nk = name_key(nm)
        if nk and nk not in by_name:
            by_name[nk] = it

    for it in fresh:
        sg = _sig_of(it.get("icon"))
        prev = by_sig.get(sg) if sg else None
        # ★ 指纹相同但名字不同 → 不是同一件物品（小图标容易撞指纹）。
        #   否则会把已有条目的名字覆盖掉，清单里就少了这一种。
        if prev is not None:
            pn = str(prev.get("name") or "")
            nn = str(it.get("name") or "")
            if pn and nn and name_key(pn) != name_key(nn):
                prev = None
        if prev is None:
            nm = str(it.get("name") or "")
            nk = name_key(nm)
            if nk and nk in by_name:
                prev = by_name[nk]
        if prev is None:
            # 位置兜底：双方都没有指纹（早期按位置命名的图）
            for cand in old:
                if (cand.get("page"), cand.get("slot")) == (it.get("page"), it.get("slot")):
                    if not _sig_of(cand.get("icon")) and not sg:
                        prev = cand
                        break
        if prev is not None:
            nn = it.get("name") or ""
            pn = str(prev.get("name") or "")
            # 名字只在「新名更可信」时覆盖：旧名是占位/更短才换，避免 OCR 抖动来回改
            if nn and (not name_ok(pn) or len(nn) > len(pn)):
                prev["name"] = nn
            prev["soldout"] = False
            prev["page"] = it.get("page")
            prev["slot"] = it.get("slot")
            prev["x"] = it.get("x")
            prev["y"] = it.get("y")
            if it.get("icon"):
                prev["icon"] = it.get("icon")
            if it.get("pick") or prev.get("pick"):
                prev["pick"] = True
            if it.get("bought"):
                prev["bought"] = True
        else:
            old.append(it)
            by_name[name_key(it.get("name"))] = it
            sg2 = _sig_of(it.get("icon"))
            if sg2:
                by_sig[sg2] = it
    shop["items"] = old
    save_stock(d)
    return old


def _load_want(key):
    """物品库该商店分组勾选的物品名（settings.shop_picks[key]）。

    兼容旧版单一列表 settings.shop_items。
    """
    try:
        picks = settings.get("shop_picks")
        if isinstance(picks, dict):
            names = picks.get(key) or []
        else:
            names = settings.get("shop_items") or []
        return {str(n).strip() for n in names if str(n).strip()}
    except Exception:
        return set()


def _want_match(name, want):
    if not name or not want:
        return None
    if name in want:
        return name
    nk = name_key(name)
    if not nk:
        return None
    # 先按归一化名精确匹配（标点/OCR 变体不影响勾选）
    for k in want:
        if name_key(k) == nk:
            return k
    best = None
    for k in want:
        kk = name_key(k)
        if len(kk) >= 2 and (kk in nk or nk in kk):
            if best is None or len(kk) > len(name_key(best)):
                best = k
    return best


# ---------------------------------------------------------------- 通用识别

def item_name(items):
    """从详情弹窗 OCR 结果里取物品名（排除「稀有材料」「持有数量」等标签）。"""
    skip = ("稀有", "材料", "持有", "数量", "购买", "描述", "级")
    cands = [it for it in (items or [])
             if 0.33 <= it.get("cx", 0) <= 0.67 and 0.33 <= it.get("cy", 0) <= 0.43]
    cands.sort(key=lambda it: it.get("cy", 0))
    for it in cands:
        t = str(it.get("text") or "").strip()
        if len(t) < 2 or t.isdigit():
            continue
        if any(s in t for s in skip):
            continue
        if not name_ok(t):
            continue
        return t
    return None


def item_name_zoom(img):
    if img is None:
        return None
    try:
        return item_name(ocr.read_text(img, [0.30, 0.30, 0.70, 0.46], scale=2.0))
    except Exception:
        return None


def shortage_open(img):
    """「以下道具不足」弹窗（材料不够时游戏会推销钻石购买）。"""
    if img is None:
        return False
    try:
        for it in ocr.read_text(img, [0.05, 0.15, 0.95, 0.95]):
            t = str(it.get("text") or "").replace(" ", "")
            if "以下道具不足" in t:
                return True
            if "道具不足" in t and len(t) <= 8:
                return True
    except Exception:
        pass
    return False


def close_shortage(dev, img=None):
    """关掉「以下道具不足」：返回键优先，仍关不掉才点它自己的 X，不点钻石购买。"""
    dev.back()
    dev.sleep(0.8)
    chk = dev.cap()
    if chk is not None and not shortage_open(chk):
        return True
    base = img if img is not None else chk
    if base is not None:
        for tpl in ("parrot_detail_x.png", "btn_close_x.png"):
            p = find_tpl_pos(base, tpl, [0.52, 0.20, 0.70, 0.36], 0.66)
            if p["score"] >= 0.66:
                dev.tap(p["cx"], p["cy"], "模板:" + tpl)
                dev.sleep(1.0)
                return True
    # ★ 2026-12-05 用户：不要盲点。模板都没认出关闭按钮就不点
    dev.log("道具不足弹窗没认出关闭按钮 → 不点")
    dev.sleep(0.8)
    return False


def _row_sig(img, slot_y):
    """格子那一带的灰度采样，用来判断「这一滑有没有动」。"""
    h, w = img.shape[:2]
    y0 = int((slot_y - 0.14) * h)
    y1 = int((slot_y + 0.10) * h)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    out = []
    for gy in range(8):
        y = min(h - 1, max(0, int(y0 + (y1 - y0) * (gy + 0.5) / 8)))
        for gx in range(32):
            x = min(w - 1, max(0, int(w * (gx + 0.5) / 32)))
            out.append(float(gray[y, x]))
    return out


def _grid_sig(img):
    h, w = img.shape[:2]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    out = []
    for j in range(16):
        y = int(h * (0.28 + (0.94 - 0.28) * (j + 0.5) / 16))
        for i in range(32):
            x = int(w * (0.10 + (0.92 - 0.10) * (i + 0.5) / 32))
            out.append(float(gray[min(h - 1, y), min(w - 1, x)]))
    return out


def _sig_diff(a, b):
    if not a or not b or len(a) != len(b):
        return 999.0
    return sum(abs(x - y) for x, y in zip(a, b)) / float(len(a))


# ---------------------------------------------------------------- 海滩交易所

class ParrotCollector:
    key = "parrot_item"
    label = "海滩交易所 · 道具交换所"
    TITLE_BOX = [0.270, 0.070, 0.730, 0.195]
    BUY_BOX = [0.425, 0.645, 0.575, 0.760]
    DETAIL_X_BOX = [0.660, 0.180, 0.800, 0.330]
    TAB_BOX = [0.25, 0.88, 0.80, 1.00]
    FREE_BOX = [0.740, 0.460, 0.998, 0.630]
    DETAIL_X_BOX2 = [0.62, 0.13, 0.82, 0.33]

    def __init__(self, dev):
        self.dev = dev
        self.log = dev.log
        self.T = gamecfg.screen("parrot_shop")
        self.B = self.T.get("buttons", {})
        self.TPL = self.T.get("tpl", {})
        self.THR = float(self.T.get("tpl_thr", 0.82))
        self.want = _load_want(self.key)

    # ---------- 进出店 ----------
    def _on_parrot(self, img):
        """是否在海滩交易所（道具交换所）界面：标题模板 + OCR 双兜底。"""
        if img is None:
            return False
        if find_tpl(img, "parrot_title.png", self.TITLE_BOX, 0.82) >= 0.82:
            return True
        try:
            for it in ocr.read_text(img, [0.0, 0.0, 0.6, 0.25]):
                t = str(it.get("text") or "")
                if "海滩交易所" in t or "道具交换所" in t or "交换所" in t:
                    return True
        except Exception:
            pass
        return False

    def _open(self):
        p = self.B.get("trade_entry", [0.155, 0.688])
        self.log("贸易中心 → 大嘴鹦鹉海滩交易所 @(%.3f,%.3f)" % (p[0], p[1]))
        for attempt in range(2):
            self.dev.tap(p[0], p[1], "图色:海滩交易所入口")
            self.dev.sleep(2.6)
            img = self.dev.cap()
            if self._on_parrot(img):
                return True
            self.log("第 %d 次没进到海滩交易所，重试" % (attempt + 1))
        self.log("没进到海滩交易所")
        self.dev.save_fail_shot("parrot_enter_fail", img)
        return False

    def _close_shop(self):
        # 详情弹窗还开着先关掉，再点右上 X
        self._close_overlay()
        c = self.B.get("close", [0.967, 0.054])
        self.dev.tap(c[0], c[1], "图色:关闭海滩交易所")
        self.dev.sleep(1.2)

    # ---------- 页签 / 刷新 ----------
    def _go_item_tab(self):
        img = self.dev.cap()
        p = find_tpl_pos(img, "parrot_tab_item.png", self.TAB_BOX, 0.82) \
            if img is not None else {"score": 0.0}
        if p["score"] >= 0.82:
            self.log("模板命中「道具交换所」(%.2f) @(%.3f,%.3f)"
                     % (p["score"], p["cx"], p["cy"]))
            self.dev.tap(p["cx"], p["cy"], "模板:parrot_tab_item")
        else:
            hit = None
            if img is not None:
                try:
                    for it in ocr.read_text(img):
                        t = str(it.get("text") or "").replace(" ", "")
                        if "道具交换所" not in t:
                            continue
                        if 0.20 < it["cy"] < 0.40 or it["cy"] > 0.84:
                            hit = it
                            break
                except Exception:
                    pass
            if hit is not None:
                self.log("OCR 命中「道具交换所」@(%.3f,%.3f)" % (hit["cx"], hit["cy"]))
                self.dev.tap(hit["cx"], hit["cy"], "OCR:道具交换所")
            else:
                t = self.B.get("tab_item", [0.384, 0.941])
                self.log("「道具交换所」模板/文字未命中 → 用配置坐标")
                self.dev.tap(t[0], t[1], "图色:道具交换所页签")
        self.dev.sleep(1.4)

    def _read_restock_sec(self, img):
        """读当前商店页的「距离补货 HH:MM:SS」倒计时，返回秒；读不出返回 0。"""
        if img is None:
            return 0
        best = 0
        try:
            its = ocr.read_text(img)
        except Exception:
            its = []
        for r in CD.merge_time_rows(its, 0, 1):
            t = str(r.get("text") or "")
            if not t or ("补货" not in t and "剩余" not in t):
                continue
            sec0 = CD.parse_restock_seconds(t)
            if sec0 > 0 and (not best or sec0 < best):
                best = sec0
        try:
            zits = ocr.read_text(img, [0.60, 0.45, 1.0, 0.65], scale=2.0)
            zsec = 0
            for r in CD.merge_time_rows(zits, 0, 1):
                t = str(r.get("text") or "")
                if not t or ("补货" not in t and "剩余" not in t):
                    continue
                sec0 = CD.parse_restock_seconds(t)
                if sec0 > 0 and (not zsec or sec0 < zsec):
                    zsec = sec0
            best = CD.pick_timer(best, zsec) or best
        except Exception:
            pass
        return best

    def _free_refresh(self, tab="item"):
        """有免费刷新就点（不消耗货币）；次数用完就采当前货架。

        ★ 2026-12-20 用户：海上贸易补货时间没到就进去了。
          根因：只在手机版沙滩交易所.js 里读了「距离补货」倒计时并写
          parrot_refresh_item / parrot_refresh_coin；PC 端移植漏了这一步，
          trade.py 读两个 cd key 永远是 0 → 走 1 小时兜底，每小时硬进一次。
          这里没有免费刷新按钮时读补货倒计时写入对应 cd key（读不出则
          设 10 分钟后再来），trade 的「跟着商店补货走」才真正生效。
        """
        cd_key = "parrot_refresh_coin" if tab == "coin" else "parrot_refresh_item"
        img = self.dev.cap()
        tpl = self.TPL.get("free_refresh", "parrot_free_refresh.png")
        p = find_tpl_pos(img, tpl, self.FREE_BOX, self.THR) \
            if img is not None else {"score": 0.0}
        at = None
        if p["score"] >= self.THR:
            at = (p["cx"], p["cy"], "模板:parrot_free_refresh")
        else:
            if img is not None:
                try:
                    for it in ocr.read_text(img):
                        if "免费刷新" in str(it.get("text") or ""):
                            at = (it["cx"], it["cy"], "OCR:免费刷新")
                            break
                except Exception:
                    pass
        if at is None:
            # 免费刷新用完 → 读「距离补货」倒计时设置冷却，避免没到点又进来
            sec = self._read_restock_sec(img)
            cd = CD.Cooldown(self.dev.serial)
            if sec > 0:
                cd.set_sec(cd_key, sec)
                self.log("未发现「免费刷新」按钮（次数已用完），距补货 %s → 到点再来"
                         % CD.fmt(sec * 1000))
            else:
                cd.set_sec(cd_key, 600)
                self.log("未发现「免费刷新」按钮且补货时间读不出 → 10 分钟后再来")
            return
        self.log("点免费刷新 @(%.3f,%.3f)" % (at[0], at[1]))
        self.dev.tap(at[0], at[1], at[2])
        self.dev.sleep(1.4)

    # ---------- 详情弹窗 ----------
    def _buy_open(self, img):
        if img is None:
            return 0.0
        tpl = self.TPL.get("buy", "parrot_buy.png")
        return find_tpl(img, tpl, self.BUY_BOX, self.THR)

    def _close_overlay(self):
        img = self.dev.cap()
        if self._buy_open(img) < self.THR:
            return
        self.dev.back()
        self.dev.sleep(0.7)
        chk = self.dev.cap()
        if self._buy_open(chk) >= self.THR:
            # ★ 关闭 X 必须由 parrot_detail_x.png 定位；认不出就再按一次返回，不猜坐标
            xp = find_tpl_pos(chk, "parrot_detail_x.png", self.DETAIL_X_BOX2, 0.70)
            if xp is not None and xp.get("score", 0) >= 0.70:
                self.dev.tap(xp["cx"], xp["cy"], "模板:parrot_detail_x")
                self.dev.sleep(0.25)
            else:
                self.dev.log("认不出详情关闭 X → 再按一次返回，不点固定坐标")
                self.dev.back()
                self.dev.sleep(0.5)

    def _close_at(self, xp):
        if xp and xp.get("score", 0) >= 0.70:
            self.dev.tap(xp["cx"], xp["cy"], "模板:parrot_detail_x")
            self.dev.sleep(0.22)
            return
        self._close_overlay()

    def _buy(self, name):
        """只有勾选物品才走这里。返回 ok / short / tapfail。

        ★ 购买会花货币，落点必须由 parrot_buy.png 模板给出；模板认不出就不买。
        """
        if not FEAT.on("trade", "buy"):
            self.log("  自动采购未勾选 → 不买「%s」" % name)
            self._close_overlay()
            return "tapfail"
        self.log("  勾选命中「%s」→ 购买" % name)
        img = self.dev.cap()
        bp = None
        if img is not None:
            bp = find_tpl_pos(img, self.TPL.get("buy", "parrot_buy.png"),
                              self.BUY_BOX, self.THR)
        if bp is None or bp.get("score", 0) < self.THR:
            self.log("  没认出绿色「购买」按钮 → 这件不买（不花货币）")
            self._close_overlay()
            return "tapfail"
        ok = self.dev.tap(bp["cx"], bp["cy"], "模板:parrot_buy")
        self.dev.sleep(1.0)
        chk = self.dev.cap()
        if chk is not None and shortage_open(chk):
            self.log("  「%s」以下道具不足 → 关闭弹窗，不花钻石" % name)
            close_shortage(self.dev, chk)
            self._close_overlay()
            return "short"
        self._close_overlay()
        return "ok" if ok else "tapfail"

    # ---------- 扫描 ----------
    def _sold_out(self, img, cx):
        rw = float(self.T.get("slot_rw", 0.06))
        box = [max(0.0, cx - rw), float(self.T.get("slot_y0", 0.585)),
               min(1.0, cx + rw), float(self.T.get("slot_y1", 0.805))]
        if find_tpl(img, "parrot_soldout.png", box, 0.78) >= 0.78:
            return True
        return red_ratio(img, box) >= float(self.T.get("soldout_red_ratio", 0.05))

    def _rewind(self):
        y = float(self.T.get("slot_y", 0.694))
        for _ in range(3):
            self.dev.swipe(0.22, y, 0.90, y, 300)
            self.dev.sleep(0.25)

    def _slide_next(self):
        y = float(self.T.get("slot_y", 0.694))
        self.dev.swipe(float(self.T.get("swipe_from", 0.82)), y,
                       float(self.T.get("swipe_to", 0.14)), y, 1500)
        self.dev.sleep(1.2)

    def _scan(self):
        T = self.T
        slots = T.get("slots") or []
        slot_y = float(T.get("slot_y", 0.694))
        slide_max = int(T.get("slide_max", 8))
        slide_stop = float(T.get("slide_stop", 3.0))
        out = []
        seen = {}
        seen_sig = []
        bought = set()
        sold = 0
        skip = 0
        page = 0
        prev = None
        zero_streak = 0      # 连续几屏没有新增条目（滑到底后空转）
        self._rewind()
        while page <= slide_max:
            img = self.dev.cap()
            if img is None:
                break
            sig = _row_sig(img, slot_y)
            sold_flags = [self._sold_out(img, cx) for cx in slots]
            if prev is not None and _sig_diff(sig, prev) < slide_stop:
                break
            got = 0
            out_before = len(out)
            for s, cx in enumerate(slots):
                if sold_flags[s]:
                    sold += 1
                    continue
                before = self.dev.cap()
                if not self.dev.tap(cx, slot_y, "图色:商店格子"):
                    self.log("格子 (%0.3f,%0.3f) 点击失败，跳过" % (cx, slot_y))
                    skip += 1
                    continue
                self.dev.sleep(0.55)
                im = self.dev.cap()
                if im is None:
                    skip += 1
                    continue
                bp = find_tpl_pos(im, self.TPL.get("buy", "parrot_buy.png"),
                                  self.BUY_BOX, self.THR)
                if bp["score"] < self.THR:
                    sold += 1
                    self._close_overlay()
                    continue
                # ★ 绿色按钮在货架价格条上也会命中 → 必须再确认弹窗真的打开
                #   （四周暗化遮罩 + 点击前后中心画面变化），否则截到的是货架卡片。
                pop = _popup_open(im)
                moved = _center_diff(before, im) >= 12.0
                if not pop or not moved:
                    if pop and not moved:
                        # 弹窗开着但点击前后没变化 → 上一格残留的弹窗，先关掉
                        self.log("  弹窗是上一格残留的（点击前后无变化）→ 关掉后重试")
                        self._close_at(find_tpl_pos(
                            im, "parrot_detail_x.png", self.DETAIL_X_BOX2, 0.70))
                        continue
                    self.log("  格子点开后没弹详情（无遮罩/画面没变）→ 跳过，不采集")
                    sold += 1
                    continue   # 不调 _close_overlay：它按绿色判定会误按返回退出商店
                try:
                    items = ocr.read_text(im)
                except Exception:
                    items = []
                icon = crop_icon_auto(im)
                if icon is None:
                    self.log("  裁不出干净物品图标（主体不合格）→ 跳过，不采集")
                    skip += 1
                    self._close_at(find_tpl_pos(
                        im, "parrot_detail_x.png", self.DETAIL_X_BOX2, 0.70))
                    continue
                name = item_name(items) or item_name_zoom(im)
                xp = find_tpl_pos(im, "parrot_detail_x.png", self.DETAIL_X_BOX2, 0.70)
                if not name or not name_ok(name):
                    self.log("  没识别出可信物品名 → 跳过，不写库（避免脏条目）")
                    skip += 1
                    self._close_at(xp)
                    continue

                sig_val = icon_key_stable(icon) if icon is not None else ""
                fn = icon_name_by_sig(self.key, sig_val) or \
                    ("%s_p%ds%d.png" % (self.key, page, s))
                feat = icon_sig(icon) if icon is not None else []
                nk = name_key(name)
                idx = sim_merge_idx(nk, out, seen_sig, feat, 4)
                if idx >= 0:
                    self.log("  图标相似去重：「%s」合并到已有条目" % name)
                if idx < 0 and nk in seen:
                    idx = seen[nk]
                if idx < 0:
                    seen[nk] = len(out)
                    idx = len(out)
                    out.append({
                        "name": name, "soldout": False, "page": page, "slot": s,
                        "x": float(cx), "y": slot_y, "icon": fn,
                    })
                    if feat:
                        seen_sig.append((feat, idx))
                    got += 1
                    if icon is not None:
                        os.makedirs(ICON_DIR, exist_ok=True)
                        imwrite_unicode(os.path.join(ICON_DIR, fn), icon)
                else:
                    it = out[idx]
                    it["name"] = name or it["name"]
                    it["page"] = page
                    it["slot"] = s
                    it["x"] = float(cx)
                    it["y"] = slot_y
                    if fn:
                        it["icon"] = fn

                pick_key = _want_match(name, self.want)
                if pick_key:
                    out[idx]["pick"] = True
                if pick_key and pick_key not in bought:
                    res = self._buy(name)
                    if res in ("ok", "short"):
                        bought.add(pick_key)
                        if res == "ok":
                            out[idx]["bought"] = True
                else:
                    self._close_at(xp)

            new_items = len(out) - out_before
            self.log("第%d屏扫完：新货 %d 件，累计采到 %d 件" % (page + 1, got, len(out)))
            # ★ 2026-12-23：16416 第4屏 0 件、第5屏只有重复货、第6屏 0 件，仍扫满 6 屏白耗 ~20s。
            #   连续 2 屏没有新增条目就认定到底，停止翻页。
            if new_items == 0:
                zero_streak += 1
                if zero_streak >= 2:
                    self.log("连续 %d 屏没有新货 → 到底了，停止翻页" % zero_streak)
                    break
            else:
                zero_streak = 0
            prev = sig
            page += 1
            if page > slide_max:
                break
            self._slide_next()
        self.log("道具页采集 %d 件（跳过售罄/空位 %d 格）" % (len(out), sold + skip))
        return out

    # ---------- 金币交换所（全买，不采集） ----------
    # ★ 2026-12-07 用户：「金币交换所怎么不会买了」。
    #   旧版只切「道具交换所」页签，金币页（parrot_tab_coin）整段逻辑从来没移植，
    #   game.json 里的 multi_btn / select_all / buy_selected 和
    #   parrot_multi_title.png 一直是摆设。这里按手机版 沙滩交易所.js
    #   buyCoinTab() 补上：「购买多个」→ 判空 → 全部选择 → 购买所选商品。
    COIN_MULTI_BOX = [0.420, 0.110, 0.580, 0.180]
    COIN_MULTI_BTN_BOX = [0.55, 0.42, 0.80, 0.62]

    def _go_coin_tab(self):
        """切到金币交换所页签：模板 → OCR 文字 → 配置坐标三重兜底。"""
        img = self.dev.cap()
        p = find_tpl_pos(img, "parrot_tab_coin.png", self.TAB_BOX, 0.82) \
            if img is not None else {"score": 0.0}
        if p["score"] >= 0.82:
            self.log("模板命中「金币交换所」(%.2f) @(%.3f,%.3f)"
                     % (p["score"], p["cx"], p["cy"]))
            self.dev.tap(p["cx"], p["cy"], "模板:parrot_tab_coin")
        else:
            hit = None
            if img is not None:
                try:
                    for it in ocr.read_text(img):
                        t = str(it.get("text") or "").replace(" ", "")
                        if "金币交换所" not in t:
                            continue
                        if 0.20 < it["cy"] < 0.40 or it["cy"] > 0.84:
                            hit = it
                            break
                except Exception:
                    pass
            if hit is not None:
                self.log("OCR 命中「金币交换所」@(%.3f,%.3f)" % (hit["cx"], hit["cy"]))
                self.dev.tap(hit["cx"], hit["cy"], "OCR:金币交换所")
            else:
                t = self.B.get("tab_coin", [0.617, 0.941])
                self.log("「金币交换所」模板/文字未命中 → 用配置坐标")
                self.dev.tap(t[0], t[1], "图色:金币交换所页签")
        self.dev.sleep(1.6)

    def _coin_multi_open(self, img):
        """「购买多个」弹窗是否开着（模板优先，OCR 兜底）。"""
        if img is None:
            return False
        tpl = self.TPL.get("multi_title", "parrot_multi_title.png")
        if find_tpl(img, tpl, self.COIN_MULTI_BOX, self.THR) >= self.THR:
            return True
        try:
            for it in ocr.read_text(img, self.COIN_MULTI_BOX):
                if "购买多个" in str(it.get("text") or "").replace(" ", ""):
                    return True
        except Exception:
            pass
        return False

    def _close_coin_multi(self):
        """收「购买多个」弹窗，最多按 3 次返回，每次确认弹窗真的关了。"""
        for _ in range(3):
            img = self.dev.cap()
            if img is not None and not self._coin_multi_open(img):
                return True
            self.dev.back()
            self.dev.sleep(0.9)
        return False

    def _coin_empty(self, img):
        if img is None:
            return False
        try:
            for it in ocr.read_text(img):
                if "没有可购买" in str(it.get("text") or "").replace(" ", ""):
                    return True
        except Exception:
            pass
        return False

    def _buy_coin_all(self):
        """金币交换所全买。返回 bought / empty / noopen。"""
        # ① 免费刷新先用掉（不花货币，刷新后可能补出更多货）
        self._free_refresh("coin")
        # ② 点「购买多个」
        mp = self.B.get("multi_btn", [0.667, 0.518])
        img = self.dev.cap()
        at = None
        if img is not None:
            p = find_tpl_pos(img, "parrot_multi_btn.png", self.COIN_MULTI_BTN_BOX, self.THR)
            if p["score"] >= self.THR:
                at = (p["cx"], p["cy"], "模板:parrot_multi_btn")
        if at is None:
            at = (mp[0], mp[1], "图色:购买多个")
        self.log("金币页 点「购买多个」@(%.3f,%.3f)" % (at[0], at[1]))
        self.dev.tap(at[0], at[1], at[2])
        self.dev.sleep(1.4)
        img = self.dev.cap()
        if not self._coin_multi_open(img):
            self.dev.save_fail_shot("parrot_coin_multi_missing", img)
            return "noopen"
        # ③ 弹窗里没货就收掉
        if self._coin_empty(img):
            self.log("金币页「没有可购买的商品」→ 收弹窗跳过")
            self._close_coin_multi()
            return "empty"
        # ④ 全部选择 → 购买所选商品（唯一花金币的地方）
        sa = self.B.get("select_all", [0.184, 0.86])
        bs = self.B.get("buy_selected", [0.76, 0.86])
        self.log("金币页 全部选择 → 购买所选商品")
        self.dev.tap(sa[0], sa[1], "图色:金币页全部选择")
        self.dev.sleep(1.0)
        self.dev.tap(bs[0], bs[1], "图色:购买所选商品")
        self.dev.sleep(2.2)
        # ⑤ 收弹窗与结算层
        for _ in range(6):
            img = self.dev.cap()
            if img is None:
                self.dev.sleep(0.8)
                continue
            if self._coin_multi_open(img):
                self.dev.back()
                self.dev.sleep(0.9)
                continue
            if nav.tap_continue(self.dev, img):
                continue
            break
        self.log("金币交换所：已全部选择并购买")
        return "bought"

    def _buy_coin_tab(self):
        """切到金币页并全买；没切过去重试一次，两次失败保存现场截图。"""
        # ★ 2026-12-07 用户要求：金币交换所买不买由玩家勾选决定（默认买）
        if not settings.get("coin_buy", True):
            self.log("金币购买已关闭（物品库勾选项）→ 不切金币页，不花金币")
            return False
        cd = CD.Cooldown(self.dev.serial)
        if not cd.ready("parrot_refresh_coin"):
            self.log("金币页未到补货时间（%s后）→ 跳过" % CD.fmt(cd.left_ms("parrot_refresh_coin")))
            return False
        self._close_overlay()
        for attempt in range(2):
            self.log("道具页处理完，切到金币页（第 %d/2 次）" % (attempt + 1))
            self._go_coin_tab()
            r = self._buy_coin_all()
            if r != "noopen":
                return r == "bought"
            self.log("金币页「购买多个」弹窗没出现 → 可能没切过去，重试切页")
            self.dev.save_fail_shot("parrot_coin_tab", self.dev.cap())
            self.dev.sleep(0.9)
        self.log("两次都没切到金币页 → 跳过金币交换所")
        return False

    def run(self):
        if not self._open():
            return False
        try:
            self._go_item_tab()
            self._free_refresh("item")
            items = self._scan()
            merged = merge_shop(self.key, self.label, items)
            self.log("海滩交易所采集完成：本次 %d 件，清单共 %d 件"
                     % (len(items), len(merged)))
            # ★ 2026-12-07：道具页采完接着走金币交换所（全买，不采集）
            try:
                self._buy_coin_tab()
            except Exception as e:
                self.log("金币交换所异常：%s" % e)
        finally:
            self._close_shop()
        return True


# ---------------------------------------------------------------- 璀璨贝艺廊

def beads_price_button(img, cx, cy, min_px=250):
    """格子下方还有没有绿色价格/购买按钮（有 = 有货可买）。
    ★ 2026-12-23 用户（MuMu-20261223-005458-107）：「未售尽的下面有购买键，
      已达上限的没购买键」——两张实机截图 14 格实测：有货格 (cx,cy) 处
      强绿像素 759~2995 个，上限/售罄格 0 个，区分度最干净。
    """
    try:
        return green_pixels(img, cx, cy, 0.025, 0.020) >= min_px
    except Exception:
        return False


def beads_soldout(img, cx, cy, half=0.095, top=0.21, bottom=0.05, btn_xy=None):
    """贝艺廊这一格是不是「买不了」（售罄 / 已达持有上限）。
    返回 (是否买不了, 原因文本)。
    ① 价格按钮没了（用户 2026-12-23 口径）→ 直接判定，最稳。
    ② 按钮还在但挂着红色斜条（旧口径兜底）→ 看图标左右两侧竖条的亮红占比：
       ★ 2026-12-22 用户截图（MuMu-20261222-223215-798）：左侧大格「高级灵魂石」
       图标本身是亮红色，旧逻辑拿整个格子框算 red_ratio（0.060 / 手机框 0.034）
       直接超阈值 → 明明有货当成售罄跳过，不点也不采集。
       售罄斜条横跨整个格子，物品图标只占中间一窄条 → 只看两侧（实测这张图
       13 格两侧全 0、售罄格≈整框占比 0.07+）；整框红占比极高（≥0.18，大格
       缎带实测 0.27）仍直接判售罄。
    """
    if btn_xy is None:
        btn_xy = (cx, cy)
    if not beads_price_button(img, btn_xy[0], btn_xy[1]):
        return True, "无购买键"
    full = red_ratio(img, [cx - half, cy - top, cx + half, cy + bottom])
    if full >= 0.18:
        return True, "红 %.3f" % full
    inner = 0.058
    l = red_ratio(img, [cx - half, cy - top, cx - inner, cy + bottom])
    r = red_ratio(img, [cx + inner, cy - top, cx + half, cy + bottom])
    side = max(l, r)
    if side >= 0.04:
        return True, "红 %.3f" % side
    return False, "红 %.3f" % side


class BeadsCollector:
    key = "beads"
    label = "璀璨贝艺廊"
    TITLE_BOX = [0.0, 0.0, 0.22, 0.12]
    DETAIL_X_BOX = [0.62, 0.13, 0.82, 0.33]

    def __init__(self, dev):
        self.dev = dev
        self.log = dev.log
        self.T = gamecfg.screen("beads_shop")
        self.B = self.T.get("buttons", {})
        self.want = _load_want(self.key)
        # 第 1 屏左侧大格（高级灵魂石）弹窗跟普通格子不同：无「最多」、
        # 购买按钮位置也不同，单独一套坐标（可在 game.json beads_shop 顶层覆盖）。
        self.BIG_CENTER = self.T.get("big_center", [0.186, 0.55])
        self.BIG_BUY = self.T.get("big_buy", [0.50, 0.71])

    # ---------- 进出店 ----------
    def _on_beads(self, img):
        if img is None:
            return False
        if find_tpl(img, "beads_title.png", self.TITLE_BOX, 0.80) >= 0.80:
            return True
        try:
            for it in ocr.read_text(img, [0, 0, 0.5, 0.2]):
                t = str(it.get("text") or "")
                if "璀璨贝艺廊" in t or "艺廊" in t:
                    return True
        except Exception:
            pass
        return False

    def _open(self):
        p = self.B.get("trade_entry", [0.047, 0.683])
        self.log("贸易中心 → 璀璨贝艺廊 @(%.3f,%.3f)" % (p[0], p[1]))
        self.dev.tap(p[0], p[1], "图色:璀璨贝艺廊入口")
        self.dev.sleep(2.6)
        img = self.dev.cap()
        if not self._on_beads(img):
            self.log("没进到璀璨贝艺廊")
            self.dev.save_fail_shot("beads_enter_fail", img)
            return False
        return True

    def _close_shop(self):
        self._close_detail()
        c = self.B.get("close", [0.978, 0.047])
        self.dev.tap(c[0], c[1], "图色:关闭璀璨贝艺廊")
        self.dev.sleep(1.2)

    # ---------- 详情弹窗 ----------
    def _buy_green(self, img, pos=None):
        if img is None:
            return 0.0
        b = pos or self.B.get("buy", [0.534, 0.774])
        return greenness(img, b[0], b[1], 0.060, 0.030)

    def _wait_detail(self, max_ms=1600, pos=None, before=None):
        t0 = time.time()
        while (time.time() - t0) * 1000.0 < max_ms:
            self.dev.sleep(0.25)
            im = self.dev.cap()
            if im is None:
                continue
            if self._buy_green(im, pos) >= 20:
                return im
            # ★ 2026-12-16：第一屏下中格那件商品的详情弹窗里绿色购买按钮不在
            #   标准位置（绿度 <20），旧逻辑只认绿按钮 → 误判「点不开」，
            #   每小时白刷一张 beads_cell_missing。弹窗确实打开（遮罩+画面变化）
            #   也按已打开处理，后续 _buy 认不出绿按钮会“只采不买”。
            if pos is None and before is not None and _popup_open(im) \
                    and _center_diff(before, im) >= 12.0:
                return im
        return None

    def _dismiss_tip(self):
        """关掉「物品提示层」：模板在贝艺廊会误命中货架按钮（实测 0.755 的假 X），
        分低时一律点配置里的 tap_outside，不能点那个假 X。"""
        out = self.B.get("tap_outside", [0.05, 0.30])
        self.dev.tap(out[0], out[1], "图色:关物品提示")
        self.dev.sleep(0.25)

    def _close_detail(self):
        """关详情弹窗，并确认真的关掉（不关会让后续格子全点在弹窗上）。"""
        for _ in range(2):
            im = self.dev.cap()
            if im is None:
                return
            if self._buy_green(im) < 20 and _popup_open(im) is False:
                return              # 已经没有购买按钮/遮罩 = 弹窗关掉了
            xp = find_tpl_pos(im, "parrot_detail_x.png", self.DETAIL_X_BOX, 0.70)
            if xp["score"] >= 0.85:
                self.dev.tap(xp["cx"], xp["cy"], "模板:parrot_detail_x")
            else:
                self._dismiss_tip()
            self.dev.sleep(0.35)

    def _close_at(self, xp):
        if xp and xp.get("score", 0) >= 0.85:
            self.dev.tap(xp["cx"], xp["cy"], "模板:parrot_detail_x")
            self.dev.sleep(0.22)
            return
        self._dismiss_tip()

    def _tap_max(self):
        im = self.dev.cap()
        if im is None:
            return False
        try:
            for it in ocr.read_text(im):
                t = str(it.get("text") or "").replace(" ", "")
                if t in ("最多", "最大"):
                    self.log("  点「最多」拉满数量 @(%.3f,%.3f)" % (it["cx"], it["cy"]))
                    self.dev.tap(it["cx"], it["cy"], "OCR:最多")
                    return True
        except Exception:
            pass
        return False

    def _buy(self, name, big=False):
        if not FEAT.on("trade", "buy"):
            self.log("  自动采购未勾选 → 不买「%s」" % name)
            return "tapfail"
        if big:
            self.log("  勾选命中「%s」→ 购买（高级灵魂石大格）" % name)
            img = self.dev.cap()
            if img is None:
                return "tapfail"
            if self._buy_green(img, self.BIG_BUY) < 20:
                self.log("  没认出绿色「购买」按钮 → 这件不买（不花货币）")
                return "tapfail"
            bx, by = self.BIG_BUY
            ok = self.dev.tap(bx, by, "图色:高级灵魂石购买")
            self.dev.sleep(0.8)
            chk = self.dev.cap()
            if chk is not None and shortage_open(chk):
                self.log("  「%s」以下道具不足 → 关闭弹窗，不花钻石" % name)
                close_shortage(self.dev, chk)
                return "short"
            return "ok" if ok else "tapfail"
        self.log("  勾选命中「%s」→ 拉满购买" % name)
        self._tap_max()
        self.dev.sleep(0.6)
        # ★ 贝艺廊购买按钮用绿色判定（与 APK 一致），落点来自配置 buy 坐标；
        #   不能用 parrot_buy.png（那是鹦鹉商店的按钮），认不出绿色就不买。
        img = self.dev.cap()
        if img is None:
            return "tapfail"
        if self._buy_green(img) < 20:
            self.log("  没认出绿色「购买」按钮 → 这件不买（不花货币）")
            return "tapfail"
        bx, by = self.B.get("buy", [0.534, 0.774])
        ok = self.dev.tap(bx, by, "图色:贝艺廊购买")
        self.dev.sleep(0.8)
        chk = self.dev.cap()
        if chk is not None and shortage_open(chk):
            self.log("  「%s」以下道具不足 → 关闭弹窗，不花钻石" % name)
            close_shortage(self.dev, chk)
            return "short"
        return "ok" if ok else "tapfail"

    # ---------- 滑动 / 扫描 ----------
    def _rewind(self):
        y = float(self.T.get("swipe_y", 0.6))
        for _ in range(3):
            self.dev.swipe(0.22, y, 0.88, y, 300)
            self.dev.sleep(0.25)

    def _slide_next(self):
        y = float(self.T.get("swipe_y", 0.6))
        self.dev.swipe(float(self.T.get("swipe_from", 0.8)), y,
                       float(self.T.get("swipe_to", 0.32)), y, 500)
        self.dev.sleep(0.45)

    def _wait_stable(self, prev=None):
        last = prev
        calm = 0
        for _ in range(10):
            im = self.dev.cap()
            if im is None:
                return False
            sg = _grid_sig(im)
            if last is not None and _sig_diff(sg, last) < 1.5:
                calm += 1
                if calm >= 2:
                    return True
            else:
                calm = 0
            last = sg
            self.dev.sleep(0.30)
        self.log("画面一直没停稳，按当前帧继续")
        return False

    def _probe(self, cx, cy):
        """点开一格：先等详情；没开再补点一次。返回 {name, icon, xp} 或 None。"""
        opened = False
        before = self.dev.cap()
        if self.dev.tap(cx, cy, "图色:贝艺廊格子"):
            opened = self._wait_detail(1600, before=before) is not None
        if not opened:
            nf = self.dev.cap()
            if nf is not None:
                sold, why = beads_soldout(nf, cx, cy)
                if sold:
                    self.log("  格子 (%.3f,%.3f) 售罄/已达上限（%s）→ 不再补点"
                             % (cx, cy, why))
                    return None
                if not self.dev.tap(cx, cy, "图色:贝艺廊格子"):
                    return None
                # 第二次多等 1 秒：网络慢时详情弹窗会晚到，别急着判「点不开」
                opened = self._wait_detail(2600, before=before) is not None
        if not opened:
            gi = self.dev.cap()
            if gi is not None:
                sold, why = beads_soldout(gi, cx, cy)
                if sold:
                    self.log("  格子 (%.3f,%.3f) 售罄/已达上限（%s）→ 跳过"
                             % (cx, cy, why))
                else:
                    self.dev.save_fail_shot("beads_cell_missing", gi)
                    self.log("  格子 (%.3f,%.3f) 点不开，跳过" % (cx, cy))
                # ★ 2026-12-08：失败时提示层不关，后面每一格都点在提示层上，
                # 一次跑出 27 张 beads_cell_missing。必须当场关掉再继续。
                self._dismiss_tip()
            return None
        self.dev.sleep(0.30)   # 等弹窗动画收尾再截图裁图标
        im = self.dev.cap()
        if im is None:
            return None
        # ★ 绿色像素在货架价格条上也会命中 → 必须确认弹窗真的打开，否则截到的是货架
        pop = _popup_open(im)
        moved = _center_diff(before, im) >= 12.0
        if not pop or not moved:
            if pop and not moved:
                # 弹窗开着但点击前后画面没变 → 这是上一格残留的弹窗（上一轮没关掉），
                # 后面的点击全落在弹窗上，会一路「没弹详情」把整屏格子判死。
                # 先关掉，本格下轮再试。
                self.log("  弹窗是上一格残留的（点击前后无变化）→ 关掉后重试")
                xp = find_tpl_pos(im, "parrot_detail_x.png", self.DETAIL_X_BOX, 0.70)
                self._close_at(xp)
                return None
            self.log("  格子点开后没弹详情（无遮罩/画面没变）→ 跳过，不采集")
            self.dev.save_fail_shot("beads_no_popup", im)
            return None
        try:
            items = ocr.read_text(im)
        except Exception:
            items = []
        xp = find_tpl_pos(im, "parrot_detail_x.png", self.DETAIL_X_BOX, 0.70)
        icon = crop_icon_auto(im)
        if icon is None:
            self.log("  裁不出干净物品图标（主体不合格）→ 跳过，不采集")
            self.dev.save_fail_shot("beads_icon_bad", im)
            self._close_at(xp)      # ★ 不关弹窗会让下一格点在弹窗上
            return None
        name = item_name(items) or item_name_zoom(im)
        if not name or not name_ok(name):
            self.log("  没识别出可信物品名 → 跳过，不写库（避免脏条目）")
            self._close_at(xp)      # ★ 同上
            return None
        return {"name": name, "icon": icon, "xp": xp}

    def _probe_big(self):
        """点开第 1 屏左侧大格（高级灵魂石）：弹窗无「最多」、购买按钮位置不同。
        返回 {name, xp} 或 None。"""
        px, py = self.BIG_CENTER
        bx, by = tuple(self.T.get("big") or (0.186, 0.844))
        opened = False
        before = self.dev.cap()
        # ★ 2026-12-16：大格售罄时会盖着红色「售罄！」缎带（实测红占比 0.27），
        #   旧逻辑不认缎带、连点两次点不开还存 beads_big_missing，每次补货后白刷一张失败图。
        if before is not None:
            sold, why = beads_soldout(before, px, py, btn_xy=(bx, by))
            if sold:
                self.log("  高级灵魂石大格售罄/已达上限（%s）→ 不点，跳过" % why)
                return None
        if self.dev.tap(px, py, "图色:高级灵魂石大格"):
            opened = self._wait_detail(1600, self.BIG_BUY) is not None
        if not opened:
            if not self.dev.tap(px, py, "图色:高级灵魂石大格"):
                return None
            opened = self._wait_detail(2600, self.BIG_BUY) is not None
        if not opened:
            gi = self.dev.cap()
            if gi is not None:
                sold, why = beads_soldout(gi, px, py, btn_xy=(bx, by))
                if sold:
                    self.log("  高级灵魂石大格售罄/已达上限（%s）→ 跳过" % why)
                else:
                    self.dev.save_fail_shot("beads_big_missing", gi)
            self.log("  高级灵魂石大格点不开，跳过")
            self._dismiss_tip()   # 提示层不关会连带后面 6 格全废
            return None
        im = self.dev.cap()
        if im is None:
            return None
        # ★ 同普通格：绿色按钮在货架上也命中，必须确认弹窗真的打开
        if not _popup_open(im) or _center_diff(before, im) < 12.0:
            self.log("  大格点开后没弹详情（无遮罩/画面没变）→ 跳过，不买不采")
            return None
        try:
            items = ocr.read_text(im)
        except Exception:
            items = []
        # ★ 用户要求：左侧大格固定是「高级灵魂石」，只买这一种灵魂石。
        #   名字识别不到也按高级灵魂石处理；_buy 内部有绿色按钮判定，认不出就不买。
        name = item_name(items) or item_name_zoom(im) or "高级灵魂石"
        xp = find_tpl_pos(im, "parrot_detail_x.png", self.DETAIL_X_BOX, 0.70)
        self.log("  高级灵魂石大格：%s" % name)
        res = self._buy(name, big=True)
        if res == "ok":
            self.log("  高级灵魂石已购买")
        self._close_detail()
        return {"name": name, "xp": xp}

    def _scan(self):
        T = self.T
        cells = [tuple(c) for c in (T.get("cells") or [])]
        big = tuple(T.get("big") or (0.186, 0.844))
        slide_max = int(T.get("slide_max", 6))
        slide_stop = float(T.get("slide_stop", 3.0))
        out = []
        seen = {}
        seen_sig = []
        dead = set()
        bought = set()
        page = 0
        prev = None
        zero_streak = 0      # 连续几屏没有新增条目（滑到底后空转）
        self._rewind()
        self._wait_stable()
        while page <= slide_max:
            img = self.dev.cap()
            if img is None:
                break
            if not self._on_beads(img):
                self.log("已离开璀璨贝艺廊 → 停止采集（不在别的界面乱点）")
                break
            sig = _grid_sig(img)
            if prev is not None and _sig_diff(sig, prev) < slide_stop:
                break
            page_cells = ([big] + cells) if page == 0 else cells
            goods = 0
            fresh_n = 0
            for i, (cx, cy) in enumerate(page_cells):
                # 第 1 屏左侧大格（高级灵魂石）是另一套弹窗/价格，单独处理
                if page == 0 and i == 0:
                    self._probe_big()
                    continue
                key = (page, i)
                if key in dead:
                    continue
                sold, why = beads_soldout(img, cx, cy)
                if sold:
                    self.log("  格子 (%.3f,%.3f) 售罄/已达上限（%s）→ 不点，跳过"
                             % (cx, cy, why))
                    dead.add(key)
                    continue
                got = self._probe(cx, cy)
                if not got:
                    dead.add(key)
                    self._close_detail()   # ★ 兜底关弹窗，防下一格点在弹窗上
                    continue
                goods += 1
                name = got["name"]
                if not name:
                    self._close_at(got["xp"])
                    continue
                icon = got["icon"]
                sig_val = icon_key_stable(icon) if icon is not None else ""
                fn = icon_name_by_sig(self.key, sig_val) or \
                    ("%s_p%ds%d.png" % (self.key, page, i))
                feat = icon_sig(icon) if icon is not None else []
                nk = name_key(name)
                idx = sim_merge_idx(nk, out, seen_sig, feat, 6)
                if idx >= 0:
                    self.log("  图标相似去重：「%s」合并到已有条目" % name)
                if idx < 0 and nk in seen:
                    idx = seen[nk]
                if idx < 0:
                    seen[nk] = len(out)
                    idx = len(out)
                    out.append({
                        "name": name, "soldout": False, "page": page, "slot": i,
                        "x": float(cx), "y": float(cy), "icon": fn,
                    })
                    if feat:
                        seen_sig.append((feat, idx))
                    fresh_n += 1
                    if icon is not None:
                        os.makedirs(ICON_DIR, exist_ok=True)
                        imwrite_unicode(os.path.join(ICON_DIR, fn), icon)
                else:
                    it = out[idx]
                    it["page"] = page
                    it["slot"] = i
                    it["x"] = float(cx)
                    it["y"] = float(cy)
                    if fn:
                        it["icon"] = fn

                pick_key = _want_match(name, self.want)
                # ★ 用户要求：灵魂石类只买左侧大格的高级灵魂石，
                #   普通格子里的灵魂石/灵魂碎片只采集入库，不购买。
                if pick_key and ("灵魂石" in name or "灵魂碎片" in name):
                    self.log("  灵魂石类只买高级灵魂石，「%s」仅采集不买" % name)
                    pick_key = None
                if pick_key:
                    out[idx]["pick"] = True
                if pick_key and pick_key not in bought:
                    res = self._buy(name)
                    if res in ("ok", "short"):
                        bought.add(pick_key)
                        if res == "ok":
                            out[idx]["bought"] = True
                    self._close_detail()
                else:
                    self._close_at(got["xp"])

            self.log("第%d屏扫完：新货 %d 件，累计采到 %d 件" % (page + 1, fresh_n, len(out)))
            if goods == 0:
                self.log("第%d屏是空的，到底了" % (page + 1))
                break
            # ★ 2026-12-23：连续 2 屏没有新增条目 → 判定到底，停止翻页（少扫空屏）
            if fresh_n == 0:
                zero_streak += 1
                if zero_streak >= 2:
                    self.log("连续 %d 屏没有新货 → 到底了，停止翻页" % zero_streak)
                    break
            else:
                zero_streak = 0
            prev = sig
            page += 1
            if page > slide_max:
                break
            self._slide_next()
            self._wait_stable()
        self.log("贝艺廊采集 %d 件" % len(out))
        return out

    def run(self):
        if not self._open():
            return False
        try:
            items = self._scan()
            merged = merge_shop(self.key, self.label, items)
            self.log("璀璨贝艺廊采集完成：本次 %d 件，清单共 %d 件"
                     % (len(items), len(merged)))
        finally:
            self._close_shop()
        return True


# ---------------------------------------------------------------- 对外入口

def collect_shops(dev):
    """贸易中心里自动跑两个商店的采集（采集免费；勾选物品才购买）。"""
    log = dev.log
    if FEAT.on("trade", "parrot"):
        log("=== 自动采集：海滩交易所（大嘴鹦鹉） ===")
        try:
            ok_any = ParrotCollector(dev).run() or ok_any
        except Exception as e:
            log("海滩交易所采集异常：%s" % e)
    else:
        log("海滩交易所采集未勾选 → 跳过")
    if FEAT.on("trade", "beads"):
        log("=== 自动采集：璀璨贝艺廊 ===")
        try:
            ok_any = BeadsCollector(dev).run() or ok_any
        except Exception as e:
            log("璀璨贝艺廊采集异常：%s" % e)
    else:
        log("璀璨贝艺廊采集未勾选 → 跳过")
    return ok_any
