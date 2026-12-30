# -*- coding: utf-8 -*-
"""通用导航 —— 对齐 APK 版 lib/导航.js 的核心流程：
in_main / tap_continue / settle_done / back_to_main / 剧情页 / 关闭弹窗。
"""
import re
import time

from . import ocr, vision as V
from .adb import GAME_PKG

EXIT_DLG_BOX = [0.38, 0.44, 0.62, 0.62]
X_BOX = [0.855, 0.008, 1.0, 0.140]
# 居中弹窗自己的 X 在弹窗右上角（如「宠爱黑糖特殊配料自选宝箱」@0.763,0.094），
# 和页面右上角 X 不是一个：2026-12-21 三个任务同时卡在这个弹窗上，
# 旧逻辑只点页面 X，弹窗一直不关，回不到主界面。
MODAL_X_BOX = [0.62, 0.02, 0.84, 0.17]
PLAZA_BOX = [0.0, 0.0, 0.22, 0.12]
TAP_BAND = [0.10, 0.45, 0.90, 1.00]
TAP_TPLS = ["tap_continue.png", "tap_done.png"]
TAP_WORDS = ["点击完成", "点击继续", "点击画面继续", "点击以继续", "点击画面",
             "点击屏幕继续", "点击空白处继续",
             "领取奖励", "一键领取", "领取"]
# 结算展示页特征词：这些词只出现在战斗结束的展示画面里，整页无按钮，点任意处推进
RESULT_WORDS = ["目前排名", "本次排名"]                 # 底部中间，落点最安全
RESULT_WORDS_ALT = ["我的队伍", "攻击MVP", "防守MVP"]    # 角落，兜底
CLAIM_WORDS = ["一次领回", "一次领取", "全部领取", "领取全部",
               "领取奖励", "一键领取"]
CLAIM_EXACT = {"一次领回", "一次领取", "全部领取", "领取全部",
               "领取奖励", "一键领取", "领取"}
# ★ 2026-12-22：王国通行证领奖时弹出「所获得的自选宝箱已移动至仓库，请在仓库里确认」，
#   居中弹窗没有 X，只有绿色「确认」按钮。旧逻辑反复点页面右上 X → 卡死 2 分钟+。
CONFIRM_MODAL_WORDS = ("已移动至仓库", "请在仓库里确认", "仓库里确认",
                       "自选宝箱已移动", "已移至仓库",
                       # 2026-12-24 糖果擂台赛排名变动弹窗（居中无 X，只有绿色「确认」）
                       "排名变动", "排名变化",
                       # 2026-12-24 游戏异常提示弹窗「似乎发生了意想不到的问题…」→ 点确认
                       "意想不到的问题", "意想不到", "请再试试看", "问题依旧",
                       "重启游戏再试", "请重启游戏")
CONFIRM_MODAL_BOX = [0.28, 0.52, 0.72, 0.84]
CONFIRM_OK_WORDS = {"确认", "确定", "知道了", "好", "确认!"}


# ★ 2026-12-27：已知无害弹窗/子界面，用返回键清场即可，不记「认不出/剧情界面」
BENIGN_NOTICE_WORDS = ("注意", "优先使用一般交货券", "今日不再显示", "各种活动进行中")
BENIGN_SCREEN_WORDS = (
    "开采矿脉", "矿脉卡清单", "停止开采", "解除洋菜冻", "矿山战斗",
    "王国生产总览", "王国生产助手", "王国饼干活动", "生产预设功能", "一次填满",
    "共鸣星星塔", "雪原药草师塔", "雷电偃月刀塔", "月遮塔", "铁匠塔",
    "距离下个愿望", "许愿树", "裂缝守护者", "守护之战", "前往王国",
)


def benign_back_label(img):
    """返回键清场时若是已知弹窗/子界面，给中性标签，避免污染问题收集。"""
    if img is None:
        return ""
    if ocr_find(img, BENIGN_NOTICE_WORDS):
        return "已知提示弹窗"
    if ocr_find(img, BENIGN_SCREEN_WORDS):
        return "已知子界面"
    return ""


def ocr_find(img, words, box=None):
    """OCR 找一组关键词；返回 {x, y, text} 或 None（过滤长句/「未领取」）。

    box: 可选归一化 [x0,y0,x1,y1]，只在区域内识别（提速并避免别处同名文字误命中）。
    """
    try:
        for it in ocr.read_text(img, box) if box else ocr.read_text(img):
            t = it["text"]
            if "已领取" in t or "领取记录" in t:
                continue
            if len(t) > 12:
                continue
            if "未领取" in t:
                continue
            for w in words:
                if w in CLAIM_EXACT:
                    hit = (t == w or t == w + "！" or t == w + "!")
                elif w.startswith("点击"):
                    hit = (t == w or t == w + "！" or t == w + "!" or t == w + "。")
                else:
                    hit = w in t
                if hit:
                    return {"x": it["cx"], "y": it["cy"], "text": t}
    except Exception:
        pass
    return None


_cont = {"key": "", "n": 0, "until": 0.0}


