# 小鸡辅助 PC 版 · 开发手册与全部规范

> **唯一真源（Single Source of Truth）**：本文件是开发规范、架构、流程、坑位与交接的总入口。
> **硬性约定：每一次开发/修复/发版都必须同步更新本手册与 `WORKLOG.md`**，这样换模型、换设备、换人都能直接接着做。
> 任何 AI 编码代理进入本仓库，先读根目录 `AGENTS.md`，再读本文件。

当前版本：**1.5.65**（版本号唯一真源：`app/version.py`）
源码仓库：`https://github.com/bin-g-ice/xiaoji-assist-pc.git`
主运行目录：`D:\小鸡辅助`
唯一实机验证实例：**`饼干人2 = 127.0.0.1:16416`**（另有 16448、16449 用于日常运行；测试一律在 16416 做）

---

## 0. 换模型 / 接手者 5 分钟上手

按顺序读，不要跳：

1. `AGENTS.md` —— 强制规则与每次开发必做清单
2. 本文件 `DEVELOPMENT.md` —— 架构、规范、业务规则、坑位
3. `WORKLOG.md` —— 按时间倒序的每轮变更记录（目前到第 38 节）
4. `README.md` —— 面板功能、已移植任务、用户侧发版流程
5. `res/update.json` —— 在线更新源与 CDN 地址

接手后第一条命令（跑全套回归，确认基线没坏）：

```bash
cd /d/小鸡辅助/小鸡辅助-PC
for f in tests/test_*.py; do ./.venv/Scripts/python.exe "$f" || echo "FAIL $f"; done
```

常用诊断：

```bash
adb devices                                   # 实例在线状态
./.venv/Scripts/python.exe -c "from app.core.mumusdk import find_install; print(find_install(refresh=True))"
```

---

## 1. 目录与文件规范

### 1.1 运行目录 `D:\小鸡辅助`（顶层只允许这些）

| 项 | 性质 | 规则 |
|---|---|---|
| `小鸡辅助.exe`、`_internal`、`data`、`installed.txt`、`调试` | 运行时 | 绝不移动、绝不误删；`data/` 含账号/配置/冷却/日志，绝不入库 |
| `小鸡辅助-PC` | 源码仓库 | 唯一开发工作区 |
| `小鸡辅助-APK`、`开发文档`、`手机版文档`、`手机版skill`、`_参考运行数据` | 参考资料 | 保持不动 |
| `_开发归档` | 开发产物 | **只留最新版本**；旧版本不保留，见 1.3 |

### 1.2 仓库内部

```
main.py                 PySide6 入口
app/
  config.py             实例配置 data/config.json、DailyState、TASK_ORDER
  version.py            APP_VERSION / APP_CHANNEL / APP_NAME（版本唯一真源）
  core/
    paths.py            源码/exe 路径（res 随包、data 在 exe 旁）
    adb.py              多实例 adb：截图(PNG→RAW 回退)/tap/swipe/back/am/pidof/pull/push
    mumusdk.py          MuMu 共享内存截图（external_renderer_ipc.dll，约 20ms/帧，窗口隐藏可用）
    mumuwindow.py       MuMu 顶层窗口枚举/隐身显隐（MuMuNxDevice.exe / MuMuPlayer.exe）
    guard.py            完整性校验与清单写入
    device.py           设备上下文：截图缓存、带证据提示的 tap、失败截图与指纹去重
    vision.py           OpenCV：find_tpl/find_tpl_pos/find_tpl_all、绿度/色块/中文路径读写
    ocr.py              RapidOCR：read_text(img, box, scale) → items(text/score/归一化中心)
    nav.py              界面分类 _classify、安全闸 _gtap/_gswipe、返回主界面、弹窗 X、结算
    cooldown.py         冷却库 data/cd_<serial>.json
    settings.py         data/settings.json
    gamecfg.py          res/game.json
    runner.py           每实例线程：任务顺序、daily 标记、定时重启、日志队列
  tasks/                一任务一文件，REGISTRY 注册
  ui/main_window.py     多开卡片面板 + 设置 + 系统托盘 + 预览重连
res/                    模板 png + game.json + ADBKeyboard.apk（必须入库）
data/                   运行数据（不入库）
tests/                  回归脚本（独立可执行，不用 pytest）
tools/                  make_release.py、tidy_dev.py、各类探针脚本
installer/              build_installer.py、installer_main.py、assets
```

### 1.3 归档规范：只留最新版（2026-12-22 起强制执行）

- 整理脚本：`tools/tidy_dev.py`，用法 `./.venv/Scripts/python.exe tools/tidy_dev.py`，可先加 `--dry-run` 预演。
- `KEEP` 保护运行时与源码根目录；日志/截图/脚本按时间保留（排错证据）。
- `_开发归档/{构建产物,旧版本,混淆缓存,仓库旧产物}` **只保留最新版本/每类最新一份**；旧版本一律送 Windows 回收站（`SHFileOperationW`，可恢复），不再长期堆在归档里。
- `release/out` 里非当前版本的发布包直接清理（与 `make_release.py` 的清理策略一致），不再移入归档。
- 整理结果追加写入 `_开发归档/整理清单.txt`，包含移动与清理明细。
- `.gitignore` 已忽略 `/_obf_*/`、`/_build_*/`、`dist_*/`、`release/out/`、`installer/payload/`、临时探针文件等；**新产物不要入库**。

---

## 2. 开发环境与命令规范

```bash
cd /d/小鸡辅助/小鸡辅助-PC

# 启动面板
./.venv/Scripts/python.exe main.py

# 打包主程序（默认 PyArmor 混淆；XJ_NO_OBF=1 可跳过；XJ_DISTPATH 指定输出；XJ_OBF_ROOT 指定混淆缓存）
./.venv/Scripts/python.exe build_exe.py

# 生成发布包 / version.json / 增量包 / 补丁（上传需 GITHUB_TOKEN 环境变量）
./.venv/Scripts/python.exe tools/make_release.py --dist "<打包目录>" --base "<上一版目录>" --base-version <旧版本> --upload

# 构建桌面安装器（XJ_PAYLOAD 指定本次 payload；输出到桌面）
XJ_PAYLOAD="<打包目录>/小鸡辅助" ./.venv/Scripts/python.exe installer/build_installer.py

# 本地覆盖更新运行时（保留 data/installed.txt/调试/日志）
# 停旧进程 → 备份旧 exe → 复制新 exe + _internal 覆盖 D:\小鸡辅助

# 目录整理（只留最新）
./.venv/Scripts/python.exe tools/tidy_dev.py
```

**构建防坑**：`build_exe.py` 的旧混淆树用 `_retire_old_obf()` 只归档/改名不删除（`shutil.rmtree` 会触发安全删除拦截）；PyInstaller 输出被占用时用 `XJ_DISTPATH` 输出到全新目录；PyArmor 试用版不支持递归混淆整个包，逐文件混淆且空 `__init__.py` 原样复制。

