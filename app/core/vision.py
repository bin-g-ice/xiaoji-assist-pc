# -*- coding: utf-8 -*-
"""OpenCV 识别库 —— 对齐 APK 版 lib/识别.js 的核心语义。

模板缩放规则：scale = min(w, h) / 1080（模板按 1080 设计），搜索区 box 为
归一化 [x0, y0, x1, y1]，区域小于模板时自动扩 8px（与 JS 版 findTpl 一致）。
"""
import hashlib
import os
import time

import cv2
import numpy as np

try:
    from .paths import RES_DIR
except ImportError:  # pragma: no cover
    RES_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))), "res")

_tpl_cache = {}
_tpl_scaled = {}

# ★ 2026-12-24 后台挂机降 CPU：画面内容签名 + 模板匹配结果缓存。
#   挂机等待时（匹配中 / 游戏内 / 等结算）循环每 1~2 秒截一帧，画面几乎不变，
#   但旧逻辑每次都重跑 cv2.matchTemplate（全屏 150~225ms/次）。
#   同内容（64×36 降采样 blake2s 签名相同）+ 同模板 + 同搜索框 → 直接复用上次结果；
#   画面一变（点击后 invalidate 重截）签名立刻不同 → 必定重算，不影响功能。
_MATCH_CACHE = {}
MATCH_CACHE_SEC = 2.0
_MATCH_CACHE_MAX = 512


def frame_sig(img):
    """画面内容签名（64×36 缩略图 blake2s 8 字节）；失败返回 None（调用方退化为不缓存）。

    不做按对象缓存：截图数组可能被原地改写（画框/旋转），每次重算约 0.5ms 最稳。
    """
    try:
        thumb = cv2.resize(img, (64, 36), interpolation=cv2.INTER_AREA)
        return hashlib.blake2s(np.ascontiguousarray(thumb).tobytes(),
                               digest_size=8).digest()
    except Exception:
        return None


def res_path(name):
    return os.path.join(RES_DIR, name)


def imread_unicode(path):
    """cv2.imread 不支持中文路径（Windows），统一用 imdecode。"""
    try:
        if not os.path.exists(path):
            return None
        data = np.fromfile(path, dtype=np.uint8)
        return cv2.imdecode(data, cv2.IMREAD_COLOR)
    except Exception:
        return None


def imwrite_unicode(path, img):
    try:
        ext = os.path.splitext(path)[1] or ".png"
        ok, buf = cv2.imencode(ext, img)
        if ok:
            buf.tofile(path)
        return bool(ok)
    except Exception:
        return False


def load_tpl(name):
    if name not in _tpl_cache:
        _tpl_cache[name] = imread_unicode(res_path(name))
    return _tpl_cache[name]


def scaled_tpl(name, scale):
    key = "%s@%.3f" % (name, scale)
    if key not in _tpl_scaled:
        t0 = load_tpl(name)
        if t0 is None:
            _tpl_scaled[key] = None
        elif abs(scale - 1.0) <= 0.01:
            _tpl_scaled[key] = t0
        else:
            w = max(1, int(round(t0.shape[1] * scale)))
            h = max(1, int(round(t0.shape[0] * scale)))
            _tpl_scaled[key] = cv2.resize(t0, (w, h), interpolation=cv2.INTER_AREA)
    return _tpl_scaled[key]


def _search_region(img, box, tpl):
    """box 归一化 → 像素区域；小于模板则扩 8px；返回 (x0, y0, rw, rh) 或 None。"""
    h, w = img.shape[:2]
    th, tw = tpl.shape[:2]
    x0 = int(round(box[0] * w))
    y0 = int(round(box[1] * h))
    rw = int(round((box[2] - box[0]) * w))
    rh = int(round((box[3] - box[1]) * h))
    if rw < tw + 8:
        x0 = max(0, x0 - 8)
        rw = tw + 16
    if rh < th + 8:
        y0 = max(0, y0 - 8)
        rh = th + 16
    if x0 + rw > w:
        rw = w - x0
    if y0 + rh > h:
        rh = h - y0
    if rw <= 0 or rh <= 0 or rw < tw or rh < th:
        return None
    return x0, y0, rw, rh