def tap_continue(dev, img=None, fast=False):
    """通用结算层：奖励列表 → 领奖按钮 → 点击继续/完成。返回是否动作。"""
    img = img if img is not None else dev.cap()
    if img is None:
        return False
    # ★ 2026-12-22：无 X 的居中「确认」提示优先点掉（如通行证自选宝箱移至仓库）
    hit, cbtn = _confirm_modal_scan(img)
    if hit and cbtn:
        key = "confirmmodal:" + hit[:12]
        if not _stick(key, "cont"):
            dev.log("确认提示「%s」→ 点「%s」@(%.3f,%.3f)"
                    % (hit, cbtn["text"], cbtn["cx"], cbtn["cy"]))
            dev.tap(cbtn["cx"], cbtn["cy"], "OCR:" + cbtn["text"])
            dev.sleep(1.0)
        return True
    rl = V.find_tpl(img, "reward_list.png", [0.10, 0.18, 0.45, 0.36], 0.80)
    if rl >= 0.80:
        # ★ 2026-12-05 用户要求：不允许盲点。奖励列表页也要先认出「点击继续/完成」
        #   的模板或文字，命中才点；认不出就保持界面等下一轮，不再点上下空白。
        for name in TAP_TPLS:
            fp = V.find_tpl_pos(img, name, [0.0, 0.0, 1.0, 1.0], 0.80)
            if fp["score"] >= 0.80:
                dev.log("识别到「奖励列表」(%.2f) → 点「%s」模板(%.2f)"
                        % (rl, name, fp["score"]))
                dev.tap(fp["cx"], fp["cy"], "模板:" + name)
                dev.sleep(1.2)
                return True
        w = ocr_find(img, TAP_WORDS)
        if w and w["x"] > 0.02 and w["y"] > 0.02:
            dev.log("识别到「奖励列表」(%.2f) → 点「%s」" % (rl, w["text"]))
            dev.tap(w["x"], w["y"], "OCR:" + w["text"])
            dev.sleep(1.2)
            return True
        dev.log("识别到「奖励列表」(%.2f)，但没认出「点击继续/完成」→ 不盲点" % rl)
        dev.sleep(1.0)
        return True

    if fast:
        for name in TAP_TPLS:
            fp = V.find_tpl_pos(img, name, TAP_BAND, 0.80)
            if fp["score"] >= 0.80:
                dev.log("结算层「点击继续/完成」模板命中(%.2f) → 快速点掉" % fp["score"])
                dev.tap(fp["cx"], fp["cy"], "模板:" + name)
                dev.sleep(0.8)
                return True

    cw = ocr_find(img, CLAIM_WORDS)
    if cw and cw["x"] > 0.02 and cw["y"] > 0.02:
        green_btn = cw["text"] in ("一次领回", "一次领取", "全部领取", "领取全部")
        cg = V.greenness(img, cw["x"], cw["y"], 0.030, 0.022) if green_btn else 999
        if cg < 20:
            dev.log("「%s」按钮已灰（绿度 %d）→ 不再点它，继续找「点击画面继续」"
                    % (cw["text"], round(cg)))
        else:
            key = "%s@%.2f,%.2f" % (cw["text"], cw["x"], cw["y"])
            if not _stick(key, "cont"):
                dev.log("OCR 识别到领奖按钮「%s」→ 先点领取（绿度 %d）" % (cw["text"], round(cg)))
                dev.tap(cw["x"], cw["y"], "OCR:" + cw["text"])
                dev.sleep(1.4)
                return True

    for name in TAP_TPLS:
        p = V.find_tpl_pos(img, name, TAP_BAND, 0.80)
        if p["score"] >= 0.80:
            dev.log("识别到「点击继续/完成」(%.2f) → 点命中位置" % p["score"])
            dev.tap(p["cx"], p["cy"], "模板:" + name)
            dev.sleep(1.2)
            return True

    w = ocr_find(img, TAP_WORDS)
    if w:
        key = "%s@%.2f,%.2f" % (w["text"], w["x"], w["y"])
        if not _stick(key, "cont"):
            if w["x"] > 0.02 and w["y"] > 0.02:
                dev.log("OCR 识别到「%s」→ 点文字位置" % w["text"])
                dev.tap(w["x"], w["y"], "OCR:" + w["text"])
                dev.sleep(1.2)
                return True
            # ★ 2026-12-05：OCR 返回的坐标无效（0,0）时不再点固定位置
            dev.log("OCR 读到「%s」但坐标无效(%.3f,%.3f) → 不盲点"
                    % (w["text"], w["x"], w["y"]))

    # ★ 2026-12-05 用户：竞技场结算页要有模板，不要靠 OCR 认「胜利」。
    #   横幅模板只用来确认页面；真正能推进的是底部两个按钮，各自模板定位落点。
    aw = V.find_tpl(img, "arena_settle_win.png", [0.30, 0.06, 0.70, 0.30], 0.85)
    arena_rank = 0.0
    if aw >= 0.85:
        # ★ 2026-12-05：每日悬赏/推图的胜利页顶部也是「胜利」横幅，
        #   arena_settle_win 会误命中 0.90。竞技场结算页的独有特征是底部
        #   「目前排名 第N名」卡片；没有它就不是竞技场，落到「胜利横幅继续」。
        arena_rank = V.find_tpl(img, "arena_settle_rank.png", [0.20, 0.62, 0.80, 0.98], 0.78)
        if arena_rank < 0.78 and ocr_find(img, ["目前排名", "本次排名"], [0.20, 0.62, 0.80, 0.98]):
            arena_rank = 0.90
    if aw >= 0.85 and arena_rank >= 0.78:
        # 只点「离开」：留在竞技场对手列表继续打。
        # 「前往王国」会直接退出竞技场，那是票清完后的收尾动作，不在这里点。
        for tpl in ("arena_settle_leave.png",):
            ab = V.find_tpl_pos(img, tpl, [0.55, 0.80, 1.0, 1.0], 0.85)
            if ab is not None and ab.get("score", 0) >= 0.85:
                key = "arena:" + tpl
                if not _stick(key, "cont"):
                    dev.log("竞技场结算页（横幅模板 %.2f）→ 点「%s」(%.2f)"
                            % (aw, tpl, ab["score"]))
                    dev.tap(ab["cx"], ab["cy"], "模板:" + tpl)
                    dev.sleep(1.6)
                    return True
        # ★ 2026-12-05 用户：竞技场结算要先点一下才出按钮。APK 同款流程：
        #   横幅模板已确认是竞技场结算页，此时底部「离开」还没露出来，
        #   点画面正中 (0.50,0.52) 把按钮露出来；落点不在底部按钮区，
        #   不会误点「前往王国」。下一轮模板命中后再点「离开」。
        if not _stick("arena:reveal", "cont"):
            dev.log("竞技场结算页（横幅 %.2f）底部按钮未露出 → 点画面中央推进露出按钮" % aw)
            dev.tap(0.50, 0.52, "图色:竞技场结算露出按钮")
            dev.sleep(1.4)
        return True

    # ★ 2026-12-05：通用兜底只认「离开」，绝不认「前往王国」。
    #   竞技场失败页没有「胜利」横幅，会绕过上面的专用分支落到这里；
    #   底部同时有「离开 / 前往王国」，OCR 从左到右先读到「前往王国」，
    #   票没打完就退出竞技场了。回主界面由各任务自己的收尾逻辑负责。
    lv = ocr_find(img, ["离开"], [0.55, 0.84, 1.0, 0.99])
    if lv and lv["x"] > 0.02 and lv["y"] > 0.02:
        key = "leave:%s@%.2f,%.2f" % (lv["text"], lv["x"], lv["y"])
        if not _stick(key, "cont"):
            dev.log("结算页底部「%s」按钮 → 点它退出" % lv["text"])
            dev.tap(lv["x"], lv["y"], "OCR:" + lv["text"])
            dev.sleep(1.6)
            return True

    # ★ 2026-12-06：竞技场结算/失败页底部同时有「离开」+「前往王国」两个按钮。
    #   但区域地图（世界探险选关页）右下角也有「前往王国」，只是没有「离开」，
    #   所以绝不能只用「前往王国」判定 —— 否则会把区域地图的正常「前往王国」
    #   导航拦掉（回归：16416 卡区域地图，之后所有任务全失败）。
    #   必须再用「离开」按钮模板确认确实是竞技场退出页，才用模板点「离开」。
    gk = ocr_find(img, ["前往王国"], [0.55, 0.84, 1.0, 0.99])
    if gk and gk["x"] > 0.02 and gk["y"] > 0.02:
        lv2 = V.find_tpl_pos(img, "arena_settle_leave.png", [0.55, 0.80, 1.0, 1.0], 0.78)
        if lv2 is not None and lv2.get("score", 0) >= 0.78:
            if not _stick("arena:leave2", "cont"):
                dev.log("竞技场结算/失败页 → 模板定位「离开」(%.2f) → 点它" % lv2["score"])
                dev.tap(lv2["cx"], lv2["cy"], "模板:arena_settle_leave")
                dev.sleep(1.6)
            return True

    # ★ 关卡/悬赏/推图的胜利结算页：整页无按钮，横幅美术字「胜利」/「失败」。
    #   落点用横幅模板或 OCR 文字（都在顶部横幅带内），不是固定坐标。
    wp = V.find_tpl_pos(img, "raid_settle_win.png", [0.30, 0.08, 0.70, 0.32], 0.85)
    if wp is not None and wp.get("score", 0) >= 0.85:
        key = "win@%.2f,%.2f" % (wp["cx"], wp["cy"])
        if not _stick(key, "cont"):
            dev.log("胜利结算页 → 点横幅继续（模板 %.2f）" % wp["score"])
            dev.tap(wp["cx"], wp["cy"], "模板:raid_settle_win")
            dev.sleep(1.8)
            return True
    ww = ocr_find(img, ["胜利", "失败"], [0.28, 0.06, 0.72, 0.28])
    if ww and ww["x"] > 0.02 and ww["y"] > 0.02:
        key = "winocr:%s@%.2f,%.2f" % (ww["text"], ww["x"], ww["y"])
        if not _stick(key, "cont"):
            dev.log("结算展示页 → 点「%s」横幅推进（OCR）" % ww["text"])
            dev.tap(ww["x"], ww["y"], "OCR:" + ww["text"])
            dev.sleep(1.8)
            return True

    # ★ 结算展示页（竞技场/推图/大乱斗的胜利或失败画面）：整页没有按钮，
    #   只有「目前排名 / 我的队伍 / 攻击MVP / 第N名」这类文字，点任意处推进。
    #   这里靠识别到的文字定位，落点来自 OCR 结果，不是固定坐标。
    rw = ocr_find(img, RESULT_WORDS)
    if not rw:
        rw = ocr_find(img, RESULT_WORDS_ALT)
    if rw and rw["x"] > 0.02 and rw["y"] > 0.02:
        key = "result:%s@%.2f,%.2f" % (rw["text"], rw["x"], rw["y"])
        if not _stick(key, "cont"):
            dev.log("识别到结算展示页「%s」→ 点该文字推进" % rw["text"])
            dev.tap(rw["x"], rw["y"], "OCR:" + rw["text"])
            dev.sleep(1.2)
            return True
    return False


def _stick(key, tag):
    """连点熔断：同一文字位置连续 3 次视为卡住，15 秒内停手。"""
    now = time.time()
    if key == _cont["key"]:
        if now < _cont["until"]:
            return True
        _cont["n"] += 1
    else:
        _cont["key"] = key
        _cont["n"] = 0
        _cont["until"] = 0
    if _cont["n"] >= 3:
        _cont["until"] = now + 15
        _cont["n"] = 0
        return True
    return False


def reset_cont_stick():
    """清掉连点熔断状态。

    ★ 2026-12-16：许愿树连续领多个每日宝箱时，每个宝箱结算层都是同一个
      底部「点击画面继续」文字位置；前 3 个宝箱正常点掉后触发熔断 →
      第 4 个被误判「认不出点击继续」，连刷 wish_chest_settle/stuck。
      换到新的奖励结算层（每个宝箱/每轮领奖）前调用一次。
    """
    _cont["key"] = ""
    _cont["n"] = 0
    _cont["until"] = 0


def is_modal(img):
    try:
        tl = V.box_bright(img, [0.00, 0.00, 0.16, 0.16])
        br = V.box_bright(img, [0.84, 0.84, 1.00, 1.00])
        ct = V.box_bright(img, [0.32, 0.30, 0.68, 0.70])
        return tl < 95 and br < 110 and ct > 165
    except Exception:
        return False


def friend_panel_open(img):
    """好友面板：左侧白底列表 + 顶部「好友/好友管理」。主界面右下的冒险按钮仍可见，
    只看 btn_adv 会误判成主界面（2026-12-04 好友任务后一串任务卡在好友列表）。"""
    try:
        if V.box_bright(img, [0.02, 0.10, 0.30, 0.70]) < 185:
            return False
    except Exception:
        return False
    try:
        for it in ocr.read_text(img, [0.0, 0.0, 0.75, 0.18]):
            t = it["text"]
            if ("好友" in t) or ("申请列表" in t) or ("添加好友" in t):
                return True
    except Exception:
        pass
    return False


def on_season_island(img):
    """热带苏打群岛：活动主界面，顶部「…群岛」+ 右下「前往王国」。

    它长得像主界面但没有 btn_adv，旧逻辑一路「认不出当前界面→按返回」，
    还会把苏打/日常任务的收尾判成失败。识别出来后走正常的「前往王国」按钮。
    """
    if img is None:
        return False
    if V.find_tpl(img, "arena_leave_btn.png", [0.82, 0.84, 1.0, 0.97], 0.78) >= 0.78:
        return False
    try:
        top = ocr.read_text(img, [0.0, 0.02, 0.34, 0.13])
        if not any("群岛" in (it.get("text") or "") for it in top):
            return False
        br = ocr.read_text(img, [0.78, 0.80, 1.0, 0.99])
        return any(("前往王国" in (it.get("text") or "")) or
                   ("回王国" in (it.get("text") or "")) for it in br)
    except Exception:
        return False