---

## 3. 核心识别与安全规范（不可破坏）

1. **安全闸 `_gtap` / `_gswipe`（`app/core/nav.py`）**：点击/滑动前用 `_classify` 判定界面，只允许白名单状态动作；右上角货币栏禁止点击，避免点错资源。
2. **证据来源 `dev.tap(x, y, src)`**：`src` 写明 `模板:/OCR:/图色:`；无 src 且附近 2 秒无证据只提示不硬拦（`strict_tap` 可硬拒）。
3. **弹窗关闭：返回键优先**（2026-12-24 用户明确要求）：`close_any()` / `settle_into_game()` / `back_to_main()` 先 `dismiss_confirm_modal()`（居中无 X 确认弹窗点绿色「确认」），否则先 `dev.back()`；`back_to_main` 连续返回 2 次仍无效才尝试弹窗自己的 X，绝不反复点页面右上 X。历史教训：糖果擂台赛「排名变动」弹窗反复点 X 16 次关不掉，而返回键一次就能关。弹窗内 X 区域定义仍为 `MODAL_X_BOX = [0.62, 0.02, 0.84, 0.17]`，`find_x` 对弹窗内 X（模板分 ~0.93）优先于页面右上 X（~0.85）。居中弹窗 X 坐标定义仍见第 4 条。
4. **无 X 居中「确认」弹窗单独识别**（v1.5.43 / 2026-12-24 扩展）：`CONFIRM_MODAL_WORDS`（「已移动至仓库 / 请在仓库里确认 / 排名变动 / 排名变化 / 意想不到的问题 / 请再试试看 / 重启游戏再试」）+ `dismiss_confirm_modal()` 点绿色「确认」按钮，挂在 `tap_continue` / `settle_done` / `back_to_main` / `close_any` / `candy_arena._to_arena`。历史教训：王国通行证领奖「自选宝箱已移至仓库」卡死 2 分钟以上；糖果擂台赛排名变动弹窗盖在主界面上被误判 `ca_main` 点「挑战」。
   - **游戏异常提示弹窗**（v1.5.58）：原文「哎呀！似乎发生了意想不到的问题，请再试试看呢。如果问题依旧，请重启游戏再试一把。」+ 绿色「确认」@(0.50,0.703)，实机盖在蛋糕犬结算「游戏结果」页上。`nav.ERR_DLG_WORDS` 并入 `_net_dialog_scan`（`net_dialog_open` / `dismiss_net_dialog` 对所有调用点生效：back_to_main / settle_done / settle_into_game / dog_party / mine / star_tower 等），`in_main` / `in_main_fast` 经 `net_dialog_open` 自动排除；`dog_party._classify` 先判 `net_dialog_open` → 返回 `"popup"`（否则「离开」模板 0.97 仍命中会被当正常结算页、狂点被遮住的离开并虚增场次），`run()` 里 popup 分支点确认、连续 6 帧关不掉才存图停手。夹具 `tests/fixtures_err_popup.png`。
4. **失败截图降噪**：`save_fail_shot` 同 tag 5 分钟限流 + 画面指纹（32×18 灰度 blake2s）10 分钟内跨 tag 去重；日志仍逐条保留。正常空状态返回 `skip`，不存失败图。
5. **中文输入统一 `ADB_INPUT_B64`**：内置 `res/ADBKeyboard.apk`，`_ensure_adb_keyboard` 自动 `adb push` + `pm install -r` + `ime enable` + `ime set`；输入法不可用时直接 `return False` 放弃自动配阵容，绝不空输入乱点。
6. **OCR 容错**：允许的错字/变体要显式容错（如「唐果擂台赛」→糖果擂台赛），但标签类要用精确匹配排除锁提示（裂隙 `_find_tab` 排除「通过/解锁/通关/需要/完成/开启」）。
7. **任务隔离**：单任务异常只影响本实例本轮；固定阵容配置失败时取消开战，不用错误阵容硬打。
8. **测试实例纪律**：实机测试只在 `饼干人2 = 127.0.0.1:16416` 做，避免干扰其他账号运行。
9. **多点冗余识别方法论（2026-12-22 用户明确要求写进规范，所有新识别逻辑照此执行）**：
   - **OCR 标签宽松匹配**：相邻文字可能粘进同一行（实测「雷电偃月刀塔第139层雪原药草师塔」），用前缀宽松正则 + 层数范围校验，不能因尾部多字就丢掉整节点。
   - **多点横向偏移**：中心优先，再试 `-55/+55/-110/+110`（1920 基准 px），按 `full > open > locked` 取最优、同态取星数最大；避免 OCR 中心偏移导致误判 `locked` 而一直上滑。
   - **严格/宽松两级阈值**：先用严格档（高对比），找不到再用宽松档（低对比塔）；宽松档必须补「绝对灰度 < 115 且局部差分均值 ≥ 7」质量过滤，挡掉羊皮纸装饰星/背景纹样。
   - **HUD 排除带**：星区 ROI 顶部 `y0 < 0.09h` 直接判 `unknown`，等滑到屏幕中间再判，绝不把顶部货币栏当星。
   - **进关前二次复核**：地图粗判之外，在关卡预览/详情页再数一次左侧大金星（`STAR_DETAIL_BOX`）；3 金星=已完成直接退回并记 `_full_seen`，2/1/0 金星才允许开战。
   - **每加一条识别规则必须留真实过程截图 fixture 和回归测试**，且至少在 3 类画面（满星 / 缺星 / 锁定）上验证不误判。
10. **截图方向守卫（`device.py::normalize_frame`）**：模拟器重启后可能返回旋转 90° 的 1080×1920 竖屏帧；`Device.cap()` 统一入口检测 `h>w` 时 `ROTATE_90_COUNTERCLOCKWISE` 旋正为横屏，保证模板/OCR/tap 坐标系一致。日志限频并计数 `frame_rotated_streak`。方向由实机竖屏夹具锁死，勿改成顺时针。
11. **`_settle` 未知画面熔断（`runner.py`）**：`_settle` 连续 3 次认不出主界面且非 gate/kicked 时设 `_settle_block="unknown"` 并进问题收集，主循环暂停本轮 60 秒不放行任务，连续 3 轮重启游戏自愈。历史教训：04:06~06:00 竖屏帧下放行 24 个任务，四个任务空转 25 分钟全失败。
12. **任务明细与轮询倒计时（`progress.py` / `runner.py`）**：`TaskProgress(serial)` 按账号写 `data/progress_<serial>.json`，runner 在任务执行期收集本轮日志，`extract_detail()` 提取成果行（如「邮箱领取「魔法粉末」」）后 `record()`；`task_due_map()` 与 `_task_due` 同源为 UI 提供每项倒计时。UI 任务页与账号页任务配置小窗共用 `_refresh_task_progress()`，**两处都要显示完成情况/明细与倒计时**，改动时同步检查。
13. **小狗邮箱 3 次机会（`plaza.py::pick_mail_offer`）**：两小时一刷，但一天最多领 3 次，满后当天进不去邮箱小狗。**只领玩家物品库勾选的礼物**（勾选顺序=优先级），未命中的不领、留次数等下个窗口；`is_last_mail_window()`（21:40–21:59 = 22:00 轮次）且今日 < 3 次时不挑，随便领一个把次数用掉。决策逻辑必须是纯函数并由 `tests/test_mail_progress.py` 锁死；`mail_got` 与 `mail_got_items` 按天存 `plaza_state_<serial>.json`。

