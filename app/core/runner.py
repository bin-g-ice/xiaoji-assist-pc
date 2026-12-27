# -*- coding: utf-8 -*-
"""每实例任务引擎：按每个任务自己的轮询时间到点才跑，日志进队列供 UI 轮询。"""
import collections
import json
import os
import threading
import time
import traceback

from ..config import TASK_ORDER, DailyState
from . import cooldown as CD, license as LIC, mumusdk, nav, progress, settings, vision as V
from .device import Device, PriorityYield, Stopped
from .paths import DATA_DIR, LOG_DIR

# ★ 2026-12-24：优先时段活动（蛋糕犬 10:00-12:00 / 22:00-24:00）开放前 15 分钟内，
#   长任务（星星塔/裂隙守护者/竞技场等）先不开始，等窗口一开先做活动；已在跑的
#   长任务在两场战斗之间的安全断点让路（dev.yield_point）。
PRIORITY_GUARD_SEC = 15 * 60

# 每个任务自己的轮询间隔（分钟），与手机版 lib/配置.js TASK_CD_DEFAULT 对齐
TASK_INTERVAL_MIN = {
    "production": 10, "gift": 10, "freereward": 10, "wish": 10,
    "daily_checkin": 60,
    "balloon": 15, "train": 10, "trade": 15, "arena": 120,
    "chaos": 240, "lab": 30, "pavilion": 30, "bounty": 30,
    "mine": 10, "pass": 240,
    "soda": 30, "daily_hook": 30, "guide": 60, "star": 60, "farm": 30,
    # 赛季活动票会随时间恢复，轮询放慢到 60 分钟（2026-12-18 用户要求）
    "star_tower": 60, "guardian_battle": 60, "candy_arena": 60, "yanshi": 60, "rift_guardian": 60,
    # 2026-12-23 蛋糕犬大集合：开放时段内 runner 会强制立即到点，这里只是窗口外兜底
    "dog_party": 60,
    "anniversary": 60,
}
DEFAULT_INTERVAL_MIN = 30

# 任务内部读游戏倒计时后 CD.set_sec 用的「子键」→ 任务主键映射。
# 有子键的任务，下次到点 = 最早到点的那个子任务（哪个先好先处理哪个）；
# 其余任务直接用主键同名。这样「能提取游戏内刷新时间的任务」按真实倒计时
# 自动轮询，提取不到的才落到 TASK_INTERVAL_MIN 的固定轮询间隔。
_TASK_CD_KEYS = {
    "mine": ["mine_prospect", "mine_dig", "mine_agar"],
}

# 能「自动识别游戏内刷新时间」的任务：跑任务时会读游戏内倒计时写回 CD，
# 下次到点按真实刷新时间走，不需要玩家手动配轮询间隔（详细配置页不显示该行）。
AUTO_CD_TASKS = {"balloon", "lab", "mine", "train", "wish", "trade"}


class TaskClock:
    """每个任务的上次运行时间（跨重启持久化）。"""

    def __init__(self, serial):
        safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in str(serial))
        self.path = os.path.join(DATA_DIR, "task_last_%s.json" % safe)
        self.data = {}
        try:
            if os.path.exists(self.path):
                with open(self.path, "r", encoding="utf-8") as f:
                    d = json.load(f)
                if isinstance(d, dict):
                    self.data = d
        except Exception:
            self.data = {}

    def last_ms(self, key):
        try:
            return int(self.data.get(key) or 0)
        except Exception:
            return 0

    def due_ms(self, key, minutes):
        """到点时间：任务可以自己指定（比如许愿树按槽位刷新倒计时），否则上次 + 间隔。"""
        try:
            v = int(self.data.get(str(key) + "@due") or 0)
            if v > 0:
                return v
        except Exception:
            pass
        return self.last_ms(key) + max(1, int(minutes)) * 60 * 1000

    def set_due(self, key, due_ms):
        """任务内指定下次到点时间（毫秒时间戳），跨重启保留。"""
        try:
            self.data[str(key) + "@due"] = int(due_ms)
            self.save()
        except Exception:
            pass

    def clear_due(self, key):
        """任务开始跑时清掉指定到点，避免上一轮的安排粘住。"""
        try:
            if self.data.pop(str(key) + "@due", None) is not None:
                self.save()
        except Exception:
            pass

    def mark(self, key):
        self.data[key] = int(time.time() * 1000)
        self.save()

    def save(self):
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False)
            os.replace(tmp, self.path)
        except Exception:
            pass