def match_region(img, name, box, scale=None):
    """返回 (roi, tpl, x0, y0) 或 None。"""
    if scale is None:
        scale = min(img.shape[1], img.shape[0]) / 1080.0
    tpl = scaled_tpl(name, scale)
    if tpl is None:
        return None
    reg = _search_region(img, box, tpl)
    if reg is None:
        return None
    x0, y0, rw, rh = reg
    roi = img[y0:y0 + rh, x0:x0 + rw]
    return roi, tpl, x0, y0


# ★ 2026-12-24 多模板适配（720p 原生模板）：
#   老模板（res/*.png，按 1080 设计）原样保留、不删除；另外允许在 res/720/ 放同名
#   720p 原生截图裁出来的模板。识别时按候选列表依次匹配、取最高分：
#     1) 画面接近 720p 且存在 res/720/<模板名> → 先用原生 720 模板（scale = 短边/720）；
#     2) 若命中已足够高（>= MATCH_ALT_SKIP）或没有 720 模板 → 跳过老模板省 CPU；
#     3) 否则回退老模板（scale = 短边/1080），两者取较高分。
#   这样旧模板继续服务 1080p/其他分辨率，720p 用清晰的原生模板，互不覆盖。
TPL_ALT_DIR = "720"
TPL_ALT_BASE = 720.0
MATCH_ALT_SKIP = 0.90


def alt_tpl_name(name):
    """存在 res/720/<name> 时返回 "720/<name>"，否则 None。"""
    if not name or name.startswith(TPL_ALT_DIR + "/"):
        return None
    alt = TPL_ALT_DIR + "/" + name
    try:
        return alt if os.path.isfile(res_path(alt)) else None
    except Exception:
        return None


def _match_one(img, name, scale, box):
    """单模板匹配：返回 (score, cx, cy) 或 None。"""
    got = match_region(img, name, box, scale)
    if got is None:
        return None
    roi, tpl, x0, y0 = got
    res = cv2.matchTemplate(roi, tpl, cv2.TM_CCOEFF_NORMED)
    if res.size == 0:
        return None
    _, mx, _, ml = cv2.minMaxLoc(res)
    h, w = img.shape[:2]
    th, tw = tpl.shape[:2]
    return (float(mx),
            (x0 + ml[0] + tw / 2.0) / w,
            (y0 + ml[1] + th / 2.0) / h)


def match_candidates(img, name):
    """当前画面下的 (模板名, 缩放) 候选列表（720 原生优先，老模板兜底）。"""
    mn = min(img.shape[1], img.shape[0])
    cands = []
    if abs(mn - TPL_ALT_BASE) <= 40:
        alt = alt_tpl_name(name)
        if alt:
            cands.append((alt, mn / TPL_ALT_BASE))
    cands.append((name, mn / 1080.0))
    return cands


def _best_match(img, name, box):
    """模板最高分 + 位置（整图归一化）：返回 (score, cx, cy)，没匹配到 (0.0, 0.0, 0.0)。

    多模板：720p 画面优先匹配 res/720 原生模板，不够高再回退老模板取较高分。
    按「画面内容签名 + 模板名 + 搜索框」缓存 2 秒：画面没变就复用，画面一变立即重算。
    """
    key = None
    try:
        sig = frame_sig(img)
        if sig is not None:
            key = (img.shape, sig, name, tuple(box))
            hit = _MATCH_CACHE.get(key)
            if hit is not None:
                if hit[0] > time.time():
                    return hit[1]
                _MATCH_CACHE.pop(key, None)
    except Exception:
        key = None
    out = (0.0, 0.0, 0.0)
    try:
        cands = match_candidates(img, name)
    except Exception:
        cands = [(name, min(img.shape[1], img.shape[0]) / 1080.0)]
    for idx, (nm, sc) in enumerate(cands):
        try:
            r = _match_one(img, nm, sc, box)
        except Exception:
            r = None
        if r is not None and r[0] > out[0]:
            out = r
        # 原生 720 模板已经足够可信 → 不用再跑老模板（省 CPU）
        if idx == 0 and len(cands) > 1 and out[0] >= MATCH_ALT_SKIP:
            break
    if key is not None:
        try:
            if len(_MATCH_CACHE) >= _MATCH_CACHE_MAX:
                _MATCH_CACHE.clear()
            _MATCH_CACHE[key] = (time.time() + MATCH_CACHE_SEC, out)
        except Exception:
            pass
    return out