---

## 4. 核心业务规则速查

### 4.1 星星塔（`app/tasks/star_tower.py`）

四座塔：`雪原药草师塔` / `铁匠塔` / `月遮塔` / `雷电偃月刀塔`。宝物统一三件；铁匠塔用「宁静黑盐」（不是宁静盐）。

- 节点 OCR：`LABEL_RE` / `LABEL_LOOSE_RE` 解析 `{"tower","floor","cx","cy"}`，按塔名 + 层数查 `LINEUP`。
- 星级判定（多点偏移 + 严格/宽松两级，HSV 金色连通域 + 局部灰度背景差分 + 质量过滤）：
  - 头顶无星 → `locked`（未开启关卡，排除，先打开已开放的关卡）
  - 有星但不足 3 金星（最右星没亮 / 三暗星新关）→ `open`（重打）
  - 3 金星 → `full`（跳过）
  - 进预览页后再用 `_detail_gold_stars` 复核左侧大金星：3 金星=已完成不点「准备战斗」，2/1/0 金星可打；已复核满星的 `(塔,层)` 记入 `_full_seen`，本轮不再点。
- 扫描策略：每塔先滑到底部，再从下往上逐屏扫描；同屏多个未满星节点选最低层；`NODE_CY_BAND = (0.225, 0.92)`（0.86 会漏掉底部 `cy≈0.88` 节点导致反复切塔）；**整塔扫完才切塔**。
- 滑动提速（2026-12-24）：`_map_scroll` 用 `pre_its/pre_state` + `self._last_map_its/_last_map_state` 按帧复用 OCR（每屏仅 1 次全屏 OCR，旧版 4 次）；滑动后 0.22s 轮询「画面已移动且停稳」即返回，不再固定睡 1.1/1.5s；`_gswipe` 安全闸与补滑校验保留。
- 每账号星级记录（2026-12-24）：`data/star_tower_stars.json` 按 serial 分键保存 塔→层→星数（0/1/2/3，locked 不记），扫描时逐屏记录、结束统一落盘（与旧 `star_tower_state.json` 的 failed/200 并存）。`_tower_is_all_full`（200 层 3 星且已记录层全 3 星、≥10 层）→ `_scan_to_200_fast` 直接滑到顶刷 200，不逐屏找补星；未通关时同级优先更高层新关（打最新的）。
- 宝物模板查找顺序（2026-12-24）：`_find_visible_treasure` 先回到列表顶部、逐页往上滑到底找 `res/treasure_{whistle,book,clock}.png`，全列表都没命中才回退逐格点开读名字（紫闹钟在第二页，模板分 1.00）。
- 通关到 200 层后重复刷每个关卡的 200 层；月遮塔 200 层特殊：两套阵容 `YZ200_LINEUPS`，第一场打完离开后重新进入，第二场用阵容 2；其他 200 都通了要优先看这个塔有没有通，回来打两次。
- 自动配阵容：进队伍设定页先点「全部解除」→ 宝物弹窗**只开一次**、一次装好三件再退出 → 复制粘贴名字搜饼干 → 固定阵容配置成功后**跳过 `_apply_synergy`**（不再套推荐共鸣）。
- 宝物选择（v1.5.43）：三件固定宝物用 `res/treasure_{whistle,book,clock}.png` 图标模板在右侧列表直接匹配（`TREASURE_GRID_BOX`，阈值 0.78），命中后点一下 + 左侧名字复核即可；模板没命中才回退 4×4 逐格点开读名字。实测模板在当前页命中 1.00，不在当前页不会误命中。
- 饼干名以 `LINEUP` 为准，已按用户纠正：月遮 13 层用「淘气饼干」，雷电偃月刀塔 31/55/93/128/158/194 层用全名「薄荷巧克力饼干」。`COOKIE_ALIAS` 仅保留原映射，不要擅自加「XX 相关」模糊匹配。

### 4.2 隐身窗口与连接（`mumuwindow.py` / `main_window.py`）

- `_INSTANCE_EXE = ("mumunxdevice.exe", "mumuplayer.exe")`；`_wait_connect` 每轮重读 `ghost_window`，避免中途关闭隐身后仍被后台反复隐藏。
- `_instance_hwnd`：`window_for_serial(..., refresh=True)` + 实例名→窗口标题兜底；**窗口标题必须与实例名严格相等**（「饼干人」≠「饼干人2」，不能子串放行），不符时拒绝复用，改调用 `mumusdk.show_window(serial)` → `mumu-cli control -v <idx> show_window` 按索引准确唤出隐藏实例的窗口。
- 显示前先 `SW_RESTORE` 再 `SW_SHOWNOACTIVATE`，并 `SetWindowPos(HWND_TOP)` + `BringWindowToTop` 置顶（不抢键盘焦点），否则窗口仍压在管理器/面板下面看起来「切不出来」。
- 预览截图失败先查 `adb.online()`：在线显示「ADB 已连接，画面截取失败，正在重试」；离线时限频补 `adb connect`（10 秒一次）。
- 没选中账号点「显示」自动挑在线实例，不把开关弹回「隐身窗口 · 开」。
- `_ghost_scope_hwnds` 只收「本程序配置的实例、且窗口标题去空白后与实例名严格相等」的窗口；`mumusdk._window_by_name` 不做 `name in title` 子串兜底（「饼干人 3」「饼干人2」≠「饼干人」），否则会误隐藏用户自建实例（v1.5.79）。

### 4.3 定时重启（`mumusdk.py` / `runner.py`）

- `find_install()` 候选含 `D:\MuMu Player 12` 等常见路径，`_from_process()` 认 `mumunxmain/mumuremoteservice/mumunxservice`，`_from_drives()` 扫各盘根目录兜底。
- `_scheduled_restart()` 失败最多 3 次；第 3 次放弃本轮、恢复「运行中」、`_boot_at` 推后 1 小时，避免无限 2 分钟重试卡死。

### 4.4 其他任务要点

