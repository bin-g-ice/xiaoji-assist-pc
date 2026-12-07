# -*- coding: utf-8 -*-
"""临时：按四字纯白 bbox 重裁 push_explore 并验证（用完删）"""
import sys

import cv2

S = r"D:\Cache\temp\claude\D--------07------\a3480484-7502-4669-9e89-96ff526bedc2"
APK = r"D:\自动化设计\07-饼干人王国\小鸡辅助-APK\res"
PC = r"D:\自动化设计\07-饼干人王国\小鸡辅助-PC\res"

img = cv2.imread(S + r"\images\62.png")
# 纯白 bbox x181..398 y287..337 → 左右 4px / 上下 2px
tpl = img[285:339, 177:402]
print("template shape", tpl.shape)
cv2.imwrite(
    r"D:\Cache\temp\claude\D--------07------\a3480484-7502-4669-9e89-96ff526bedc2\explore_tpl_v2.png",
    tpl)

sys.path.insert(0, r"D:\自动化设计\07-饼干人王国\小鸡辅助-PC")
from app.core import vision as V  # noqa: E402

for d in (APK, PC):
    assert V.imwrite_unicode(d + r"\push_explore.png", tpl), "write fail"
print("saved push_explore.png", tpl.shape)

BOX = (0.02, 0.12, 0.42, 0.45)
print("self match:", V.find_tpl_pos(img, "push_explore.png", BOX, 0.70))
for name in ("images\\61.png", "images\\60.png", "images\\59.png", "ball_check.png"):
    im = cv2.imread(S + "\\" + name)
    print(name, "->", V.find_tpl_pos(im, "push_explore.png", BOX, 0.60))
