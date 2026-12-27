# -*- coding: utf-8 -*-
"""海上贸易中心（移植 APK 功能/海上贸易.js）：三码头自动装船 → 最高载货量 → 装船。

装完船后接着跑商店自动采集（`tasks/shop_collect.py` 的 `collect_shops`）：
海滩交易所（大嘴鹦鹉）+ 璀璨贝艺廊。采集免费，只有玩家在「物品库」里勾选的
物品才会购买，没勾的一律不买。
"""
from .base import Task
from ..core import cooldown as CD, features as FEAT, gamecfg, nav, ocr, vision as V

GREEN = 25
DLG_BOX = [0.33, 0.24, 0.67, 0.48]


class TradeTask(Task):
    key = "trade"
    label = "海上贸易中心"

    def __init__(self):
        cfg = gamecfg.screen("trade_center")
        self.T = cfg
        self.B = cfg.get("buttons", {})
        self.TPL = cfg.get("tpl", {})
        self.THR = cfg.get("tpl_thr", 0.82)

    def _anchor_box(self, name, fallback):
        for a in self.T.get("anchors", []):
            if a.get("name") == name:
                return a.get("box", fallback)
        return fallback

    def _in_trade(self, img):
        if V.find_tpl(img, "trade_title.png",
                      self._anchor_box("trade_title", [0.005, 0.010, 0.325, 0.105]), 0.85) >= 0.85:
            return True
        try:
            for it in ocr.read_text(img, [0, 0, 1.0, 0.16]):
                if it["cy"] < 0.13 and "海上贸易" in it["text"]:
                    return True
        except Exception:
            pass
        return False

    def _dialog_open(self, img):
        return V.find_tpl(img, self.TPL.get("dlg", "trade_dlg_title.png"),
                          DLG_BOX, self.THR) >= self.THR

    def _at_trade(self, dev):
        img = dev.cap()
        return img is not None and self._in_trade(img)

    def _wait_trade(self, dev, max_sec=10):
        for _ in range(max(1, int(max_sec))):
            if self._at_trade(dev):
                return True
            dev.sleep(1.0)
        return False

    def _ensure_trade(self, dev):
        log = dev.log
        for _ in range(2):
            if self._at_trade(dev):
                return True
            nav.back_to_main(dev)
            eimg = dev.cap()
            ep = nav.tap_kingdom_event(dev, eimg) if eimg is not None else None
            if not ep:
                log("没认出「王国活动」入口，跳过")
                continue
            dev.sleep(2.8)
            pt = gamecfg.screen("kingdom_activity").get("buttons", {}).get("trade_center")
            nav.tap_activity_entry(dev, ["海上贸易中心", "贸易中心"], pt)
            dev.sleep(3.4)
        return self._at_trade(dev)

    def _load_one(self, dev, name):
        log = dev.log
        b = self.B
        img = dev.cap()
        if img is None:
            return False
        try:
            items = ocr.read_text(img)
        except Exception:
            items = []
        gb = V.gb_sum(img, self.T.get("bar_right", [0.62, 0.572, 0.655, 0.6]))
        auto_pt = b.get("auto_load", [0.708, 0.739])
        ch = V.chroma(img, auto_pt[0], auto_pt[1], 0.030, 0.022)
        full = V.load_full(items)

        if any("抵达时间" in it["text"] for it in items) or ch < self.T.get("btn_chroma", 20):
            log(name + " 船已出航（自动装船按钮灰），跳过")
            return False
        if gb > self.T.get("bar_full_gb", 250) or full is True:
            log(name + " 载货量条已满（G+B %d），跳过" % round(gb))
            return False

        # ① 自动装船（不消耗）
        opened = False
        for k in range(2):
            dev.tap(auto_pt[0], auto_pt[1], "图色:自动装船")
            dev.sleep(2.0)
            img = dev.cap()
            opened = img is not None and self._dialog_open(img)
            if not opened and img is not None:
                dev.save_fail_shot("trade_dialog_missing", img)
            log(name + " 自动装船 弹窗=" + ("是" if opened else "否"))
            if opened:
                break
            log(name + " 自动装船没弹窗，重试 %d" % (k + 1))
        if not opened:
            log(name + " 确认框始终没出现，跳过该码头")
            return False

        # ② 最高载货量（不消耗，按钮变绿）
        max_pt = b.get("max_load", [0.573, 0.556])
        confirm_pt = b.get("confirm_load", [0.5, 0.677])
        dev.tap(max_pt[0], max_pt[1], "图色:最高载货量")
        dev.sleep(1.0)
        img = dev.cap()
        g = V.greenness(img, confirm_pt[0], confirm_pt[1], 0.030, 0.022) if img is not None else 0
        if g < GREEN:
            alt = b.get("max_load2", [0.647, 0.921])
            log(name + " 换成底部「最高载货量」@(%.3f,%.3f)" % (alt[0], alt[1]))
            dev.tap(alt[0], alt[1], "图色:最高载货量(底部)")
            dev.sleep(1.2)
            img = dev.cap()
            g = V.greenness(img, confirm_pt[0], confirm_pt[1], 0.030, 0.022) if img is not None else 0
        if g < GREEN:
            log(name + " 装船按钮仍是灰的（绿度 %d），关掉确认框" % round(g))
            dclose = b.get("dlg_close", [0.604, 0.152])
            dev.tap(dclose[0], dclose[1], "图色:关闭装船确认框")
            dev.sleep(1.0)
            return False

        log(name + " 最高载货量已选（绿度 %d），点装船" % round(g))
        # ③ 绿色「装船」—— 唯一消耗点
        dev.tap(confirm_pt[0], confirm_pt[1], "图色:装船")
        dev.sleep(1.8)

        # ④ 收确认框/奖励层，等回到贸易中心（别急着按返回）
        dclose = b.get("dlg_close", [0.604, 0.152])
        for j in range(8):
            dev.sleep(1.0)
            img = dev.cap()
            if img is None:
                continue
            dlg = self._dialog_open(img)
            if not dlg and nav.tap_continue(dev, img):
                continue
            back = self._in_trade(img)
            if dlg:
                dev.tap(dclose[0], dclose[1], "图色:关闭装船确认框")
                dev.sleep(1.0)
                continue
            if back:
                break
            if j >= 5:
                log(name + " 装船后一直没回到贸易中心，按一次返回键收尾")
                dev.back()
                dev.sleep(1.2)
        return True

    def run(self, dev):
        log = dev.log
        allow_dock = FEAT.on("trade", "dock")
        allow_shops = (FEAT.on("trade", "parrot") or FEAT.on("trade", "beads")
                       or FEAT.on("trade", "buy") or FEAT.on("trade", "coin"))
        if not (allow_dock or allow_shops):
            log("海上贸易中心：所有子功能均未勾选 → 跳过")
            return True
        cd = CD.Cooldown(dev.serial)
        if not cd.ready("trade"):
            log("海上贸易还在冷却（%s后），跳过" % CD.fmt(cd.left_ms("trade")))
            return True

        if not nav.back_to_main(dev):
            return False

        ok = False
        # ★ 2026-12-05：成功后必须立刻退出循环。
        #   原来写 range(2) 没 break，第二轮会站在贸易中心界面里找「王国活动」入口，
        #   找不到就把刚进好的界面 back 掉，再拿残留的 ok=True 去主界面盲点码头，
        #   读出 438 这种假载货量，判成「已满/已出航」，一个码头都装不上还排 1 小时冷却。
        for attempt in range(2):
            if ok:
                break
            eimg = dev.cap()
            ep = nav.tap_kingdom_event(dev, eimg) if eimg is not None else None
            if not ep:
                log("没认出「王国活动」入口，跳过")
                nav.back_to_main(dev)
                continue
            dev.sleep(2.8)
            pt = gamecfg.screen("kingdom_activity").get("buttons", {}).get("trade_center")
            nav.tap_activity_entry(dev, ["海上贸易中心", "贸易中心"], pt)
            dev.sleep(3.4)
            img = dev.cap()
            ok = img is not None and self._in_trade(img)
            if not ok and attempt == 0:
                log("没进到海上贸易中心，回主界面重试一次")
                nav.back_to_main(dev)
        if not ok:
            log("没进到海上贸易中心，跳过")
            nav.back_to_main(dev)
            return False

        loaded = 0
        try:
            img = dev.cap()
            items = []
            if img is not None:
                try:
                    items = ocr.read_text(img)
                except Exception:
                    items = []
            unlocked = (not any("购买王国通行证解锁" in it["text"] for it in items)
                        and any("第3码头" in it["text"] for it in items))
            docks = list(self.T.get("docks", ["dock1", "dock2", "dock3"]))
            if not unlocked:
                log("第3码头未解锁（需王国通行证），跳过")
                docks = docks[:2]
            if allow_dock:
                for name in docks:
                    d = self.B.get(name, [0.095, 0.3])
                    dev.tap(d[0], d[1], "图色:码头" + name)
                    dev.sleep(1.0)
                    if self._load_one(dev, name):
                        loaded += 1
                log("本轮装船 %d/%d 个码头" % (loaded, len(docks)))
            else:
                log("码头装船未勾选 → 不装船")

            # 自动采集两个商店（免费；物品库勾选中的物品顺手购买）
            if allow_shops and self._wait_trade(dev, 12):
                try:
                    from .shop_collect import collect_shops
                    collect_shops(dev)
                except Exception as e:
                    log("商店自动采集异常：%s" % e)
            else:
                log("装船后没等到贸易中心，跳过商店采集")
        finally:
            if self._at_trade(dev):
                img = dev.cap()
                leftover = img is not None and self._dialog_open(img)
                if leftover:
                    dclose = self.B.get("dlg_close", [0.604, 0.152])
                    dev.tap(dclose[0], dclose[1], "图色:关闭装船确认框")
                    dev.sleep(1.0)
                cl = self.B.get("close", [0.968, 0.054])
                dev.tap(cl[0], cl[1], "图色:关闭贸易中心")
                dev.sleep(1.0)
            nav.back_to_main(dev)

        # 跟着商店补货走；两商店没读数时 1 小时兜底
        next_ms = 0
        for key in ("parrot_refresh_item", "parrot_refresh_coin"):
            c = cd.get(key)
            if c > CD.now_ms() and (not next_ms or c < next_ms):
                next_ms = c
        if not next_ms:
            next_ms = CD.now_ms() + 3600 * 1000
        cd.set("trade", next_ms)
        log("下次海上贸易 = %s后（跟着商店补货走）" % CD.fmt(next_ms - CD.now_ms()))
        return True