def clear_match_cache():
    _MATCH_CACHE.clear()


def find_tpl(img, name, box, thr=0.85):
    """返回最高相似度（0~1），没找到 0。"""
    best, _, _ = _best_match(img, name, box)
    return best if best >= (thr or 0.85) else 0.0


def find_tpl_pos(img, name, box, thr=0.85):
    """返回 {score, cx, cy}，cx/cy 为整图归一化坐标；未命中 score=0。"""
    mx, cx, cy = _best_match(img, name, box)
    if mx < (thr or 0.85):
        return {"score": 0.0, "cx": 0.0, "cy": 0.0}
    return {"score": float(mx), "cx": cx, "cy": cy}


def find_tpl_all(img, name, box, thr=0.80, maxn=8):
    """多实例匹配：NMS（模板 60% 内视为同一目标），按 cx 升序；720p 优先原生模板。"""
    for nm, sc in match_candidates(img, name):
        got = match_region(img, nm, box, sc)
        if got is None:
            continue
        out = _find_tpl_all_roi(img, got, thr, maxn)
        if out:
            return out
    return []


def _find_tpl_all_roi(img, got, thr=0.80, maxn=8):
    roi, tpl, x0, y0 = got
    th, tw = tpl.shape[:2]
    res = cv2.matchTemplate(roi, tpl, cv2.TM_CCOEFF_NORMED)
    if res.size == 0:
        return []
    ys, xs = np.where(res >= (thr or 0.80))
    if len(xs) == 0:
        return []
    scores = res[ys, xs]
    order = np.argsort(-scores)[: max(1, maxn) * 6]
    h, w = img.shape[:2]
    raw = []
    for i in order:
        raw.append((float(scores[i]), (x0 + xs[i] + tw / 2.0) / w,
                    (y0 + ys[i] + th / 2.0) / h))
    keep = []
    min_dx = tw * 0.6 / w
    min_dy = th * 0.6 / h
    for score, cx, cy in raw:
        if all(abs(cx - k["cx"]) >= min_dx or abs(cy - k["cy"]) >= min_dy for k in keep):
            keep.append({"score": score, "cx": cx, "cy": cy})
        if len(keep) >= (maxn or 8):
            break
    keep.sort(key=lambda d: d["cx"])
    return keep


def _sub(img, nx, ny, rw, rh):
    h, w = img.shape[:2]
    x0 = max(0, int(np.floor((nx - rw) * w)))
    x1 = min(w, int(np.ceil((nx + rw) * w)))
    y0 = max(0, int(np.floor((ny - rh) * h)))
    y1 = min(h, int(np.ceil((ny + rh) * h)))
    return img[y0:y1, x0:x1]


def greenness(img, nx, ny, rw=0.045, rh=0.018):
    """区域内 g - max(r,b) 的平均值（2 像素步长），对齐 JS 版。"""
    roi = _sub(img, nx, ny, rw, rh)[::2, ::2]
    if roi.size == 0:
        return 0.0
    b = roi[:, :, 0].astype(np.int32)
    g = roi[:, :, 1].astype(np.int32)
    r = roi[:, :, 2].astype(np.int32)
    return float(np.mean(g - np.maximum(r, b)))


def green_pixels(img, nx, ny, rw=0.020, rh=0.016):
    roi = _sub(img, nx, ny, rw, rh)
    if roi.size == 0:
        return 0
    b = roi[:, :, 0].astype(np.int32)
    g = roi[:, :, 1].astype(np.int32)
    r = roi[:, :, 2].astype(np.int32)
    return int(np.count_nonzero((g > r + 40) & (g > b + 40) & (g > 120)))


