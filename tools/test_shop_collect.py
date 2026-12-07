# -*- coding: utf-8 -*-
"""临时离线自测：图标指纹稳定性（数量角标不参与）+ 清单合并逻辑。"""
import glob
import os
import sys
import tempfile

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from app.core import vision as V
from app.tasks import shop_collect as SC

APK_RES = r"D:\自动化设计\07-饼干人王国\小鸡辅助-APK\res"


def test_icon_keys():
    files = sorted(glob.glob(os.path.join(APK_RES, "parrot_item_sig*.png")))
    print("APK 鹦鹉图标：%d 个" % len(files))
    if not files:
        print("没有 APK 图标素材，跳过图标测试")
        return
    img = V.imread_unicode(files[0])
    assert img is not None
    print("图标尺寸：", img.shape)

    key1 = V.icon_key_stable(img)
    sig1 = V.icon_sig(img)

    # 底部 25% 画上「数量角标」——稳定指纹/相似特征都不应变化
    dirty = img.copy()
    h = dirty.shape[0]
    cv2.rectangle(dirty, (0, int(h * 0.75)), (dirty.shape[1], h), (0, 0, 0), -1)
    cv2.putText(dirty, "40", (5, h - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
    key2 = V.icon_key_stable(dirty)
    sig2 = V.icon_sig(dirty)
    print("角标前后指纹：%s / %s" % (key1, key2))
    print("角标前后相似距离：%.3f" % V.sig_dist(sig1, sig2))
    assert key1 and key1 == key2, "数量角标影响了稳定指纹"
    assert V.sig_dist(sig1, sig2) < 0.01, "数量角标影响了相似特征"

    # 不同图标的距离应明显大
    img2 = V.imread_unicode(files[1])
    d = V.sig_dist(sig1, V.icon_sig(img2))
    print("不同图标距离：%.2f（同图 0，阈值 4~7）" % d)
    assert d > 2.0

    # 对全部图标统计两两最小距离，评估阈值 4 是否会误合并
    feats = []
    for p in files:
        im = V.imread_unicode(p)
        if im is not None:
            feats.append((os.path.basename(p), V.icon_sig(im)))
    worst = (999, "", "")
    for i in range(len(feats)):
        for j in range(i + 1, len(feats)):
            d = V.sig_dist(feats[i][1], feats[j][1])
            if d < worst[0]:
                worst = (d, feats[i][0], feats[j][0])
    print("全部 %d 个图标两两最小距离：%.2f（%s vs %s）" %
          (len(feats), worst[0], worst[1], worst[2]))


def test_merge():
    tmp = tempfile.mkdtemp(prefix="xiaoji_shop_")
    SC.STOCK_PATH = os.path.join(tmp, "shop_stock.json")
    SC.ICON_DIR = os.path.join(tmp, "icons")

    m = SC.merge_shop("parrot_item", "海滩", [
        {"name": "木材", "soldout": False, "page": 0, "slot": 0,
         "x": 0.1, "y": 0.7, "icon": "parrot_item_sigicoaaaa.png"},
        {"name": "果冻", "soldout": False, "page": 0, "slot": 1,
         "x": 0.2, "y": 0.7, "icon": "parrot_item_sigicobbbb.png"},
    ])
    assert len(m) == 2, len(m)
    # 同指纹更新位置，不新增
    m = SC.merge_shop("parrot_item", "海滩", [
        {"name": "木材", "soldout": False, "page": 1, "slot": 3,
         "x": 0.6, "y": 0.7, "icon": "parrot_item_sigicoaaaa.png"},
    ])
    assert len(m) == 2, len(m)
    assert m[0]["page"] == 1 and m[0]["slot"] == 3
    # 新物品追加
    m = SC.merge_shop("parrot_item", "海滩", [
        {"name": "牛奶", "soldout": False, "page": 0, "slot": 2,
         "x": 0.3, "y": 0.7, "icon": "parrot_item_sigicocccc.png"},
    ])
    assert len(m) == 3, len(m)
    # 同名不同指纹：按名字合并
    m = SC.merge_shop("parrot_item", "海滩", [
        {"name": "牛奶", "soldout": False, "page": 2, "slot": 4,
         "x": 0.7, "y": 0.7, "icon": "parrot_item_sigicodddd.png"},
    ])
    assert len(m) == 3, len(m)
    names = [it["name"] for it in m]
    print("合并后清单：", names)
    assert names == ["木材", "果冻", "牛奶"]


def test_item_name():
    items = [
        {"text": "稀有材料", "cx": 0.5, "cy": 0.35},
        {"text": "木材", "cx": 0.5, "cy": 0.39},
        {"text": "持有数量 12/100", "cx": 0.5, "cy": 0.42},
    ]
    assert SC.item_name(items) == "木材"
    assert SC.item_name([{"text": "40", "cx": 0.5, "cy": 0.35}]) is None
    print("item_name OK")


if __name__ == "__main__":
    test_icon_keys()
    test_merge()
    test_item_name()
    print("ALL OK")
