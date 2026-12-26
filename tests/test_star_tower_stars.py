# -*- coding: utf-8 -*-
"""2026-12-24 星塔每账号星级记录 / 宝物滑到底找模板 / 悬赏等结算超时回归。

覆盖：
  1. _bind_stars / _record_stars / _save_stars：按 serial 独立持久化每层星级；
  2. _tower_is_all_full + _scan_to_200_fast：全满塔跳过逐屏补星扫描直接刷 200；
  3. 未通关时同级优先更高层新关（打最新的）；
  4. _find_visible_treasure：模板先滑到列表底找，全页未中才回退逐格点开；
  5. 悬赏等结算超时 > 210s（实机战斗约 3 分 15 秒）。

直接 `python tests/test_star_tower_stars.py` 运行。
"""
import ast
import json
import os
import sys

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app.tasks.star_tower import StarTowerTask  # noqa: E402

FIX = os.path.join(ROOT, "tests")


def _img(name):
    p = os.path.join(FIX, name)
    assert os.path.exists(p), "缺少截图夹具 " + p
    return cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_COLOR)


class Dev:
    def __init__(self, serial="127.0.0.1:16416"):
        self.serial = serial
        self.taps = []
        self.swipes = []

    def cap(self):
        return None

    def tap(self, x, y, src=""):
        self.taps.append((x, y, src))

    def swipe(self, x1, y1, x2, y2, ms=400):
        self.swipes.append((y1, y2))

    def sleep(self, s):
        pass

    def log(self, msg):
        pass


def test_stars_per_account_and_all_full(tmp_path):
    """按账号隔离记录每层星级；全满（含200层3星）才判全满。"""
    t = StarTowerTask()
    t._stars_path = os.path.join(tmp_path, "star_tower_stars.json")
    d1, d2 = Dev("127.0.0.1:16416"), Dev("127.0.0.1:16448")

    t._bind_stars(d1)
    t._record_stars("月遮塔", [{"floor": 1, "state": "full", "gold": 3, "tower": "月遮塔"},
                              {"floor": 200, "state": "open", "gold": 2, "tower": "月遮塔"},
                              {"floor": 109, "state": "locked", "gold": 0, "tower": "月遮塔"}])
    assert t._save_stars() is True
    t._bind_stars(d2)
    t._record_stars("月遮塔", [{"floor": 1, "state": "open", "gold": 2, "tower": "月遮塔"}])
    assert t._save_stars() is True

    data = json.load(open(t._stars_path, encoding="utf-8"))
    assert data["127.0.0.1:16416"]["月遮塔"] == {"1": 3, "200": 2}, data
    assert data["127.0.0.1:16448"]["月遮塔"] == {"1": 2}, data
    assert "109" not in data["127.0.0.1:16416"]["月遮塔"], "未开启关卡不应记星"

    # 重新切回账号 1 不串写
    t._bind_stars(d1)
    assert t._stars["月遮塔"]["1"] == 3
    assert t._node_stars({"state": "locked"}) is None
    assert t._node_stars({"state": "open", "gold": 0}) == 0
    assert t._node_stars({"state": "full", "gold": 1}) == 3

    # 全满判定：记录不足 / 200非3 / 有未满层 → False；全 3 星 → True
    assert t._tower_is_all_full("月遮塔") is False
    t._stars["月遮塔"] = {str(i): 3 for i in range(1, 201)}
    assert t._tower_is_all_full("月遮塔") is True
    t._stars["月遮塔"]["58"] = 2
    assert t._tower_is_all_full("月遮塔") is False
    t._stars["月遮塔"]["58"] = 3
    t._stars["月遮塔"]["200"] = 2
    assert t._tower_is_all_full("月遮塔") is False


