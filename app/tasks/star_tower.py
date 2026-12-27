# -*- coding: utf-8 -*-
"""共鸣星星塔（赛季活动，清票型；对齐手机版 功能/共鸣星星塔.js）：

主界面 →「冒险」→ 底部「全新模式」→「共鸣星星塔」卡片 → 选塔界面
→ 优先进「层数最低」的塔 → 塔详情页「挑战」→ 关卡地图
→ 点星星是空（未三星）的关卡（当前屏没有就上下滑动查找；本塔没有就右侧箭头换塔）
→ 关卡预览页「准备战斗」→ 编队页
→ 点最左边属性共鸣按钮（固定位置，图标随属性组合变化，不能靠模板）
→ 属性共鸣弹窗里套用「最上面的推荐」（当前屏看不到推荐就往下滑一点）
→「战斗开始」→（未装载配料：勾「今日不再显示」+ 确认）
→ 等结算：「达成星星任务」点击完成 →「属性强化」点击完成 → 结算页「离开」
→ 右侧切塔箭头去下一个塔（打一票换一个塔）→ 重复直到票清空。
★ 2026-12-18 口径：票清空即视为本轮打完；★ 2026-12-24 用户改为：票会随时间恢复
  （约 1 张/小时），清空后不写今日完成，按 60 分钟轮询回来看，有恢复的票继续打。
  赛季结束 / 活动下线 / 全塔三星 / 明确「次数已用完」同样今日不再执行。

★ 安全闸（用户 2026-12-17：绝不能点到商店/乱消费）：
  本模块所有点击/滑动都走 _gtap / _gswipe：动作前先用 _classify 识别当前界面，
  只有处于白名单状态才真的执行；认不出/不在预期 → 记日志 + 存现场图 + 停手，绝不盲点。
  等待结算时也只认明确界面：战斗中、配料弹窗、达成星星任务/属性强化浮层、
  结算页（离开+前往王国等）。连续认不出就返回 "unknown" 停手，不再按固定坐标重试。
★ 2026-12-17 事故复盘（两次误入商城）：
  属性共鸣弹窗右上角的 X (0.905,0.080) 和编队页右上角「钻石货币栏」在同一位置！
  弹窗关掉/关闭动画中再点一次 X（或 adb 超时回退导致同一坐标重复点），
  就会点在编队页的钻石上 → 游戏直接打开商城。对策：
  1) 弹窗关闭只用返回键（_close_synergy），任何情况下都不点那个坐标；
  2) 点击走 _tap_once：socket 单次发送，失败也不再用子进程补点，避免同一坐标点两次；
  3) 套用后先等弹窗自动关闭，最多等 ~3 秒，绝不抢着点 X。
"""
import json
import os
import re
import time

import cv2

from .base import Task
from ..core import features as FEAT, nav, ocr, settings, vision as V
from ..core.paths import DATA_DIR, RES_DIR

TPL = {
    "card": "star_tower_card.png",
    "challenge": "star_tower_challenge.png",
    "prep": "star_tower_prep.png",
    "start": "star_tower_start.png",
    "next": "star_tower_next.png",
    "star_gold": "star_tower_star_gold.png",
    "star_dark": "star_tower_star_dark.png",
}

BOX = {
    "card": [0.0, 0.16, 1.0, 0.48],
    "challenge": [0.70, 0.80, 1.0, 0.99],
    "prep": [0.70, 0.80, 1.0, 0.99],
    "start": [0.72, 0.82, 1.0, 0.99],
    "next": [0.92, 0.42, 1.0, 0.60],
}

# 关卡标签：「月遮塔第13层」「铁匠塔第50层」…
# ★ 2026-12-22：OCR 有时把右侧箭头旁的下一座塔名粘到同一行
#   （实测「雷电偃月刀塔第139层雪原药草师塔」），用前缀宽松匹配，避免漏节点。
LABEL_RE = re.compile(r"^(.+?塔)第(\d+)层$")
LABEL_LOOSE_RE = re.compile(r"^([^\d]{1,12}?塔)第(\d+)层")
TICKET_RE = re.compile(r"(\d{1,2})\s*/\s*(\d{1,2})")
TIME_RE = re.compile(
    r"剩余时间\s*[:：]?\s*(?:(?P<d>\d+)\s*天)?\s*(?P<h>\d+)\s*[:：]\s*(?P<m>\d+)(?:\s*[:：]\s*(?P<s>\d+))?")

# ★ 2026-12-21 用户：节点头顶「完全没星」= 还没开启（锁定）的关卡，不能点；
#   头顶有星（3 个星槽）但没满 3 星（暗星/最右星没亮）= 已开启但要重打；
#   3 颗金星 = 已满三星，跳过。
#   （旧实现用单一 Canny 暗星模板：月遮/雪原的暗星底色不同会漏判成 0.31~0.45，
#    而且贴边没星的节点会被当成候选 → 乱点未开启关卡。现改成逐节点判定：）
#   星星行区域（相对关卡标签中心，1920x1080 下的像素偏移）
#   2026-12-22 多点冗余：雷电/月遮的暗星底色与阴影深浅不同，窄 ROI + 高阈值会漏
#   （实测月遮50层只数到 1 颗、雷电139层 OCR 粘字偏右直接漏判 locked → 一直上滑）。
#   加宽 ROI + 降低局部灰度差阈值 + 放宽连通域面积/宽高，实测 50层/139层均稳定 3 暗星。
STAR_ROI_PX = (-96, -250, 96, -145)
STAR_GOLD_HUE = (17, 36)          # 金星 HSV 范围（实测金星 17~36）
STAR_GOLD_MIN_PX = 150            # 单颗金星连通域最小面积（实测 ~400）
STAR_GOLD_WH = (20, 48)           # 单颗金星宽高范围（实测 29~32）
DARK_STAR_DIFF = 15               # 暗星比局部背景暗多少（灰度差）
DARK_STAR_AREA = (150, 1200)      # 暗星斑块面积范围
DARK_STAR_WH = (24, 56)           # 暗星斑块宽高范围
DARK_STAR_MIN_N = 2               # 无金星时至少 2 颗暗星才算已开启（防止背景装饰误判）
# 关卡预览/详情页左侧的大金星行（比地图星大，实测 47x46、面积 ~1030）
STAR_DETAIL_BOX = [0.12, 0.26, 0.29, 0.38]
STAR_DETAIL_AREA = (200, 1600)
STAR_DETAIL_WH = (24, 60)

# ★ 2026-12-27：200 层 Boss 头顶的 3 颗暗星是 17x18 小尺寸高对比斑块，且与黑色犄角、
#   深色阴影粘连成一个大连通域 → 通用暗星过滤（面积 150~1200 / 宽高 24~56）漏判成 locked，
#   导致「没打过的 200 层」既进不了补星候选、也进不了刷 200 分支。200 层单独放宽。
STAR_200_SMALL_DARK_AREA = (80, 400)
STAR_200_SMALL_DARK_WH = (12, 28)
STAR_200_SMALL_DARK_MEAN = 90
STAR_200_SMALL_DARK_DIFF = 25

# ★ 2026-12-25 用户：地图底部星级进度（图：`★ 57/60` / `★ 100%`）是整塔满星的
#   权威信号——100% 直接刷 200 层，不再逐屏扫补星；未满才用逐层详情星级记录选层。
STAR_PROGRESS_BOX = [0.25, 0.90, 0.55, 0.995]
STAR_META_MIN_FLOORS = 8          # 该塔星级记录少于这么多层 → 兜底全扫一次
STAR_META_SCAN_MAX_HOURS = 12     # 距上次完整扫描超过这么久 → 兜底全扫刷新
STAR_MAX_SKIP_TARGETS = 12        # 单轮最多标记多少个失效记录候选

# 编队页最左侧属性共鸣按钮的「上方按钮」位置（实机量测：紫色发光圆钮中心）
SYNERGY_BTN = (0.037, 0.479)

# ★ 2026-12-21 用户：星星塔完整打法（来源：星星塔全打法.txt，4 座塔全量）。
#   按塔+层查阵容，别搞错塔：月遮塔 / 雷电偃月刀塔 / 雪原药草师塔 / 铁匠塔。
#   「宁静盐」是笔误，游戏里叫「宁静黑盐」；「洋菜」=「洋菜饼干」→ 见 COOKIE_ALIAS。
#   没有指定阵容的层继续用原流程（套用推荐共鸣）。
#   宝物三门固定：红哨子 / 红书 / 紫闹钟。
LINEUP = {
    "雪原药草师塔": {
        1: ["烈焰香料", "永恒砂糖", "黑枣汁", "黑蓝宝石", "棉花糖兔"],
        15: ["千年古树", "牛油果", "永恒砂糖", "百合饼干", "棉花糖兔"],
        33: ["烈焰香料", "粉雪饼干", "雪酪饼干", "冰霜女王", "棉花糖兔"],
        41: ["永恒砂糖", "黑枣汁", "黑蓝宝石", "紫蘑菇饼干", "棉花糖兔"],
        50: ["千年古树", "山茶花", "永恒砂糖", "百合饼干", "棉花糖兔"],
        65: ["烈焰香料", "粉雪", "雪酪饼干", "冰霜女王", "棉花糖兔"],
        71: ["烈焰香料", "永恒砂糖", "黑枣汁", "黑蓝宝石", "棉花糖兔"],
        77: ["千年古树", "永恒砂糖", "百合饼干", "棉花糖兔"],
        83: ["烈焰香料", "粉雪饼干", "雪酪饼干", "冰霜女王", "棉花糖兔"],
        100: ["烈焰香料", "粉雪饼干", "雪酪饼干", "冰霜女王", "棉花糖兔"],
        106: ["永恒砂糖", "百合饼干", "黑蓝宝石", "布丁百汇", "风箭手饼干"],
        112: ["千年古树", "山茶花", "永恒砂糖", "百合饼干", "棉花糖兔"],
        127: ["烈焰香料", "粉雪饼干", "雪酪饼干", "冰霜女王", "棉花糖兔"],
        141: ["烈焰香料", "永恒砂糖", "黑枣汁", "黑蓝宝石", "棉花糖兔"],
        150: ["千年古树", "山茶花", "永恒砂糖", "百合饼干", "棉花糖兔"],
        158: ["烈焰香料", "粉雪饼干", "雪酪饼干", "冰霜女王", "棉花糖兔"],
        171: ["烈焰香料", "永恒砂糖", "黑枣汁", "棉花糖兔"],
        179: ["烈焰香料", "山茶花", "永恒砂糖", "百合饼干", "棉花糖兔"],
        185: ["松果饼干", "粉雪饼干", "雪酪饼干", "冰霜女王", "棉花糖兔"],
        200: ["千年古树", "山茶花", "抹茶饼干", "永恒砂糖", "百合饼干"],
    },
    "铁匠塔": {
        1: ["烈焰香料", "永恒砂糖", "火龙果", "火精灵", "棉花糖兔"],
        13: ["烈焰香料", "海妖精", "苏打饼干", "薄荷醇", "棉花糖兔"],
        25: ["宁静黑盐", "莓果饼干", "白离饼干", "永恒砂糖", "棉花糖兔"],
        39: ["烈焰香料", "永恒砂糖", "火龙果", "火精灵", "棉花糖兔"],
        50: ["烈焰香料", "海妖精", "苏打饼干", "薄荷醇", "棉花糖兔"],
        58: ["宁静黑盐", "莓果饼干", "永恒砂糖", "棉花糖兔"],
        67: ["烈焰香料", "永恒砂糖", "火龙果", "火精灵", "棉花糖兔"],
        76: ["烈焰香料", "海妖精", "苏打饼干", "薄荷醇", "棉花糖兔"],
        91: ["宁静黑盐", "莓果饼干", "永恒砂糖", "百合饼干", "棉花糖兔"],
        100: ["宁静黑盐", "莓果饼干", "白离饼干", "永恒砂糖", "棉花糖兔"],
        109: ["烈焰香料", "永恒砂糖", "火精灵", "棉花糖兔"],
        122: ["烈焰香料", "海妖精", "苏打饼干", "薄荷醇", "棉花糖兔"],
        129: ["宁静黑盐", "莓果饼干", "永恒砂糖", "百合饼干", "棉花糖兔"],
        138: ["烈焰香料", "永恒砂糖", "火龙果", "火精灵", "棉花糖兔"],
        150: ["烈焰香料", "海妖精", "苏打饼干", "薄荷醇", "棉花糖兔"],
        158: ["宁静黑盐", "莓果饼干", "永恒砂糖", "百合饼干", "棉花糖兔"],
        171: ["烈焰香料", "麻辣饼干", "火龙果", "火精灵", "棉花糖兔"],
        181: ["烈焰香料", "海妖精", "苏打饼干", "薄荷醇", "黑珍珠饼干"],
        189: ["宁静黑盐", "莓果饼干", "白离饼干", "红宝石饼干", "棉花糖兔"],
        200: ["烈焰香料", "洋菜饼干", "海妖精", "火精灵", "火龙果"],
    },
    "月遮塔": {
        1: ["法式焦糖", "永恒砂糖", "百合饼干", "纯香草饼干", "烤布蕾饼干"],
        13: ["黑可可饼干", "永恒砂糖", "淘气饼干", "百合饼干", "棉花糖兔"],
        26: ["巴斯克起司饼干", "永恒砂糖", "黄金起司饼干", "烟熏起司饼干", "棉花糖兔"],
        38: ["法式焦糖", "永恒砂糖", "百合饼干", "纯香草饼干", "烤布蕾饼干"],
        50: ["宁静黑盐", "黑可可", "巧克力淋酱饼干", "百合饼干", "棉花糖兔"],
        57: ["宁静黑盐", "永恒砂糖", "黄金起司", "烟熏起司", "棉花糖兔"],
        66: ["法式焦糖", "永恒砂糖", "百合饼干", "纯香草饼干", "烤布蕾饼干"],
        81: ["宁静黑盐", "巧克力淋酱饼干", "百合饼干", "棉花糖兔"],
        88: ["巴斯克起司饼干", "永恒砂糖", "黄金起司", "烟熏起司", "棉花糖兔"],
        100: ["巴斯克起司饼干", "永恒砂糖", "黄金起司", "烟熏起司", "棉花糖兔"],
        111: ["烈焰香料", "永恒砂糖", "百合饼干", "纯香草饼干", "烤布蕾饼干"],
        123: ["宁静黑盐", "巧克力淋酱饼干", "百合饼干", "棉花糖兔"],
        131: ["巴斯克起司饼干", "永恒砂糖", "黄金起司饼干", "百合饼干", "意大利宽面"],
        143: ["费南雪", "永恒砂糖", "百合饼干", "纯香草饼干", "烤布蕾饼干"],
        150: ["宁静黑盐", "巧克力淋酱饼干", "永恒砂糖", "百合饼干", "棉花糖兔"],
        159: ["巴斯克起司饼干", "百合饼干", "黄金起司饼干", "烟熏起司饼干", "意大利宽面"],
        166: ["法式焦糖", "永恒砂糖", "费南雪", "纯香草饼干", "烤布蕾饼干"],
        173: ["宁静黑盐", "巧克力淋酱饼干", "黑巧克力", "黑可可", "棉花糖兔"],
        189: ["巴斯克起司饼干", "百合饼干", "黄金起司饼干", "烟熏起司饼干", "意大利宽面"],
        200: ["费南雪", "永恒砂糖", "百合饼干", "棉花糖兔", "烤布蕾饼干"],
    },
    "雷电偃月刀塔": {
        1: ["雷神", "永恒砂糖", "黑柠檬", "扭扭糖", "棉花糖兔"],
        16: ["查尔斯", "黑魔女", "百合饼干", "黑白棋", "棉花糖兔"],
        31: ["烈焰香料", "永恒砂糖", "洋菜饼干", "薄荷巧克力饼干", "风箭手饼干"],
        45: ["雷神", "永恒砂糖", "魔法师饼干", "扭扭糖", "棉花糖兔"],
        50: ["查尔斯", "黑魔女", "百合饼干", "黑白棋", "棉花糖兔"],
        55: ["烈焰香料", "永恒砂糖", "洋菜饼干", "薄荷巧克力饼干", "风箭手饼干"],
        67: ["雷神", "永恒砂糖", "黑柠檬", "扭扭糖", "棉花糖兔"],
        75: ["查尔斯", "黑魔女", "百合饼干", "黑白棋", "棉花糖兔"],
        93: ["薄荷巧克力饼干", "永恒砂糖", "百合饼干", "风箭手饼干"],
        100: ["雷神", "永恒砂糖", "黑柠檬", "扭扭糖", "棉花糖兔"],
        109: ["雷神", "永恒砂糖", "黑柠檬", "扭扭糖", "棉花糖兔"],
        118: ["烈焰香料", "黑魔女", "百合饼干", "黑白棋", "棉花糖兔"],
        128: ["烈焰香料", "永恒砂糖", "洋菜饼干", "薄荷巧克力饼干", "风箭手饼干"],
        139: ["雷神", "永恒砂糖", "黑柠檬", "扭扭糖", "棉花糖兔"],
        150: ["查尔斯", "黑魔女", "百合饼干", "黑白棋", "棉花糖兔"],
        158: ["薄荷巧克力饼干", "永恒砂糖", "百合饼干", "风箭手饼干"],
        166: ["雷神", "永恒砂糖", "黑柠檬", "扭扭糖", "布丁"],
        184: ["烈焰香料", "黑魔女", "百合饼干", "黑白棋", "棉花糖兔"],
        194: ["慕斯饼干", "永恒砂糖", "洋菜饼干", "薄荷巧克力饼干", "风箭手饼干"],
        200: ["雷神", "洋菜", "黑柠檬", "扭扭糖", "风箭手饼干"],
    },
}
# ★ 2026-12-21 用户：月遮塔 200 层特殊——两个阵容打两次
#   （打完一次离开后继续进来再配队一次）。其他塔 200 层都通了要优先看它通没通，
#   没通就回来打两次。
YZ200_LINEUPS = [
    ["费南雪", "永恒砂糖", "百合饼干", "棉花糖兔", "烤布蕾饼干"],
    ["宁静黑盐", "巧克力淋酱饼干", "黑巧克力", "黑可可", "棉花糖兔"],
]
# 选塔页/地图标题与打法表的塔名别名（OCR 偶尔读出简称/错字）
TOWER_ALIAS = {
    "雪原药师塔": "雪原药草师塔", "雪原药草塔": "雪原药草师塔",
    "雷电塔": "雷电偃月刀塔", "雷电偃月塔": "雷电偃月刀塔",
    "月遮之塔": "月遮塔", "铁匠之塔": "铁匠塔",
}
TREASURE_BY_NAME = ["蕴含红色魔力的哨子", "老旅人的致胜秘籍", "做梦熊熊果冻的闪烁果冻钟表"]
# ★ 2026-12-22 用户：宝物列表右边就是图标，不用逐格点开读名字。
#   三件固定宝物的图标模板（从 16416 装备宝物弹窗真实截图裁剪）；命中后点一下即可，
#   只再读一次左侧名字做复核；模板没命中才回退到逐格扫描。
TREASURE_TPLS = ("treasure_whistle.png", "treasure_book.png", "treasure_clock.png")
TREASURE_GRID_BOX = [0.47, 0.14, 0.90, 0.92]
# 队伍设定页「队伍设置」按钮 / 「全部解除」/ 宝物槽 / 「搜寻」输入框 / 搜结果卡片
TEAM_SETUP_BTN = (0.081, 0.948)      # 编队页左下「队伍设置」
TEAM_CLEAR_ALL = (0.888, 0.245)      # 队伍设定页右上「全部解除」
# ★ 2026-12-21 实机验证（16448）：队伍设定页顶部三个宝物槽（点它打开「装备宝物」弹窗）
TEAM_TREASURE_SLOTS = [(0.058, 0.235), (0.122, 0.235), (0.186, 0.235)]
# ★ 2026-12-21 实机验证：「装备宝物」弹窗里顶部三个槽位（选中宝物后点它才装备上）
DIALOG_TREASURE_SLOTS = [(0.159, 0.288), (0.264, 0.288), (0.370, 0.288)]
# 弹窗里宝物格子（4列×4行，格中心；点格子 → 左侧面板显示名字）
TREASURE_COLS = [0.522, 0.629, 0.736, 0.844]
TREASURE_ROWS = [0.245, 0.440, 0.635, 0.825]
TREASURE_NAME_BOX = [0.09, 0.44, 0.50, 0.56]   # 弹窗左侧名字区（OCR 用，scale 2.0）
# 队伍设定页底部：左下「搜寻」/ 搜索态「上一页」(同一位置)；输入框 / 清空 X / 第一个结果卡
SEARCH_BTN = (0.037, 0.905)
SEARCH_INPUT = (0.26, 0.71)
SEARCH_CLEAR_X = (0.531, 0.719)
SEARCH_RESULT = (0.255, 0.86)
# 搜索名别名（打法表里写简称的/笔误）
COOKIE_ALIAS = {"粉雪": "粉雪饼干", "洋菜": "洋菜饼干", "宁静盐": "宁静黑盐"}
# 地图上可安全点击/重打的节点标签 y 范围：星星行要完整入屏（cy 下限 0.225）；
# 上限放到 0.92：节点图标在标签上方 ~0.085（点 cy-0.085，落点 ≤0.835 仍在底部按钮栏之上），
# ★ 2026-12-21 实机踩坑：上限原来 0.86，滑到底部时 0.86~0.92 的未满三星关卡
#   一往上滑就被推出屏幕下缘 → 整塔判成「没有可打关卡」→ 一直切塔。
NODE_CY_BAND = (0.225, 0.92)
TREASURE_CLOSE = (0.974, 0.086)      # 装备宝物弹窗右上 X
TEAM_SETUP_CLOSE = (0.974, 0.083)    # 队伍设定页右上 X