KICKED_BOX = [0.10, 0.38, 0.90, 0.82]


def kicked_dialog(img):
    """顶号弹窗：遮罩 +「您正在其他设备上进行游戏，游戏将终止。」+「确认」。

    先做便宜的明暗预判（is_modal），只在疑似弹窗帧裁剪 OCR，避免每轮整屏 OCR。
    命中返回 {"ok": {"cx","cy"} 或 None}；不是顶号弹窗返回 None。
    """
    if img is None:
        return None
    try:
        if not is_modal(img):
            return None
    except Exception:
        return None
    hit = False
    ok = None
    try:
        for it in ocr.read_text(img, KICKED_BOX, scale=0.8):
            t = it.get("text") or ""
            if ("其他设备" in t and "游戏" in t) or "游戏将终止" in t:
                hit = True
            elif t.strip() == "确认" and 0.38 <= it["cx"] <= 0.62 \
                    and 0.62 <= it["cy"] <= 0.80:
                ok = {"cx": it["cx"], "cy": it["cy"]}
    except Exception:
        pass
    return {"ok": ok} if hit else None


def in_main(img):
    """主界面判定：退出框/活动大标题/好友面板/顶号弹窗排除；冒险按钮模板；底部标签 OCR≥2。"""
    if V.find_tpl(img, "exit_dialog.png", EXIT_DLG_BOX, 0.72) >= 0.72:
        return False
    if V.find_tpl(img, "ka_title.png", [0.42, 0.15, 0.58, 0.23], 0.85) >= 0.85:
        return False
    if friend_panel_open(img):
        return False
    # ★ 2026-12-16：顶号弹窗盖在主界面之上，冒险按钮模板/底部标签仍会命中，
    #   旧逻辑误判在主界面，任务对着弹窗空转 350 秒。
    if kicked_dialog(img) is not None:
        return False
    # 网络/服务器错误弹窗盖在主界面上时同样不能当主界面（点下面按钮全被弹窗吃掉）
    if net_dialog_open(img):
        return False
    if V.find_tpl(img, "btn_adv.png", [0.815, 0.855, 0.975, 0.975], 0.85) > 0:
        return True
    if V.find_tpl(img, "btn_adv_new.png", [0.74, 0.82, 1.0, 1.0], 0.82) >= 0.82:
        return True
    try:
        names = set()
        # 只 OCR 底部标签栏：整屏 OCR 的主界面文本多，能省约 3/4 时间
        for it in ocr.read_text(img, [0.0, 0.78, 1.0, 1.0]):
            if it["cy"] < 0.80:
                continue
            t = it["text"]
            for word in ("冒险", "王国活动", "建造", "我的饼干"):
                if word in t:
                    names.add(word)
        if len(names) >= 2:
            return True
    except Exception:
        pass
    return False


def in_main_fast(img):
    """主界面快速模板判定（不跑整屏 OCR）：True=命中冒险按钮；False=明确弹窗/活动页；None=不确定。"""
    if V.find_tpl(img, "exit_dialog.png", EXIT_DLG_BOX, 0.72) >= 0.72:
        return False
    if V.find_tpl(img, "ka_title.png", [0.42, 0.15, 0.58, 0.23], 0.85) >= 0.85:
        return False
    # 顶号弹窗：遮罩预判几乎零开销，疑似弹窗才做裁剪 OCR
    if kicked_dialog(img) is not None:
        return False
    if net_dialog_open(img):
        return False
    if V.find_tpl(img, "btn_adv.png", [0.815, 0.855, 0.975, 0.975], 0.85) > 0:
        return True
    if V.find_tpl(img, "btn_adv_new.png", [0.74, 0.82, 1.0, 1.0], 0.82) >= 0.82:
        return True
    return None


def side_menu_open(img):
    try:
        n = 0
        for it in ocr.read_text(img):
            if it["cx"] < 0.72:
                continue
            t = it["text"]
            if any(w in t for w in ("兑换码", "拍照模式", "键鼠操控说明", "光荣殿堂", "大乱斗排名")):
                n += 1
        return n >= 2
    except Exception:
        return False


def find_x(img):
    p = V.find_tpl_pos(img, "btn_close_x.png", X_BOX, 0.74)
    # 居中弹窗优先关弹窗自己的 X：实测该 X 模板分 0.93，页面 X 只有 0.85，
    # 先点页面 X 会在活动页原地打转，弹窗永远不消失。
    if is_modal(img):
        inner = V.find_tpl_pos(img, "btn_close_x.png", MODAL_X_BOX, 0.74)
        if inner.get("score", 0) >= 0.74 and inner["score"] >= p.get("score", 0) - 0.02:
            inner["src"] = "modalX"
            return inner
    if p["score"] >= 0.74:
        return p
    # 主界面「更多」菜单展开时，右上角蓝块是菜单图标不是 X：绝不点它
    try:
        if side_menu_open(img):
            return None
    except Exception:
        pass
    # 右上角蓝色圆兜底
    h, w = img.shape[:2]
    x0, x1 = int(0.945 * w), w
    y0, y1 = int(0.01 * h), int(0.105 * h)
    roi = img[y0:y1, x0:x1]
    if roi.size:
        b = roi[:, :, 0].astype(int)
        g = roi[:, :, 1].astype(int)
        r = roi[:, :, 2].astype(int)
        mask = (b > 150) & (b - r > 60) & (g > 80)
        n = int(mask.sum())
        if n >= 12:
            ys, xs = mask.nonzero()
            bw = int(xs.max() - xs.min()) + 1
            bh = int(ys.max() - ys.min()) + 1
            fill = n / float(max(1, bw * bh))
            ar = bw / float(max(1, bh))
            # ★ 关闭按钮是「紧凑实心圆」：长宽接近、填充率高、尺寸在合理区间。
            #   胜利横幅的蓝彩带 / 装饰也会落在这一角，但形状长条或填充率低，
            #   这里用形状约束挡掉，避免把彩带当 X 反复点（实测会死循环）。
            if 18 <= bw <= 90 and 18 <= bh <= 90 and 0.70 <= ar <= 1.45 and fill >= 0.45:
                return {"score": 0.70,
                        "cx": (x0 + xs.mean()) / w,
                        "cy": (y0 + ys.mean()) / h, "src": "blueX"}
    return None


def tap_close_x(dev, img, log=None):
    p = find_x(img)
    if not p:
        return False
    log = log or dev.log
    log("关闭弹窗 X (分%.2f) @(%.3f,%.3f)" % (p["score"], p["cx"], p["cy"]))
    dev.tap(p["cx"], p["cy"], "图色:关闭弹窗X")
    dev.sleep(1.0)
    return True


def dismiss_exit_dialog(dev, img, log=None):
    """「要结束游戏吗」→ 点取消（OCR 定位，固定点兜底）。"""
    if V.find_tpl(img, "exit_dialog.png", EXIT_DLG_BOX, 0.72) < 0.72:
        return False
    log = log or dev.log
    # 取消按钮在弹窗底部左侧；优先 OCR 找文字，避免不同分辨率下固定点漂移
    try:
        for it in ocr.read_text(img, [0.24, 0.60, 0.56, 0.80]):
            t = it["text"]
            if t == "取消" or t.startswith("取消"):
                log("出现「要结束游戏吗」→ 点取消 @(%.3f,%.3f)" % (it["cx"], it["cy"]))
                dev.tap(it["cx"], it["cy"], "OCR:退出游戏取消")
                dev.sleep(0.8)
                return True
    except Exception:
        pass
    # ★ 2026-12-05：取消键认不出就放大再认一次，仍认不出绝不点固定坐标
    #   （误点会落到「确认」，直接把游戏关掉）
    try:
        for it in ocr.read_text(img, [0.20, 0.56, 0.60, 0.84], scale=2):
            t = it["text"]
            if "取消" in t or "取 消" in t:
                log("出现「要结束游戏吗」→ 点取消 @(%.3f,%.3f)" % (it["cx"], it["cy"]))
                dev.tap(it["cx"], it["cy"], "OCR:退出游戏取消(放大)")
                dev.sleep(0.8)
                return True
    except Exception:
        pass
    log("出现「要结束游戏吗」，但没认出「取消」文字 → 不盲点，等下一轮重认")
    return False


def story_open(img):
    # ★ 2026-12-08：主界面底部提示条会被 OCR 读成「读取中」，但主地图四周很亮；
    # 真剧情/加载页四周是暗遮罩。没有暗遮罩就不是剧情页，别再空转「没认出点击继续」。
    if in_main_fast(img) is True:
        return False
    if V.box_bright(img, [0.0, 0.0, 0.12, 0.12]) > 75 or \
            V.box_bright(img, [0.88, 0.0, 1.0, 0.12]) > 75:
        return False
    try:
        loading = False
        for it in ocr.read_text(img):
            t = it["text"]
            if "读取中" in t and it["cx"] > 0.80 and it["cy"] > 0.75:
                loading = True
        return loading
    except Exception:
        return False


