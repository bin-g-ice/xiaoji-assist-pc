# -*- coding: utf-8 -*-
"""2026-12-25 熊熊果冻列车月卡交货券「注意！」弹窗 + 缺货识别回归。

覆盖：
  1. 点「使用」后「注意！持有多种种类交货券时，将优先使用一般交货券」弹窗
     → 勾选「今日不再显示」+ 点绿色「进行」；
  2. 普通列车画面不误触发弹窗处理；
  3. 缺货数字（0/2、0/3）能被 _find_shortage_token 找到。

直接 `python tests/test_train_notice_dialog.py` 运行。
"""
import os
import sys

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app.tasks.train import TrainTask  # noqa: E402


def _img(name):
    p = os.path.join(ROOT, "tests", name)
    assert os.path.exists(p), "缺少截图夹具 " + p
    return cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_COLOR)


class Dev:
    def __init__(self):
        self.taps = []

    def tap(self, x, y, why=""):
        self.taps.append((round(float(x), 3), round(float(y), 3), why))

    def sleep(self, s):
        pass

    def log(self, m):
        pass


def test_notice_dialog_checks_hide_and_goes():
    t = TrainTask()
    d = Dev()
    assert t._notice_dialog(d, _img("fixtures_train_notice.png")) is True
    assert len(d.taps) == 2, d.taps
    assert "今日不再显示" in d.taps[0][2] and abs(d.taps[0][0] - 0.551) < 0.02, d.taps
    assert "进行" in d.taps[1][2] and abs(d.taps[1][0] - 0.598) < 0.02, d.taps
    # 普通列车画面不误触发
    d2 = Dev()
    assert t._notice_dialog(d2, _img("fixtures_train_shortage.png")) is False
    assert not d2.taps


def test_shortage_detected_on_720p_train():
    t = TrainTask()
    hit = t._find_shortage_token(Dev(), _img("fixtures_train_shortage.png"), True)
    assert hit is not None and "0/2" in hit["text"], hit
    assert 0.30 <= hit["cx"] <= 0.40 and 0.55 <= hit["cy"] <= 0.68, hit


def test_pay_dialog_not_confused_with_detail_dialog():
    """缺货物品详情弹窗带「持有数量/立即购买」不是支付确认框；
    真支付确认框（必需花费…水晶 确定要支付吗）仍要拦。"""
    from app.tasks import train as train_mod
    t = TrainTask()
    orig = train_mod.ocr.read_text
    try:
        train_mod.ocr.read_text = lambda *a, **k: [
            {"text": "糖果花", "cx": 0.5, "cy": 0.30},
            {"text": "持有数量 1/3", "cx": 0.5, "cy": 0.38},
            {"text": "取消", "cx": 0.38, "cy": 0.84},
            {"text": "使用月卡券", "cx": 0.50, "cy": 0.84},
            {"text": "立即购买", "cx": 0.66, "cy": 0.84},
        ]
        assert t._is_pay_dialog(np.zeros((10, 10, 3), np.uint8)) is False
        train_mod.ocr.read_text = lambda *a, **k: [
            {"text": "必需花费 3272 个水晶。", "cx": 0.5, "cy": 0.45},
            {"text": "确定要支付吗？", "cx": 0.5, "cy": 0.52},
            {"text": "取消", "cx": 0.4, "cy": 0.7},
            {"text": "立即购买", "cx": 0.6, "cy": 0.7},
        ]
        assert t._is_pay_dialog(np.zeros((10, 10, 3), np.uint8)) is True
    finally:
        train_mod.ocr.read_text = orig


def _detail_img(with_yellow=True):
    """合成缺货物品详情弹窗：中间偏左黄色月卡券按钮（+可选右侧黄钻石干扰）。"""
    im = np.full((1080, 1920, 3), 245, np.uint8)
    if with_yellow:
        cv2.rectangle(im, (int(0.46 * 1920), int(0.81 * 1080)),
                      (int(0.53 * 1920), int(0.87 * 1080)), (0, 200, 255), -1)
    cv2.rectangle(im, (int(0.80 * 1920), int(0.81 * 1080)),
                  (int(0.87 * 1920), int(0.87 * 1080)), (60, 190, 250), -1)
    cv2.circle(im, (int(0.835 * 1920), int(0.84 * 1080)), 10, (0, 200, 255), -1)
    return im


