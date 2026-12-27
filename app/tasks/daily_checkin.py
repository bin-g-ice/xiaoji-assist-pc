# -*- coding: utf-8 -*-
"""日常签到任务：赠送好友礼物 + 领取免费奖励 + 王国通行证 + 梦幻繁星岛。

四个原来独立的每日任务合并为一项，子功能各自可勾选；按顺序执行已勾选部分，
单项已经完成或跑成功会记当日子状态，任一子项失败时整体不算完成，
10 分钟后重试时跳过已完成的子项。按 0 点换日。
"""
from .base import Task
from .friend_gift import FriendGiftTask
from .free_reward import FreeRewardTask
from .pass_task import PassTask
from .star import StarTask
from ..config import DailyState
from ..core import features as FEAT

SUBS = [
    ("gift", "赠送好友礼物", FriendGiftTask),
    ("freereward", "领取免费奖励", FreeRewardTask),
    ("pass", "王国通行证", PassTask),
    ("star", "梦幻繁星岛", StarTask),
]


class DailyCheckinTask(Task):
    key = "daily_checkin"
    label = "日常签到任务"
    daily = True
    day_offset_hours = 0

    @staticmethod
    def sub_done_key(sub_key):
        return "dc_" + sub_key

    def run(self, dev):
        log = dev.log
        enabled = [(k, name, cls) for k, name, cls in SUBS if FEAT.any_on(k)]
        if not enabled:
            log("日常签到任务：所有子功能均未勾选 → 跳过")
            self.completed_today = True
            return True

        log("日常签到任务开始（已勾选：%s）" % "、".join(n for _, n, _ in enabled))
        state = DailyState(dev.serial)
        all_ok = True
        results = []
        for sub_key, name, cls in enabled:
            done_key = self.sub_done_key(sub_key)
            if state.is_done_today(done_key, self.day_offset_hours):
                log("日常签到·%s：今日已完成，跳过" % name)
                results.append((name, True))
                continue
            log("▶ 日常签到·%s" % name)
            try:
                sub = cls()
                ok = bool(sub.run(dev))
                if not ok and getattr(sub, "completed_today", None) is True:
                    ok = True
            except Exception as e:
                log("日常签到·%s 异常：%s" % (name, e))
                ok = False
            if ok:
                state.mark_today(done_key, self.day_offset_hours)
                log("日常签到·%s：完成" % name)
            else:
                all_ok = False
                log("日常签到·%s：未完成，本轮稍后重试" % name)
            results.append((name, ok))

        log("日常签到任务结束：%s"
            % "，".join("%s%s" % (n, "✓" if ok else "✗") for n, ok in results))
        self.completed_today = all_ok
        return all_ok