def tap_story(dev, img, log=None):
    if not story_open(img):
        return False
    log = log or dev.log
    # ★ 2026-12-05：剧情页也要先认出「点击继续/完成」才点，不再盲点屏幕中心
    for name in TAP_TPLS:
        p = V.find_tpl_pos(img, name, [0.0, 0.0, 1.0, 1.0], 0.78)
        if p["score"] >= 0.78:
            log("剧情对话页 → 点「%s」模板(%.2f)" % (name, p["score"]))
            dev.tap(p["cx"], p["cy"], "模板:" + name)
            dev.sleep(1.2)
            return True
    w = ocr_find(img, TAP_WORDS)
    if w and w["x"] > 0.02 and w["y"] > 0.02:
        log("剧情对话页 → 点「%s」" % w["text"])
        dev.tap(w["x"], w["y"], "OCR:" + w["text"])
        dev.sleep(1.2)
        return True
    log("剧情对话页，但没认出「点击继续/完成」→ 不盲点")
    return False


def close_any(dev, img, log=None):
    """关弹窗：True=点了确认/弹窗X；"back"=按了返回键；False=没有弹窗特征。

    ★ 2026-12-24 用户：优先返回键，别反复点页面右上 X（排名变动弹窗点 X 16 次无效）。
    """
    log = log or dev.log
    if not is_modal(img):
        return False
    if dismiss_confirm_modal(dev, img, log):
        return True
    log("弹窗 → 优先按返回键关闭")
    dev.back()
    dev.sleep(1.0)
    return "back"


NET_MSG_WORDS = ("网络联机状态", "请确认网络状态", "无法使用广场服务器",
                 "网络连接", "网络异常", "连接失败", "联机状态",
                 "服务器繁忙", "无法连接服务器", "无法使用服务器")
# ★ 2026-12-24 用户实机截图（蛋糕犬结算「游戏结果」页上弹出，盖住「离开」）：
#   「哎呀！似乎发生了意想不到的问题，请再试试看呢。如果问题依旧，请重启游戏再试一把。」
#   居中弹窗 + 绿色「确认」@(0.50,0.70)，和网络提示同一套处理：点确认关掉再继续。
#   不关掉的话 dog_party 的「离开」模板仍 0.97 命中 → 狂点被遮住的离开、虚增场次。
ERR_DLG_WORDS = ("意想不到的问题", "意想不到", "请再试试看", "问题依旧",
                 "重启游戏再试", "请重启游戏")
NET_OK_WORDS = {"确认", "确定", "重试", "重新连接", "确认重试", "确定重试"}


def _net_dialog_scan(img):
    """网络/服务器错误 + 游戏异常提示弹窗：返回 (提示原文, 确认按钮 item) 或 (None, None)。

    先做便宜的遮罩预判（is_modal），疑似弹窗才裁剪 OCR。
    ★ 2026-12-16：旧版 dismiss_net_dialog 把提示正文「请确认网络状态。」当按钮点
      （坐标落在正文上），弹窗永远关不掉，03:06~03:30 让 10+ 个任务反复失败。
      这里正文和按钮分开找：正文只用于确认是网络提示，真正点的是独立的「确认」按钮。
    """
    if img is None:
        return None, None
    try:
        if not is_modal(img):
            return None, None
    except Exception:
        return None, None
    try:
        items = ocr.read_text(img, [0.10, 0.30, 0.90, 0.90], scale=0.8)
    except Exception:
        return None, None
    hit = None
    btn = None
    for it in items:
        t = re.sub(r"\s+", "", str(it.get("text") or ""))
        if any(w in t for w in NET_MSG_WORDS) or any(w in t for w in ERR_DLG_WORDS):
            hit = t
        if t in NET_OK_WORDS and 0.25 <= it["cx"] <= 0.75 \
                and 0.55 <= it["cy"] <= 0.88:
            btn = it
    return hit, btn


def net_dialog_open(img):
    hit, _ = _net_dialog_scan(img)
    return hit is not None


def dismiss_net_dialog(dev, img, log=None):
    """网络/服务器错误、游戏异常提示：「确认/重试」按钮点掉（OCR 定位按钮，不盲点）。"""
    hit, btn = _net_dialog_scan(img)
    if not hit:
        return False
    log = log or dev.log
    if not btn:
        log("提示弹窗「%s」，但没认出「确认」按钮 → 不盲点" % hit)
        return False
    log("提示弹窗「%s」→ 点「%s」@(%.3f,%.3f)"
        % (hit, btn["text"], btn["cx"], btn["cy"]))
    dev.tap(btn["cx"], btn["cy"], "OCR:" + btn["text"])
    dev.sleep(1.0)
    return True


def _confirm_modal_scan(img):
    """居中「确认」提示弹窗（无 X）：返回 (提示原文, 确认按钮 item) 或 (None, None)。"""
    if img is None:
        return None, None
    try:
        if not is_modal(img):
            return None, None
    except Exception:
        return None, None
    try:
        items = ocr.read_text(img, [0.10, 0.18, 0.90, 0.90], scale=0.8)
    except Exception:
        return None, None
    hit = None
    btn = None
    for it in items:
        t = re.sub(r"\s+", "", str(it.get("text") or ""))
        if any(w in t for w in CONFIRM_MODAL_WORDS):
            hit = t
        if t in CONFIRM_OK_WORDS and 0.30 <= it["cx"] <= 0.70 \
                and 0.55 <= it["cy"] <= 0.85:
            btn = it
    return hit, btn


def confirm_modal_open(img, its=None):
    """居中无 X 确认弹窗是否打开；its 为已有全屏 OCR 结果时直接复用，不重复 OCR。"""
    if its is None:
        hit, _btn = _confirm_modal_scan(img)
        return hit is not None
    try:
        if not is_modal(img):
            return False
    except Exception:
        return False
    for it in its or []:
        t = re.sub(r"\s+", "", str(it.get("text") or ""))
        if any(w in t for w in CONFIRM_MODAL_WORDS):
            return True
    return False


def dismiss_confirm_modal(dev, img, log=None):
    """「自选宝箱已移动至仓库」这类无 X 居中提示 → 点绿色「确认」按钮（OCR 定位）。"""
    hit, btn = _confirm_modal_scan(img)
    if not hit:
        return False
    log = log or dev.log
    if not btn:
        log("确认提示「%s」，但没认出「确认」按钮 → 不盲点" % hit)
        return False
    log("确认提示「%s」→ 点「%s」@(%.3f,%.3f)"
        % (hit, btn["text"], btn["cx"], btn["cy"]))
    dev.tap(btn["cx"], btn["cy"], "OCR:" + btn["text"])
    dev.sleep(1.0)
    return True


def buff_popup_open(img):
    """限时增益弹窗：顶部「限时」标题 + 增益条目关键词同时出现。"""
    try:
        has_title = False
        has_item = False
        for it in ocr.read_text(img, [0.0, 0.08, 1.0, 0.60]):
            t = it["text"] or ""
            if not has_title and "限时" in t and it["cy"] < 0.32:
                has_title = True
            if any(k in t for k in ("体力恢复", "奖励量", "灵魂石奖励",
                                    "探险的灵魂石", "奖励获得量")):
                has_item = True
        return has_title and has_item
    except Exception:
        return False


def dismiss_buff_popup(dev, img, log=None):
    """限时增益弹窗 → 点右上角蓝色 ✕ 关闭（OCR 定位，模板兜底，绝不盲点）。"""
    if not buff_popup_open(img):
        return False
    log = log or dev.log
    # 关闭 X 在弹窗右上角，OCR 常把「✕」读成 X/x
    try:
        for it in ocr.read_text(img, [0.68, 0.08, 0.94, 0.28]):
            t = (it["text"] or "").strip()
            if t and (t in ("X", "x", "✕", "×", "关闭") or set(t) <= set("Xx×✕")):
                log("限时增益弹窗 → 点关闭 X @(%.3f,%.3f)" % (it["cx"], it["cy"]))
                dev.tap(it["cx"], it["cy"], "OCR:限时增益关闭")
                dev.sleep(1.0)
                return True
    except Exception:
        pass
    p = V.find_tpl_pos(img, "btn_close_x.png", [0.68, 0.06, 0.94, 0.30], 0.70)
    if p["score"] >= 0.70:
        log("限时增益弹窗 → 点关闭 X 模板(%.2f) @(%.3f,%.3f)"
            % (p["score"], p["cx"], p["cy"]))
        dev.tap(p["cx"], p["cy"], "模板:限时增益关闭")
        dev.sleep(1.0)
        return True
    log("限时增益弹窗，但没认出关闭 X → 不盲点")
    return False


def settle_done(dev, rounds=4, log=None):
    """收掉结算层/弹窗，直到主界面或无事可做。返回是否有动作。"""
    log = log or dev.log
    acted = False
    for _ in range(rounds):
        img = dev.cap()
        if img is None:
            return acted
        if dismiss_exit_dialog(dev, img, log):
            acted = True
            continue
        if dismiss_net_dialog(dev, img, log):
            acted = True
            continue
        if dismiss_confirm_modal(dev, img, log):
            acted = True
            continue
        if tap_story(dev, img, log):
            acted = True
            continue
        if in_main(img):
            return acted
        if tap_continue(dev, img, fast=True):
            acted = True
            continue
        if is_modal(img):
            if dismiss_confirm_modal(dev, img, log):
                acted = True
                continue
            # ★ 2026-12-24 用户：弹窗优先返回键，别点页面右上 X
            log("弹窗 → 优先按返回键关闭")
            dev.back()
            dev.sleep(1.0)
            acted = True
            continue
            p = V.find_tpl_pos(img, "qd_done.png", [0.20, 0.25, 0.80, 0.98], 0.80)
            if p["score"] >= 0.80:
                log("完成提示：模板命中 (分%.2f)，点命中位置继续" % p["score"])
                dev.tap(p["cx"], p["cy"], "模板:qd_done")
                dev.sleep(1.0)
                acted = True
                continue
        return acted
    return acted