def test_all_full_tower_skips_scan(tmp_path):
    """全满塔直接走 _scan_to_200_fast，不逐屏滑下去找补星。"""
    t = StarTowerTask()
    t._stars_path = os.path.join(tmp_path, "star_tower_stars.json")
    t._bind_stars(Dev())
    t._stars["铁匠塔"] = {str(i): 3 for i in range(1, 201)}
    its = [{"text": "铁匠塔", "cx": 0.5, "cy": 0.05}]
    d = Dev()
    calls = []

    def fake_scroll(dev, log, direction, why="地图滑动", **kw):
        calls.append(direction)
        t._last_scroll_moved = False
        t._last_map_its = its
        t._last_map_state = "map"
        return d.cap()

    d.cap = lambda: _img("fixtures_st_map_tj109.png")
    t._map_scroll = fake_scroll
    t._ocr = lambda im, box=None, scale=1.0: its
    t._classify = lambda im, its=None: "map"
    t._header_tower = lambda x: "铁匠塔"
    t._labels = lambda x: [{"floor": 200, "cx": 0.5, "cy": 0.5, "tower": "铁匠塔"}]
    logs = []
    info = t._scan_tower(d, logs.append)
    assert info["cand"] and info["cand"]["floor"] == 200 and info["cand"].get("farm") is True
    assert info["at_top"] is True
    assert "跳过逐屏补星扫描" in "".join(logs), logs
    assert calls.count("down") == 2, "到顶后连续两次滑不动即停，不该逐屏扫描：%r" % calls


def test_detail_stars_and_multi_instance_merge(tmp_path):
    """点进预览页按账号记 0/1/2/3 星；落盘前重读合并不覆盖另一实例。"""
    t = StarTowerTask()
    t._stars_path = os.path.join(tmp_path, "star_tower_stars.json")
    d1, d2 = Dev("127.0.0.1:16416"), Dev("127.0.0.1:16448")
    t._bind_stars(d1)
    t._record_detail_stars(d1, "铁匠塔", 122, 2)
    t._record_detail_stars(d1, "铁匠塔", 109, 3)
    t._record_detail_stars(d1, "雪原药草师塔", 141, 0)
    assert t._record_detail_stars(d1, "铁匠塔", 109, 3) is False  # 无变化不重写

    # 模拟另一实例先写自己的账号，再让 d1 落盘 → 两个账号都在
    other = {"127.0.0.1:16448": {"铁匠塔": {"158": 1}}}
    with open(t._stars_path, "w", encoding="utf-8") as f:
        json.dump(other, f, ensure_ascii=False)
    t._record_detail_stars(d1, "铁匠塔", 138, 3)
    data = json.load(open(t._stars_path, encoding="utf-8"))
    assert data["127.0.0.1:16416"]["铁匠塔"] == {"122": 2, "109": 3, "138": 3}, data
    assert data["127.0.0.1:16448"]["铁匠塔"] == {"158": 1}, data
    # 预览页 OCR 读实际楼层（与候选不同以触发不匹配保护）
    its = [{"text": "铁匠塔第158层", "cx": 0.12, "cy": 0.09}]
    assert StarTowerTask()._preview_tower_floor(its, {"tower": "铁匠塔", "floor": 109}) == ("铁匠塔", 158)


def test_relocate_target_never_clicks_stale_coords(tmp_path):
    """_pick_target 返回旧塔/旧屏坐标时，点前必须回切目标塔并重新定位；定位不到不点。"""
    t = StarTowerTask()
    t._stars_path = os.path.join(tmp_path, "star_tower_stars.json")
    d = Dev("127.0.0.1:16416")
    t._bind_stars(d)
    stale = {"floor": 122, "cx": 0.792, "cy": 0.282, "tower": "铁匠塔", "gold": 2, "dark": 0}
    calls = []

    t._goto_tower = lambda dev, log, want: (calls.append(("goto", want)), True)[1]
    d.cap = lambda: np.zeros((10, 10, 3), dtype=np.uint8)
    t._classify = lambda im, its=None: "map"
    # 第一屏是铁匠塔顶部（没有 122 层），第二屏有 122 层且坐标不同
    screens = [
        ("铁匠塔", [{"floor": 200, "cx": 0.5, "cy": 0.12, "tower": "铁匠塔", "state": "full", "gold": 3},
                    {"floor": 158, "cx": 0.8, "cy": 0.50, "tower": "铁匠塔", "state": "full", "gold": 3}]),
        ("铁匠塔", [{"floor": 122, "cx": 0.443, "cy": 0.451, "tower": "铁匠塔", "state": "open", "gold": 2}]),
    ]
    idx = [0]

    def fake_ocr(im, box=None, scale=1.0):
        return [{"text": "%s第%d层" % (screens[idx[0]][0], n["floor"]),
                 "cx": n["cx"], "cy": n["cy"] - 0.06} for n in screens[idx[0]][1]]

    t._ocr = fake_ocr
    t._scan_nodes = lambda im, its=None: screens[idx[0]]

    def fake_scroll(dev, log, direction, why="地图滑动", **kw):
        calls.append(("scroll", direction))
        idx[0] = min(idx[0] + 1, len(screens) - 1)
        t._last_scroll_moved = True
        t._last_map_its = None
        t._last_map_state = "map"
        return np.zeros((10, 10, 3), dtype=np.uint8)

    t._map_scroll = fake_scroll
    logs = []
    fresh = t._relocate_target(d, logs.append, stale, "雪原药草师塔")
    assert fresh is not None and (fresh["cx"], fresh["cy"]) == (0.443, 0.451), fresh
    assert ("goto", "铁匠塔") in calls, calls
    assert any(c[0] == "scroll" for c in calls), calls

    # 目标层始终不在任何屏 → 返回 None，绝不用旧坐标
    idx[0] = 0
    t._map_scroll = lambda dev, log, direction, why="地图滑动", **kw: (
        calls.append(("scroll", direction)),
        setattr(t, "_last_scroll_moved", False),
        np.zeros((10, 10, 3), dtype=np.uint8))[2]
    assert t._relocate_target(d, logs.append, stale, "雪原药草师塔") is None


