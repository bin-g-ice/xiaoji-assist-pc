# -*- coding: utf-8 -*-
"""只进海上贸易中心，逐码头截图 + OCR，不改任何状态（纯观察）。"""
import sys
import time

sys.path.insert(0, ".")
from app.core.device import Device  # noqa: E402
from app.core import nav, ocr, vision as V  # noqa: E402
from app.tasks.trade import TradeTask  # noqa: E402

SERIAL = "127.0.0.1:16448"
OUT = "D:/tmp_trade"


def main():
    import os
    os.makedirs(OUT, exist_ok=True)
    dev = Device(SERIAL, None, logger=lambda m: print("  " + m), name="MuMu-1")
    t = TradeTask()
    nav.back_to_main(dev)
    eimg = dev.cap()
    nav.tap_kingdom_event(dev, eimg)
    dev.sleep(2.8)
    from app.core import gamecfg
    pt = gamecfg.screen("kingdom_activity").get("buttons", {}).get("trade_center")
    nav.tap_activity_entry(dev, ["海上贸易中心", "贸易中心"], pt)
    dev.sleep(3.4)
    img = dev.cap()
    print("在贸易中心 =", t._in_trade(img) if img is not None else None)

    for name, pt_ in (("dock1", [0.095, 0.237]), ("dock2", [0.095, 0.347]),
                      ("dock3", [0.095, 0.450])):
        dev.tap(pt_[0], pt_[1], "码头" + name)
        dev.sleep(1.4)
        im = dev.cap()
        if im is None:
            print(name, "截图失败")
            continue
        p = OUT + "/%s_%s.png" % (name, time.strftime("%H%M%S"))
        import cv2
        cv2.imwrite(p, im)
        gb = V.gb_sum(im, t.T.get("bar_right", [0.62, 0.572, 0.655, 0.6]))
        auto_pt = t.B.get("auto_load", [0.708, 0.739])
        ch = V.chroma(im, auto_pt[0], auto_pt[1], 0.030, 0.022)
        try:
            items = ocr.read_text(im)
        except Exception:
            items = []
        txt = [it["text"] for it in items]
        print("%s  G+B=%d  auto_chroma=%d  文本=%s" % (name, round(gb), round(ch), txt))
        print("     截图 %s" % p)
        dev.sleep(0.4)

    # 不动状态，直接退回主界面
    nav.back_to_main(dev)


if __name__ == "__main__":
    main()
