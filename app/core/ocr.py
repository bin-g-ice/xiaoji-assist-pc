# -*- coding: utf-8 -*-
"""OCR 封装（RapidOCR / onnxruntime 离线）。

read_text(img, box) 返回 items：{text, score, cx, cy, x0, y0, x1, y1}
坐标归一化到整图（与 APK 版 readText 对齐），cx/cy 为文字块中心。
"""
import re
import threading
import time
import hashlib

import cv2
import numpy as np

_lock = threading.Lock()
_engine = None
_err = ""

# ★ 2026-12-15：帧级 OCR 缓存。
#   竞技场一个循环里会对同一张截图连续调 _on_list/_on_prepare/_on_settle，
#   每次都全屏 OCR（实测 ~990ms），纯重复计算。同一帧图 + 同一区域 + 同一 scale
#   在短窗口内复用结果，990ms×3 → 990ms×1。
# ★ 2026-12-24 后台挂机降 CPU：key 去掉 data 指针，改为纯「内容签名」寻址
#   （64×36 降采样 blake2s）：挂机等待时（匹配中 / 游戏内 / 等结算）每轮重新截的帧
#   内容一模一样 → 直接命中上次 OCR 结果，静态画面 OCR 开销≈0；画面一变（点击后
#   invalidate 重截）签名立刻不同 → 必定重算，功能不受影响。TTL 放宽到 2 秒。
_cache_lock = threading.Lock()
_ocr_cache = {}          # key -> (expire_ts, items)
OCR_CACHE_SEC = 2.0
OCR_CACHE_MAX = 64


def _frame_key(img, box, scale, min_score):
    try:
        # ★ 内容签名：整图降采样到 64×36 再哈希。
        #   不能用 Few-point 采样——游戏界面大片静态背景，局部按钮变化碰不到采样点
        #   就会误用旧帧 OCR 结果（静默错误：界面变了却按旧界面点）。
        #   降采样覆盖全画面，任何区域变化都会反映到签名；开销 <1ms。
        thumb = cv2.resize(img, (64, 36), interpolation=cv2.INTER_AREA)
        sig = hashlib.blake2s(np.ascontiguousarray(thumb).tobytes(),
                              digest_size=8).digest()
    except Exception:
        return None
    return (img.shape, sig, tuple(box) if box else None, scale, min_score)


def clear_cache():
    with _cache_lock:
        _ocr_cache.clear()


def engine():
    global _engine, _err
    with _lock:
        if _engine is None:
            try:
                from rapidocr_onnxruntime import RapidOCR
                # 优先 DirectML（核显/独显）推理：OCR 从 CPU 卸载到 GPU，
                # CPU 占用接近 0；不可用时回退 CPU（限 2 线程，避免占满所有核心）。
                try:
                    _engine = RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1,
                                       det_use_dml=True, rec_use_dml=True,
                                       cls_use_dml=True)
                except Exception:
                    _engine = RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)
            except Exception as e:  # pragma: no cover
                _err = str(e)
                _engine = False
    return _engine or None


def ocr_error():
    return _err


def _crop(img, box):
    h, w = img.shape[:2]
    if not box:
        return img, 0, 0, w, h
    x0 = max(0, int(round(box[0] * w)))
    y0 = max(0, int(round(box[1] * h)))
    x1 = min(w, int(round(box[2] * w)))
    y1 = min(h, int(round(box[3] * h)))
    if x1 <= x0 or y1 <= y0:
        return None, 0, 0, 0, 0
    return img[y0:y1, x0:x1], x0, y0, w, h


def read_text(img, box=None, min_score=0.45, scale=1.0):
    """区域 OCR。scale>1 时先放大（小字兜底），坐标仍归一到整图。"""
    key = _frame_key(img, box, scale, min_score)
    if key is not None:
        now = time.time()
        with _cache_lock:
            hit = _ocr_cache.get(key)
            if hit is not None and hit[0] > now:
                return [dict(it) for it in hit[1]]
            if len(_ocr_cache) >= OCR_CACHE_MAX:
                # 清掉已过期的，仍超就全清（避免无限增长）
                for k in [k for k, v in _ocr_cache.items() if v[0] <= now]:
                    _ocr_cache.pop(k, None)
                if len(_ocr_cache) >= OCR_CACHE_MAX:
                    _ocr_cache.clear()
    got = _crop(img, box)
    crop, x0, y0, w, h = got
    if crop is None or crop.size == 0:
        return []
    if scale and scale != 1.0:
        # scale>1 放大补小字；scale<1 缩小提速（坐标仍按原图归一）
        interp = cv2.INTER_CUBIC if scale > 1.0 else cv2.INTER_AREA
        crop = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=interp)
    eng = engine()
    if not eng:
        return []
    try:
        with _lock:
            result, _ = eng(crop)
    except Exception:
        result = None
    items = []
    for row in result or []:
        try:
            pts, text, score = row[0], str(row[1]), float(row[2])
        except Exception:
            continue
        text = re.sub(r"\s+", "", text)
        if not text or score < min_score:
            continue
        xs = [p[0] / (scale or 1.0) + x0 for p in pts]
        ys = [p[1] / (scale or 1.0) + y0 for p in pts]
        items.append({
            "text": text,
            "score": score,
            "cx": (min(xs) + max(xs)) / 2.0 / w,
            "cy": (min(ys) + max(ys)) / 2.0 / h,
            "x0": min(xs) / w, "y0": min(ys) / h,
            "x1": max(xs) / w, "y1": max(ys) / h,
        })
    if key is not None:
        with _cache_lock:
            _ocr_cache[key] = (time.time() + OCR_CACHE_SEC, [dict(it) for it in items])
    return items


def read_text_zoom(img, box=None, scale=2.5):
    return read_text(img, box, scale=scale)


def has_text(items, word):
    for it in items or []:
        if word in it["text"]:
            return True
    return False


def find_text(items, word):
    for it in items or []:
        if word in it["text"]:
            return it
    return None


def read_digits(img, box=None, zoom=2.0, limit=6):
    """读区域里的数字串（「7/12」「1942」这类），读不出返回 ""。"""
    items = read_text(img, box, scale=zoom)
    for it in items:
        t = it["text"]
        t2 = t.replace("O", "0").replace("o", "0").replace("I", "1").replace("l", "1")
        digs = re.sub(r"[^0-9]", "", t2)
        if digs and len(digs) <= limit:
            return digs
    return ""
