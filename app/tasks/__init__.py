# -*- coding: utf-8 -*-
"""任务注册表：新移植的任务在这里登记，key 与配置/APK 主.js 对齐。"""
from .arena import ArenaTask
from .balloon import BalloonTask
from .bounty import BountyTask
from .candy_arena import CandyArenaTask
from .chaos import ChaosTask
from .daily_hook import DailyHookTask
from .daily_checkin import DailyCheckinTask
from .farm import FarmTask
from .free_reward import FreeRewardTask
from .friend_gift import FriendGiftTask
from .guide import GuideTask
from .lab import LabTask
from .mine import MineTask
from .pass_task import PassTask
from .pavilion import PavilionTask
from .plaza import PlazaTask
from .production import ProductionTask
from .push import PushTask
from .soda import SodaTask
from .star import StarTask
from .star_tower import StarTowerTask
from .trade import TradeTask
from .train import TrainTask
from .wish import WishTask
from .yanshi import YanshiTask
from .rift_guardian import RiftGuardianTask
from .dog_party import DogPartyTask
from .anniversary import AnniversaryTask
from .guardian_battle import GuardianBattleTask

TASK_CLASSES = [
    ProductionTask,
    DailyCheckinTask,
    LabTask,
    GuideTask,
    TradeTask,
    ChaosTask,
    DailyHookTask,
    PavilionTask,
    BalloonTask,
    TrainTask,
    WishTask,
    BountyTask,
    ArenaTask,
    MineTask,
    PushTask,
    FarmTask,
    SodaTask,
    StarTowerTask,
    GuardianBattleTask,
    CandyArenaTask,
    YanshiTask,
    RiftGuardianTask,
    DogPartyTask,
    AnniversaryTask,
    PlazaTask,
]

REGISTRY = {cls.key: cls for cls in TASK_CLASSES}