- 糖果擂台赛：`_find_card_title` 容错「唐果擂台赛」、左缘半露卡片先右滑拖入；找不到卡片返回 `"not_found"`，不误标今日完成；只打最上排「战斗」。
- 裂隙守护者：`_find_tab` 精确匹配「困难模式」「普通模式」，避开解锁提示。
- **蛋糕犬大集合（v1.5.45）**：新赛季活动，每天 **10:00–12:00、22:00–24:00** 各开放 2 小时（未开放点卡片只进广场、不走小游戏）。
  - 流程：冒险 → 全新模式 → 「蛋糕犬大集合」卡片 → 自动走过去 → 小游戏选择页点左边「蛋糕犬大集合」→ 活动页 →「游戏开始」(-1 票) → 匹配（正在搜寻…）→ 游戏内挂机 → 结算页「离开」→ 回活动页循环清票；票 0 / 绿色按钮消失即当日完成。
  - 调度：`Task.in_priority_window()` / `next_priority_at()` 钩子；`runner._task_due` 窗口内返回 0（立即到点），窗口外提前到下一个开放时刻；主循环 `run_order` 把窗口内任务排最前；`Task.defer_until` + `runner` 的 defer 分支把「窗口外跳过」记为约到下次而不算失败（不存失败图、不进 10 分钟重试）。
  - 模板：`res/dog_party_{card,select,start,title,matching,leave}.png`（8 张实机截图矩阵实测：每个模板只在自己那张 1.000，其余 0.000）。
  - 跨 0 点清票：新一天票已重置→不写今日完成，约到 10:00 再来；`MAX_GAMES=8` 防死循环。
- 矿山：点战斗入口后无面板且仍在矿山主界面 = 空状态返回 `skip`；矿车强化时若上方有「点击完成」结算层先 `nav.tap_continue` 再找 X。
- **设备掉线与区域地图（v1.5.46，2026-12-23 运行日志）**：
  - `nav.back_to_main`：新增 `world_map_btn(img)`（OCR 命中「世界地图/大陆探险日志」且右下有「前往王国」）→ 直接点「前往王国」，不再记认不出按返回（活动结束/竞技场退出常落在这里，每次白耗 20~30s）；未知分支发现 `front_pkg != GAME_PKG`（模拟器重启后停在安卓桌面）→ `dev.ensure_game()` 拉起游戏；标题页「点击开始」点过后 15 秒内只等不再连点。
  - `Device.cap()`：`cap_fail_streak` 计数，连续截图失败只打第一行 + 每 10 次一行，并退避（0.35s/次，上限 2s）；恢复时打一行「截图已恢复」。
  - `InstanceRunner`：`_device_lost()`（`cap_fail_streak>=5` 或 adb 不在线）+ `_recover_device(max_wait=180)`：等 adb 上线 → 必要时 `mumusdk.ensure_instance_running` → 等截图 → `ensure_game` → `back_to_main`。任务开始前掉线先恢复；任务跑到一半掉线（且非 defer）→ 恢复后**重跑本任务一次**，不算失败、不进 10 分钟重试。
- **每日悬赏（v1.5.46）**：
  - 入场券：使用后游戏直接开打（不再回准备页）→ `_ticket_popup_act` 之后用 `_in_fight_or_settle()`（战斗倒计时/自动/胜利失败横幅/结算按钮）确认，是则直接等结算；`_start_fight` 的「再点一次准备战斗」前也先判一次。`_in_battle` 倒计时区域补左上 `[0,0,0.16,0.14]`（实机计时在左上 00:31.07）。
  - 单轮预算：设置 `bounty_max_fights`（默认 6 场）/ `bounty_max_minutes`（默认 7 分钟），0=不限；面板「单轮最多打 / 单轮时间上限」。到点收工，剩余票下次再打，避免一场接一场把后面任务全挤掉。
  - 配料弹窗「今日不再显示」：先看原位是否已勾（5 个偏移任一绿度≥12），未勾再用 0.048/0.038/0.058/0.068/0.030 五个偏移勾选。
- **王国竞技场（v1.5.46）**：胜负计数不再依赖 `battle_seen`——只要 `_on_settle` 为真且本场未记，就读横幅 `_record_result`（读不出不猜）；`_leave_arena` 退到区域地图时直接点「前往王国」。
- **许愿树（v1.5.46）**：`_refresh` 模板阈值 0.78→0.85；点后等 1.1s 看是否进入刷新倒计时（`_slot_waits` 含该槽或绿键消失），没生效补点一次。
- **小狗邮箱（2026-12-24，每天 3 次机会）**：窗口为偶数整点前 20 分钟（21:40–21:59 = 22:00 轮次），`plaza_state_<serial>.json` 按天维护 `mail_got` / `mail_got_items`；`mail_due()` 满 3 次返回 False，不再进广场邮箱。三选一走纯函数 `pick_mail_offer(names, prefs, got, forced)`：只领 `settings.shop_picks.mail_gift` 勾选的礼物（勾选顺序即优先级），未命中返回 `nopick` 作废本窗口不消耗次数；`forced`（22:00 轮次且没领满）时领第 0 张兜底。领取成功后累加次数并把「时间 + 礼物名」写进 `mail_got_items`，UI「今日完成情况」直接展示。
- **商店采集（v1.5.46）**：道具页（鹦鹉）按「本屏新增条目数」、贝艺廊按 `fresh_n`，连续 2 屏为 0 就判到底停止翻页（实机滑到底后还空扫 1~2 屏）。
- **研究室（v1.5.46）**：自动选择研究后仍提示「没有进行中的研究」时存 `lab_auto_empty` 现场图（同画面去重），便于排查材料不足。
- 热更新：`app/core/updater.py` 检查 GitHub latest release；**必须保证线上 Release 附件齐全（全量 zip + version.json + manifest + 增量 + 补丁）**，否则本地新版本不会提示更新。

### 4.5 全任务子功能开关与日常签到合并（v1.5.70）
- 唯一清单 `app/core/features.py`：新 key `feat_<分组>_<子项>` 按账号保存，复用 `anniv_* / bounty_buy / coin_buy`；功能名只写纯名称，括号说明放 `hint`；默认全部勾选（除特意要求不勾的项）。
- `app/tasks/daily_checkin.py`：合并赠送好友礼物 / 领取免费奖励 / 王国通行证 / 梦幻繁星岛，`daily=True, day_offset_hours=0`（0 点换日），子项成功独立记 `dc_*`，失败只重试失败项；`migrate_daily_checkin` 幂等迁移老配置（原未勾选的旧任务按账号关闭对应分组）。
- 详细配置页 `_add_subfeatures` 统一渲染全选/全不选/已启用计数/灰字提示；runner 邮箱旁路 `mail_due()` 也遵守开关。

