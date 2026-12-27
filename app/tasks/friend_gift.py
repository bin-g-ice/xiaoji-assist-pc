# -*- coding: utf-8 -*-
"""赠送好友礼物（移植 APK 功能/好友礼物.js）：每天一次，按早上 5 点换日。

主界面右上「好友」→ 世界聊天/好友列表 → 左侧「好友」tab → 底部「全部」
（双模板取分高 + 绿度判定真实状态，灰按钮/遮罩/双帧复查防误判）。
"""
from .base import Task
from ..core import features as FEAT, nav, ocr, vision as V

ENTRY_BOX = [0.760, 0.000, 0.900, 0.100]
TAB_BOX = [0.000, 0.140, 0.100, 0.380]
SEND_BOX = [0.560, 0.850, 0.880, 1.000]


class FriendGiftTask(Task):
    key = "gift"
    label = "赠送好友礼物"
    daily = True
    day_offset_hours = 5

    def _wait_social(self, dev, log):
        """点好友入口后轮询：世界聊天 / 好友列表都认。返回 (in_chat, in_friends)。"""
        in_chat = in_friends = False
        for w in range(10):
            dev.sleep(1.0)
            ic = dev.cap()
            if ic is None:
                continue
            try:
                txt0 = ""
                for it in ocr.read_text(ic, [0.02, 0.01, 0.55, 0.14]):
                    txt0 += it["text"]
                if "世界聊天" in txt0:
                    in_chat = True
                if not in_chat and ("好友管理" in txt0 or "好友（" in txt0 or "好友(" in txt0):
                    in_friends = True
                if not in_chat and not in_friends:
                    has_world = has_friend = False
                    for it in ocr.read_text(ic, [0.00, 0.03, 0.13, 0.72]):
                        if it["text"].startswith("世界"):
                            has_world = True
                        if it["text"].startswith("好友"):
                            has_friend = True
                    if has_world and has_friend:
                        in_friends = True
            except Exception:
                pass
            if in_chat or in_friends:
                log(("好友列表" if in_friends else "世界聊天") + "已打开（等待约 %d 秒）" % (w + 1))
                break
        return in_chat, in_friends

    def run(self, dev):
        log = dev.log
        if not FEAT.on("gift", "send"):
            log("赠送好友礼物：一键送礼未勾选 → 跳过")
            self.completed_today = True
            return True
        self.completed_today = None
        nav.back_to_main(dev, 8)
        dev.sleep(0.8)

        # ① 主界面右上「好友」
        img = dev.cap()
        if img is None:
            return False
        e = V.find_tpl_pos(img, "friend_entry.png", ENTRY_BOX, 0.72)
        if e["score"] < 0.72:
            log("找不到主界面「好友」入口（分%.2f）" % e["score"])
            dev.save_fail_shot("friends_entry", img)
            return False
        log("点「好友」入口(%.2f) @(%.3f,%.3f)" % (e["score"], e["cx"], e["cy"]))
        dev.tap(e["cx"], e["cy"], "模板:好友入口")

        in_chat, in_friends = self._wait_social(dev, log)
        if not in_chat and not in_friends:
            log("好友/世界聊天 10 秒内没加载出来")
            dev.save_fail_shot("friends_no_chat")
            nav.back_to_main(dev, 6)
            return False

        # ② 左侧「好友」tab（已经是好友列表就跳过）
        tabbed = in_friends
        for _ in range(3):
            if tabbed:
                break
            im = dev.cap()
            if im is None:
                break
            pt = None
            try:
                for it in ocr.read_text(im, [0.00, 0.14, 0.12, 0.62]):
                    if it["text"] in ("好友", "好友·", "好友·1"):
                        pt = {"cx": it["cx"], "cy": it["cy"]}
                        break
            except Exception:
                pass
            if not pt:
                tb = V.find_tpl_pos(im, "friend_tab_active.png", TAB_BOX, 0.72)
                if tb["score"] >= 0.72:
                    pt = {"cx": tb["cx"], "cy": tb["cy"]}
                    log("「好友」tab 模板兜底(%.2f)" % tb["score"])
            if pt:
                log("点左侧「好友」tab @(%.3f,%.3f)" % (pt["cx"], pt["cy"]))
                dev.tap(pt["cx"], pt["cy"], "OCR:好友tab")
                tabbed = True
                dev.sleep(2.0)
                break
            dev.sleep(1.0)
        if not tabbed:
            log("找不到「好友」tab（OCR 和模板都没命中）")
            dev.save_fail_shot("friends_tab")
            nav.back_to_main(dev, 6)
            return False

        # ③ 底部「全部」：绿度判真实状态
        clicked = 0
        for _ in range(4):
            im2 = dev.cap()
            if im2 is None:
                break
            gg = V.find_tpl_pos(im2, "friend_send_all_gray.png", SEND_BOX, 0.80)
            g = V.find_tpl_pos(im2, "friend_send_all.png", SEND_BOX, 0.80)
            best = g if g["score"] >= gg["score"] else gg
            green = 0.0
            dim = 999.0
            if best["score"] >= 0.80:
                green = V.greenness(im2, best["cx"], best["cy"], 0.048, 0.032)
                if green < 15:
                    dim = V.overall(im2)
            if best["score"] >= 0.80 and green >= 25:
                log("绿色「全部」(%.2f，绿度 %d) → 一键送礼"
                    % (best["score"], round(green)))
                dev.tap(best["cx"], best["cy"], "模板:好友送礼全部")
                clicked += 1
                dev.sleep(2.2)
                dev.save_fail_shot("friends_after_click")
                continue
            if best["score"] >= 0.80 and green < 15:
                if dim < 60:
                    # 遮罩/送礼动画：找确认框点掉，找不到按返回退出遮罩
                    cimg = dev.cap()
                    conf = None
                    if cimg is not None:
                        try:
                            for it in ocr.read_text(cimg, [0.22, 0.25, 0.78, 0.85]):
                                if it["text"] in ("确定", "确认", "赠送", "确定赠送") or \
                                        "全部赠送" in it["text"]:
                                    conf = it
                                    break
                        except Exception:
                            pass
                    if conf:
                        log("「全部」变灰但画面偏暗（亮度 %d）→ 点确认框 @(%.3f,%.3f)"
                            % (round(dim), conf["cx"], conf["cy"]))
                        dev.tap(conf["cx"], conf["cy"], "OCR:好友送礼确认")
                        dev.sleep(1.8)
                    else:
                        log("「全部」变灰但画面偏暗（亮度 %d）→ 疑似弹窗遮罩，按返回键退出后重看"
                            % round(dim))
                        dev.back()
                        dev.sleep(1.2)
                    continue
                # 双帧确认
                dev.sleep(0.8)
                im3 = dev.cap()
                green3 = -1.0
                if im3 is not None:
                    gg3 = V.find_tpl_pos(im3, "friend_send_all_gray.png", SEND_BOX, 0.80)
                    g3 = V.find_tpl_pos(im3, "friend_send_all.png", SEND_BOX, 0.80)
                    best3 = g3 if g3["score"] >= gg3["score"] else gg3
                    if best3["score"] >= 0.80:
                        green3 = V.greenness(im3, best3["cx"], best3["cy"], 0.048, 0.032)
                if green3 >= 25:
                    log("「全部」第一次灰、复查又变绿（绿度 %d）→ 刚才只是短暂禁用，再送一次"
                        % round(green3))
                    continue
                log("「全部」已变灰(%.2f，绿度 %d，亮度 %d) → 今天的礼物已送完"
                    % (best["score"], round(green), round(dim)))
                self.completed_today = True
                break
            log("没看到「全部」按钮（模板%.2f 绿度 %d）" % (best["score"], round(green)))
            dev.sleep(1.2)

        done = self.completed_today is True
        if not done:
            dev.save_fail_shot("friends_not_gray")
        nav.back_to_main(dev, 8)
        if done:
            log("赠送好友礼物完成（共点 %d 次）" % clicked)
            return True
        log("好友礼物没确认到变灰（点了 %d 次），下次再试" % clicked)
        self.completed_today = False
        return clicked > 0
