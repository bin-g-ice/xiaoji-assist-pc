# -*- coding: utf-8 -*-
"""怪物大骚动（移植 APK 功能/大骚动.js）：
右侧入口弹窗 → 蓝色 » 逐关跳转 → 紫怪详情 → 准备战斗 → 金色快转
→ 加号调次数 → 绿色「快转」（唯一消耗点）→ 点击完成 → 退出。"""
import re

import cv2
import numpy as np

from .base import Task
from ..core import features as FEAT, nav, ocr, vision as V

TPL = {
    "entry": "riot_entry.png",
    "close": "大骚动关闭.png",
    "monster": "riot_monster.png",
    "badge": "riot_badge.png",
    "panel": "riot_panel.png",
    "ready": "准备战斗.png",
    "gold": "大骚动金快转.png",
    "plus": "大骚动加号.png",
    "go": "快转.png",
    "done": "大骚动点击完成.png",
    "exit": "大骚动退出.png",
}

BOX = {
    "entry": [0.86, 0.27, 1.00, 0.45],
    "close": [0.75, 0.02, 0.85, 0.13],
    "monster": [0.05, 0.22, 0.95, 0.85],
    "badge": [0.35, 0.42, 0.68, 0.66],
    "panel": [0.37, 0.17, 0.54, 0.28],
    "ready": [0.64, 0.86, 0.90, 0.99],
    "gold": [0.68, 0.82, 0.83, 0.99],
    "plus": [0.52, 0.59, 0.63, 0.72],
    "go": [0.40, 0.72, 0.60, 0.85],
    "done": [0.38, 0.90, 0.62, 0.99],
    "exit": [0.92, 0.01, 1.00, 0.10],
}


def _parse_slash(t):
    t = re.sub(r"\s+", "", str(t or "")).replace("|", "/").replace("｜", "/")
    m = re.match(r"^(\d{1,2})/(\d{1,2})$", t)
    if not m:
        return None
    return {"left": int(m.group(1)), "right": int(m.group(2))}