def _fmt_cd(sec):
    """倒计时文案（带秒，别把 4 分 43 秒说成 4 分钟）。"""
    sec = max(0, int(sec))
    if sec >= 3600:
        return "%d 小时 %02d 分" % (sec // 3600, (sec % 3600) // 60)
    if sec >= 60:
        return "%d 分 %02d 秒" % (sec // 60, sec % 60)
    return "%d 秒" % sec


def task_due_map(serial, keys, registry=None, task_intervals=None):
    """每个任务的下次轮询倒计时（秒）；今日已完成的给 None。

    UI 任务页每秒刷新用；与 _task_due 同源（上次运行 + 轮询间隔 / @due / 游戏内 CD）。
    """
    clock = TaskClock(serial)
    cd = CD.Cooldown(serial)
    state = DailyState(serial)
    now = time.time() * 1000
    out = {}
    for key in keys:
        task = (registry or {}).get(key)
        if state.is_done_today(key, getattr(task, "day_offset_hours", 0) if task else 0):
            out[key] = None
            continue
        try:
            if task is not None and task.in_priority_window():
                out[key] = 0
                continue
        except Exception:
            pass
        iv = (task_intervals or {}).get(key)
        if iv is None:
            iv = TASK_INTERVAL_MIN.get(key, DEFAULT_INTERVAL_MIN)
        due = clock.due_ms(key, iv)
        # 子键任务用映射表，其余任务（热气球/列车/研究室/许愿树/贸易等）与 _cd_until_ms 一样
        # 直接用主键同名冷却：CD.set_sec(key, 秒) 写的游戏内倒计时必须覆盖固定轮询间隔。
        subs = _TASK_CD_KEYS.get(key) or [key]
        vals = [cd.get(k) for k in subs if cd.get(k) > 0]
        if vals:
            due = max(due, min(vals))
        out[key] = max(0, int((due - now + 999) // 1000))
    return out


# ★ 2026-12-06 用户：每 4 小时定时重启一次模拟器实例，防内存泄漏 / 显卡崩溃 / adb 半死。
RESTART_EVERY_SEC = 4 * 3600


def _sec_to_next_mail_window():
    """距离下一个「小狗邮箱窗口开始」还有多少秒（窗口内返回 0）。

    窗口 = 偶数整点前 20 分钟（00:00–00:19 / 02:00–02:19…），与 plaza.mail_window 一致。
    """
    n = time.localtime()
    if n.tm_hour % 2 == 0 and n.tm_min < 20:
        return 0
    h = 2 if n.tm_hour % 2 == 0 else 1
    return h * 3600 - (n.tm_min * 60 + n.tm_sec)


def _cd_thresholds(start):
    """倒计时播报节点（秒，从大到小）：5 分钟档 → 1 分钟档 → 60/30/10 秒。"""
    s = max(0, int(start))
    cand = []
    m = (s // 300) * 300
    while m >= 300:
        cand.append(m)
        m -= 300
    cand.extend([300, 240, 180, 120, 60, 30, 10])
    return sorted({t for t in cand if 0 < t < s}, reverse=True)


class InstanceRunner:
    def __init__(self, inst_cfg, app_cfg, registry):
        self.cfg = dict(inst_cfg)
        self.app_cfg = app_cfg
        self.registry = registry
        self.name = inst_cfg.get("name") or inst_cfg.get("serial")
        self.serial = inst_cfg.get("serial", "")
        self.logs = collections.deque(maxlen=3000)
        self.status = "未连接"
        self.current_task = ""
        self.idle_next = None      # (任务名, 到点时间戳)：空闲/广场驻留的倒计时基准
        self.stats = {"ok": 0, "fail": 0, "rounds": 0}
        # ★ 2026-12-05：每次「开始」后的第一轮无视轮询间隔，所有勾选任务各跑一遍。
        #   否则 chaos(240min)/arena(120min)/pass(240min) 会被间隔挡掉，
        #   用户看到的现象就是「怪物大骚动怎么没去」。任务内部各自有状态判断
        #   （研究室剩余时间、热气球探险、贸易船期、竞技场票数），跑一遍不会重复消耗。
        self._first_round = True
        # 本实例上次重启模拟器/上次开始计时（四小时定时重启计时）。
        # ★ 2026-12-16：跨程序重启持久化（4h 维护节奏不再因更新/重开面板被清零；
        #   停机超过 12h 才重新计时）。同时修复重启失败仍推进计时导致 4h 后才重试。
        self._boot_at = self._load_boot_at()
        self._save_boot_at(self._boot_at)
        self._restart_fail = 0       # 定时重启连续失败次数（最多重试 3 次，别把任务卡死）
        self._retry_at = {}           # 任务失败快速重试：key -> (到点时间戳, 已重试次数)
        self._preempted = set()       # 被优先时段活动插队打断的任务：下次立刻到点继续
        self._clock = None            # 当前 TaskClock（_priority_pending 用）
        self._settle_block = ""       # 收尾被拦截："" / "gate" / "kicked" / "unknown"（画面认不出）
        self._settle_unknown = 0      # 连续「认不出主界面」轮次（触发重启游戏自愈）
        self._stop = threading.Event()
        self._thread = None
        self._log_clean_day = ""
        self.progress = progress.TaskProgress(self.serial)
        self._task_logging = False
        self._task_lines = []
        try:
            self.task_intervals = dict(settings.get("task_intervals", serial=self.serial) or {})
        except Exception:
            self.task_intervals = {}
        self.dev = Device(self.serial, app_cfg.get("adb_path"),
                          logger=self.log, name=self.name)

    # ---------------- 日志 ----------------
    def log(self, msg):
        line = "%s  %s" % (time.strftime("%H:%M:%S"), msg)
        self.logs.append(line)
        if self._task_logging:
            self._task_lines.append(str(msg))
            if len(self._task_lines) > 200:
                self._task_lines = self._task_lines[-200:]
        # 调试日志：桌面「小鸡辅助\调试\日志\<serial>\<日期>.log」，保留最近 14 天
        try:
            safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in str(self.serial))
            d = os.path.join(LOG_DIR, safe)
            os.makedirs(d, exist_ok=True)
            day = time.strftime("%Y-%m-%d")
            if self._log_clean_day != day:
                self._log_clean_day = day
                try:
                    keep = time.time() - 14 * 86400
                    for fn in os.listdir(d):
                        if not fn.endswith(".log"):
                            continue
                        p = os.path.join(d, fn)
                        if os.path.getmtime(p) < keep:
                            os.remove(p)
                except Exception:
                    pass
            path = os.path.join(d, "%s.log" % day)
            with open(path, "a", encoding="utf-8") as f:
                f.write("%s  %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
        except Exception:
            pass

    def drain_logs(self):
        out = []
        while self.logs:
            try:
                out.append(self.logs.popleft())
            except IndexError:
                break
        return out

    # ---------------- 生命周期 ----------------
    def is_running(self):
        return bool(self._thread and self._thread.is_alive() and not self._stop.is_set())

    def busy(self):
        """线程是否还活着（不管有没有收到停止信号）。"""
        return bool(self._thread and self._thread.is_alive())

    def start(self):
        if self.busy():
            if self._stop.is_set():
                self.log("上一轮还在退出中，稍等再点「开始」")
            return False
        self._first_round = True      # 每次点「开始」都让首轮全量检查一次
        self._stop.clear()
        self.dev.abort.clear()
        self._thread = threading.Thread(target=self._loop, name="run-%s" % self.serial, daemon=True)
        self._thread.start()
        return True

    def stop(self, wait=20):
        """点「停止」：先置中断位（正在 sleep/点击的任务会立刻退出），再等线程收尾。

        返回 True 表示线程确实停了；False 表示还在退出中（UI 不要谎报「已停止」）。
        """
        self._stop.set()
        try:
            self.dev.abort.set()
        except Exception:
            pass
        t = self._thread
        if t and t.is_alive():
            t.join(timeout=wait)
        if t and t.is_alive():
            self.status = "正在停止…"
            self.log("停止信号已发出，正在等当前动作退出")
            return False
        self.dev.abort.clear()
        self.status = "已停止"
        self.current_task = ""
        self.idle_next = None
        return True

    # ---------------- 主循环 ----------------
    def _task_list(self):
        keys = self.cfg.get("tasks") or []
        out = []
        for key in keys:
            if key == "plaza":
                continue      # 广场挂机 = 空闲驻留，不占日常任务顺序
            cls = self.registry.get(key)
            if cls:
                out.append(cls())
        order = {k: i for i, (k, _) in enumerate(TASK_ORDER)}
        out.sort(key=lambda t: order.get(t.key, 999))
        return out

    def _interval_of(self, task):
        """该任务的轮询间隔（分钟）：界面自定义优先，否则用默认表。"""
        try:
            v = int((self.task_intervals or {}).get(task.key) or 0)
            if v > 0:
                return v
        except Exception:
            pass
        return TASK_INTERVAL_MIN.get(task.key, DEFAULT_INTERVAL_MIN)

    def _cd_until_ms(self, task):
        """任务内部读游戏倒计时后 CD.set_sec 的冷却到点时间（毫秒）。

        多子键任务取最早到点（哪个子任务先好先处理），没有记录返回 0。
        """
        try:
            cd = CD.Cooldown(self.serial)
            keys = _TASK_CD_KEYS.get(task.key, [task.key])
            vals = []
            for k in keys:
                try:
                    v = cd.get(k)
                except Exception:
                    continue
                if v > 0:
                    vals.append(v)
            return min(vals) if vals else 0
        except Exception:
            return 0

    def _task_due(self, task, clock):
        """任务下次真正到点时间：固定轮询间隔到点 与 游戏内倒计时冷却到点 取较晚者。

        能提取游戏内刷新时间的任务（热气球/列车/研究室/矿山等）会在真实刷新完成后
        才被调度，不再「刷新没完成就去了」；提取不到的仍按轮询间隔兜底。
        """
        # 被优先时段活动插队打断的任务：活动做完立刻继续，不等轮询间隔
        if task.key in getattr(self, "_preempted", ()):
            return 0
        due = clock.due_ms(task.key, self._interval_of(task))
        cd_until = self._cd_until_ms(task)
        if cd_until > due:
            due = cd_until
        # ★ 2026-12-06：任务失败后 10 分钟快速重试（最多 6 次），避免 daily 任务
        #   失败一次就等 4 小时轮询、挂一天红点还补不上（如王国通行证）。
        rt = self._retry_at.get(task.key)
        if rt and rt[0] * 1000 < due:
            due = rt[0] * 1000
        # ★ 2026-12-23：带优先时段的任务（蛋糕犬大集合 10:00-12:00 / 22:00-24:00）：
        #   窗口内立即到点（失败仍按 10 分钟快速重试，不空转）；
        #   窗口外把到点时间提前到下一个开放时刻，到点就醒来优先清票。
        try:
            if task.in_priority_window():
                rt2 = self._retry_at.get(task.key)
                if rt2 and rt2[0] * 1000 > time.time() * 1000:
                    return rt2[0] * 1000
                return 0
            np_at = task.next_priority_at()
            if np_at and np_at < due:
                due = np_at
        except Exception:
            pass
        return due

    def _priority_pending(self, exclude_key=None):
        """当前是否有「优先时段活动」已到点、且没被今日完成/重试冷却挡住（插队判定）。

        返回 Task 或 None。只在任务开始前和安全断点调用（频率低），每次重读 DailyState。
        """
        clock = getattr(self, "_clock", None)
        if clock is None:
            return None
        now = time.time() * 1000
        try:
            state = DailyState(self.serial)
            tasks = self._task_list()
        except Exception:
            return None
        for t in tasks:
            if t.key == exclude_key:
                continue
            try:
                if not t.in_priority_window():
                    continue
            except Exception:
                continue
            if t.daily and state.is_done_today(
                    t.key, getattr(t, "day_offset_hours", 0)):
                continue
            try:
                if self._task_due(t, clock) <= now:
                    return t
            except Exception:
                continue
        return None

    def _next_priority_in(self, tasks, exclude_key=None):
        """最近的优先时段活动还有多少秒开放；已在窗口内返回 0；没有返回 None。"""
        now = time.time()
        best = None
        for t in tasks:
            if t.key == exclude_key:
                continue
            try:
                if t.in_priority_window():
                    return 0.0
                ms = t.next_priority_at()
            except Exception:
                continue
            if not ms:
                continue
            sec = max(0.0, ms / 1000.0 - now)
            if best is None or sec < best:
                best = sec
        return best

    def _upcoming(self, tasks, state, clock, limit=3):
        """按到点时间排序的待跑任务 [(task, due_ms)]，已到点的时间就是过去值。"""
        out = []
        for task in tasks:
            if task.daily and state.is_done_today(
                    task.key, getattr(task, "day_offset_hours", 0)):
                continue
            out.append((task, self._task_due(task, clock)))
        out.sort(key=lambda x: x[1])
        return out[:limit] if limit else out

    def _next_due_wait(self, tasks, state, clock):
        """返回 (毫秒, 最近到点的任务)；有任务已到点则 (0, 该任务)。"""
        now = time.time() * 1000
        up = self._upcoming(tasks, state, clock, limit=0)
        if not up:
            return 10 * 60 * 1000, None
        task, due = up[0]
        if due <= now:
            return 0, task
        return due - now, task

    def _log_next_due(self, head, nxt, wait_s):
        """统一播报「最近任务还有多久到点」；没有待跑任务时说复查。"""
        if nxt is None:
            self.log("%s今天的任务都跑完了 → %s后复查一次" % (head, _fmt_cd(wait_s)))
            return
        self.log("%s最近「%s」还有 %s（%s 到点）"
                 % (head, nxt.label, _fmt_cd(wait_s),
                    time.strftime("%H:%M:%S",
                                  time.localtime(time.time() + wait_s))))

    def idle_countdown_text(self, compact=False):
        """空闲/广场驻留中的最近任务倒计时（UI 状态栏每秒刷新用）。

        compact=True 给账号卡片用：只给「列车 4:43」，别把卡片撑宽。
        """
        d = getattr(self, "idle_next", None)
        if not d:
            return ""
        label, due_at = d
        left = max(0, int(due_at - time.time()))
        if compact:
            if left >= 3600:
                return "%s %d:%02d:%02d" % (label, left // 3600,
                                            (left % 3600) // 60, left % 60)
            return "%s %d:%02d" % (label, left // 60, left % 60)
        return "最近「%s」%s后到点" % (label, _fmt_cd(left))

    def _click_star_candy(self):
        """主界面随机出现的星星糖：识别到就点一下（默认功能）。"""
        try:
            img = self.dev.cap()
            if img is None or not nav.in_main(img):
                return False
            p = V.find_tpl_pos(img, "star_candy.png", (0.0, 0.0, 1.0, 1.0), 0.82)
            if p["score"] >= 0.82:
                self.log("主界面发现星星糖 → 点一下 @(%.3f,%.3f) 分%.2f"
                         % (p["cx"], p["cy"], p["score"]))
                self.dev.tap(p["cx"], p["cy"], "模板:star_candy")
                return True
        except Exception:
            pass
        return False

    def _restart_state_path(self):
        safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in str(self.serial))
        return os.path.join(DATA_DIR, "restart_last_%s.json" % safe)

    def _load_boot_at(self):
        now = time.time()
        try:
            with open(self._restart_state_path(), "r", encoding="utf-8") as f:
                ts = float(json.load(f).get("last_restart_ts") or 0)
            # 4h 维护节奏跨程序重启延续；停机超过 12h 视为新一轮，从现在重新计时
            if 0 <= now - ts <= 12 * 3600:
                return ts
        except Exception:
            pass
        return now

    def _save_boot_at(self, ts):
        try:
            p = self._restart_state_path()
            tmp = p + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"last_restart_ts": ts}, f)
            os.replace(tmp, p)
        except Exception:
            pass

    def _settle(self):
        """公告弹窗 / 标题页 / 加载页 / 资源下载：逐层识别收敛到游戏主界面。

        返回 False 且 self._settle_block 非空 = 被登录/协议页（gate）、顶号弹窗
        （kicked）或未知画面（unknown）拦住，调用方应跳过任务等恢复，不要盲点。
        """
        self._settle_block = ""
        info = {}
        for i in range(3):
            if nav.settle_into_game(self.dev, info=info):
                return True
            if info.get("blocked"):
                self._settle_block = info["blocked"]
                if info["blocked"] == "gate":
                    self.log("收尾被拦截：停在登录/协议页（模拟器重启后未自动登录）→ "
                             "脚本不代勾协议/选登录方式，请手动点「与好友玩」并同意协议，"
                             "或点面板「连接」重启游戏；期间不跑任务")
                else:
                    self.log("收尾被拦截：账号在其他设备登录（顶号弹窗）→ 已尝试点「确认」，"
                             "请检查是否有其他设备在玩；期间不跑任务")
                return False
            if i == 2:
                break
            img = self.dev.cap()
            downloading = False
            if img is not None:
                try:
                    for it in nav.ocr.read_text(img, [0.0, 0.93, 1.0, 1.0]):
                        if "MB" in it["text"].upper() or "%" in it["text"]:
                            downloading = True
                            break
                except Exception:
                    pass
            self.log("还没认出主界面 → 等 15 秒再试（%s）"
                     % ("正在下载资源，耐心等" if downloading else "可能还在加载"))
            self.dev.sleep(15)
        self.log("还是没认出主界面，各任务会按自己的门禁停手，不会盲点")
        self.dev.save_fail_shot("settle_main")
        # ★ 2026-12-24：旧逻辑这里返回 False 但 _settle_block 留空，主循环照旧放行
        #   24 个任务，结果每个任务都在未知界面上按返回键 8 次、白耗 25 分钟。
        #   标记 unknown 让主循环熔断（暂停本轮，连败 3 轮重启游戏自愈）。
        self._settle_block = "unknown"
        try:
            self.dev.note_issue("主界面未认出", "连续 3 次未认出主界面 → 暂停本轮任务",
                                extra={"rotated": self.dev.frame_rotated_streak},
                                tag="settle_main")
        except Exception:
            pass
        return False

    def _loop(self):
        """线程入口：Stopped 收在这一层，保证线程干净退出、状态不再谎报。"""
        settings.set_scope(self.serial)   # 任务里的 settings.get 都读本账号配置
        try:
            self._loop_body()
        except Stopped:
            self.log("收到「停止」→ 当前动作已中断，任务已停下")
        except Exception:
            self.log("主循环异常退出：%s"
                     % traceback.format_exc().strip().splitlines()[-1])
        finally:
            self.status = "已停止"
            self.current_task = ""
            self.idle_next = None

    def _device_lost(self):
        """设备是否处于掉线/截图连续失败状态。"""
        try:
            if int(getattr(self.dev, "cap_fail_streak", 0) or 0) >= 5:
                return True
            return not self.dev.adb.online()
        except Exception:
            return False

    def _recover_device(self, max_wait=180):
        """模拟器/adb 掉线后恢复：等 adb 上线 → 拉起游戏 → 收敛到主界面。

        ★ 2026-12-23：今天 00:40 两台实例同时掉线，任务被拖到失败并进入 10 分钟
          重试，后续任务全废。掉线属于设备问题，不该算任务失败：暂停队列等设备
          回来（必要时重启模拟器 + 拉起游戏），恢复后由调用方重跑当前任务。
        返回 True = 已恢复且游戏可操作。
        """
        self.status = "等待模拟器"
        t0 = time.time()
        self.log("设备掉线 → 暂停队列，等待模拟器恢复（最多 %d 秒）…" % max_wait)
        restarted = False
        while time.time() - t0 < max_wait and not self._stop.is_set():
            try:
                if self.dev.adb.online():
                    break
            except Exception:
                pass
            if not restarted and time.time() - t0 >= 4:
                restarted = True
                self.log("实例仍未在线 → 尝试在后台重新启动模拟器…")
                try:
                    mumusdk.ensure_instance_running(self.dev.serial, self.dev.adb,
                                                    log=self.log, name=self.name)
                except Exception as e:
                    self.log("重启模拟器异常：%s" % e)
            self._sleep_break(3, watch_mail=False)
        try:
            online = self.dev.adb.online()
        except Exception:
            online = False
        if not online:
            self.log("设备恢复超时（%d 秒仍未连上）→ 稍后再试" % max_wait)
            return False
        self.dev.invalidate()
        got = False
        for _ in range(8):
            if self._stop.is_set():
                return False
            if self.dev.cap() is not None:
                got = True
                break
            self._sleep_break(2, watch_mail=False)
        if not got:
            self.log("adb 已在线但截图仍失败 → 稍后再试")
            return False
        try:
            if not self.dev.ensure_game(timeout=60):
                self.log("游戏未能回到前台 → 稍后再试")
                return False
        except Exception as e:
            self.log("拉起游戏异常：%s" % e)
        try:
            nav.back_to_main(self.dev, 8)
        except Exception:
            pass
        self.log("设备已恢复（耗时 %.0f 秒）→ 继续队列" % (time.time() - t0))
        return True

    def _scheduled_restart(self):
        """到点重启模拟器；返回 True 表示本轮已处理（调用方 continue）。

        ★ 2026-12-22：找不到 MuMu 安装目录时旧逻辑每 2 分钟无限重试，
          实例永远停在「定时重启模拟器」、任务全卡住。现在最多重试 3 次，
          仍失败就放弃本轮、1 小时后再试，并把状态恢复成「运行中」。
        """
        if time.time() - self._boot_at < RESTART_EVERY_SEC:
            return False
        self.status = "定时重启模拟器"
        self.log("已连续运行 %.1f 小时 → 定时重启模拟器实例（防内存泄漏/显卡崩溃）"
                 % ((time.time() - self._boot_at) / 3600.0))
        ok = mumusdk.restart_instance(self.dev.serial, self.dev.adb,
                                      log=self.log, name=self.name)
        if ok:
            self._restart_fail = 0
            self._boot_at = time.time()
            self._save_boot_at(self._boot_at)
            self.status = "运行中"
            try:
                self.dev.w, self.dev.h = self.dev.adb.wm_size()
            except Exception:
                pass
            if self.dev.ensure_game():
                self._settle()
            return True

        self._restart_fail += 1
        if self._restart_fail >= 3:
            self.log("定时重启连续 3 次失败 → 放弃本轮，继续跑任务（1 小时后再试）")
            self._boot_at = time.time() - RESTART_EVERY_SEC + 3600
            self._save_boot_at(self._boot_at)
            self._restart_fail = 0
            self.status = "运行中"
            return False
        self._boot_at = time.time() - RESTART_EVERY_SEC + 120
        self._save_boot_at(self._boot_at)
        self.log("定时重启失败 → 2 分钟后再试（第 %d/3 次）" % self._restart_fail)
        self._sleep_break(120)
        return True

    def _loop_body(self):
        # 账号专属轮询间隔可能在运行中改过，重新读一次
        self.task_intervals = dict(settings.get("task_intervals") or {})
        self.status = "连接中"
        self.log("开始连接实例 %s" % self.serial)
        # ★ MuMu 端口被占用时会顺延（16416→16417），配置里的 serial 会过期：
        #   每轮先按实例反查真实端口并跟随，避免「模拟器开着却连不上」。
        try:
            new_serial, _idx = mumusdk.resolve_serial(self.serial, self.name, log=self.log)
            if new_serial and new_serial != self.dev.serial:
                self.log("连接端口跟随实例：%s → %s" % (self.dev.serial, new_serial))
                self.dev.set_serial(new_serial)
        except Exception:
            pass
        # 手动打开的模拟器 adb 端口可能还在初始化 → 多试几次（10 秒）
        self.dev.adb.connect(tries=5, wait=2.0)
        if not self.dev.adb.online():
            self.log("模拟器未连接 → 尝试在后台启动该实例…")
            mumusdk.ensure_instance_running(self.dev.serial, self.dev.adb,
                                            log=self.log, name=self.name)
        if not self.dev.adb.online():
            self.status = "离线"
            self.log("实例离线：检查模拟器是否启动、端口是否正确（MuMu 多开 16448/16384…）")
            return
        self.dev.w, self.dev.h = self.dev.adb.wm_size()
        self.status = "运行中"
        if self.dev.ensure_game():
            self._settle()     # 冷启动：公告 X → 下载数据 → 点击开始 → 主界面
        state = DailyState(self.serial)
        clock = TaskClock(self.serial)
        self._clock = clock

        lic_bad = False
        while not self._stop.is_set():
            # 授权门禁：试用/激活过期就暂停执行（激活后自动恢复）
            lst = LIC.local_state()
            if not lst.get("ok", True):
                if not lic_bad:
                    lic_bad = True
                    self.status = "授权已过期"
                    self.log("授权已过期 → 请到 PC 面板「激活」页输入卡密（%s）"
                             % lst.get("msg", ""))
                self._sleep_break(300)
                continue
            lic_bad = False

            # ★ 2026-12-06 用户：每 4 小时重启一次模拟器实例，防内存泄漏/显卡崩溃/adb 半死。
            #   只在任务间隙做，不打断正在跑的任务；重启后收敛游戏回主界面再继续。
            if self._scheduled_restart():
                continue

            # ★ 2026-12-07：整点小狗邮箱窗口补偿（不靠广场驻留碰运气）
            try:
                self._mail_window_tick()
            except Exception as e:
                self.log("[邮箱] 检查异常：%s" % e)

            tasks = self._task_list()
            if not tasks:
                self.log("没有勾选任何任务，空闲")
                self.status = "空闲（无任务）"
                self._sleep_break(60)
                continue

            now = time.time() * 1000
            due = []
            first = self._first_round
            for task in tasks:
                if task.daily and state.is_done_today(
                        task.key, getattr(task, "day_offset_hours", 0)):
                    continue
                if first or now >= self._task_due(task, clock):
                    due.append(task)
            if first:
                self._first_round = False
                # ★ 2026-12-05 用户：每次停止再启动，第一轮要真进游戏看一遍，
                #   不能用上次存的 cd_*.json 倒计时直接跳过。清掉本实例 CD 缓存后，
                #   cd.ready() 必然放行，任务进游戏读真实倒计时再写回缓存。
                try:
                    CD.Cooldown(self.serial).clear_all()
                except Exception:
                    pass
                self.log("首轮：%d 个任务全部检查一遍（不看轮询间隔和上次缓存冷却）" % len(due))

            if not due:
                wait_ms, nxt = self._next_due_wait(tasks, state, clock)
                wait_s = max(30, int(wait_ms / 1000))
                self.status = "等待任务冷却"
                self._log_next_due("任务都在冷却：", nxt, wait_s)
                if "plaza" in (self.cfg.get("tasks") or []) and wait_s >= 120:
                    self._plaza_residence(min(wait_s, 1800), nxt, wait_ms)
                else:
                    self.idle_next = ((nxt.label if nxt else "复查"),
                                      time.time() + wait_s)
                    self._sleep_break(self._mail_wait_cap(min(wait_s, 1800)))
                    self.idle_next = None
                continue

            # 有任务到点：确保游戏在前台并收敛到主界面
            if not self.dev.ensure_game():
                if not self.dev.adb.online():
                    self.status = "等待模拟器"
                    self.log("实例掉线 → 尝试在后台重新启动模拟器…")
                    mumusdk.ensure_instance_running(self.dev.serial, self.dev.adb,
                                                log=self.log, name=self.name)
                    continue
                self.status = "等待游戏"
                self.log("游戏没进到前台 → 暂不执行任务")
                self._sleep_break(60)
                continue
            if not self._settle() and self._settle_block:
                if self._settle_block == "gate":
                    self.status = "等待人工登录"
                    self.log("停在登录/协议页 → 本轮不执行任务（需人工处理后自动恢复），120 秒后再收尾")
                    self._sleep_break(120)
                elif self._settle_block == "unknown":
                    # ★ 2026-12-24 画面认不出熔断：截图方向/分辨率异常、游戏渲染卡住时，
                    #   与其让 24 个任务逐个按返回空转，不如先停一轮；连续 3 轮重启游戏自愈。
                    self._settle_unknown += 1
                    self.status = "画面异常，暂停任务"
                    self.log("画面持续认不出（连续第 %d 轮）→ 本轮不跑任务，60 秒后再试"
                             % self._settle_unknown)
                    if self._settle_unknown >= 3:
                        self._settle_unknown = 0
                        self.log("连续 3 轮认不出主界面 → 重启游戏尝试自愈")
                        try:
                            self.dev.adb.force_stop()
                            self.dev.invalidate()
                            self.dev.ensure_game(timeout=60)
                        except Exception as e:
                            self.log("重启游戏异常：%s" % e)
                    self._sleep_break(60)
                else:
                    self.status = "等待处理顶号"
                    self.log("账号顶号弹窗未解除 → 本轮不执行任务（请检查其他设备），120 秒后再收尾")
                    self._sleep_break(120)
                continue
            self._settle_unknown = 0
            self._click_star_candy()

            self.stats["rounds"] += 1
            self.log("======== 第 %d 轮：%d/%d 个任务到点 ========"
                     % (self.stats["rounds"], len(due), len(tasks)))
            # ★ 2026-12-23：开放时段任务（蛋糕犬大集合）到点时排最前，先清票再做其他任务
            def _prio(t):
                try:
                    return 0 if t.in_priority_window() else 1
                except Exception:
                    return 1
            run_order = sorted([t for t in tasks if t in due],
                               key=lambda t: (_prio(t), tasks.index(t)))
            for task in run_order:
                if self._stop.is_set():
                    break
                if task.daily and state.is_done_today(
                        task.key, getattr(task, "day_offset_hours", 0)):
                    continue
                # ★ 2026-12-24：优先时段活动（蛋糕犬 10:00-12:00 / 22:00-24:00）快开放了
                #   → 长任务（星星塔/裂隙守护者/竞技场…）先别开始，等到点先做活动。
                #   否则 09:49 开打 40 分钟的裂隙，10:00 蛋糕犬窗口被整段吃掉。
                if getattr(task, "long_running", False):
                    try:
                        pending = [t for t in tasks
                                   if not (t.daily and state.is_done_today(
                                       t.key, getattr(t, "day_offset_hours", 0)))]
                        psec = self._next_priority_in(pending, exclude_key=task.key)
                    except Exception:
                        pending, psec = [], None
                    if psec is not None and 0 < psec <= PRIORITY_GUARD_SEC:
                        pt = None
                        for _t in pending:
                            try:
                                if _t.key != task.key and _t.next_priority_at():
                                    pt = _t
                                    break
                            except Exception:
                                continue
                        wait_s = max(1, int(psec) + 1)
                        self.log("[%s] 「%s」约 %d 秒后开放 → 长任务先让路，等它开放先做活动"
                                 % (task.label, pt.label if pt else "优先活动", wait_s))
                        self.status = "等待优先活动"
                        self.idle_next = ((pt.label if pt else "优先活动"),
                                          time.time() + wait_s)
                        self._sleep_break(min(wait_s, 1800))
                        self.idle_next = None
                        break
                # ★ 2026-12-07：邮箱窗口插队——任务批次可能连着跑 20 多分钟
                #   （竞技场/推图），窗口就被整批吃掉。每个任务之间补一次邮箱检查。
                try:
                    self._mail_window_tick()
                except Exception as e:
                    self.log("[邮箱] 检查异常：%s" % e)
                if self._stop.is_set():
                    break
                # ★ 2026-12-23：进任务前先看设备是否掉线，避免把任务跑在死 adb 上刷失败
                if self._device_lost():
                    self.status = "等待模拟器"
                    self.log("任务开始前发现设备掉线 → 先尝试恢复")
                    if not self._recover_device():
                        self.log("设备未恢复 → 本轮任务先不做，稍后重试")
                        break
                    if self._stop.is_set():
                        break
                self.current_task = task.label
                self.dev.task_label = task.label
                self.status = "运行中：" + task.label
                self.log("---- 任务：%s ----" % task.label)
                self.dev.save_step_shot("task_%s_start" % task.key)
                t0 = time.time()
                # ★ 2026-12-24：收集本轮任务日志，结束后提取「做了什么 / 领了什么」写进进度
                self._task_lines = []
                self._task_logging = True
                # 任务自己排的「到点时间」只在没开始跑之前有效，这里先清掉
                try:
                    clock.clear_due(task.key)
                except Exception:
                    pass
                self.dev.clock = clock
                # ★ 2026-12-24：长任务在两场战斗之间调 dev.yield_point()，
                #   优先时段活动到点就抛 PriorityYield 让路（不打断正在进行的战斗）
                self.dev.yield_check = (lambda k=task.key:
                                        self._priority_pending(exclude_key=k) is not None)
                try:
                    ok = bool(task.run(self.dev))
                except PriorityYield:
                    self._task_logging = False
                    self.dev.task_label = ""
                    self.current_task = ""
                    pt = self._priority_pending(exclude_key=task.key)
                    self._preempted.add(task.key)
                    self.log("[%s] 「%s」已到开放时段 → 让路插队：先做活动，做完马上回来继续本任务"
                             % (task.label, pt.label if pt else "优先活动"))
                    self.status = "让路给优先活动"
                    try:
                        nav.back_to_main(self.dev, 6)
                    except Exception:
                        pass
                    self.dev.sleep(1.0)
                    continue
                except Exception:
                    tb = traceback.format_exc().strip()
                    self.log("[%s] 异常：%s" % (task.label, tb.splitlines()[-1]))
                    traceback.print_exc()
                    # ★ 2026-12-24：任务抛异常 = 步骤肯定和预期不一致，进问题收集（带堆栈）
                    try:
                        self.dev.note_issue("任务运行异常", tb.splitlines()[-1],
                                            extra={"task": task.key, "traceback": tb[-1500:]},
                                            tag="task_%s_exc" % task.key)
                    except Exception:
                        pass
                    ok = False
                finally:
                    self.dev.yield_check = None
                # ★ 2026-12-23：任务跑到一半设备掉线（截图/点击全失败）→ 不算任务失败，
                #   恢复设备后重跑本任务一次（悬赏/竞技场等会从当前界面继续）。
                if not ok and not getattr(task, "defer_until", None) and self._device_lost():
                    self.log("[%s] 中途设备掉线 → 先恢复设备，再重跑本任务一次" % task.label)
                    if self._recover_device():
                        t1 = time.time()
                        try:
                            ok = bool(task.run(self.dev))
                        except Exception:
                            self.log("[%s] 重跑异常：%s"
                                     % (task.label, traceback.format_exc().strip().splitlines()[-1]))
                            ok = False
                        self.log("[%s] 恢复后重跑用时 %.1fs" % (task.label, time.time() - t1))
                # ★ 无条件计算本任务总耗时（含可能的恢复/重跑），绝不能只在重试分支里赋值，
                #   否则普通任务走完会在下面的日志里抛 UnboundLocalError: took，把主循环打挂。
                took = time.time() - t0
                self._task_logging = False
                try:
                    self.progress.record(
                        task.key, ok,
                        progress.extract_detail(self._task_lines, task.key, ok))
                except Exception:
                    pass
                if ok:
                    self.stats["ok"] += 1
                    self.log("[%s] 完成，用时 %.1fs" % (task.label, took))
                    self._retry_at.pop(task.key, None)
                    if task.daily:
                        done_flag = task.completed_today if task.completed_today is not None else True
                        if done_flag:
                            state.mark_today(task.key, getattr(task, "day_offset_hours", 0))
                else:
                    # ★ 2026-12-23：任务自排「稍后再来」（如蛋糕犬大集合不在开放时段）
                    #   → 不算失败、不存失败图、不进入 10 分钟重试，按 defer_until 叫醒
                    if getattr(task, "defer_until", None):
                        du = int(task.defer_until)
                        task.defer_until = None
                        try:
                            clock.set_due(task.key, du)
                        except Exception:
                            pass
                        # 旧失败重试时间作废：否则窗口外会每 10 分钟被叫醒一次又立刻推迟
                        self._retry_at.pop(task.key, None)
                        self.log("[%s] 本轮跳过，已约到 %s 再执行"
                                 % (task.label,
                                    time.strftime("%m-%d %H:%M", time.localtime(du / 1000.0))))
                        self.current_task = ""
                        self.status = "等待任务冷却"
                        try:
                            nav.back_to_main(self.dev, 6)
                        except Exception:
                            pass
                        self.dev.sleep(1.0)
                        continue
                    self.stats["fail"] += 1
                    self.log("[%s] 未完成，用时 %.1fs" % (task.label, took))
                    # ★ 2026-12-06：任务自己判定「今天确实做完了」时也要写标记
                    #   （繁星岛面板三条已完成、只是没有可点的奖励 → run 返回 False，
                    #    以前永远不写标记，每天每轮都再进去一次）
                    marked = False
                    if task.daily and task.completed_today is True:
                        state.mark_today(task.key, getattr(task, "day_offset_hours", 0))
                        self.log("[%s] 任务自报今日已完成 → 标记，今天不再进" % task.label)
                        self._retry_at.pop(task.key, None)
                        marked = True
                    # ★ 2026-12-06：失败后 10 分钟快速重试（最多 6 次），
                    #   别让 daily 任务失败一次就等 4 小时轮询（通行证红点挂一天）。
                    if not marked:
                        n = self._retry_at.get(task.key, (0, 0))[1] + 1
                        if n <= 6:
                            self._retry_at[task.key] = (time.time() + 600, n)
                            self.log("[%s] 失败第 %d 次 → 10 分钟后快速重试" % (task.label, n))
                        else:
                            self._retry_at.pop(task.key, None)
                            self.log("[%s] 已连续失败 %d 次 → 回到正常轮询间隔" % (task.label, n - 1))
                    self.dev.save_fail_shot("task_" + task.key)
                    # ★ 2026-12-24：任务未完成也进问题收集（截图+上下文日志，方便事后对照步骤改）
                    try:
                        self.dev.note_issue("任务未完成", task.label + " 未完成",
                                            extra={"task": task.key, "took": round(took, 1)},
                                            tag="task_" + task.key)
                    except Exception:
                        pass
                clock.mark(task.key)
                self._preempted.discard(task.key)
                self.dev.task_label = ""
                self.dev.save_step_shot("task_%s_end" % task.key)
                # 任务之间统一回主界面（好友/商店等全屏面板不关会拖垮后续任务）
                try:
                    nav.back_to_main(self.dev, 6)
                except Exception:
                    pass
                self.dev.sleep(2.0)

            self.current_task = ""
            self.status = "等待任务冷却"
            self._click_star_candy()
            wait_ms, nxt = self._next_due_wait(tasks, state, clock)
            if wait_ms <= 0:
                continue
            wait_s = max(30, int(wait_ms / 1000))
            self._log_next_due("本轮结束：", nxt, wait_s)
            if "plaza" in (self.cfg.get("tasks") or []) and wait_s >= 120:
                self._plaza_residence(min(wait_s, 1800), nxt, wait_ms)
            else:
                self.idle_next = ((nxt.label if nxt else "复查"),
                                  time.time() + wait_s)
                self._sleep_break(self._mail_wait_cap(min(wait_s, 1800)))
                self.idle_next = None
        self.status = "已停止"

    def _sleep_break(self, seconds, watch_mail=True):
        """可中断等待。

        ★ 2026-12-07 用户：「小狗邮箱不是有插队吗」。邮箱检查原来只在主循环
          开头做一次，等待/驻留动辄 5~30 分钟：从 01:55 睡到 02:25 就整整
          错过 02:00 那一段 20 分钟窗口。现在把长等待截断到窗口开始那一刻，
          醒来先处理邮箱，再继续等。
        """
        seconds = max(1, int(seconds))
        if watch_mail:
            to_win = _sec_to_next_mail_window()
            if 0 < to_win < seconds:
                seconds = to_win + 1
        end = time.time() + seconds
        while time.time() < end and not self._stop.is_set():
            time.sleep(1.0)

    def _mail_wait_cap(self, cap):
        """邮箱窗口里还有没走通的邮箱 → 等待不超过 90 秒，好在窗口内接着重试。"""
        try:
            from ..tasks.plaza import PlazaTask, mail_window
            if mail_window() and PlazaTask().mail_due(self.dev):
                return min(int(cap), 90)
        except Exception:
            pass
        return cap

    def _mail_window_tick(self):
        """整点小狗邮箱补偿：不依赖广场驻留，窗口内每轮都补一次。

        ★ 2026-12-07 用户：「小狗邮箱挂好久了 2 点整有正常进去采集吗」。
          原来邮箱只在 `_plaza_residence()` 的驻留循环里每 30 秒查一次，
          只要那个 20 分钟窗口正在跑任务（实测 12 点那轮在打竞技场），
          或者正在等待冷却但没有广场驻留，整段窗口就被跳过，一整天采不到。
        """
        from ..tasks.plaza import PlazaTask, mail_window
        if not mail_window():
            return
        task = PlazaTask()
        try:
            if not task.mail_due(self.dev):
                return
        except Exception:
            return
        self.log("[邮箱] 进入整点小狗邮箱窗口 → 主动进广场采集")
        if not self.dev.ensure_game():
            self.log("[邮箱] 游戏没在前台 → 下轮再试")
            return
        if not task._ensure_plaza(self.dev):
            self.log("[邮箱] 进广场失败 → 下轮再试")
            return
        self.status = "小狗邮箱"
        try:
            task.visit_tasks(self.dev)      # 内部只处理本窗口一次
        except Exception as e:
            self.log("[邮箱] 采集异常：%s" % e)
        try:
            task._leave_plaza(self.dev)
        except Exception:
            try:
                nav.back_to_main(self.dev)
            except Exception:
                pass
        self.status = "运行中"

    def _plaza_residence(self, seconds, nxt=None, wait_ms=0):
        """空闲驻留：进广场挂机等下一轮，而不是领完奖励就离开。

        挂机期间日志会持续播报「最近任务」的倒计时（5 分钟一档 → 1 分钟一档 →
        60/30/10 秒），到点立刻离开广场回主界面，不再干等满驻留时长。
        """
        from ..tasks.plaza import PlazaTask
        task = PlazaTask()
        # 倒计时基准用调用方给的到点时间，进广场花的十几秒不往里算
        due_at = time.time() + max(0, int(wait_ms)) / 1000.0
        if nxt is None:
            due_at = time.time() + max(0, int(seconds))
        self.idle_next = ((nxt.label if nxt else "复查"), due_at)
        if not task._ensure_plaza(self.dev):
            self.log("[广场] 进广场失败 → 5 分钟后重试")
            self._sleep_break(min(300, max(1, int(seconds))))
            self.idle_next = None
            return
        self.status = "挂机中 · 广场驻留"
        if nxt is not None:
            self.log("[广场] 进入广场驻留：最近「%s」还有 %s（%s 到点）"
                     % (nxt.label, _fmt_cd(due_at - time.time()),
                        time.strftime("%H:%M:%S", time.localtime(due_at))))
        else:
            self.log("[广场] 进入广场驻留 %d 秒（没有待跑任务）" % int(seconds))
        try:
            task.visit_tasks(self.dev)      # 猫薄荷（每天一次）+ 整点小狗邮箱
        except Exception:
            pass
        try:
            task._claim_idle(self.dev, keep_panel=False)
        except Exception:
            pass
        t0 = time.time()
        last_claim = time.time()
        marks = _cd_thresholds(seconds) if nxt is not None else []
        mi = 0
        due_hit = False
        while not self._stop.is_set() and time.time() - t0 < int(seconds):
            # 最后 1 分钟改成 10 秒一查，倒计时能播到 10 秒档、到点也不会晚走 30 秒
            step = 30 if (nxt is None or due_at - time.time() > 60) else 10
            self._sleep_break(step)
            if self._stop.is_set():
                self.log("[广场] 已停止 → 停留在广场")
                self.idle_next = None
                return
            remain = due_at - time.time()
            if nxt is not None:
                if remain <= 0:
                    self.log("[广场] 最近「%s」到点 → 离开广场回主界面跑任务"
                             % nxt.label)
                    due_hit = True
                    break
                # 倒计时播报：到 5 分钟档 / 1 分钟档 / 60·30·10 秒各说一次
                if mi < len(marks) and remain <= marks[mi]:
                    mi += 1
                    self.log("[广场] 挂机中：最近「%s」还有 %s（%s 到点）"
                             % (nxt.label, _fmt_cd(remain),
                                time.strftime("%H:%M:%S",
                                              time.localtime(due_at))))
            # 邮箱窗口：每 30 秒检查一次（窗口只有 20 分钟）
            try:
                if task.mail_due(self.dev):
                    task.visit_tasks(self.dev)
            except Exception:
                pass
            # 每 30 分钟：查猫薄荷并再收一次挂机奖励
            if time.time() - last_claim >= 30 * 60:
                try:
                    task.visit_tasks(self.dev)
                except Exception:
                    pass
                try:
                    task._claim_idle(self.dev, keep_panel=False)
                except Exception:
                    pass
                last_claim = time.time()
        self.idle_next = None
        try:
            task._leave_plaza(self.dev)
        except Exception:
            try:
                nav.back_to_main(self.dev, 6)
            except Exception:
                pass
        still_plaza = False
        try:
            still_plaza = bool(task._in_plaza(self.dev))
        except Exception:
            pass
        if still_plaza:
            # ★ 2026-12-16：旧逻辑不管有没有离开都打「已离开广场」，实际被
            #   「目前无法使用广场服务器」弹窗卡在广场 1 小时没人发现。
            self.log("[广场] 离开失败：仍停在广场 → 收尾/任务会继续识别弹窗并重试")
        else:
            self.log("[广场] 已离开广场 → 回主界面%s"
                     % ("（最近任务已到点）" if due_hit else ""))
        self.status = "等待下一轮"

    # ---------------- 单项功能 ----------------
    def run_solo(self, key, interval=10, rounds=0):
        """单项功能：手机版只有「竞技场刷场 / 推图」两项。

        rounds>0 时竞技场打满局数自动结束；0 = 直到点「停止」。
        """
        cls = self.registry.get(key)
        if not cls:
            self.log("未知单项功能：%s" % key)
            return False
        if self.busy():
            self.log("已有任务在跑，先点「停止」再启动单项功能")
            return False
        st = LIC.local_state()
        if not st.get("ok", True):
            self.log("授权已过期 → 请先到「激活」页输入卡密（%s）" % st.get("msg", ""))
            return False
        self.solo_rounds = max(0, int(rounds or 0))
        self.solo_done = 0
        self._stop.clear()
        self.dev.abort.clear()
        self._thread = threading.Thread(target=self._solo_loop,
                                        args=(cls, interval, self.solo_rounds),
                                        name="solo-%s" % self.serial, daemon=True)
        self._thread.start()
        return True

    def _solo_loop(self, cls, interval=10, rounds=0):
        settings.set_scope(self.serial)   # 单项功能也用本账号的打法/局数
        try:
            self._solo_body(cls, interval, rounds)
        except Stopped:
            self.log("收到「停止」→ 单项功能已中断")
        except Exception:
            self.log("单项功能异常退出：%s"
                     % traceback.format_exc().strip().splitlines()[-1])
        finally:
            self.status = "已停止"
            self.current_task = ""

    def _solo_progress(self, done, wins, losses, draws, rounds=0):
        """单项刷场实时进度：task 每打完一场就回调，状态栏不再停在 0/N 局。"""
        self.solo_done = int(done or 0)
        self.solo_wins = int(wins or 0)
        self.solo_losses = int(losses or 0)
        self.solo_draws = int(draws or 0)
        if not rounds:
            return
        tail = ""
        if self.solo_wins or self.solo_losses or self.solo_draws:
            tail = " · 胜%d 负%d" % (self.solo_wins, self.solo_losses)
            if self.solo_draws:
                tail += " 平%d" % self.solo_draws
        self.current_task = "%d/%d 局%s" % (min(self.solo_done, rounds), rounds, tail)

    def _solo_body(self, cls, interval=10, rounds=0):
        task = cls()
        title = "竞技场刷场" if task.key == "arena" else "推图"
        self.status = "单项：" + title
        self.current_task = ("0/%d 局" % rounds) if (rounds and task.key == "arena") else "准备中"
        self.log("---- 单项功能：%s（%s）----" % (
            title,
            ("目标 %d 局" % rounds) if rounds and task.key == "arena"
            else "只跑这一项，点「停止」结束"))
        if self._stop.is_set():          # 启动瞬间就被点了停止，别再白等连接
            return
        self.dev.adb.connect(tries=5, wait=2.0)
        if self._stop.is_set():
            return
        if not self.dev.adb.online():
            self.log("模拟器未连接 → 尝试在后台启动该实例…")
            mumusdk.ensure_instance_running(self.dev.serial, self.dev.adb,
                                                log=self.log, name=self.name)
        if self._stop.is_set():
            return
        if not self.dev.adb.online():
            self.status = "离线"
            self.log("实例离线，无法执行单项功能")
            return
        if not self.dev.ensure_game():
            self.status = "等待游戏"
            self.log("游戏没进到前台 → 单项功能取消")
            return
        self._settle()
        done = 0
        self.solo_wins = 0
        self.solo_losses = 0
        self.solo_draws = 0
        while not self._stop.is_set():
            st = LIC.local_state()
            if not st.get("ok", True):
                self.log("授权已过期 → 单项功能暂停（%s）" % st.get("msg", ""))
                self._sleep_break(60)
                continue
            if task.key == "arena" and rounds and done >= rounds:
                break
            remain = max(0, rounds - done) if rounds else 0
            self.dev.save_step_shot("solo_%s_start" % task.key)
            t0 = time.time()
            try:
                if task.key == "arena":
                    # 单项刷场对齐手机版：不读票数、票完买 1 张继续、失败重试不自己退出
                    # 进度回调：每打完一场立刻刷新「N/999 局 · 胜W 负L」
                    base_done = done
                    bw, bl, bd = self.solo_wins, self.solo_losses, self.solo_draws
                    task.progress_cb = (lambda dn, w, l, d, b=base_done,
                                        x=bw, y=bl, z=bd: self._solo_progress(
                                            b + dn, x + w, y + l, z + d, rounds))
                    ok = bool(task.run(self.dev, max_battles=remain, solo=True))
                    done += int(getattr(task, "battles_done", 0) or 0)
                else:
                    ok = bool(task.run(self.dev))
            except Exception:
                self.log("[%s] 异常：%s" % (
                    title, traceback.format_exc().strip().splitlines()[-1]))
                ok = False
            took = time.time() - t0
            if rounds and task.key == "arena":
                self._solo_progress(done, self.solo_wins, self.solo_losses,
                                    self.solo_draws, rounds)
            else:
                self.solo_done = done
            if rounds and task.key == "arena":
                tail = " · 胜%d 负%d" % (self.solo_wins, self.solo_losses)
                if self.solo_draws:
                    tail += " 平%d" % self.solo_draws
            else:
                tail = ""
            self.log("[%s] %s，用时 %.1fs%s" % (
                title, "完成" if ok else "未完成", took,
                ("（%d/%d 局%s）" % (min(done, rounds), rounds, tail))
                if rounds and task.key == "arena" else ""))
            self.dev.save_step_shot("solo_%s_end" % task.key)
            if task.key == "arena" and rounds and done >= rounds:
                self.log("单项功能：%s 完成 %d/%d 局，自动结束" % (title, rounds, rounds))
                break
            if task.key == "push" and not ok:
                self.log("推图：没有可继续推进的关卡，单项功能正常结束")
                break
            self._sleep_break(max(1, int(interval)))
        self.status = "已停止"
        self.current_task = ""

    # ---------------- 手动任务 ----------------
    def run_once(self, key):
        """手动单跑一个任务（UI「测试」按钮）。"""
        cls = self.registry.get(key)
        if not cls:
            self.log("未知任务：%s" % key)
            return
        lst = LIC.local_state()
        if not lst.get("ok", True):
            self.log("授权已过期 → 请先到「激活」页输入卡密（%s）" % lst.get("msg", ""))
            return

        def _one():
            settings.set_scope(self.serial)
            self.dev.adb.connect(tries=5, wait=2.0)
            if not self.dev.adb.online():
                self.log("模拟器未连接 → 尝试在后台启动该实例…")
                mumusdk.ensure_instance_running(self.dev.serial, self.dev.adb,
                                                log=self.log, name=self.name)
            if not self.dev.adb.online():
                self.status = "离线"
                self.log("实例离线，无法执行测试任务")
                return
            if not self.dev.ensure_game():
                self.status = "等待游戏"
                self.log("游戏没进到前台 → 单测取消")
                return
            self._settle()
            task = cls()
            self.status = "测试：" + task.label
            self.log("---- 手动测试：%s ----" % task.label)
            try:
                ok = bool(task.run(self.dev))
                self.log("[%s] %s" % (task.label, "完成" if ok else "未完成"))
            except Stopped:
                self.log("[%s] 已按「停止」中断" % task.label)
            except Exception:
                self.log("[%s] 异常：%s" % (task.label, traceback.format_exc().strip().splitlines()[-1]))
            finally:
                self.status = "已停止"
                self.current_task = ""

        if self.busy():
            self.log("已有任务在跑，忽略手动测试")
            return False
        self._stop.clear()
        self.dev.abort.clear()
        # 也挂到 self._thread 上，「停止」按钮才能中断单测
        self._thread = threading.Thread(target=_one, name="test-%s" % self.serial, daemon=True)
        self._thread.start()
        return True