def _synthetic_stars3(blob_xs=(300, 340, 380), blob_y=380):
    """1080p 合成图：三个金色星形色块（面积/宽高都满足金星阈值）。"""
    img = np.full((1080, 1920, 3), 40, dtype=np.uint8)
    hsv = np.zeros((1080, 1920, 3), dtype=np.uint8)
    hsv[:, :, 1] = 30
    hsv[:, :, 2] = 40
    for cx in blob_xs:
        cv2.rectangle(img, (cx - 15, blob_y), (cx + 14, blob_y + 27), (0, 200, 255), -1)
        hsv[blob_y:blob_y + 28, cx - 15:cx + 15] = (25, 220, 230)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    return gray, hsv


def test_star_state_multi_offset_finds_three_gold(tmp_path):
    """OCR 文字框中心偏 55px 时 dx=0 只裁到 1~2 颗金星 → 必须继续看其它偏移判 full。

    2026-12-25 16416 根因：旧版在 dx=0 读到 open(2金星) 立即 return，满星 171/200 层
    被当成「2 星补星」反复选中 → 预览页发现已满星退出 → 切塔 9 分钟失败循环。
    """
    t = StarTowerTask()
    gray, hsv = _synthetic_stars3()
    assert t._star_state_at(gray, hsv, 434, 600, 1.0, 1.0)[0] == "open"  # 中心偏移只见部分星
    st, gn, _dn = t._star_state(gray, hsv, 434, 600)
    assert st == "full" and gn >= 3, (st, gn)
    assert t._star_state(gray, hsv, 340, 600)[0] == "full"


def test_map_stars_never_downgrade_and_detail_overrides(tmp_path):
    """地图星级只允许首次记录/升级；预览页精确星级可覆盖。"""
    t = StarTowerTask()
    t._stars_path = os.path.join(tmp_path, "star_tower_stars.json")
    d = Dev("127.0.0.1:16416")
    t._bind_stars(d)
    t._record_stars("铁匠塔", [{"floor": 200, "state": "full", "gold": 3, "tower": "铁匠塔"}])
    # 地图误读成 2 星 / 1 星 open 不得改写已记录的 3 星
    t._record_stars("铁匠塔", [{"floor": 200, "state": "open", "gold": 2, "tower": "铁匠塔"}])
    t._record_stars("铁匠塔", [{"floor": 200, "state": "open", "gold": 1, "tower": "铁匠塔"}])
    assert t._stars["铁匠塔"]["200"] == 3, t._stars
    # 1 星可以升到 2 星
    t._record_stars("铁匠塔", [{"floor": 130, "state": "open", "gold": 1, "tower": "铁匠塔"}])
    t._record_stars("铁匠塔", [{"floor": 130, "state": "open", "gold": 2, "tower": "铁匠塔"}])
    assert t._stars["铁匠塔"]["130"] == 2
    # 预览页精确复核可以纠正
    t._record_detail_stars(d, "铁匠塔", 130, 3)
    assert t._stars["铁匠塔"]["130"] == 3


