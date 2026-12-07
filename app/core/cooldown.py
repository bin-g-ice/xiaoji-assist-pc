# -*- coding: utf-8 -*-
"""冷却时间（移植 APK lib/冷却.js）—— 各任务「到点再来」，按实例分文件。"""
import json
import os
import re
import time

from .device import DATA_DIR


def now_ms():
    return int(time.time() * 1000)


class Cooldown:
    def __init__(self, serial):
        safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in serial)
        self.path = os.path.join(DATA_DIR, "cd_%s.json" % safe)
        self.data = {}
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                self.data = json.load(f)
        except Exception:
            self.data = {}

    def _save(self):
        os.makedirs(DATA_DIR, exist_ok=True)
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(self.data, f)
        except Exception:
            pass

    def set(self, key, until_ms):
        if not key:
            return
        self.data[key] = int(round(until_ms or 0))
        self._save()

    def set_sec(self, key, seconds, pad_sec=15):
        s = int(seconds or 0)
        if s <= 0:
            return False
        self.set(key, now_ms() + (s + (pad_sec or 15)) * 1000)
        return True

    def get(self, key):
        try:
            return int(self.data.get(key, 0) or 0)
        except Exception:
            return 0

    def ready(self, key):
        return now_ms() >= self.get(key)

    def left_ms(self, key):
        return max(0, self.get(key) - now_ms())

    def clear(self, key):
        self.data.pop(key, None)
        self._save()

    def clear_all(self):
        self.data = {}
        self._save()


