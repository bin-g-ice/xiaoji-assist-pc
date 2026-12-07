# 开发说明（小鸡辅助 PC版）

## 架构

```
main.py                 PySide6 入口
app/
  config.py             实例配置 data/config.json、每日状态 DailyState、TASK_ORDER
  core/
    paths.py            源码/exe 路径（res 随包、data 在 exe 旁）
    adb.py              多实例 adb：截图(PNG→RAW 回退)/tap/swipe/back/am/pidof/pull/push
    mumusdk.py          MuMu 共享内存截图（external_renderer_ipc.dll，约 20ms/帧，
                        窗口隐藏可用；按 serial 端口反查实例索引，失败回退 adb）
    device.py           设备上下文：截图缓存（SDK 优先→adb）、带证据提示的 tap、
                        失败截图(300张/设备限流)
    vision.py           OpenCV：find_tpl / find_tpl_pos / find_tpl_all（缩放 min(w,h)/1080
                        + NMS 60%）、greenness/green_pixels/bright_text/box_bright/
                        color_point/blue_button/yellow_button/gb_sum/red_ratio/
                        load_full/chroma/center_bright、中文路径 imread/imwrite
    ocr.py              RapidOCR：read_text(img, box, scale) → items(text/score/归一化中心)
    nav.py              in_main / tap_continue / settle_done / back_to_main / find_x /
                        close_any / tap_kingdom_event / tap_activity_entry / tap_cookie_event /
                        is_plaza / dismiss_exit_dialog / tap_story / dismiss_net_dialog /
                        settle_into_game / download_data_dialog / find_start
                        （登录页：公告 X → 下载数据 → 点击开始 → 主界面）
    cooldown.py         冷却库（移植 lib/冷却.js）：按设备 cd_<serial>.json
    settings.py         data/settings.json（dev_mode / keep_stock / wish_stop_done /
                        pass_choice / bounty_buy / bounty_level）
    gamecfg.py          res/game.json（由手机版 res/config.json 同步）
    runner.py           每实例线程：任务顺序执行、daily 标记、失败截图、日志队列；
                         空闲/广场驻留播报最近任务倒计时（idle_next + idle_countdown_text）
  tasks/                一任务一文件，REGISTRY 注册
  ui/main_window.py     多开卡片面板 + 设置对话框 + 系统托盘（关窗后台、不占任务栏）
res/                    221 个模板 png + game.json
data/                   运行数据（config/state/cd/fails/settings）
```

## 移植映射（手机版 JS → PC py）

| APK 功能 | PC 模块 | 关键继承点 |
|---|---|---|
| lib/识别.js | core/vision.py + core/ocr.py | 模板缩放/NMS/绿度语义一致 |
| lib/导航.js | core/nav.py | backToMain 收敛、点击继续、关闭 X、登录页下载数据/点击开始 |
| 主.js settleIntoGame | core/nav.py settle_into_game | 20+ 轮：公告 X → 结算层 → 下载弹窗 → 点击开始 → 主界面 |
| lib/冷却.js | core/cooldown.py | 时间解析/放大帧修正/pickTimer |
| 免费奖励.js | tasks/free_reward.py | 双模板 tab、绿度+倒计时判已领 |
| 生产.js | tasks/production.py | 王国生产总览 tab、一次填满模板 |
| 研究室.js | tasks/lab.py | 确认面板四判据、队列空不存图 |
| 好友礼物.js | tasks/friend_gift.py | 早上 5 点换日、双模板+绿度+双帧确认 |
| 海上贸易.js | tasks/trade.py | 码头/载货量条 gbSum、装船唯一消耗点 |
| 沙滩交易所.js / 贝艺廊.js | tasks/shop_collect.py | 逐格点详情、OCR 名称、110x110 图标裁剪、图标指纹去重、勾选购买 |
| 大骚动.js | tasks/chaos.py | 蓝钮行带扫描、紫怪/星徽/中央落点 |
| 相约之亭.js | tasks/pavilion.py | 卡面多模板、邀约旅行页、孵化只点一次 |
| 热气球.js | tasks/balloon.py | 只点右上 X、蓝按钮兜底、次数用完 8h 冷却 |
| 列车.js | tasks/train.py | 绿勾 NMS 找缺货、多皮肤车头/用券模板、详情页用券、抵达时间按行严格解析 |
| 许愿树.js | tasks/wish.py + digit_tpl.py | 中性白、连通域、frag 斜杠拼合、24x28 IoU、OCR 4 倍兜底 |
| 每日悬赏.js | tasks/bounty.py | 勾选框区域过滤+三档偏移、详情页三关法、入场券弹窗 |
| 竞技场.js | tasks/arena.py | 门票 OCR+字形兜底、VS 判据、暂停继续已删只等结算、升段页双模板 |
| 矿山.js | tasks/mine.py | 停止勘查亮蓝图色、点击完成多模板、顶部倒计时一次读全 |
| 王国通行证.js | tasks/pass_task.py | 三选一固定点、页签 OCR+兜底、绿度复核 |

