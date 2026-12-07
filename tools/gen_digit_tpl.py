# -*- coding: utf-8 -*-
"""从 APK 功能/许愿树.js 提取 DIGIT_TPL，生成 app/tasks/digit_tpl.py。"""
import os
import re

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = os.path.join(os.path.dirname(BASE), "小鸡辅助-APK", "功能", "许愿树.js")
OUT = os.path.join(BASE, "app", "tasks", "digit_tpl.py")

src = open(JS, "r", encoding="utf-8").read()
m = re.search(r"var DIGIT_TPL = \{(.*?)\n\};", src, re.S)
assert m, "DIGIT_TPL not found"
body = m.group(1)
entries = re.findall(r'"([0-9a-z]+)":\s*\[(.*?)\]', body, re.S)
lines = ["# -*- coding: utf-8 -*-",
         "# 自动生成：0-9 字形模板（24x28，来自 APK 功能/许愿树.js），勿手改。",
         "NUM_W = 24", "NUM_H = 28", "DIGIT_TPL = {"]
count = 0
for key, arr in entries:
    rows = re.findall(r'"([01]{24})"', arr)
    if len(rows) != 28:
        raise SystemExit("bad rows for %s: %d" % (key, len(rows)))
    lines.append('    "%s": (' % key)
    for r in rows:
        lines.append('        "%s",' % r)
    lines.append("    ),")
    count += 1
lines.append("}")
open(OUT, "w", encoding="utf-8").write("\n".join(lines) + "\n")
print("generated", OUT, "digits:", count)
