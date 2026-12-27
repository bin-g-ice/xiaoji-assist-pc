# -*- coding: utf-8 -*-
"""任务子功能开关清单。

- 勾选状态按账号保存在 settings.json：新开关 key = feat_<分组>_<子项>；
  已有用户开关直接复用原 key（anniv_* / bounty_buy / coin_buy），保持旧配置不丢。
- 名称只写纯功能名，括号里的补充说明放在 hint，供界面灰字/提示展示。
- 默认全部勾选；运行时通过 settings.get 读盘，改完立即生效，无需重启。
"""
from . import settings


def _it(key, name, hint="", default=True, skey=None):
    return {
        "key": key,
        "name": name,
        "hint": hint,
        "default": bool(default),
        "skey": skey,
    }


GROUPS = {
    # ---------------- 日常签到任务拆分前的四个分组 ----------------
    "gift": [
        _it("send", "一键送礼", "好友列表点绿色「全部」一键送礼"),
    ],
    "freereward": [
        _it("claim", "领取免费奖励", "扭蛋页左侧「免费奖励」领取"),
    ],
    "pass": [
        _it("daily", "每日签到", "每日签到弹窗三选一，奖励按通行证配置选择"),
        _it("claim_all", "领取所有奖励", "通行证右上「领取所有奖励」"),
        _it("tabs", "三页签奖励", "每日任务、每周任务、每季任务三个页签「全部领取」"),
    ],
    "star": [
        _it("cookies", "点饼干", "小岛上的饼干角色互动"),
        _it("memory", "回忆小岛", "航海手册进入回忆小岛"),
        _it("friend", "好友小岛", "展示页进入好友小岛"),
        _it("claim", "领取任务奖励", "每日任务面板领取三条奖励"),
    ],

    # ---------------- 其余日常任务 ----------------
    "production": [
        _it("fill", "一次填满", "生产总览点「一次填满」一键排产"),
    ],
    "wish": [
        _it("deliver", "交付委托", "按库存阈值判断并交付可提交的委托"),
        _it("refresh", "刷新委托", "库存不足或低库存槽位自动刷新"),
        _it("claim", "领取每日宝箱", "左下每日宝箱奖励领取"),
    ],
    "balloon": [
        _it("claim", "领取探险奖励", "探险完成结算层领奖"),
        _it("dispatch", "派遣新探险", "空闲时自动选择并开始新探险"),
    ],
    "train": [
        _it("deliver", "发车", "绿色「全部交货」发车"),
        _it("coupon", "交货券补货", "缺货时自动使用月卡交货券补货"),
        _it("claim", "领取归来奖励", "归来车头领取奖励"),
    ],
    "trade": [
        _it("dock", "码头装船", "已解锁码头自动装船"),
        _it("parrot", "海滩交易所采集", "大嘴鹦鹉道具页采集入库"),
        _it("beads", "璀璨贝艺廊采集", "贝艺廊格子采集入库"),
        _it("buy", "自动采购", "按物品库勾选购买命中物品，会花货币"),
        _it("coin", "金币交换所", "金币页全部选择后购买，花金币；与物品库同名开关共用", True, "coin_buy"),
    ],
    "arena": [
        _it("fight", "竞技场战斗", "进入竞技场清票，按打法选对手"),
        _it("refresh", "免费刷新对手", "没有可打对手时点一次「免费刷新」"),
    ],
    "chaos": [
        _it("fight", "关卡清理", "蓝色跳转按钮关卡全刷，紫怪快转"),
    ],
    "lab": [
        _it("research", "自动研究", "快速选择研究并启动一项"),
    ],
    "pavilion": [
        _it("call", "呼唤孵化", "勾选连续呼唤并唤醒蛋孵化"),
        _it("travel", "邀约旅行", "好奇点数满后点「邀约旅行」获得饼干"),
    ],
    "bounty": [
        _it("fight", "悬赏战斗", "选定关卡循环刷悬赏票"),
        _it("reward_pick", "自选奖励", "技能粉末/砂糖结晶悬赏金选剩余最少"),
        _it("buy", "钻石买票", "次数用完后用钻石买票继续，默认不勾选", False, "bounty_buy"),
    ],
    "mine": [
        _it("agar", "解除洋菜冻", "领取已解冻奖励并配置新一批洋菜冻"),
        _it("prospect", "勘查", "自动选饼干勘查、到层数收菜"),
        _it("dig", "开采", "自动选饼干开采并领奖励"),
        _it("battle", "矿山战斗", "进入战斗面板快转清战斗卡"),
        _it("cart", "强化矿车", "进入勘查时顺带升级有红点的矿车零件"),
    ],
    "daily_hook": [
        _it("claim", "领取绿钩奖励", "主界面左下绿钩入口逐条领奖"),
    ],
    "soda": [
        _it("fast", "时间快转", "使用快转发条拉满转条"),
        _it("claim", "领取泉池奖励", "点击「领取奖励」并收结算"),
    ],
    "guide": [
        _it("weekly", "每周向导", "每周任务卡与积分宝箱"),
        _it("calendar", "活动日历", "活动日历页奖励"),
        _it("weekend", "周末加码", "周末甜蜜补给与在线时长宝箱"),
        _it("forward", "王国前瞻", "王国前瞻页解锁奖励"),
    ],
    "farm": [
        _it("fight", "自动刷图", "进入目标关卡、战斗并「再一次」循环"),
    ],
    "plaza": [
        _it("idle", "领取挂机奖励", "离开广场面板「一次领回」"),
        _it("mint", "猫薄荷", "广场猫薄荷商店每日领取"),
        _it("mail", "小狗邮箱", "偶数整点邮箱窗口采信与领礼"),
    ],
    "star_tower": [
        _it("push", "逐层补星", "扫描四座塔，打未满三星的关卡"),
        _it("farm200", "满星塔刷200层", "底部进度100%直接刷第200层"),
        _it("yz200", "月遮塔双阵容", "月遮塔200层两套阵容各打一次"),
    ],
    "candy_arena": [
        _it("fight", "挑战清票", "点挑战、打最上方对手直到票清空"),
    ],
    "yanshi": [
        _it("fight", "快转战斗", "进入目标关卡、快转并收结算"),
    ],
    "rift_guardian": [
        _it("fight", "挑战清票", "进入活动、点挑战、战斗并离开"),
        _it("tower", "炮塔精华装备", "自动选毒塔或电塔并装备"),
        _it("upgrade", "战斗内强化", "战斗内点绿色箭头强化与攻速攻击同步"),
        _it("recycle", "自动回收", "人口满时回收低品质单位"),
        _it("reward", "BOSS奖励选择", "三选一优先可组合，否则默认最右"),
        _it("codex", "图鉴全部升级", "图鉴页点「全部升级」"),
    ],
    "dog_party": [
        _it("play", "参与清票", "开放时段内参与小游戏清空票数"),
    ],
    "anniversary": [
        _it("balloon", "特别热气球", "按数小时倒计时派遣并收结算", True, "anniv_balloon"),
        _it("dice", "幸运骰子", "一次使用所有骰子直到用完", True, "anniv_dice"),
        _it("museum", "3周年纪念展", "补拼图、领奖", True, "anniv_museum"),
    ],
    # ---------------- 守护之战（2026-12-28） ----------------
    "guardian_battle": [
        _it("team", "配置队伍", "每账号每赛季配一次：红哨子/红书/紫闹钟 + 五饼干", True),
        _it("fight", "战斗清票", "按已解锁最高难度打完当天票数", True),
        _it("chest", "开启文物箱", "结算页开一个文物箱；仅无限难度开第二个", True),
        _it("buy", "钻石买票", "入场券用完后用 400 钻石补票，默认不勾选", False),
    ],
    "guardian_treasure": [
        # 升级消耗金币，按用户要求默认全部不勾，由玩家逐项选择；满 30 级不再升
        _it("dark", "蚕食黑暗", "暗属性法宝，最高 +30，默认不升级", False),
        _it("nature", "木之治愈", "自然属性法宝，最高 +30，默认不升级", False),
        _it("gold", "百炼如金", "黄金属性法宝，最高 +30，默认不升级", False),
        _it("wave", "汹涌海浪", "水流属性法宝，最高 +30，默认不升级", False),
        _it("holy", "神圣光辉", "神圣属性法宝，最高 +30，默认不升级", False),
        _it("flame", "炽热火团", "火焰属性法宝，最高 +30，默认不升级", False),
        _it("lightning", "飞坠闪电", "雷电属性法宝，最高 +30，默认不升级", False),
        _it("earth", "稳固桓土", "大地属性法宝，最高 +30，默认不升级", False),
        _it("poison", "侵心猛毒", "剧毒属性法宝，最高 +30，默认不升级", False),
        _it("ice", "凛冽寒冰", "寒冰属性法宝，最高 +30，默认不升级", False),
        _it("wind", "掠影疾风", "疾风属性法宝，最高 +30，默认不升级", False),
    ],
}