def is_plaza(img):
    """是否在「中央广场」覆盖层（旧 plaza_title 模板）。

    ★ 2026-12-25 教训：不要在这里拿 in_main_fast 当兜底！主街上 in_main_fast
      也是 True，而 tap_cookie_event 在主街遇到 is_plaza True 会直接返回 None，
      导致生产任务「没认出饼干活动入口」整轮失败（v1.5.62 实机 07:13 复现）。
      主街/侧栏模板误点的修复放在 tap_kingdom_event 里用 in_main_fast 单独守卫。
    """
    try:
        return V.find_tpl(img, "plaza_title.png", PLAZA_BOX, 0.85) >= 0.85
    except Exception:
        return False


# ---------------- 登录页 / 冷启动收敛（对齐 APK lib/导航.js + 主.js） ----------------
BTN_START_BOX = [0.38, 0.84, 0.62, 0.99]
BTN_START_WEAK_BOX = [0.30, 0.76, 0.70, 1.0]
# btn_start.png = 手机版旧横幅模板；btn_start2.png = 3.11.1.884 登录页「点击开始」文字模板
START_TPLS = ("btn_start.png", "btn_start2.png")


def scan_login(img):
    """登录页一次 OCR 扫描：点击开始 / 加载中 / 下载数据弹窗（对齐手机版判断）。

    返回 dict：
      start    : {cx,cy,score,src} 可点的「点击开始」或登录页固定点；None = 不可点
      loading  : bool 正在加载/下载/检查资源 → 只等，不点
      has_data : bool 有「可下载的数据」弹窗
      dl       : {cx,cy} 绿色下载按钮位置（无 OCR 命中时用实测固定点）
      brand    : bool 认出「饼干人王国」品牌字样
      gate     : bool 停在「选择登录方式 + 同意用户协议」页（需人工点同意并登录，
                 脚本绝不替用户勾协议/选账号，只识别出来停手）
      kicked   : bool 顶号弹窗「您正在其他设备上进行游戏，游戏将终止。」
      kicked_ok: {cx,cy} 顶号弹窗的「确认」按钮（认不出为 None）
    """
    out = {"start": None, "loading": False, "has_data": False, "dl": None,
           "brand": False, "gate": False, "kicked": False, "kicked_ok": None}
    has_ver = has_brand = False
    has_agree = has_friend = False
    kicked = False
    kicked_ok = None
    start_word = dl_word = None
    loading = has_data = False
    login_mark = False
    try:
        # 登录页大字多，0.8 倍缩小 OCR 提速约 40%；坐标仍按原图归一
        items = ocr.read_text(img, scale=0.8)
    except Exception:
        items = []
    for it in items:
        # 左下角辅助悬浮日志条跳过
        if it["cy"] > 0.84 and it["cx"] < 0.46:
            continue
        t = it["text"]
        tl = t.lower()
        if "version" in tl or "server" in tl:
            has_ver = True
        if "饼干人王国" in t:
            has_brand = True
        if "点击开始" in t or "点击进入" in t:
            start_word = it
        if "适龄提示" in t or "CADPA" in t or "同玩好友" in t:
            login_mark = True
        if any(w in t for w in ("正在加载", "加载中", "正在更新", "读取中", "资源加载",
                                "正在下载", "下载中", "下载资源",
                                "正在检查资源", "检查资源数据")):
            loading = True
        # 下载进度条（底部「14.4% 19.0MB / 131.8MB」）：继续等，别当卡死去点 X
        # ★ 2026-12-24：只认带 MB 的下载进度——周年庆典大界面底部也有「3.18% / 25% /
        #   50% / 75% / 100%」全服进度条，旧逻辑把它当下载中 → back_to_main 静默
        #   空等 20 分钟，蛋糕犬 10:00 窗口被拖到重启游戏才恢复。
        if it["cy"] > 0.93 and "MB" in t.upper():
            loading = True
        if "有可下载的数据" in t or "下载数据" in t or "最新数据" in t:
            has_data = True
        if (t == "下载" or ("下载" in t and len(t) <= 4 and "数据" not in t)) \
                and it["cy"] > 0.55 and it["cx"] > 0.45:
            dl_word = it
        # ★ 2026-12-16：模拟器重启后偶尔不自动登录，停在「选择登录方式」页：
        #   底部「我已详细阅读并同意腾讯游戏用户协议…」+「与iOS好友玩/与安卓好友玩」
        if "我已详细阅读并同意" in t or "用户协议" in t or "隐私保护指引" in t:
            has_agree = True
        if "好友玩" in t:
            has_friend = True
        # 顶号弹窗（主界面之上盖一层，按钮模板仍会误命中）
        if "其他设备" in t and "游戏" in t:
            kicked = True
        if t.strip() == "确认" and 0.38 <= it["cx"] <= 0.62 and 0.62 <= it["cy"] <= 0.80:
            kicked_ok = {"cx": it["cx"], "cy": it["cy"]}
    out["brand"] = has_brand
    # 登录页加载画面（version/server/适龄提示/同玩好友，但「点击开始」还没出现）：
    # 只等，不点固定点也不按返回（对齐手机版 backToMain 的登录页等待）
    out["loading"] = bool(loading) or (login_mark and not start_word and not has_data)
    out["kicked"] = bool(kicked)
    out["kicked_ok"] = kicked_ok
    out["gate"] = bool(has_ver and has_agree and has_friend
                       and not start_word and not has_data and not loading)
    if has_data:
        out["has_data"] = True
        out["dl"] = ({"cx": dl_word["cx"], "cy": dl_word["cy"]} if dl_word
                     else {"cx": 0.622, "cy": 0.681, "fixed": True})
    if start_word:
        out["start"] = {"cx": start_word["cx"], "cy": start_word["cy"],
                        "score": start_word["score"], "src": "OCR点击开始"}
    elif has_ver and has_brand and not loading and not has_data and not out["gate"]:
        # 登录页固定点：加载中绝不点，否则每轮空等 8 秒
        out["start"] = {"cx": 0.50, "cy": 0.925, "score": 0.9, "src": "登录页固定点"}
    return out


def find_download_btn(img):
    """「下载数据」弹窗：标题模板确认 + 绿色「下载」按钮模板定位。

    命中返回 {cx, cy}，否则 None。模板比 OCR 稳，且不会误点右上角红点。
    """
    try:
        if V.find_tpl(img, "game_download_title.png",
                      [0.40, 0.22, 0.60, 0.34], 0.80) < 0.80:
            return None
        p = V.find_tpl_pos(img, "game_download_btn.png",
                           [0.46, 0.62, 0.70, 0.78], 0.82)
        if p is not None and p.get("score", 0) >= 0.82:
            return {"cx": p["cx"], "cy": p["cy"]}
    except Exception:
        pass
    return None


def _tap_download(dev, scan, log):
    dl = scan.get("dl") or {"cx": 0.622, "cy": 0.681, "fixed": True}
    if dl.get("fixed"):
        # 1920x1080 实测绿色「下载」按钮中心；旧值落在按钮上边缘
        log("游戏有新资源包 → 点绿色「下载」(固定点)")
        dev.tap(dl["cx"], dl["cy"], "图色:下载数据按钮")
    else:
        log("游戏有新资源包 → 点「下载」@(%.3f,%.3f)" % (dl["cx"], dl["cy"]))
        dev.tap(dl["cx"], dl["cy"], "OCR:下载数据")
    dev.sleep(15)


def download_data_dialog(dev, img, log=None):
    """登录页「有可下载的数据」弹窗：点绿色「下载」并等 15 秒；下载中只等，不按返回。

    返回 True = 已处理（继续循环等待），False = 不是下载界面。
    """
    if img is None:
        return False
    log = log or dev.log
    scan = scan_login(img)
    if scan["loading"]:
        log("游戏正在加载/下载资源包 → 等待（不按返回）")
        dev.sleep(15 if scan["has_data"] else 5)
        return True
    if not scan["has_data"]:
        return False
    _tap_download(dev, scan, log)
    return True


def find_start_fast(img):
    """只跑「点击开始」模板（多皮肤，约 30~60ms），用于收敛循环的快速路径。"""
    for name in START_TPLS:
        p = V.find_tpl_pos(img, name, BTN_START_BOX, 0.72)
        if p["score"] >= 0.72:
            return {"cx": p["cx"], "cy": p["cy"], "score": p["score"], "src": "模板"}
    return None


def _weak_start(img):
    """亮字兜底：必须同时有「点击开始」模板的弱命中，绝不单独靠白点。"""
    weak = 0.0
    for name in START_TPLS:
        weak = max(weak, V.find_tpl(img, name, BTN_START_WEAK_BOX, 0.50))
    if weak < 0.50:
        return None
    b = V.bright_text(img, [0.42, 0.88, 0.58, 0.97], 0.008)
    if 0.008 <= b["score"] <= 0.10:
        return {"cx": b["cx"], "cy": b["cy"], "score": b["score"], "src": "亮字+模板"}
    return None