### 4.6 守护之战（`app/tasks/guardian_battle.py`，v1.5.70）
- 入口：主界面 → 冒险 → 赛季 → 守护之战卡；战斗清单右侧滑到底看最高难度「进入」是否绿色解锁，点最下面「进入」。
- 法宝：按钮有红点才进，仅每天第一票检测；11 个属性在详细配置里逐项勾选（默认全部不勾，避免自动花金币），最高 +30 满级停，左侧列表滑动查找下一个勾选项；一项不勾则不进法宝界面。
- 队伍（v1.5.77 起，用户指定阵容手动配，**不要「快速上阵」**）：左下「队伍设置」→ 页签1 → 「全部解除」清空旧阵容 → 关掉遮挡弹窗（如「至少必须派出1个饼干」）→ 点宝物槽1 开「装备宝物」弹窗（一次开弹窗装 3 件：红哨子/红书/紫闹钟，用星星塔 `_find_visible_treasure`）→ 点「搜寻」→ 逐只清空输入框 → ADBKeyboard 输名字（`COOKIE_SEARCH={"火精灵饼干":"火精灵"}`，`COOKIES` 5 只）→ 回车 → 校验结果卡 `SEARCH_CARD_BOX=[0.07,0.78,0.25,1.0]` scale=1.5 有「等级/级」→ 点 `SEARCH_RESULT=(0.14,0.88)` 上阵（n/5 日志）→ 返回键一次退出搜寻态回准备页；在搜寻态读队伍区「N级」标签数 + 右上战力核对 5/5（`hit_n` 兜底）；每账号每赛季只配一次（`team_season` + `team_count`，5/5 才记），配不满下次重来。实机 16417 两次均 5/5、战力 6,604,425（火精灵 90 级 + 4 只 100 级 + 8/12/12 级三宝物）。
- 战斗：开始战斗 → 未装配配料弹窗点确认 → 勇气烽火弹窗勾不再显示并开始 → 挂机等结算 → 文物箱（仅无限难度开第二个，其他难度开一个后返回）→ 升阶「点击完成」→ 非无限「下一阶段」/ 无限「离开」→ 补票弹窗默认取消（`guardian_battle/buy` 勾选才每天最多买一次 400 钻石）。
- 裁剪：20 张 `res/gb_*.png` 只留稳定文字/小图标，不带边框、多余背景和变化数字（关卡号/价格/票数）；10 张实机夹具 `tests/fixtures_guardian/`，`tests/test_guardian_battle.py` 矩阵自有夹具 1.000、独有模板跨画面 ≤0.78。
- 弹窗与收口（v1.5.72 实机教训）：点开始后先弹「队伍设置确认」（队伍未满 5 饼干，标题+确定要开始吗？+绿色开始），必须先于 `prep` 分类并点「开始」；点开始类按钮后置 `_in_battle`，战斗/加载黑屏 `unknown` 只等待（每 10 秒日志，150 秒上限）绝不按返回键；清单全锁（无绿色进入）或点开始连续两次无反应 → 写 `done_day` 视为今天已清票，不再 10 分钟轮询；结果页跳转给 6 秒宽限。
- 时序（v1.5.71 实机教训）：点「进入」后关卡加载 3~10 秒，必须 `_wait_state_change` 轮询到 `prep` 才继续；切页点击同样等状态变化再动作；`unknown` 前 2 次按过渡帧等待不按返回键；列表滑动在卡片文字列 x≈0.50（避开右侧「进入」按钮），以画面不再变化判到底；无限难度按按钮上方难度标签判定。
- 队伍设置页坐标与弹窗（v1.5.75/77 实机 16417，截图 `gb_s5/gb_s12`）：页签1 `TEAM_TAB1=(0.047,0.150)`；宝物槽 `TEAM_TREASURE_SLOTS=[(0.058,0.235),(0.122,0.235),(0.186,0.235)]`，弹窗三槽 `DIALOG_TREASURE_SLOTS=[(0.159,0.288),(0.264,0.288),(0.370,0.288)]`；搜寻钮 `SEARCH_BTN=(0.043,0.895)`（OCR「搜寻」框 [0.0,0.80,0.12,0.99]），输入框 `SEARCH_INPUT=(0.26,0.71)`、清空 X `SEARCH_CLEAR_X=(0.531,0.719)`、第一张结果卡 `SEARCH_RESULT=(0.14,0.88)`；搜寻态判定 `_on_cookie_search`（占位文字或「上一页」+「队伍设置/全部解除」）。清空后可能弹「至少必须派出1个饼干 / 确认」(0.50,0.704) 模态挡住所有点击 → `_dismiss_empty_warn` 检测并点掉（v1.5.77 实机两次未弹，但保留防御）；「快速上阵」在 (0.888,0.321)（已弃用，v1.5.75 临时方案）。校验：`_count_team_cookies` 数 [0.20,0.40,0.80,0.72] 内的「90级/100级」标签，`_read_team_power` 读右上 [0.84,0.11,0.99,0.20] 战力。夹具 `13_team_setup_warn.png / 14_team_empty.png / 15_fast_fill_dialog.png / 16_team_filled.png / 18_cookie_search.png / 19_treasure_pick.png`。
- 多队接力（v1.5.76 实机）：大师/无限难度一关要 3 队接力，队伍1 覆没后弹「选择下一组战斗队伍」（三行队伍按钮列 x≈0.742，行 y=0.341 全灭 / 0.483 / 0.625，能出战的行右侧是绿色「战斗」），必须点绿色行的「战斗」继续，不能当 unknown 傻等；等待上限 `BATTLE_TIMEOUT=700` 秒。
- 开战后闪帧/噪声（v1.5.76 实机）：点「未装配配料确认」后约 2 秒仍会拍到准备页（闪帧），`prep` 分支在 `_in_battle` 且距 `_battle_start` < 8 秒时只能等待（否则重复点开始→场次翻倍）；加载/战斗中 OCR 偶发把画面读成「装备宝物」（`treasure_pick`）等队伍层状态，`_in_battle` 下这些分支同样只等待、绝不按返回键。

---

## 5. 历史易错点（保留，勿重犯）

### 5.1 时间解析

游戏倒计时固定 6 位 `HH:MM:SS`，OCR 常丢位，**缺位不能猜**：

- 列车抵达时间只认带「抵达时间」标签的行；6 位按 `HHMMSS`；两段时 `a ≤ 12` 才按 `HH:MM`，`a > 12` 作废。
- 2 位数字不解析（`43` ≠ 43 分钟）；整屏与放大两路各自按行解析，同行取较大、行间取最早。
- 带千分位逗号的（`62,018`）是价格，返回 0。回归：`tools/test_train_time.py`。

### 5.2 海上贸易入口循环

`trade.run()` 循环开头必须 `if ok: break`。少了它会在已进贸易中心时再找「王国活动」入口、退回主界面、按假载货量误判出航，整条链路空转。判「船已出航」前必须 `_in_trade` 确认人在贸易中心。

### 5.3 每日悬赏等结算与悬赏金自选

