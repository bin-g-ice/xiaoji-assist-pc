# -*- coding: utf-8 -*-
"""梦幻繁星岛（移植 APK 功能/梦幻繁星岛.js）。

链路：主界面「王国活动」→ 活动面板「梦幻繁星岛」→ 自己的小岛。

每日三条任务 + 一个 3/3 进度宝箱：
  ① 聆听小岛饼干对白 1 次 → 岛上点红色头发饼干
  ② 登录回忆小岛 1 次 → 航海手册 →「登陆回忆小岛」→ 回忆小岛 → 返回
  ③ 拜访好友小岛 1 次 →「展示」→「好友小岛照片」→ 卡片蓝色跳转 → 返回
  三条完成后小岛右上「任务」→ 每日任务面板领奖

★ 领奖判据（2026-12-07 重写）：任务面板每行右侧那个「绿色带白勾方块」
  是**完成状态标记 / 奖励货币图标**，不是可点按钮。旧版把 green_pixels
  阈值 2400 当「未领取」，可实测任务面板绿色只有 1965~2741，而且固定 y
  比按钮中心偏上 0.03~0.05 → 每次点空 → 连点 12 次、日志谎报「领取 12 个」。
  现在：绿色只用来数「完成了几条」，点击只认 OCR 读到的「领取」文字，
  且点一次画面没变就立刻停手。
★ 好友小岛右下「返回」贴纸点不动，直接按 Android 返回键。
★ 一天一次：面板三条都「完成」就写当天标记。
"""
import time

import cv2
import numpy as np

from .base import Task
from ..core import features as FEAT, nav, ocr, vision as V

BOX = {
    "task": [0.920, 0.170, 1.000, 0.300],    # 小岛右上「任务」
    "manual": [0.855, 0.855, 0.985, 0.995],  # 右下「航海手册」
    "show": [0.760, 0.870, 0.880, 0.995],    # 右下「展示」
    "login": [0.120, 0.680, 0.480, 0.950],   # 航海手册页「登陆回忆小岛」
    "mem_back": [0.870, 0.830, 1.000, 1.000],
    "fr_tab": [0.005, 0.215, 0.215, 0.355],
    "fr_jump": [0.500, 0.130, 0.620, 0.260],
    "fr_back": [0.860, 0.800, 1.000, 1.000],
}


def _clean(t):
    return "".join(str(t or "").split())


