# -*- coding: utf-8 -*-
"""问题收集：把「脚本步骤与预期不一致」的现场统一落盘。

★ 2026-12-24 用户：「只看失败截图看不出什么」，而且不只是星星塔，
  其他活动里跟给定步骤不一致的地方也要收集，后续分析再改脚本。
  所以每条记录不只存截图，还带上：时间 / 实例 / 当前任务 / 类型 / 说明 /
  提取出的上下文（塔、层、原因等）/ 触发前后最近 40 行日志。

落盘位置：调试/问题收集/
  <日期>.jsonl  一行一条（程序分析用）
  <日期>.md     人看的摘要（每条：标题 + 说明 + 截图路径 + 日志片段）
"""
import json
import os
import threading
import time

from .paths import DEBUG_DIR

ISSUES_DIR = os.path.join(DEBUG_DIR, "问题收集")

_lock = threading.Lock()
_recent = {}          # 去重：key -> 上次记录时间戳
_DEDUP_SECONDS = 60   # 同一实例+类型+说明 60 秒内只记一条（反复重试不刷屏）
_MAX_LOGS = 40


def record(kind, detail="", task="", serial="", shot="", extra=None, logs=None,
           dedup_key=None):
    """写一条问题记录（jsonl + md）。返回记录 dict；被去重/失败时返回 None。"""
    now = time.time()
    detail = str(detail or "").strip()
    key = dedup_key or ("%s|%s|%s" % (serial, kind, detail[:80]))
    with _lock:
        last = _recent.get(key, 0)
        if now - last < _DEDUP_SECONDS:
            return None
        _recent[key] = now
        if len(_recent) > 400:
            for k in [k for k, v in _recent.items() if now - v > 3600]:
                _recent.pop(k, None)
        day = time.strftime("%Y-%m-%d", time.localtime(now))
        ts = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now))
        lg = [str(x) for x in (logs or [])][-_MAX_LOGS:]
        rec = {
            "time": ts,
            "serial": str(serial or ""),
            "task": str(task or ""),
            "kind": str(kind or ""),
            "detail": detail,
            "shot": str(shot or ""),
            "extra": extra or {},
            "logs": lg,
        }
        try:
            os.makedirs(ISSUES_DIR, exist_ok=True)
            with open(os.path.join(ISSUES_DIR, day + ".jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            with open(os.path.join(ISSUES_DIR, day + ".md"), "a", encoding="utf-8") as f:
                f.write("## %s  [%s] %s\n" % (ts, rec["serial"] or "-", rec["task"] or "-"))
                f.write("- 类型：%s\n" % (kind or "-"))
                if detail:
                    f.write("- 说明：%s\n" % detail)
                if rec["extra"]:
                    f.write("- 上下文：`%s`\n" % json.dumps(rec["extra"], ensure_ascii=False))
                if rec["shot"]:
                    f.write("- 截图：%s\n" % rec["shot"])
                if lg:
                    f.write("\n```\n" + "\n".join(lg[-15:]) + "\n```\n")
                f.write("\n")
        except Exception:
            return None
        return rec


def read_day(day=None):
    """读取某天（默认今天）的 jsonl 记录列表（测试/排查用）。"""
    day = day or time.strftime("%Y-%m-%d")
    p = os.path.join(ISSUES_DIR, day + ".jsonl")
    out = []
    if not os.path.isfile(p):
        return out
    try:
        with open(p, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    out.append(json.loads(line))
    except Exception:
        pass
    return out