`bounty._wait_settle` 准备页优先于结算「离开」（准备页右下也有「离开」）；准备页 `(0.50,0.40)` 是饼干头像，盲点会反复开详情死循环；连点 3 次「战斗开始」不进战斗就收手；买票回准备页按钮叫「战斗开始」。

**贝艺廊售罄/上限判定（v1.5.45）**：用户口径「未售尽的下面有购买键，已达上限的没购买键」。
`beads_price_button()` 看格子价格按钮位置 `(cx,cy)`（大格看 `big=[0.186,0.844]`）的强绿像素（`green_pixels(img,cx,cy,0.025,0.020) >= 250`），无按钮直接判买不了；
有按钮再看红斜条两侧（`red_ratio` 整框不再单独作数——红色高级灵魂石图标整框红占比 0.060 会被误判售罄）。两张实机截图 14 格回归锁在 `test_dog_party.py`。

**悬赏金自选（v1.5.44）**：当本次选中的关卡奖励是「技能粉末」或「砂糖结晶」时，进入关卡后在准备页调用 `_pick_least_reward`：
1. 点顶部「持有悬赏金数量」→ 等居中数量弹窗；
2. 技能粉末读顶部 4×2 共 8 个数量（`HOLD_POWDER_SLOTS`）；砂糖结晶先把弹窗往上滑到底，看到「砂糖结晶」标题后读下面 4 个数量（`HOLD_SUGAR_SLOTS`）；
3. 取持有最少的那个，关掉数量弹窗；
4. 用模板 `res/bounty_switch.png` 找「悬赏金清单」右边的切换按钮（实测 0.880,0.596），点开「选择悬赏金」弹窗；
5. 选择弹窗第 1 个默认「?」项不参与计数，后面图标顺序与数量顺序一一对应：粉末取第 2..9 个（`SEL_POWDER_SLOTS`），砂糖取第 2..5 个（`SEL_SUGAR_SLOTS`）；点目标图标再点绿色「选择」；
6. 任一环节数量没读全/按钮没找到都只记日志并按默认悬赏金继续，不阻断开战。2026-12-24 实机核查 6 次全部命中最少项（均为砂糖结晶；技能粉末路径仅单测覆盖）。
- **等结算超时（2026-12-24）**：`_wait_settle(dev, 280)` + `battle_n > 140`，实机战斗约 3 分 15 秒才出「胜利」横幅，旧值 200s 撞线导致误判失败；总时长仍受 `bounty_max_minutes=7` 约束。

---

## 6. 发版与交付规范

1. 改 `app/version.py::APP_VERSION`（唯一真源）；同步更新 `APP_CHANNEL`（stable/beta）。
2. 构建主程序：`build_exe.py`（输出目录用 `XJ_DISTPATH` 避开占用）。
3. 生成发布产物并上传：`tools/make_release.py --dist ... --base ... --base-version ... --upload`（需 `GITHUB_TOKEN`；产物含全量 zip、delta、bsdiff、manifest、CDN 精简包、`version.json`）。**上传后确认 GitHub latest release 指向新版本且资产齐全**。
   - **更新公告（v1.5.51）**：Release body / `version.json` 的 `notes` 就是公告正文。检测到新版本先弹 `app/ui/announce_ui.py::AnnounceDialog(mode="found")`（「立即更新 / 稍后再说 / 忽略此版本」）；下载完成后 `mode="update"` 倒计时 10 秒自动重启；更新后首次启动 `mode="after"` 每版展示一次。状态存于 `update.json` 的 `announce_version / announce_notes / announce_seen / announce_snooze`。
   - **热更新是否含 UI**：`make_release.py` 的 delta 以打包目录（exe + `_internal`）为基准做整文件差异，`main_window.py / theme.py / announce_ui.py` 等界面代码都在 exe 内，更新后替换 exe 即同步换新界面；用户壁纸、`data/`、`调试/` 不在更新包里，`robocopy /E` 不会覆盖。
4. 构建桌面安装器：`installer/build_installer.py` 用 `XJ_PAYLOAD` 指向本次打包目录，把 `小鸡辅助PC版安装器.exe` 放到 `C:\Users\Administrator\Desktop`。
5. 本地直接覆盖更新 `D:\小鸡辅助`（用户反馈 Git 下载卡时）：停旧进程 → 备份旧 exe → 复制新 exe + `_internal`，保留 `data`/`installed.txt`/`调试`/日志。
6. 跑 `tools/tidy_dev.py --dry-run` 核对，再跑 `tools/tidy_dev.py` 只留最新版。
7. `git add -A && git commit`，保持远端源码与最新 Release 对齐。

---

## 7. 测试与验收规范

- 测试全部是独立可执行脚本 `tests/test_*.py`（无 pytest），共 29 个：
  `test_anniversary`、`test_arena_recall`、`test_auto_resolution`、`test_bg_cache`、`test_bounty_arena_fix`、`test_bounty_reward`、`test_candy_arena`、`test_confirm_rank_modal`、`test_dog_party`、`test_err_popup`、`test_frame_orientation`、`test_ghost_scope`、`test_issue_collect`、`test_mail_progress`、`test_multi_tpl_720`、`test_nav_modal_and_shots`、`test_ocr_cache`、`test_opt_20261223`、`test_powder_lib`、`test_priority_and_anniv_fix`、`test_rift_guardian`、`test_scheduled_restart`、`test_settle_blocker`、`test_star_tower`、`test_star_tower_scroll_speed`、`test_star_tower_stars`、`test_train_notice_dialog`、`test_wish_shortage`、`test_yanshi`。
- 新增修复必须补对应回归测试；改核心识别逻辑优先用真实过程截图 fixture。
- 实机验证只用 `饼干人2 = 127.0.0.1:16416`；日志审计看任务完成/失败、星星塔 14 场「离开」坐标 `(0.770,0.905)` 为胜、`(0.915)` 为败。
- 发版前确认：全套测试 rc=0、桌面安装器版本正确、GitHub Release 资产齐全、`git status` 干净。

---

## 8. 每次开发必做更新清单（硬性，换模型也必须遵守）

每次修改代码、修 bug、加功能或发版后，**必须**完成：

- [ ] 更新本手册 `DEVELOPMENT.md`：新增/变更的模块、规则、坑位、命令或版本号（当前版本行、相关章节同步）
- [ ] 追加 `WORKLOG.md`：新开一节，写清时间、版本、现象、根因、修复、回归结果
- [ ] 若改版本号：只改 `app/version.py`，同步本手册顶部版本行
- [ ] 补回归测试并跑完 `tests/test_*.py` 全套
- [ ] 涉及发布：更新 Release/桌面安装器/本地运行目录，并 `git commit`
- [ ] 跑 `tools/tidy_dev.py` 保证只留最新版本

> 交接约定：任何新模型读到 `AGENTS.md` 后，应以本手册为基线继续开发；若发现手册与代码不一致，**先修正手册**，再继续改动。