def test_recorded_three_star_not_reselected_as_candidate(tmp_path):
    """星级记录已是 3 星的层，即使地图误读成 open(2金星) 也不再作为补星候选。"""
    t = StarTowerTask()
    t._stars_path = os.path.join(tmp_path, "star_tower_stars.json")
    t._bind_stars(Dev("127.0.0.1:16416"))
    t._stars["铁匠塔"] = {"171": 3}
    t._star_state = lambda gray, hsv, cx, cy, floor=0: ("open", 2, 0)
    img = np.zeros((1080, 1920, 3), dtype=np.uint8)
    its = [{"text": "铁匠塔", "cx": 0.06, "cy": 0.105},
           {"text": "铁匠塔第171层", "cx": 0.185, "cy": 0.725},
           {"text": "铁匠塔第158层", "cx": 0.420, "cy": 0.850}]
    tower, nodes = t._scan_nodes(img, its)
    by = {n["floor"]: n for n in nodes}
    assert by[171]["state"] == "full", by[171]
    assert by[158]["state"] == "open", by[158]


def test_full_tower_200_farm_clicks_and_allows_full(tmp_path):
    """打满的塔刷 200 层：满星 200 层（farm=True）必须允许点击，非 farm 的满星仍不点。"""
    t = StarTowerTask()
    t._stars_path = os.path.join(tmp_path, "star_tower_stars.json")
    d = Dev("127.0.0.1:16416")
    t._bind_stars(d)
    t._goto_tower = lambda dev, log, want: True
    d.cap = lambda: np.zeros((10, 10, 3), dtype=np.uint8)
    t._classify = lambda im, its=None: "map"
    t._record_stars = lambda *a: None
    t._save_stars = lambda: True
    t._scan_nodes = lambda im, its=None: (
        "月遮塔", [{"floor": 200, "cx": 0.707, "cy": 0.468, "tower": "月遮塔",
                    "state": "full", "gold": 3, "dark": 0}])
    log = []
    farm = {"floor": 200, "cx": 0.1, "cy": 0.1, "tower": "月遮塔", "state": "full",
            "gold": 3, "dark": 0, "farm": True}
    fresh = t._relocate_target(d, log.append, farm, "月遮塔")
    assert fresh is not None and fresh.get("farm") is True and fresh["state"] == "full", fresh
    assert StarTowerTask._allow_full_farm(fresh) is True
    # 非 200 层 / 非 farm 的满星节点仍拒绝点击
    assert t._relocate_target(d, log.append,
                              {"floor": 200, "cx": 0.1, "cy": 0.1, "tower": "月遮塔"},
                              "月遮塔") is None
    assert t._relocate_target(d, log.append,
                              {"floor": 199, "cx": 0.1, "cy": 0.1, "tower": "月遮塔",
                               "farm": True}, "月遮塔") is None


def test_read_progress_from_real_screenshots():
    """底部 ★ 100% / ★ 57/60 解析：满星塔直刷200、未满塔走记录选层；详情页不误读。"""
    t = StarTowerTask()
    p = t._read_progress(_img("fixtures_st_map_xy5760.png"))
    assert p and p["cur"] == 57 and p["total"] == 60 and p["full"] is False, p
    p2 = t._read_progress(_img("fixtures_st_map_tj100.png"))
    assert p2 and p2["full"] is True and p2["cur"] == 100 and p2["total"] == 100, p2
    assert t._read_progress(_img("fixtures_st_detail_3star.png")) is None
    assert t._parse_progress_text("★100%")["full"] is True
    assert t._parse_progress_text("☆57/60") == {"raw": "57/60", "cur": 57, "total": 60, "full": False}
    assert t._parse_progress_text("星级Bonus") is None


