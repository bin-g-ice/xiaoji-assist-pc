# -*- coding: utf-8 -*-
"""任务基类：子类实现 run(dev) -> bool，返回 True 表示本轮完成。"""


class Task:
    key = ""
    label = ""
    daily = False               # True = 每天只跑一次（王国通行证/免费奖励/好友礼物）
    day_offset_hours = 0        # 换日小时偏移（好友礼物按早上 5 点换日）
    completed_today = None      # 任务内覆盖：True=今天确实做完了，False=没做成（不标记）

    def run(self, dev):
        raise NotImplementedError
