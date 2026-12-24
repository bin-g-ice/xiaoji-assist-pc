# -*- coding: utf-8 -*-
"""设备上下文：截图缓存 / 点击（带轻量证据门禁）/ 失败截图 / 日志。"""
import collections
import hashlib
import os
import re
import shutil
import threading
import time

import cv2
import numpy as np

from . import issues, mumusdk
from .adb import Adb, GAME_PKG
from .paths import BASE_DIR, DATA_DIR, FAILS_DIR, STEP_DIR
from .vision import imwrite_unicode

# 「认不出界面」类日志关键词：命中就自动存一张现场截图
# （见 Device._shot_unrecognized，全任务统一兜底）
UI_UNRECOG = ("认不出", "没认出", "未命中", "识别不到", "对不上",
              "不在主界面", "没找到", "找不到")
# 这些是「没认出 A，但已经用 B 兜底成功/正常空状态」，不是卡死，别刷截图
UI_SOFT = ("模板命中", "OCR", "不盲点", "跳过", "没有可领", "继续等",
           "固定点", "拖动", "→ 点", "→ OCR",
           # 2026-12-14 那台设备 600 张失败截图实测：以下是正常等待/空状态，不是卡死
           "竞技场结算推进",        # 战斗中还没到结算页，本来就不该有「点击继续」
           "第一帧：绿色",          # 列车「全部交货」还是灰的（货没集齐），等即可
           "归来车头",              # 同一帧里「归来车头未命中」只是说明车还没回来
           "宝箱结算层",            # 许愿树倒计时=已领完，wish.py 单独处理
           "结算层认不出「领取奖励",  # 绿钩白雾过场帧
           "已获得」结算层",
           # 2026-12-20 用户：重试/加载中间态不是卡死，别刷失败截图
           "可能在加载",            # 热气球界面没出来，等 2 秒重试
           "暂未打开")


def normalize_frame(img):
    """把旋转 90° 的竖屏截图纠正回横屏；返回 (img, rotated)。

    ★ 2026-12-24：16448 定时重启后，MuMu 共享内存/adb 连续约 2 小时返回
    1080x1920 竖屏帧（实际是横屏画面逆时针旋转了 90°）。所有模板/OCR 坐标
    都按 1920x1080 横屏写，竖屏帧下全部错位：_settle 认不出主界面、
    back_to_main 按返回 8 次也关不掉公告弹窗，4 个任务白耗 25 分钟全失败。
    在截图统一入口纠正，保证识别与点击坐标系始终一致。
    方向由实机夹具锁死（见 tests/test_frame_orientation.py）：顺时针旋转会
    让文字上下颠倒、公告 X 模板分掉到阈值以下。
    """
    if img is None:
        return None, False
    h, w = img.shape[:2]
    if h > w:
        return np.ascontiguousarray(cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE)), True
    return img, False


class Stopped(BaseException):
    """用户点了「停止」→ 立刻中断当前任务。

    继承 BaseException 是故意的：任务代码里到处是 `except Exception`，
    用普通 Exception 会被当成「这一步失败」吞掉，然后继续往下点。
    用 BaseException 才能一路穿到主循环，真正停下来。
    """


class PriorityYield(BaseException):
    """长任务在安全断点给「优先时段活动」（蛋糕犬 10:00-12:00 / 22:00-24:00）让路。

    只在任务显式调用 dev.yield_point() 的位置抛（两场战斗之间），不会打断正在进行的
    战斗/结算；继承 BaseException，避免被任务里的 `except Exception` 吞掉。
    """


