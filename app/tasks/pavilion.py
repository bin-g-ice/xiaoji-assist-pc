# -*- coding: utf-8 -*-
"""相约之亭（移植 APK 功能/相约之亭.js）：一天一次，选目标饼干 → 呼叫
→ 连续呼唤 → 孵化动画（只等不干预）。唯一消耗点：绿色「呼唤」5 结晶。"""
import re

from .base import Task
from ..core import features as FEAT, gamecfg, nav, ocr, settings, vision as V

COUNT_RE = re.compile(r"([\d,]+)\s*[/／|｜]\s*([\d,]+)")

CARD_TPLS = [
    {"word": "棉花糖", "tpl": "pv_card_marshmallow.png", "name": "棉花糖兔饼干"},
    {"word": "鲜奶油", "tpl": "pv_card_cream.png", "name": "鲜奶油貂饼干"},
    {"word": "雪怪", "tpl": "pv_card_ice.png", "name": "冰锥雪怪饼干"},
    {"word": "花小龙", "tpl": "pv_card_flower.png", "name": "花小龙饼干"},
]


def _name_hit(text, target):
    if target in text:
        return True
    for i in range(len(target) - 1):
        bg = target[i:i + 2]
        if bg != "饼干" and bg in text:
            return True
    return False


def _remaining(items):
    loose = None
    for it in items or []:
        t = re.sub(r"\s", "", it["text"]).replace("／", "/").replace("｜", "/")
        if any(w in t for w in ("可呼", "呼唤", "呼攻", "呼唉", "次数", "次教", "今日")):
            dg = "".join(re.findall(r"\d+", t))
            if len(dg) >= 3 and dg.endswith("24"):
                n24 = int(dg[:-2]) if dg[:-2] else -1
                if 0 <= n24 <= 24:
                    return n24
            if len(dg) >= 2 and dg.endswith("2"):
                n2 = int(dg[:-1]) if dg[:-1] else -1
                if 0 <= n2 <= 24:
                    return n2
        m = COUNT_RE.search(t)
        if not m:
            continue
        try:
            den = int(m.group(2).replace(",", ""))
            num = int(m.group(1).replace(",", ""))
        except ValueError:
            continue
        if ("今日" in t or "可呼" in t or "呼唤" in t or "呼攻" in t or
                den == 24 or 20 <= den <= 30):
            return num
        if (loose is None and 0.68 < it["cy"] < 0.92 and
                0 <= num <= 30 and 2 <= den <= 30):
            loose = num
    return loose


def _crystals(items):
    best = None
    for it in items or []:
        t = re.sub(r"[.,]", "", it["text"]).strip()
        if not re.match(r"^\d{2,}$", t):
            continue
        if it["cy"] >= 0.15:
            continue
        n = int(t)
        if best is None or n > best:
            best = n
    return best


def _hatch_left(items):
    for it in items or []:
        t = re.sub(r"\s", "", it["text"]).replace("／", "/").replace("｜", "/")
        m = re.search(r"剩余次数[:：]?(\d+)\s*/\s*(\d+)", t)
        if m:
            return int(m.group(1))
    for it in items or []:
        if it["cy"] < 0.70:
            continue
        t2 = re.sub(r"\s", "", it["text"]).replace("／", "/").replace("｜", "/")
        m2 = re.match(r"^(\d+)\s*/\s*(\d+)$", t2)
        if m2:
            return int(m2.group(1))
    return None