def bright_text(img, box, min_ratio=0.008):
    """区域高亮近白文字重心（r,g,b>195 且通道差<48），返回 {score,cx,cy}。"""
    h, w = img.shape[:2]
    x0 = max(0, int(round(box[0] * w)))
    x1 = min(w - 1, int(round(box[2] * w)))
    y0 = max(0, int(round(box[1] * h)))
    y1 = min(h - 1, int(round(box[3] * h)))
    roi = img[y0:y1 + 1:2, x0:x1 + 1:2]
    if roi.size == 0:
        return {"score": 0.0, "cx": 0.0, "cy": 0.0}
    b = roi[:, :, 0].astype(np.int32)
    g = roi[:, :, 1].astype(np.int32)
    r = roi[:, :, 2].astype(np.int32)
    mx = np.maximum(np.maximum(r, g), b)
    mn = np.minimum(np.minimum(r, g), b)
    mask = (r > 195) & (g > 195) & (b > 195) & (mx - mn < 48)
    n = int(np.count_nonzero(mask))
    total = mask.size
    ratio = n / float(total) if total else 0.0
    if not n or ratio < (min_ratio or 0.008):
        return {"score": 0.0, "cx": 0.0, "cy": 0.0}
    ys, xs = np.nonzero(mask)
    # 还原到整图像素（采样步长 2）
    px = (xs * 2 + x0).mean()
    py = (ys * 2 + y0).mean()
    return {"score": ratio, "cx": px / w, "cy": py / h}


def box_bright(img, box):
    """区域平均亮度（RGB 均值，12 像素网格），对齐 boxBright。"""
    h, w = img.shape[:2]
    x0 = max(0, int(round(box[0] * w)))
    x1 = min(w, int(round(box[2] * w)))
    y0 = max(0, int(round(box[1] * h)))
    y1 = min(h, int(round(box[3] * h)))
    roi = img[y0:y1:12, x0:x1:12]
    if roi.size == 0:
        return 0.0
    return float(roi.astype(np.float32).mean())


def center_bright(img):
    """画面中央 0.30~0.70 × 0.30~0.65 的平均亮度（新区域提示判据）。"""
    h, w = img.shape[:2]
    roi = img[int(0.30 * h):int(0.65 * h):6, int(0.30 * w):int(0.70 * w):6]
    if roi.size == 0:
        return 0.0
    return float(roi.astype(np.float32).mean())


def overall(img):
    """整屏平均亮度（12 像素网格），判断是否有覆盖层。"""
    g = img[::12, ::12].astype(np.float32)
    if g.size == 0:
        return 0.0
    return float(g.mean())


def color_point(img, hex_color, tol=30, box=(0, 0, 1, 1)):
    """findColorPoint：区域内与目标色相近像素的质心（2 像素步长），返回 {cx,cy,n}。"""
    s = str(hex_color or "").strip().lstrip("#")
    if len(s) != 6:
        return None
    tr, tg, tb = int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    h, w = img.shape[:2]
    x0 = max(0, int(box[0] * w))
    x1 = min(w, int(np.ceil(box[2] * w)))
    y0 = max(0, int(box[1] * h))
    y1 = min(h, int(np.ceil(box[3] * h)))
    roi = img[y0:y1:2, x0:x1:2]
    if roi.size == 0:
        return None
    b = roi[:, :, 0].astype(np.int32)
    g = roi[:, :, 1].astype(np.int32)
    r = roi[:, :, 2].astype(np.int32)
    mask = (np.abs(r - tr) <= tol) & (np.abs(g - tg) <= tol) & (np.abs(b - tb) <= tol)
    n = int(np.count_nonzero(mask))
    if n < 8:
        return None
    ys, xs = np.nonzero(mask)
    cx = (x0 + xs.mean() * 2) / w
    cy = (y0 + ys.mean() * 2) / h
    return {"cx": float(cx), "cy": float(cy), "n": n}


def chroma(img, nx, ny, rw=0.030, rh=0.022):
    """小区域平均色的 通道最大-最小 差（按钮是否灰）。"""
    roi = _sub(img, nx, ny, rw, rh)[::2, ::2]
    if roi.size == 0:
        return 0.0
    bgr = roi.reshape(-1, 3).astype(np.float32).mean(axis=0)
    return float(bgr.max() - bgr.min())


def gb_sum(img, box):
    """区域 (G+B) 均值 —— 海上贸易载货量条判满（空≈89 / 满≈390）。"""
    h, w = img.shape[:2]
    x0 = max(0, int(box[0] * w))
    x1 = min(w, int(np.ceil(box[2] * w)))
    y0 = max(0, int(box[1] * h))
    y1 = min(h, int(np.ceil(box[3] * h)))
    roi = img[y0:y1:2, x0:x1:2]
    if roi.size == 0:
        return 0.0
    g = roi[:, :, 1].astype(np.float32)
    b = roi[:, :, 0].astype(np.float32)
    return float((g + b).mean())


