# -*- coding: utf-8 -*-
"""问题收集回归：步骤不一致现场（截图路径+上下文日志）落盘。

2026-12-24 用户：失败截图看不出什么，所有活动与给定步骤不一致的地方（星塔失败、
星塔找不到塔等）都要收集，后续分析再改。
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core import issues  # noqa: E402
from app.core.device import Device  # noqa: E402
from app.tasks import star_tower as st  # noqa: E402

tmp = tempfile.mkdtemp(prefix="xj_issues_")
issues.ISSUES_DIR = tmp
issues._recent.clear()


def _recs():
    out = []
    for fn in os.listdir(tmp):
        if fn.endswith(".jsonl"):
            with open(os.path.join(tmp, fn), encoding="utf-8") as f:
                for ln in f:
                    if ln.strip():
                        import json
                        out.append(json.loads(ln))
    return out


# 1) note_issue：带上下文日志 + 截图路径，同一内容 60 秒内去重
dev = Device("127.0.0.1:16448", logger=lambda m: None)
dev.task_label = "共鸣星星塔"
dev._log_tail.extend(["读票：3", "选关：铁匠塔第109层"])
calls = []
dev.save_fail_shot = lambda tag, img=None: (calls.append(tag) or ("/tmp/%s.png" % tag))
r1 = dev.note_issue("测试类型", "演示说明", extra={"floor": 109}, tag="t1")
r2 = dev.note_issue("测试类型", "演示说明", extra={"floor": 109}, tag="t1")
assert r1 and r2 is None, (r1, r2)
assert r1["task"] == "共鸣星星塔" and "铁匠塔第109层" in "\n".join(r1["logs"])
assert r1["shot"].endswith("t1.png") and r1["extra"]["floor"] == 109
assert calls == ["t1", "t1"], calls   # 第二次被 record 去重，记录只写一条

# 2) 日志里出现「认不出/找不到」→ 自动进问题收集（全任务通用兜底）
dev2 = Device("127.0.0.1:16416", logger=lambda m: None)
dev2.task_label = "幸运骰子"
dev2.save_fail_shot = lambda tag, img=None: ("/tmp/%s.png" % tag)
dev2.log("找不到骰子按钮，停手")
recs = _recs()
assert any(r["kind"] == "认不出/找不到" and "找不到骰子按钮" in r["detail"]
           and r["task"] == "幸运骰子" for r in recs), recs

# 3) 星塔失败关卡 → 进问题收集（带塔/层/原因）
t = st.StarTowerTask()
recs3 = []
dev3 = type("D", (), {"task_label": "共鸣星星塔"})()
dev3.note_issue = lambda kind, detail="", extra=None, tag=None, img=None: recs3.append(
    (kind, detail, extra, tag))
t._save_state = lambda: None
t._state = {}
t._fail_recorded = False
t._record_fail({"tower": "铁匠塔", "floor": 109, "gold": 0, "dark": 3}, "战斗失败",
               lambda m: None, dev=dev3)
assert t._state["failed"]["铁匠塔"]["109"]["count"] == 1
assert recs3 and recs3[0][0] == "星塔失败关卡" and "铁匠塔第109层" in recs3[0][1], recs3
assert "铁匠塔" in t._state["failed"]

# 4) 星塔找不到塔/切塔失败分支存在且会调 note_issue
src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "app", "tasks", "star_tower.py"), encoding="utf-8").read()
for k in ("星塔找不到塔", "星塔找不到塔/地图", "星塔切塔失败/找不到下一个塔",
          "星塔找不到可打关卡", "星塔失败关卡"):
    assert k in src, k

print("test_issue_collect OK")