def find_start(img):
    """标题页「点击开始」：横幅模板优先，OCR 次之，弱模板 + 亮字兜底。

    返回 {cx, cy, score, src} 或 None。亮字占比过高说明是整片高亮加载画面，
    这种情况不认、不点。
    """
    p = find_start_fast(img)
    if p:
        return p
    scan = scan_login(img)
    if scan["start"]:
        return scan["start"]
    return _weak_start(img)


def _tap_start(dev, st, log):
    log("识别到标题页「点击开始」(%s 分%.2f)，点命中位置进游戏"
        % (st["src"], st["score"]))
    ok = dev.tap(st["cx"], st["cy"],
                 "OCR:标题页点击开始" if "OCR" in st["src"] else "图色:标题页点击开始")
    if not ok:
        log("「点击开始」点击失败（adb 可能离线）→ 10 秒后重试")
    return ok


def _handle_kicked(dev, kd, log):
    """顶号弹窗：有「确认」就点掉（OCR 定位，绝不盲点），否则只提示。"""
    ok = (kd or {}).get("ok")
    if ok:
        log("顶号弹窗「正在其他设备上进行游戏」→ 点「确认」@(%.3f,%.3f)"
            % (ok["cx"], ok["cy"]))
        dev.tap(ok["cx"], ok["cy"], "OCR:顶号确认")
        dev.sleep(1.2)
    else:
        log("顶号弹窗「正在其他设备上进行游戏」，但没认出「确认」→ 不盲点")


def settle_into_game(dev, rounds=24, log=None, info=None):
    """把游戏收敛到主界面：公告 X → 结算层 → 下载弹窗 → 标题页「点击开始」→ 主界面。

    登录页横幅模板命中时走快路径（约 0.2 秒/轮），避免每轮 2 次整屏 OCR 耗光轮次。
    返回 True = 已确认主界面；False = 轮次内没收敛（调用方自行决定重试/停手）。
    info: 可选 dict，卡在登录/协议页或顶号弹窗时写 info["blocked"] = "gate"/"kicked"。
    """
    log = log or dev.log
    x_key, x_n, x_total = "", 0, 0
    for _ in range(rounds):
        img = dev.cap()
        if img is None:
            return False
        kd = kicked_dialog(img)
        if kd is not None:
            _handle_kicked(dev, kd, log)
            log("顶号：账号在其他设备登录，游戏将终止 → 停止收尾等人工处理")
            if info is not None:
                info["blocked"] = "kicked"
            return False
        if dismiss_net_dialog(dev, img, log):
            dev.sleep(0.4)
            continue
        if in_main_fast(img):
            log("已确认在主界面")
            return True
        # ★ 2026-12-05：下载数据弹窗用裁剪模板直接点绿色「下载」，
        #   必须放在 X 兜底之前，否则右上角红点会被当弹窗 X 反复点。
        dl = find_download_btn(img)
        if dl:
            log("「下载数据」弹窗 → 点绿色「下载」（模板）@(%.3f,%.3f)"
                % (dl["cx"], dl["cy"]))
            dev.tap(dl["cx"], dl["cy"], "模板:game_download_btn")
            dev.sleep(15)
            continue
        if dismiss_exit_dialog(dev, img, log):
            continue
        if side_menu_open(img):
            log("主界面右侧「更多」菜单打开 → 按返回键关闭")
            dev.back()
            dev.sleep(1.2)
            continue
        try:
            bal = V.find_tpl(img, "bal_settle.png", [0.35, 0.02, 0.65, 0.15], 0.80)
        except Exception:
            bal = 0.0
        if bal >= 0.80:
            # ★ 2026-12-05：先点模板/OCR 命中的「点击画面继续」，认不出不盲点
            if not tap_continue(dev, img):
                log("热气球探险结算，但没认出「点击继续/完成」→ 不盲点，下一轮再认")
                dev.sleep(1.2)
            continue
        # 标题页「点击开始」横幅模板：登录页最常走的快路径
        st = find_start_fast(img)
        if st:
            if _tap_start(dev, st, log):
                dev.sleep(8)
            else:
                dev.sleep(10)
            continue
        # 登录页：一次 OCR 同时判定「点击开始 / 加载中 / 下载数据」，省掉多轮 OCR
        scan = scan_login(img)
        if scan["kicked"]:
            _handle_kicked(dev, {"ok": scan.get("kicked_ok")}, log)
            log("顶号：账号在其他设备登录，游戏将终止 → 停止收尾等人工处理")
            if info is not None:
                info["blocked"] = "kicked"
            return False
        if scan["gate"]:
            # ★ 2026-12-16：模拟器重启后偶发停在「选择登录方式 + 同意用户协议」gate 页。
            #   旧逻辑点登录页固定点 (0.50,0.925) 空转 3 轮 → settle_main 失败 →
            #   后续任务在 gate 页「认不出界面 → 按返回」刷 8/8。脚本不代用户勾协议/选登录，
            #   这里识别后直接停手，交给用户手动点「与好友玩」并同意协议。
            log("停在登录/协议页（未自动登录）→ 脚本不代登录/勾协议，停手等人工处理")
            if info is not None:
                info["blocked"] = "gate"
            return False
        if scan["start"]:
            if _tap_start(dev, scan["start"], log):
                dev.sleep(8)
            else:
                dev.sleep(10)
            continue
        # ★ 2026-12-05：下载弹窗必须优先于 loading 判定——
        #   弹窗上同时有「正在检查资源数据」，先判 loading 会一直空等，永远点不到下载。
        if scan["has_data"]:
            _tap_download(dev, scan, log)
            continue
        if scan["loading"]:
            dev.sleep(3.0)      # 加载/下载资源：只等，不点
            continue
        if in_main(img):
            log("已确认在主界面")
            return True
        if side_menu_open(img):
            log("主界面右侧「更多」菜单打开 → 按返回键关闭")
            dev.back()
            dev.sleep(1.2)
            continue
        # 冷启动可能停在广场：走专用「离开广场」流程，绝不反复点 X/返回
        if _is_plaza(img):
            if _leave_plaza_once(dev, img, log):
                continue
            log("停在广场且离开失败 → 停手")
            return False
        # 通用结算层：冷启动只跑模板快路径（整屏 OCR 留给登录页 scan）
        if tap_continue(dev, img, fast=True):
            continue
        # ★ 2026-12-05：关卡准备页 / 矿山战斗面板这类深层界面，右上角 X 关不掉，
        #   必须按返回退到上一级，否则会停在原地反复点 X 直到判定卡死。
        if ocr_find(img, ["战斗开始", "开始战斗", "使用时间快转发条", "登场敌人"]):
            log("停在关卡/战斗准备界面 → 按返回退出")
            dev.back()
            dev.sleep(1.6)
            continue
        # 竞技场结算页：横幅模板确认页面，底部两个按钮各有模板，不再靠 OCR 认「胜利」
        aw = V.find_tpl(img, "arena_settle_win.png", [0.30, 0.06, 0.70, 0.30], 0.85)
        arena_rank = 0.0
        if aw >= 0.85:
            # ★ 2026-12-05：每日悬赏/推图胜利页顶部也是「胜利」横幅，会误命中；
            #   竞技场结算页独有底部「目前排名 第N名」卡片，没有它就不是竞技场。
            arena_rank = V.find_tpl(img, "arena_settle_rank.png", [0.20, 0.62, 0.80, 0.98], 0.78)
            if arena_rank < 0.78 and ocr_find(img, ["目前排名", "本次排名"], [0.20, 0.62, 0.80, 0.98]):
                arena_rank = 0.90
        if aw >= 0.85 and arena_rank >= 0.78:
            acted = False
            # 只点「离开」：留在竞技场对手列表继续打。
            # 「前往王国」会直接退出竞技场，那是票清完后的收尾动作，不在这里点。
            for tpl in ("arena_settle_leave.png",):
                ab = V.find_tpl_pos(img, tpl, [0.55, 0.80, 1.0, 1.0], 0.85)
                if ab is not None and ab.get("score", 0) >= 0.85:
                    log("竞技场结算页（横幅模板 %.2f）→ 点「%s」(%.2f)"
                        % (aw, tpl, ab["score"]))
                    dev.tap(ab["cx"], ab["cy"], "模板:" + tpl)
                    dev.sleep(1.8)
                    acted = True
                    break
            if not acted:
                # ★ 2026-12-05：结算页要先点一下画面才露出底部按钮（APK 同款）。
                #   横幅模板已确认页面，点正中 (0.50,0.52) 只做推进，不碰底部按钮区。
                #   熔断避免连点：同一位置连点 3 次停手。
                if not _stick("arena:reveal", "cont"):
                    log("竞技场结算页（横幅 %.2f）底部按钮未露出 → 点画面中央推进" % aw)
                    dev.tap(0.50, 0.52, "图色:竞技场结算露出按钮")
                    dev.sleep(1.4)
            continue
        # 竞技场结算页兜底：只认「离开」，不认「前往王国」（票没打完不能退出）
        lv = ocr_find(img, ["离开"], [0.55, 0.84, 1.0, 0.99])
        if lv and lv["x"] > 0.02 and lv["y"] > 0.02:
            log("结算页底部「%s」按钮 → 点它退出" % lv["text"])
            dev.tap(lv["x"], lv["y"], "OCR:" + lv["text"])
            dev.sleep(1.8)
            continue
        # 关卡胜利结算页（整页只有美术字「胜利」+ 星级，无按钮）：
        # 点横幅本身推进，落点由 raid_settle_win.png 给出，认不出再试 OCR「胜利」
        wp = V.find_tpl_pos(img, "raid_settle_win.png", [0.30, 0.08, 0.70, 0.32], 0.85)
        if wp is not None and wp.get("score", 0) >= 0.85:
            log("胜利结算页 → 点横幅继续（模板 %.2f）" % wp["score"])
            dev.tap(wp["cx"], wp["cy"], "模板:raid_settle_win")
            dev.sleep(2.0)
            continue
        ww = ocr_find(img, ["胜利", "失败"], [0.28, 0.06, 0.72, 0.28])
        if ww and ww["x"] > 0.02 and ww["y"] > 0.02:
            log("胜利结算页 → 点「%s」继续（OCR）" % ww["text"])
            dev.tap(ww["x"], ww["y"], "OCR:" + ww["text"])
            dev.sleep(2.0)
            continue
        # 右上角 X（公告 / 活动弹窗），只点识别命中位置
        xp = find_x(img)
        if xp:
            key = "%.3f,%.3f" % (xp["cx"], xp["cy"])
            x_n = (x_n + 1) if key == x_key else 1
            x_key = key
            # 位置在变也要能停：连点总数也计数，避免两个假 X 交替把计数器重置成 1
            x_total += 1
            if x_n >= 3 or x_total >= 6:
                log("X 连点界面没变 → 改按返回键退出")
                dev.back()
                dev.sleep(1.6)
                x_n, x_key, x_total = 0, "", 0
                continue
            log("识别到弹窗 X (分%.2f)，点命中位置关掉" % xp["score"])
            dev.tap(xp["cx"], xp["cy"], "图色:弹窗关闭X")
            dev.sleep(2.0)
            continue
        st = _weak_start(img)
        if st:
            if _tap_start(dev, st, log):
                dev.sleep(8)
            continue
        dev.sleep(2.5)          # 加载中：只等，不点
    return False