class StarTask(Task):
    key = "star"
    label = "梦幻繁星岛"
    daily = True

    # ---------------- 基础 ----------------
    def _hit(self, img, tpl, box, thr):
        p = V.find_tpl_pos(img, tpl, box, thr)
        return p if p["score"] >= thr else None

    def _scene(self, img, log=None):
        """当前界面：island / manual / memory / show / friend / unknown。

        只认「航海手册」判自家小岛：回忆小岛右上也有同款「任务」按钮，
        拿任务按钮当判据会把回忆小岛误判成自家小岛。
        """
        if self._hit(img, "star_island_manual.png", BOX["manual"], 0.80):
            return "island"
        if self._hit(img, "star_login_memory.png", BOX["login"], 0.78):
            return "manual"
        try:
            its = ocr.read_text(img)
            mem_w = show_w = island_w = manual_w = friend_w = False
            for it in its:
                t = _clean(it["text"])
                cx, cy = it["cx"], it["cy"]
                if "航海手册" in t:
                    if cy > 0.78 and cx > 0.70:
                        island_w = True
                    else:
                        manual_w = True
                if "登陆回忆小岛" in t or "登录回忆小岛" in t:
                    manual_w = True
                elif "回忆小岛" in t:
                    mem_w = True
                if "好友小岛照片" in t or ("好友小岛" in t and len(t) <= 8):
                    show_w = True
                # 回忆/好友小岛画面上只有右下角「返回」贴纸，没有其它文字
                if "返回" in t and cx > 0.82 and cy > 0.84:
                    friend_w = True
            if manual_w:
                return "manual"
            if mem_w:
                return "memory"
            if show_w:
                return "show"
            if friend_w:
                return "friend"
            if island_w:
                return "island"
        except Exception:
            pass
        if self._hit(img, "star_friend_tab.png", BOX["fr_tab"], 0.72):
            return "show"
        if self._hit(img, "star_memory_back.png", BOX["mem_back"], 0.78):
            return "memory"
        if self._hit(img, "star_friend_back.png", BOX["fr_back"], 0.78):
            return "friend"
        return "unknown"

    def _wait_scene(self, dev, want, sec=10):
        deadline = time.time() + sec
        while time.time() < deadline:
            img = dev.cap()
            if img is not None and self._scene(img) == want:
                return True
            dev.sleep(0.7)
        return False

    def _tap_in(self, dev, tpl, box, thr, what, tries=4):
        for _ in range(tries or 4):
            img = dev.cap()
            if img is None:
                break
            p = self._hit(img, tpl, box, thr)
            if p:
                dev.log("梦幻繁星岛：%s (分 %.2f) @(%.3f,%.3f)"
                        % (what, p["score"], p["cx"], p["cy"]))
                dev.tap(p["cx"], p["cy"], "模板:" + tpl)
                return True
            dev.sleep(0.8)
        dev.log("梦幻繁星岛：没找到「%s」" % what)
        return False

    def _tap_by_word(self, dev, words, box, what):
        """模板认不出时用 OCR 找按钮（文字命中本身是点击证据）。"""
        img = dev.cap()
        if img is None:
            return False
        best = None
        try:
            b = [max(0.0, box[0] - 0.02), max(0.0, box[1] - 0.02),
                 min(1.0, box[2] + 0.02), min(1.0, box[3] + 0.02)]
            for it in ocr.read_text(img, box=b):
                t = _clean(it["text"])
                if not t or len(t) > 10:
                    continue
                if not (box[0] <= it["cx"] <= box[2] and box[1] <= it["cy"] <= box[3]):
                    continue
                if any(w in t for w in words):
                    best = it
                    break
        except Exception:
            pass
        if best:
            dev.log("梦幻繁星岛：%s（OCR）@(%.3f,%.3f)" % (what, best["cx"], best["cy"]))
            dev.tap(best["cx"], best["cy"], "OCR:" + best["text"])
            return True
        return False

    def _wait_story_end(self, dev, sec=8):
        """等剧情/加载页自己结束：全程不点、不返回。"""
        deadline = time.time() + sec
        waited = False
        while time.time() < deadline:
            img = dev.cap()
            if img is None:
                dev.sleep(1.0)
                continue
            if not nav.story_open(img):
                return waited
            waited = True
            dev.sleep(1.5)
        return waited

    def _task_panel_open(self, img):
        try:
            for it in ocr.read_text(img):
                t = _clean(it["text"])
                if "任务清单" in t or "每日任务于每天" in t:
                    return True
                if "每日任务" in t and it["cy"] > 0.82:
                    return True
        except Exception:
            pass
        return False

    # ---------------- ① 点饼干 ----------------
    def _cookie_points(self, img):
        """扫中央草坪找可点击的饼干角色候选。

        ★ 2026-12-07 重写（用户反馈「没点到饼干，最后一个任务没完成」）：
          旧版只认「鲜红头发」（r>160 & r-g>85 & r-b>85）且用 36x24 稀疏网格
          采样。实测同一个小岛上站着三个饼干：红发饼干 RGB(201,65,53)、
          姜饼人 RGB(186,132,75)、橙黄发饼干 RGB(223,174,98)——后两个
          旧判据完全扫不到；网格间距 28x24 像素也太粗，小红块常常一个
          采样点都落不上 → 整轮「没扫到红色头发饼干」直接放弃。
          现在改成连通域找人形色块：非草地、非深色、饱和度高、面积够、
          高 ≥ 宽×0.9（站立的角色），红发/棕/橙黄/金发都能进；
          排序按「离小岛中心近」优先，点错了也有「没出现对白就跳过」兜底。
        """
        h, w = img.shape[:2]
        if not w or not h:
            return []
        x0, x1 = int(w * 0.26), int(w * 0.78)
        y0, y1 = int(h * 0.33), int(h * 0.86)
        reg = img[y0:y1, x0:x1]
        if reg.size == 0 or reg.shape[0] < 40 or reg.shape[1] < 40:
            return []
        b = reg[:, :, 0].astype(np.int16)
        g = reg[:, :, 1].astype(np.int16)
        r = reg[:, :, 2].astype(np.int16)
        mx = np.maximum(np.maximum(r, g), b)
        mn = np.minimum(np.minimum(r, g), b)
        grass = (g >= r - 10) & (g >= b - 10)        # 草地 / 树冠
        dark = mx < 95                               # 树干 / 岩石 / 木台
        sat = (mx - mn) > 45                         # 够鲜艳
        mask = ((~grass) & (~dark) & sat).astype(np.uint8)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8), iterations=2)
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8), iterations=1)
        n, _lab, stats, _c = cv2.connectedComponentsWithStats(mask, 8)
        if n <= 1:
            return []
        rh, rw = reg.shape[:2]
        min_area = max(180, int(rh * rw * 0.00022))
        pts = []
        for i in range(1, n):
            x, y, bw, bh, area = stats[i]
            if area < min_area:
                continue
            if bh < 16 or bh > int(rh * 0.55):
                continue
            if bh < bw * 0.9:            # 站立的角色：高不小于宽（螃蟹/躺倒装饰被排掉）
                continue
            if bw > rw * 0.22:           # 太宽的是建筑/装饰
                continue
            cx = (x0 + x + bw / 2.0) / w
            cy = (y0 + y + bh / 2.0) / h
            d = ((cx - 0.5) ** 2 + (cy - 0.62) ** 2) ** 0.5   # 离小岛中心越近越优先
            pts.append({"x": round(cx, 4), "y": round(cy, 4),
                        "s": int(area), "d": round(d, 3)})
        pts.sort(key=lambda p: (p["d"], -p["s"]))
        out = []
        for p in pts:
            if len(out) >= 6:
                break
            # 去重半径 0.0015（≈3.9% 屏宽）：实测岛上相邻两个饼干相距 6%，
            # 用 0.0040 会把姜饼人和橙黄发饼干并成一个，少点一个。
            if all((p["x"] - q["x"]) ** 2 + (p["y"] - q["y"]) ** 2 >= 0.0015 for q in out):
                out.append(p)
        return out

    def _cookie_dialog_open(self, img):
        """点饼干后的对白/剧情页判定（与加载状态无关的两条判据）。"""
        if img is None:
            return False
        if nav.story_open(img):
            return True
        try:
            subtitle = main_ui = cookie_name = False
            for it in ocr.read_text(img):
                t = _clean(it["text"])
                if "读取中" in t:
                    return True
                if it["cy"] > 0.86 and len(t) >= 6:
                    subtitle = True
                if it["cy"] > 0.86 and any(k in t for k in ("冒险", "王国活动", "建造", "我的饼干")):
                    main_ui = True
                if it["cy"] < 0.30 and len(t) <= 10 and "饼干" in t:
                    cookie_name = True
            return (not main_ui) and (subtitle or cookie_name)
        except Exception:
            return False

    def _reenter_island(self, dev):
        if not nav.back_to_main(dev, log=dev.log):
            dev.log("梦幻繁星岛：重新进岛失败（回不到主界面）")
            return False
        img = dev.cap()
        ep = nav.tap_kingdom_event(dev, img) if img is not None else None
        if not ep:
            dev.save_fail_shot("star_reenter_kingdom")
        if not ep:
            dev.log("梦幻繁星岛：重新进岛没认出「王国活动」")
            return False
        dev.sleep(2.0)
        nav.tap_activity_entry(dev, ["梦幻繁星岛"], [0.725, 0.407])
        dev.sleep(2.6)
        for _ in range(14):
            im = dev.cap()
            if im is None:
                break
            if self._scene(im) == "island":
                dev.log("梦幻繁星岛：已重新进入小岛")
                return True
            if nav.tap_story(dev, im, dev.log):
                dev.sleep(1.0)
                continue
            if nav.dismiss_net_dialog(dev, im, dev.log):
                dev.sleep(1.0)
                continue
            dev.sleep(0.9)
        dev.log("梦幻繁星岛：重新进岛失败")
        return False

    def _touch_cookies(self, dev):
        img = dev.cap()
        if img is None:
            return False
        on_island = self._scene(img) == "island"
        pts = self._cookie_points(img)
        if not on_island:
            dev.log("梦幻繁星岛：点饼干时不在小岛，停手")
            return False
        if not pts:
            dev.log("梦幻繁星岛：没扫到饼干角色 → 跳过点击（不乱点）")
            return False
        dev.log("梦幻繁星岛：图色扫到 %d 个饼干角色候选" % len(pts))

        n = 0
        back_n = 0
        for p in pts:
            im = dev.cap()
            if im is None:
                break
            still = self._scene(im) == "island"
            if not still:
                sim = dev.cap()
                if sim is not None and nav.story_open(sim):
                    dev.log("梦幻繁星岛：点饼干后进入剧情页 → 等它播完（不点击）")
                    self._wait_story_end(dev, 10)
                    continue
                if back_n < 3:
                    back_n += 1
                    dev.log("梦幻繁星岛：点候选后离开了小岛 → 按返回回小岛（%d/3）" % back_n)
                    dev.back()
                    dev.sleep(1.5)
                    bim = dev.cap()
                    back_ok = bim is not None and self._scene(bim) == "island"
                    in_story = bim is not None and nav.story_open(bim)
                    if back_ok:
                        continue
                    if in_story:
                        self._wait_story_end(dev, 10)
                        continue
                    if self._reenter_island(dev):
                        continue
                dev.log("梦幻繁星岛：点饼干时已不在小岛，停手")
                break
            dev.log("梦幻繁星岛：点饼干候选 (%.3f,%.3f)，色块分 %d"
                    % (p["x"], p["y"], p["s"]))
            dev.tap(p["x"], p["y"], "图色:饼干角色")

            got_dialog = left_island = build_page = False
            for wi in range(4):
                dev.sleep(0.35 if wi == 0 else 0.55)
                after = dev.cap()
                if after is None:
                    break
                on_is = self._scene(after) == "island"
                got_dialog = nav.story_open(after) if on_is else self._cookie_dialog_open(after)
                if not got_dialog:
                    try:
                        for it in ocr.read_text(after):
                            t = _clean(it["text"])
                            if (2 <= len(t) <= 10 and "饼干" in t
                                    and abs(it["cx"] - p["x"]) < 0.13
                                    and abs(it["cy"] - p["y"]) < 0.32):
                                got_dialog = True
                                dev.log("梦幻繁星岛：点中饼干 → 出现名字「%s」" % t)
                                break
                    except Exception:
                        pass
                if not got_dialog and not on_is:
                    left_island = True
                    try:
                        for it in ocr.read_text(after):
                            t = _clean(it["text"])
                            if any(k in t for k in ("快捷键", "镜头缩放", "镜头移动")):
                                build_page = True
                                break
                    except Exception:
                        pass
                if got_dialog or left_island:
                    break

            if got_dialog:
                n += 1
                dev.log("梦幻繁星岛：点中饼干，对白页最多等 4 秒就继续")
                self._wait_story_end(dev, 4)
                continue
            if left_island:
                dev.log("梦幻繁星岛：" + ("候选点到了建造说明页 → 返回回小岛（该点跳过）"
                                       if build_page else
                                       "点候选后离开了小岛 → 按返回回小岛（该点跳过）"))
                dev.back()
                dev.sleep(1.5)
                bb1 = dev.cap()
                on1 = bb1 is not None and self._scene(bb1) == "island"
                if not on1:
                    dev.back()
                    dev.sleep(1.2)
                bb = dev.cap()
                back_island = bb is not None and self._scene(bb) == "island"
                if not back_island:
                    dev.log("梦幻繁星岛：返回后仍不在小岛，尝试重新进入")
                    if not self._reenter_island(dev):
                        break
                continue
            dev.log("梦幻繁星岛：点候选后没有出现饼干对白 → 场景物品/点空，跳过这个点")

        nav.settle_done(dev, 2, dev.log)
        fim = dev.cap()
        on_end = fim is not None and self._scene(fim) == "island"
        if not on_end:
            dev.log("梦幻繁星岛：点完饼干不在小岛 → 重新进入后再继续")
            self._reenter_island(dev)
        dev.log("梦幻繁星岛：岛上点了 %d 个饼干候选" % n)
        return n > 0

    # ---------------- ② 回忆小岛 ----------------
    def _do_memory(self, dev):
        self._wait_story_end(dev, 8)
        nav.settle_done(dev, 2, dev.log)
        opened = False
        for mt in range(3):
            if opened:
                break
            tapped = self._tap_by_word(dev, ["航海手册"], BOX["manual"], "航海手册")
            if not tapped:
                tapped = self._tap_in(dev, "star_island_manual.png", BOX["manual"], 0.80, "航海手册", 2)
            if not tapped:
                if self._wait_story_end(dev, 6):
                    dev.log("梦幻繁星岛：剧情结束后重试找航海手册")
                    continue
                dev.log("梦幻繁星岛：没找到「航海手册」")
                return False
            if self._wait_scene(dev, "manual", 6):
                opened = True
                break
            dev.log("梦幻繁星岛：航海手册没打开 → 重试 (%d/3)" % (mt + 1))
            nav.settle_done(dev, 1, dev.log)
            dev.sleep(1.0)
        if not opened:
            dev.save_fail_shot("star_manual_missing")
            dev.log("梦幻繁星岛：航海手册没打开")
            return False
        dev.log("梦幻繁星岛：航海手册已打开")
        dev.sleep(0.5)

        if not self._tap_in(dev, "star_login_memory.png", BOX["login"], 0.78, "登陆回忆小岛"):
            # 模板/OCR 都找不到时放大 OCR 扫左半屏
            wd = None
            sim = dev.cap()
            if sim is not None:
                try:
                    for it in ocr.read_text(sim, box=[0.10, 0.55, 0.65, 0.99], scale=2):
                        if "回忆小岛" in _clean(it["text"]):
                            wd = it
                            break
                except Exception:
                    pass
            if wd:
                dev.log("梦幻繁星岛：登陆回忆小岛（放大 OCR）@(%.3f,%.3f)" % (wd["cx"], wd["cy"]))
                dev.tap(wd["cx"], wd["cy"], "OCR:" + wd["text"])
                dev.sleep(1.0)
            else:
                dev.log("梦幻繁星岛：没找到「登陆回忆小岛」")
                return False
        if not self._wait_scene(dev, "memory", 18):
            dev.log("梦幻繁星岛：没进到回忆小岛")
            return False
        dev.sleep(0.8)
        if not self._tap_in(dev, "star_memory_back.png", BOX["mem_back"], 0.78, "回忆小岛返回"):
            return False
        if not self._wait_scene(dev, "island", 20):
            dev.log("梦幻繁星岛：回忆小岛退出后没回到小岛")
            return False
        dev.log("梦幻繁星岛：回忆小岛任务完成")
        return True

    # ---------------- ③ 好友小岛 ----------------
    def _do_friend(self, dev):
        self._wait_story_end(dev, 8)
        if not self._tap_in(dev, "star_island_show.png", BOX["show"], 0.72, "展示"):
            if not self._tap_by_word(dev, ["展示"], BOX["show"], "展示"):
                return False
        if not self._wait_scene(dev, "show", 8):
            dev.save_fail_shot("star_show_missing")
            dev.log("梦幻繁星岛：展示小岛没打开")
            return False
        dev.sleep(0.6)
        if not self._tap_in(dev, "star_friend_tab.png", BOX["fr_tab"], 0.70, "好友小岛照片", 2):
            dev.log("梦幻繁星岛：好友页签模板没认出 → 不点（不用盲点）")
            return False
        dev.sleep(1.0)
        if not self._tap_in(dev, "star_friend_jump.png", BOX["fr_jump"], 0.78, "好友小岛蓝色跳转"):
            return False
        if not self._wait_scene(dev, "friend", 18):
            dev.log("梦幻繁星岛：没进到好友小岛")
            return False
        dev.sleep(0.7)
        # 右下「返回」贴纸点不动，返回键能直接退回展示小岛
        dev.log("梦幻繁星岛：好友小岛内按返回键退出")
        dev.back()
        dev.sleep(1.6)
        if not self._wait_scene(dev, "show", 10):
            if self._wait_scene(dev, "island", 2):
                dev.log("梦幻繁星岛：好友小岛返回后直接回了自己的小岛")
                return True
            dev.log("梦幻繁星岛：好友小岛返回后既不在展示页也不在小岛")
            dev.save_fail_shot("star_friend_back")
            return False
        img = dev.cap()
        x = nav.find_x(img) if img is not None else None
        if x:
            dev.tap(x["cx"], x["cy"], "图色:展示页X")
            dev.sleep(1.4)
        if not self._wait_scene(dev, "island", 10):
            dev.log("梦幻繁星岛：展示页没关回小岛")
            return False
        dev.log("梦幻繁星岛：好友小岛任务完成")
        return True

    # ---------------- ④ 领奖 ----------------
    def _green_marks(self, img, xs=(0.700, 0.724, 0.750), rw=0.026,
                     min_h=0.018, fill=0.14):
        """按钮列纵向扫描，返回每个绿色块的垂直中心（比例）。

        ★ 2026-12-07：任务面板每行右侧的绿色带白勾方块 = 「完成」标记 /
          奖励货币图标，**不可点击**。这里只用来数「完成了几条」，
          绝不拿它当领取按钮去点（旧版就是固定 y 去点，全部点空）。
        ★ fill 阈值实测：绿方块里有白勾和圆角，每行绿色像素只占 ~18%，
          用 0.55 会一个都扫不到（marks 恒为 0）；0.14 在三列上都稳定
          给出 3 个块，中心 0.35/0.50/0.645，与像素实测一致。
        """
        best = []
        for x in xs:
            r = self._green_marks_at(img, x, rw, min_h, fill)
            if len(r) > len(best):
                best = r
        return best

    @staticmethod
    def _green_marks_at(img, x, rw, min_h, fill):
        try:
            h, w = img.shape[:2]
            if not h or not w:
                return []
            xs = int(x * w)
            half = max(4, int(rw * w))
            x0, x1 = max(0, xs - half), min(w, xs + half)
            col = img[:, x0:x1]
            if col.size == 0 or x1 - x0 < 8:
                return []
            b = col[:, :, 0].astype(np.int32)
            g = col[:, :, 1].astype(np.int32)
            r = col[:, :, 2].astype(np.int32)
            m = (g > r + 40) & (g > b + 40) & (g > 120)
            cnt = m.sum(axis=1)
            thr = max(4, int((x1 - x0) * fill))
            need = max(6, int(h * min_h))
            out = []
            y = 0
            while y < h:
                if cnt[y] >= thr:
                    y2 = y
                    while y2 < h and cnt[y2] >= thr:
                        y2 += 1
                    if (y2 - y) >= need:
                        out.append(round((y + y2) / 2.0 / h, 4))
                    y = y2
                else:
                    y += 1
            return out
        except Exception:
            return []

    @staticmethod
    def _img_diff(a, b):
        """两帧平均像素差（0~255）。形状不同直接判「变了」。"""
        if a is None or b is None:
            return 999.0
        if a.shape != b.shape:
            return 999.0
        try:
            return float(np.abs(a.astype(np.int16) - b.astype(np.int16)).mean())
        except Exception:
            return 999.0

    def _reopen_task_panel(self, dev):
        """面板被上滑/奖励动画带关时重新打开（最多 3 轮）。"""
        for _ in range(3):
            if not self._tap_in(dev, "star_island_task.png", BOX["task"], 0.78, "任务", 1):
                dev.sleep(0.6)
                continue
            for _ in range(5):
                dev.sleep(0.8)
                im = dev.cap()
                if im is not None and self._task_panel_open(im):
                    return True
        return False

    def _claim_rewards(self, dev, claim=True):
        """打开「每日任务」面板：读完成状态，必要时才领奖。

        ★ 2026-12-07 重写（用户反馈「没有完成怎么乱领」「一直点绿色的货币」）：
          面板每行右侧的绿色带白勾方块是「完成」标记 / 奖励货币图标，
          不是可点按钮。旧版用 green_pixels>2400 判「有奖励可领」，再用
          固定 y=[0.308,0.472,0.594] 去点——实测绿块中心在 0.35/0.50/0.645，
          每处都偏上 0.03~0.05，点空后画面不变，于是同一坐标连点 12 次，
          日志还谎报「领取 12 个」（其实一个都没领到）。
          现在：绿色只用来数完成条数；点击只认 OCR 的「领取」文字，
          点一次画面没变立刻停手。claim=False 时纯读状态，不点任何东西。
        """
        res = {"opened": False, "claimed": 0, "done": False, "marks": 0, "texts": 0}
        if not self._tap_in(dev, "star_island_task.png", BOX["task"], 0.78, "任务"):
            return res
        for _ in range(5):
            dev.sleep(1.0)
            im = dev.cap()
            if im is None:
                break
            res["opened"] = self._task_panel_open(im)
            if res["opened"]:
                break
        if not res["opened"]:
            dev.save_fail_shot("star_taskpanel_missing")
            dev.log("梦幻繁星岛：任务面板没打开")
            return res

        # 保证停在「每日任务」页签
        tab = dev.cap()
        if tab is not None:
            try:
                for it in ocr.read_text(tab):
                    if "每日任务" in _clean(it["text"]) and it["cy"] > 0.82:
                        dev.tap(it["cx"], it["cy"], "OCR:" + it["text"])
                        dev.sleep(1.0)
                        break
            except Exception:
                pass

        # ---- 领奖：只认 OCR 的「领取」文字，绝不点绿色图标 ----
        if claim:
            tried = set()
            for _ in range(8):
                img = dev.cap()
                if img is None:
                    break
                if not self._task_panel_open(img):
                    if not self._reopen_task_panel(dev):
                        break
                    continue
                hit = None
                try:
                    for it in ocr.read_text(img):
                        t = _clean(it["text"])
                        if "领取" not in t or len(t) > 8:
                            continue
                        if it["cx"] < 0.60:      # 只认右侧按钮列
                            continue
                        key = (round(it["cx"], 3), round(it["cy"], 3))
                        if key in tried:
                            continue
                        hit = (it["cx"], it["cy"], key)
                        break
                except Exception:
                    pass
                if not hit:
                    break
                cx, cy, key = hit
                tried.add(key)
                dev.tap(cx, cy, "OCR:领取")
                dev.sleep(1.3)
                after = dev.cap()
                if self._img_diff(img, after) < 1.2:
                    dev.log("梦幻繁星岛：点「领取」后画面没变 → 那不是按钮，停手")
                    break
                res["claimed"] += 1
                dev.log("梦幻繁星岛：领取奖励成功（累计 %d）" % res["claimed"])
            if res["claimed"]:
                dev.log("梦幻繁星岛：本次真的领到 %d 个" % res["claimed"])

        # ---- 读完成状态：绿色勾数 + 「完成」文字数，有「进行中」则强制未完成 ----
        img2 = dev.cap()
        if img2 is not None and not self._task_panel_open(img2):
            if self._reopen_task_panel(dev):
                img2 = dev.cap()
        if img2 is not None and self._task_panel_open(img2):
            res["marks"] = len(self._green_marks(img2))
            its = []
            try:
                its = ocr.read_text(img2)
            except Exception:
                its = []
            prog = False
            for it in its:
                t = _clean(it["text"])
                if t == "完成" or ("完成" in t and len(t) <= 4):
                    res["texts"] += 1
                if "进行中" in t or "未完成" in t:
                    prog = True
            if prog:
                res["done"] = False
            else:
                res["done"] = bool(res["marks"] >= 3 or res["texts"] >= 3)
            dev.log("梦幻繁星岛：面板完成标记 %d 个、完成文字 %d 处%s → %s"
                    % (res["marks"], res["texts"], "（有进行中）" if prog else "",
                       "今日三条已完成" if res["done"] else "还有任务没做完"))
        im2 = dev.cap()
        if im2 is not None:
            nav.tap_close_x(dev, im2, dev.log)
        dev.sleep(0.8)
        return res

    # ---------------- 退出 ----------------
    def _leave_island(self, dev):
        for _ in range(7):
            img = dev.cap()
            if img is None:
                break
            st = self._scene(img)
            x = nav.find_x(img)
            main = nav.in_main(img)
            if main:
                break
            if st != "island":
                if x:
                    break
                dev.sleep(1.5)
                continue
            if x:
                dev.log("梦幻繁星岛：点小岛右上 X 退出")
                dev.tap(x["cx"], x["cy"], "图色:小岛X")
                dev.sleep(2.5)
            else:
                dev.sleep(1.2)
        if not nav.back_to_main(dev, log=dev.log):
            dev.log("梦幻繁星岛：退出小岛后没回到主界面")

    def _escape_star(self, dev):
        """上次流程中断可能停在任意子界面：好友小岛按返回，其余点右上 X。"""
        for _ in range(8):
            img = dev.cap()
            if img is None:
                return False
            st = self._scene(img)
            x = None if st == "friend" else nav.find_x(img)
            if st == "unknown":
                return True
            if st == "friend":
                dev.log("梦幻繁星岛：上次停在好友小岛 → 按返回键退出")
                dev.back()
                dev.sleep(1.5)
                continue
            if x:
                dev.log("梦幻繁星岛：退出未走完的「%s」界面（点右上 X）" % st)
                dev.tap(x["cx"], x["cy"], "图色:" + st + "X")
                dev.sleep(1.5)
                continue
            dev.log("梦幻繁星岛：退出未走完的「%s」界面（返回键）" % st)
            dev.back()
            dev.sleep(1.5)
        return False

    def _back_to_island(self, dev, where):
        snap_done = False
        for i in range(4):
            img = dev.cap()
            if img is None:
                return False
            st = self._scene(img)
            if st == "island":
                return True
            dev.log("梦幻繁星岛：%s失败后停在「%s」→ 返回键回小岛 (%d/4)" % (where, st, i + 1))
            if st == "unknown" and not snap_done:
                dev.save_fail_shot("star_back_unknown")
                snap_done = True
            dev.back()
            dev.sleep(1.5)
        im2 = dev.cap()
        if im2 is not None and self._scene(im2) == "island":
            return True
        dev.log("梦幻繁星岛：%s失败后按返回键回不到小岛 → 重新进岛" % where)
        if self._reenter_island(dev):
            dev.log("梦幻繁星岛：%s失败后已重新进岛" % where)
            return True
        dev.save_fail_shot("star_back_failed")
        dev.log("梦幻繁星岛：%s失败后回不到小岛" % where)
        return False

    # ---------------- 主流程 ----------------
    def run(self, dev):
        allow_cookies = FEAT.on("star", "cookies")
        allow_memory = FEAT.on("star", "memory")
        allow_friend = FEAT.on("star", "friend")
        allow_claim = FEAT.on("star", "claim")
        if not (allow_cookies or allow_memory or allow_friend or allow_claim):
            dev.log("梦幻繁星岛：所有子功能均未勾选 → 跳过")
            self.completed_today = True
            return True
        self._escape_star(dev)
        if not nav.back_to_main(dev, log=dev.log):
            dev.log("梦幻繁星岛：回不到主界面")
            return False

        eimg = dev.cap()
        ep = nav.tap_kingdom_event(dev, eimg) if eimg is not None else None
        if not ep:
            dev.log("梦幻繁星岛：没认出「王国活动」入口")
            dev.save_fail_shot("star_kingdom_event")
            return False
        dev.sleep(2.0)

        ent = nav.tap_activity_entry(dev, ["梦幻繁星岛"], [0.725, 0.407])
        if not ent:
            dev.log("梦幻繁星岛：OCR 没认出入口文字，走了备用坐标")
        dev.sleep(2.6)

        on_island = False
        for _ in range(14):
            im = dev.cap()
            if im is None:
                break
            if self._scene(im) == "island":
                on_island = True
                break
            if nav.tap_story(dev, im, dev.log):
                dev.sleep(1.0)
                continue
            if nav.dismiss_net_dialog(dev, im, dev.log):
                dev.sleep(1.0)
                continue
            dev.sleep(0.9)
        if not on_island:
            dev.log("梦幻繁星岛：没进到自己的小岛")
            dev.save_fail_shot("star_island_enter")
            nav.back_to_main(dev, log=dev.log)
            return False
        dev.log("梦幻繁星岛：已进入自己的小岛，先看每日任务面板")

        # ★ 2026-12-06：先开面板确认今天做完没有。三条都「完成」就直接走，
        #   不再白跑点饼干/回忆小岛/好友小岛（任务做完后那三步本来就没东西可点，
        #   以前每次都要试一遍再判失败，每天反复进岛）。
        # ★ 2026-12-07：这里只读状态（claim=False），任务没做完时绝不去点面板，
        #   避免「没完成就乱领」。
        pre = self._claim_rewards(dev, claim=False)
        if pre["done"]:
            self.completed_today = True
            dev.log("梦幻繁星岛：面板三条都已完成 → 今日跳过（不再重复进岛）")
            self._leave_island(dev)
            return True

        ok1 = self._touch_cookies(dev) if allow_cookies else True
        ok2 = self._do_memory(dev) if allow_memory else True
        if not ok2:
            self._back_to_island(dev, "回忆小岛")
        ok3 = self._do_friend(dev) if allow_friend else True
        if not ok3:
            self._back_to_island(dev, "好友小岛")
        rw = self._claim_rewards(dev, claim=allow_claim)
        ok4 = rw["opened"] if allow_claim else False

        # 一天一次：三条都「完成」或三条步骤都成功就算做完。
        # ★ 2026-12-06 用户反馈「全部完成了每天还进去」：以前这里只在
        #   ok1&ok2&ok3&ok4 全真时 return True，可任务已完成时「点饼干/回忆小岛」
        #   根本没有可点的东西 → 返回 False → 永不写当天标记 → 每轮又进一次。
        #   现在只要面板三条都「完成」就认今天做完（奖励已领完也是完成）。
        done_all = bool(rw["done"] or (ok1 and ok2 and ok3))
        self.completed_today = done_all

        self._leave_island(dev)

        if done_all:
            dev.log("梦幻繁星岛：今日任务已完成（点饼干%s 回忆小岛%s 好友小岛%s 领奖%s）→ 今天不再进"
                    % (ok1, ok2, ok3, ok4))
            return True
        dev.log("梦幻繁星岛：部分步骤没走完（点饼干%s 回忆小岛%s 好友小岛%s 领奖%s）"
                % (ok1, ok2, ok3, ok4))
        dev.save_fail_shot("star_partial")
        return False