def test_detail_yellow_ticket_button_tapped_not_cancel():
    """详情弹窗 → 点中间黄色月卡券按钮（旧版被误判支付弹窗点取消 → 券用不上）。"""
    from app.tasks import train as train_mod
    t = TrainTask()
    # 纯右侧购买区黄块（无中间黄按钮）不认
    right_only = np.full((1080, 1920, 3), 245, np.uint8)
    cv2.rectangle(right_only, (int(0.80 * 1920), int(0.81 * 1080)),
                  (int(0.87 * 1920), int(0.87 * 1080)), (0, 200, 255), -1)
    assert t._find_ticket_yellow(right_only) is None
    im = _detail_img()
    yb = t._find_ticket_yellow(im)
    assert yb is not None and 0.46 <= yb["cx"] <= 0.54 and 0.80 <= yb["cy"] <= 0.88, yb

    class D2(Dev):
        def __init__(self):
            super().__init__()
            self.calls = 0

        def cap(self):
            self.calls += 1
            return im if self.calls == 1 else np.zeros((1080, 1920, 3), np.uint8)

    orig = train_mod.ocr.read_text
    try:
        train_mod.ocr.read_text = lambda *a, **k: [
            {"text": "持有数量 1/3", "cx": 0.5, "cy": 0.38},
            {"text": "立即购买", "cx": 0.66, "cy": 0.84},
            {"text": "取消", "cx": 0.36, "cy": 0.84},
        ]
        d = D2()
        r = t._detail_use_ticket(d, im)
        assert r is True, d.taps
        assert d.taps and d.taps[0][2] == "图色:弹窗中间月卡券", d.taps
        assert 0.46 <= d.taps[0][0] <= 0.54, d.taps
        assert not any("取消" in x[2] for x in d.taps), d.taps
    finally:
        train_mod.ocr.read_text = orig


def test_notice_dialog_merged_cancel_go_and_real_182158():
    """★ 2026-12-27 v1.5.68：实机把「取消」「进行」合并读成「取消进行」时，
    仍必须点中绿色「进行」，且真实 18:21:58 截图同样通过。"""
    from app.tasks import train as train_mod
    t = TrainTask()
    d = Dev()
    img = _img("fixtures_train_notice_182158.png")
    assert t._notice_dialog(d, img) is True
    assert len(d.taps) == 2, d.taps
    assert "今日不再显示" in d.taps[0][2] and abs(d.taps[0][0] - 0.551) < 0.03, d.taps
    assert "进行" in d.taps[1][2] and abs(d.taps[1][0] - 0.598) < 0.03, d.taps

    # 模拟实机 OCR 合并按钮：原文「取消进行」，不能因为 t != "进行" 而漏掉
    orig = train_mod.ocr.read_text
    try:
        train_mod.ocr.read_text = lambda *a, **k: [
            {"text": "注意！", "cx": 0.493, "cy": 0.39},
            {"text": "持有多种种类交货券时，", "cx": 0.495, "cy": 0.512},
            {"text": "将优先使用一般交货券。", "cx": 0.495, "cy": 0.564},
            {"text": "取消进行", "cx": 0.50, "cy": 0.704},
            {"text": "今日不再显示", "cx": 0.486, "cy": 0.815},
        ]
        d2 = Dev()
        assert t._notice_dialog(d2, img) is True
        assert len(d2.taps) == 2, d2.taps
        assert "进行" in d2.taps[1][2] and 0.55 < d2.taps[1][0] < 0.65, d2.taps
    finally:
        train_mod.ocr.read_text = orig


class _RunDev:
    """按帧序列驱动 TrainTask.run()，不碰真实 ADB/落盘。"""

    def __init__(self, frames):
        self.frames = frames
        self.idx = 0
        self.taps = []
        self.logs = []
        self.serial = "127.0.0.1:41998"

    def cap(self, max_age=0.0):
        img = self.frames[min(self.idx, len(self.frames) - 1)]
        self.idx += 1
        return img

    def tap(self, x, y, why=""):
        self.taps.append((round(float(x), 3), round(float(y), 3), why))

    def back(self, manual=False):
        return True

    def sleep(self, s):
        pass

    def log(self, m):
        self.logs.append(str(m))

    def save_fail_shot(self, tag, img=None):
        return ""


def _patch_run_env(monkeypatch_keys):
    """临时替换 run() 依赖的外部函数，返回还原函数。"""
    from app.core import nav
    from app.tasks import train as train_mod
    saved = {}
    for mod, name in monkeypatch_keys:
        saved[(mod, name)] = getattr(mod, name)

    def restore():
        for (mod, name), val in saved.items():
            setattr(mod, name, val)
    return restore


