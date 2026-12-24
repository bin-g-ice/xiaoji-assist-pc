# -*- coding: utf-8 -*-
"""任务基类：子类实现 run(dev) -> bool，返回 True 表示本轮完成。"""


class Task:
    key = ""
    label = ""
    daily = False               # True = 每天只跑一次（王国通行证/免费奖励/好友礼物）
    day_offset_hours = 0        # 换日小时偏移（好友礼物按早上 5 点换日）
    completed_today = None      # 任务内覆盖：True=今天确实做完了，False=没做成（不标记）
    defer_until = None          # 任务自排「稍后再来」（毫秒时间戳）：runner 不算失败、不存失败图、按此时间叫醒
    long_running = False        # True = 可能连跑 >10 分钟：优先时段活动快开放时先让路（runner 调度用）

    def in_priority_window(self):
        """当前是否处于本任务的优先时段；True 时 runner 把它排到所有任务最前面并立即到点。"""
        return False

    def next_priority_at(self):
        """下一个优先时段开始时间（毫秒时间戳）；没有优先时段返回 0。"""
        return 0

    def run(self, dev):
        raise NotImplementedError