def fmt(ms):
    ms = int(ms or 0)
    s = max(0, (ms + 999) // 1000) if ms > 0 else 0
    h, m, r = s // 3600, (s % 3600) // 60, s % 60
    if h >= 24:
        return "%d天%d小时%02d分" % (h // 24, h % 24, m)
    if h > 0:
        return "%d小时%02d分" % (h, m)
    if m > 0:
        return "%d分%02d秒" % (m, r)
    return "%d秒" % r


def norm_timer_text(t):
    s = str(t or "")
    s = re.sub(r"小[吋对时付寸]", "小时", s)
    s = re.sub(r"分[钟针铋]", "分", s)
    s = re.sub(r"秒[钟针]", "秒", s)
    s = re.sub(r"[A-Za-z]", "", s)
    s = re.sub(r"(\d)\s*时", r"\1小时", s)
    s = re.sub(r"(\d+)\s*小(?=\d)", r"\1小时", s)
    s = re.sub(r"(\d)\s*[吋寸]", r"\1小时", s)
    s = re.sub(r"(\d)\s*粉\s*[钟针铋]?", r"\1分", s)
    s = re.sub(r"(\d)\s*[夭夫]", r"\1天", s)
    s = re.sub(r"[()\[\]{}（）【】]", "", s)
    s = re.sub(r"\s+", "", s)
    return s


def parse_seconds(text):
    s = re.sub(r"\s+", "", str(text or ""))
    if not s:
        return 0
    s2 = re.sub(r"[^\d:：]", "", s).replace("：", ":")
    m3 = re.search(r"(\d{1,3}):(\d{1,3}):(\d{1,2})", s2)
    if m3:
        h3 = int(m3.group(1))
        m_str = m3.group(2)
        if len(m_str) >= 2:
            m_str = m_str[:2]
        mm3 = int(m_str)
        ss3 = int(m3.group(3))
        while h3 > 23 and len(str(h3)) > 1:
            h3 = int(str(h3)[1:])
        if h3 <= 23 and mm3 <= 59 and ss3 <= 59:
            sec3 = h3 * 3600 + mm3 * 60 + ss3
            if sec3 > 0:
                return sec3
    m2 = re.search(r"(\d{1,3}):(\d{1,2})", s2)
    if m2:
        a2, b2 = int(m2.group(1)), int(m2.group(2))
        if b2 <= 59:
            return (a2 * 3600 + b2 * 60) if a2 <= 23 else (a2 * 60 + b2)
    if not re.search(r"小时|分|秒", s) and "," not in s:
        digits = re.sub(r"\D", "", s)
        if len(digits) == 6:
            hh, mm, ss = int(digits[0:2]), int(digits[2:4]), int(digits[4:6])
            if mm <= 59 and ss <= 59:
                return hh * 3600 + mm * 60 + ss
        if len(digits) == 5:
            h1, m1, s1 = int(digits[0]), int(digits[1:3]), int(digits[3:5])
            if m1 <= 59 and s1 <= 59:
                return h1 * 3600 + m1 * 60 + s1
        if len(digits) == 4:
            m2d, s2d = int(digits[0:2]), int(digits[2:4])
            if m2d <= 59 and s2d <= 59:
                return m2d * 60 + s2d
    m = re.search(r"(\d+)\s*[天夭]\s*(?:(\d+)\s*小时)?\s*(?:(\d+)\s*分)?\s*(?:(\d+)\s*秒)?", s)
    if m:
        return (int(m.group(1)) * 86400 +
                (int(m.group(2)) * 3600 if m.group(2) else 0) +
                (int(m.group(3)) * 60 if m.group(3) else 0) +
                (int(m.group(4)) if m.group(4) else 0))
    m = re.search(r"(\d+)\s*小时\s*(?:(\d+)\s*分)?\s*(?:(\d+)\s*秒)?", s)
    if m:
        return (int(m.group(1)) * 3600 +
                (int(m.group(2)) * 60 if m.group(2) else 0) +
                (int(m.group(3)) if m.group(3) else 0))
    m = re.search(r"(\d+)\s*分\s*(?:(\d+)\s*秒)?", s)
    if m:
        return int(m.group(1)) * 60 + (int(m.group(2)) if m.group(2) else 0)
    m = re.search(r"(\d+)\s*秒", s)
    if m:
        return int(m.group(1))
    return 0


def parse_timer_safe(t):
    s = norm_timer_text(t)
    if not s:
        return 0
    if "小时" in s and not re.search(r"(\d+)\s*小时", s):
        return 0
    return parse_seconds(s)


def parse_restock_seconds(t):
    s = norm_timer_text(t).replace("：", ":")
    if not s:
        return 0
    m = re.search(r"(\d{1,2}):(\d{1,2}):(\d{1,2})", s)
    if m:
        return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
    m = re.search(r"(\d{1,2}):(\d{1,2})", s)
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        if a <= 23:
            hh = a * 3600 + b * 60
            if hh <= 8 * 3600:
                return hh
        return a * 60 + b
    return parse_timer_safe(s)


def pick_timer(sec_raw, sec_zoom):
    if not sec_zoom or sec_zoom <= 0:
        return sec_raw or 0
    if not sec_raw or sec_raw <= 0:
        return sec_zoom
    if sec_zoom >= 3600 and sec_raw < 3600:
        return sec_zoom
    if sec_raw >= 3600 and sec_zoom < 3600:
        return sec_raw
    hi, lo = max(sec_raw, sec_zoom), min(sec_raw, sec_zoom)
    if lo < 60 and hi >= lo * 8:
        return hi
    return lo


def merge_time_rows(items, y0=None, y1=None):
    arr = []
    for it in items or []:
        t = str(it.get("text") or "").replace(" ", "")
        if not t:
            continue
        if y0 is not None and it["cy"] < y0:
            continue
        if y1 is not None and it["cy"] > y1:
            continue
        arr.append({"text": t, "cx": it["cx"], "cy": it["cy"]})
    arr.sort(key=lambda d: (d["cy"], d["cx"]))
    rows = []
    for cur in arr:
        placed = False
        for r in rows:
            if abs(cur["cy"] - r["cy"]) < 0.02 and abs(cur["cx"] - r["x2"]) < 0.15:
                r["text"] += cur["text"]
                r["x2"] = cur["cx"]
                placed = True
                break
        if not placed:
            rows.append({"text": cur["text"], "cy": cur["cy"], "x2": cur["cx"]})
    return rows


def shortest_from_ocr(items, words=None, y0=None, y1=None):
    rows = merge_time_rows(items, y0, y1)
    best = 0
    for r in rows:
        t = r["text"]
        if not t:
            continue
        if words and not any(w in t for w in words):
            continue
        sec = parse_timer_safe(t)
        if sec > 0 and (not best or sec < best):
            best = sec
    return best