class ChaosTask(Task):
    key = "chaos"
    label = "怪物大骚动"

    def _tap_tpl(self, dev, name, box, thr, label, attempts=5, gap=0.6):
        best = 0.0
        for _ in range(attempts):
            img = dev.cap()
            if img is not None:
                p = V.find_tpl_pos(img, TPL[name], BOX[box] if isinstance(box, str) else box, thr)
                best = max(best, p["score"])
                if p["score"] >= thr:
                    dev.tap(p["cx"], p["cy"], "模板:" + label)
                    dev.log("%s @%.3f,%.3f（%.2f）" % (label, p["cx"], p["cy"], p["score"]))
                    return p
            dev.sleep(gap)
        dev.log("%s：没找到（本次最高 %.2f，阈值 %.2f）" % (label, best, thr))
        return None

    @staticmethod
    def _blue_bands(img):
        h, w = img.shape[:2]
        x0, x1 = int(round(0.700 * w)), int(round(0.800 * w))
        y0, y1 = int(round(0.24 * h)), int(round(0.71 * h))
        bands = []
        start, last_hit = -1, -1
        for y in range(y0, y1 + 1, 2):
            row = img[y, x0:x1 + 1:3]
            if row.size == 0:
                continue
            b = row[:, 0].astype(int)
            g = row[:, 1].astype(int)
            r = row[:, 2].astype(int)
            c = int(np.count_nonzero((b > 150) & (b - r > 60) & (g > 90)))
            if c >= 3:
                if start < 0:
                    start = y
                last_hit = y
            elif start >= 0:
                if last_hit - start >= 16:
                    bands.append((start, last_hit))
                start = -1
        if start >= 0 and last_hit - start >= 16:
            bands.append((start, last_hit))
        return [{"cx": (x0 + x1) / 2.0 / w, "cy": (a + b) / 2.0 / h} for a, b in bands]

    @staticmethod
    def _row_remaining(img, row_cy):
        try:
            items = ocr.read_text(img, [0.48, max(0.0, row_cy - 0.10),
                                        0.80, min(1.0, row_cy + 0.10)])
        except Exception:
            items = []
        best = None
        for it in items:
            v = _parse_slash(it["text"])
            if not v:
                continue
            if it["cx"] < 0.54 or it["cx"] > 0.72:
                continue
            if abs(it["cy"] - row_cy) > 0.07:
                continue
            if v["left"] < 0 or v["left"] > 30:
                continue
            if not best or abs(it["cy"] - row_cy) < abs(best["cy"] - row_cy):
                best = {"left": v["left"], "cy": it["cy"]}
        return best["left"] if best else -1

    @staticmethod
    def _dialog_count(img):
        try:
            items = ocr.read_text(img, [0.34, 0.52, 0.66, 0.72])
        except Exception:
            items = []
        for it in items:
            v = _parse_slash(it["text"])
            if not v:
                continue
            if it["cx"] < 0.38 or it["cx"] > 0.62:
                continue
            if it["cy"] < 0.56 or it["cy"] > 0.68:
                continue
            return v["left"]
        return -1

    def _minus_point(self, img):
        """减号落点：优先 riot_minus.png；缺失时用「加号模板 + OCR 数字」镜像推导。

        步进器是 [−] 数字 [+]，三者同一行且以数字为中心对称，所以
        减号 x = 2*数字中心 x − 加号 x，y 与加号同高。
        两个锚点都来自识别（模板命中 + OCR 命中），不是固定坐标。
        """
        mp = V.find_tpl_pos(img, "riot_minus.png", [0.36, 0.62, 0.47, 0.72], 0.80)
        if mp is not None and mp.get("score", 0) >= 0.80:
            return {"cx": mp["cx"], "cy": mp["cy"], "src": "模板:riot_minus"}
        # 加号模板定位右锚点
        pp = V.find_tpl_pos(img, TPL["plus"], BOX["plus"], 0.85)
        if pp is None or pp.get("score", 0) < 0.85:
            return None
        # OCR 找数字左锚点（同一行）
        cx = cy = None
        try:
            for it in ocr.read_text(img, [0.34, 0.52, 0.66, 0.72]):
                if not _parse_slash(it["text"]):
                    continue
                if abs(it["cy"] - pp["cy"]) > 0.04:
                    continue
                if it["cx"] > pp["cx"]:
                    continue
                cx, cy = it["cx"], it["cy"]
                break
        except Exception:
            return None
        if cx is None:
            return None
        mx = 2.0 * cx - pp["cx"]
        if not (0.30 <= mx <= 0.60):
            return None
        return {"cx": mx, "cy": pp["cy"], "src": "镜像:加号模板+OCR数字"}

    def _open_popup(self, dev):
        # ★ 2026-12-24：720p 下右侧「大骚动」入口被白色绿勾气泡半遮时模板只有 0.83~0.87，
        #   阈值 0.88 判没找到（今日 16 次失败）；放宽到 0.80（配 res/720 原生模板更稳）。
        p = self._tap_tpl(dev, "entry", "entry", 0.80, "大骚动入口", 5, 0.8)
        if not p:
            return False
        dev.sleep(1.5)
        for _ in range(3):
            img = dev.cap()
            if img is not None and V.find_tpl(img, TPL["close"], BOX["close"], 0.85) >= 0.85:
                return True
            dev.sleep(0.6)
        return False

    def _close_popup(self, dev):
        self._tap_tpl(dev, "close", "close", 0.85, "关闭大骚动弹窗", 3, 0.5)
        dev.sleep(0.7)

    @staticmethod
    def _position_arrow(img):
        """蓝钮跳转后角色头顶的白青色当前位置箭头 → 节点落点（归一化坐标）。

        角色立绘会把紫怪头/底座星徽全挡住（实机模板仅 0.37/0.35），
        箭头是此时唯一稳定的定位标志。按颜色 + 行宽形状过滤：
        顶部宽、底部收尖，排除角色身上的青色装饰。
        """
        try:
            h, w = img.shape[:2]
            b = img[:, :, 0].astype(np.int32)
            g = img[:, :, 1].astype(np.int32)
            r = img[:, :, 2].astype(np.int32)
            m = ((b > 195) & (g > 185) & (b - r > 25) & (g - r > 15)).astype(np.uint8)
            x0, x1 = int(0.28 * w), int(0.72 * w)
            y0, y1 = int(0.28 * h), int(0.66 * h)
            mm = np.zeros_like(m)
            mm[y0:y1, x0:x1] = m[y0:y1, x0:x1]
            n, lab, stats, _cent = cv2.connectedComponentsWithStats(mm, 8)
            best = None
            for i in range(1, n):
                area = int(stats[i, 4])
                bw, bh = int(stats[i, 2]), int(stats[i, 3])
                if area < 350 or bw < 25 or bh < 20 or bw > 0.10 * w or bh > 0.12 * h:
                    continue
                sx, sy = int(stats[i, 0]), int(stats[i, 1])
                sub = (lab[sy:sy + bh, sx:sx + bw] == i)
                rows = sub.sum(axis=1)
                mx = int(rows.max()) if rows.size else 0
                if mx <= 0:
                    continue
                if rows[0] < 0.35 * mx or rows[-1] > 0.35 * mx or rows[-1] > 10:
                    continue
                cx = (sx + bw / 2.0) / w
                cy = (sy + bh) / h + 0.035
                if best is None or area > best[0]:
                    best = (area, cx, cy)
            if best is None:
                return None
            return {"cx": round(best[1], 4), "cy": round(best[2], 4), "src": "当前位置箭头"}
        except Exception:
            return None

    @staticmethod
    def _center_stage_label(img):
        """跳转后角色站上的节点下方关卡编号（如 4-13）→ 节点落点。

        取离画面中心最近的一个 `N-N` 编号，落点向上偏移 0.055 到节点/角色身上。
        箭头会闪烁，此路作为无箭头帧的稳定兜底。
        """
        try:
            items = ocr.read_text(img, [0.32, 0.30, 0.68, 0.72])
        except Exception:
            items = []
        best = None
        for it in items:
            t = re.sub(r"\s+", "", str(it.get("text") or ""))
            m = re.search(r"(\d{1,2})\s*[-—~]\s*(\d{1,2})", t)
            if not m:
                continue
            cx, cy = float(it.get("cx") or 0), float(it.get("cy") or 0)
            if not (0.30 <= cx <= 0.70 and 0.30 <= cy <= 0.75):
                continue
            d = abs(cx - 0.5) + abs(cy - 0.55)
            if best is None or d < best[0]:
                best = (d, cx, cy, m.group(0))
        if best is None:
            return None
        return {"cx": round(best[1], 4), "cy": round(best[2] - 0.055, 4),
                "src": "中心关卡编号 %s" % best[3]}

    def _open_stage_panel(self, dev):
        log = dev.log
        cands = []
        p = b = None
        img = None
        for _ in range(5):
            img = dev.cap()
            if img is not None:
                p = V.find_tpl_pos(img, TPL["monster"], BOX["monster"], 0.78)
                b = None
                if p["score"] < 0.78:
                    b = V.find_tpl_pos(img, TPL["badge"], BOX["badge"], 0.90)
                if p["score"] >= 0.78 or (b and b["score"] >= 0.90):
                    break
            dev.sleep(0.7)
        if p and p["score"] >= 0.78:
            cands.append({"x": p["cx"], "y": p["cy"], "src": "紫色怪物 %.2f" % p["score"]})
        if b and b["score"] >= 0.90:
            cands.append({"x": b["cx"], "y": b["cy"], "src": "底座星徽 %.2f" % b["score"]})
        # ★ 2026-12-27 v1.5.69：角色站上关卡时紫怪/星徽被立绘挡住（实测仅 0.37/0.35），
        #   模板全灭 → 用可识别锚点「当前位置箭头」+「中心关卡编号 OCR」定位，
        #   不再使用固定盲点坐标（蓝钮未跳转时不会凭空点地图中央）。
        if not cands and img is not None:
            for c in (self._position_arrow(img), self._center_stage_label(img)):
                if c:
                    cands.append({"x": c["cx"], "y": c["cy"], "src": c["src"]})

        for c in cands:
            dev.tap(c["x"], c["y"], "图色:" + c["src"])
            dev.sleep(1.3)
            im2 = dev.cap()
            if im2 is None:
                continue
            tag = V.find_tpl(im2, TPL["panel"], BOX["panel"], 0.70)
            ready = V.find_tpl(im2, TPL["ready"], BOX["ready"], 0.85)
            riot = tag >= 0.70
            if not riot:
                try:
                    for it in ocr.read_text(im2):
                        if "怪物大骚动" in it["text"] or "剩余次数" in it["text"]:
                            riot = True
                            break
                except Exception:
                    pass
            if riot:
                log("关卡详情已打开（%s，大骚动标签 %.2f）" % (c["src"], tag))
                return True
            if ready >= 0.85:
                log("点到别的关卡了（%s），返回后重试" % c["src"])
                dev.back()
                dev.sleep(1.2)
        return False

    def _engage(self, dev, remaining):
        log = dev.log
        if not self._open_stage_panel(dev):
            log("地图上没找到大骚动关卡，可能没跳过去")
            return False
        dev.sleep(1.0)

        # ★ 2026-12-08：实测 720p 实例上「准备战斗」模板最高 0.837（1080p 模板按
        #   min(w,h)/1080 缩放后略掉分），原来 0.85 阈值直接判不到 → 落到 0.78。
        #   搜索区只在右下角这一块，误点风险可忽略。
        if not self._tap_tpl(dev, "ready", "ready", 0.78, "准备战斗", 8, 0.7):
            dev.save_fail_shot("riot_ready_missing")
            log("没看到「准备战斗」，跳过这个关卡")
            return False
        dev.sleep(2.0)

        # ★ 2026-12-16：大骚动重试偶尔点进普通关卡的「挑战」编队页（右上「选择挑战
        #   等级」/「尝试挑战等级」），那里没有金色快转 → 旧逻辑干等 36 秒再存大图。
        #   认出来立刻退出重试，不白等、不刷失败截图。
        cimg = dev.cap()
        if cimg is not None:
            ctxt = ""
            try:
                for it in ocr.read_text(cimg, [0.20, 0.0, 1.0, 0.48], scale=0.8):
                    ctxt += it["text"]
            except Exception:
                pass
            if any(w in ctxt for w in ("选择挑战等级", "尝试挑战等级", "挑战模式最高成功等级")):
                log("误进挑战模式编队页（无金色快转）→ 退出，本轮跳过")
                self._tap_tpl(dev, "exit", "exit", 0.85, "退出编队", 3, 0.8)
                return False

        # 编队界面底部金色快转（首次进编队加载可能 20 秒+，最多等约 36 秒）
        if not self._tap_tpl(dev, "gold", "gold", 0.85, "金色快转", 45, 0.8):
            log("没看到金色快转，退出编队")
            self._tap_tpl(dev, "exit", "exit", 0.85, "退出编队", 3, 0.8)
            return False
        dev.sleep(1.2)

        target = min(remaining, 2) if remaining >= 1 else 1
        img = dev.cap()
        cur = self._dialog_count(img) if img is not None else -1
        if cur < 0:
            cur = 1
        log("快转次数：当前 %d，目标 %d" % (cur, target))
        if cur < target:
            for _ in range(target - cur):
                if not self._tap_tpl(dev, "plus", "plus", 0.90, "加号", 3, 0.3):
                    break
                dev.sleep(0.25)
        elif cur > target:
            for _ in range(cur - target):
                # ★ 减号落点优先用 riot_minus.png 模板；模板缺失时按「加号模板 + OCR 数字」
                #   几何镜像推导（两个锚点都是识别结果，不是盲猜坐标）。
                mi = dev.cap()
                mp = None
                if mi is not None:
                    mp = self._minus_point(mi)
                if mp is not None:
                    dev.tap(mp["cx"], mp["cy"], mp["src"])
                else:
                    log("没认出快转次数「−」按钮 → 不再减少（保持当前 %d 次）" % cur)
                    break
                dev.sleep(0.22)

        # 绿色「快转」—— 唯一消耗点
        if not self._tap_tpl(dev, "go", "go", 0.90, "快转确认", 15, 0.6):
            log("快转确认没出来，退出编队")
            self._tap_tpl(dev, "exit", "exit", 0.85, "退出编队", 3, 0.8)
            return False
        dev.sleep(2.0)

        got = False
        for _ in range(45):
            im = dev.cap()
            if im is not None:
                d = V.find_tpl_pos(im, TPL["done"], BOX["done"], 0.85)
                if d["score"] >= 0.85:
                    dev.tap(d["cx"], d["cy"], "模板:大骚动点击完成")
                    got = True
                    log("快转完成 → 点击完成")
                    break
            dev.sleep(0.8)
        if not got:
            log("没等到「点击完成」，可能还在结算")
        dev.sleep(1.2)

        if not self._tap_tpl(dev, "exit", "exit", 0.85, "退出编队", 6, 0.8):
            log("没找到退出按钮")
        dev.sleep(1.5)
        # ★ 2026-12-27：实测两个实例打完一场后立刻重开大骚动弹窗点蓝钮，
        #   第一次跳转必失效（仍停在旧区域地图）。先回主界面刷新状态再进下一次。
        nav.back_to_main(dev)
        log("大骚动：战后回主界面刷新状态")
        return True

    def _at_riot_screen(self, dev, tries=1):
        for i in range(tries):
            img = dev.cap()
            if img is not None:
                s = V.find_tpl(img, TPL["entry"], BOX["entry"], 0.88)
                if s >= 0.88:
                    return True
            if i + 1 < tries:
                dev.sleep(0.8)
        return False

    def run(self, dev):
        log = dev.log
        if not FEAT.on("chaos", "fight"):
            log("怪物大骚动：关卡清理未勾选 → 跳过")
            return True
        ready = self._at_riot_screen(dev, 3)
        if not ready:
            if nav.back_to_main(dev):
                ready = True
            else:
                dev.back()
                dev.sleep(1.5)
                ex = dev.cap()
                if ex is not None:
                    nav.dismiss_exit_dialog(dev, ex)
                ready = self._at_riot_screen(dev, 4)
        if not ready:
            dev.save_fail_shot("riot_entry_missing")
            log("大骚动：回不到主界面，也看不到大骚动入口，跳过")
            return False
        dev.sleep(0.8)

        done = fails = 0
        all_done = False
        for rnd in range(8):
            opened = self._open_popup(dev)
            if not opened:
                log("大骚动：第一次没打开弹窗，先回主界面再试")
                nav.back_to_main(dev)
                opened = self._at_riot_screen(dev, 3) and self._open_popup(dev)
            if not opened:
                log("大骚动：打不开弹窗，结束")
                break
            img = dev.cap()
            if img is None:
                log("大骚动：截不到画面")
                break
            bands = self._blue_bands(img)
            if not bands:
                log("大骚动：弹窗里没有蓝色跳转关卡了，能打的都打完了")
                all_done = True
                break
            row = bands[0]
            rem = self._row_remaining(img, row["cy"])
            log("大骚动：打弹窗第 %d 个蓝钮（剩余 %s 次）"
                % (rnd + 1, rem if rem >= 0 else "?"))
            dev.tap(row["cx"], row["cy"], "图色:蓝色跳转按钮")
            dev.sleep(1.8)
            if self._engage(dev, rem):
                done += 1
                fails = 0
                continue
            # ★ 2026-12-27：蓝钮跳转偶发没生效（画面仍停在区域地图）→
            #   重开弹窗再点一次当前蓝钮，实测第二次即跳过去；不再白扫/存失败图。
            log("大骚动：蓝钮跳转未生效 → 重开弹窗再跳一次")
            retry_ok = False
            if self._open_popup(dev):
                rimg = dev.cap()
                rb = self._blue_bands(rimg) if rimg is not None else []
                if rb:
                    dev.tap(rb[0]["cx"], rb[0]["cy"], "图色:蓝色跳转按钮(重试)")
                    dev.sleep(1.8)
                    retry_ok = self._engage(dev, rem)
            if retry_ok:
                done += 1
                fails = 0
            else:
                fails += 1
                log("大骚动：这个关卡没走通")
                if fails >= 3:
                    break

        if done:
            log("大骚动：本轮打完 %d 个关卡" % done)
        img2 = dev.cap()
        still = img2 is not None and V.find_tpl(img2, TPL["close"], BOX["close"], 0.85) >= 0.85
        if still:
            self._close_popup(dev)
        nav.back_to_main(dev)
        return done > 0 or all_done