def _spec(group, key):
    for it in GROUPS.get(group) or ():
        if it["key"] == key:
            return it
    return None


def setting_key(group, key):
    """返回某项子功能在 settings.json 中的实际 key。"""
    it = _spec(group, key)
    return (it["skey"] if it and it["skey"] else "feat_%s_%s" % (group, key))


def on(group, key, serial=None):
    """某项子功能是否启用。未知项默认 True，避免漏配导致功能被误关。"""
    it = _spec(group, key)
    if it is None:
        return True
    return bool(settings.get(setting_key(group, key), it["default"], serial=serial))


def set_on(group, key, value, serial=None):
    if _spec(group, key) is None:
        return
    settings.set_value(setting_key(group, key), bool(value), serial=serial)


def items(group):
    return list(GROUPS.get(group) or ())


def any_on(group, serial=None):
    return any(on(group, it["key"], serial) for it in items(group))


def ui_groups(task_key):
    """界面某个任务对应的子功能分组列表 [(分组标题, 分组key), ...]。"""
    if task_key == "daily_checkin":
        return [
            ("赠送好友礼物", "gift"),
            ("领取免费奖励", "freereward"),
            ("王国通行证", "pass"),
            ("梦幻繁星岛", "star"),
        ]
    if task_key == "guardian_battle":
        return [
            ("基础功能", "guardian_battle"),
            ("法宝属性", "guardian_treasure"),
        ]
    return [(None, task_key)]