def test_progress_100_skips_scan_and_farms_200(tmp_path):
    """底部 ★100% → 直接产出 200 层 farm 候选，绝不调用逐屏扫描。"""
    t = StarTowerTask()
    t._stars_path = os.path.join(tmp_path, "star_tower_stars.json")
    d = Dev("127.0.0.1:16416")
    t._bind_stars(d)
    img = _img("fixtures_st_map_tj100.png")
    d.cap = lambda: img
    t._classify = lambda im, its=None: "map"

    def boom(*a, **k):
        raise AssertionError("★100% 满星塔不该逐屏扫描")

    t._scan_tower = boom
    logs = []
    info = t._pick_tower_info(d, logs.append, False)
    assert info["tower"] == "铁匠塔", info
    c = info["cand"]
    assert c["floor"] == 200 and c.get("farm") is True and c["state"] == "full", c
    assert any("满星塔直刷" in s for s in logs), logs
    meta = json.load(open(t._meta_file(), encoding="utf-8"))
    m = meta["127.0.0.1:16416"]["铁匠塔"]
    assert m["full"] is True and m["cur"] == 100


def test_200_dark_stars_recognized_as_open(tmp_path):
    """200 层未打过的三颗暗星必须判 open(0金星)，其余三金星层仍 full；普通 locked 不误放行。"""
    t = StarTowerTask()
    t._stars_path = os.path.join(tmp_path, "star_tower_stars.json")
    d = Dev("127.0.0.1:16448")
    t._bind_stars(d)
    for name in ("fixtures_st_200_dark_tj.png", "fixtures_st_200_dark_xy.png"):
        img = _img(name)
        its = t._ocr(img)
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        h, w = img.shape[:2]
        labs = t._labels(its)
        assert labs, name
        for l in labs:
            st, gold, dark = t._star_state(gray, hsv, l["cx"] * w, l["cy"] * h,
                                           floor=l["floor"])
            if l["floor"] == 200:
                assert st == "open" and gold == 0 and dark >= 2, (name, l, st, gold, dark)
            else:
                assert st == "full" and gold == 3, (name, l, st, gold, dark)
        assert t._read_progress(img, its)["raw"] == "57/60"
    # 历史夹具里的普通未开启关卡不能被 200 层放宽误放行
    img = _img("fixtures_st_map_ld.jpg")
    its = t._ocr(img)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    h, w = img.shape[:2]
    for l in t._labels(its):
        if l["floor"] in (118, 128, 139):
            assert t._star_state(gray, hsv, l["cx"] * w, l["cy"] * h,
                                 floor=l["floor"])[0] == "locked", l


def test_progress_57_60_directly_picks_200(tmp_path):
    """底部 ★57/60 且 200 层未三星 → 直接选第 200 层，不逐屏扫描，不写 locked。"""
    t = StarTowerTask()
    t._stars_path = os.path.join(tmp_path, "star_tower_stars.json")
    t._state_path = os.path.join(tmp_path, "star_tower_state.json")
    d = Dev("127.0.0.1:16448")
    t._bind_stars(d)
    floors = [1, 15, 33, 41, 50, 65, 71, 76, 77, 83, 100, 106,
              112, 127, 141, 150, 158, 171, 181, 189, 200]
    t._stars["铁匠塔"] = {str(f): (1 if f == 200 else 3) for f in floors}
    img = _img("fixtures_st_200_dark_tj.png")
    d.cap = lambda: img
    t._classify = lambda im, its=None: "map"
    t._scan_tower = lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("57/60 仅剩 200 层不该逐屏扫描"))
    logs = []
    info = t._pick_tower_info(d, logs.append, False)
    assert info["tower"] == "铁匠塔", info
    c = info["cand"]
    assert c["floor"] == 200 and c["state"] == "open" and c["prio"] == 0, c
    assert any("仅剩200层" in s for s in logs), logs
    state = json.load(open(t._state_path, encoding="utf-8"))
    assert state["200"]["铁匠塔"] == "open", state