def tap_cookie_event(dev, img=None):
    """主界面左侧「饼干活动」入口（模板 → OCR → 放大 OCR → 关X）。认不出返回 None，不盲点。"""
    img = img if img is not None else dev.cap()
    if img is None:
        return None
    if is_plaza(img):
        return None
    p = V.find_tpl_pos(img, "cookie_event.png", [0.0, 0.55, 0.16, 0.82], 0.76)
    if p["score"] >= 0.76:
        dev.tap(p["cx"], p["cy"], "模板:饼干活动")
        return p
    try:
        for it in ocr.read_text(img):
            if "饼干活动" in it["text"] and len(it["text"]) <= 8:
                dev.tap(it["cx"], it["cy"], "OCR:饼干活动")
                return {"cx": it["cx"], "cy": it["cy"]}
    except Exception:
        pass
    try:
        for it in ocr.read_text(img, [0.0, 0.50, 0.20, 0.85], scale=2):
            if "饼干活动" in it["text"] and len(it["text"]) <= 8:
                dev.tap(it["cx"], it["cy"], "OCR:饼干活动(放大)")
                return {"cx": it["cx"], "cy": it["cy"]}
    except Exception:
        pass
    # 全屏面板挡住入口 → 先关右上角 X，返回 None 让上层重试
    p = V.find_tpl_pos(img, "btn_close_x.png", X_BOX, 0.74)
    if p["score"] >= 0.74:
        dev.tap(p["cx"], p["cy"], "图色:关闭遮挡面板X")
        dev.sleep(1.0)
        return None
    # ★ 2026-12-05：入口认不出就返回 None 让上层重试，不再点固定坐标
    log_fn = getattr(dev, "log", None)
    if log_fn:
        log_fn("没认出「饼干活动」入口（模板/OCR 都没命中）→ 不盲点固定位置")
    return None


def tap_kingdom_event(dev, img=None):
    """底栏「王国活动」入口（模板 → 侧栏模板 → OCR → 等 1.5s 重试）。"""
    img = img if img is not None else dev.cap()
    if img is None:
        return None
    p = V.find_tpl_pos(img, "kingdom_event.png", [0.05, 0.80, 0.35, 1.0], 0.78)
    if p["score"] >= 0.78:
        dev.tap(p["cx"], p["cy"], "模板:王国活动")
        return p
    if in_main_fast(img) is not True:
        p = V.find_tpl_pos(img, "kingdom_event_side.png", [0.00, 0.28, 0.14, 0.52], 0.74)
        if p["score"] >= 0.74:
            dev.tap(p["cx"], p["cy"], "模板:王国活动(侧栏)")
            return p

    def ocr_entry(im):
        # ★ 2026-12-24：OCR 返回顺序里左侧「活动」(0.044,0.408) 常排在底部「王国活动」前面，
        #   旧逻辑命中第一个就返回 → 点开左侧「活动中心」而不是王国活动面板（720p 模板失配时
        #   连锁失败）。现在优先底部「王国活动」；主界面上左侧「活动」是活动中心，绝不顶替。
        try:
            left_act = None
            for it in ocr.read_text(im):
                t = it["text"]
                if "王国活动" in t and it["cy"] > 0.72 and 0.02 < it["cx"] < 0.55:
                    return it
                if (not is_plaza(im) and
                        (t == "活动" or ("活动" in t and len(t) <= 3)) and
                        it["cx"] < 0.12 and 0.30 < it["cy"] < 0.52):
                    if left_act is None:
                        left_act = it
            if left_act is not None and in_main_fast(im) is not True:
                return left_act
        except Exception:
            pass
        return None

    o = ocr_entry(img)
    if o:
        dev.tap(o["cx"], o["cy"], "OCR:" + o["text"])
        return o
    dev.sleep(1.5)
    im2 = dev.cap()
    if im2 is None:
        return None
    if story_open(im2):
        dev.sleep(3.0)
        im2 = dev.cap()
        if im2 is None:
            return None
    p = V.find_tpl_pos(im2, "kingdom_event.png", [0.05, 0.80, 0.35, 1.0], 0.78)
    if p["score"] >= 0.78:
        dev.tap(p["cx"], p["cy"], "模板:王国活动")
        return p
    o = ocr_entry(im2)
    if o:
        dev.tap(o["cx"], o["cy"], "OCR:" + o["text"])
        return o
    return None


def tap_activity_entry(dev, words, fallback=None):
    """王国活动面板里的玩法入口：OCR 卡片名定位（3 次重试），模板确认面板后才允许坐标兜底。"""
    if isinstance(words, str):
        words = [words]
    for attempt in range(3):
        img = dev.cap()
        best = None
        if img is not None:
            try:
                best_len = 0
                for it in ocr.read_text(img):
                    t = it["text"]
                    if not t or len(t) > 12:
                        continue
                    if it["cy"] < 0.08 or it["cy"] > 0.96:
                        continue
                    if it["cx"] < 0.05 or it["cx"] > 0.95:
                        continue
                    for w in words:
                        if w in t and len(t) >= best_len:
                            best = it
                            best_len = len(t)
                            break
            except Exception:
                pass
        if best:
            dev.tap(best["cx"], best["cy"], "OCR:" + best["text"])
            return best
        if attempt < 2:
            dev.sleep(1.2)
    if fallback and len(fallback) >= 2:
        fim = dev.cap()
        panel_on = False
        if fim is not None:
            panel_on = V.find_tpl(fim, "ka_title.png", [0.42, 0.15, 0.58, 0.23], 0.75) >= 0.75
        if panel_on:
            dev.tap(fallback[0], fallback[1], "图色:活动入口兜底")
    return None


PLAZA_WORDS = ("中央广场", "东广场", "西广场", "南广场", "广场游乐场", "频道全部")


def _is_plaza(img):
    """广场界面（plaza_title 模板或区域名/频道文字）。"""
    try:
        if V.find_tpl(img, "plaza_title.png", [0.005, 0.015, 0.165, 0.10], 0.80) >= 0.80:
            return True
    except Exception:
        pass
    try:
        joined = "".join(it["text"] for it in ocr.read_text(img))
        return any(w in joined for w in PLAZA_WORDS)
    except Exception:
        return False


def _leave_plaza_once(dev, img, log):
    """在广场时按返回→打开「离开广场」→点蓝色「离开」；认不出按钮就停手，
    绝不反复点右上 X（2026-12-04 模拟器卡死根因）。"""
    # ★ 2026-12-16：点离开时若服务器抽风会弹「目前无法使用广场服务器。」/
    #   「网络联机状态不稳定，请确认网络状态。」+ 确认，盖住离开按钮 → 旧逻辑
    #   连点 1 小时离开都没用。先识别并点掉这类弹窗，下一轮再继续离开。
    if dismiss_net_dialog(dev, img, log):
        return True
    panel = False
    try:
        panel = V.find_tpl(img, "plaza_leave.png", [0.38, 0.05, 0.62, 0.17], 0.80) >= 0.80
    except Exception:
        pass
    if not panel:
        try:
            panel = any("离开广场" in it["text"] for it in ocr.read_text(img))
        except Exception:
            pass
    if panel:
        lp = None
        p = V.find_tpl_pos(img, "plaza_leave_btn.png", [0.35, 0.80, 0.65, 0.98], 0.85)
        if p["score"] >= 0.85:
            lp = p
        else:
            try:
                for it in ocr.read_text(img):
                    if it["text"].replace(" ", "") in ("离开", "离开！", "离开!"):
                        lp = {"cx": it["cx"], "cy": it["cy"]}
                        break
            except Exception:
                pass
        if not lp:
            log("广场「离开广场」面板没认出「离开」按钮 → 停手")
            return False
        log("广场 → 点「离开」@(%.3f,%.3f)" % (lp["cx"], lp["cy"]))
        dev.tap(lp["cx"], lp["cy"], "模板:离开广场")
        dev.sleep(18)
        return True
    log("在广场 → 按返回键打开「离开广场」")
    dev.back()
    dev.sleep(1.5)
    return True


