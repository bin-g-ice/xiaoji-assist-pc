# -*- coding: utf-8 -*-
"""每账号每日任务完成情况明细（data/progress_<serial>.json）。

只记录结果与明细文案，不参与调度；UI 任务页用它显示「今天做了什么 / 领取了什么」。
跨天自动归零，保留最近 7 天，避免文件无限增长。
"""
import json
import os
import re
import time

from .device import DATA_DIR

KEEP_DAYS = 7
MAX_ITEMS = 30

# 调度/动作类日志，不作为「完成明细」
_NOISE = (
    "---- 任务", "用时 ", "优先按返回键", "弹窗", "返回主界面", "主界面未认出",
    "认不出", "没认出", "已保存现场截图", "现场截图保存失败", "失败截图",
    "等待", "轮询", "已约到", "复查", "重试", "开始", "状态：", "任务自报",
    "点地图", "点击", "截图", "下一步", "已处理（",
)

# 成果 / 失败关键词
_GOOD = (
    "领取完成", "已获得", "获得", "领取", "已领", "完成", "成功", "选「",
    "通关", "购入", "购买", "兑换", "结算", "奖励", "升级", "已处理", "拿到",
)
_BAD = (
    "未完成", "失败", "异常", "没找到", "没打开", "没认出", "超时", "跳过",
    "不领", "已领完", "领满", "没走通", "暂未",
)


def extract_detail(lines, task_key="", ok=True):
    """从本轮任务日志里挑出一条最有信息量的明细（如「小狗邮箱领取「魔法粉末」」）。"""
    if not lines:
        return ""
    joined = "\n".join(str(s or "") for s in lines)
    # 小狗邮箱：明确记录「领了什么」，别让一堆导航日志把它盖掉
    if task_key in ("plaza", "mail"):
        m = re.findall(r"小狗邮箱领取完成，本次选「(.+?)」", joined)
        if m:
            return "邮箱领取「%s」" % m[-1]
        m = re.findall(r"22:00 轮次兜底，今日 \d+/\d+ 未领满，随便领「(.+?)」", joined)
        if m:
            return "兜底领取「%s」" % m[-1]
        m = re.findall(r"勾上第 \d+ 张「(.+?)」", joined)
        if m:
            return "邮箱领取「%s」" % m[-1]
        if "这个邮箱已经领过" in joined:
            return "邮箱已领过"
        if "没有勾选的礼物" in joined or "没勾选任何礼物" in joined:
            return "未领（未命中勾选）"
        if "地图上没有可领取的红礼盒" in joined:
            return "本轮无红礼盒"
        m2 = re.findall(r"猫薄荷商店完成：买了 \d+ 个「(.+?)」", joined)
        if m2:
            return "猫薄荷「%s」" % m2[-1]
    cands = []
    for s in reversed(lines):
        s = str(s or "").strip()
        if not s or len(s) > 140:
            continue
        if any(n in s for n in _NOISE):
            continue
        if s.startswith("[") and ("完成，用时" in s or "未完成，用时" in s):
            continue
        if any(k in s for k in (_GOOD if ok else _BAD)):
            cands.append(s)
            if len(cands) >= 4:
                break
    if not cands:
        for s in reversed(lines):
            s = str(s or "").strip()
            if s and len(s) <= 140 and not any(n in s for n in _NOISE):
                cands.append(s)
                break
    if not cands:
        return ""
    # 优先带「」的具体条目（礼物名、奖励名）
    best = cands[0]
    for s in cands:
        if "「" in s and "」" in s:
            best = s
            break
    return best[:48]


class TaskProgress:
    """按账号 serial 持久化每日任务完成次数与明细。"""

    def __init__(self, serial):
        safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in str(serial))
        self.path = os.path.join(DATA_DIR, "progress_%s.json" % safe)
        self.data = self._load()

    def _load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}

    def _save(self):
        os.makedirs(DATA_DIR, exist_ok=True)
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False)
            os.replace(tmp, self.path)
        except Exception:
            pass

    @staticmethod
    def _day(ts=None):
        return time.strftime("%Y%m%d", time.localtime(ts or time.time()))

    def _today(self):
        return self.data.setdefault(self._day(), {})

    def record(self, key, ok=True, detail="", ts=None):
        """记录一次任务结果 + 明细；同日同任务累加次数。"""
        if not key:
            return
        ts = ts or time.time()
        day = self._day(ts)
        d = self.data.setdefault(day, {})
        it = d.setdefault(key, {"ok": 0, "fail": 0, "items": [], "last": "", "last_ts": 0})
        if ok:
            it["ok"] = int(it.get("ok") or 0) + 1
        else:
            it["fail"] = int(it.get("fail") or 0) + 1
        it["last_ts"] = int(ts * 1000)
        if detail:
            it["last"] = detail
            items = it.setdefault("items", [])
            if not isinstance(items, list):
                items = []
            items.append({"t": time.strftime("%H:%M", time.localtime(ts)),
                          "d": detail, "ok": bool(ok)})
            it["items"] = items[-MAX_ITEMS:]
        # 只保留最近 KEEP_DAYS 天
        days = sorted(self.data.keys())
        for old in days[:-KEEP_DAYS]:
            self.data.pop(old, None)
        self._save()

    def get(self, key):
        return self._today().get(key, {}) or {}

    def today_all(self):
        return self._today()

    def summary(self):
        d = self._today()
        return {
            "tasks": len(d),
            "ok": sum(1 for v in d.values() if int(v.get("ok") or 0) > 0),
            "total_ok": sum(int(v.get("ok") or 0) for v in d.values()),
            "fail": sum(int(v.get("fail") or 0) for v in d.values()),
        }


def mail_progress(serial):
    """读取小狗邮箱当日领取次数与明细（plaza_state_<serial>.json）。"""
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in str(serial))
    path = os.path.join(DATA_DIR, "plaza_state_%s.json" % safe)
    today = time.strftime("%Y-%m-%d")
    try:
        with open(path, "r", encoding="utf-8") as f:
            d = json.load(f)
        if not isinstance(d, dict) or d.get("mail_day") != today:
            return 0, []
        got = int(d.get("mail_got") or 0)
        items = d.get("mail_got_items")
        return got, list(items) if isinstance(items, list) else []
    except Exception:
        return 0, []