def test_run_handles_notice_and_uses_short_cooldown():
    """★ 时序回归：注意弹窗必须在判定「本轮全部发车完成」之前拦截，
    且弹窗污染末帧时间时不得写 1800 秒兜底冷却。"""
    from app.core import nav
    from app.tasks import train as train_mod
    restore = _patch_run_env([
        (nav, "back_to_main"),
        (train_mod.CD, "Cooldown"),
        (train_mod.V, "find_tpl_pos"),
        (train_mod.V, "find_tpl"),
        (train_mod.V, "find_tpl_all"),
    ])
    try:
        nav.back_to_main = lambda *a, **k: True
        nav.tap_kingdom_event = lambda *a, **k: {"cx": 0.182, "cy": 0.937}
        nav.tap_activity_entry = lambda *a, **k: True

        class _CD:
            def __init__(self, serial):
                self.data = {}
            def ready(self, key):
                return True
            def set_sec(self, key, sec, pad_sec=15):
                self.data[key] = sec + pad_sec
            def left_ms(self, key):
                return self.data.get(key, 0) * 1000
        train_mod.CD.Cooldown = _CD
        train_mod.V.find_tpl_pos = lambda *a, **k: {"score": 0, "cx": 0, "cy": 0}
        train_mod.V.find_tpl = lambda *a, **k: 0
        train_mod.V.find_tpl_all = lambda *a, **k: []
        # 该夹具的「全部交货」绿度会被 OCR 兜底命中；本用例只测注意弹窗，屏蔽宽 ROI 绿度
        _real_green = train_mod.V.greenness
        train_mod.V.greenness = lambda im, x, y, rw=0.018, rh=0.011: (
            -1 if rw >= 0.05 else _real_green(im, x, y, rw, rh))

        clean = _img("fixtures_train_shortage.png")
        notice = _img("fixtures_train_notice_182158.png")
        d = _RunDev([clean, clean, clean, notice, clean, clean, clean, clean,
                     clean, clean, notice])
        t = TrainTask()
        t._in_train = lambda img: True
        t._find_green_deliver = lambda dev, img: None
        t._find_return_head = lambda img: {"score": 0, "cx": 0, "cy": 0}
        t._find_shortage_token = lambda dev, img, loose: None
        assert t.run(d) is True
        assert any("今日不再显示" in x[2] for x in d.taps), d.taps
        assert any("进行" in x[2] for x in d.taps), d.taps
        notice_i = next(i for i, s in enumerate(d.logs) if "注意弹窗" in s)
        done_i = next((i for i, s in enumerate(d.logs) if "本轮全部发车完成" in s), -1)
        assert done_i >= 0, d.logs
        assert notice_i < done_i, (notice_i, done_i, d.logs)
        assert any("1 分钟后再看" in s for s in d.logs), d.logs
        assert not any("30 分钟后再看" in s for s in d.logs), d.logs
    finally:
        restore()


def test_arrival_read_after_delivery_sets_real_countdown():
    """★ 发货后识别抵达时间并写真实倒计时（00:44:36 = 2676 秒），
    不能退化成 30 分钟兜底。"""
    from app.core import nav
    from app.tasks import train as train_mod
    restore = _patch_run_env([
        (nav, "back_to_main"),
        (train_mod.CD, "Cooldown"),
        (train_mod.V, "find_tpl_pos"),
        (train_mod.V, "find_tpl"),
    ])
    try:
        nav.back_to_main = lambda *a, **k: True
        nav.tap_kingdom_event = lambda *a, **k: {"cx": 0.182, "cy": 0.937}
        nav.tap_activity_entry = lambda *a, **k: True
        store = {}

        class _CD:
            def __init__(self, serial):
                self.data = store
            def ready(self, key):
                return True
            def set_sec(self, key, sec, pad_sec=15):
                self.data[key] = sec + pad_sec
            def left_ms(self, key):
                return self.data.get(key, 0) * 1000
        train_mod.CD.Cooldown = _CD

        clean = _img("fixtures_train_shortage.png")
        arrival = _img("fixtures_train_arrival_183023.png")
        delivers = [False]

        def _ftp(img, name, box, thr):
            return {"score": 0, "cx": 0, "cy": 0}

        train_mod.V.find_tpl_pos = _ftp
        train_mod.V.find_tpl = lambda *a, **k: 0
        # 帧序：0~2 进界面 → 3 发车帧 → 4 发车后(带抵达时间) → 5/6 无动作 → 7 末帧
        d = _RunDev([clean, clean, clean, clean, arrival, arrival, arrival, arrival])
        t = TrainTask()
        t._in_train = lambda img: True
        t._find_green_deliver = lambda dev, img: (
            {"cx": 0.681, "cy": 0.235, "score": 0.90} if not delivers[0] else None)
        t._find_return_head = lambda img: {"score": 0, "cx": 0, "cy": 0}
        orig_tap = d.tap
        def _tap(x, y, why=""):
            if "全部交货" in why:
                delivers[0] = True
            orig_tap(x, y, why)
        d.tap = _tap
        assert t.run(d) is True
        assert any("发车后 → 记抵达时间" in s for s in d.logs), d.logs
        assert 2600 <= store.get("train", 0) <= 2800, store
        assert not any("30 分钟后再看" in s for s in d.logs), d.logs
    finally:
        restore()


if __name__ == "__main__":
    ok = 0
    fns = [test_notice_dialog_checks_hide_and_goes, test_shortage_detected_on_720p_train,
           test_pay_dialog_not_confused_with_detail_dialog,
           test_detail_yellow_ticket_button_tapped_not_cancel,
           test_notice_dialog_merged_cancel_go_and_real_182158,
           test_run_handles_notice_and_uses_short_cooldown,
           test_arrival_read_after_delivery_sets_real_countdown]
    for fn in fns:
        try:
            fn()
            print("[PASS]", fn.__name__)
            ok += 1
        except Exception:
            print("[FAIL]", fn.__name__)
            import traceback
            traceback.print_exc()
    print("通过 %d/%d" % (ok, len(fns)))
    sys.exit(0 if ok == len(fns) else 1)