class PavilionTask(Task):
    key = "pavilion"
    label = "相约之亭"
    daily = True

    def __init__(self):
        cfg = gamecfg.screen("pavilion")
        self.T = cfg
        self.B = cfg.get("buttons", {})
        self.TPL = cfg.get("tpl", {})
        self.BOXES = cfg.get("tpl_boxes", {})
        self.THR = cfg.get("tpl_thr", 0.80)
        self.target = (settings.get("pavilion_target", "") or
                       (cfg.get("cookies") or ["棉花糖兔饼干"])[0])
        self.cost = cfg.get("call_cost", 5)

    def _hit(self, img, name, box, thr=None):
        return V.find_tpl(img, name, box, thr or self.THR) >= (thr or self.THR)

    def _is_egg_prompt(self, img):
        boxes = self.BOXES
        try:
            if self._hit(img, self.TPL.get("prompt", "pv_prompt.png"),
                         boxes.get("prompt", [0.35, 0.14, 0.65, 0.235])):
                return True
            if V.find_tpl(img, "pv_egg_prompt.png", [0.40, 0.16, 0.62, 0.40], 0.78) >= 0.78:
                return True
        except Exception:
            pass
        try:
            for it in ocr.read_text(img, [0.10, 0.05, 0.90, 0.88]):
                if "拖" in it["text"] or "唤醒" in it["text"]:
                    return True
        except Exception:
            pass
        return False

    def _try_travel_page(self, dev):
        if not FEAT.on("pavilion", "travel"):
            return False
        log = dev.log
        img = dev.cap()
        if img is None:
            return False
        hit = None
        t = V.find_tpl_pos(img, "pv_travel_btn.png", [0.70, 0.72, 1.0, 0.99], 0.82)
        if t["score"] >= 0.82:
            hit = {"cx": t["cx"], "cy": t["cy"], "src": "模板"}
        if not hit:
            try:
                for it in ocr.read_text(img, [0.58, 0.72, 1.0, 0.99]):
                    if "邀约旅行" in it["text"]:
                        hit = {"cx": it["cx"], "cy": it["cy"], "src": "OCR"}
                        break
            except Exception:
                pass
        if not hit:
            return False
        log("当前是「邀约旅行」页（%s）→ 点按钮获得饼干" % hit["src"])
        dev.tap(hit["cx"], hit["cy"], "模板:邀约旅行" if hit["src"] == "模板" else "OCR:邀约旅行")
        dev.sleep(2.0)
        for _ in range(8):
            im = dev.cap()
            if im is None:
                break
            acted = nav.tap_continue(dev, im)
            dev.sleep(1.2 if acted else 1.0)
        log("从邀约旅行页获得饼干 → 今日完成")
        return True

    def _rewind_cards(self, dev):
        for _ in range(3):
            dev.swipe(0.25, 0.50, 0.80, 0.50, 400)
            dev.sleep(0.6)

    def _find_card_x(self, dev):
        log = dev.log
        pages = self.T.get("max_pages", 3)
        tpl_info = None
        for c in CARD_TPLS:
            if c["word"] in self.target:
                tpl_info = c
                break
        if self._try_travel_page(dev):
            return None
        self._rewind_cards(dev)
        for p in range(pages):
            img = dev.cap()
            if img is None:
                return None
            try:
                for it in ocr.read_text(img, [0, 0.58, 1.0, 0.82]):
                    if it["cy"] < 0.60 or it["cy"] > 0.79:
                        continue
                    if _name_hit(it["text"], self.target):
                        log("第%d页找到「%s」@ x=%.3f（OCR: %s）"
                            % (p + 1, self.target, it["cx"], it["text"]))
                        return it["cx"]
            except Exception:
                pass
            if tpl_info:
                pos = V.find_tpl_pos(img, tpl_info["tpl"], [0.02, 0.15, 0.98, 0.63], 0.78)
                if pos["score"] >= 0.78:
                    log("第%d页模板命中「%s」(%.2f) @ x=%.3f"
                        % (p + 1, tpl_info["name"], pos["score"], pos["cx"]))
                    return pos["cx"]
            if p + 1 < pages:
                log("这一页没看到「%s」，翻下一页" % self.target)
                dev.swipe(0.75, 0.50, 0.25, 0.50, 500)
                dev.sleep(1.4)
        log("翻了 %d 页没找到「%s」" % (pages, self.target))
        return None

    def _enter(self, dev):
        log = dev.log
        if not nav.back_to_main(dev):
            return False
        eimg = dev.cap()
        ep = nav.tap_kingdom_event(dev, eimg) if eimg is not None else None
        if eimg is not None and not ep:
            dev.save_fail_shot("pavilion_kingdom_entry", eimg)
        if not ep:
            log("没认出「王国活动」入口，跳过")
            nav.back_to_main(dev)
            return False
        dev.sleep(2.2)
        pt = gamecfg.screen("kingdom_activity").get("buttons", {}).get("pavilion")
        nav.tap_activity_entry(dev, ["相约之亭"], pt)
        dev.sleep(2.6)
        img = dev.cap()
        box = [0.005, 0.010, 0.150, 0.095]
        for a in self.T.get("anchors", []):
            if a.get("name") == "pv_title":
                box = a.get("box", box)
                break
        ok = img is not None and V.find_tpl(img, self.TPL.get("title", "pv_title.png"), box, 0.85) >= 0.85
        if not ok:
            log("没进到相约之亭，跳过")
            dev.save_fail_shot("pavilion_entry")
            nav.back_to_main(dev)
            return False
        return True

    def run(self, dev):
        log = dev.log
        allow_call = FEAT.on("pavilion", "call")
        allow_travel = FEAT.on("pavilion", "travel")
        if not (allow_call or allow_travel):
            log("相约之亭：所有子功能均未勾选 → 跳过")
            return True
        b = self.B
        boxes = self.BOXES
        if not self._enter(dev):
            return False

        try:
            log("目标饼干：%s（每次启动只跑一次，不做定时/CD）" % self.target)
            if self._try_travel_page(dev):
                return True
            x = self._find_card_x(dev)
            if x is None or not allow_call:
                return True

            # 点「去见」→ 轮询等呼唤界面
            in_call = False
            for try_n in range(2):
                dev.tap(x, self.T.get("go_y", 0.77), "图色:去见")
                for _ in range(5):
                    dev.sleep(0.8)
                    wimg = dev.cap()
                    if wimg is None:
                        continue
                    in_call = self._hit(wimg, self.TPL.get("call", "pv_call.png"),
                                        boxes.get("call", [0.57, 0.80, 0.79, 0.975]))
                    if in_call:
                        break
                if in_call:
                    break
                log("点「去见」后没进呼唤界面，重新找卡片再试 (%d/2)" % (try_n + 1))
                x = self._find_card_x(dev)
                if x is None:
                    return True
            if not in_call:
                log("「去见」没打开呼唤界面，跳过")
                dev.save_fail_shot("pavilion_call")
                return True

            img = dev.cap()
            items = []
            if img is not None:
                try:
                    items = ocr.read_text(img)
                except Exception:
                    items = []
            remain = _remaining(items)
            crystal = _crystals(items)
            if remain is None and img is not None:
                try:
                    remain = _remaining(ocr.read_text(img, [0.38, 0.84, 0.98, 1.0], scale=2))
                except Exception:
                    pass
            if crystal is None and img is not None:
                try:
                    crystal = _crystals(ocr.read_text(img, [0.66, 0.0, 1.0, 0.14], scale=2))
                except Exception:
                    pass
            if remain is None or crystal is None:
                dbg = []
                for it in items:
                    if it["text"]:
                        dbg.append("%s@%.2f,%.2f" % (it["text"], it["cx"], it["cy"]))
                    if len(dbg) >= 15:
                        break
                log("呼唤界面 OCR(%d 条)：%s" % (len(items), " | ".join(dbg) if dbg else "无文字"))
            checked = img is not None and self._hit(
                img, self.TPL.get("check", "pv_check.png"),
                boxes.get("check", [0.84, 0.695, 0.905, 0.765]))

            if remain is None or crystal is None:
                log("次数/结晶读不出来 → 界面已确认是呼唤页，继续点一次唤醒")
            if remain is not None and remain <= 0:
                log("今日可呼唤次数 %d/24 已用完，跳过" % remain)
                return True
            if crystal is not None and crystal < self.cost:
                log("结晶 %d < %d，跳过" % (crystal, self.cost))
                return True
            if remain is not None:
                log("今日剩余 %d 次 / 结晶 %s，开始" % (remain, crystal))
            else:
                log("今日剩余次数/结晶未知，直接点「呼唤」")

            if not checked:
                log("「连续呼唤」没勾，点一下勾上")
                cont_pt = b.get("continuous", [0.87, 0.729])
                dev.tap(cont_pt[0], cont_pt[1], "图色:连续呼唤勾选框")
                dev.sleep(1.0)
            else:
                log("「连续呼唤」已勾选")

            # 唯一消耗点
            call_pt = None
            cimg = dev.cap()
            if cimg is not None:
                call_pt = V.find_tpl_pos(cimg, self.TPL.get("call", "pv_call.png"),
                                         boxes.get("call", [0.57, 0.80, 0.79, 0.975]), self.THR)
            has_pt = bool(call_pt and call_pt["score"] >= self.THR)
            cpx = call_pt["cx"] if has_pt else b.get("call", [0.677, 0.886])[0]
            cpy = call_pt["cy"] if has_pt else b.get("call", [0.677, 0.886])[1]
            log("点「呼唤」@(%.3f,%.3f)%s"
                % (cpx, cpy, ("（模板 %.2f）" % call_pt["score"]) if has_pt else "（配置坐标）"))
            dev.tap(cpx, cpy, "模板:呼唤" if has_pt else "图色:呼唤")
            log("已点「呼唤」，今日标记完成（明天才会再来）")

            # 孵化阶段：只等动画，蛋界面出现才点一次中间
            rounds = self.T.get("hatch_rounds", 12)
            idle = taps = 0
            armed = True
            for r in range(rounds):
                dev.sleep(1.4)
                img = dev.cap()
                if img is None:
                    break
                travel = V.find_tpl_pos(img, "pv_travel_btn.png", [0.70, 0.72, 1.0, 0.99], 0.82)
                if allow_travel and travel["score"] >= 0.82:
                    log("好奇点数已满 → 点「邀约旅行」获得饼干（模板 %.2f）" % travel["score"])
                    dev.tap(travel["cx"], travel["cy"], "模板:邀约旅行")
                    dev.sleep(2.0)
                    for _ in range(8):
                        tvi = dev.cap()
                        if tvi is None:
                            break
                        acted = nav.tap_continue(dev, tvi)
                        dev.sleep(1.2 if acted else 1.0)
                    log("获得饼干流程结束 → 退出")
                    break
                prompt = self._is_egg_prompt(img)
                try:
                    its2 = ocr.read_text(img)
                except Exception:
                    its2 = []
                left = _hatch_left(its2)
                if prompt:
                    idle = 0
                    if armed:
                        egg = b.get("egg_center", [0.5, 0.5])
                        dev.tap(egg[0], egg[1], "图色:蛋界面唤醒")
                        taps += 1
                        armed = False
                        log("蛋界面出现 → 点一下中间唤醒（第 %d 次），之后等动画" % taps)
                    continue
                armed = True
                on_call = self._hit(img, self.TPL.get("call", "pv_call.png"),
                                    boxes.get("call", [0.57, 0.80, 0.79, 0.975]))
                idle += 1
                if left is not None and left <= 0:
                    log("剩余次数已用完（%d）→ 连续孵化结束" % left)
                    break
                if on_call and idle >= 2:
                    log("连续孵化结束，回到唤醒界面（共唤醒 %d 次）" % taps)
                    break
                if not on_call and idle == 1:
                    log("等孵化动画…")
                if r == rounds - 1:
                    log("轮询超时，孵化可能还在跑，直接退出不干预")
            if taps == 0:
                log("整个孵化阶段没看到蛋界面（可能已自动孵化）")
            log("本轮结束（不循环、不定时）")
        finally:
            img = dev.cap()
            if img is not None:
                if self._is_egg_prompt(img):
                    egg = b.get("egg_center", [0.5, 0.5])
                    dev.tap(egg[0], egg[1], "图色:收尾唤醒蛋")
                    dev.sleep(1.6)
                else:
                    if not nav.tap_close_x(dev, img):
                        dev.back()
                        dev.sleep(1.0)
            dev.sleep(1.2)
            nav.back_to_main(dev)
        return True