def world_map_btn(img):
    """区域地图/世界探险选关页（活动结束常见落点）：左下「世界地图」+ 右下「前往王国」。

    只认这一种特征（主界面/苏打岛都没有「世界地图」「大陆探险日志」字样），
    命中返回右下「前往王国」按钮 {cx, cy}，否则 None。
    """
    try:
        its = ocr.read_text(img)
    except Exception:
        return None
    names = "".join(str(it.get("text", "")) for it in its)
    if "世界地图" not in names and "大陆探险日志" not in names:
        return None
    for it in its:
        t = str(it.get("text", "")).replace(" ", "")
        if "前往王国" in t and it.get("cx", 0) > 0.70 and it.get("cy", 0) > 0.78:
            return it
    return None


def back_to_main(dev, max_tries=8, log=None):
    """一路点继续/关弹窗/返回，直到回到主界面。"""
    log = log or dev.log
    fails = 0
    start_n = 0
    last_start_tap = 0.0
    game_pull = 0
    back_n = 0
    x_tried = 0
    for i in range(max_tries):
        img = dev.cap()
        if img is None:
            dev.sleep(1.5)
            continue
        if in_main(img):
            return True
        # 网络/服务器错误弹窗：先点「确认」关掉，再重新判断当前界面
        if dismiss_net_dialog(dev, img, log):
            continue
        # 无 X 的居中「确认」提示（自选宝箱移至仓库等）→ 点确认，别再点页面 X 空转
        if dismiss_confirm_modal(dev, img, log):
            continue
        kd = kicked_dialog(img)
        if kd is not None:
            _handle_kicked(dev, kd, log)
            log("顶号弹窗 → 停止回主界面（等人工处理账号）")
            return False
        # ★ 2026-12-14：热带苏打群岛是活动主界面，没有冒险按钮。
        #   旧逻辑在这里反复记「认不出当前界面」+ 按返回，刷了 99 张失败图还出不去。
        #   改成点它右下角真实的「前往王国」按钮，正常回主界面。
        if on_season_island(img):
            hit = ocr_find(img, ["前往王国", "回王国"], [0.78, 0.80, 1.0, 0.99])
            if hit and hit.get("x", 0) > 0.02 and hit.get("y", 0) > 0.02:
                log("热带苏打群岛 → 点「前往王国」回主界面")
                dev.tap(hit["x"], hit["y"], "OCR:前往王国")
                dev.sleep(9.0)
            else:
                log("热带苏打群岛 → 按返回键回主界面")
                dev.back()
                dev.sleep(1.2)
            continue
        if friend_panel_open(img):
            log("好友面板 → 按返回键关闭")
            dev.back()
            dev.sleep(1.2)
            continue
        # 广场：走「离开广场」流程，避免在广场里反复点 X/返回导致模拟器卡死
        if _is_plaza(img):
            if _leave_plaza_once(dev, img, log):
                continue
            return False
        if dismiss_exit_dialog(dev, img, log):
            continue
        # 登录页一次 OCR：下载弹窗 / 点击开始 / 加载中（绝不按返回打断下载）
        scan = scan_login(img)
        if scan["kicked"]:
            _handle_kicked(dev, {"ok": scan.get("kicked_ok")}, log)
            log("顶号弹窗 → 停止回主界面（等人工处理账号）")
            return False
        if scan["gate"]:
            log("停在登录/协议页（未自动登录）→ 脚本不代登录/勾协议，停止返回等人工处理")
            return False
        if scan["has_data"]:
            _tap_download(dev, scan, log)
            continue
        if scan["start"]:
            # ★ 2026-12-23：启动慢时标题页会停留 20~40 秒，旧逻辑每 9~12 秒又点一次
            #   （今天 16416 连点 3 次白耗 18 秒）。点过之后 15 秒内只等不再点。
            if last_start_tap and time.time() - last_start_tap < 15.0:
                dev.sleep(3.0)
                continue
            start_n += 1
            if start_n > 5:
                log("标题页点了 5 次还进不去，停手")
                return False
            last_start_tap = time.time()
            if _tap_start(dev, scan["start"], log):
                dev.sleep(12)
            else:
                dev.sleep(10)
            continue
        if scan["loading"]:
            dev.sleep(3.0)
            continue
        if tap_story(dev, img, log):
            continue
        if side_menu_open(img):
            log("右侧菜单展开 → 返回键关闭")
            dev.back()
            dev.sleep(1.0)
            continue
        if tap_continue(dev, img):
            continue
        if is_modal(img):
            if dismiss_confirm_modal(dev, img, log):
                continue
            # ★ 2026-12-24 用户明确要求：弹窗优先返回键，别一直点页面右上 X。
            #   06:30~06:37 排名变动弹窗上点 @(0.977,0.058) 16 次全无效，
            #   返回键一下就能关。连按 2 次仍不消失，才尝试「弹窗自己的 X」。
            if back_n < 2:
                back_n += 1
                log("弹窗 → 优先按返回键关闭 (%d/2)" % back_n)
                dev.back()
                dev.sleep(1.0)
                continue
            inner = V.find_tpl_pos(img, "btn_close_x.png", MODAL_X_BOX, 0.74)
            if inner.get("score", 0) >= 0.74:
                log("弹窗返回键无效 → 点弹窗自己的 X @(%.3f,%.3f)"
                    % (inner["cx"], inner["cy"]))
                dev.tap(inner["cx"], inner["cy"], "模板:弹窗X")
                dev.sleep(1.0)
                back_n = 0
                continue
        p = V.find_tpl_pos(img, "qd_done.png", [0.20, 0.25, 0.80, 0.98], 0.80)
        if p["score"] >= 0.80:
            dev.tap(p["cx"], p["cy"], "模板:qd_done")
            dev.sleep(1.0)
            continue
        # 关闭全屏面板（好友/商店等）有过渡帧：先等一帧再判，
        # 避免已经回到主界面还多按一次返回，弹出「要结束游戏吗」
        dev.sleep(1.0)
        late = dev.cap()
        if late is not None:
            if in_main(late):
                return True
            if dismiss_exit_dialog(dev, late, log):
                continue
        # ★ 2026-12-27 用户：遇到剧情/认不出的界面一律优先返回键退出到主界面，
        #   不再反复点「深层面板右上 X」。星塔 200 层首次通关剧情弹窗右上角有亮蓝色 X，
        #   旧逻辑每 10 秒点 @(0.977,0.057) 一次却关不掉，连累后续全部任务回不到主界面。
        #   现在先按返回键最多 3 次；确实无效才最多试一次 X，之后仍只走返回键。
        back_limit = min(3, max(1, max_tries - 1))
        benign = benign_back_label(img)
        if back_n < back_limit:
            back_n += 1
            log("%s → 优先按返回键 (%d/%d)" % (benign or "认不出/剧情界面", back_n, back_limit))
            dev.back()
            dev.sleep(1.0)
            continue
        xp = V.find_tpl_pos(img, "btn_close_x.png", [0.75, 0.0, 1.0, 0.30], 0.80)
        if x_tried < 1 and xp.get("score", 0) >= 0.80:
            x_tried += 1
            log("返回键无效 → 试一次深层面板右上 X 关闭")
            dev.tap(xp["cx"], xp["cy"], "模板:深层面板X")
            dev.sleep(1.0)
            back_n = 0
            continue
        # ★ 2026-12-23：活动结束常落回「区域地图选关页」（第 13 区域…，右下「前往王国」），
        #   以前不认识它 → 记认不出 + 按返回键，每次白耗 20~30 秒。识别后直接点「前往王国」。
        wm = world_map_btn(img)
        if wm:
            log("区域地图选关页 → 点「前往王国」回主界面")
            dev.tap(wm["cx"], wm["cy"], "OCR:前往王国")
            dev.sleep(6.0)
            continue
        # ★ 2026-12-23：模拟器重启后游戏没回前台，画面是安卓桌面（今天 16416/16448 各卡一次）。
        #   旧逻辑只会按返回键 8 次空转 1 分钟。这里一发现前台不是游戏就直接拉起游戏。
        if i >= 1 and game_pull < 2:
            try:
                front = dev.adb.front_pkg()
            except Exception:
                front = ""
            if front and front != GAME_PKG:
                game_pull += 1
                log("当前前台不是游戏（%s，疑似桌面）→ 拉起游戏" % front)
                try:
                    dev.ensure_game(timeout=60)
                except Exception:
                    pass
                continue
        log("%s (%d/%d)" % ("已知界面 → 优先按返回键" if benign else "认不出当前界面 → 按返回键",
                           i + 1, max_tries))
        dev.back()
        dev.sleep(1.2)
        fails += 1
    img = dev.cap()
    return bool(img is not None and in_main(img))