def red_ratio(img, box):
    """区域亮红像素占比（售罄斜条 ≈0.149，正常 0~0.016，阈值 0.05）。"""
    h, w = img.shape[:2]
    x0 = max(0, int(box[0] * w))
    x1 = min(w, int(np.ceil(box[2] * w)))
    y0 = max(0, int(box[1] * h))
    y1 = min(h, int(np.ceil(box[3] * h)))
    roi = img[y0:y1:2, x0:x1:2]
    if roi.size == 0:
        return 0.0
    b = roi[:, :, 0].astype(np.int32)
    g = roi[:, :, 1].astype(np.int32)
    r = roi[:, :, 2].astype(np.int32)
    hit = np.count_nonzero((r > 180) & (g < 95) & (b < 115))
    return float(hit) / float(roi.shape[0] * roi.shape[1])


def load_full(items):
    """OCR 读载货量：True=满 / False=未满 / None=没读出。"""
    import re
    rx = re.compile(r"([\d,]+)\s*(?:\+\s*([\d,]+))?\s*/\s*([\d,]+)")
    for it in items or []:
        if it["cx"] < 0.42 or it["cx"] > 0.60 or it["cy"] < 0.47 or it["cy"] > 0.60:
            continue
        m = rx.search(it["text"].replace(" ", ""))
        if not m:
            continue
        try:
            cap = int(m.group(3).replace(",", ""))
            if not cap:
                return None
            cur = int(m.group(1).replace(",", "")) + int((m.group(2) or "0").replace(",", ""))
            return cur >= cap
        except ValueError:
            continue
    return None


def blue_button(img, box):
    """地图浮层亮蓝「»」按钮：24x16 网格计数，返回 {x,y} 或 None。"""
    h, w = img.shape[:2]
    x0, x1 = int(box[0] * w), int(np.ceil(box[2] * w))
    y0, y1 = int(box[1] * h), int(np.ceil(box[3] * h))
    cols, rows = 24, 16
    cw, ch = (x1 - x0) / cols, (y1 - y0) / rows
    counts = np.zeros((rows, cols), np.int32)
    for gy in range(rows):
        for gx in range(cols):
            hit = 0
            for sy in range(3):
                for sx in range(3):
                    px = int(x0 + (gx + (sx + 0.5) / 3) * cw)
                    py = int(y0 + (gy + (sy + 0.5) / 3) * ch)
                    if 0 <= px < w and 0 <= py < h:
                        b, g, r = img[py, px]
                        if b > 150 and int(b) - int(r) > 60 and g > 90:
                            hit += 1
            counts[gy, gx] = hit
    idx = int(np.argmax(counts))
    if counts.flat[idx] < 3:
        return None
    bx, by = idx % cols, idx // cols
    return {"x": (x0 + (bx + 0.5) * cw) / w, "y": (y0 + (by + 0.5) * ch) / h}


def yellow_button(img, box):
    """黄色圆角按钮：20x12 网格计数，返回 {x,y,score} 或 None。"""
    h, w = img.shape[:2]
    x0, x1 = int(box[0] * w), int(np.ceil(box[2] * w))
    y0, y1 = int(box[1] * h), int(np.ceil(box[3] * h))
    cols, rows = 20, 12
    cw, ch = (x1 - x0) / cols, (y1 - y0) / rows
    counts = np.zeros((rows, cols), np.int32)
    for gy in range(rows):
        for gx in range(cols):
            hit = 0
            for sy in range(3):
                for sx in range(3):
                    px = int(x0 + (gx + (sx + 0.5) / 3) * cw)
                    py = int(y0 + (gy + (sy + 0.5) / 3) * ch)
                    if 0 <= px < w and 0 <= py < h:
                        b, g, r = img[py, px]
                        if r > 175 and g > 135 and b < 115 and int(r) - int(b) > 70 and int(g) - int(b) > 40:
                            hit += 1
            counts[gy, gx] = hit
    idx = int(np.argmax(counts))
    if counts.flat[idx] < 8:
        return None
    bx, by = idx % cols, idx // cols
    return {"x": (x0 + (bx + 0.5) * cw) / w,
            "y": (y0 + (by + 0.5) * ch) / h, "score": int(counts.flat[idx])}