class Device:
    def __init__(self, serial, adb_path=None, logger=None, name=None):
        self.serial = serial
        self.tag = serial        # 逻辑账号标识（目录/截图命名），不随端口跟随变化
        self.name = name or serial
        self.adb = Adb(serial, adb_path)
        self.logger = logger
        self.abort = threading.Event()   # 置位后 sleep/tap/swipe/back 立即抛 Stopped
        self.w, self.h = 1920, 1080
        self._frame = None
        self._frame_at = 0.0
        self._claim = None          # (nx, ny, src, ts)
        self._shot_at = {}
        self._shot_hash_at = {}     # 同一画面用不同 tag 重复存图 → 只留第一张
        self.strict_tap = False     # True 时无证据固定点直接拒绝
        self.use_sdk = True         # MuMu 共享内存截图优先（快 ~10 倍），失败回退 adb
        self.step_shots = False     # 开发者模式「每步截图」开关（由 UI 同步）
        self.cap_fail_streak = 0    # 连续截图失败次数（runner 据此判断设备掉线）
        self.frame_rotated_streak = 0  # 连续纠正的竖屏帧数（>0 说明截图方向异常）
        self._rot_log_at = 0.0      # 方向异常日志限频
        self._step_seq = 0
        self._step_day = ""
        self._step_count = 0
        self._step_clean_day = ""
        self.task_label = ""          # 当前任务名（runner 进任务前写入，问题收集用）
        self.yield_check = None       # runner 注入：优先时段活动到点时返回 True → yield_point 抛 PriorityYield
        self._log_tail = collections.deque(maxlen=40)   # 最近日志，问题记录当上下文

    # ---------------- 日志 ----------------
    def log(self, msg):
        try:
            self._log_tail.append(str(msg))
        except Exception:
            pass
        if self.logger:
            try:
                self.logger(msg)
            except Exception:
                pass
        try:
            self._shot_unrecognized(msg)
        except Exception:
            pass

    def note_issue(self, kind, detail="", extra=None, tag=None, img=None):
        """★ 2026-12-24 用户：收集「与步骤不一致」的现场，不只截图，还要带上下文。

        截图走 save_fail_shot（5 分钟同 tag / 同画面去重），再写一条结构化记录到
        调试/问题收集/<日期>.jsonl + .md（含任务名、说明、extra 与最近 40 行日志）。
        同一实例+类型+说明 60 秒内只记一次，反复重试不会刷屏。
        """
        shot = None
        try:
            shot = self.save_fail_shot(tag or ("问题-" + kind), img=img)
        except Exception:
            shot = None
        return issues.record(
            kind, detail, task=self.task_label, serial=self.serial,
            shot=shot or "", extra=extra, logs=list(self._log_tail))

    def _shot_unrecognized(self, msg):
        """★ 2026-12-08 用户：所有「认不出界面」的分支都必须留失败截图。

        统一在 log 层兜底：任务里任何一句「认不出…/没认出…/未命中…」的日志
        都会自动存一张现场截图，不用逐个分支去加 save_fail_shot，
        以后新写的分支只要日志这么说也自动有图。
        同一句（数字归一后）5 分钟内只存一张，避免刷屏。
        ★ 2026-12-24：命中的同时进「问题收集」，带上上下文日志供事后分析。
        """
        if not msg:
            return
        head = msg[2:] if msg.startswith(("  ", "→ ")) else msg
        # 自己存图的那两条日志里带着目录名（"认不出界面-…"），必须排除，否则无限递归
        if head.startswith("已保存现场截图") or head.startswith("现场截图保存失败"):
            return
        if not any(k in head for k in UI_UNRECOG):
            return
        if any(k in head for k in UI_SOFT):
            return
        key = re.sub(r"\d+", "#", head).replace("/", "_").replace("\\", "_")
        key = key.strip().replace(" ", "")[:16]
        tag = "认不出界面-%s" % key
        shot = self.save_fail_shot(tag)
        try:
            issues.record("认不出/找不到", head, task=self.task_label,
                          serial=self.serial, shot=shot or "",
                          logs=list(self._log_tail))
        except Exception:
            pass

    def set_serial(self, serial):
        """只换连接目标端口（逻辑账号/日志目录不变）。"""
        serial = str(serial or "")
        if not serial or serial == self.serial:
            return False
        self.serial = serial
        try:
            self.adb.set_serial(serial)
        except Exception:
            pass
        self.invalidate()
        return True

    # ---------------- 截图 ----------------
    def cap(self, max_age=0.0):
        """截图（同一帧 max_age 秒内复用）。MuMu SDK 优先，失败回退 adb。返回 None = 失败。"""
        if self._frame is not None and (time.time() - self._frame_at) <= max_age:
            return self._frame
        img = None
        if self.use_sdk:
            try:
                img = mumusdk.capture_for_serial(self.serial)
            except Exception:
                img = None
        if img is None:
            img = self.adb.screencap()
        if img is None:
            # ★ 2026-12-23：掉线时每轮都打一行，日志被刷屏（今天 00:40 掉线刷了 30+ 行）。
            #   改为首次 + 每 10 次打一行，并在连续失败时退避，别再空转抢 CPU。
            self.cap_fail_streak += 1
            n = self.cap_fail_streak
            if n == 1 or n % 10 == 0:
                self.log("截图失败（MuMu SDK / adb screencap 均无输出）"
                         + (("（连续第 %d 次）" % n) if n > 1 else ""))
            if n >= 2:
                time.sleep(min(0.35 * (n - 1), 2.0))
            return None
        if self.cap_fail_streak >= 3:
            self.log("截图已恢复（之前连续失败 %d 次）" % self.cap_fail_streak)
        self.cap_fail_streak = 0
        img, rotated = normalize_frame(img)
        if rotated:
            self.frame_rotated_streak += 1
            now = time.time()
            if now - self._rot_log_at >= 60:
                self._rot_log_at = now
                self.log("截图方向异常（竖屏帧）→ 已自动旋正为横屏（连续第 %d 帧）"
                         % self.frame_rotated_streak)
        else:
            self.frame_rotated_streak = 0
        self._frame = img
        self._frame_at = time.time()
        self.h, self.w = img.shape[:2]
        return img

    def invalidate(self):
        self._frame = None

    # ---------------- 证据 / 点击 ----------------
    def claim(self, nx, ny, src):
        self._claim = (float(nx), float(ny), src, time.time())

    # ---------------- 停止 ----------------
    def check_abort(self):
        if self.abort.is_set():
            raise Stopped()

    def yield_point(self):
        """长任务的安全断点：有优先时段活动到点就抛 PriorityYield 让路（runner 会先做活动再回来继续）。"""
        self.check_abort()
        fn = self.yield_check
        if fn is None:
            return
        try:
            hit = bool(fn())
        except Exception:
            hit = False
        if hit:
            raise PriorityYield()

    def tap(self, nx, ny, src=None, manual=False):
        """归一化坐标点击。src 建议写证据来源（模板:/OCR:/图色:…）。

        manual=True 用于面板手动操作（预览区点击），不受「停止」影响。
        """
        if not manual:
            self.check_abort()
        if src:
            self.claim(nx, ny, src)
        else:
            ok = (self._claim is not None and time.time() - self._claim[3] < 2.0
                  and abs(self._claim[0] - nx) < 0.05 and abs(self._claim[1] - ny) < 0.05)
            if not ok:
                msg = "固定点点击 (%0.3f,%0.3f) 无邻近证据" % (nx, ny)
                if self.strict_tap:
                    self.log("已拦截：" + msg)
                    return False
                self.log("提示：" + msg)
        if self._frame is not None:
            _, h, w = 0, self._frame.shape[0], self._frame.shape[1]
        else:
            w, h = self.w, self.h
        self.log("点击 %s @(%0.3f,%0.3f)" % (src or "固定点", nx, ny))
        if self.step_shots:
            self.save_step_shot(src or "固定点")
        ok = self.adb.tap_norm(nx, ny, w, h)
        if not ok:
            # 截图走 MuMu SDK（不依赖 adb），点击走 adb。adb 掉线时会出现
            # 「识别到了却不点」：重连一次再试。
            self.log("点击命令失败 → 重连 adb 后重试一次")
            try:
                self.adb.connect()
            except Exception:
                pass
            ok = self.adb.tap_norm(nx, ny, w, h)
            if not ok:
                self.log("点击仍失败（adb 离线？检查模拟器 adb 端口/连接）")
        self.invalidate()
        return ok

    def swipe(self, nx1, ny1, nx2, ny2, ms=300, manual=False):
        if not manual:
            self.check_abort()
        if self.step_shots:
            self.save_step_shot("swipe")
        ok = self.adb.swipe_px(int(nx1 * self.w), int(ny1 * self.h),
                               int(nx2 * self.w), int(ny2 * self.h), ms)
        self.invalidate()
        return ok

    def back(self, manual=False):
        if not manual:
            self.check_abort()
        if self.step_shots:
            self.save_step_shot("back")
        ok = self.adb.back()
        self.invalidate()
        return ok

    def sleep(self, s):
        """等待；期间点了「停止」会立刻抛 Stopped 中断当前任务。"""
        left = max(0.0, float(s))
        while left > 0:
            if self.abort.is_set():
                raise Stopped()
            step = 0.2 if left > 0.2 else left
            time.sleep(step)
            left -= step
        if self.abort.is_set():
            raise Stopped()

    # ---------------- 每步截图（开发者模式） ----------------
    def save_step_shot(self, tag, img=None):
        """每步截图：调试目录\\每步截图\\<serial>\\<日期>\\。
        每设备每天最多 3000 张、保留最近 3 天；开关关闭时不产生文件。"""
        if not self.step_shots:
            return None
        im = img if img is not None else self._frame
        if im is None:
            im = self.cap()
        if im is None:
            return None
        day = time.strftime("%Y-%m-%d")
        safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in str(self.tag))
        root = os.path.join(STEP_DIR, safe)
        d = os.path.join(root, day)
        try:
            os.makedirs(d, exist_ok=True)
        except Exception:
            return None
        if self._step_day != day:
            self._step_day = day
            self._step_count = 0
        if self._step_count >= 3000:
            return None
        if self._step_clean_day != day:
            self._step_clean_day = day
            try:
                days = sorted(x for x in os.listdir(root)
                              if len(x) == 10 and x[4] == "-" and x[7] == "-")
                for old in days[:-3]:
                    shutil.rmtree(os.path.join(root, old), ignore_errors=True)
            except Exception:
                pass
        self._step_seq += 1
        self._step_count += 1
        safe_tag = "".join(ch if ch.isalnum() or ch in "-_" else "_"
                           for ch in str(tag or "step"))[:40]
        path = os.path.join(d, "%s_%04d_%s.jpg" % (
            time.strftime("%H%M%S"), self._step_seq % 10000, safe_tag))
        try:
            ok, buf = cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, 80])
            if ok:
                buf.tofile(path)
                return path
        except Exception:
            pass
        return None

    # ---------------- 失败截图 ----------------
    @staticmethod
    def _fail_img_hash(im):
        """缩略灰度指纹：同一帧被多个标签/多轮重试存图时只算一张。"""
        try:
            small = cv2.resize(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY), (32, 18),
                               interpolation=cv2.INTER_AREA)
            return hashlib.blake2s(np.ascontiguousarray(small).tobytes(),
                                   digest_size=8).hexdigest()
        except Exception:
            return ""

    def save_fail_shot(self, tag, img=None):
        """现场截图：同 tag 5 分钟最多一张；同一画面跨 tag 10 分钟也只留一张。

        ★ 2026-12-21：一批失败里 rg_unknown / task_rift_guardian / task_yanshi /
          task_candy_arena 其实是同一个「自选宝箱」弹窗，四张图完全重复；
          mine_prospect_loop / mine_prospect 也是同一帧。这里按画面指纹去重，
          失败日志仍逐条保留，证据只存最早那一张。
        """
        now = time.time()
        if now - self._shot_at.get(tag, 0) < 300:
            return None
        im = img if img is not None else self._frame
        if im is None:
            im = self.cap()
        if im is None:
            return None
        fp = self._fail_img_hash(im)
        if fp and now - self._shot_hash_at.get(fp, 0) < 600:
            self.log("失败截图与上一张画面相同（%s）→ 跳过重复保存" % tag)
            return None
        # ★ 2026-12-14 白雾/切屏过场帧整屏接近纯白：不是识别失败，存了只会刷屏。
        try:
            a = im if isinstance(im, np.ndarray) else np.asarray(im)
            if a.size and float(a.mean()) > 247 and float(a.std()) < 10:
                return None
        except Exception:
            pass
        self._shot_at[tag] = now
        d = os.path.join(FAILS_DIR, "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in self.tag))
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, "%s_%s.png" % (tag, time.strftime("%Y%m%d_%H%M%S")))
        try:
            imwrite_unicode(path, im)
            if fp:
                self._shot_hash_at[fp] = now
                if len(self._shot_hash_at) > 500:
                    self._shot_hash_at = {
                        k: v for k, v in self._shot_hash_at.items() if now - v < 600}
            # 3 天以外的旧图直接删（文件名末尾固定 YYYYMMDD_HHMMSS）
            cutoff = now - 3 * 86400
            files = []
            for f in os.listdir(d):
                if not f.lower().endswith(".png"):
                    continue
                fp = os.path.join(d, f)
                try:
                    old = os.path.getmtime(fp)   # 文件修改时间=生成时间，不依赖文件名格式
                except OSError:
                    old = 0
                if old and old < cutoff:
                    try:
                        os.remove(fp)
                    except OSError:
                        pass
                else:
                    files.append(f)
            for f in sorted(files)[:-300]:
                try:
                    os.remove(os.path.join(d, f))
                except OSError:
                    pass
            self.log("已保存现场截图：%s" % path)
            return path
        except Exception as e:
            self.log("现场截图保存失败：%s" % e)
            return None

    # ---------------- 游戏进程 ----------------
    def game_running(self):
        return self.adb.pidof(GAME_PKG)

    def ensure_game(self, timeout=90):
        """确保游戏进程存在且在前台：未运行则启动，在后台则拉到前台。"""
        front = self.adb.front_pkg()
        running = self.adb.pidof(GAME_PKG)
        if running and front == GAME_PKG:
            return True
        if running:
            self.log("游戏在后台（前台：%s）→ 拉到前台" % front)
        else:
            self.log("游戏未运行 → 启动游戏")
        self.adb.am_start(GAME_PKG)
        t0 = time.time()
        tries = 0
        while time.time() - t0 < timeout:
            time.sleep(2)
            if self.adb.pidof(GAME_PKG) and self.adb.front_pkg() == GAME_PKG:
                self.log("游戏已在前台")
                return True
            tries += 1
            if tries % 10 == 0:   # 每 20 秒再拉一次，防止启动器超时
                self.adb.am_start(GAME_PKG)
        self.log("游戏启动/切前台超时（%d 秒）" % timeout)
        return False