def test_record_candidates_pick_without_scan(tmp_path):
    """未满塔：按逐层星级记录直接挑候选（雪原57/60 → 第76层1星），不扫整塔。"""
    t = StarTowerTask()
    t._stars_path = os.path.join(tmp_path, "star_tower_stars.json")
    d = Dev("127.0.0.1:16416")
    t._bind_stars(d)
    floors = [1, 15, 33, 41, 50, 65, 71, 76, 77, 83, 100, 106, 112, 127, 141, 150, 158, 171, 179, 185]
    t._stars["雪原药草师塔"] = {str(f): (1 if f == 76 else 3) for f in floors}
    t._meta["雪原药草师塔"] = {"scan_ts": __import__("time").time(), "stale": False}
    img = _img("fixtures_st_map_xy5760.png")
    d.cap = lambda: img
    t._classify = lambda im, its=None: "map"
    t._scan_tower = lambda *a, **k: (_ for _ in ()).throw(AssertionError("不该兜底全扫"))
    logs = []
    info = t._pick_tower_info(d, logs.append, False)
    c = info["cand"]
    assert c["floor"] == 76 and c["gold"] == 1 and c.get("from_record") is True, c
    assert c["tower"] == "雪原药草师塔" and c["prio"] == 2, c
    assert any("按记录选层" in s for s in logs), logs


def test_record_fallback_scan_scenarios(tmp_path):
    """记录不足/过期/无候选/进度读不出/候选全失效 → 必须兜底逐屏扫描整塔。"""
    import time
    floors = [1, 15, 33, 41, 50, 65, 71, 76, 77, 83, 100, 106, 112, 127]
    full_rec = {str(f): 3 for f in floors}
    base = {str(f): (1 if f == 76 else 3) for f in floors}
    img57 = _img("fixtures_st_map_xy5760.png")
    img_noprog = _img("fixtures_st_map_yz.jpg")

    def run_case(rec, meta, skip=(), img=img57):
        t = StarTowerTask()
        t._stars_path = os.path.join(tmp_path, "s_%d.json" % abs(hash((len(rec), str(meta), img.shape))))
        d = Dev("127.0.0.1:16416")
        t._bind_stars(d)
        tk = "雪原药草师塔"
        t._stars[tk] = dict(rec)
        t._meta[tk] = dict(meta)
        t._skip_targets = set(skip)
        calls = []
        d.cap = lambda: img
        t._classify = lambda im, its=None: "map"
        t._ocr = (lambda im, box=None, scale=1.0: (
            [] if box else [{"text": "雪原药草师塔", "cx": 0.06, "cy": 0.105}]))
        t._read_progress = (lambda im, its=None: None) if img is img_noprog else (
            lambda im, its=None: {"raw": "57/60", "cur": 57, "total": 60, "full": False})
        t._scan_tower = lambda dev, log: (calls.append(1), {
            "tower": tk, "cand": None, "all_cands": [], "nodes": {},
            "floor200": None, "at_top": True})[1]
        logs = []
        t._pick_tower_info(d, logs.append, False)
        assert calls, "该场景应兜底全扫：%r / %r" % (rec, meta)
        return logs

    # 空记录用真 OCR（需要 header 塔名）
    t = StarTowerTask()
    t._stars_path = os.path.join(tmp_path, "empty.json")
    d = Dev("127.0.0.1:16416")
    t._bind_stars(d)
    d.cap = lambda: img57
    calls = []
    t._classify = lambda im, its=None: "map"
    t._scan_tower = lambda dev, log: (calls.append(1), {
        "tower": "雪原药草师塔", "cand": None, "all_cands": [], "nodes": {},
        "floor200": None, "at_top": True})[1]
    t._pick_tower_info(d, lambda s: None, False)
    assert calls, "空记录应兜底全扫"

    # 其余场景可 mock OCR 加速
    meta_ok = {"scan_ts": time.time(), "stale": False}
    # 记录全3星 + 进度57/60 + 200未三星 → 新逻辑直接选200层，不再兜底全扫
    calls.clear()
    assert not calls, "57/60 仅剩200层不该先全扫"
    t_direct = StarTowerTask()
    t_direct._stars_path = os.path.join(tmp_path, "direct.json")
    d_direct = Dev("127.0.0.1:16416")
    t_direct._bind_stars(d_direct)
    t_direct._stars["雪原药草师塔"] = dict(full_rec)
    t_direct._classify = lambda im, its=None: "map"
    t_direct._scan_tower = lambda dev, log: (_ for _ in ()).throw(
        AssertionError("57/60 仅剩200层不该逐屏扫描"))
    d_direct.cap = lambda: img57
    logs_direct = []
    c_direct = t_direct._pick_tower_info(d_direct, logs_direct.append, False)["cand"]
    assert c_direct["floor"] == 200 and c_direct["state"] == "open", c_direct
    run_case(base, {"scan_ts": time.time(), "stale": True})       # stale（刚打完/进度变化）
    run_case(base, {"scan_ts": 0, "stale": False})                # 从未完整扫过
    run_case(base, {"scan_ts": time.time() - 13 * 3600, "stale": False})  # 超12h定时兜底
    run_case(base, meta_ok, skip=(("雪原药草师塔", 76),))         # 记录候选复核失效
    # 进度读不出（mock OCR 返回空 → progress None）
    t2 = StarTowerTask()
    t2._stars_path = os.path.join(tmp_path, "noprog.json")
    d2 = Dev("127.0.0.1:16416")
    t2._bind_stars(d2)
    t2._stars["雪原药草师塔"] = dict(base)
    t2._meta["雪原药草师塔"] = dict(meta_ok)
    d2.cap = lambda: img_noprog
    t2._classify = lambda im, its=None: "map"
    t2._ocr = lambda im, box=None, scale=1.0: (
        [] if box else [{"text": "雪原药草师塔", "cx": 0.06, "cy": 0.105}])
    calls2 = []
    t2._scan_tower = lambda dev, log: (calls2.append(1), {
        "tower": "雪原药草师塔", "cand": None, "all_cands": [], "nodes": {},
        "floor200": None, "at_top": True})[1]
    t2._pick_tower_info(d2, lambda s: None, False)
    assert calls2, "进度读不出应兜底全扫"


