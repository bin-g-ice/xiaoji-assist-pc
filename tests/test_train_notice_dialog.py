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


if __name__ == "__main__":
    ok = 0
    fns = [test_notice_dialog_checks_hide_and_goes, test_shortage_detected_on_720p_train,
           test_pay_dialog_not_confused_with_detail_dialog,
           test_detail_yellow_ticket_button_tapped_not_cancel]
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