def red_count(img, nx, ny, rw, rh):
    """小区域红/粉红像素数（许愿树持有不足的红字）。"""
    roi = _sub(img, nx, ny, rw, rh)
    if roi.size == 0:
        return 0
    b = roi[:, :, 0].astype(np.int32)
    g = roi[:, :, 1].astype(np.int32)
    r = roi[:, :, 2].astype(np.int32)
    return int(np.count_nonzero((r > 150) & (r - g > 60) & (r - b > 50)))


def white_count(img, nx, ny, rw, rh, neutral=True):
    """小区域近白像素数（数字证据）。neutral=True 用中性白（通道差<28）。"""
    roi = _sub(img, nx, ny, rw, rh)
    if roi.size == 0:
        return 0
    b = roi[:, :, 0].astype(np.int32)
    g = roi[:, :, 1].astype(np.int32)
    r = roi[:, :, 2].astype(np.int32)
    if neutral:
        mask = (r > 185) & (g > 185) & (b > 185) & \
               (np.maximum(np.maximum(r, g), b) - np.minimum(np.minimum(r, g), b) < 28)
    else:
        mask = (r > 195) & (g > 195) & (b > 195)
    return int(np.count_nonzero(mask))


# ---------------------------------------------------------------- 商店物品图标
# 与 APK lib/识别.js 的 iconKey / iconKeyStable / iconSig / sigDist 对齐，
# 保证 PC 采集的图标文件名与手机版清单通用（parrot_item_sigico....png）。

def icon_key(img):
    """8x8 灰度指纹：与均值比较 → 64bit → 16 hex，前缀 ico#。"""
    try:
        h, w = img.shape[:2]
        if not w or not h:
            return ""
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
        n = 8
        vals = []
        for y in range(n):
            for x in range(n):
                s = 0.0
                for k in range(3):
                    px = min(w - 1, int((x + 0.30 + k * 0.20) * w / n))
                    py = min(h - 1, int((y + 0.5) * h / n))
                    s += float(gray[py, px])
                vals.append(s / 3.0)
        avg = sum(vals) / len(vals)
        out = ""
        for i in range(0, 64, 4):
            q = 0
            for j in range(4):
                q = (q << 1) | (1 if vals[i + j] > avg else 0)
            out += "0123456789abcdef"[q]
        return "ico#" + out
    except Exception:
        return ""


def icon_key_stable(img):
    """稳定指纹：只取上部 70%（数量角标不参与），与 APK iconKeyStable 一致。"""
    try:
        h = img.shape[0]
        cut = max(1, int(round(h * 0.70)))
        c = img[:cut, :]
        return icon_key(c) or icon_key(img)
    except Exception:
        return icon_key(img)


def icon_sig(img):
    """16x16 灰度特征（上部 70%，数量角标不参与），用于图标相似度比较。"""
    try:
        h, w = img.shape[:2]
        cut = max(1, int(round(h * 0.70)))
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
        out = []
        for y in range(16):
            py = min(cut - 1, int((y + 0.5) * cut / 16))
            for x in range(16):
                px = min(w - 1, int((x + 0.5) * w / 16))
                out.append(float(gray[py, px]))
        return out
    except Exception:
        return []


def sig_dist(a, b):
    """两组 iconSig 的平均绝对差（0~255；越小越像）。"""
    if not a or not b or len(a) != len(b):
        return 999.0
    return sum(abs(x - y) for x, y in zip(a, b)) / float(len(a))


def icon_wood_ratio(img):
    """图标四角是木色货架的比例（货架卡片裁图会很高，弹窗面板很低）。"""
    try:
        h, w = img.shape[:2]
        k = max(4, int(min(h, w) * 0.16))
        tot = 0
        wood = 0
        for c in (img[0:k, 0:k], img[0:k, w - k:w], img[h - k:h, 0:k], img[h - k:h, w - k:w]):
            px = c.reshape(-1, 3).astype(np.int16)
            b, g, r = px[:, 0], px[:, 1], px[:, 2]
            m = (r > g + 10) & (g > b + 5) & (r > 80) & (r < 225)
            wood += int(m.sum())
            tot += int(m.size)
        return (wood / float(tot)) if tot else 0.0
    except Exception:
        return 0.0