---

## 9. 变更历史索引

逐轮详细记录见 `WORKLOG.md`：

- 1–6 节：PC 版移植、识别与安全机制
- 7–10 节：星星塔四塔打法、自动配阵容、输入法内置、扫描规则
- 11 节：隐身窗口/连接误报、居中弹窗 X、失败截图降噪（v1.5.40）
- 12 节：星星塔饼干全名纠正（v1.5.41）
- 13 节：定时重启目录探测与失败上限（v1.5.42）
- 14 节：目录整理、只留最新版策略、构建防堆积
- 15 节：星星塔多点冗余识别/预览页三星复核、通行证无 X 确认弹窗、切换设备窗口唤出（v1.5.43）
- 16 节：每日悬赏技能粉末/砂糖结晶自选持有最少项（v1.5.44）
- 17 节：蛋糕犬大集合（10-12 / 22-24 开放、窗口内优先清票）+ 贝艺廊售罄改按绿色购买键判定（v1.5.45）
- 18 节：按 12-23 运行日志修 8 项（掉线自愈/区域地图回主/悬赏入场券与预算/竞技场胜负/许愿树刷新校验/商店空屏停/日志降噪）（v1.5.46）
- 19 节：修 v1.5.46 主循环 UnboundLocalError: took（挂机全停）（v1.5.47）
- 20 节：铁匠塔109层漏扫修复（滑动补滑/不提前 break）+ 全塔打法表按校正版同步 + 失败关卡收集与补星优先级（v1.5.48）
- 21 节：新赛季「周年庆典」三合一功能（特别热气球/幸运骰子/3周年纪念展，三个子功能可勾选，默认全开）（v1.5.49）
- 22 节：问题收集（步骤不一致现场：截图+任务+上下文日志落盘 调试/问题收集/；星塔失败/找不到塔/切塔失败/任务异常/任务未完成全进收集；APK 同步）（v1.5.50）
- 23 节：界面精美化与灵动化（玻璃渐变面板/卡片悬停与左光条/导航胶囊渐变/主按钮柔光投影/切页淡入/启动淡入/运行状态灯呼吸/背景缓存+紫蓝光晕/版本号徽章）（v1.5.51）
- 24 节：主面板改方案 A「Bento 深色驾驶舱」（顶栏横向页签 + 左中右三列卡片；单项功能去掉实例下拉，跟随当前选中的账号；右列任务勾选圆环/全局控制开关/系统卡）+ 更新公告（检测到新版本先弹公告展示更新内容；下载完倒计时重启；更新后首次启动再展示一次）（v1.5.51）
- 25 节：截图方向异常自动旋正 + `_settle` unknown 熔断；星塔滑动 OCR 复用与轮询提速；宝物模板先滑到底再回退逐格；每账号每层星级记录与全满塔直刷 200；悬赏等结算超时 200→280s；糖果擂台赛「排名变动」确认弹窗（基于 v1.5.51）
- 26 节：弹窗关闭返回键优先；方案 A 全页落地（任务/激活/设置页）+ 删除账号页右下角系统卡；账号页任务配置小窗与任务页双处显示每项完成情况/明细/轮询倒计时；`progress.py` 按账号记录每日明细；小狗邮箱「只领勾选礼物、每天最多 3 次、22:00 轮次兜底」策略（v1.5.52）
- 27 节：账号页全局控制移到左列（实时画面下方，横向两栏：按钮/开关）；右列任务配置拉长对齐整列高度（滚动的每项完成情况/倒计时清单自适应拉伸），中列保持账号+单项功能；v1.5.52 首次发版（含 26 节全部改动）
- 28 节：周年庆典 7 个模板按裁剪规则重裁（只留稳定图标/文字，去掉多背景；dice 避开彩纸遮挡区），PC/APK res 同步，实机 0.92~1.00 命中、`test_anniversary` 5/5；v1.5.52 重新打包上传 + CDN API 同步 + 本地更新启动
- 29 节：UI 布局再调整——账号页全局控制回中列（单项功能下方）；账号页任务配置清单按轮询时间排序（进行中→待运行→倒计时升序→今日完成→未勾选）；任务页改上下排布（详细配置在上、物品库在下填满高度）；激活页重排为授权主视觉+概览磁贴+试用功能清单+激活步骤（v1.5.53）
- 30 节：账号页中列账号卡拉长填满空白；任务页右侧改为「详细配置 / 物品库」两个可收缩窗口（全展开 1/3 : 2/3，只展开一个占满，都收起占一小条；卡片头「收起▾/展开▸」切换）（v1.5.54 / v1.5.55）
- 31 节：每日悬赏胜利画面残留计时被误判战斗中导致卡结算（结算横幅优先判非战斗）；`task_due_map` 补上非映射任务主键冷却（热气球 4 小时真实到点显示，不再 15 分）；日常竞技场不再读门票剩余，有票一直打，弹「补充入场券」弹窗即今日完成关弹窗收工（v1.5.56）
- 32 节：CPU 占用分析并修复（最小化/隐藏停预览、非活动 1fps、隐藏跳过进度刷新）；长任务 15 分钟保护期让路 + `PriorityYield` 战斗间断点插队蛋糕犬 + 立即续跑；dog_party 主界面广告弹窗点 X 重试；`scan_login` 只认 MB 进度条（周年庆大界面百分比不再误判下载）；周年庆典 `_wait_state` hub 宽限期 + 子功能未完成不标完成；星星塔 0 票不标完成、每小时回来看恢复票继续打（v1.5.57）
- 33 节：游戏异常提示弹窗「似乎发生了意想不到的问题…请重启游戏再试一把」识别（`ERR_DLG_WORDS` 并入 `_net_dialog_scan` + `CONFIRM_MODAL_WORDS`），dog_party 先判 popup 再判 result，点确认后只点一次离开不虚增场次（v1.5.58）
- 34 节：后台挂机降 CPU——画面内容签名缓存（模板匹配 2s + OCR 跨帧 2s，同画面新帧复用、内容一变必重算）、隐藏/最小化进程降为 BelowNormal；开始任务前自动检测分辨率并改为 1280×720（MuMu 配置 720×1280/dpi320 + 重启实例）（v1.5.59）
- 35 节：720p 多模板适配（老模板保留 + `res/720/` 原生模板按分辨率择优取最高分）、王国活动 OCR 兜底优先底部「王国活动」且主界面绝不点左侧「活动」、大骚动入口阈值 0.88→0.80；自动改分辨率目标改回 1920×1080（竖屏 1080×1920/dpi480）；周年庆骰子复选框 OCR 漏「一」/绿勾绝对阈值失效修复 + 未分类骰子弹窗兜底（v1.5.60）
- 36 节：周年庆特别热气球「探险完成！」奖励结算层识别（不再误判 hub 而挡住后续骰子/纪念展）；MuMu 写分辨率配置偶发瞬时失败改为重试一次并输出 stderr（v1.5.61）
- 40 节：星星塔底部队标进度 `★100%` 直刷200层（不逐屏扫）、未满塔按逐层星级记录直接选层、记录不足/过期/失效/进度读不出才兜底全扫；`data/star_tower_meta.json` 缓存每塔进度与扫描时间（v1.5.65）
- 41 节：未打过的 200 层三暗星特判（OCR 命中 200 层非三金星即 open + 小尺寸高对比暗星计数，`floor==200` 专用不误放行普通 locked）+ `★57/60` 仅剩 200 层直选；大骚动战后回主界面刷新/蓝钮重开弹窗重试/去盲点与误报图；研究室空状态与竞技场/悬赏结算横幅日志降噪（v1.5.66）
- 42 节：认不出/剧情界面统一优先返回键回主界面（不再反复点深层面板右上 X），周年庆典入口遇未知状态或提示遮挡先返回键清场再重试；专项剧情识别留待后续（v1.5.67）
- 43 节：熊熊果冻列车「注意！」弹窗真实时序修复（主循环+点缺货物品后拦截、合并按钮「取消进行」绿度定位、发车/领奖/用券后记抵达时间、末帧被遮挡沿用干净读数、已知弹窗/子界面不记认不出）；PC 与 APK 同步（v1.5.68）
- 44 节：大骚动蓝钮跳转后角色站上关卡时紫怪/星徽被立绘遮挡 → 新增当前位置箭头 + 中心关卡编号 OCR 定位节点并打开详情，删除 APK 三个固定盲点；PC 与 APK 同步（v1.5.69）
- 39 节：星星塔满星塔刷200层失效修复——_star_state 多偏移取最优（任一偏移3金星=full，不再误把满星关当2星补星）；地图星级只升不降、星级记录=3不再作补星候选；满星200层（farm）允许回切点击与预览页3金星仍开战（v1.5.64）
- 38 节：v1.5.62 实机回归补丁——is_plaza 去掉 in_main_fast 兜底（恢复主街生产入口）；列车 PAY_WORDS 去掉「立即购买/购买确认」+ 详情弹窗黄按钮优先（月卡券真正用上）（v1.5.63）
- 37 节：星星塔点前回切目标塔+定向重新定位（消除旧坐标点空/点错层）、预览页按账号详细记 0/1/2/3 星并防双实例串写、雪原药草师塔106层阵容更新；3周年纪念展拼完画卷右下绿色奖励气泡领取；列车月卡券「注意！」弹窗勾选「今日不再显示」+点「进行」；周年庆**特别热气球**按真实数小时倒计时 defer_until（与普通热气球独立、不再写死一天一次）；720p `is_plaza` 失效导致主界面误点侧栏「活动」连锁入口失败修复；两实例并发写 MuMu 分辨率配置加跨进程锁（v1.5.62）
- 45 节：全任务子功能细分配置 + 日常签到任务合并（0 点换日）+ 守护之战（法宝属性默认不勾/最高30级/每天第一票检测、每账号每赛季一次队伍、仅无限难度开两箱、钻石买票默认关）；20 张 gb_* 模板按裁剪规则逐张重审 + 10 图矩阵（v1.5.70 待发版）
- 46 节：守护之战首轮实机失败修复——点进入后等待加载到准备页、切页等待画面切换、过渡帧不按返回键、列表滑动改卡片列并判到底、难度标签判无限（v1.5.71）
- 47 节：守护之战第二轮实机——「队伍设置确认」弹窗（队伍未满）处理、战斗期 unknown 等待不按返回、全锁清单/票尽写 done_day 当天收口不留轮询倒计时（v1.5.72）
- 48 节：守护之战第三轮实机——战斗期 `_in_fight` 只等结算不按返回键/不点误判页、`_on_season_page` 需模板或 ≥2 个赛季标题、弹窗点击后短睡防准备页闪帧重复点开始（v1.5.73）
- 49 节：守护之战第四轮——选关先看当前屏按难度逐个看（有绿灯不下滑，没有才一屏屏下滑）、队伍配置需 5/5 饼干全到才记 `team_season`（`team_count`），部分成功下次全部解除重配；搜寻词「火精灵」+ 结果卡 OCR scale=1.5（v1.5.74）
- 50 节：守护之战第五轮——队伍设置改「全部解除 → 关掉「至少必须派出1个饼干」弹窗 → 快速上阵确认」自动上满 5 只饼干 + 3 件宝物，按「N级」标签计数 + 战力核对 5/5；新增 4 张队伍设置夹具（v1.5.75）
- 51 节：守护之战第六轮——点开始/关弹窗后 8 秒内再拍到准备页视为闪帧只等待不重复点开始；`_in_battle` 下误判成队伍设置层只等待不按返回键（v1.5.76）
- 52 节：守护之战第七轮——大师/无限难度一队覆没后弹「选择下一组战斗队伍」→ 点下一队绿色「战斗」接力继续（next_team 状态，夹具 17_next_team）；战斗等待上限 300→700 秒（v1.5.76 同版）
- 53 节：守护之战第八轮——用户否决「快速上阵」，队伍配置改回**指定阵容手动配**：全部解除 → 关空队提示 → 宝物槽1 开弹窗一次装 3 件指定宝物 → 搜寻逐只输入 5 只指定饼干并点结果卡 → 退出回准备页；实机 16417 两次 5/5、战力 6,604,425；新增夹具 18_cookie_search / 19_treasure_pick（v1.5.77）
- 54 节：周年庆典幸运骰子——骰子 0/1 弹「以下道具不足 / 前往商城 / 右上 X」模态弹窗（背景骰子标题与「掷骰子」仍可读，旧逻辑误判 dice_main 死循环点掷骰子）；新增 `dice_shortage` 分类（先于 dice_main，带前往商城或骰子背景；纪念展仍 museum_shortage）、`_close_shortage` 点 X 关弹窗、点掷骰子画面两次不变兜底关弹窗；夹具 dice_shortage.png（用户 MuMu 截图），test_anniversary 10/10（v1.5.78）
- 55 节：隐身窗口误隐藏用户实例「饼干人 3」——`mumusdk._window_by_name` 去掉子串兜底（只认完全相等或前缀+分隔符且后续非数字）、`_ghost_scope_hwnds` 反查 hwnd 必须标题与实例名去空白后严格相等；用户实例 hwnd 6359184 已 ShowWindow 恢复可见；test_ghost_scope 8/8（v1.5.79）
- 56 节：守护之战准备页「战斗开始」文案兼容（OCR 优先/模板兜底）+ 连续 3 轮 unknown 熔断写 done_day；`nav.py` 扩展 `BENIGN_SCREEN_WORDS` 正常子界面降噪；夹具 20_prep_fight_start.png，test_guardian_battle 22/22（v1.5.80）
