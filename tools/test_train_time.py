# -*- coding: utf-8 -*-
"""列车抵达时间解析回归测试（PC 版）。

用 2026-12-04 实际运行日志里的原文，验证「4 小时不再变成 40 分」。
跑法： .venv/Scripts/python.exe tools/test_train_time.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.tasks.train import TrainTask  # noqa: E402
from app.core import cooldown as CD  # noqa: E402

P = TrainTask._parse_train_time
T = TrainTask.__new__(TrainTask)          # 跳过 __init__，只测解析逻辑


class FakeDev(object):
    def __init__(self):
        self.lines = []

    def log(self, msg):
        self.lines.append(msg)


passed = 0
failed = 0


def chk(label, got, want):
    global passed, failed
    if str(got) == str(want):
        passed += 1
        print("  OK   %s → %s" % (label, got))
    else:
        failed += 1
        print("  FAIL %s → %s（期望 %s）" % (label, got, want))


def sec(h, m, s):
    return h * 3600 + m * 60 + s


print("=== 日志真实原文（2026-12-04 23:01 / 23:34）===")
chk("抵达时间021117>>", P("抵达时间021117>>"), sec(2, 11, 17))
chk("抵达时间020141>>", P("抵达时间020141>>"), sec(2, 1, 41))
chk("抵达时间322", P("抵达时间322"), sec(3, 22, 0))
chk("抵达时间825", P("抵达时间825"), sec(8, 25, 0))
chk("抵达时间01381>>", P("抵达时间01381>>"), 0)
chk("熊熊果冻列车i2/33,401,412,810371,952",
    P("熊熊果冻列车i2/33,401,412,810371,952"), 0)

print("=== 本次修复：2 位数字不再按分钟猜 ===")
chk("抵达时间43（真实 4:43:xx）", P("抵达时间43"), 0)
chk("抵达时间2", P("抵达时间2"), 0)
chk("抵达时间04:43（HH:MM 丢秒段）", P("抵达时间04:43"), sec(4, 43, 0))
chk("抵达时间44:29（丢小时段）", P("抵达时间44:29"), 0)
chk("|抵达时间429:39（小时位多读）", P("|抵达时间429:39"), 0)
chk("抵达时间066:37:16（前导 0 多读）", P("抵达时间066:37:16"), sec(6, 37, 16))

print("=== 价格/碎片 ===")
chk("62,018", P("62,018"), 0)
chk("2,018", P("2,018"), 0)

print("=== _read_arrival_rows：标签过滤 ===")
items = [
    {"text": "抵达时间021117>>", "cx": 0.55, "cy": 0.27},
    {"text": "抵达时间020141>>", "cx": 0.55, "cy": 0.55},
    {"text": "抵达时间033858", "cx": 0.55, "cy": 0.84},
    {"text": "62,018", "cx": 0.50, "cy": 0.90},
]
rows = T._read_arrival_rows(FakeDev(), items, quiet=True)
chk("三行带标签", len(rows), 3)
chk("最早一班", CD.fmt(T._earliest_arrival(rows) * 1000), "2小时01分")

chk("纯价格无标签",
    len(T._read_arrival_rows(FakeDev(), [
        {"text": "62,018", "cx": 0.5, "cy": 0.86},
        {"text": "2,018", "cx": 0.5, "cy": 0.68},
    ], quiet=True)), 0)

chk("弹窗帧不采信",
    len(T._read_arrival_rows(FakeDev(), [
        {"text": "抵达时间021117>>", "cx": 0.55, "cy": 0.27},
        {"text": "确定要立即购买吗?", "cx": 0.80, "cy": 0.50},
    ], quiet=True)), 0)

chk("单个「立即购买」不误判",
    len(T._read_arrival_rows(FakeDev(), [
        {"text": "抵达时间021117>>", "cx": 0.55, "cy": 0.27},
        {"text": "立即购买", "cx": 0.80, "cy": 0.82},
    ], quiet=True)), 1)

print("=== _merge_arrival_rows：同行取较大 ===")
a = [{"cy": 0.27, "sec": sec(0, 43, 0)}, {"cy": 0.55, "sec": sec(2, 11, 17)}]
b = [{"cy": 0.275, "sec": sec(4, 43, 12)}, {"cy": 0.84, "sec": sec(2, 1, 41)}]
m = T._merge_arrival_rows(a, b)
chk("合并后行数", len(m), 3)
chk("y0.27 取较大（压掉 43 分）", m[0]["sec"], sec(4, 43, 12))
chk("y0.55 保留整屏值", m[1]["sec"], sec(2, 11, 17))
chk("y0.84 新增放大行", m[2]["sec"], sec(2, 1, 41))

print("=== 端到端：23:01 那次（旧逻辑记 23 分 00 秒）===")
its_last = [
    {"text": "熊熊果冻列车i2/33,401,412,810371,952", "cx": 0.3, "cy": 0.06},
    {"text": "抵达时间43", "cx": 0.55, "cy": 0.27},
    {"text": "抵达时间2", "cx": 0.55, "cy": 0.55},
    {"text": "抵达时间2", "cx": 0.55, "cy": 0.84},
]
rows_last = T._read_arrival_rows(FakeDev(), its_last, quiet=True)
chk("整屏只有猜出来的 43 分 → 现在 0 行", len(rows_last), 0)

z_its = [
    {"text": "抵达时间021117>>", "cx": 0.55, "cy": 0.55},
    {"text": "抵达时间020141>>", "cx": 0.55, "cy": 0.84},
]
rows_z = T._read_arrival_rows(FakeDev(), z_its, quiet=True)
merged = T._merge_arrival_rows(rows_last, rows_z)
chk("放大补到 2 行", len(merged), 2)
chk("最终下一班", CD.fmt(T._earliest_arrival(merged) * 1000), "2小时01分")

print("=== 端到端：23:34 那次 ===")
its2 = [
    {"text": "抵达时间322", "cx": 0.55, "cy": 0.27},
    {"text": "抵达时间", "cx": 0.55, "cy": 0.55},
    {"text": "抵达时间825", "cx": 0.55, "cy": 0.84},
]
rows2 = T._read_arrival_rows(FakeDev(), its2, quiet=True)
chk("3 位仍按 H:MM", len(rows2), 2)
chk("最终下一班", CD.fmt(T._earliest_arrival(rows2) * 1000), "3小时22分")

print("\n结果：通过 %d，失败 %d" % (passed, failed))
sys.exit(1 if failed else 0)