def test_record_candidate_invalid_marks_skip_and_corrects(tmp_path):
    """记录候选复核为 full/locked → 不点、加入 skip、map full 时升级记录。"""
    t = StarTowerTask()
    t._stars_path = os.path.join(tmp_path, "star_tower_stars.json")
    d = Dev("127.0.0.1:16416")
    t._bind_stars(d)
    t._stars["雪原药草师塔"] = {"76": 1}
    t._goto_tower = lambda dev, log, want: True
    d.cap = lambda: np.zeros((10, 10, 3), dtype=np.uint8)
    t._classify = lambda im, its=None: "map"
    t._save_stars = lambda: True
    c = {"floor": 76, "cx": 0.2, "cy": 0.2, "tower": "雪原药草师塔",
         "state": "open", "gold": 1, "dark": 0, "from_record": True}
    t._scan_nodes = lambda im, its=None: (
        "雪原药草师塔", [{"floor": 76, "cx": 0.2, "cy": 0.5, "tower": "雪原药草师塔",
                        "state": "full", "gold": 3, "dark": 0}])
    logs = []
    assert t._relocate_target(d, logs.append, dict(c), "雪原药草师塔") is None
    assert ("雪原药草师塔", 76) in t._skip_targets
    assert t._stars["雪原药草师塔"]["76"] == 3, "预览/地图 full 应把记录升级到 3 星"
    assert any("记录候选复核状态 full" in s for s in logs), logs

    t._skip_targets.clear()
    t._scan_nodes = lambda im, its=None: (
        "雪原药草师塔", [{"floor": 76, "cx": 0.2, "cy": 0.5, "tower": "雪原药草师塔",
                        "state": "locked", "gold": 0, "dark": 0}])
    assert t._relocate_target(d, logs.append, dict(c), "雪原药草师塔") is None
    assert ("雪原药草师塔", 76) in t._skip_targets


def test_meta_progress_change_marks_stale_and_scan_clears(tmp_path):
    t = StarTowerTask()
    t._stars_path = os.path.join(tmp_path, "meta_case", "star_tower_stars.json")
    d = Dev("127.0.0.1:16416")
    t._bind_stars(d)
    t._meta_record_progress("铁匠塔", {"raw": "57/60", "cur": 57, "total": 60, "full": False})
    m = t._meta["铁匠塔"]
    assert m["cur"] == 57 and not m.get("stale")
    t._meta_record_progress("铁匠塔", {"raw": "60/60", "cur": 60, "total": 60, "full": True})
    assert m["stale"] is True and m["full"] is True, m
    t._meta_mark_scanned("铁匠塔")
    assert m["stale"] is False and m["scan_ts"] > 0
    data = json.load(open(t._meta_file(), encoding="utf-8"))
    assert data["127.0.0.1:16416"]["铁匠塔"]["progress"] == "60/60"


