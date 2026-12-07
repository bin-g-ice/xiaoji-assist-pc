# -*- coding: utf-8 -*-
"""OCR 封装（RapidOCR / onnxruntime 离线）。

read_text(img, box) 返回 items：{text, score, cx, cy, x0, y0, x1, y1}
坐标归一化到整图（与 APK 版 readText 对齐），cx/cy 为文字块中心。
"""
import re
import threading

import cv2
import numpy as np

_lock = threading.Lock()
_engine = None
_err = ""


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