# 状态中文名（只用于日志）
STATE_CN = {
    "main": "主界面", "adv": "冒险页", "tower_select": "选塔页", "tower_page": "塔详情页",
    "map": "关卡地图", "preview": "关卡预览页", "team": "编队页", "synergy": "属性共鸣弹窗",
    "team_confirm": "队伍设置确认弹窗",
    "battle": "战斗中", "warn": "未装载配料弹窗", "buyout": "次数用完提示",
    "overlay": "结算浮层（达成星星任务/属性强化）", "result": "结算页", "unknown": "未识别界面",
    "none": "无画面",
}


class StarTowerTask(Task):
    key = "star_tower"
    label = "共鸣星星塔"
    daily = True
    long_running = True       # 可能连跑 >10 分钟：优先时段活动快开放时先让路

    def __init__(self):
        self._e_dark = None
        self._e_gold = None
        self._season_logged = False
        self.completed_today = None
        # ★ 2026-12-21 月遮塔200层：两套阵容打两次
        self._yz200_state = None       # 已知的月遮塔200层状态（full/open/None）
        self._pending_special = None   # 月遮塔200第一场打完 → 第二场（阵容2）待打
        self._full_seen = set()        # 预览页复核为三金星的 (塔,层) → 本轮不再点
        # ★ 2026-12-23 用户：持久化「失败关卡」+「各塔200层状态」，
        #   用于「全塔到200后补两星；未到200优先打没打过（0金星）」。
        self._state_path = os.path.join(DATA_DIR, "star_tower_state.json")
        self._state = self._load_state()
        # ★ 2026-12-24 用户：每个账号独立记录每一层星级（data/star_tower_stars.json），
        #   全满的塔后续不再逐屏滑下去找补星，直接刷 200；未通关优先打最新层。
        self._stars_path = os.path.join(DATA_DIR, "star_tower_stars.json")
        self._stars_all = {}
        self._stars = {}
        self._stars_serial = ""
        self._stars_dirty = False
        # ★ 2026-12-25：每账号每塔进度/扫描缓存（data/star_tower_meta.json）
        self._meta_all = {}
        self._meta = {}
        self._meta_serial = ""
        self._meta_dirty = False
        self._skip_targets = set()     # 记录候选复核失效的 (塔,层) → 本轮换下一个/兜底全扫
        self._current = None           # 本场正在打的候选（用于结算失败记录）
        self._fail_recorded = False

    # ---------------- 失败关卡 / 塔200状态持久化 ----------------
    def _load_state(self):
        try:
            with open(self._state_path, "r", encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict):
                return {"failed": d.get("failed") or {}, "200": d.get("200") or {}}
        except Exception:
            pass
        return {"failed": {}, "200": {}}

    def _save_state(self):
        try:
            os.makedirs(os.path.dirname(self._state_path), exist_ok=True)
            tmp = self._state_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self._state, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self._state_path)
        except Exception:
            pass

    def _update_200_state(self, tower, floor200, log=None):
        """记录扫描到的塔200层开放状态（open/full/locked）。"""
        tk = self._tower_key(tower)
        if not tk or not floor200:
            return False
        st = str(floor200.get("state") or "")
        if st not in ("open", "full", "locked"):
            return False
        m = self._state.setdefault("200", {})
        if m.get(tk) == st:
            return False
        m[tk] = st
        self._save_state()
        if log:
            log("记录 %s 第200层状态：%s" % (tk, st))
        return True

    # ---------------- 每账号每层星级记录 ----------------
    def _load_stars(self):
        try:
            with open(self._stars_path, "r", encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}

    def _save_stars(self):
        """仅在本轮扫描有星级变更时落盘（原子替换，避免多实例读到半截 JSON）。

        ★ 2026-12-25：双实例并行时各自只写自己的 serial，落盘前重读合并，
          临时文件按 PID 区分，避免两进程同写 .tmp 互相覆盖对方的账号记录。
        """
        if not self._stars_dirty or not self._stars_serial:
            return False
        try:
            os.makedirs(os.path.dirname(self._stars_path), exist_ok=True)
            merged = self._load_stars()
            merged[self._stars_serial] = self._stars
            tmp = "%s.%d.tmp" % (self._stars_path, os.getpid())
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(merged, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self._stars_path)
            self._stars_all = merged
            self._stars_dirty = False
            return True
        except Exception:
            return False

    def _bind_stars(self, dev):
        """按设备 serial 绑定该账号的星级表；换实例先重读文件，防止串写。"""
        serial = str(getattr(dev, "serial", "") or "default")
        if serial != self._stars_serial:
            self._save_stars()
            self._save_meta()
            self._stars_all = self._load_stars()
            self._stars_serial = serial
            self._stars = self._stars_all.setdefault(serial, {})
            self._stars_dirty = False
            self._bind_meta(serial)

    # ---------------- 每账号每塔进度/扫描缓存（star_tower_meta.json） ----------------
    def _meta_file(self):
        """与星级文件同目录（测试把 _stars_path 指到临时目录时缓存也隔离）。"""
        return os.path.join(os.path.dirname(self._stars_path), "star_tower_meta.json")

    def _meta_enabled(self):
        return bool(self._meta_serial) and self._meta_serial != "default"

    def _load_meta(self):
        try:
            with open(self._meta_file(), "r", encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}

    def _save_meta(self):
        if not self._meta_dirty or not self._meta_enabled():
            return False
        try:
            path = self._meta_file()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            merged = self._load_meta()
            merged[self._meta_serial] = self._meta
            tmp = "%s.%d.tmp" % (path, os.getpid())
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(merged, f, ensure_ascii=False, indent=1)
            os.replace(tmp, path)
            self._meta_all = merged
            self._meta_dirty = False
            return True
        except Exception:
            return False

    def _bind_meta(self, serial):
        self._meta_serial = "" if (not serial or serial == "default") else serial
        if not self._meta_enabled():
            self._meta = {}
            return
        self._meta_all = self._load_meta()
        self._meta = self._meta_all.setdefault(self._meta_serial, {})
        self._meta_dirty = False

    def _meta_record_progress(self, tower, prog, log=None):
        """缓存本地图底部进度；进度数字变化 → 标记该塔记录过期（下次兜底扫）。"""
        tk = self._tower_key(tower)
        if not tk or not prog or not self._meta_enabled():
            return
        m = self._meta.setdefault(tk, {})
        old_cur, old_total = m.get("cur"), m.get("total")
        m["progress"] = prog.get("raw", "")
        m["cur"] = int(prog.get("cur", 0))
        m["total"] = int(prog.get("total", 0))
        m["full"] = bool(prog.get("full"))
        m["progress_ts"] = time.time()
        changed = (old_cur is not None and old_total is not None
                   and (old_cur, old_total) != (m["cur"], m["total"]))
        if changed:
            m["stale"] = True
        if changed or old_cur is None:
            try:
                log_f = log or (lambda s: None)
                log_f("星塔进度记录：%s ★ %s（%s）"
                      % (tk, m["progress"],
                         "较上次 %s/%s 变化 → 记录标为过期" % (old_cur, old_total)
                         if changed else "首次记录"))
            except Exception:
                pass
        self._meta_dirty = True
        self._save_meta()

    def _meta_mark_scanned(self, tower, log=None):
        tk = self._tower_key(tower)
        if not tk or not self._meta_enabled():
            return
        m = self._meta.setdefault(tk, {})
        m["scan_ts"] = time.time()
        m["last_full_scan"] = time.strftime("%Y-%m-%d %H:%M:%S")
        m["stale"] = False
        self._meta_dirty = True
        self._save_meta()

    def _meta_mark_stale(self, tower):
        tk = self._tower_key(tower)
        if not tk or not self._meta_enabled():
            return
        m = self._meta.setdefault(tk, {})
        m["stale"] = True
        self._meta_dirty = True
        self._save_meta()

    @staticmethod
    def _parse_progress_text(text):
        """OCR 文本 → {raw, cur, total, full}；支持 `100%` 与 `57/60`。"""
        t = StarTowerTask._norm_num(str(text or ""))
        m = re.search(r"(?<!\d)(\d{1,3})\s*/\s*(\d{1,3})(?!\d)", t)
        if m:
            cur, total = int(m.group(1)), int(m.group(2))
            if total > 0 and 0 <= cur <= total:
                return {"raw": "%d/%d" % (cur, total), "cur": cur,
                        "total": total, "full": cur >= total}
        m = re.search(r"(?<!\d)(\d{1,3})\s*%", t)
        if m:
            pct = int(m.group(1))
            if 0 <= pct <= 100:
                return {"raw": "%d%%" % pct, "cur": pct,
                        "total": 100, "full": pct >= 100}
        return None

    def _read_progress(self, img, its=None):
        """OCR 地图底部星级进度（★ 100% / ★ 57/60）；读不出返回 None。"""
        if img is None:
            return None
        try:
            its_p = self._ocr(img, box=STAR_PROGRESS_BOX)
        except Exception:
            its_p = []
        for it in its_p or []:
            r = self._parse_progress_text(it.get("text"))
            if r:
                return r
        joined = "".join(str(it.get("text") or "") for it in (its_p or []))
        return self._parse_progress_text(joined)

    def _record_candidates(self, tk, all_200):
        """按该账号该塔的星级记录生成补星候选（3 星层/200 层不在此列）。"""
        rec = self._stars.get(tk) or {}
        out = []
        for fs, stars in rec.items():
            try:
                fl = int(fs)
                g = int(stars)
            except Exception:
                continue
            if fl <= 0 or fl == 200 or g >= 3 or g < 0:
                continue
            c = {"floor": fl, "cx": 0.0, "cy": 0.0, "tower": tk,
                 "state": "open", "gold": g, "dark": 0, "from_record": True}
            c["prio"] = self._cand_class(c, all_200)
            out.append(c)
        out.sort(key=lambda x: (x["prio"], x["floor"] if all_200 else -x["floor"]))
        return out

    def _tower_needs_scan(self, tk, prog, rec, cands):
        """哪些情况不能用记录直接选层、必须兜底扫整塔。"""
        if not prog:
            return True                                   # 底部进度读不出
        if len(rec or {}) < STAR_META_MIN_FLOORS:
            return True                                   # 记录不足
        m = self._meta.get(tk) or {}
        if m.get("stale"):
            return True                                   # 打完一场/进度变化/记录可疑
        try:
            ts = float(m.get("scan_ts") or 0)
        except Exception:
            ts = 0.0
        if ts <= 0 or time.time() - ts > STAR_META_SCAN_MAX_HOURS * 3600:
            return True                                   # 从未完整扫过或过了定时兜底
        if not prog.get("full") and not cands:
            return True                                   # 未满星但记录里无候选 → 记录不全
        return False

    @staticmethod
    def _node_stars(nd):
        """节点状态 → 星数 0/1/2/3；locked/unknown 返回 None（不记）。"""
        st = nd.get("state")
        if st == "full":
            return 3
        if st == "open":
            try:
                return max(0, min(2, int(nd.get("gold") or 0)))
            except Exception:
                return 0
        return None

    def _record_stars(self, tower, nodes):
        """把本屏识别到的每层星级写入当前账号记录（仅变更标脏，扫描结束统一落盘）。"""
        tk = self._tower_key(tower)
        if not tk or not nodes:
            return
        for nd in nodes:
            fl = nd.get("floor")
            stars = self._node_stars(nd)
            if stars is None or not fl:
                continue
            tk = self._tower_key(nd.get("tower") or tower)
            if not tk:
                continue
            rec = self._stars.setdefault(tk, {})
            key = str(int(fl))
            old = rec.get(key)
            # ★ 2026-12-25：地图星级只允许「首次记录 / 升级」，绝不把已记录的星级往下改。
            #   地图是粗略识别（ROI 偏移会少数一颗金星），实测把铁匠塔200/月遮塔200 的
            #   3 星反复改成 2 星 → _tower_is_all_full 一直 False → 满星塔每轮又去逐屏
            #   找补星、刷200层永远轮不到（一天 31 轮失败）。精确星级由预览页
            #   _record_detail_stars 覆盖写入。
            if old is None or stars > old:
                rec[key] = stars
                self._stars_dirty = True

    def _record_detail_stars(self, dev, tower, floor, stars, log=None):
        """点进关卡预览页后，把该账号该层的详细星级（0/1/2/3）写入记录并落盘。

        ★ 2026-12-25 用户：「点进关卡然后详细记录星级，每个账号独立记录」。
          地图扫描只能看到当前屏节点；预览页金星数是逐层精确值，点进即记。
        """
        self._bind_stars(dev)
        tk = self._tower_key(tower)
        try:
            fl = int(floor)
            st = int(stars)
        except Exception:
            return False
        if not tk or fl <= 0 or not (0 <= st <= 3):
            return False
        rec = self._stars.setdefault(tk, {})
        key = str(fl)
        old = rec.get(key)
        if old == st:
            return False
        rec[key] = st
        self._stars_dirty = True
        self._save_stars()
        if log:
            log("星级记录：%s 第%d层 %s星 → %d星（账号 %s）"
                % (tk, fl, "未记" if old is None else str(old), st, self._stars_serial))
        return True

    def _tower_is_all_full(self, tower):
        """当前账号该塔是否已全满（200 层 3 星且已记录层全部 3 星）→ 跳过逐屏补星扫描。"""
        tk = self._tower_key(tower)
        if not tk:
            return False
        rec = self._stars.get(tk) or {}
        if len(rec) < 10 or rec.get("200") != 3:
            return False
        return all(v == 3 for v in rec.values())

    def _scan_to_200_fast(self, dev, log, tower, its):
        """全满塔快速路径：不逐屏扫描补星，直接滑到顶定位 200 层刷。"""
        info = {"tower": tower, "cand": None, "all_cands": [], "nodes": {},
                "floor200": None, "at_top": True}
        img = dev.cap()
        stall = 0
        for _ in range(32):
            nxt = self._map_scroll(dev, log, "down", "全满塔滑到顶刷200",
                                   pre_its=its, pre_state="map")
            if nxt is None:
                break
            its = getattr(self, "_last_map_its", None) or self._ocr(nxt)
            if getattr(self, "_last_map_state", "map") != "map":
                break
            if not getattr(self, "_last_scroll_moved", True):
                stall += 1
                if stall >= 2:
                    break
            else:
                stall = 0
            img = nxt
        its = its or self._ocr(img)
        for l in self._labels(its):
            if l["floor"] != 200 or l["cy"] > 0.93:
                continue
            f2 = {"floor": 200, "cx": l["cx"], "cy": l["cy"],
                  "tower": l["tower"] or tower, "state": "full",
                  "gold": 3, "dark": 0,
                  "in_band": NODE_CY_BAND[0] <= l["cy"] <= NODE_CY_BAND[1]}
            info["floor200"] = f2
            if f2["in_band"]:
                c = dict(f2)
                c["prio"] = 2
                c["farm"] = True
                info["cand"] = c
            break
        log("星级记录：%s 全满（200层满星）→ 跳过逐屏补星扫描，直接刷200层" % tower)
        return info

    def _all_towers_at_200(self):
        """四座塔是否都已开放/通关 200 层（决定补星策略）。"""
        m = self._state.get("200") or {}
        return all(m.get(tk) in ("open", "full") for tk in LINEUP)

    def _record_fail(self, c, why, log, dev=None):
        """把失败关卡 (塔,层) 累计写入 data/star_tower_state.json。"""
        if self._fail_recorded:
            return
        if not c:
            return
        tk = self._tower_key(c.get("tower")) or str(c.get("tower") or "?")
        try:
            fl = int(c.get("floor") or 0)
        except Exception:
            return
        if fl <= 0:
            return
        rec = self._state.setdefault("failed", {}).setdefault(tk, {})
        e = rec.get(str(fl)) or {"count": 0}
        e["count"] = int(e.get("count", 0)) + 1
        e["last"] = time.strftime("%Y-%m-%d %H:%M")
        e["why"] = str(why or "")
        rec[str(fl)] = e
        self._save_state()
        self._fail_recorded = True
        log("收集失败关卡：%s第%d层（%s，累计 %d 次）" % (tk, fl, why or "战斗失败", e["count"]))
        # ★ 2026-12-24 用户：星塔失败这类「步骤与预期不一致」要连上下文一起收集
        if dev is not None:
            try:
                dev.note_issue(
                    "星塔失败关卡", "%s第%d层 %s（累计 %d 次）" % (tk, fl, why or "战斗失败", e["count"]),
                    extra={"tower": tk, "floor": fl, "why": str(why or ""), "count": e["count"],
                           "gold": int(c.get("gold") or 0), "dark": int(c.get("dark") or 0)},
                    tag="星塔失败-%s-%d" % (tk, fl))
            except Exception:
                pass

    @staticmethod
    def _cand_class(c, all_200):
        """候选优先级（数字越小越优先）：
        未全塔到200 → 0金星（没打过的新关）> 2星 > 1星；
        全塔已到200 → 2星（补两星）> 1星 > 0星。同级按最低层。"""
        try:
            g = int(c.get("gold") or 0)
        except Exception:
            g = 0
        if all_200:
            return 0 if g == 2 else (1 if g == 1 else 2)
        return 0 if g == 0 else (1 if g == 2 else 2)

    # ---------------- 基础 helpers ----------------
    @staticmethod
    def _ocr(img, box=None, scale=1.0):
        try:
            return ocr.read_text(img, box, scale=scale)
        except Exception:
            return []

    @staticmethod
    def _txt(its):
        return "".join(it["text"] for it in (its or []))

    @staticmethod
    def _has(its, words, box=None):
        for it in its or []:
            t = it["text"]
            if box is not None and not (box[0] <= it["cx"] <= box[2] and box[1] <= it["cy"] <= box[3]):
                continue
            for w in words:
                if w in t:
                    return it
        return None

    def _edges(self):
        if self._e_dark is None:
            def mk(name):
                im = V.load_tpl(name)
                if im is None:
                    return None
                return cv2.Canny(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY), 30, 90)
            self._e_dark = mk(TPL["star_dark"])
            self._e_gold = mk(TPL["star_gold"])
        return self._e_dark, self._e_gold

    @staticmethod
    def _norm_num(t):
        return (t.replace("O", "0").replace("o", "0").replace("I", "1")
                .replace("l", "1").replace("|", "1"))

    def _labels(self, its):
        out = []
        for it in its or []:
            t = self._norm_num(it["text"].strip())
            m = LABEL_RE.match(t) or LABEL_LOOSE_RE.match(t)
            if m and 1 <= int(m.group(2)) <= 200:
                out.append({"tower": m.group(1), "floor": int(m.group(2)),
                            "cx": it["cx"], "cy": it["cy"], "text": it["text"]})
        return out

    # ---------------- 界面识别 ----------------
    def _on_adv(self, its):
        n = 0
        for it in its or []:
            if it["cy"] < 0.88:
                continue
            t = it["text"]
            for w in ("大事记", "全新模式", "全新扭蛋", "赛季", "成长", "特别收录"):
                if w in t:
                    n += 1
                    break
        hdr = any("冒险" in it["text"] and it["cy"] < 0.12 and it["cx"] < 0.22 for it in (its or []))
        return n >= 2 or (hdr and n >= 1)

    def _on_tower_select(self, its):
        if self._has(its, ["请选择塔"]):
            return True
        labs = self._labels(its)
        towers = {l["tower"] for l in labs if l["cy"] > 0.25}
        hdr = any(it["text"].strip() == "共鸣星星塔" and it["cy"] < 0.10 for it in (its or []))
        return hdr and len(towers) >= 2

    def _on_tower_page(self, img, its=None):
        its = its if its is not None else self._ocr(img)
        hdr = any("共鸣星星塔" in it["text"] and it["cy"] < 0.10 for it in its)
        season = any("星星塔季" in it["text"] for it in its)
        p = V.find_tpl_pos(img, TPL["challenge"], BOX["challenge"], 0.85)
        if p["score"] >= 0.85:
            return True
        return bool(hdr and season and self._has(its, ["挑战"], BOX["challenge"]))

    def _on_map(self, img, its=None):
        its = its if its is not None else self._ocr(img)
        hdr = any("共鸣星星塔" in it["text"] and it["cy"] < 0.10 for it in its)
        bottom = self._has(its, ["交换所", "前往王国"], [0.0, 0.88, 1.0, 1.0])
        labs = self._labels(its)
        return bool(bottom and (hdr or len(labs) >= 2))

    def _on_team(self, img, its=None):
        its = its if its is not None else self._ocr(img)
        p = V.find_tpl_pos(img, TPL["start"], BOX["start"], 0.85)
        if p["score"] >= 0.85:
            return True
        w = self._has(its, ["战斗开始"], BOX["start"])
        team = self._has(its, ["队伍设置", "已组队饼干数量"])
        return bool(w and team)

    def _on_preview(self, img, its=None):
        its = its if its is not None else self._ocr(img)
        if self._on_team(img, its):
            return False
        p = V.find_tpl_pos(img, TPL["prep"], BOX["prep"], 0.85)
        w = self._has(its, ["准备战斗"], BOX["prep"])
        return bool(p["score"] >= 0.85 or w)

    def _on_synergy(self, img, its=None):
        its = its if its is not None else self._ocr(img)
        title = any(it["text"].strip() == "属性共鸣" and it["cy"] < 0.18 for it in its)
        if title and self._has(its, ["目前组合", "共鸣效果", "套用", "共鸣类型"]):
            return True
        return any("目前组合" in it["text"] for it in its)

    def _in_star_ui(self, img):
        if img is None:
            return False
        its = self._ocr(img)
        s = self._txt(its)
        if "共鸣星星塔" in s or "请选择塔" in s or "属性共鸣" in s:
            return True
        if "战斗开始" in s and ("队伍设置" in s or "已组队饼干数量" in s):
            return True
        if "达成星星任务" in s and "奖励信息" in s:
            return True
        return False

    @staticmethod
    def _overlay_kind(its):
        for it in its or []:
            t = it["text"]
            if "达成星星任务" in t and 0.18 < it["cy"] < 0.42:
                return "star"
            if "属性强化" in t and it["cy"] < 0.18:
                return "attr"
        return ""

    @staticmethod
    def _find_leave(its):
        for it in its or []:
            t = it["text"].strip()
            # ★ 2026-12-20 实机：失败结算页「离开」按钮在最右（cx≈0.915），
            #   原上限 0.90 把它漏掉 → 结算页判 unknown 停手（雪原塔100层失败页）。
            #   放宽到 < 0.99，下限不变（按钮在右侧）。
            if t in ("离开", "离开！", "离开!") and it["cy"] > 0.84 and 0.55 < it["cx"] < 0.99:
                return it
        return None

    def _on_result(self, its):
        """结算页：整排有「离开」+ 旁边「前往王国/再一次/下一层/胜利」等。"""
        if not self._find_leave(its):
            return False
        return bool(self._has(its, ["前往王国", "再一次", "下一层", "下一關", "下一关", "胜利"]))

    def _in_battle(self, img):
        its = self._ocr(img, [0.0, 0.68, 0.24, 0.99])
        if self._has(its, ["自动战斗"]):
            return True
        for it in self._ocr(img, [0.30, 0.0, 0.70, 0.14]):
            if re.search(r"\d{1,2}\s*[:：]\s*\d{2}", it["text"]):
                return True
        return False

    def _warn_open(self, its, img=None):
        if self._has(its, ["未装载配料", "未装配料", "确定要开始战斗", "未安装配料"]):
            return True
        if img is not None and V.find_tpl(img, "arena_warn.png", [0.34, 0.24, 0.66, 0.44], 0.80) >= 0.80:
            return True
        return False

    def _on_team_confirm(self, its):
        """★ 2026-12-20 用户：上 4 个饼干的关卡点「战斗开始」会弹
        「队伍设置确认 / 队伍还可以部署更多饼干，确定要直接开始吗？」→ 点「开始」。
        不加这个判断会被 _classify 当成 team 反复点「战斗开始」或判 unknown 卡死。"""
        s = self._txt(its)
        return ("队伍设置确认" in s or "队伍还可以部署更多饼干" in s
                or "确定要直接开始" in s)

    # ---------------- 自动配阵容（雪原药草师塔 指定层） ----------------
    @staticmethod
    def _on_team_setup(its):
        """队伍设定页：「队伍设定」+「全部解除」/「配料&脆饼设定」."""
        s = StarTowerTask._txt(its)
        return ("队伍设定" in s and ("全部解除" in s or "配料&脆饼设定" in s)) \
            or "队伍设定" == s.strip()

    @staticmethod
    def _on_treasure_pick(its):
        """装备宝物弹窗：「装备宝物」。"""
        return "装备宝物" in StarTowerTask._txt(its)

    @staticmethod
    def _on_cookie_search(its):
        """队伍设定页的「搜寻」态：输入框占位文字 或 左下「上一页」按钮。
        ★ 2026-12-21 实机：输入了饼干名后占位文字被替换掉，只剩「上一页」，
          原来只认占位文字 → 判成 team_setup → 安全闸拦下输入/点结果卡。"""
        s = StarTowerTask._txt(its)
        if "请输入欲搜寻" in s or "欲搜寻的饼干名字" in s:
            return True
        if "上一页" in s and ("队伍设定" in s or "全部解除" in s):
            return True
        return False

    @staticmethod
    def _bought_out_open(its):
        s = StarTowerTask._txt(its)
        return ("购买完所有" in s or "已购买完" in s or "等候明天" in s
                or "次数已用完" in s or "次数已全部用完" in s)

    def _classify(self, img, its=None):
        """识别当前界面 → 状态字符串（见 STATE_CN）。识别不出返回 "unknown"。"""
        if img is None:
            return "none"
        its = its if its is not None else self._ocr(img)
        if self._in_battle(img):
            return "battle"
        if self._warn_open(its, img):
            return "warn"
        if self._bought_out_open(its):
            return "buyout"
        if self._on_synergy(img, its):
            return "synergy"
        if self._on_team_confirm(its):
            return "team_confirm"
        if self._on_cookie_search(its):
            return "cookie_search"
        if self._on_treasure_pick(its):
            return "treasure_pick"
        if self._on_team_setup(its):
            return "team_setup"
        if self._on_team(img, its):
            return "team"
        if self._overlay_kind(its):
            return "overlay"
        if self._on_result(its):
            return "result"
        if self._on_map(img, its):
            return "map"
        if self._on_preview(img, its):
            return "preview"
        if self._on_tower_page(img, its):
            return "tower_page"
        if self._on_tower_select(its):
            return "tower_select"
        if self._on_adv(its):
            return "adv"
        try:
            if nav.in_main(img):
                return "main"
        except Exception:
            pass
        return "unknown"

    # ---------------- 安全闸 ----------------
    def _safety_stop(self, dev, msg):
        try:
            dev.log("安全闸：" + msg + " → 不点击，停手")
        except Exception:
            pass
        try:
            dev.save_fail_shot("star_tower_safety_stop")
        except Exception:
            pass

    def _tap_once(self, dev, x, y, src):
        """只点一次（替代 dev.tap）：socket 单次发送；发送失败也不再用子进程/重连补点，
        避免同一坐标被点两次（实测重复点会把弹窗关闭后的下一层按钮/货币栏误点开）。"""
        try:
            dev.claim(x, y, src)
        except Exception:
            pass
        try:
            dev.log("点击 %s @(%.3f,%.3f)" % (src or "固定点", x, y))
        except Exception:
            pass
        w, h = int(getattr(dev, "w", 1920) or 1920), int(getattr(dev, "h", 1080) or 1080)
        px, py = int(round(x * w)), int(round(y * h))
        adb = getattr(dev, "adb", None)
        ok = False
        used_sock = False
        if adb is None:
            # 测试用假设备（没有 adb 层）→ 走 dev.tap 记录
            try:
                dev.tap(x, y, src)
                ok = True
            except Exception:
                ok = False
            return ok
        try:
            sock = getattr(adb, "_sock", None)
            if (sock is not None and getattr(adb, "_sock_ok", False)
                    and getattr(adb, "_sock_miss", 0) < 6):
                used_sock = True
                good, _ = sock.shell("input tap %d %d" % (px, py), 8)
                ok = bool(good)
        except Exception:
            ok = False
        if not used_sock and adb is not None:
            try:
                ok = bool(adb.tap_px(px, py))
            except Exception:
                ok = False
        try:
            dev.invalidate()
        except Exception:
            pass
        if not ok:
            try:
                dev.log("点击命令未确认送达（不重复点，交由后续画面判断）")
            except Exception:
                pass
        return ok

    def _gtap(self, dev, x, y, src, why, allow, img=None, its=None):
        """带安全闸的点击：只有当前界面属于 allow 才点，否则记日志停手返回 False。"""
        if img is None:
            img = dev.cap()
        if img is None:
            self._safety_stop(dev, "想点「%s」但截不到画面" % why)
            return False
        st = self._classify(img, its)
        if st not in allow:
            self._safety_stop(dev, "想点「%s」但当前界面是「%s」，不在预期[%s]"
                              % (why, STATE_CN.get(st, st), "/".join(STATE_CN.get(a, a) for a in allow)))
            return False
        if not (0.0 < x < 1.0 and 0.0 < y < 1.0):
            self._safety_stop(dev, "想点「%s」但坐标越界 (%.3f,%.3f)" % (why, x, y))
            return False
        # 右上角货币/钻石栏区域（编队页点这里会开商城）一律禁止点
        if x > 0.74 and y < 0.13:
            self._safety_stop(dev, "想点「%s」@(%.3f,%.3f) 位于右上角货币栏，禁止点击" % (why, x, y))
            return False
        self._tap_once(dev, x, y, src)
        return True

    def _gswipe(self, dev, x1, y1, x2, y2, ms, why, allow, img=None, its=None):
        """带安全闸的滑动：只有当前界面属于 allow 才滑。"""
        if img is None:
            img = dev.cap()
        if img is None:
            self._safety_stop(dev, "想滑动「%s」但截不到画面" % why)
            return False
        st = self._classify(img, its)
        if st not in allow:
            self._safety_stop(dev, "想滑动「%s」但当前界面是「%s」，不在预期[%s]"
                              % (why, STATE_CN.get(st, st), "/".join(STATE_CN.get(a, a) for a in allow)))
            return False
        dev.swipe(x1, y1, x2, y2, ms)
        return True

    # ---------------- 数值读取 ----------------
    def _read_tickets(self, img):
        """顶部星塔票「6/12」→ 剩余张数；读不出返回 -1。"""
        for it in self._ocr(img, [0.48, 0.0, 0.80, 0.12]):
            m = TICKET_RE.search(it["text"])
            if not m:
                continue
            if it["cy"] > 0.115 or not (0.48 < it["cx"] < 0.80):
                continue
            left, total = int(m.group(1)), int(m.group(2))
            if 0 <= left <= 99 and 0 < total <= 99 and left <= total:
                return left
        return -1

    @staticmethod
    def _season_left(its):
        """解析「剩余时间20天17:25:20」→ 剩余秒数；读不出返回 None。"""
        for it in its or []:
            t = it["text"].replace(" ", "")
            if "剩余时间" not in t:
                continue
            m = TIME_RE.search(t)
            if not m:
                continue
            d = int(m.group("d") or 0)
            h, mi, sec = int(m.group("h")), int(m.group("m")), int(m.group("s") or 0)
            if d == 0 and h > 24:
                continue
            return d * 86400 + h * 3600 + mi * 60 + sec
        return None

    def _season_gate(self, its, log):
        """赛季时间到点 → 标记今日完成并返回 True。"""
        sl = self._season_left(its)
        if sl is None:
            return False
        if sl <= 0:
            log("共鸣星星塔赛季剩余时间已到 → 今日不再执行")
            self.completed_today = True
            return True
        if not self._season_logged:
            self._season_logged = True
            log("共鸣星星塔赛季剩余时间约 %d天%d小时" % (sl // 86400, (sl % 86400) // 3600))
        return False

    # ---------------- 地图扫描 ----------------
    @staticmethod
    def _tower_key(tower):
        """OCR 出来的塔名 → LINEUP 里的标准塔名（别名/包含匹配）；认不出返回 ""。"""
        t = str(tower or "").strip()
        if not t:
            return ""
        t = TOWER_ALIAS.get(t, t)
        if t in LINEUP:
            return t
        for k in LINEUP:
            if t in k or k in t:
                return k
        if t.endswith("塔") and len(t) >= 2:
            # 「雪原药草师塔」被 OCR 认成「雪原药革师塔」之类：按开头两字粗配
            for k in LINEUP:
                if t[:2] == k[:2]:
                    return k
        return ""

    def _lineup_cookies(self, tower, floor, idx=0):
        """取指定塔/层阵容（idx=0 第一套；月遮塔200层 idx=1 第二套）。无配置返回 None。"""
        tk = self._tower_key(tower)
        if not tk:
            return None
        try:
            fl = int(floor)
        except Exception:
            return None
        if tk == "月遮塔" and fl == 200 and int(idx) == 1:
            return YZ200_LINEUPS[1]
        return LINEUP.get(tk, {}).get(fl)

    def _star_state(self, gray, hsv, cx_px, cy_px, floor=0):
        """多点横向偏移 + 严格/宽松两级取最优 → (state, 金星数, 暗星斑块数)。

        ★ 2026-12-22 用户「用多点的识别尽量不要找不到」：
          OCR 中心可能因为右侧箭头塔名粘连而偏右约 110px（实测
          「雷电偃月刀塔第139层雪原药草师塔」），单 ROI 会漏判 locked → 一直上滑。
          先在中心及左右偏移用严格阈值找；找不到再用宽松阈值（月遮50层/雷电139层
          的暗星与羊皮纸底色对比更弱），暗星连通域加「绝对够暗」质量过滤，
          避免把羊皮纸装饰星/顶部货币栏当暗星。
        """
        h, w = gray.shape[:2]
        sx, sy = w / 1920.0, h / 1080.0
        # 星区压到顶部 HUD 里（y0 < 0.09h）→ 认不出，等滑到屏幕中间再判，别把货币栏当星
        y0 = int(cy_px + STAR_ROI_PX[1] * sy)
        if y0 < 0.09 * h:
            return "unknown", 0, 0
        # ★ 2026-12-25 用户「打满的塔刷200层没跑」根因：旧版在第一个偏移 dx=0 读到
        #   open(2金星) 就立刻 return，不再看其它偏移 —— OCR 文字框中心略偏时
        #   ROI 裁掉最左一颗星 → 3 金星满星关卡被误判成「2 星未满」→ 每轮都选它，
        #   点进预览页发现已满星退出，循环切塔 9 分钟失败（16416 白天 31 轮全失败）。
        #   现在所有偏移都评估：任一偏移看到 3 金星即 full；都没有 full 才取最优 open。
        rank = {"full": 3, "open": 2, "locked": 1, "unknown": 0}
        best = ("unknown", 0, 0)
        for relaxed in (False, True):
            for dx in (0, -55, 55, -110, 110):
                r = self._star_state_at(gray, hsv, cx_px + dx * sx, cy_px,
                                        sx, sy, relaxed=relaxed, floor=floor)
                if r[0] == "full":
                    return r
                if (rank[r[0]] > rank[best[0]]
                        or (r[0] == best[0] == "open" and r[1] > best[1])):
                    best = r
            # 严格档已看到 open（有金星/暗星）就不必再宽松档；严格档 locked/unknown
            # 才用宽松档补低对比暗星
            if best[0] == "open":
                break
        return best

    @staticmethod
    def _small_dark_stars(roi_g, diff):
        """200 层 Boss 专属：数小尺寸高对比暗星（17x18、灰度~65、差分~40）。

        普通暗星检测要求 24~56 宽高 / 面积 150~1200；200 层三颗暗星紧贴黑色犄角和
        深色阴影，通用阈值下要么连通域超上限、要么尺寸偏小被过滤 → 误判 locked。
        只在 floor==200 时启用，避免把普通未开启关卡误放行。
        """
        m = (diff > 20).astype("uint8")
        n, _lab, st, _cent = cv2.connectedComponentsWithStats(m)
        cnt = 0
        for i in range(1, n):
            a = int(st[i, cv2.CC_STAT_AREA])
            bw, bh = int(st[i, cv2.CC_STAT_WIDTH]), int(st[i, cv2.CC_STAT_HEIGHT])
            lx, ly = int(st[i, cv2.CC_STAT_LEFT]), int(st[i, cv2.CC_STAT_TOP])
            if STAR_200_SMALL_DARK_AREA[0] <= a <= STAR_200_SMALL_DARK_AREA[1] \
                    and STAR_200_SMALL_DARK_WH[0] <= bw <= STAR_200_SMALL_DARK_WH[1] \
                    and STAR_200_SMALL_DARK_WH[0] <= bh <= STAR_200_SMALL_DARK_WH[1]:
                patch = roi_g[ly:ly + bh, lx:lx + bw]
                dp = diff[ly:ly + bh, lx:lx + bw]
                if (float(patch.mean()) < STAR_200_SMALL_DARK_MEAN
                        and float(dp.mean()) >= STAR_200_SMALL_DARK_DIFF):
                    cnt += 1
        return cnt

    def _star_state_at(self, gray, hsv, cx_px, cy_px, sx=None, sy=None,
                       relaxed=False, floor=0):
        """单个 ROI 的星星状态判定；relaxed=True 用于低对比暗星。"""
        h, w = gray.shape[:2]
        sx = sx if sx is not None else w / 1920.0
        sy = sy if sy is not None else h / 1080.0
        x0, x1 = int(cx_px + STAR_ROI_PX[0] * sx), int(cx_px + STAR_ROI_PX[2] * sx)
        y0, y1 = int(cy_px + STAR_ROI_PX[1] * sy), int(cy_px + STAR_ROI_PX[3] * sy)
        if x0 < 0 or y0 < 0 or x1 > w or y1 > h or x1 - x0 < 20 or y1 - y0 < 20:
            return "unknown", 0, 0
        roi_g = gray[y0:y1, x0:x1]
        roi_s = hsv[y0:y1, x0:x1]
        # 金星：黄色连通域（实测金星面积 ~400，宽高 29~32；背景碎金点面积 ~100）
        gold = ((roi_s[:, :, 0] >= STAR_GOLD_HUE[0]) & (roi_s[:, :, 0] <= STAR_GOLD_HUE[1])
                & (roi_s[:, :, 1] > 140) & (roi_s[:, :, 2] > 170)).astype("uint8")
        n, _lab, st, _cent = cv2.connectedComponentsWithStats(gold)
        gold_n = 0
        for i in range(1, n):
            a = int(st[i, cv2.CC_STAT_AREA])
            bw, bh = int(st[i, cv2.CC_STAT_WIDTH]), int(st[i, cv2.CC_STAT_HEIGHT])
            if STAR_GOLD_MIN_PX <= a <= 900 \
                    and STAR_GOLD_WH[0] <= bw <= STAR_GOLD_WH[1] \
                    and STAR_GOLD_WH[0] <= bh <= STAR_GOLD_WH[1]:
                gold_n += 1
        if gold_n >= 3:
            return "full", gold_n, 0
        # 暗星：局部背景差分找 ~40x40 星形斑块；严格档先来，宽松档补低对比塔。
        #   质量过滤：真暗星块中位灰度 < 115 且局部差分中位 >= 7；
        #   羊皮纸装饰星实测灰度 119~151 / 差分 <= 6，不会误判成可打关卡。
        thr = 15 if relaxed else 30
        area = (150, 1200) if relaxed else (200, 900)
        wh = (24, 56) if relaxed else (28, 48)
        bg = cv2.medianBlur(roi_g, 41)
        diff = bg.astype("int16") - roi_g.astype("int16")
        m = (diff > thr).astype("uint8")
        n2, _lab2, st2, _cent2 = cv2.connectedComponentsWithStats(m)
        dark_n = 0
        for i in range(1, n2):
            a = int(st2[i, cv2.CC_STAT_AREA])
            bw, bh = int(st2[i, cv2.CC_STAT_WIDTH]), int(st2[i, cv2.CC_STAT_HEIGHT])
            lx, ly = int(st2[i, cv2.CC_STAT_LEFT]), int(st2[i, cv2.CC_STAT_TOP])
            if area[0] <= a <= area[1] and wh[0] <= bw <= wh[1] and wh[0] <= bh <= wh[1]:
                patch = roi_g[ly:ly + bh, lx:lx + bw]
                dp = diff[ly:ly + bh, lx:lx + bw]
                if float(patch.mean()) < 115 and float(dp.mean()) >= 7:
                    dark_n += 1
        if gold_n >= 3:
            return "full", gold_n, dark_n
        if int(floor or 0) == 200:
            # ★ 2026-12-27：200 层是终局 Boss 节点，OCR 读到标签即已开放；
            #   3 颗暗星（未打过）与黑角粘连，通用暗星检测会漏 → 一律按可打开放，
            #   金星数照实记录（0/1/2 星），由 _cand_class 决定优先级。
            sd = self._small_dark_stars(roi_g, diff)
            return "open", gold_n, max(dark_n, sd)
        if gold_n >= 1 or dark_n >= DARK_STAR_MIN_N:
            return "open", gold_n, dark_n
        return "locked", gold_n, dark_n

    @staticmethod
    def _detail_gold_stars(img):
        """关卡预览/详情页左侧金星数（>=3 = 已满三星，别点「准备战斗」）。

        ★ 2026-12-22 用户：曾点进「雪原药草师塔第65层」这种已经三颗金星打完的关卡。
          进预览页后先数左侧大金星：3 金星直接退回；2 金星/1 金星/0 金星（缺一两个或
          三暗星新关）都可以打。实测 65层=3、77层=2、100层=0。
        """
        if img is None:
            return 0
        h, w = img.shape[:2]
        x0, x1 = int(STAR_DETAIL_BOX[0] * w), int(STAR_DETAIL_BOX[2] * w)
        y0, y1 = int(STAR_DETAIL_BOX[1] * h), int(STAR_DETAIL_BOX[3] * h)
        if x1 <= x0 or y1 <= y0:
            return 0
        roi = cv2.cvtColor(img[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
        gold = ((roi[:, :, 0] >= STAR_GOLD_HUE[0]) & (roi[:, :, 0] <= STAR_GOLD_HUE[1])
                & (roi[:, :, 1] > 140) & (roi[:, :, 2] > 170)).astype("uint8")
        n, _lab, st, _cent = cv2.connectedComponentsWithStats(gold)
        cnt = 0
        for i in range(1, n):
            a = int(st[i, cv2.CC_STAT_AREA])
            bw, bh = int(st[i, cv2.CC_STAT_WIDTH]), int(st[i, cv2.CC_STAT_HEIGHT])
            if STAR_DETAIL_AREA[0] <= a <= STAR_DETAIL_AREA[1] \
                    and STAR_DETAIL_WH[0] <= bw <= STAR_DETAIL_WH[1] \
                    and STAR_DETAIL_WH[0] <= bh <= STAR_DETAIL_WH[1]:
                cnt += 1
        return cnt

    def _header_tower(self, its):
        for it in its or []:
            t = it["text"].strip()
            if (0.07 <= it["cy"] <= 0.17 and it["cx"] < 0.32 and t.endswith("塔")
                    and "第" not in t and t != "共鸣星星塔"):
                return t
        return ""

    def _scan_nodes(self, img, its=None):
        """识别当前屏所有能判定星级的关卡节点 → (塔名, 节点列表)。"""
        its = its if its is not None else self._ocr(img)
        tower = self._header_tower(its)
        labs = [l for l in self._labels(its) if l["cy"] < 0.93]
        if not tower and labs:
            tower = labs[0]["tower"]
        h, w = img.shape[:2]
        gray = hsv = None
        nodes = []
        for l in labs:
            if gray is None:
                gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
                hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
            state, gn, dn = self._star_state(gray, hsv, l["cx"] * w, l["cy"] * h,
                                             floor=l["floor"])
            if state == "unknown":
                continue      # 贴边没完整入屏的节点不算候选（也不能当锁定）
            tk = l["tower"] or tower
            tk_n = self._tower_key(tk) or tk
            rec_stars = None
            try:
                rec_stars = (self._stars.get(tk_n) or {}).get(str(l["floor"]))
            except Exception:
                rec_stars = None
            # 预览页复核过三星已满 / 星级记录已是 3 星 → 本轮不再当补星候选
            if state != "full" and ((tk, l["floor"]) in getattr(self, "_full_seen", ())
                                    or (tk_n, l["floor"]) in getattr(self, "_full_seen", ())
                                    or rec_stars == 3):
                state = "full"   # 预览页复核过三星已满 → 本轮不再点
            nodes.append({"floor": l["floor"], "cx": l["cx"], "cy": l["cy"],
                          "tower": tk, "state": state,
                          "gold": gn, "dark": dn})
        return tower, nodes

    def _scan_map(self, img, its=None):
        """返回 (塔名, 未满三星的可重打候选列表, 本屏可见关卡数)。

        候选 = 已开启但没满三星（头顶有星、不是 3 金星）；
        头顶没星的未开启关卡（locked）不会进候选。
        """
        tower, nodes = self._scan_nodes(img, its)
        cands = [n for n in nodes if n["state"] == "open"
                 and NODE_CY_BAND[0] <= n["cy"] <= NODE_CY_BAND[1]]
        return tower, cands, len(nodes)

    @staticmethod
    def _map_sig(img):
        g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        return cv2.resize(g, (96, 54)).astype("float32")

    def _map_scroll(self, dev, log, direction, why="地图滑动", min_diff=2.5, retries=3,
                    pre_its=None, pre_state=None):
        """地图上下滑一格：up=手指往上拖（看更低层/第1层方向），
        down=手指往下拖（看更高层）。返回滑动后的截图；出错/离开地图返回 None。

        ★ 2026-12-23 铁匠塔109层漏识别根因：双实例同时跑时偶尔一次 swipe 没生效
          （截图信号几乎没变），原调用方把它当作「已经到底/到顶」直接 break，
          导致从半山腰就开始往上扫，低层的未满三星关卡（如铁匠塔109）整段被跳过。
          现在滑动后校验画面确实移动了；没动就自动补滑（最多 retries 次），
          并把是否真正移动记在 self._last_scroll_moved，交由 _scan_tower 连续多次
          滑不动才判定到达边界，绝不因单次失效提前结束整塔扫描。
        ★ 2026-12-24 提速：同一帧的 OCR 结果通过 pre_its / self._last_map_its 复用
          （旧版每滑一屏对同一帧做 4 次全屏 OCR）；滑动后不再固定睡 1.1/1.5s，
          改为 0.22s 轮询「画面已移动且停稳」立即返回，动画一停就 OCR。
          安全闸 _gswipe 与移动校验均保留，不降低识别可靠性。
        """
        self._last_scroll_moved = False
        self._last_map_its = None
        self._last_map_state = ""
        if direction == "up":
            x1, y1, x2, y2 = 0.50, 0.68, 0.50, 0.40
        else:
            x1, y1, x2, y2 = 0.50, 0.36, 0.50, 0.64
        pre = dev.cap()
        if pre is None:
            return None
        st = pre_state or self._classify(pre, pre_its)
        if st != "map":
            return None
        s0 = self._map_sig(pre)
        cur = None
        for attempt in range(retries):
            if not self._gswipe(dev, x1, y1, x2, y2, 650, why, ("map",),
                                img=pre, its=pre_its):
                return None
            # 等动画启动并停稳：先见画面移动（>=min_diff），再连续两帧基本不变（<0.8）
            prev = s0
            moved = False
            stable = 0
            cur = None
            for _ in range(5):
                dev.sleep(0.22)
                cur = dev.cap()
                if cur is None:
                    return None
                sig = self._map_sig(cur)
                if float(abs(sig - s0).mean()) >= min_diff:
                    moved = True
                if moved and float(abs(sig - prev).mean()) < 0.8:
                    stable += 1
                    if stable >= 1:
                        break
                prev = sig
            diff = float(abs(self._map_sig(cur) - s0).mean())
            cur_its = self._ocr(cur)
            cur_st = self._classify(cur, cur_its)
            if cur_st != "map":
                if nav.dismiss_net_dialog(dev, cur, log):
                    dev.sleep(0.8)
                    cur = dev.cap()
                    if cur is None:
                        return None
                    cur_its = self._ocr(cur)
                    cur_st = self._classify(cur, cur_its)
            self._last_map_its = cur_its
            self._last_map_state = cur_st
            if diff >= min_diff:
                self._last_scroll_moved = True
                return cur
            # 这一下没把地图拖动（负载卡顿/动画未开始）→ 用当前帧与 OCR 重试
            pre, s0, pre_its = cur, self._map_sig(cur), cur_its
        return cur

    def _scan_tower(self, dev, log, max_swipes=32):
        """当前塔地图：先滑到最底部，再**从下往上**逐屏找未满三星的已开启关卡。

        ★ 2026-12-21 用户：
          - 每个塔从最下面往上查找；
          - 头顶没星的未开启关卡不能点（_star_state 判 locked 直接忽略）；
          - 有未满三星（最右星没亮）的关卡就重打（从下往上第一个即最低层）；
          - 整塔都没有未满三星才算扫完 → 再看 200 层是否已开放（重复刷 200）。
        返回 info = {"tower","cand","nodes","floor200","at_top"}。
        （旧逻辑一屏没认到就切塔 → 现在必须整塔从下往上扫完才切。）
        """
        info = {"tower": "", "cand": None, "all_cands": [], "nodes": {},
                "floor200": None, "at_top": False}
        self._bind_stars(dev)
        all_200 = self._all_towers_at_200()
        img = dev.cap()
        if img is None:
            return info
        # ★ 2026-12-24：首屏 OCR 一次，后面每屏复用 _map_scroll 缓存的 OCR 结果
        its = self._ocr(img)
        st = self._classify(img, its)
        if st != "map":
            return info
        # 当前账号该塔星级记录已全满 → 不再逐屏滑下去找补星，直接滑到顶刷 200
        tk_now = self._header_tower(its)
        if self._tower_is_all_full(tk_now):
            return self._scan_to_200_fast(dev, log, tk_now, its)
        # 1) 先滑到最底部（第 1 层方向）：连续 2 次「补滑后仍完全滑不动」才算到底
        stall = 0
        for _ in range(max_swipes):
            nxt = self._map_scroll(dev, log, "up", "地图滑到最底部",
                                   pre_its=its, pre_state="map")
            if nxt is None:
                break
            img = nxt
            its = getattr(self, "_last_map_its", None) or self._ocr(img)
            if getattr(self, "_last_map_state", "map") != "map":
                break
            if not getattr(self, "_last_scroll_moved", True):
                stall += 1
                if stall >= 2:
                    break
            else:
                stall = 0
        else:
            log("地图滑到最底部达到滑动上限，按当前位置开始扫描")
        # 2) 从下往上逐屏扫描，第一个未满三星关卡即目标
        stall = 0
        for _step in range(max_swipes):
            st = self._classify(img, its)
            if st != "map":
                if st == "unknown" and nav.dismiss_net_dialog(dev, img, log):
                    dev.sleep(0.8)
                    img2 = dev.cap()
                    if img2 is not None:
                        img = img2
                        its = self._ocr(img)
                        continue
                log("扫描关卡地图时界面变成「%s」→ 停止本塔扫描" % STATE_CN.get(st, st))
                break
            tower, nodes = self._scan_nodes(img, its)
            self._record_stars(tower, nodes)
            if tower:
                info["tower"] = tower
            for nd in nodes:
                if not nd.get("tower") and info["tower"]:
                    nd["tower"] = info["tower"]
                info["nodes"][nd["floor"]] = nd
            opens = [nd for nd in nodes if nd["state"] == "open"
                     and NODE_CY_BAND[0] <= nd["cy"] <= NODE_CY_BAND[1]]
            for nd in opens:
                if not nd.get("tower"):
                    nd["tower"] = info["tower"]
                nd["prio"] = self._cand_class(nd, all_200)
                old = next((x for x in info["all_cands"] if x["floor"] == nd["floor"]), None)
                if old is None:
                    info["all_cands"].append(nd)
                elif nd["prio"] < old["prio"]:
                    info["all_cands"][info["all_cands"].index(old)] = nd
            # 本塔最优 = 优先级最高；未通关打最新层（同级高层优先），全到200补星按最低层
            if info["all_cands"]:
                best = min(info["all_cands"],
                           key=(lambda x: (x["prio"], x["floor"]) if all_200
                                else (x["prio"], -x["floor"])))
                info["cand"] = best
            log("地图 %s 扫描第%d屏：可见 %d 个节点，未满三星 %s；当前最优=第%s层(prio%d)"
                % (info["tower"] or "?", _step + 1, len(nodes),
                   [x["floor"] for x in opens] or "无",
                   info["cand"]["floor"] if info["cand"] else "-",
                   info["cand"]["prio"] if info["cand"] else -1))
            # 找到最高优先档（未到200=0金星新关 / 全到200=2星补星）即可收工，不必扫到顶
            if info["cand"] and info["cand"]["prio"] == 0:
                c = info["cand"]
                log("地图 %s：找到%s关卡 第%d层（金星%d/暗星%d）"
                    % (info["tower"] or "?",
                       "2星补星" if all_200 else "没打过的新",
                       c["floor"], c["gold"], c["dark"]))
                self._save_stars()
                return info
            nxt = self._map_scroll(dev, log, "down", "地图往上滑（从下往上查找）",
                                   pre_its=its, pre_state="map")
            if nxt is None:
                info["at_top"] = True
                break
            its = getattr(self, "_last_map_its", None) or self._ocr(nxt)
            if getattr(self, "_last_map_state", "map") != "map":
                info["at_top"] = True
                break
            if not getattr(self, "_last_scroll_moved", True):
                stall += 1
                if stall >= 2:
                    info["at_top"] = True
                    break      # 连续两次补滑仍不动 → 真到顶了
            else:
                stall = 0
            img = nxt
        else:
            info["at_top"] = True
        # 3) 到顶都没有未满三星关卡 → 看 200 层（当前屏就是最顶部）
        if info["at_top"]:
            its = getattr(self, "_last_map_its", None) or self._ocr(img)
            for l in self._labels(its):
                if l["floor"] != 200 or l["cy"] > 0.93:
                    continue
                nd = info["nodes"].get(200)
                state = nd["state"] if nd else "unknown"
                if state in ("locked", "unknown"):
                    # 200 层标签已 OCR 命中即已开放，不因暗星漏判写 locked
                    state = "open"
                info["floor200"] = {
                    "floor": 200, "cx": l["cx"], "cy": l["cy"],
                    "tower": l["tower"] or info["tower"], "state": state,
                    "gold": nd.get("gold", 0) if nd else 0,
                    "dark": nd.get("dark", 0) if nd else 0,
                    "in_band": NODE_CY_BAND[0] <= l["cy"] <= NODE_CY_BAND[1],
                }
                break
        if info["at_top"]:
            self._update_200_state(info["tower"], info["floor200"], log)
        self._save_stars()
        return info

    def _goto_tower(self, dev, log, target):
        """右侧箭头切到指定塔（最多切 4 次）。已在目标塔返回 True。"""
        want = self._tower_key(target) or target
        for _ in range(4):
            img = dev.cap()
            if img is None:
                return False
            its = self._ocr(img)
            if self._classify(img, its) != "map":
                return False
            tower = self._header_tower(its)
            if not tower:
                tower, _nodes = self._scan_nodes(img, its)
            if self._tower_key(tower) == want:
                return True
            if not self._tap_next_tower(dev, log, tower):
                return False
            dev.sleep(1.2)
        return False

    def _only_200_left(self, tk, prog):
        """底部进度差 <=6 星、200 层未三星、且已记录 >=8 层 → 只剩 200 层没打。

        ★ 2026-12-27：实测 16448 四塔全 `★ 57/60`、200 层三颗暗星（未打），
          其余层三金星已满。57/60 本身就是「只差 200 层 3 星」的权威信号，
          可直接定 200 层，省掉四塔各 60 秒逐屏空扫。
        """
        rec = self._stars.get(tk) or {}
        if len(rec) < STAR_META_MIN_FLOORS or rec.get("200") == 3:
            return False
        # 低层还有已知未满星记录时，先按记录补星，不直接跳 200
        if any(int(k) != 200 and int(v) < 3 for k, v in rec.items()
               if str(k).isdigit() and str(v).isdigit()):
            return False
        if not prog or prog.get("full"):
            return False
        try:
            cur, total = int(prog.get("cur", 0)), int(prog.get("total", 0))
        except Exception:
            return False
        return total > 0 and 1 <= total - cur <= 6

    def _pick_tower_info(self, dev, log, all_200):
        """单塔选层：底部进度 100% → 直接 200 farm；57/60 仅剩200 → 直选200；
        否则按记录选层，必要时兜底全扫。

        ★ 2026-12-25 用户：地图底部 `★ 100%` 即整塔满星，直接刷 200 层，不再逐层扫；
          未满塔用「点进详情页记下的每层星级」直接挑补星候选，不再每轮逐屏滑整塔。
        ★ 2026-12-27：200 层未打时底部是 `★ 57/60`，暗星被误判 locked →
          新增「仅剩 200 层」直选 + 200 层专用星级判定。
        """
        img = dev.cap()
        if img is None:
            return self._scan_tower(dev, log)
        its = self._ocr(img)
        if self._classify(img, its) != "map":
            return self._scan_tower(dev, log)
        tower = self._header_tower(its)
        tk = self._tower_key(tower)
        if not tk:
            # 认不出塔名 → 走原扫描（内部会 note_issue 收集现场）
            return self._scan_tower(dev, log)
        prog = self._read_progress(img)
        rec = self._stars.get(tk) or {}
        if prog is not None:
            self._meta_record_progress(tk, prog, log)
        allow_push = getattr(self, "_feat_push", True)
        allow_farm200 = getattr(self, "_feat_farm200", True)
        if prog and prog.get("full"):
            if not allow_farm200:
                log("满星塔刷200层未勾选 → 跳过 %s" % tk)
                return {"tower": tower, "cand": None, "all_cands": [], "nodes": {},
                        "floor200": None, "at_top": False}
            f2 = {"floor": 200, "cx": 0.0, "cy": 0.0, "tower": tower,
                  "state": "full", "gold": 3, "dark": 0, "in_band": True}
            c = dict(f2)
            c["prio"] = self._cand_class(c, all_200)
            c["farm"] = True
            self._update_200_state(tower, f2)
            log("满星塔直刷：%s 底部 ★ %s（100%%）→ 跳过逐层扫描，直接刷第200层"
                % (tk, prog.get("raw")))
            return {"tower": tower, "cand": c, "all_cands": [c], "nodes": {},
                    "floor200": f2, "at_top": False}
        if allow_push and self._only_200_left(tk, prog):
            f2 = {"floor": 200, "cx": 0.0, "cy": 0.0, "tower": tower,
                  "state": "open", "gold": 0, "dark": 3, "in_band": True}
            c = dict(f2)
            c["prio"] = 0          # 未打的 200 层优先开打
            self._update_200_state(tower, f2)
            log("进度判定：%s 底部 ★ %s（仅剩200层未打/未满）→ 直接选第200层"
                % (tk, prog.get("raw")))
            return {"tower": tower, "cand": c, "all_cands": [c], "nodes": {},
                    "floor200": f2, "at_top": False}
        cands_all = self._record_candidates(tk, all_200) if allow_push else []
        cands = [c for c in cands_all
                 if (tk, int(c["floor"])) not in self._skip_targets]
        if not allow_push:
            log("逐层补星未勾选 → 不扫描 %s 未满关卡" % tk)
            return {"tower": tower, "cand": None, "all_cands": [], "nodes": {},
                    "floor200": None, "at_top": False}
        if self._tower_needs_scan(tk, prog, rec, cands) or (cands_all and not cands):
            if not prog:
                reason = "底部进度读不出"
            elif len(rec) < STAR_META_MIN_FLOORS:
                reason = "记录仅 %d 层（<%d）" % (len(rec), STAR_META_MIN_FLOORS)
            elif (self._meta.get(tk) or {}).get("stale"):
                reason = "记录已过期（战后/进度变化）"
            elif not cands_all:
                reason = "进度 %s 未满但记录里无未满候选" % (prog.get("raw") or "")
            elif not cands:
                reason = "记录候选复核全部失效"
            else:
                reason = "距上次完整扫描超 %d 小时" % STAR_META_SCAN_MAX_HOURS
            log("星塔选层兜底：%s %s → 逐屏扫描整塔" % (tk, reason))
            info = self._scan_tower(dev, log)
            if info.get("tower"):
                self._meta_mark_scanned(info.get("tower"))
            return info
        c = dict(cands[0]) if cands else None
        log("星塔按记录选层：%s 底部 ★ %s，记录 %d 层 → 候选 %s"
            % (tk, prog.get("raw") if prog else "?", len(rec),
               ("第%d层(金星%d,prio%d)" % (c["floor"], c["gold"], c["prio"])) if c else "无"))
        return {"tower": tower, "cand": c, "all_cands": cands, "nodes": {},
                "floor200": None, "at_top": False}

    def _pick_target(self, dev, log):
        """选本轮要打的关卡（最多比较 4 个塔）。返回 (cand, tower, info)。

        规则（2026-12-21 + 2026-12-23 用户更新）：
          1) 未全塔到200 → **优先打没打过的关卡（0金星新关）**，其次补 2 星、1 星；
          2) 所有塔都打到200 → **优先补两星关卡（2金星+1暗星）**，其次 1 星；
          3) 同级按最低层（从下往上）；未开启关卡（头顶无星）不进候选；
          4) 四塔都没有未满三星关卡 → 已通关到200的重复刷第200层
             （月遮塔200未满时两套阵容各打一次；其他塔刷200前先看月遮塔200）。
        ★ 2026-12-25：单塔信息改由 `_pick_tower_info` 提供——底部 ★100% 直接 200 farm，
          否则按逐层星级记录选层，记录不足/过期/失效才兜底 `_scan_tower`。
        """
        all_200 = self._all_towers_at_200()
        self._bind_stars(dev)
        best = None      # ((prio, floor), cand, tower, info)
        farm200 = None   # (cand, tower, info)
        for _ in range(4):
            info = self._pick_tower_info(dev, log, all_200)
            tower = info.get("tower") or ""
            tk = self._tower_key(tower)
            if not tk:
                # ★ 2026-12-24：地图上一个塔名都认不出 → 收集现场（带节点数/日志上下文）
                try:
                    dev.note_issue(
                        "星塔找不到塔", "地图扫描认不出当前塔名（%s）" % (tower or "空"),
                        extra={"nodes": len(info.get("nodes") or {}),
                               "cand": bool(info.get("cand"))},
                        tag="星塔找不到塔")
                except Exception:
                    pass
            if tk:
                self._update_200_state(tower, info.get("floor200"))
            if tk == "月遮塔":
                f2 = info.get("floor200")
                if f2 is not None and f2.get("state") in ("open", "full"):
                    self._yz200_state = f2["state"]
            c = info.get("cand")
            if c:
                c = dict(c)
                prio = c.get("prio", self._cand_class(c, all_200))
                c["prio"] = prio
                c["tower"] = c.get("tower") or tower
                key = (prio, int(c["floor"]))
                if best is None or key < best[0]:
                    best = (key, c, tower, info)
                if prio == 0:
                    break        # 最高档（新关 / 两星补星），不可能有更优，直接打
            else:
                f2 = info.get("floor200")
                if f2 is not None and f2.get("state") in ("open", "full") and f2.get("in_band"):
                    fc = dict(f2)
                    fc["tower"] = fc.get("tower") or tower
                    is_full = (fc["state"] == "full")
                    if is_full and not getattr(self, "_feat_farm200", True):
                        continue
                    if not is_full and not getattr(self, "_feat_push", True):
                        continue
                    fc["farm"] = is_full
                    if farm200 is None or tk == "月遮塔":
                        farm200 = (fc, tower, info)
                    log("地图 %s：本塔已满星/无未满关卡，200层已开放（候选刷200）" % (tower or "?"))
            if not self._tap_next_tower(dev, log, tower):
                log("切塔失败 → 停止继续切换")
                try:
                    dev.note_issue("星塔切塔失败/找不到下一个塔",
                                   "右侧切塔箭头点击失败（当前塔 %s）" % (tower or "?"),
                                   extra={"tower": tower or ""}, tag="星塔切塔失败")
                except Exception:
                    pass
                break
            dev.sleep(1.2)
        if best:
            _, c, tower, info = best
            why = ("补两星" if all_200 else
                   ("没打过的新关卡" if int(c.get("gold") or 0) == 0 else "补星"))
            if c.get("farm") and int(c["floor"]) == 200:
                why = "满星塔重复刷200层"
            log("选定 %s第%d层（%s，金星%d/暗星%d）"
                % (c["tower"] or tower or "?", c["floor"], why,
                   int(c.get("gold") or 0), int(c.get("dark") or 0)))
            return c, tower, info
        if farm200:
            c, tower, info = farm200
            if self._tower_key(tower) == "月遮塔":
                log("地图 %s：没有未满三星关卡，已通关到200层 → 重复刷第200层%s"
                    % (tower or "?",
                       "（已满星，单套阵容刷）" if c["farm"] else "（月遮塔200未满，两套阵容各打一次）"))
                return c, tower, info
            if self._yz200_state != "full":
                log("地图 %s：本塔已通关到200 → 先看月遮塔200通了没（月遮塔200优先打两次）"
                    % (tower or "?"))
                if self._goto_tower(dev, log, "月遮塔"):
                    return None, tower, {"retry_yz200": True}
            log("地图 %s：没有未满三星关卡，已通关到200层 → 重复刷第200层" % (tower or "?"))
            return c, tower, info
        log("四个塔都扫完：没有可重打的未满三星关卡，200层也未开放")
        try:
            dev.note_issue("星塔找不到可打关卡",
                           "四塔扫完没有未满三星关卡，200层也未开放",
                           extra={"all_200": bool(all_200)}, tag="星塔找不到可打关卡")
        except Exception:
            pass
        return None, "", {}

    def _choose_tower(self, dev, img, its, log):
        labs = [l for l in self._labels(its) if 0.20 < l["cy"] < 0.88]
        if not labs:
            labs = [l for l in self._labels(self._ocr(img)) if 0.20 < l["cy"] < 0.88]
        if not labs:
            return ""
        labs.sort(key=lambda l: (l["floor"], l["cx"], l["cy"]))
        l = labs[0]
        log("请选择塔 → 选层数最低：%s第%d层 @(%.3f,%.3f)"
            % (l["tower"], l["floor"], l["cx"], l["cy"]))
        if not self._gtap(dev, l["cx"], l["cy"] - 0.10, "OCR:选塔" + l["tower"],
                          "选塔 %s第%d层" % (l["tower"], l["floor"]),
                          ("tower_select",), img=img, its=its):
            return ""
        return l["tower"]

    # ---------------- 入口 ----------------
    def _tap_adv(self, dev, img=None, its=None):
        if img is None:
            img = dev.cap()
        if img is None:
            return False
        if its is None:
            its = self._ocr(img)
        p = V.find_tpl_pos(img, "btn_adv_new.png", [0.74, 0.82, 1.0, 1.0], 0.82)
        if p["score"] >= 0.82:
            return self._gtap(dev, p["cx"], p["cy"], "模板:冒险", "主界面「冒险」",
                              ("main",), img=img, its=its)
        p = V.find_tpl_pos(img, "btn_adv.png", [0.815, 0.855, 0.975, 0.975], 0.85)
        if p["score"] >= 0.85:
            return self._gtap(dev, p["cx"], p["cy"], "模板:冒险", "主界面「冒险」",
                              ("main",), img=img, its=its)
        h = self._has(its, ["冒险"], [0.78, 0.84, 1.0, 1.0])
        if h:
            return self._gtap(dev, h["cx"], h["cy"], "OCR:冒险", "主界面「冒险」",
                              ("main",), img=img, its=its)
        return False

    def _tap_card(self, dev, log):
        """在「冒险 → 全新模式」抽屉里找「共鸣星星塔」卡片并点进去。

        返回 "ok"（已进入星塔界面）/ "season_end" / False。
        """
        for sw in range(4):
            img = dev.cap()
            if img is None:
                return False
            if nav.dismiss_net_dialog(dev, img, log):
                dev.sleep(0.8)
                continue
            its = self._ocr(img)
            if not self._on_adv(its):
                if self._on_tower_select(its):
                    return "ok"
                log("不在「冒险」抽屉界面 → 停止找卡片")
                return False
            if not any("全新模式" in it["text"] and it["cy"] < 0.20 for it in its):
                tab = self._has(its, ["全新模式"], [0.10, 0.88, 0.95, 1.0])
                if not tab:
                    log("冒险页底部没有看到「全新模式」页签")
                    return False
                if not self._gtap(dev, tab["cx"], tab["cy"], "OCR:全新模式页签",
                                  "「全新模式」页签", ("adv",), img=img, its=its):
                    return False
                dev.sleep(1.6)
                continue
            tp = V.find_tpl_pos(img, TPL["card"], BOX["card"], 0.85)
            tit = self._has(its, ["共鸣星星塔"], [0.0, 0.16, 1.0, 0.48])
            if tp["score"] >= 0.85:
                cx, cy, src = tp["cx"], tp["cy"] + 0.22, "模板:共鸣星星塔卡片"
            elif tit:
                cx, cy, src = tit["cx"], tit["cy"] + 0.22, "OCR:共鸣星星塔卡片"
            else:
                # 当前屏没看到 → 左右滑动换一批卡片
                if sw % 2 == 0:
                    sx1, sx2 = 0.78, 0.22
                else:
                    sx1, sx2 = 0.22, 0.78
                if not self._gswipe(dev, sx1, 0.52, sx2, 0.52, 600,
                                    "全新模式卡片左右滑动", ("adv",), img=img, its=its):
                    return False
                dev.sleep(1.4)
                continue
            cx = min(0.95, max(0.05, cx))
            cy = min(0.90, max(0.15, cy))
            log("全新模式 → 点「共鸣星星塔」卡片 @(%.3f,%.3f)（%s）" % (cx, cy, src))
            if not self._gtap(dev, cx, cy, src, "「共鸣星星塔」卡片", ("adv",), img=img, its=its):
                return False
            dev.sleep(2.8)
            for _ in range(8):
                im2 = dev.cap()
                if im2 is not None and self._in_star_ui(im2):
                    return "ok"
                if im2 is not None and nav.dismiss_net_dialog(dev, im2, log):
                    dev.sleep(0.8)
                    continue
                dev.sleep(0.8)
            log("点了共鸣星星塔卡片 → 等待活动界面超时")
            return False

        self.completed_today = True
        log("全新模式里左右滑动都没有「共鸣星星塔」卡片（赛季结束/活动下线）→ 今日不再执行")
        return "season_end"

    def _to_map(self, dev, log, max_step=14):
        """从任意界面安全地走到共鸣星星塔关卡地图（只点已确认的界面）。

        成功返回 (img, its)；失败返回 (None, None)（若赛季结束则 completed_today=True）。
        """
        self._season_logged = False
        unknown_n = 0
        for _ in range(max_step + 10):
            img = dev.cap()
            if img is None:
                dev.sleep(0.8)
                continue
            its = self._ocr(img)
            st = self._classify(img, its)
            if st == "map":
                return img, its
            if st == "tower_select":
                if self._season_gate(its, log):
                    return None, None
                if not self._choose_tower(dev, img, its, log):
                    log("选塔页没有读到可点的塔名 → 停手")
                    return None, None
                dev.sleep(2.0)
                continue
            if st == "tower_page":
                if self._season_gate(its, log):
                    return None, None
                if not self._tap_challenge(dev, img, its):
                    log("塔详情页没有可点的「挑战」按钮 → 停手")
                    dev.save_fail_shot("star_tower_challenge")
                    return None, None
                dev.sleep(2.4)
                continue
            if st == "adv":
                r = self._tap_card(dev, log)
                if r != "ok":
                    return None, None
                dev.sleep(0.8)
                continue
            if st == "main":
                if not self._tap_adv(dev, img, its):
                    log("主界面没有可点的「冒险」入口 → 停手")
                    return None, None
                dev.sleep(2.4)
                continue
            if st == "preview":
                log("当前停在关卡预览页（未开战）→ 返回键退回")
                dev.back()
                dev.sleep(1.3)
                continue
            if st == "synergy":
                self._close_synergy(dev, img, log)
                continue
            if st == "team":
                log("当前停在编队页（未开战）→ 返回键退回")
                dev.back()
                dev.sleep(1.3)
                continue
            if st == "unknown":
                # 加载/转场帧常认不出：先等等看，连续多帧都认不出才交给通用返回
                unknown_n += 1
                if unknown_n <= 6:
                    if unknown_n == 1:
                        log("当前画面像是过渡帧/未识别 → 等 1 秒再看（不点击）")
                    dev.sleep(1.0)
                    continue
                unknown_n = 0
                log("连续多帧未识别当前界面 → 交由通用返回回主界面（不点固定坐标）")
                if not nav.back_to_main(dev):
                    log("回不到主界面 → 停手")
                    return None, None
                dev.sleep(0.8)
                continue
            unknown_n = 0
            # warn / buyout / overlay / result / battle：流程中界面，不从这里硬闯
            log("当前停在「%s」界面（流程中）→ 不盲点，停手" % STATE_CN.get(st, st))
            dev.save_fail_shot("star_tower_stop_" + st)
            return None, None
        return None, None

    # ---------------- 各步骤动作 ----------------
    def _tap_challenge(self, dev, img=None, its=None):
        for _ in range(4):
            im = img if img is not None else dev.cap()
            img = None
            if im is None:
                return False
            its2 = its if its is not None else self._ocr(im)
            its = None
            p = V.find_tpl_pos(im, TPL["challenge"], BOX["challenge"], 0.85)
            if p["score"] >= 0.85:
                if not self._gtap(dev, p["cx"], p["cy"], "模板:挑战", "塔详情页「挑战」",
                                  ("tower_page",), img=im, its=its2):
                    return False
                dev.log("塔详情页 → 点「挑战」@(%.3f,%.3f)（%.2f）" % (p["cx"], p["cy"], p["score"]))
                dev.sleep(2.4)
                return True
            h = self._has(its2, ["挑战"], BOX["challenge"])
            if h:
                if not self._gtap(dev, h["cx"], h["cy"], "OCR:挑战", "塔详情页「挑战」",
                                  ("tower_page",), img=im, its=its2):
                    return False
                dev.log("塔详情页 → 点「挑战」@(%.3f,%.3f)" % (h["cx"], h["cy"]))
                dev.sleep(2.4)
                return True
            dev.sleep(0.8)
        return False

    def _tap_next_tower(self, dev, log, prev_tower=""):
        """地图右侧切塔箭头（打一票换一个塔）。"""
        for _ in range(2):
            img = dev.cap()
            if img is None:
                return False
            its = self._ocr(img)
            if self._classify(img, its) != "map":
                log("不在关卡地图 → 不点切塔箭头")
                return False
            p = V.find_tpl_pos(img, TPL["next"], BOX["next"], 0.85)
            if p["score"] >= 0.85:
                if not self._gtap(dev, p["cx"], p["cy"], "模板:右侧切塔箭头", "右侧切塔箭头",
                                  ("map",), img=img, its=its):
                    return False
            else:
                h = None
                for it in its:
                    t = it["text"].strip()
                    if it["cx"] > 0.87 and 0.50 < it["cy"] < 0.64 and t.endswith("塔"):
                        h = it
                        break
                if not h:
                    log("地图右侧没有识别到切塔箭头/塔名")
                    dev.sleep(0.8)
                    continue
                if not self._gtap(dev, h["cx"], h["cy"] - 0.065, "OCR:右侧塔名" + h["text"],
                                  "右侧切塔箭头", ("map",), img=img, its=its):
                    return False
            dev.sleep(1.7)
            chk = dev.cap()
            if chk is None:
                return False
            tower, _, _ = self._scan_map(chk)
            if not prev_tower or tower != prev_tower:
                log("右侧切塔：%s → %s" % (prev_tower or "?", tower or "?"))
                return True
            log("点了切塔箭头但塔没变（仍是 %s）→ 再试一次" % (tower or "?"))
        return False

    def _synergy_pairs(self, its):
        """属性共鸣弹窗里「推荐」标签 + 下方绿色「套用」按钮配对，按最上面优先排序。"""
        recs, applies = [], []
        for it in its or []:
            t = it["text"].strip()
            if t == "推荐" and 0.72 < it["cx"] < 0.92 and 0.30 < it["cy"] < 0.85:
                recs.append(it)
            elif t == "套用" and 0.72 < it["cx"] < 0.94 and 0.34 < it["cy"] < 0.86:
                applies.append(it)
        pairs = []
        for r in recs:
            for a in applies:
                if abs(a["cx"] - r["cx"]) < 0.06 and 0.022 <= (a["cy"] - r["cy"]) <= 0.075:
                    pairs.append((r["cy"], r, a))
        pairs.sort(key=lambda x: x[0])
        return [{"rx": r["cx"], "ry": r["cy"], "ax": a["cx"], "ay": a["cy"]}
                for _, r, a in pairs]

    def _still_popup(self, img, its=None):
        """弹窗是否真的还在（严判：标题「属性共鸣」+「目前组合」，避免关闭动画帧误判）。"""
        its = its if its is not None else self._ocr(img)
        title = any(it["text"].strip() == "属性共鸣" and it["cy"] < 0.18 for it in its)
        if not title:
            return False
        return bool(self._has(its, ["目前组合", "共鸣效果", "共鸣类型"])
                    or any(it["text"].strip() in ("套用", "推荐", "套用中") for it in its))

    def _close_synergy(self, dev, img, log):
        """关闭属性共鸣弹窗 —— 只用返回键。

        ★ 绝不点弹窗右上角的 X：那个坐标 (0.905,0.080) 与编队页右上角钻石货币栏重叠，
          弹窗一关，再点这个 X 就是点钻石 → 游戏直接打开商城（2026-12-17 两次事故）。
        """
        for _ in range(3):
            cur = dev.cap()
            if cur is None:
                break
            its = self._ocr(cur)
            if not self._still_popup(cur, its):
                log("属性共鸣弹窗已关闭（未再点击）")
                dev.sleep(0.6)
                return True
            st = self._classify(cur, its)
            if st != "synergy":
                log("当前界面是「%s」不是弹窗 → 不按返回键" % STATE_CN.get(st, st))
                return False
            dev.back()
            log("属性共鸣弹窗 → 按返回键关闭")
            dev.sleep(1.1)
        cur = dev.cap()
        if cur is not None and self._still_popup(cur):
            log("按返回键 3 次弹窗还在 → 不盲点，停手")
            return False
        return True

    @staticmethod
    def _gray_small(img):
        g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        return cv2.resize(g, (120, 68)).astype("float32")

    # ---------------- 自动配阵容 ----------------
    def _ensure_adb_keyboard(self, dev, log):
        """确保设备装了 ADBKeyboard 并能输入中文（内置 APK 兜底自动安装）。

        ★ 2026-12-21 实机：饼干人2(16416) 没装 ADBKeyboard → 广播 ADB_INPUT_B64 没人收，
          搜索框一直空白 → 没有结果卡 → 饼干一个都没上，最后停在搜寻页被安全闸拦下。
          现在把 ADBKeyboard.apk 放进 res/，缺了就自动 push+pm install 再启用。
        """
        try:
            out = dev.adb.shell("ime list -s")[1] or ""
        except Exception:
            out = ""
        if "com.android.adbkeyboard/.AdbIME" not in out:
            apk = os.path.join(RES_DIR, "ADBKeyboard.apk")
            if os.path.isfile(apk):
                try:
                    log("设备没装 ADBKeyboard → 用内置 ADBKeyboard.apk 自动安装")
                    dev.adb.push(apk, "/data/local/tmp/ADBKeyboard.apk")
                    dev.adb.shell("pm install -r /data/local/tmp/ADBKeyboard.apk")
                    out = dev.adb.shell("ime list -s")[1] or ""
                except Exception as e:
                    log("ADBKeyboard 自动安装失败：%s" % e)
        if "com.android.adbkeyboard/.AdbIME" not in out:
            log("设备未装 ADBKeyboard 且内置 APK 不可用 → 不能输入中文，放弃自动配阵容")
            return False
        try:
            dev.adb.shell("ime enable com.android.adbkeyboard/.AdbIME")
            dev.adb.shell("ime set com.android.adbkeyboard/.AdbIME")
        except Exception:
            pass
        return True

    def _adb_input_text(self, dev, text):
        """用 ADBKeyboard 广播输入一段中文。
        ★ 2026-12-21：改用 ADB_INPUT_B64（base64 传 UTF-8），避免 Windows→adb 命令行
          中文编码被转坏导致搜不到饼干。"""
        try:
            import base64
            b64 = base64.b64encode(str(text).encode("utf-8")).decode("ascii")
            dev.adb.shell("am broadcast -a ADB_INPUT_B64 --es msg %s" % b64)
            return True
        except Exception:
            return False

    def _treasure_name_hit(self, cur, n):
        """点开一个宝物格后，读左侧名字确认是不是目标宝物。"""
        its = self._ocr(cur, TREASURE_NAME_BOX, scale=2.0)
        for it in its:
            t = str(it.get("text") or "").replace(" ", "")
            if not t:
                continue
            if n in t or (len(n) >= 4 and n[:4] in t) or (len(t) >= 4 and t in n):
                return True
        return False

    def _find_visible_treasure(self, dev, name, log):
        """在「装备宝物」弹窗里找指定宝物，找到返回格子坐标 (x,y) 或 None。

        ★ 2026-12-22 用户：右边列表直接就是宝物图标，不用逐个点开看名字。
        ★ 2026-12-24 用户：第三个宝物（紫闹钟）在列表下面，模板查找也要先滑到
          底把整页都找完；**全页模板都没命中才回退逐格点开读名字**。
          旧版一页没中就立刻逐格点 16 格（8 秒+ 还容易点歪），顺序反了。
        """
        n = str(name or "").replace(" ", "")
        tpl_name = ""
        try:
            tpl_name = TREASURE_TPLS[TREASURE_BY_NAME.index(name)]
        except (ValueError, IndexError):
            pass
        # 1) 模板优先：先回到列表顶部，逐页往上滑到底找图标
        if tpl_name:
            dev.swipe(0.68, 0.30, 0.68, 0.78, 400)
            dev.sleep(0.6)
            for _page in range(8):
                cur = dev.cap()
                if cur is None:
                    break
                p = V.find_tpl_pos(cur, tpl_name, TREASURE_GRID_BOX, 0.78)
                if p.get("score", 0) >= 0.78:
                    x, y = p["cx"], p["cy"]
                    log("宝物图标模板命中「%s」(%.2f) → 直接点 @(%.3f,%.3f)"
                        % (tpl_name, p["score"], x, y))
                    dev.tap(x, y, "模板:" + tpl_name)
                    dev.sleep(0.5)
                    check = dev.cap()
                    if check is not None and self._treasure_name_hit(check, n):
                        return (x, y)
                    log("图标命中但左侧名字不符 → 继续往下滑列表找模板")
                dev.swipe(0.68, 0.78, 0.68, 0.25, 400)
                dev.sleep(0.8)
            log("宝物模板「%s」整列表没命中 → 回退逐格点开读名字" % tpl_name)
        # 2) 兜底：回到顶部，逐格点开读名字（4列×4行）
        dev.swipe(0.68, 0.30, 0.68, 0.78, 400)
        dev.sleep(0.6)
        for _page in range(8):
            for y in TREASURE_ROWS:
                for x in TREASURE_COLS:
                    dev.tap(x, y, "图色:宝物格子")
                    dev.sleep(0.5)
                    c2 = dev.cap()
                    if c2 is not None and self._treasure_name_hit(c2, n):
                        return (x, y)
            dev.swipe(0.68, 0.78, 0.68, 0.25, 400)
            dev.sleep(0.8)
        return None

    def _auto_setup_lineup(self, dev, log, cookies):
        """★ 2026-12-21 实机验证（16448）的自动配阵容流程：

        编队页点「队伍设置」→ 等队伍设定页就绪 → 点「全部解除」
        → 三个宝物槽依次：点队伍设定页槽位开弹窗 → 逐格找宝物 → 点弹窗槽位装备 → 返回键关弹窗
        → 点「搜寻」开搜索态 → 逐个：清空输入框 → 输入饼干名 → 回车 → 点第一个结果卡
        → 返回键关队伍设定页回编队页。

        修复点（对照 12-20 的失败日志）：
          1) 原来「队伍设定页宝物槽」和「弹窗内宝物槽」共用一组坐标 → 槽2/3 点歪，
             弹窗根本没打开，然后在编队页/队伍设定页乱点 3 分钟。
          2) 输入饼干名后占位文字消失，_classify 判成 team_setup → 安全闸拦下点击。
          3) 中文输入改用 ADB_INPUT_B64（base64 传输，避免 Windows→adb 中文编码乱码）。
          4) 搜索无结果时不再盲点第一个结果卡（先确认结果卡区域有「等级」字样）。
        """
        log = log or dev.log
        img = dev.cap()
        if img is None:
            return False
        # 0) 切 ADBKeyboard（记下原输入法，结束恢复）
        orig_ime = ""
        try:
            orig_ime = (dev.adb.shell("settings get secure default_input_method")[1] or "").strip()
        except Exception:
            pass
        if not self._ensure_adb_keyboard(dev, log):
            log("中文输入法不可用 → 放弃自动配阵容（保持现有队伍，不盲点）")
            return False
        # 1) 编队页点「队伍设置」
        self._gtap(dev, TEAM_SETUP_BTN[0], TEAM_SETUP_BTN[1], "图色:队伍设置",
                   "编队页「队伍设置」", ("team",), img=img)
        # 2) 轮询等队伍设定页就绪（读到「全部解除」才算）
        setup_img = setup_its = None
        for _ in range(12):
            dev.sleep(1.0)
            cur = dev.cap()
            if cur is None:
                continue
            its = self._ocr(cur)
            if any("全部解除" in it["text"] for it in its):
                setup_img, setup_its = cur, its
                break
        if setup_img is None:
            log("队伍设定页 10 秒内没就绪（没读到「全部解除」）→ 放弃配置回编队页")
            self._close_popup(dev)
            return False
        # 3) 点「全部解除」（必须先清空原队伍）
        hit = None
        for it in setup_its:
            if "全部解除" in it["text"]:
                hit = it
                break
        log("队伍设定 → 点「全部解除」@(%.3f,%.3f)" % (hit["cx"], hit["cy"]))
        self._gtap(dev, hit["cx"], hit["cy"], "OCR:全部解除", "队伍设定「全部解除」",
                   ("team_setup",), img=setup_img, its=setup_its)
        dev.sleep(1.5)
        # 4) 宝物：★ 2026-12-21 用户「宝物可以一次装好三个再退出」
        #   只开一次「装备宝物」弹窗：依次点选 3 个宝物 → 各点弹窗里对应槽位装备，
        #   三件都装完才按返回键关弹窗（原来装一件退一次，慢且容易点歪）。
        cur = dev.cap()
        if cur is not None:
            self._gtap(dev, TEAM_TREASURE_SLOTS[0][0], TEAM_TREASURE_SLOTS[0][1],
                       "图色:宝物槽1", "队伍设定宝物槽1（打开装备宝物）", ("team_setup",), img=cur)
        dev.sleep(2.0)
        chk = dev.cap()
        opened = bool(chk is not None and self._on_treasure_pick(self._ocr(chk)))
        if not opened:
            log("宝物槽1 没打开「装备宝物」弹窗 → 跳过三个宝物")
        for i in range(min(3, len(TREASURE_BY_NAME))):
            if not opened:
                break
            tname = TREASURE_BY_NAME[i]
            dslot = DIALOG_TREASURE_SLOTS[i]
            cp = dev.cap()
            if cp is None:
                break
            if not self._on_treasure_pick(self._ocr(cp)):
                log("装第%d件宝物时弹窗已关闭 → 停止装宝物" % (i + 1))
                opened = False
                break
            # 每次找宝物前先把列表滑回顶部（上一件可能在列表下方选的）
            self._gswipe(dev, 0.68, 0.30, 0.68, 0.78, 400, "宝物列表回到顶部",
                         ("treasure_pick",), img=cp)
            dev.sleep(0.5)
            pos = self._find_visible_treasure(dev, tname, log)
            if pos is None:
                log("宝物 %s 没在列表找到 → 跳过" % tname)
                continue
            cp = dev.cap()
            if cp is not None and self._on_treasure_pick(self._ocr(cp)):
                self._gtap(dev, dslot[0], dslot[1], "图色:弹窗宝物槽%d" % (i + 1),
                           "装备宝物到槽%d" % (i + 1), ("treasure_pick",), img=cp)
            log("宝物 %s → 装备到槽%d" % (tname, i + 1))
            dev.sleep(0.8)
        if opened:
            self._close_popup(dev)   # 三件都装完 → 只关一次弹窗，回队伍设定页
            dev.sleep(1.0)
        # 5) 搜寻 5 个饼干
        cur = dev.cap()
        if cur is not None:
            its = self._ocr(cur)
            if not self._on_cookie_search(its):
                self._gtap(dev, SEARCH_BTN[0], SEARCH_BTN[1], "图色:搜寻",
                           "队伍设定「搜寻」", ("team_setup",), img=cur, its=its)
                dev.sleep(1.5)
        for cname in cookies:
            q = COOKIE_ALIAS.get(cname, cname)
            dev.tap(SEARCH_CLEAR_X[0], SEARCH_CLEAR_X[1], "图色:清空搜索框")
            dev.sleep(0.5)
            dev.tap(SEARCH_INPUT[0], SEARCH_INPUT[1], "图色:搜索输入框")
            dev.sleep(0.7)
            self._adb_input_text(dev, q)
            dev.sleep(0.6)
            try:
                dev.adb.shell("input keyevent 66")
            except Exception:
                pass
            dev.sleep(1.6)
            res = dev.cap()
            if res is None:
                break
            its = self._ocr(res)
            if not self._on_cookie_search(its):
                log("搜索「%s」后不在搜寻态 → 停止配饼干" % q)
                break
            # 确认有结果卡（卡上有「等级」字样），没结果就不盲点
            card_its = self._ocr(res, [0.20, 0.78, 0.34, 1.0], scale=1.5)
            if not any(("等级" in it["text"] or "级" in it["text"]) for it in card_its):
                log("搜索「%s」没有结果卡 → 跳过这个饼干" % q)
                continue
            dev.tap(SEARCH_RESULT[0], SEARCH_RESULT[1], "图色:搜寻结果卡")
            dev.sleep(1.3)
            log("饼干 %s → 配置进队伍" % cname)
        # 6) 返回键关队伍设定页 → 回编队页
        self._close_popup(dev)
        dev.sleep(1.2)
        # 7) 恢复原输入法
        if orig_ime and "adbkeyboard" not in orig_ime:
            try:
                dev.adb.shell("ime set %s" % orig_ime)
            except Exception:
                pass
        return True

    def _close_popup(self, dev):
        """关当前弹窗（装备宝物/搜寻）→ 按返回键。"""
        try:
            dev.back()
            dev.sleep(0.8)
        except Exception:
            pass

    def _apply_synergy(self, dev, log):
        """编队页点左侧属性共鸣按钮 → 弹窗里套用最上面的「推荐」（每一关都要重新套用）。

        弹窗列表很长且会记住上次滚动位置：先拖回最上面，再一屏一屏往下找；
        实测慢速滑（约 900ms）才稳定滚动，500ms 的快速滑会被弹回。
        """
        img = dev.cap()
        if img is None:
            return False
        if not self._gtap(dev, SYNERGY_BTN[0], SYNERGY_BTN[1], "图色:准备页左侧属性共鸣按钮",
                          "编队页左侧属性共鸣按钮", ("team",), img=img):
            return False
        dev.sleep(1.1)
        opened = False
        for _ in range(4):
            im2 = dev.cap()
            if im2 is not None and self._on_synergy(im2):
                opened = True
                break
            dev.sleep(0.45)
        if not opened:
            log("左侧属性共鸣弹窗未打开 → 跳过套用，直接战斗开始")
            return False
        log("属性共鸣弹窗已打开 → 找「推荐」并套用最上面一行")
        # 1) 先拖回列表最上面（弹窗会记住上次滚动位置）
        for _ in range(4):
            cur = dev.cap()
            if cur is None or not self._on_synergy(cur):
                break
            g0 = self._gray_small(cur)
            if not self._gswipe(dev, 0.50, 0.42, 0.50, 0.76, 700, "属性共鸣列表拖回顶部",
                                ("synergy",), img=cur):
                return False
            dev.sleep(0.8)
            cur2 = dev.cap()
            if cur2 is None or not self._on_synergy(cur2):
                break
            if float(abs(self._gray_small(cur2) - g0).mean()) < 0.6:
                break   # 画面不再变化 → 已经到顶
        # 2) 从顶部一行行往下找「推荐」：最上面优先
        last_sig = None
        for i in range(18):
            img = dev.cap()
            if img is None:
                break
            its = self._ocr(img)
            if not self._on_synergy(img, its):
                log("属性共鸣弹窗已关闭（套用后自动关闭）")
                return True
            pairs = self._synergy_pairs(its)
            if pairs:
                p = pairs[0]
                log("套用最上面的「推荐」@(%.3f,%.3f)（推荐标签 y=%.3f）"
                    % (p["ax"], p["ay"], p["ry"]))
                if not self._gtap(dev, p["ax"], p["ay"], "OCR:套用推荐", "属性共鸣「套用」",
                                  ("synergy",), img=img, its=its):
                    return False
                # 套用成功后弹窗通常自动关闭：先等它自己关，绝不抢着点右上角 X
                closed = False
                chk = None
                for _ in range(5):
                    dev.sleep(0.7)
                    chk = dev.cap()
                    if chk is not None and not self._still_popup(chk):
                        closed = True
                        break
                if not closed:
                    log("套用后弹窗仍在 → 用返回键关闭")
                    self._close_synergy(dev, chk if chk is not None else img, log)
                return True
            sig = self._gray_small(img)
            if last_sig is not None and float(abs(sig - last_sig).mean()) < 0.5:
                log("属性共鸣列表已滑到底（画面不再变化）仍没有可点的「推荐」")
                break
            last_sig = sig
            log("当前屏没有可点的「推荐」→ 向下滑一点再找（第 %d 次）" % (i + 1))
            if not self._gswipe(dev, 0.50, 0.72, 0.50, 0.44, 900, "属性共鸣列表下滑找推荐",
                                ("synergy",), img=img, its=its):
                return False
            dev.sleep(1.1)
        log("整张列表都没有可套用的「推荐」→ 关闭弹窗，按当前队伍战斗")
        img = dev.cap()
        if img is not None and self._on_synergy(img):
            self._close_synergy(dev, img, log)
        return False

    # ---------------- 战斗弹窗/结算 ----------------
    def _confirm_warn(self, dev, img, its, allow=("warn",)):
        log = dev.log
        no_more = confirm = None
        for it in its or []:
            t = it["text"]
            if "今日不再" in t:
                no_more = it
            if t.strip() in ("确认", "确定") and 0.46 < it["cy"] < 0.93:
                confirm = it
        if no_more:
            bx = min(0.95, no_more["cx"] + 0.068)
            by = min(0.95, no_more["cy"] + 0.017)
            log("配料弹窗 → 勾「今日不再显示」@(%.3f,%.3f)" % (bx, by))
            if not self._gtap(dev, bx, by, "图色:今日不再显示勾选框", "「今日不再显示」勾选框",
                              allow, img=img, its=its):
                return
            dev.sleep(0.4)
            vim = dev.cap()
            gp = V.green_pixels(vim, bx, by, 0.018, 0.022) if vim is not None else 0
            if gp < 12:
                vit = self._ocr(vim) if vim is not None else []
                if not self._gtap(dev, bx, by, "图色:今日不再显示勾选框", "补勾「今日不再显示」",
                                  allow, img=vim, its=vit):
                    return
                dev.sleep(0.4)
            else:
                log("「今日不再显示」已勾上（绿点 %d）" % gp)
        if confirm:
            log("配料弹窗 → 点「%s」" % confirm["text"])
            self._gtap(dev, confirm["cx"], confirm["cy"], "OCR:配料确认",
                       "配料弹窗「%s」" % confirm["text"], allow, img=img, its=its)
        else:
            p = V.find_tpl_pos(img, "btn_green_confirm.png", [0.42, 0.66, 0.78, 0.88], 0.78)
            if p["score"] >= 0.78:
                self._gtap(dev, p["cx"], p["cy"], "模板:配料确认", "配料弹窗确认按钮",
                           allow, img=img, its=its)
            else:
                log("配料弹窗确认按钮 OCR 与模板均未读出 → 不盲点")
        dev.sleep(1.2)

    def _confirm_team_start(self, dev, img, its):
        """★ 2026-12-20 用户：上 4 个饼干的关卡点「战斗开始」弹「队伍设置确认」→ 点「开始」。
        弹窗按钮：左蓝色「取消」、右绿色「开始」；只点「开始」，绝不点「取消」。"""
        log = dev.log
        btn = None
        for it in its or []:
            t = it["text"].strip()
            if t in ("开始", "開始") and it["cy"] > 0.55 and it["cx"] > 0.48:
                btn = it
                break
        if btn is None:
            # OCR 没读到 → 用绿色按钮模板定位（只认「开始」所在的绿色钮）
            p = V.find_tpl_pos(img, "btn_green_confirm.png", [0.48, 0.55, 0.95, 0.95], 0.78)
            if p["score"] >= 0.78:
                btn = {"cx": p["cx"], "cy": p["cy"], "text": "开始"}
        if btn is None:
            log("队伍设置确认弹窗没认出「开始」按钮 → 不盲点")
            return False
        log("队伍设置确认 → 点「开始」@(%.3f,%.3f)" % (btn["cx"], btn["cy"]))
        self._gtap(dev, btn["cx"], btn["cy"], "OCR:队伍设置确认开始",
                   "队伍设置确认「开始」", ("team_confirm",), img=img, its=its)
        dev.sleep(1.2)
        return True

    def _find_prompt(self, its, img=None):
        for it in its or []:
            t = it["text"]
            if ("点击完成" in t or "点击继续" in t or "点击画面" in t) \
                    and 0.30 < it["cx"] < 0.70 and 0.82 < it["cy"] < 0.995:
                return it
        if img is not None:
            for it in self._ocr(img, [0.30, 0.80, 0.70, 0.995], scale=2.0):
                t = it["text"]
                if "点击" in t and ("完成" in t or "继续" in t or "画面" in t):
                    return it
        return None

    def _wait_settle(self, dev, log, sec=260):
        """等结算并点完：达成星星任务→点击完成、属性强化→点击完成、离开。

        只认明确界面；认不出 → 不点击，连续多次认不出就停手返回 "unknown"。
        """
        deadline = time.time() + sec
        nav.reset_cont_stick()
        clicks = 0
        unknown = 0
        while time.time() < deadline:
            dev.sleep(1.5)
            img = dev.cap()
            if img is None:
                continue
            its = self._ocr(img)
            st = self._classify(img, its)
            if st == "battle":
                unknown = 0
                continue
            if st == "warn":
                unknown = 0
                log("出现「未装载配料」确认框 → 勾今日不再显示并确认")
                self._confirm_warn(dev, img, its, ("warn",))
                continue
            if st == "buyout":
                log("提示今日次数已用完 → 点确认")
                self._confirm_warn(dev, img, its, ("buyout",))
                return "no_ticket"
            if st == "overlay":
                unknown = 0
                kind = self._overlay_kind(its)
                prompt = self._find_prompt(its, img)
                if prompt is not None and 0.35 < prompt["cx"] < 0.65 and 0.82 < prompt["cy"] < 0.99:
                    x, y = prompt["cx"], prompt["cy"]
                    src = "OCR:" + prompt["text"]
                else:
                    x, y = 0.501, (0.929 if kind == "star" else 0.888)
                    src = "图色:结算继续提示"
                log("结算层（%s）→ 点「点击完成」@(%.3f,%.3f) [%s]"
                    % ("达成星星任务" if kind == "star" else "属性强化", x, y, src))
                if not self._gtap(dev, x, y, src, "结算层「点击完成」",
                                  ("overlay",), img=img, its=its):
                    return "stuck"
                clicks += 1
                dev.sleep(1.4)
                nav.reset_cont_stick()
                continue
            if st == "result":
                # ★ 2026-12-23 用户：收集失败的关卡（结算页中央「失败」横幅）
                s = "".join(str(it.get("text") or "") for it in (its or []))
                if "失败" in s or "战败" in s:
                    self._record_fail(self._current, "战斗失败", log, dev=dev)
                leave = self._find_leave(its)
                if not leave:
                    unknown += 1
                else:
                    unknown = 0
                    log("结算页 → 点「离开」@(%.3f,%.3f)" % (leave["cx"], leave["cy"]))
                    if not self._gtap(dev, leave["cx"], leave["cy"], "OCR:离开", "结算页「离开」",
                                      ("result",), img=img, its=its):
                        return "stuck"
                    dev.sleep(1.8)
                    return "left"
            elif st in ("map", "adv", "tower_select", "tower_page", "main"):
                log("结算流程后已回到「%s」（不再点击）" % STATE_CN.get(st, st))
                return "left"
            elif st == "synergy":
                self._close_synergy(dev, img, log)
                continue
            elif st == "team":
                log("等待结算时回到了编队页 → 视为开战未成功")
                return "team"
            elif st == "unknown":
                if nav.is_modal(img) and nav.net_dialog_open(img):
                    if nav.dismiss_net_dialog(dev, img, log):
                        dev.sleep(1.0)
                    continue
                if nav.dismiss_exit_dialog(dev, img):
                    continue
                unknown += 1
                if unknown == 1:
                    log("当前界面未识别 → 不点击，先观察")
                if unknown >= 6:
                    log("连续 6 次未识别到战斗/结算界面 → 停手（不盲点）")
                    dev.save_fail_shot("star_tower_settle_unknown")
                    return "unknown"
                continue
            else:
                unknown += 1
            if clicks >= 12:
                log("结算层推进 %d 次后仍未看到「离开」→ 停手" % clicks)
                return "stuck"
            if unknown >= 6:
                log("连续 6 次没看到「离开」按钮 → 停手（不盲点）")
                dev.save_fail_shot("star_tower_settle_unknown")
                return "unknown"
        return "timeout"

    def _start_battle(self, dev, log):
        """编队页点「战斗开始」并处理配料确认等弹窗。返回 started / no_ticket / fail。"""
        started = False
        for _ in range(5):
            img = dev.cap()
            if img is None:
                dev.sleep(0.8)
                continue
            its = self._ocr(img)
            st = self._classify(img, its)
            if st == "warn":
                log("出现「未装载配料」确认框 → 勾今日不再显示并确认")
                self._confirm_warn(dev, img, its, ("warn",))
                continue
            if st == "team_confirm":
                log("出现「队伍设置确认」→ 点「开始」")
                self._confirm_team_start(dev, img, its)
                continue
            if st == "buyout":
                self._confirm_warn(dev, img, its, ("buyout",))
                return "no_ticket"
            if st == "unknown":
                dev.sleep(0.9)
                continue
            if st != "team":
                log("编队页已不在（当前=%s）→ 不开战" % STATE_CN.get(st, st))
                return "fail"
            p = V.find_tpl_pos(img, TPL["start"], BOX["start"], 0.85)
            if p["score"] >= 0.85:
                log("编队页 → 点「战斗开始」@(%.3f,%.3f)（%.2f）" % (p["cx"], p["cy"], p["score"]))
                if not self._gtap(dev, p["cx"], p["cy"], "模板:战斗开始", "编队页「战斗开始」",
                                  ("team",), img=img, its=its):
                    return "fail"
                started = True
                break
            h = self._has(its, ["战斗开始"], BOX["start"])
            if h:
                log("编队页 → 点「战斗开始」@(%.3f,%.3f)" % (h["cx"], h["cy"]))
                if not self._gtap(dev, h["cx"], h["cy"], "OCR:战斗开始", "编队页「战斗开始」",
                                  ("team",), img=img, its=its):
                    return "fail"
                started = True
                break
            dev.sleep(0.9)
        if not started:
            dev.save_fail_shot("star_tower_start_missing")
            return "fail"
        deadline = time.time() + 25
        while time.time() < deadline:
            dev.sleep(1.4)
            img = dev.cap()
            if img is None:
                continue
            its = self._ocr(img)
            st = self._classify(img, its)
            if st == "warn":
                log("出现「未装载配料」确认框 → 勾今日不再显示并确认")
                self._confirm_warn(dev, img, its, ("warn",))
                continue
            if st == "team_confirm":
                log("出现「队伍设置确认」→ 点「开始」")
                self._confirm_team_start(dev, img, its)
                continue
            if st == "buyout":
                log("提示今日次数已用完 → 点确认")
                self._confirm_warn(dev, img, its, ("buyout",))
                return "no_ticket"
            if st in ("battle", "overlay", "result"):
                return "started"
            if st != "team":
                return "started"
        img = dev.cap()
        if img is not None and self._on_team(img, self._ocr(img)):
            log("点了战斗开始 25 秒仍停在编队页")
            dev.save_fail_shot("star_tower_start_stuck")
            return "fail"
        return "started"

    def _enter_level(self, dev, log, c, lineup_idx=0):
        """地图点空星关卡 → 预览页「准备战斗」→ 编队页 →（指定阵容自动配）→ 属性共鸣 → 战斗开始。"""
        img = dev.cap()
        if img is None:
            return "fail"
        its = self._ocr(img)
        if self._classify(img, its) != "map":
            log("不在关卡地图 → 不点关卡")
            return "fail"
        if not self._gtap(dev, c["cx"], c["cy"] - 0.085, "图色:空星关卡第%d层" % c["floor"],
                          "地图空星关卡 %s第%d层" % (c.get("tower", "?"), c["floor"]),
                          ("map",), img=img, its=its):
            return "fail"
        dev.sleep(1.8)
        stage = ""
        for _ in range(12):
            im2 = dev.cap()
            if im2 is None:
                dev.sleep(0.6)
                continue
            if nav.dismiss_net_dialog(dev, im2, log):
                dev.sleep(0.8)
                continue
            its2 = self._ocr(im2)
            st2 = self._classify(im2, its2)
            if st2 == "team":
                stage = "team"
                break
            if st2 == "preview":
                stage = "preview"
                break
            dev.sleep(0.7)
        if not stage:
            log("点了第%d层关卡 → 关卡预览页未出现" % c["floor"])
            dev.save_fail_shot("star_tower_level_page")
            return "fail"
        if stage == "preview":
            # ★ 2026-12-25 点进关卡先记录该账号该层详细星级（0/1/2/3），并核对实际楼层
            gold_detail = self._detail_gold_stars(im2)
            pv_tower, pv_floor = self._preview_tower_floor(its2, c)
            self._record_detail_stars(dev, pv_tower, pv_floor, gold_detail, log)
            if pv_floor != int(c.get("floor", -1)) or \
                    self._tower_key(pv_tower) != self._tower_key(c.get("tower")):
                log("预览页是 %s第%d层（目标 %s第%d层）→ 不点准备战斗，返回重新定位"
                    % (pv_tower or "?", pv_floor, c.get("tower") or "?", c.get("floor", -1)))
                if not nav.tap_close_x(dev, im2, log):
                    nav.back_to_main(dev, log=log)
                return "mismatch"
            # ★ 2026-12-22 进关前复核：预览页左侧已是 3 金星 = 打过的满星关卡，别点「准备战斗」
            if gold_detail >= 3 and self._allow_full_farm(c):
                log("预览页复核：%s第200层 已满星 → 满星塔重复刷200层，仍点「准备战斗」"
                    % (self._tower_key(c.get("tower")) or c.get("tower", "?")))
            elif gold_detail >= 3:
                tk2 = self._tower_key(c.get("tower"))
                self._full_seen.add((tk2, int(c.get("floor", -1))))
                log("预览页复核：%s第%d层 已有三颗金星（已完成）→ 返回退出，不打"
                    % (tk2 or c.get("tower", "?"), c["floor"]))
                if not nav.tap_close_x(dev, im2, log):
                    nav.back_to_main(dev, log=log)
                return "skip_full"
            ok = False
            for _ in range(5):
                im2 = dev.cap()
                if im2 is None:
                    break
                p = V.find_tpl_pos(im2, TPL["prep"], BOX["prep"], 0.82)
                its2 = self._ocr(im2)
                h = self._has(its2, ["准备战斗"], BOX["prep"])
                if p["score"] >= 0.82:
                    if not self._gtap(dev, p["cx"], p["cy"], "模板:准备战斗", "预览页「准备战斗」",
                                      ("preview",), img=im2, its=its2):
                        return "fail"
                    log("关卡预览 → 点「准备战斗」@(%.3f,%.3f)（%.2f）" % (p["cx"], p["cy"], p["score"]))
                    ok = True
                    break
                if h:
                    if not self._gtap(dev, h["cx"], h["cy"], "OCR:准备战斗", "预览页「准备战斗」",
                                      ("preview",), img=im2, its=its2):
                        return "fail"
                    log("关卡预览 → 点「准备战斗」@(%.3f,%.3f)" % (h["cx"], h["cy"]))
                    ok = True
                    break
                dev.sleep(0.7)
            if not ok:
                log("关卡预览页没有可点的「准备战斗」按钮")
                dev.save_fail_shot("star_tower_prep_missing")
                return "fail"
            dev.sleep(2.2)
            onteam = False
            for _ in range(10):
                im2 = dev.cap()
                if im2 is not None and self._on_team(im2):
                    onteam = True
                    break
                dev.sleep(0.7)
            if not onteam:
                log("点了准备战斗 → 编队页未出现")
                dev.save_fail_shot("star_tower_team_missing")
                return "fail"
        # ★ 2026-12-21 用户：4 座塔完整打法按「塔+层」查阵容；月遮塔200层第二场用阵容2。
        #   没有指定阵容的层继续套用推荐共鸣。
        try:
            floor = int(c.get("floor", -1))
        except Exception:
            floor = -1
        tk = self._tower_key(c.get("tower"))
        cookies = self._lineup_cookies(tk, floor, lineup_idx)
        if cookies:
            log("%s第%d层 有指定阵容 → 自动配阵容（%s%s）"
                % (tk, floor, "、".join(cookies),
                   "，月遮塔200第二场阵容2" if int(lineup_idx) == 1 else ""))
            if not self._auto_setup_lineup(dev, log, cookies):
                log("固定阵容配置失败 → 取消开战（不用错误阵容硬打）")
                return "fail"
            dev.sleep(1.2)
            # ★ 2026-12-21 用户：有固定打法的层数不要再套用推荐共鸣（已经按表配好了）
            log("已按固定阵容配好 → 跳过「属性共鸣」推荐套用")
        else:
            self._apply_synergy(dev, log)
        # 套用/关弹窗后应回到编队页；返回键多退了一页（预览页）就补点「准备战斗」，否则停手
        for _ in range(8):
            cur = dev.cap()
            if cur is None:
                dev.sleep(0.6)
                continue
            cur_its = self._ocr(cur)
            st = self._classify(cur, cur_its)
            if st == "team":
                break
            if st == "synergy":
                self._close_synergy(dev, cur, log)
                continue
            if st == "preview":
                p = V.find_tpl_pos(cur, TPL["prep"], BOX["prep"], 0.82)
                if p["score"] >= 0.82 and self._gtap(dev, p["cx"], p["cy"], "模板:准备战斗",
                                                    "预览页「准备战斗」", ("preview",),
                                                    img=cur, its=cur_its):
                    log("返回键退到了预览页 → 补点「准备战斗」回编队页")
                    dev.sleep(2.4)
                    continue
            dev.sleep(0.7)
        else:
            log("套用推荐后没有回到编队页 → 停手（不盲点、不开战）")
            dev.save_fail_shot("star_tower_team_lost")
            return "fail"
        return self._start_battle(dev, log)

    # ---------------- 主流程 ----------------
    def _is_yz200_special(self, c, lineup_idx=0):
        """月遮塔200层未满三星（需两套阵容各打一次）且当前是第 1 场。"""
        if int(lineup_idx) != 0:
            return False
        try:
            floor = int(c.get("floor", -1))
        except Exception:
            floor = -1
        if floor != 200 or self._tower_key(c.get("tower")) != "月遮塔":
            return False
        if c.get("farm") or c.get("state") == "full":
            return False
        if not FEAT.on("star_tower", "yz200"):
            return False
        return True

    def _find_floor_now(self, dev, log, tower, floor):
        """重新定位指定塔/层的节点坐标（当前在地图）。找不到返回 None。"""
        info = self._scan_tower(dev, log)
        want = self._tower_key(tower) or tower
        if self._tower_key(info.get("tower")) != want:
            return None
        f2 = info.get("floor200")
        if floor == 200 and f2 is not None and f2.get("in_band"):
            return f2
        nd = info["nodes"].get(floor)
        if nd is not None and NODE_CY_BAND[0] <= nd["cy"] <= NODE_CY_BAND[1]:
            return nd
        return None

    def _preview_tower_floor(self, its, c):
        """从预览页 OCR 读实际 (塔, 层)；读不出时回退到候选 c，绝不瞎猜。"""
        labs = [l for l in self._labels(its or []) if l["cy"] < 0.25]
        if labs:
            l = min(labs, key=lambda x: x["cy"])
            return l["tower"], l["floor"]
        return c.get("tower"), int(c.get("floor") or -1)

    @staticmethod
    def _allow_full_farm(c):
        """满星塔重复刷第 200 层：200 层已满星也允许点进/开战（farm=True）。"""
        try:
            fl = int(c.get("floor") or 0)
        except Exception:
            return False
        return (bool(c.get("farm")) and fl == 200
                and bool(settings.get("feat_star_tower_farm200", True)))

    def _relocate_target(self, dev, log, c, tower):
        """选定目标后回切到目标塔，并把目标层滚到可点区域，返回带最新坐标的候选。

        ★ 2026-12-25 用户「星星塔怎么还是会有不点未打的情况」根因：
          _pick_target 依次扫完 4 座塔，返回 best 时当前画面已经停在别的塔/别的屏，
          _enter_level 直接点 best 的旧坐标 → 点空或点到别的层（实测铁匠塔122层点空、
          铁匠塔109层实际点到158层）。点前必须按「塔+层」重新定位，绝不点旧坐标。
        ★ 2026-12-25：「打满的塔就刷 200 层」——满星 200 层（farm=True）允许点，
          旧版一律要求 state=open，满星 200 永远被判「不点」，刷200层实际从未跑起来。
        """
        want_tk = self._tower_key(c.get("tower") or tower)
        allow_full = self._allow_full_farm(c)
        try:
            floor = int(c.get("floor") or 0)
        except Exception:
            return None
        if not want_tk or floor <= 0:
            return None
        if not self._goto_tower(dev, log, want_tk):
            log("回切目标塔 %s 失败 → 不点第%d层旧坐标" % (want_tk, floor))
            return None
        last_dir = "down"
        for _ in range(16):
            img = dev.cap()
            if img is None:
                return None
            its = self._ocr(img)
            if self._classify(img, its) != "map":
                log("回切目标层时界面离开地图 → 不点旧坐标")
                return None
            tower_now, nodes = self._scan_nodes(img, its)
            if self._tower_key(tower_now) != want_tk:
                log("回切目标层：当前塔 %s ≠ %s → 不点" % (tower_now or "?", want_tk))
                return None
            self._record_stars(tower_now, nodes)
            nd = next((n for n in nodes if n["floor"] == floor
                       and (not n.get("tower") or self._tower_key(n["tower"]) == want_tk)), None)
            if nd is not None and NODE_CY_BAND[0] <= nd["cy"] <= NODE_CY_BAND[1]:
                if nd["state"] != "open" and not (allow_full and nd["state"] == "full"):
                    if c.get("from_record"):
                        self._skip_targets.add((want_tk, floor))
                        log("回切 %s第%d层：记录候选复核状态 %s ≠ open → 标记失效，换下一个/兜底全扫"
                            % (want_tk, floor, nd["state"]))
                    else:
                        log("回切 %s第%d层：当前状态 %s → 不点" % (want_tk, floor, nd["state"]))
                    self._save_stars()
                    return None
                if nd["state"] == "full" and allow_full:
                    log("回切 %s第200层：已满星但为「满星塔刷200层」→ 仍点" % want_tk)
                fresh = dict(c)
                fresh.update({"cx": nd["cx"], "cy": nd["cy"],
                              "tower": tower_now or want_tk,
                              "state": nd["state"], "gold": nd.get("gold", 0),
                              "dark": nd.get("dark", 0)})
                log("点前复核：%s第%d层 @(%.3f,%.3f)（金星%d/暗星%d）"
                    % (want_tk, floor, nd["cx"], nd["cy"],
                       nd.get("gold", 0), nd.get("dark", 0)))
                self._save_stars()
                return fresh
            fls = sorted(n["floor"] for n in nodes if n.get("floor"))
            direction = ("down" if floor > fls[len(fls) // 2] else "up") if fls else last_dir
            last_dir = direction
            nxt = self._map_scroll(dev, log, direction, "回切目标层第%d层" % floor,
                                   pre_its=its, pre_state="map")
            if nxt is None or not getattr(self, "_last_scroll_moved", True):
                opposite = "up" if direction == "down" else "down"
                nxt = self._map_scroll(dev, log, opposite, "回切目标层第%d层（反向）" % floor)
                if nxt is None or not getattr(self, "_last_scroll_moved", True):
                    if c.get("from_record"):
                        self._skip_targets.add((want_tk, floor))
                        log("回切 %s第%d层：两方向都滑不动找不到该记录层 → 标记失效" % (want_tk, floor))
                    else:
                        log("回切 %s第%d层：两方向都滑不动 → 不点旧坐标" % (want_tk, floor))
                    self._save_stars()
                    return None
                last_dir = opposite
        if c.get("from_record"):
            self._skip_targets.add((want_tk, floor))
            log("回切 %s第%d层：16 次滑动未定位到记录层 → 标记失效" % (want_tk, floor))
        else:
            log("回切 %s第%d层：16 次滑动仍未定位 → 不点旧坐标" % (want_tk, floor))
        self._save_stars()
        return None

    def run(self, dev):
        log = dev.log
        allow_push = FEAT.on("star_tower", "push")
        allow_farm200 = FEAT.on("star_tower", "farm200")
        allow_yz200 = FEAT.on("star_tower", "yz200")
        if not (allow_push or allow_farm200 or allow_yz200):
            log("共鸣星星塔：所有子功能均未勾选 → 跳过")
            return True
        self._feat_push = allow_push
        self._feat_farm200 = allow_farm200
        self._feat_yz200 = allow_yz200
        self.completed_today = None
        self._pending_special = None
        self._yz200_state = None
        img, its = self._to_map(dev, log)
        if img is None:
            if self.completed_today is True:
                return True
            log("没有到达共鸣星星塔关卡地图 → 本轮停手")
            try:
                dev.note_issue("星塔找不到塔/地图", "没有到达共鸣星星塔关卡地图",
                               tag="星塔找不到地图")
            except Exception:
                pass
            return False

        # 读票（塔详情页 / 地图顶部都有）
        tk = self._read_tickets(img)
        log("共鸣星星塔当前票：%s" % (str(tk) if tk >= 0 else "未读出"))
        if tk == 0:
            # ★ 2026-12-24 用户：「怎么星星塔没有打」——票会随时间恢复（约 1 张/小时），
            #   旧规则清票即标记今日完成、恢复的票当天不管，结果早上清完一整天不再进。
            #   现在不写今日完成：按 60 分钟轮询回来，有恢复的票就继续打。
            log("共鸣星星塔当前 0 票 → 约 1 小时后再来看（恢复的票继续打）")
            self.completed_today = False
            nav.back_to_main(dev)
            return True

        done = 0
        relocate_fails = 0
        rec_fails = 0
        max_rounds = 34
        for rnd in range(max_rounds):
            # ★ 2026-12-24：每场之间是安全断点——优先时段活动（蛋糕犬）开放就先让路
            #   做活动，活动做完 runner 会立刻回来继续打剩下的票
            dev.yield_point()
            img, its = self._to_map(dev, log)
            if img is None:
                if done > 0:
                    return True
                if self.completed_today is True:
                    return True
                log("第 %d 轮开始时没有到达关卡地图 → 停手" % (rnd + 1))
                try:
                    dev.note_issue("星塔找不到塔/地图",
                                   "第 %d 轮开始时没有到达关卡地图" % (rnd + 1),
                                   extra={"round": rnd + 1, "done": done},
                                   tag="星塔找不到地图")
                except Exception:
                    pass
                return False
            tk = self._read_tickets(img)
            if tk == 0:
                log("星塔票已清空（已打 %d 场）→ 约 1 小时后再来看（恢复的票继续打）" % done)
                self.completed_today = False
                break

            lineup_idx = 0
            c = None
            if self._pending_special is not None:
                # 月遮塔200 第一场打完离开 → 重新进来打第二场（阵容2）
                c = self._pending_special
                self._pending_special = None
                lineup_idx = 1
                loc = self._find_floor_now(dev, log, "月遮塔", 200)
                if loc is not None:
                    c["cx"], c["cy"] = loc["cx"], loc["cy"]
                log("月遮塔200层 第二场（阵容2）→ 重新进入关卡 @(%.3f,%.3f)"
                    % (c["cx"], c["cy"]))
            else:
                # 四塔按「未到200优先新关 / 全到200优先补两星」比较选目标
                c, cur_tower, _info = self._pick_target(dev, log)
                if not c and _info.get("retry_yz200"):
                    continue
                if c:
                    was_rec = bool(c.get("from_record"))
                    rec_key = (self._tower_key(c.get("tower")), int(c.get("floor") or 0))
                    # ★ 2026-12-25：选完目标后回切目标塔+当前屏重新定位，绝不拿旧坐标点
                    c = self._relocate_target(dev, log, c, cur_tower)
                    if c is None:
                        if was_rec and rec_key in self._skip_targets:
                            # 记录候选复核失效 → 不点；重新选（自动换下一个或兜底全扫）
                            if len(self._skip_targets) > STAR_MAX_SKIP_TARGETS:
                                log("本轮失效记录候选超过 %d 个 → 停手等待下次兜底扫描"
                                    % STAR_MAX_SKIP_TARGETS)
                                return False
                            dev.sleep(0.5)
                            continue
                        relocate_fails += 1
                        if relocate_fails >= 3:
                            log("连续 %d 次点前重新定位失败 → 停手（不点旧坐标）" % relocate_fails)
                            try:
                                dev.note_issue("星塔点前定位失败", "连续 3 次无法在目标塔定位候选层",
                                               tag="星塔点前定位失败")
                            except Exception:
                                pass
                            return False
                        continue
            if not c:
                log("四个塔都扫完：没有未满三星的关卡，200 层也未开放 → 今日结束")
                self.completed_today = True
                break

            self._current = c
            self._fail_recorded = False
            res = self._enter_level(dev, log, c, lineup_idx=lineup_idx)
            if res == "skip_full" or res == "mismatch":
                dev.sleep(1.0)
                mimg2, _mits2 = self._to_map(dev, log)
                if mimg2 is None:
                    nav.back_to_main(dev, log=log)
                    self._to_map(dev, log)
                if res == "mismatch":
                    if c.get("from_record"):
                        self._skip_targets.add(
                            (self._tower_key(c.get("tower")), int(c.get("floor") or 0)))
                        rec_fails += 1
                        if rec_fails >= 6:
                            log("预览页连续 %d 次与记录候选不符 → 停手" % rec_fails)
                            return False
                    else:
                        relocate_fails += 1
                        if relocate_fails >= 3:
                            log("连续 %d 次预览页楼层不符 → 停手（不盲点）" % relocate_fails)
                            return False
                continue
            if res == "no_ticket":
                log("提示票已用完 → 今天已打完，明天再来")
                self.completed_today = True
                break
            if res != "started":
                self._record_fail(c, "开战未成功:" + str(res), log, dev=dev)
                log("星塔 %s第%d层 开战未成功 → 停手（不标记完成，稍后重试）"
                    % (c["tower"], c["floor"]))
                return False
            relocate_fails = 0

            st = self._wait_settle(dev, log, 260)
            if st == "no_ticket":
                log("提示票已用完 → 今天已打完，明天再来")
                self.completed_today = True
                break
            if st != "left":
                self._record_fail(c, "结算未完成:" + str(st), log, dev=dev)
                log("星塔 %s第%d层 等结算未完成（%s）→ 停手（不标记完成，稍后重试）"
                    % (c["tower"], c["floor"], st))
                return False
            done += 1
            # 打完一场 → 该塔进度/星级可能变化，标记记录过期（下次选它先兜底全扫刷新）
            self._meta_mark_stale(c["tower"])
            log("第 %d 场打完（%s第%d层%s）→ 已点离开"
                % (done, c["tower"], c["floor"], "·阵容2" if lineup_idx else ""))
            dev.sleep(1.6)
            if self._is_yz200_special(c, lineup_idx):
                log("月遮塔200层 第一场（阵容1）打完 → 不切塔，重新进来打第二场（阵容2）")
                self._pending_special = dict(c)
                continue
            # 离开后：若在关卡地图直接继续；若回到冒险页/选塔页则安全地重新走进地图
            mimg, mits = self._to_map(dev, log)
            if mimg is None:
                if self.completed_today is True:
                    break
                log("离开结算后没有回到关卡地图 → 停手")
                return False
            # 战后地图刷新该账号星级记录（复用本帧 OCR，不额外增耗时）
            try:
                now_tower, now_nodes = self._scan_nodes(mimg, mits)
                self._record_stars(now_tower, now_nodes)
                self._save_stars()
            except Exception:
                pass
            tk2 = self._read_tickets(mimg)
            if tk2 == 0:
                log("星塔票已清空（共打 %d 场）→ 约 1 小时后再来看（恢复的票继续打）" % done)
                self.completed_today = False
                break
            # 打一票换一个塔：点右侧跳转箭头去下一个塔
            self._tap_next_tower(dev, log, c["tower"])
            dev.sleep(1.0)

        else:
            log("已达到最大轮数 %d → 结束本轮" % max_rounds)

        log("共鸣星星塔本轮结束：共打 %d 场" % done)
        nav.back_to_main(dev)
        return True