def crop_icon_auto(img, cy=0.245, side=0.175, out=110,
                   min_std=18.0, min_subject=40.0, min_panel=0.30):
    """裁弹窗顶部的物品立绘（固定几何 + 主体校验）。

    ★ 2026-12-07 重写（用户反馈「采集一个都没采到，全是跳过」）：
      旧版靠「区域四边中位色」估背景色再找连通域。弹窗顶沿比 y0=0.085
      更靠下时，区域上边界落在弹窗外，四边中位色被弹窗外的深色木纹污染，
      前景 mask 直接覆盖整区（实测 96%~100%），连通域合成一个 ar≈3.0 的
      巨块，被 area/ar 规则必拒 → 每个格子都「裁不出干净物品图标」。

      实测游戏 UI 里物品立绘恒在弹窗顶部中央，且「骑」在弹窗头部彩色横条
      上（上半在横条外、下半压在横条上），用颜色分割分不开（试过面板色、
      头部条色、弹窗外背景色三种排除色、亮度法、四角抠图，全部失败）。
      所以改为固定几何裁剪：中心 (0.5w, cy)，边长 side*h。
      实测 cy=0.245 / side=0.175 在「普通材料」与「传奇灵魂碎片」两种
      尺寸的弹窗上都能完整框住立绘。

      三重校验，任一不过返回 None（宁可跳过也不写脏图）：
        · 灰度标准差 ≥ min_std        —— 纯色块说明弹窗没开
        · 中心与四角色差 ≥ min_subject —— 中心没东西
        · 框底部米白面板占比 ≥ min_panel —— 弹窗下方是米白面板；
          货架卡片底部是木色/绿色货架，靠这条排除（原来用 icon_wood_ratio
          判「四角木色」，但弹窗外本身就是木质场景，实测 0.458 误杀正常弹窗）
    """
    try:
        import numpy as np
        h, w = img.shape[:2]
        s = int(round(side * h))
        if s < 24:
            return None
        cx = int(round(0.50 * w))
        cyy = int(round(cy * h))
        X0 = cx - s // 2
        Y0 = cyy - s // 2
        X1, Y1 = X0 + s, Y0 + s
        if X0 < 0 or Y0 < 0 or X1 > w or Y1 > h:
            return None
        c = img[Y0:Y1, X0:X1]
        if c.size == 0:
            return None
        # 1) 不能是纯色块
        gray = cv2.cvtColor(c, cv2.COLOR_BGR2GRAY)
        if float(gray.std()) < min_std:
            return None
        # 2) 中心必须有主体（与四角背景色差够大）
        k = max(6, int(s * 0.10))
        corners = [c[:k, :k], c[:k, -k:], c[-k:, :k], c[-k:, -k:]]
        cb = np.median(np.concatenate([x.reshape(-1, 3) for x in corners]), axis=0)
        mid = c[s // 2 - k:s // 2 + k, s // 2 - k:s // 2 + k].reshape(-1, 3)
        subj = float(np.abs(mid.astype(np.int16) - cb.astype(np.int16)).sum(axis=1).mean())
        if subj < min_subject:
            return None
        # 3) 框底部必须是弹窗米白面板（排除截到商店货架卡片）
        bot = c[int(s * 0.92):]
        pb = bot[:, :, 0].astype(np.int16)
        pg = bot[:, :, 1].astype(np.int16)
        pr = bot[:, :, 2].astype(np.int16)
        mx = np.maximum(np.maximum(pr, pg), pb)
        mn = np.minimum(np.minimum(pr, pg), pb)
        cream = ((pr > 185) & (pg > 185) & (pb > 185) & ((mx - mn) < 50))
        if float(cream.mean()) < min_panel:
            return None
        return cv2.resize(c, (out, out), interpolation=cv2.INTER_AREA)
    except Exception:
        return None


def crop_icon(img, cy=0.245, side=0.150, out=110):
    """从购买详情弹窗顶部裁物品立绘：中心 (0.5w, cy)，边长 side*h，输出正方形。"""
    try:
        h, w = img.shape[:2]
        s = int(round(side * h))
        cx = int(round(0.50 * w))
        cyy = int(round(cy * h))
        x0 = max(0, cx - int(round(s / 2.0)))
        y0 = max(0, cyy - int(round(s / 2.0)))
        cw = min(s, w - x0)
        ch = min(s, h - y0)
        if cw <= 0 or ch <= 0:
            return None
        c = img[y0:y0 + ch, x0:x0 + cw]
        return cv2.resize(c, (out, out), interpolation=cv2.INTER_AREA)
    except Exception:
        return None