## 时间解析（易错点）

游戏里的倒计时都是固定 6 位 `HH:MM:SS`，但 OCR 经常丢位，**缺位不能猜**：

- **列车抵达时间**（`train._parse_train_time`）：只认带「抵达时间」标签的行；
  6 位直接按 `HHMMSS`；只读到两段时 `a ≤ 12` 才按 `HH:MM`（丢秒段，误差 <1 分钟），
  `a > 12` 直接作废 —— 不按 `MM:SS` 猜成几十分钟。
- **2 位数字不解析**（`43` 不等于 43 分钟）。猜出来的值会让这行被当成「已读到」，
  连行级放大重读都被跳过，真实值永远读不出来。
- 整屏和放大两路**各自按行解析**，同一行取较大（压掉「丢段变小」的误读），
  行间取最早。不要把两路结果拼在一起再取最小。
- 带千分位逗号的（`62,018`）是价格，直接返回 0。

回归测试：`.venv/Scripts/python.exe tools/test_train_time.py`

## 海上贸易：入口循环不能「多跑一轮」（易错点）

`trade.run()` 进贸易中心的重试循环，APK 版写的是
`for (var attempt = 0; attempt < 2 && !ok; attempt++)`，PC 移植时写成
`for attempt in range(2)`，**丢了 `&& !ok`**。后果：

1. 第一次已经成功进了贸易中心，`ok=True`；
2. 循环不 break，第二轮站在**贸易中心界面里**找「王国活动」入口 → 找不到；
3. 走 `nav.back_to_main` 把刚进好的界面退掉（日志里表现为「没认出「王国活动」入口，跳过」
   紧跟「点击画面继续」「认不出当前界面 → 按返回键」）；
4. `ok` 还是 True，于是继续在主界面上按固定坐标点码头 `(0.095, 0.237/0.347/0.450)`，
   `gbSum` 读到 438 这种假载货量 → 判「载货量条已满」，`chroma` 读到 0 → 判「船已出航」；
5. 结果 `本轮装船 0/2`，`_wait_trade` 等不到贸易中心 → 「跳过商店采集」，
   最后排 1 小时冷却。整条链路一步都没真跑到。

修法：循环开头 `if ok: break`。2026-12-05 00:40 实测修复后一次进中心、三码头全扫、
三船同时出航（抵达时间相差 5 秒内），交易所采集 19 件。

**判读依据（实机确认）**：船在航时中间木牌显示「抵达时间 HH:MM:SS」，没有载货量条，
「自动装船」按钮灰（chroma=0），底部仍有「请选择要装船的货品」——所以
「OCR 命中抵达时间」判已出航是对的，但**必须确认人在贸易中心**（`_in_trade`），
否则主界面的任意绿蓝色块都会骗过 `gbSum`。

## 每日悬赏：等结算不能盲点（易错点）

`bounty._wait_settle` 每 3 秒点一次画面中部 `(0.50, 0.40)` 是无条件兜底，**必须先认界面**：

- **准备页优先**：`bounty_fight_btn.png` 模板（右下 `[0.78,0.85,1.0,0.99]`，实测 1.000）
  或 OCR「战斗开始 / 准备战斗」命中 → 点它继续等结算。准备页的 `(0.50,0.40)` 是推荐阵容的
  饼干头像，盲点会反复打开「饼干详情」→ 关掉 → 再点，90 秒死循环。
- 连点 3 次「战斗开始」仍不进战斗 → 收手返回 `None`，不再乱点。
- 本次等结算里点开过详情（`detail_hit > 0`）→ 不再盲点，改走 `_start_fight()` 重开；
  盲点累计 4 次没出现结算按钮 → 退出。
- **准备页的「离开」不能当结算「离开」**：准备页右下角也有「离开」，所以准备页识别
  必须排在 `_settle_buttons` 之前。
- 买票回准备页后按钮叫**「战斗开始」**，只判断「准备战斗」会漏 → 以为已开打，回 `_wait_settle` 干等。


## 安全机制（PC 简版）

- `dev.tap(x, y, src)`：`src` 记录证据来源（模板:/OCR:/图色:）。无 src 且附近 2 秒内
  无证据时仅提示不拦截（`strict_tap` 可开启硬拒）。
- `save_fail_shot(tag)`：同 tag 5 分钟限流，每设备目录最多 300 张自动清理。
- 任务异常只影响本实例本轮，runner 继续下一任务。

## 已知未移植（后续）

矿山战斗与洋菜冻、梦幻繁星岛、刷图·世界探险、广场挂机。