def test_treasure_template_scrolls_to_bottom_before_fallback():
    """第三个宝物（紫闹钟）在第二页：模板必须先滑到底找，全页没中才逐格点开。"""
    t = StarTowerTask()
    p1 = _img("fixtures_treasure_page1.png")
    p2 = _img("fixtures_treasure_page2.png")
    assert t._treasure_name_hit is not None
    t._treasure_name_hit = lambda im, n: True

    class TDev(Dev):
        def __init__(self):
            super().__init__()
            self.frames = [p1, p2]
            self.i = 0

        def cap(self):
            return self.frames[min(self.i, len(self.frames) - 1)]

        def swipe(self, x1, y1, x2, y2, ms=400):
            super().swipe(x1, y1, x2, y2, ms)
            if y1 > y2:      # 向上滑才是翻到下一页；「回到顶部」不换页
                self.i += 1

    d = TDev()
    got = t._find_visible_treasure(d, "做梦熊熊果冻的闪烁果冻钟表", print)
    assert got is not None, "第二页的紫闹钟模板没找到"
    assert not any("宝物格子" in s for _, _, s in d.taps), \
        "模板还没滑到底就回退逐格点开了：%r" % d.taps
    assert any(y1 > y2 for y1, y2 in d.swipes), "没有往上滑到下一页找模板"
    assert any(t[2].startswith("模板:treasure_clock") for t in d.taps), d.taps

    # 反向验证：整列表都没有的宝物才允许回退逐格点开
    t._treasure_name_hit = lambda im, n: False
    d2 = TDev()
    d2.frames = [p1, p1]
    assert t._find_visible_treasure(d2, "做梦熊熊果冻的闪烁果冻钟表", lambda m: None) is None
    assert any("宝物格子" in s for _, _, s in d2.taps), "全页没中却没有回退逐格"


def test_bounty_settle_timeout_room():
    """悬赏等结算超时必须大于 210 秒（实机战斗约 3 分 15 秒）。"""
    src = open(os.path.join(ROOT, "app", "tasks", "bounty.py"), encoding="utf-8").read()
    tree = ast.parse(src)
    vals = [n.args[1].value for n in ast.walk(tree)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and n.func.attr == "_wait_settle" and len(n.args) >= 2
            and isinstance(n.args[1], ast.Constant)]
    assert vals and max(vals) > 210, "等结算超时仍偏紧：%r" % vals


if __name__ == "__main__":
    import tempfile
    import traceback
    ok = 0
    tests = [test_treasure_template_scrolls_to_bottom_before_fallback,
             test_bounty_settle_timeout_room,
             test_read_progress_from_real_screenshots]
    tmp_tests = [test_stars_per_account_and_all_full,
                 test_all_full_tower_skips_scan,
                 test_detail_stars_and_multi_instance_merge,
                 test_relocate_target_never_clicks_stale_coords,
                 test_star_state_multi_offset_finds_three_gold,
                 test_map_stars_never_downgrade_and_detail_overrides,
                 test_recorded_three_star_not_reselected_as_candidate,
                 test_full_tower_200_farm_clicks_and_allows_full,
                 test_progress_100_skips_scan_and_farms_200,
                 test_record_candidates_pick_without_scan,
                 test_record_fallback_scan_scenarios,
                 test_record_candidate_invalid_marks_skip_and_corrects,
                 test_meta_progress_change_marks_stale_and_scan_clears,
                 test_200_dark_stars_recognized_as_open,
                 test_progress_57_60_directly_picks_200]
    for fn in tests:
        try:
            fn()
            print("[PASS]", fn.__name__)
            ok += 1
        except Exception:
            print("[FAIL]", fn.__name__)
            traceback.print_exc()
    with tempfile.TemporaryDirectory() as tmp:
        for fn in tmp_tests:
            try:
                fn(tmp)
                print("[PASS]", fn.__name__)
                ok += 1
            except Exception:
                print("[FAIL]", fn.__name__)
                traceback.print_exc()
    print("通过 %d/%d" % (ok, len(tests) + len(tmp_tests)))
    sys.exit(0 if ok == len(tests) + len(tmp_tests) else 1)
