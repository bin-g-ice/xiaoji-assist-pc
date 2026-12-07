# -*- coding: utf-8 -*-
"""合成截图自测许愿树 read_held_numbers：白字+斜杠两 token、两行。"""
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

import cv2
import numpy as np

from app.tasks.wish import read_held_numbers, _DIGIT_NP


def blit_glyph(img, tpl, x, y, w=17, h=28):
    g = cv2.resize(tpl.astype(np.uint8), (w, h), interpolation=cv2.INTER_NEAREST)
    sub = img[y:y + h, x:x + w]
    sub[g > 0] = (255, 255, 255)
    return x + w


def draw_token(img, text, x, y):
    for ch in text:
        tpl = _DIGIT_NP[ch]
        x = blit_glyph(img, tpl, x, y) + 2
        if ch == text[-1]:
            pass
    # 斜杠
    sh = 26
    slash = np.zeros((sh, 8), np.uint8)
    for i in range(sh):
        sx = int((sh - 1 - i) / (sh - 1) * 5)
        slash[i, sx:sx + 3] = 1
    sub = img[y + 2:y + 2 + sh, x:x + 8]
    sub[slash > 0] = (255, 255, 255)
    x += 10
    # 需求量（单字符）
    x = blit_glyph(img, _DIGIT_NP["4"], x, y)
    return x


def main():
    img = np.zeros((1080, 1920, 3), np.uint8)
    cx = 0.459
    cx_px = cx * 1920
    # 第一行：1942/4  1956/4
    x = int(cx_px - 0.085 * 1920) + 10
    y = 615
    for txt in ("1942", "1956"):
        x = draw_token(img, txt, x, y) + 30
    # 第二行：247/2
    y2 = 665
    draw_token(img, "247", x=int(cx_px - 0.085 * 1920) + 10, y=y2)
    res = read_held_numbers(img, cx)
    print("合成识别结果:", res)
    assert res["nums"] == [1942, 1956, 247], res


if __name__ == "__main__":
    main()
