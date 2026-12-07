# -*- coding: utf-8 -*-
"""诊断：关键按钮模板在真实截图上的命中率（缩小范围，避免全量跑太久）。"""
import sys, os, glob

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import cv2

from app.core import vision as V

# 只测「按钮/入口/标题」类模板，跳过 beads_/parrot_item_ 这类图标指纹
KEYS = [
    "raid_prepare_btn.png", "raid_fight_start.png", "raid_fight_start2.png",
    "raid_leave.png", "raid_warn_confirm.png", "raid_settle_win.png",
    "push_skip_btn.png", "push_auto.png", "push_auto_on.png", "push_click_continue.png",
    "push_next_area.png", "push_goto_area.png", "push_explore.png", "push_claim_reward.png",
    "tap_continue.png", "tap_done.png", "btn_close_x.png", "btn_green_confirm.png",
    "bounty_fight_btn.png", "bounty_leave.png", "bounty_again.png", "bounty_prep_btn.png",
    "bounty_cookie_detail.png", "bounty_title.png", "bounty_enter.png",
    "arena_fight_btn.png", "arena_fight_btn2.png", "arena_leave_btn.png",
    "arena_click_done.png", "arena_click_done2.png", "arena_buy_btn.png",
    "arena_refresh_btn.png", "arena_pick_opp.png", "arena_settle_title.png",
    "arena_battle_flag.png", "arena_list_btn.png", "arena_card_title.png",
    "mine_white_x.png", "mine_click_done.png", "mine_dig_btn.png", "mine_stop_confirm.png",
    "mine_prospect_start.png", "mine_complete.png",
    "train_use_btn.png", "train_use_btn2.png", "train_deliver.png", "train_ticket_btn.png",
    "wish_chest.png", "wish_refresh_btn.png", "wish_got.png",
    "riot_entry.png", "riot_panel.png", "riot_monster.png",
    "trade_autoload.png", "trade_confirm.png", "trade_maxload.png",
    "settle_win.png", "settle_to_kingdom.png", "reward_list.png",
    "plaza_leave.png", "plaza_leave_btn.png", "plaza_title.png", "plaza_claim.png",
    "kingdom_event.png", "kingdom_event_side.png", "cookie_event.png",
    "pass_entry.png", "pass_claim_all.png", "lab_research_btn.png", "lab_auto_pick.png",
]

SHOTS = [
    r"C:/Users/Administrator/Desktop/小鸡辅助/调试/失败截图/127_0_0_1_16448/bounty_settle_20261205_001347.png",
    r"C:/Users/Administrator/Desktop/小鸡辅助/调试/失败截图/127_0_0_1_16448/bounty_settle_20261205_010349.png",
    r"C:/Users/Administrator/Desktop/小鸡辅助/调试/失败截图/127_0_0_1_16448/task_push_20261204_203143.png",
    r"C:/Users/Administrator/Desktop/小鸡辅助/调试/失败截图/127_0_0_1_16448/task_arena_20261204_202653.png",
    "D:/tpl_grab/now.png",
]

shots = []
for p in SHOTS:
    im = V.imread_unicode(p) if p.startswith("C:") else cv2.imread(p)
    if im is not None:
        shots.append((os.path.basename(p), im))

print("模板 %d 个，截图 %d 张" % (len(KEYS), len(shots)))
print("=" * 96)
for name in KEYS:
    t = V.load_tpl(name)
    if t is None:
        print("缺失  %-32s (res 里没有这个文件)" % name)
        continue
    th, tw = t.shape[:2]
    best = (0.0, "")
    for sn, im in shots:
        h, w = im.shape[:2]
        if th > h or tw > w:
            continue
        try:
            res = cv2.matchTemplate(im, t, cv2.TM_CCOEFF_NORMED)
            sc = float(res.max())
        except Exception:
            continue
        if sc > best[0]:
            best = (sc, sn)
    flag = "OK  " if best[0] >= 0.80 else ("低  " if best[0] >= 0.60 else "无  ")
    print("%s %-32s %5.3f  %s" % (flag, name, best[0], best[1][:38]))
