# 工作日志 / 长期经验记录（小鸡辅助 PC 版）

> 本文件记录「以后还要复用」的操作规范、名单、坑，修改前先读。

## 2026-12-20 星星塔自动配对阵容（雪原药草师塔）

### 1. 在游戏里输入中文（adb 不能直接输中文）
- `adb shell input text 中文` 无效；`service call clipboard` / `cmd clipboard` 在 Android 12 都返回 `Not implemented`
- 可行方案：装 **ADBKeyboard.apk**（仅 17KB，本机：`C:\Users\Administrator\WorkBuddy\2026-09-23-00-36-46\adbkeyboard\ADBKeyboard.apk`）
  ```bat
  adb -s <serial> install -r ADBKeyboard.apk
  adb -s <serial> shell ime enable com.android.adbkeyboard/.AdbIME
  adb -s <serial> shell ime set   com.android.adbkeyboard/.AdbIME
  adb -s <serial> shell am broadcast -a ADB_INPUT_TEXT --es msg '永恒砂糖'
  adb -s <serial> shell input keyevent 66      # 回车触发搜索
  ```
- 设备原输入法是搜狗；若要做进产品，把 ADBKeyboard.apk 打进包，按需切换输入法、用完切回
- 注意：点搜索框后要等键盘弹出（`dumpsys input_method | grep mInputShown` 为 true）再广播；清空输入框用 `input keyevent 67` 连按

### 2. 队伍设定页流程（1920x1080 横屏截图 / 1080x1920 设备坐标）
1. 左下「队伍设置」（约 156,1026）
2. 右上「全部解除」（约 1680,259）
3. 左上三个宝物槽 → 弹窗里点宝物 → 左侧空格装备
4. 关弹窗（1870,90）
5. 左下「搜寻」→ 点输入框（约 500,765）→ 输**全名**（如「雪酪」有2个，要「雪酪饼干」）→ 回车
6. 点结果卡片（约 480,900；**别点左下「借用饼干」按钮 x≈169~409**）→ 自动配进队伍
7. 重复 5 次

### 3. 雪原药草师塔第 100 层打法（用户给的）
- 饼干：粉雪、雪酪饼干、永恒砂糖、冰霜女王、棉花糖兔
- 宝物：红哨子（蕴含红色魔力的哨子 5级）、红书（老旅人的致胜秘籍 12级）、紫闹钟（做梦熊熊果冻的闪烁果冻钟表 12级）
- 第 1 层：烈焰香料、永恒砂糖、黑枣汁、黑蓝宝石、棉花糖兔
- 第 15 层：千年古树、牛油果、永恒砂糖、百合饼干、棉花糖兔

### 4. 只上 4 个（或更少）饼干时
点「战斗开始」→ 弹「队伍设置确认」（左取消/右开始）→ 点**绿色「开始」**。
代码位置：`app/tasks/star_tower.py` 的 `_on_team_confirm` / `_confirm_team_start` / STATE `team_confirm`。

### 5. 宝物全名单（32 个，已采集）
光之祝福的甜美花环、蕴含红色魔力的哨子、散发隐约香气的解药、斗志不灭的骑士团勋章、
奔梦列车长的星光哨子、伟大贤者的宝石、旅人小镇镇长的熊熊火炬、凝聚国王热情的莓果项链、
老旅人的致胜秘籍、有点诡异的珠宝盒、愤怒藏书阁员的魔法斗篷、摆渡者的惊心动魄镰刀、
诅咒墓穴的封印蜡烛、净化的石榴神木神圣树枝、小小尖角虫的防御黏液、牛奶村的极冻火炬、
秘密学院的神圣银叉、榴莲舰队的圆鼓鼓火烈鸟、做梦熊熊果冻的闪烁果冻钟表、神秘大自然的奇效解药、
追风者驱逐黑暗的斗篷、充满神秘气息的银叉、雷神的灵验符咒、凶猛沙尘暴积聚的玻璃瓶、
书店街猫头鹰的单片眼镜、白糖天鹅的闪亮羽毛、盲眼治愈师的手杖、凝聚徒弟修行的致胜秘籍、
术士饼干的灵验配方、回音不绝的暴风之歌、商人幻灵的虚幻冰淇淋、摆渡者的镰刀。

### 6. 饼干头像识别（未完成）
- 用户给了 18 张雪原药草师塔层数截图：33/41/50/65/71/77/83/100/106/112/127/141/150/158/171/179/185/200
- 头像裁图在 `C:\Users\Administrator\WorkBuddy\2026-12-15-00-40-37\star_avatars\`（`L{层}_{1-5}.png`）
- 像素/直方图自动匹配不可靠 → 需要用户逐层确认名字（不认识的问用户）

### 7. 雪原药草师塔 指定层自动配阵容（已实装 2026-12-20）
- 数据在 `app/tasks/star_tower.py`：`LINEUP_TOWER="雪原药草师塔"` + `LINEUP_BY_FLOOR`（1/15/100 层）
- **只有雪原药草师塔有指定阵容**（别搞错塔：星星塔有 月遮塔/雷电偃月刀塔/雪原药草师塔/铁匠塔 四座）
- 没有指定阵容的层/塔 → 继续走原流程（套用推荐共鸣）
- 宝物三门固定：`TREASURE_BY_NAME` = 红哨子/红书/紫闹钟
- 流程：编队页点「队伍设置」→「全部解除」→ 三个宝物槽依次装宝物 →「搜寻」搜 5 个饼干 → 关
- 入口：`_enter_level` 里 `tower==雪原药草师塔 and floor in LINEUP_BY_FLOOR` → `_auto_setup_lineup`
- 中文输入依赖 ADBKeyboard（设备已装）；`_ensure_adb_keyboard` 检查

### 8. 自动配阵容修复 + 裂隙难度标签（2026-12-21）
- 自动配阵容一直失败的原因（对照 12-20 日志）：
  1. 队伍设定页顶部宝物槽（0.058/0.122/0.186, 0.235）和「装备宝物」弹窗里的槽位（0.159/0.264/0.370, 0.288）是两套坐标，之前共用一组 → 槽2/3 点歪，弹窗没打开，在编队页/队伍设定页乱点 3 分钟
  2. 输入饼干名后占位文字「请输入欲搜寻…」被替换，_classify 判成 team_setup → 安全闸拦下点击 → 改成：有「上一页」+「队伍设定」也算 cookie_search，且 cookie_search 判定提到 team_setup 之前
  3. 中文输入改 ADB_INPUT_B64（base64），避免 Windows→adb 中文编码问题；结束恢复原输入法
  4. 宝物格子无文字：点格 → OCR 左侧名字区（[0.09,0.44,0.50,0.56] scale2）匹配 → 点弹窗槽位装备 → 返回键关弹窗
  5. 搜索无结果卡（区域无「等级」字样）不盲点；别名 粉雪→粉雪饼干
- 已在 16448 实机端到端跑通：全部解除→3宝物→5饼干 全成功
- 裂隙难度：活动页 OCR 先读到无限模式上方的锁提示「通过困难模式」@(0.342,0.239) → 点到提示上 → 判没选中回普通。改成标签精确匹配（排除 通过/解锁/通关/需要/完成/开启），实机验证点到「困难模式」@(0.215,0.277)，hard_sel 模板分 0.94 通过

### 9. 星星塔扫描规则改造 + 擂台赛找卡片（2026-12-21，v1.5.39）
- 用户口径：
  1. 每塔**从最下面（第1层）往上**查找；头顶**完全没星 = 未开启关卡，不能点**（排除）；头顶有星但没满 3 星（最右星没亮/暗星）= 已开启要重打；3 金星 = 满星跳过
  2. 整塔都满星且已开放到 200 层 → **重复刷第 200 层**
  3. **月遮塔 200 层特殊**：两套阵容打两次（打完一次离开，再重新进来配第二套）；其他塔 200 都通了先看月遮塔 200 通没通，没通优先回月遮塔打
- 旧实现问题：单一 Canny 暗星模板底色不适配（月遮100 0.45、雪原100 0.31 漏判；雷电100 满星 0.58 误判）；贴边节点裁图乱配；一屏没认出就切塔
- 新判定 `_star_state`：逐节点头顶星星行 ROI `STAR_ROI_PX=(-72,-242,72,-150)`（相对标签中心 px@1920x1080）
  - 金星：HSV H 17~36 S>140 V>170 连通域，面积 150~900、宽高 20~48，数到 3 颗=full
  - 暗星：`medianBlur(41)` 局部背景 - 灰度 > 30 的连通域，面积 200~900、宽高 28~48；无金星时 ≥2 颗=open（0 颗=locked 未开启）
  - 贴边 ROI 不完整 → unknown（不判 locked，等滑到中间再看）
- 新扫描 `_scan_tower`：先滑到最底 → 从下往上逐屏扫；同屏多个未满选最低层；**整塔扫完**（连续两屏无变化=到顶）才切塔；到顶无未满才看 200 层状态
  - 实机踩坑：`NODE_CY_BAND` 上限原 0.86，滑到底时 0.86~0.92 的未满关卡一上滑就被推出下缘 → 整塔判空 → 一直切塔；改为 0.92（点 cy-0.085 落点仍高于底部按钮栏）
- `LINEUP` 补齐 4 塔全量打法（月遮塔/雷电偃月刀塔/雪原药草师塔/铁匠塔）；铁匠塔「宁静盐」→「宁静黑盐」；`YZ200_LINEUPS` 月遮 200 两套；`COOKIE_ALIAS` 洋菜→洋菜饼干；`TOWER_ALIAS` 雷电塔→雷电偃月刀塔/雪原药师塔→雪原药草师塔
- 擂台赛：12-20 报「找不到卡片」实际是卡片半露在左缘、OCR 把「糖」读成「唐」→「唐果擂台赛」；`_find_card_title` 容错「擂台赛/擂+台」，左缘半露先右滑拖进来；整圈找不到不再 `completed_today=True`（返回 not_found，稍后重试，避免误判活动下线丢一天票）

### 10. 配阵容收尾修正（2026-12-21 实机 饼干人2 / 16416）
- **宝物一次装三件**：「装备宝物」弹窗不要装一件退一次；只开一次弹窗 → 依次点选 3 件宝物各点弹窗对应槽位 → 最后按一次返回键关弹窗。
  每次找宝物前把列表滑回顶部（`宝物列表回到顶部`），否则上一件在列表下方选的、下一件从中间开始找会漏。
- **中文输入内置**：`res/ADBKeyboard.apk`（已 `git add -f`，因为 `.gitignore` 有 `*.apk`）随程序打包；
  `_ensure_adb_keyboard` 发现设备没装就 `adb push` + `pm install -r` + `ime enable` + `ime set`，
  用 `ADB_INPUT_B64` 广播直接输入中文（不需要复制粘贴）。输入法确实不可用就直接放弃自动配阵容，
  不再继续点「全部解除」后往空搜索框里乱输 → 结果卡为空 → 停在搜寻页被安全闸拦下。
- **有固定阵容的关卡不套用推荐共鸣**：`_enter_level` 里 `_auto_setup_lineup` 成功后直接跳过 `_apply_synergy`；
  只有没有固定打法的层才套用「推荐」。
- 实机验证（16416 饼干人2）：从下往上选中 雪原药草师塔65层（金星1/暗星0）→ 3 宝物一次装好 → 5 饼干配齐 → 开战 → 结算「离开」全流程跑通。

### 11. 隐身窗口显示/连接误报 + 失败截图降噪（2026-12-21，v1.5.40）
- 用户反馈：点「显示」后模拟器窗口出不来；面板预览偶尔显示「模拟器未连接」，但 adb devices 明明在线。
- 根因与修正：
  1. `_wait_connect` 在线程启动时把 `ghost_window` 读成局部变量，30 秒内每 0.2 秒	continue 藏窗口；
     用户中途关掉隐身也被藏回去。改成**每轮重新读设置**，开关立刻生效。
  2. `window_for_serial` 依赖 MuMu 管理器信息且有 5 秒缓存，管理器 DLL 读不到时返回 0，
     `_show_only_selected` 误报「实例还没有窗口」。改成 `refresh=True` + **实例名→窗口标题**兜底；
     仍拿不到时日志写出账号/serial/adb在线/扫到的标题/隐身范围，便于定位。
  3. MuMu 最小化后 `SW_SHOWNOACTIVATE` 不会还原窗口，面板「显示」看似没反应；
     `mumuwindow.set_visible` / `_show` 先 `IsIconic → SW_RESTORE`，显示后从 `_hidden` 摘除。
  4. 没选中账号时点「显示」不再把开关弹回「开」：自动选一个 adb 在线实例（没有就选第一个）。
  5. 预览截图失败不再一律写「模拟器未连接」：先 `adb.online()` 判断，在线时写
     「ADB 已连接，画面截取失败，正在重试」；离线时限频补一次 `adb connect`（10 秒一次）。
- 失败截图降噪（同批 6 张里 4 张其实是同一个弹窗）：
  1. `nav.find_x` 新增 `MODAL_X_BOX=[0.62,0.02,0.84,0.17]`：居中弹窗（如「宠爱黑糖特殊配料自选宝箱」）
     自己的蓝圈 X 模板分 0.93，页面 X 只有 0.85；`back_to_main` 优先点弹窗 X，
     糖果擂台赛/实证战场/裂隙守护者不再被同一个弹窗卡住各存一张失败图。
  2. `Device.save_fail_shot` 加画面指纹去重：同一帧 10 分钟内跨 tag 只存一张（日志仍逐条留）。
  3. 矿山战斗点入口后没面板、但画面仍在矿山主界面 = 无战斗卡的正常空状态 → 返回 skip，
     不再每轮刷 `mine_battle_*.png`；强化矿车上盖着「点击完成」结算层时先点结算再找 X。
- 回归：`tests/test_ghost_scope.py` 6 项、`tests/test_nav_modal_and_shots.py` 3 项全通过；全套测试通过。

### 12. 星星塔饼干全名纠正（2026-12-21 晚，v1.5.41）
- 用户纠正打法表里的两个名字错了：
  - 月遮塔13层 `恶魔饼干` → **`淘气饼干`**
  - 雷电偃月刀塔 31/55/93/128/158/194 层 `薄荷饼干` → 全名 **`薄荷巧克力饼干`**
- 只改 `LINEUP` 里的名字本身，不动 `COOKIE_ALIAS`（用户明确只要改这一处）。
- 今天实机日志里 16448 的月遮13层三次没搜到「恶魔饼干」、93层没搜到「薄荷饼干」，
  导致 4 人队开战、同层重复刷；修正后应能配齐 5 人。
- 回归：`tests/test_star_tower.py` 22/22 PASS。

### 13. 定时重启失败卡死修复（2026-12-22 凌晨，v1.5.42）
- 现象：02:33:50 起每 2 分钟报「已连续运行 4.0 小时 → 定时重启」「找不到 MuMu 安装目录，无法重启模拟器」「定时重启失败 → 2 分钟后再试」，实例状态停在「定时重启模拟器」，任务全卡住。
- 根因 1：本机 MuMu 装在 `D:/MuMu Player 12`，旧候选列表没有；注册表无对应键，`_from_process()` 又不认 MuMuNxMain.exe → `find_install()` 返回空。
  修复：候选加 `D:/MuMu Player 12` 等常见路径；`_from_process()` 认 mumunxmain/mumuremoteservice/mumunxservice；新增 `_from_drives()` 扫各盘根目录兜底。实机验证 `find_install()` 现在返回 `D:/MuMu Player 12`。
- 根因 2：重启失败后无上限重试，每次 `_sleep_break(120)` + `continue`，实例永远出不去这个分支。
  修复：抽成 `InstanceRunner._scheduled_restart()`，失败最多 3 次（第 2 次日志带「第 N/3 次」），第 3 次仍失败就记「放弃本轮，继续跑任务（1 小时后再试）」、状态恢复「运行中」、把 `_boot_at` 推到 1 小时后，任务循环继续；成功则清零计数。
- 回归：`tests/test_scheduled_restart.py` 4 项全通过。

### 14. D:\小鸡辅助 目录整理与构建防堆积（2026-12-22 凌晨）
- 现象：`D:\小鸡辅助` 顶层 148 个文件（146 个下划线临时文件）、32 个 `_obf*`、4 个 `dist_*`、3 个 `installer_*_out`、`_build_new` 6.2G、`_backup` 2.3G，运行文件和开发产物混在一起。
- 新增 `tools/tidy_dev.py`（用户选「全量归档」）：只移动不删除，可重复运行，目标重名自动加时间戳；`KEEP` 保护 `小鸡辅助.exe`/`_internal`/`data`/`installed.txt`/`调试`/源码与文档目录。
  - 归档 248 项到 `_开发归档/{日志,截图,脚本,构建产物,旧版本,混淆缓存,仓库旧产物}`，清单 `_开发归档\整理清单.txt`，无 SKIP。
  - 顶层收敛到 12 项：运行时 4 项 + 源码/文档 7 项 + `_开发归档`。
  - 版本从 `app/version.py` 读取，不写死；重复运行且已存在清单时不覆盖历史记录，追加写入；新增 `dist_*`/`installer_*`/`_build_*` 前缀自动归档。
- `build_exe.py` 优化：`shutil.rmtree(OBF_ROOT)` 改为 `_retire_old_obf()` 只归档/改名不删除，避免 PyArmor 旧目录触发安全删除拦截；支持 `XJ_OBF_ROOT` 自定义混淆缓存目录。
- `.gitignore` 补 `/_obf_*/`、`/_build_*/`、`/pyarmor.bug.log`、`/tools/_tmp_*.py`、`/tools/_ui_shot*.png`、`/installer/_test_result*.txt`、`/installer/_verify*.txt`。
- 回归：12 个测试脚本全部 rc=0；`tools/tidy_dev.py` 二次运行幂等（移动 0 项，保留原清单）。
- 按用户要求「旧版本都不需要保留」：`tidy_dev.py` 增加 `--dry-run` 预演、`回收站` 清理策略，归档只留最新版；已清理 `_开发归档` 旧版本 75 项（送 Windows 回收站，可恢复），归档从 21G 降到 9.2G。
- 新增 `AGENTS.md` 与重写 `DEVELOPMENT.md` 为开发手册与全部规范（含「每次开发必须更新手册与 WORKLOG」硬性约定），换模型可直接接手。

### 15. 星星塔多点识别、确认弹窗、切设备窗口唤出（2026-12-22 凌晨，v1.5.43）
- **星星塔暗星节点漏判 + 点进已打关卡**：
  - 现象：月遮50层、雷电139层都是三暗星新关，OCR 识别不到而一直上滑；OCR 会把右侧塔名粘进标签（「雷电偃月刀塔第139层雪原药草师塔」）导致中心偏右约 110px；又曾点进「雪原药草师塔第65层」这种已三金星的关卡。
  - 修复（`star_tower.py`）：`LABEL_LOOSE_RE` 前缀宽松匹配 + 层数范围校验；`_star_state` 改多点横向偏移 `(0,±55,±110)` + 严格/宽松两级阈值，按 full>open>locked 取最优；暗星连通域加「中位灰度<115、局部差分均值≥7」质量过滤挡掉羊皮纸装饰星；星区 `y0<0.09h` 判 unknown 排除顶部 HUD；新增 `_detail_gold_stars` 在预览页复核左侧大金星（3=已完成退回并记 `_full_seen`，2/1/0 可打）；`run()` 对 `skip_full` 回地图继续选下一关。
  - 多点冗余识别方法论已写进 `DEVELOPMENT.md` 第 3 节第 9 条（用户要求）。
- **王国通行证无 X 确认弹窗卡死**：
  - 现象：16416 领奖后弹「所获得的自选宝箱已移动至仓库，请在仓库里确认」，居中无 X，旧逻辑每 12 秒点页面右上 X，任务卡死 2 分钟+。
  - 修复（`nav.py`）：`CONFIRM_MODAL_WORDS` + `_confirm_modal_scan` + `dismiss_confirm_modal`，OCR 定位绿色「确认」按钮，挂进 `tap_continue`/`settle_done`/`back_to_main`/`close_any`，带 `_stick` 防重复点。
- **切换设备切不出饼干人2窗口**：
  - 根因：隐藏后 MuMu 实例窗口变成无标题 WS_EX_TOOLWINDOW，枚举不到；`window_for_serial` 的「仅剩一个窗口」兜底把「饼干人」窗口误当「饼干人2」；`SW_SHOWNOACTIVATE` 也不置顶。
  - 修复：`mumusdk.show_window()` 调 `mumu-cli control -v <idx> show_window` 按实例索引准确唤出；`_instance_hwnd` 严格校验标题等于实例名（「饼干人」≠「饼干人2」，不子串放行）；`mumuwindow.set_visible` 显示后 `SetWindowPos(HWND_TOP)` + `BringWindowToTop` 置顶。
- **宝物图标直接识别（v1.5.43）**：
  - 需求：宝物界面右侧列表不用逐格点开，看图标就能选中；优先图标匹配，失败回退逐个点开并滑到最上面重扫。
  - 实现（`star_tower.py`）：`res/treasure_{whistle,book,clock}.png` 三张 84×84 图标模板 + `TREASURE_GRID_BOX=[0.47,0.14,0.90,0.92]`，`_find_visible_treasure` 先模板匹配（阈值 0.78），命中后点一下并用左侧名字复核；未命中回退 `TREASURE_ROWS/COLS` 逐格点开读名字，整页没有就上滑到顶重来。模板当前页命中 1.00，不在当前页 <0.78。
- 回归：新增 `tests/fixtures_st_map_yz50.png`、`fixtures_st_map_ld139.png`、3 张详情页金星夹具、`fixtures_confirm_warehouse.png`、`fixtures_treasure_page1.png`、`fixtures_treasure_page2.png`、`fixtures_treasure_equipped.png`，`test_star_tower.py` 25/25、`test_ghost_scope.py` 7 项、`test_nav_modal_and_shots.py` 4 项全通过。

### 16. 每日悬赏金自选持有最少项（2026-12-22 凌晨，v1.5.44）
- 需求：当日悬赏选中的奖励是「技能粉末」或「砂糖结晶」时，不再默认选第一个，而是看持有量选最少的那种去刷。
- 界面/流程（用户实机 7 张截图）：
  1. 准备页顶部点「持有悬赏金数量」打开数量弹窗，技能粉末在最上面 4×2 共 8 个（如 4,088 / 2,233 / 893 / 3,895 / 3,127 / 1,083 / 1,128 / 4,089）；砂糖结晶需把弹窗滑到底，标题下方 4 个（8,244 / 7,482 / 2,786 / 3,044）。
  2. 关掉弹窗，点「悬赏金清单」右侧切换按钮（模板 `res/bounty_switch.png`，实测 0.880,0.596）打开「选择悬赏金」。
  3. 选择弹窗第 1 个是默认「?」项不参与计数，后面图标顺序与数量顺序一一对应：粉末对应第 2..9 个，砂糖对应第 2..5 个，点中持有最少的图标再点绿色「选择」。
- 实现（`bounty.py`）：`_parse_count`、`_read_counts`（按槽位坐标匹配 OCR 数字）、`_min_slot`、`_close_hold_popup`、`_pick_least_reward`；`run()` 在 `_enter_picked_level` 之后、`_start_fight` 之前按奖励类型调用。任一识别环节失败只记日志回退默认悬赏金，不阻断开战。
- 回归：新增 `tests/test_bounty_reward.py`（粉末 8 项取最小 893、砂糖 4 项取最小 2,786、切换按钮模板、完整点选流程）4 项全通过。

### 17. 蛋糕犬大集合 + 贝艺廊售罄改按购买键判定（2026-12-23 凌晨，v1.5.45）
- **贝艺廊「红色高级灵魂石」被误判售罄（用户截图 MuMu-20261222-223215-798）**：
  - 现象：左侧大格明明有货（库存 3、绿色 2,000 按钮在），日志却按「售罄」跳过不点不采集。
  - 根因：售罄判定用整格红占比（阈值 0.05 / 手机大格 0.03），而高级灵魂石图标本身是亮红色——实测整框红占比 PC 0.060、手机 0.034 → 直接超阈值误判。
  - 修复：用户口径「未售尽的下面有购买键，上限的没购买键」。新增 `beads_price_button()`：价格按钮位置强绿像素 ≥250 才算有货（两张实机截图 14 格实测：有货 759~2995、上限/售罄 0）；无按钮直接判买不了（原因「无购买键」），有按钮再用红斜条两侧竖条占比兜底（两侧 0，红色图标不再参与）；手机版同步（`功能/贝艺廊.js` 的 `priceButtonOn` / `cellSoldOut`）。
  - 回归：`tests/test_dog_party.py::test_beads_soldout_by_price_button_and_ribbon`（含旧判据误判值 0.060 锁死）+ 夹具 `dp_08_beads_ok.png` / `dp_09_beads_limit.png`。
- **新赛季活动：蛋糕犬大集合（PC `app/tasks/dog_party.py` / 手机版 `功能/蛋糕犬大集合.js`）**：
  - 流程（用户 7 张实机截图 + 口述）：冒险 → 全新模式 →「蛋糕犬大集合」卡片 → 自动走过去 → 小游戏选择页（左：蛋糕犬大集合 / 右：伐木游戏）→ 点左边 → 活动页 →「游戏开始」（-1 票）→ 匹配浮层（正在搜寻…/取消配对）→ 游戏内挂机 → 结算页「游戏结果」→「离开」→ 回活动页循环，清完票当天完成。
  - 开放时间：每天 10:00–12:00、22:00–24:00 各 2 小时；未开放时点卡片只进广场、不走小游戏 → 窗口外直接约到下一个开放时段（PC `defer_until` 不算失败；手机主循环窗口外跳过），窗口内强制立即到点并排到所有任务最前。
  - 调度改造：PC `Task` 基类加 `in_priority_window()/next_priority_at()/defer_until`；`runner._task_due` 窗口内=0、窗口外=下一个开放时刻；主循环按优先级排序，defer 分支不记失败不存失败图并清掉旧失败重试；手机 `主.js` 加 `taskUrgent/taskNextOpen`、任务顺序排序、窗口外跳过、广场 deadline 用 `nextOpenMs()`。
  - 安全：只点模板确认的界面（结算/匹配/选机/活动页/冒险页/主界面）；匹配 120s、整局 420s、点开始 10s 无效重试 3 次后判票完；`MAX_GAMES=8`；跨 0 点清票不写新一天完成。
  - 模板：`res/dog_party_{card,select,start,title,matching,leave}.png` 两端同源；`test_template_discrimination` 矩阵验证只在自己截图命中。
  - 回归：新增 `tests/test_dog_party.py` 10 项 + 夹具 `tests/fixtures_dp/`；全 14 个测试脚本 rc=0。

### 18. 按 12-23 运行日志修 8 项（2026-12-23 凌晨，v1.5.46）
- 数据来源：`调试/日志/127_0_0_1_16416|16448/2026-12-23.log`（00:09–00:42 一轮，旧 exe 为 12-22 04:41 打包的 v1.5.44）+ 6 张失败截图（两张「世界地图」页、两张安卓桌面、一张悬赏胜利横幅、一张矿山）。当天贝艺廊仍走旧判据出现 3 次误判（红 0.224/0.069/0.060），需重新打包后实跑验证 v1.5.45 修复。
- **模拟器掉线自愈**：00:40 两台实例同时 adb 掉线 → 重启后又停在安卓桌面 → 任务按返回键空按 8 次失败（每日悬赏 521s/849s 未完成、矿山失败，后 10 个任务没跑到）。
  - `Device.cap()` 加 `cap_fail_streak`、失败日志限流（首次 + 每 10 次）与退避（0.35s×n，≤2s）、恢复日志。
  - `InstanceRunner` 加 `_device_lost()` / `_recover_device(max_wait=180)`；任务前掉线先恢复，任务中途掉线恢复后重跑本任务一次（不记失败、不进 10 分钟重试）。
  - `nav.back_to_main` 未知分支发现 `front_pkg != GAME_PKG` → `dev.ensure_game()` 拉起游戏。
- **区域地图选关页**：`nav.world_map_btn(img)`（「世界地图/大陆探险日志」+ 右下「前往王国」）→ 直接点「前往王国」；竞技场 `_leave_arena` 也复用。
- **标题页连点**：`back_to_main` 点过「点击开始」后 15 秒内只等不再点（当天 16416 连点 3 次白耗 18s）。
- **悬赏入场券**：使用后游戏直接开打，旧流程又 `_start_fight` 等准备按钮 20s + 盲点 2 次（16448 00:32 白耗约 55s + 失败图）。加 `_in_fight_or_settle`（战斗/结算按钮/胜利失败横幅），使用后直接等结算；`_in_battle` 倒计时区域补左上。
- **悬赏预算**：`bounty_max_fights=6`、`bounty_max_minutes=7`（0=不限），设置面板加两项；到点收工并日志说明剩余票下次打。
- **竞技场胜负漏记**：16448 三场「胜0 负0」——`_record_result` 不再要求 `battle_seen`，只要 `settle0` 为真就读横幅。
- **许愿树刷新不生效**：16416 槽位4 连续 3 轮、16448 连续 4 轮点了没变化 → 模板阈值 0.78→0.85，点后等 1.1s 校验倒计时，未生效补点一次。
- **商店空屏**：道具页/贝艺廊连续 2 屏 0 新货即停（16416 道具页第 4/5/6 屏白扫）。
- **杂项**：悬赏「今日不再显示」先判已勾 + 偏移补到 5 个；研究室自动选择后空队列存 `lab_auto_empty` 图。
- 回归：新增 `tests/test_opt_20261223.py`（5 项：区域地图实机图 003004、悬赏胜利横幅 003301、Device 失败计数/退避/恢复、runner `_device_lost`、预算默认值）+ 夹具 `tests/fixtures_opt/`；全部 15 个测试脚本 rc=0。

### 19. 修 v1.5.46 主循环 UnboundLocalError: took（2026-12-23 晚，v1.5.47）
- 现象：打包 v1.5.46 挂机后，跑完第一个任务就报「主循环异常退出：UnboundLocalError: cannot access local variable 'took' where it is not associated with a value」，进程心跳还在但任务全部停掉，日志从 02:58 起反复出现，挂一天没跑到任何任务。
- 根因：第 18 节给 runner 加「设备掉线恢复后重跑本任务」时，把原本无条件的 `took = time.time() - t0` 放进了 `if self._recover_device():` 分支（后面整理时又删掉了兜底行），导致不发生掉线重跑的普通任务走完就在 `log("[%s] 完成，用时 %.1fs" % (..., took))` 抛 UnboundLocalError，直接跳出 `_loop_body`。
- 修复：`app/core/runner.py::_loop_body` 在任务执行/重跑块之后**无条件**计算 `took = time.time() - t0`；新增 `tests/test_opt_20261223.py::test_loop_body_took_always_assigned`，用 AST 锁死「`run_order` 循环体顶层必须先赋值再读取 took」。
- 回归：6/6 通过；全套 15 个测试脚本 rc=0。重新打包 v1.5.47 → 本地覆盖更新 → GitHub Release + CDN@v1.5.47（增量基线 v1.5.46）。

### 20. 铁匠塔109层漏识别 + 打法表校正 + 失败关卡收集与补星策略（2026-12-23 晚，v1.5.48）
- 用户反馈：「地图 铁匠塔：从下往上扫完整塔没有可重打的未满三星关卡（200层未开放）→ 右侧箭头换下一个塔，我都看到109有新关卡，识别不到」。
- 实机排查：16448 切到铁匠塔地图，`_scan_nodes` 能正确把「铁匠塔第109层」判为 `open`（0金星/3暗星），保存夹具 `tests/fixtures_st_map_tj109.png`。根因不是星级识别，而是 `_map_scroll` 在双实例负载下偶发一次 swipe 未生效，`_scan_tower` 用「相邻两屏像素签名差 <0.8」把这次失效误判为「已到底」，于是从半山腰开始往上扫，低层整段跳过。
- 修复 `app/tasks/star_tower.py::_map_scroll`：滑动后校验 `_map_sig` 差分 ≥2.5，未移动自动补滑最多 3 次；把是否真正移动写入 `_last_scroll_moved`。`_scan_tower` 改为连续 2 次补滑仍不动才判定到达底部/顶部，去掉单次签名差提前 break；`max_swipes` 24→32；增加每屏扫描日志。
- 用户纠正阵容：提供校正版 `C:/Users/Administrator/Desktop/星星塔全打法.txt`，逐层比对后修正 PC `app/tasks/star_tower.py` 与 APK `功能/共鸣星星塔.js`：月遮塔131（第4位烟熏起司饼干→百合饼干，第5位保留意大利宽面）、月遮塔159（第2位永恒砂糖→百合饼干）；其余全部一致（别名按游戏全名归一化：恶魔饼干→淘气饼干、薄荷饼干→薄荷巧克力饼干等）。桌面导出 `星星塔全塔阵容核对.txt`。
- 用户新策略：「收集失败关卡；所有塔打到200层再补两星关卡，没有打到200就优先打没打过的关卡」：
  - 新增 `data/star_tower_state.json` 持久化 `failed`（塔→层→次数/时间/原因）与 `200`（各塔200层开放状态）。
  - `_record_fail` 在结算页读到「失败/战败」、开战未成功、结算异常时累计记录并打日志。
  - `_cand_class`：未全塔到200 → 0金星（没打过的新关）> 2星 > 1星；全塔已到200 → 2星（补两星）> 1星 > 0星；同级按最低层。
  - `_scan_tower` / `_pick_target` 全塔扫描并按跨塔最优选择，找到最高档即可提前收工；四塔均无未满关卡才回退到刷200（保留月遮塔200两套阵容）。
- 回归：`tests/test_opt_20261223.py` 新增 5 项（铁匠塔109实机帧、滑动补滑、单次 stall 不提前 break、优先级规则/跨塔选择、失败关卡持久化），10/10 通过；全部 15 个测试脚本 rc=0。

### 21. 新赛季「3周年纪念庆典」三合一功能（2026-12-24 凌晨，v1.5.49）
- 用户提供 19 张全流程实机截图，要求新增「周年庆典」大功能，详细配置里把三个小功能列出来可勾选是否做、默认全部勾选。
- PC `app/tasks/anniversary.py`（key=anniversary，daily=True，轮询 60 分钟）+ APK `功能/周年庆典.js` 双端实现，模板两端同源（`res/anniv_{entry,hub_balloon,hub_dice,hub_museum,story_skip,dice_checked,dice_unchecked}.png`，从实机图裁剪）：
  - 入口：主界面右侧「周年庆典」按钮（模板 anniv_entry.png，角标数字会变用 0.72 阈值 + 主界面 OCR 双确认）→「3周年纪念庆典」大界面。
  - 子功能 1「特别热气球」：点大界面中央热气球图标 →「3周年庆典探险基地」→「探险开始」；发车后大界面中央变为 22 小时倒计时（一天一次，明天再来），后续若有结算层走通用处理。
  - 子功能 2「苹果糖饼干的幸运骰子」：点**上方骰子图标**（不是文字）→ 勾「一次使用所有骰子」（绿色勾像素/OCR 判定）→ 点右下「掷骰子」（按钮有「免费」/「40/1」两种）→ 使用弹窗「最多」+「一次使用所有骰子」→「投掷完毕 / 点击完成」循环到骰子用完。OCR 把「骰子」认成「般子」→ `_norm` 统一归一。
  - 子功能 3「3周年纪念展」：点**上方画框图标** →「一次回忆」→ 弹窗「最多」+「回忆拼图」→「已获得 / 点击以继续」→ 可能弹「自选宝箱已移至仓库 / 确认」→ 动画点右上跳过（模板 anniv_story_skip.png）→ 绿色「领取」→ 右侧箭头去下一个；「以下道具不足 / 确认」→ 今日完成明天再来。
- 勾选配置：PC `settings.DEFAULTS` 新增 `anniv_balloon/anniv_dice/anniv_museum = True`，`main_window._show_task_desc` 加三项 QCheckBox；APK `lib/配置.js` 新增 `getAnnivOn/setAnnivOn`，`主.js` 加 `cfgAnniv` 点击勾选行。两端 `config.TASK_ORDER` / `主.js TASKS` 末尾登记 `anniversary`，老配置首次加载自动补上。
- 安全闸：所有点击前先 `_classify` 识别界面，只点白名单界面上的已确认按钮；右上角货币栏禁点，认不出只观察/存现场图停手。
- 回归：`tests/test_anniversary.py` 5 项 + 16 张实机夹具 `tests/fixtures_anniv/`，16/16 界面分类通过、模板与按钮位置全通过；全套 16 个测试脚本 rc=0。

### 22. 问题收集：步骤不一致现场（截图 + 上下文日志）2026-12-24，v1.5.50
- 用户：失败截图看不出什么，其他活动跟给定步骤不一致的地方（星星塔失败、星星塔找不到塔等）都要收集，后续分析再改脚本。
- 新增 `app/core/issues.py`：记录写 `调试/问题收集/<日期>.jsonl`（程序分析）+ `<日期>.md`（人看），每条含 时间/实例/任务/类型/说明/extra/截图路径/最近 40 行日志；同实例+类型+说明 60 秒去重。
- `Device`：`task_label`（runner 进任务写入）+ `_log_tail` 环形缓冲；`note_issue(kind, detail, extra, tag, img)`；`_shot_unrecognized` 命中的同时进问题收集。
- runner：任务抛异常记「任务运行异常」（带 traceback），任务未完成记「任务未完成」；进入/结束任务清 `task_label`。
- 星塔显式收集：`_record_fail` →「星塔失败关卡」（塔/层/原因/次数/星数）；`_pick_target` 塔名认不出→「星塔找不到塔」、切塔失败→「星塔切塔失败/找不到下一个塔」、四塔无候选→「星塔找不到可打关卡」；`run` 两处没到地图→「星塔找不到塔/地图」。
- APK 同步：新增 `lib/问题收集.js`，`主.js` 日志 feed + autoSnap 进收集；`功能/共鸣星星塔.js` 失败关卡/找不到地图/塔名认不出/切塔失败/开战未成功/结算未完成全进收集。
- 回归：新增 `tests/test_issue_collect.py`（note_issue 上下文+去重、日志兜底、星塔失败入库、找塔分支存在性），全套 17 个测试脚本 rc=0。

### 23. 界面精美化与灵动化（2026-12-24，v1.5.51）
- 用户：软件 UI 再优化得精美灵动一点，参考了 PySide6-SiliconUI / PyOneDark / BackDrop 等开源方案的思路（玻璃质感、悬停反馈、微动效），不引入第三方依赖，全部用 PySide6 原生控件+QSS+属性动画手写。
- `app/ui/theme.py`：调色板补全 Disabled 状态色，强调色 #7A6BFF→#5B8CFF。
- `app/ui/main_window.py`：
  - STYLE：面板/卡片/物品卡改纵向渐变玻璃质感，圆角 18/13/11；卡片悬停变亮+紫边，选中态斜向渐变+左侧光条；导航选中态胶囊渐变+左侧高亮；主按钮悬停/按下/禁用三态；按钮按下紫色反馈；输入框聚焦高亮；提示框/菜单/滚动条悬停/复选框渐变勾选样式。
  - BackgroundWidget：缓存缩放底图（不再每帧缩放），叠纵向渐变暗幕 + 左上紫蓝径向柔光；无壁纸时改渐变底。
  - 顶栏标题旁新增版本号徽章 `vX.Y.Z`；「全部开始」主按钮加紫色柔光投影。
  - 切页 `_on_page_changed`：同步左侧导航选中态 + 200ms 淡入（QGraphicsOpacityEffect + OutCubic，结束后摘除 effect）。
  - 首次显示整窗 320ms 淡入（从托盘点出不重复）。
  - AccountCard 运行状态灯呼吸脉冲（_tick 400ms 变色，离线红/仅连接绿/运行动态绿）。
- 验证：py_compile 通过；离屏 QApplication 实建 MainWindow + 截图确认布局无异常；全套 17 个测试脚本继续 rc=0。

### 24. 方案 A 主面板（Bento 深色驾驶舱）+ 更新公告（2026-12-24，v1.5.51）
- 用户看过三套排版实例后选定「方案 A（Bento 驾驶舱）」的主界面，并提三点：
  1) 单项功能不要「实例」下拉，改为跟随当前选中/正在显示的实例（切画面即切单项目标，不用手动选）；
  2) 检测到更新也要有公告弹出来告诉玩家更新了哪些；
  3) 问热更新能否把 UI 一起更新。
- 重写 `app/ui/main_window.py`：
  - `STYLE` 全量换成 Bento 深色样式（面板 20 圆角深色渐变 + 细白描边，强调色 #7A6BFF→#5B8CFF，胶囊绿 #5FE3AE，小号 12px 正文密度）；背景 `BackgroundWidget` 暗幕加深（alpha 172/198/224）保证深色卡片对比。
  - `_build`：去掉底部悬浮 Dock；顶栏 = 图标+小鸡辅助+vX.Y.Z | 横向页签(账号/任务/激活/设置) | 壁纸·已选/在线胶囊/⚙。
  - `_build_accounts_page` 改三列：左=实时画面卡（头像/账号/ADB/状态胶囊 + 画面内浮层标签 + 开始/停止/删除/连接/模拟器实例 + 状态）+ 运行日志卡；中=账号卡（在线计数 + 列表 + 添加实例）与单项功能卡；右=任务配置卡（新增 `RingWidget` 圆环 + 已勾选/未勾选/轮询间隔 + 「配置 ›」）、全局控制卡（全部开始/暂停/全部停止 + 新增 `ToggleSwitch` 三开关：隐身窗口/开发模式/自动检查更新）、系统卡（壁纸/adb/问题收集/授权状态）。
  - 单项功能：删掉 `cb_solo_inst` 下拉与「显示该窗口」按钮，改只读标签 `lb_solo_inst`（跟随 `_selected`）；`_refresh_solo_insts / _load_solo_config / _solo_inst` 全部按当前选中账号的 serial 取；`_tick` 同步状态。
  - 旧 `btn_ghost / cb_dev_bar` 保留为隐藏代理控件，与右侧开关双向同步（`_apply_ghost / _toggle_ghost / _toggle_step_shots`）；`_render_license` 同步系统卡授权状态；`_refresh_sys_card` 跟壁纸/adb 设置刷新。
- 更新公告（`app/ui/announce_ui.py / update_ui.py / core/updater.py / main_window.py`）：
  - `AnnounceDialog` 新增 `mode="found"`（顶部「当前 → 新版·增量/全量大小」、正文 notes 分段、按钮「稍后再说 / 立即更新」、「忽略此版本」只在稍后时生效）与 `extra` 参数；底部提示改独占一行防挤压。
  - `UpdateFlow._on_checked` 用 `AnnounceDialog(found)` 取代原 QMessageBox.question（不再截断 900 字），并把 `announce_version/announce_notes/announce_seen` 写进 `update.json`；`_on_downloaded` 先弹 `AnnounceDialog(update, 10 秒倒计时)` 再覆盖并退出（修掉旧顺序下弹窗与 800ms 退出竞争的问题）。
  - `updater.set_announce_snoozed()` 落盘「忽略此版本」；主窗口 `_maybe_show_whatsnew()` 启动 1.6s 后检查 `announce_version == APP_VERSION 且未 seen/未 snooze` → 弹 `mode="after"` 公告并记 seen。
  - 回答用户：热更新 delta 以 exe+_internal 为基准，界面代码都在 exe 里 → 能随更新一起换新 UI；用户壁纸/data/调试不会被覆盖。
- 验证：`_shot_ui.py` 实窗口抓图确认主界面、任务/设置/激活页、公告弹窗渲染正常；全套 17 个测试脚本 rc=0。

### 25. 卡顿根因排查（截图方向/等结算超时/星塔扫描慢）+ 星塔提速与每账号星级记录（2026-12-24 上午，基于 v1.5.51 未打包改动）
- 数据来源：`调试/日志/127_0_0_1_16416|16448/2026-12-24.log` + `调试/问题收集/2026-12-24.md` + 15 张现场失败截图。
- **用户反馈**：实例「停留在一个界面几十秒/卡住」；星星塔滑动查找慢；宝物第三个在下面要滑到底；悬赏「选最少」是否正常；给每个账号加星塔每层星级记录。
- **根因 1：定时重启后截图变成旋转 90° 的竖屏帧**。16448 03:55 定时重启后，MuMu/adb 连续约 2 小时返回 1080×1920 竖屏帧（横屏画面逆时针转 90°）。`Device.cap()` 无方向校验，`self.h,self.w` 被设反，所有模板/OCR 坐标全错位；04:06 起 `_settle` 反复「还没认出主界面」，05:22 开始放行 24 个任务，公告弹窗 X（旋正后 @0.927,0.075 模板分 0.893）认不出，连按返回 8 次关不掉，生产 635s / 领取免费奖励 373s / 许愿树 352s / 热气球 204s 四个任务全废。
  - 修复：`app/core/device.py` 新增 `normalize_frame(img)`，`h>w` 时 `cv2.rotate(img, ROTATE_90_COUNTERCLOCKWISE)` 旋正为横屏，在 `Device.cap()` 统一入口调用；`frame_rotated_streak` 计数 + 60 秒限频日志「截图方向异常（竖屏帧）→ 已自动旋正为横屏」。方向由实机竖屏公告夹具锁死（顺时针会让文字上下颠倒、X 模板分掉到阈值下）。
  - 配套熔断：`app/core/runner.py::_settle` 连续 3 次认不出主界面且非 gate/kicked 时标记 `_settle_block="unknown"` 并进问题收集；主循环遇 unknown 暂停本轮任务 60 秒、不放行 24 个任务盲点，连续 3 轮 `force_stop + ensure_game` 重启游戏自愈。
- **根因 2：悬赏等结算超时太紧**。16416 04:47 与 16448 06:15 两场战斗都打约 3 分 15 秒才出「胜利」横幅，旧 `_wait_settle(dev, 200)` 刚好撞线 → 判失败、白耗 10 分钟重试。现放宽到 280s，`battle_n > 140`（约 280s），总预算仍由 `bounty_max_minutes=7` 兜住。
- **根因 3：星星塔滑动查找慢**。每滑一屏对同一帧做 4 次全屏 OCR（`_map_scroll` 入口 `_classify(pre)`、`_gswipe` 内 `_classify(pre)`、滑动后 `_classify(cur)`、`_scan_tower` 下一轮 `_ocr(cur)`），外加固定睡 1.1/1.5s。
  - 修复：`_map_scroll` 新增 `pre_its/pre_state`，用 `self._last_map_its/_last_map_state` 按帧复用 OCR，每屏只做 1 次全屏 OCR；滑动后改 0.22s 轮询「画面已移动且停稳」立即返回，保留 `_gswipe` 安全闸与补滑校验。
- **宝物模板查找顺序纠正**：`_find_visible_treasure` 旧版一页没中立刻回退逐格点 16 格（8 秒+ 易点歪）。改成先回到列表顶部、逐页往上滑到底找 `treasure_{whistle,book,clock}.png`，全列表模板都没命中才回退逐格点开读名字；紫闹钟在第二页实测 `treasure_clock.png` 1.00 命中。
- **每账号星塔每层星级记录**：新增 `data/star_tower_stars.json`（按 serial 分键，塔→层→星数 0/1/2/3，locked 不记）。`_bind_stars/_record_stars/_save_stars` 扫描时逐屏记录、扫描结束统一原子落盘；`_tower_is_all_full`（200 层 3 星且已记录层全 3 星、≥10 层）→ `_scan_to_200_fast` 直接滑到顶刷 200，不再逐屏滑下去找补星；未通关时同级优先更高层新关（打最新的）。与旧 `star_tower_state.json`（failed/200）并存，互不干扰。
- **悬赏「选最少」实机核查**：12-23、12-24 共 6 次（16416 3 次 + 16448 3 次）全部读全数量并点中最少项，0 次回退默认：如 16448 06:15:43 `砂糖结晶 持有 3037/2559/575/4624 → 选最少的第 3 个 575`。实机路径均为「砂糖结晶」，「技能粉末」仅单测覆盖尚未实机跑到。
- **擂台赛「排名变动」弹窗加入识别**（用户实机图 `MuMu-20261224-062848-558.png`）：居中无 X、只有绿色「确认」@(0.50,0.696)，盖在糖果擂台赛主界面上；旧逻辑 `_on_ca_main` 只认左上标题+右下「挑战」→ 误判 `ca_main` 点「挑战」被弹窗挡住，`CONFIRM_MODAL_WORDS` 也不含「排名变动」。修复：`nav.CONFIRM_MODAL_WORDS` 加「排名变动/排名变化」、`_confirm_modal_scan` OCR 区域上扩到 y=0.18（标题 @0.284）、`confirm_modal_open(img, its)` 支持复用 OCR；`candy_arena._classify` 提前返回 `confirm`（安全闸拦住其他点击），`_to_arena` 与 `run()` 挑战等待循环调 `dismiss_confirm_modal` 点「确认」。
- 回归：新增 `tests/test_frame_orientation.py`（3 项，含竖屏夹具 `tests/fixtures_orient/orient_announce_portrait.png`）、`tests/test_star_tower_scroll_speed.py`（2 项）、`tests/test_star_tower_stars.py`（4 项）、`tests/test_confirm_rank_modal.py`（2 项，含夹具 `tests/fixtures_confirm_rank.png`）；同步更新 `tests/test_opt_20261223.py` 的 Dev 帧序列以适配轮询模型；全套 21 个测试脚本 rc=0。

### 26. 弹窗返回键优先 + 方案 A 全页改版 + 任务完成情况明细 + 小狗邮箱 3 次机会（2026-12-24 上午，基于 v1.5.51 未打包改动）
- **弹窗关闭改为「返回键优先」**（用户明确反馈「我都说了优先返回键，擂台赛卡死一直点 X 关不掉弹窗，明明返回键能直接关掉」）：实机日志 06:30–06:37 显示反复点 `关闭弹窗 X (分0.86) @(0.977,0.058)` 16 次，糖果擂台赛/实证战场失败。改 `app/core/nav.py`：`close_any()` / `settle_into_game()` / `back_to_main()` 先 `dismiss_confirm_modal()`（有 X 的居中确认弹窗点绿色「确认」），否则先 `dev.back()`；`back_to_main` 连续返回 2 次仍无效才尝试弹窗自己的 X，绝不点页面右上 X。`tests/test_confirm_rank_modal.py` 新增 `test_close_any_prefers_back_over_x`，3/3 通过。
- **方案 A 全页落地**（用户指出「UI 怎么就账号主界面改了，任务激活那些没有按方案A_详细配置.png 改动」）：
  - 任务页 `_build_tasks_page`：三列 Bento，左列两列任务卡（含状态徽章 + 明细 + 轮询倒计时）、中列「专属设置 + 今日完成情况」、右列物品库 + 单项入口。
  - 激活页 `_build_license_page`：左大授权状态卡（`QProgressBar` 进度条、`_render_license` 同步）+ 右列卡密激活/授权说明；设置页 `_build_settings_page`：三列壁纸预览/运行选项（ToggleSwitch）/adb 与关于，新增 `_browse_adb_quick()`。
  - 修复 `_build_license_page` 漏导入 `QProgressBar` 导致的 `NameError`；修复 `_clear_layout` 只 `deleteLater` 不 `hide` 导致的「专属设置」重复渲染幽灵控件。
- **账号页删掉右下角「系统」卡**（壁纸/adb/问题收集/授权状态），并把「任务配置」小窗改成带滚动的每项状态清单：圆环 + 已勾选/未勾选/下次轮询 + 今日完成概览 + 26 项任务的完成情况/明细/倒计时，和任务页同源。各列卡片改紧凑自适应，减少深色卡片内的大片空白。
- **每任务完成情况明细与轮询倒计时**（`app/core/progress.py` 新增 + `runner.py` 接入 + `_refresh_task_progress` 每秒刷新）：
  - `TaskProgress(serial)` 按账号持久化 `data/progress_<serial>.json`（今日完成/失败次数、最近明细、逐条明细，保留 7 天）；runner 任务执行期收集本轮日志，`extract_detail()` 自动提取成果行（如「邮箱领取「魔法粉末」」「每日悬赏第 3 关完成」），无需改 26 个任务文件。
  - `task_due_map(serial, keys, ...)` 与 `_task_due` 同源，按 `task_last` / `@due` / CD 子键 / 每日完成标记算每项倒计时；今日已完成显示「今日已完成」，未到点显示 `12:30` / `1:05:20`，已到点显示「待运行」，执行中显示「进行中」。
- **小狗邮箱「一天 3 次机会」策略**（用户澄清机制：两小时刷一次，但领满 3 次后当天无法再进邮箱小狗，只领玩家物品库勾选的；22:00 轮次三次没领完就随便领一个）：
  - `app/tasks/plaza.py`：新增 `MAIL_DAILY_MAX=3`、`is_last_mail_window()`（21:40–21:59 = 22:00 轮次）、纯函数 `pick_mail_offer(names, prefs, got, forced)` 与 `match_offer_names()`；`plaza_state_<serial>.json` 按天记 `mail_got` 与 `mail_got_items`（时间 + 礼物名）。
  - 非 22:00 轮次：只领物品库勾选的礼物（勾选顺序即优先级），没勾选一律不领、留次数等下个窗口；满 3 次 `mail_due()` 返回 False，runner 不再进入邮箱。`22:00 轮次`且今日 < 3 次：不挑，随便领一个把次数用掉（仍优先勾选中的）。
  - UI 任务行与「今日完成情况」卡直接显示「邮箱 2/3 · 06:05 领「神秘礼盒」」及逐条领取记录。
- 回归：新增 `tests/test_mail_progress.py`（6 项：决策分支、22:00 兜底、mail_due 满 3 次、日志明细提取、进度持久化、倒计时映射），6/6 通过；离屏 `QApplication` 实建 `MainWindow` 逐页截图核对账号/任务/激活/设置四页排版；全套 22 个测试脚本 rc=0。

### 27. 账号页全局控制移到左列 + 任务配置拉长对齐 + v1.5.52 发版（2026-12-24 上午）
- 用户要求：「把全局控制放到左边，然后任务配置对齐拉长，然后不用测试了这个改好直接更新」。
- `app/ui/main_window.py::_build_accounts_page`：
  - 「全局控制」卡从左列外（原右列下方）移到**左列实时画面下方**（画面/日志之间），横向两栏布局：左栏标题+全部开始+暂停/全部停止，右栏隐身窗口/开发模式/自动检查更新三开关，压缩高度；左列比例 预览 10 : 日志 5。
  - 右列只剩「任务配置」卡并 `right.addWidget(task_card, 1)` 拉长占满整列，与左列顶部/底部对齐；`mini_task_scroll` 由固定 206px 改为最小 160px + Expanding，滚动清单随卡片拉长自适应填充。
  - 中列不变（账号卡 + 单项功能卡 + 底部 stretch）。
- 本次 v1.5.52 首次打包发版，合入第 26 节全部改动（返回键优先 / 方案 A 全页 / 任务完成明细+倒计时 / 小狗邮箱 3 次机会策略）。
- 验证：`py_compile` 通过；离屏实建 MainWindow 截图确认账号页新布局；按用户要求本轮不重跑测试套件（上一轮 22/22 全部通过，仅 UI 布局变更）。
- 发版：`app/version.py` 1.5.51→1.5.52；`build_exe.py` 混淆打包到 `release/out/dist_v1.5.52`；`make_release.py --dist ... --base ... --base-version 1.5.51 --upload` 上传 GitHub Release + CDN；构建桌面安装器；本地覆盖 `D:\小鸡辅助`（保留 data/installed.txt/调试）；`tidy_dev.py`；git commit。


### 28. 周年庆典模板按裁剪规则重裁（2026-12-24 07:30，v1.5.52 发版同日）
- 用户质疑 `anniv_hub_museum.png / anniv_hub_dice.png / anniv_entry.png` 等模板背景过多，未按开发文档第四节「只保留稳定不变部分、不带边框/多余背景」规则裁剪。
- 重裁 7 个模板（PC `res/` 与 `小鸡辅助-APK/res/` 同步，旧模板备份 `_开发归档/tpl_backup_anniv/`）：
  - `anniv_entry.png` 269×184 → 64×69：只留「周年庆典」白字（去掉小熊/金币/角标数字）。
  - `anniv_hub_balloon.png` 307×388 → 95×90：只留热气球红色花形徽标（无气球边缘/天空）。
  - `anniv_hub_dice.png` 211×173 → 59×76：只留骰子主体左上部分与暗红底，避开右下角被大界面飘落彩纸遮挡的区域。
  - `anniv_hub_museum.png` 211×184 → 80×71：只留金色画框图标（无圆底/角标/周围场景）。
  - `anniv_story_skip.png` 115×83 → 55×36：只留双三角+竖线跳过图标。
  - `anniv_dice_checked.png` / `anniv_dice_unchecked.png` 105×76 → 67×66：只留复选框（去掉右侧文字白条和大片绿色底）。
- 验证（1920×1080 实机图）：entry 1.000（013901 与 015922 两个不同角标号主界面）、balloon 1.000（013908）、dice 1.000（013923/013908）与 0.923（014212，彩纸遮挡右下角，旧模板仅 0.803 不达阈值 0.86）、museum 1.000（3 张 hub）、skip 1.000（014328）；负样本最高：dice 0.571 / museum 低分 / balloon 无假命中；`tests/test_anniversary.py` 5/5 PASS（含 hub_cd 不误命中）。
- 模板坐标中心变化（均由匹配中心直接点击）：entry (0.866,0.775)、balloon (0.503,0.312)、dice (0.178,0.339)、museum (0.752,0.386)、skip (0.937,0.069)，均落在目标图标可点区域内；`anniversary.py` 的 BOX/THR 无须改动。
- 发版收尾：新模板已重新打入 `dist_v1.5.52`（build_exe.py RC=0）并重新上传 Release（`xiaoji_v1.5.52_win64.zip` 精简包 15.89MB + `delta_v1.5.52_from_v1.5.51.zip` 0.66MB + `manifest_v1.5.52.json` + `patch_v1.5.52_from_v1.5.51_exe.bsdiff` 1.99MB）；CDN 走 `cdn_api_push.py --tag v1.5.52` 成功（401/201，TAG be54a0d2）。本地已覆盖 `D:/小鸡辅助`（旧版 PID 7964 占用 `_internal/libcrypto-3.dll` 导致 robocopy 重试卡住，taskkill 后 `/R:1 /W:1` 复制完成）并启动新版 PID 31196（app.log `启动 PID=31196 frozen=True`）。

### 29. UI 布局再调整（全局控制回中列 / 任务清单按轮询排序 / 任务页上下排布 / 激活页填充）（2026-12-24 08:00，v1.5.53）
- 用户反馈：
  - 「全局控制放在中间就是单项功能下面，不是最左边」→ 账号页全局控制卡从左列移到**中列单项功能卡下方**，由横向两栏改为纵向（标题+全部开始+暂停/全部停止+三个开关），适配 254px 中列宽度；左列只留实时画面(10)+运行日志(5)。
  - 「任务配置右边的排序按轮询时间最接近要做的任务的排最上面」→ `_refresh_task_progress` 对账号页 `mini_task_rows` 动态重排（仅顺序变化时 remove/insert，避免抖动）：进行中(-1) → 待运行 due<=0(0) → 倒计时升序(1) → 今日已完成(2) → 未勾选(3)，同档按 TASK_ORDER 稳定排序。
  - 「任务的详细配置跟物品库把剩下的位置全填满……物品库在下面，详细配置在上面，不要左右排布」→ 任务页由三列改两列：左列任务配置(stretch 4)；右列上下排布：上「专属设置 + 今日完成情况」卡(stretch 5，`form_scroll` 去掉 maxHeight 改 Expanding、今日明细最小高 72)，下「物品库」卡(stretch 5，`lib_box` 去掉 maxHeight 210 改 Expanding)，底部单项功能压缩为一行入口条。
  - 「激活页面的空白区域也太多了吧，太空太生硬了」→ 重写 `_build_license_page`：左侧授权状态大卡（当前授权主视觉 + 进度条）+ 2×2 概览磁贴（授权模式/到期时间/设备码）+「试用版包含」8 项功能清单（行等比铺开填满）；右侧「卡密激活」+「激活步骤」三步卡片（等比拉伸）+「授权说明」2×2 磁贴。`_render_license` / 初始化同步把 `lb_lic_end`、`lb_lic_dev` 改为纯值（不再带「到期时间：/设备码：」前缀，磁贴标题单独显示）。
- 验证：`py_compile` 通过；离屏 `MainWindow` 1366×800 截图确认账号/任务/激活三页无大片空白、布局正确。
- 发版：`app/version.py` 1.5.52→1.5.53；`dist_v1.5.53` 打包 RC=0；本地覆盖并启动 PID 34004；Release v1.5.53（`xiaoji_v1.5.53_win64.zip` 精简包 15.84MB + delta 0.61MB + manifest + patch 1.88MB）上传成功，CDN `bin-g-ice/xiaoji-cdn@v1.5.53` 同步成功；桌面安装器重建覆盖。

### 30. 账号中列拉长填满 + 任务页右侧两个可收缩窗口（详细配置 1/3 : 物品库 2/3）（2026-12-24 08:15，v1.5.54 / v1.5.55）
- 用户反馈：
  - 「中间的账号、单项功能、全局控制下面还是有空白部分，可以拉长账号然后填满」→ 账号页中列 `acc_card` 改为 `setSizePolicy(Expanding, Expanding)` 并 `mid.addWidget(acc_card, 1)`，去掉 `acc_scroll.setMaximumHeight(260)` 与 `mid.addStretch(1)`；账号卡自动撑满中列剩余高度，与左右列底部对齐（v1.5.54）。
  - 「详细配置的窗口小一点、物品库大一点，物品库看不全图标……改成可以收缩的两个窗口，全展开详细配置占 1/3、物品库占 2/3，收缩起来占一小条」→ 任务页右列重构（v1.5.55）：
    - 卡片头常驻：`btn_detail_toggle`（收起 ▾ / 展开 ▸）与 `btn_lib_toggle`；正文分别装在 `detail_scroll`（QScrollArea 包 detail_body）与 `lib_body`，收起只 `setVisible(False)` → 仅剩约 46~48px 标题条。
    - 详细配置正文改外层滚动（`detail_scroll` 内放说明/当前账号/`task_form`/保存提示/今日完成），不再用固定高度 `form_scroll`，面板 minimumSizeHint 降到 ~96px，才能被压到 1/3。
    - `_toggle_task_section(which)` + `_apply_task_section_stretch()`：列内顺序 = 详细配置(0)/物品库(1)/单项入口(2)/stretch(3)；都展开时 stretch=1:2（实测 216:432px @1366×800），只展开其一则占满，都收起只剩两条标题条；收起时卡片纵向策略改 `Maximum`。
- 验证：`py_compile` 通过；离屏 1366×800 截图核对：都展开（1:2）、收起详细配置（物品库 600px 拉满）、收起物品库（详细配置 602px）、都收起（两条标题条）均正常；中列账号卡拉长后底部对齐。
- 发版：v1.5.54（账号拉长）与 v1.5.55（可收缩窗口）均已 build、上传 Release（各自精简包 + 相对上一版 delta/manifest/patch）、CDN `xiaoji-cdn@v1.5.54 / v1.5.55` 同步成功、本地覆盖并启动新版。

### 31. 每日悬赏结算卡死 + 热气球倒计时显示 15 分 + 竞技场不读票改补票弹窗判完成（2026-12-24 08:34，v1.5.56）
- **每日悬赏打完卡在胜利画面**（用户反馈「以前都不会」）：实机 `MuMu-20261224-083557` 前一张胜利画面左上角仍显示战斗计时 `00:31.07`（帧 `_开发归档/截图/_live_16448_bounty.png`），16448 日志 08:30:41 后进入 `_wait_settle` 一直打印「战斗进行中，等它打完」不再结算。根因：2026-12-23 为修战斗中漏判新增的左上角 `MM:SS` 倒计时判据，在胜利/失败结算横幅出现后仍匹配到残留计时 → `_in_battle` 永远 True，直到 280s 超时才停。修复 `app/tasks/bounty.py`：新增 `_result_banner()`（OCR 顶部 `[0.30,0.06,0.70,0.32]` 胜利/失败/战败），`_in_battle` 优先判结算横幅 → False、再判 `bounty_leave/again` 模板 → False，然后才看左下「自动战斗」与倒计时；`_in_fight_or_settle` 复用 `_result_banner`。夹具 `tests/fixtures_bounty_victory_timer.png` 锁死 `_in_battle=False`。
- **热气球识别 4 小时但任务配置显示 15 分钟**：日志 16448 08:26:22「正在探险中，剩余 5小时11分」、16416 08:25:49「剩余 4小时09分」，`cd.set_sec("balloon", sec)` 正常；但 `runner.task_due_map` 只对 `_TASK_CD_KEYS` 映射里的子键（mine）读取冷却，`subs = _TASK_CD_KEYS.get(key)` 对 balloon/lab/train/wish/trade 为 None → 直接忽略主键同名冷却，按 `TASK_INTERVAL_MIN["balloon"]=15` 计算。修复：`subs = _TASK_CD_KEYS.get(key) or [key]`，与 `_cd_until_ms` 同源；验证 `balloon` 冷却 4h 时 `task_due_map` 返回 ~14415s。
- **竞技场（日常 `ArenaTask.run`）不读票**：16448 08:29「门票剩余：读不出 → 不点对手，收工」剩票不打。按用户要求（截图 `MuMu-20261224-083557-474.png`：补充8个/补充1个竞技场入场券 + 购买）：删除日常流程 `_tickets_left` 读票与提前收工分支，循环改为「有票一直打（上限 30 场），任意时刻 `_ticket_buy_open` 命中补票弹窗 → 关弹窗、`no_ticket=True`、任务完成」；`_ensure_list` 遇补票弹窗且不买票时关闭并返回 `"noticket"`（`_fight` / `_open_any_card` 逐层透传），避免误判列表/重复点卡。实机帧 `tests/fixtures_arena_buy_popup.png` 验证 `_ticket_buy_open=True`（`arena_buy_btn.png` 1.00 @(0.653,0.629)；OCR 补充8个竞技场入场券/购买）。单项刷场 `_run_solo(buy_ticket=True)` 不变。
- 回归：新增 `tests/test_bounty_arena_fix.py` 3 项全 PASS（胜利计时非战斗、balloon CD due_map、补票弹窗检测+不读票静态断言+确保 close）；`test_mail_progress` 6/6 PASS。
- 发版：v1.5.56 build RC=0 → 本机覆盖启动 PID 10260；Release v1.5.56（精简包+delta+manifest+patch）上传成功，CDN `xiaoji-cdn@v1.5.56` 同步成功；桌面安装器重建。

### 32. CPU 占用分析 + 蛋糕犬到点插队 + 周年庆典道具没用 + 星星塔恢复票继续打（2026-12-24 10:40，v1.5.57）
- **CPU 分析**（用户：才开两个、还隐藏窗口了，CPU 为什么高）：实测 20 逻辑核整机约 11~13%，其中 `小鸡辅助.exe` 约 22~44% 单核（约 1~2% 整机），MuMu 两个实例各 2~5% 单核。拆解：
  - 任务识别是主因：两个账号同时在跑高频点击任务（16416 海滩交易所约 1.5s 一次点击、16448 裂隙守护者/塔防每 1~3s 一次），每次点击 `tap()` 会 `invalidate()` 帧 → 重新 `mumusdk.capture_for_serial()`（全 1920×1080 RGBA→BGR，实测约 28ms 墙钟/5.8ms CPU）+ 模板匹配（全屏 `find_tpl` 150~225ms/次，局部框更快）+ 区域 OCR（约 0.3~1.4s/次，DML 已启用）。这类开销是自动化本身的成本，隐身窗口（`mumu.window.hide`）不会减少模拟器 VM 渲染，SDK 截图也照常工作。
  - 面板预览白耗：`_tick_preview` 只判 `isVisible()`，窗口**最小化**时仍为 True → 仍 4fps 截图+缩放+重绘（实测预览流水线 4fps ≈ 8.6% 单核）；且切到其它页面时预览控件不可见也在空转。修复：`_tick_preview` 增加 `isMinimized()` 与 `preview.isVisible()` 判断；新增 `_sync_preview_timer()` + `changeEvent`/`hideEvent`/`showEvent`：隐藏/最小化停表、窗口非活动降到 1fps、活动 4fps。
  - 隐藏时 UI 刷新：`_refresh_task_progress` 每秒对 60+ 控件 unpolish/polish 重算样式，窗口最小化/隐藏时跳过，恢复显示时 force 刷新一次。
- **蛋糕犬到点没插队**：10:00 窗口开放时 16448 正在跑 09:49 开始的裂隙守护者（单场约 10 分钟、共 5 票约 40 分钟），调度器只在任务之间检查，不会打断长任务；16416 则因周年庆典大界面回不了主界面（见下）从 09:58 卡到 10:20 重启游戏，10:23 才跑蛋糕犬，又遇主界面「传奇服装」广告弹窗盖住「冒险」→ 直接停手失败。修复：
  - `Task.long_running=True`（星星塔/裂隙守护者/竞技场/糖果擂台赛/刷图/每日悬赏/矿山）；`runner` 在启动长任务前若发现优先时段活动 ≤15 分钟（`PRIORITY_GUARD_SEC`）内开放 → 先等窗口（`_next_priority_in`），到点先跑活动。
  - 已在跑的长任务：`Device.yield_point()` + `PriorityYield(BaseException)`（`runner._priority_pending` 注入 `dev.yield_check`）；星星塔每场之间、裂隙守护者每场前、竞技场/糖果擂台赛每场之间调用安全断点，抛出让路异常 → runner 不记失败/不标完成，`_preempted` 集合让该任务活动做完立即到点继续（`_task_due` 返回 0）。
  - `dog_party` 主界面 `_tap_adv` 失败时先 `nav.find_x()` 点右上 X 关弹窗重试（最多 5 次），不再直接停手；实机夹具 `tests/fixtures_dp_main_popup.png` 验证 `find_x=0.815 @(0.977,0.059)`。
  - 周年庆典大界面底部「3.18% / 25% / 50% / 75% / 100%」被 `nav.scan_login` 的进度条判据（`cy>0.93 且含 %`）误判为资源下载中 → `back_to_main` 静默空等 20 分钟。修复：进度条只认含 `MB` 的文本；`tests/fixtures_anniv_hub.png` 验证 `loading=False` 且 `back_to_main` 会点右上 X(0.965,0.081)。
- **周年庆典骰子/纪念展一个道具没用却被标「今日完成」**：`_wait_state(dev, log, ("dice_main","hub"))` 把刚点完图标时尚未切换完成的 hub 立刻当结果返回 → 骰子/纪念展判「主界面未出现」跳过；`run()` 又无条件 `completed_today=True`。修复：`_wait_state` 增加 `hub_grace=2.5s` 宽限期（宽限期内忽略 hub）；骰子/纪念展等待目标扩充到 dice_use/dice_result、museum_get/recall/chest/shortage/story；热气球图标缺失且无倒计时返回 False；`run()` 汇总各子功能结果，任一未完成 → `completed_today=False`、返回 False 走 10 分钟重试，只有全部成功才标今日完成。
- **星星塔没打**：日志确认今天两号其实打过（16416 05:13-06:26 清 8 票、16448 09:17-09:42 清 7 票），但按 12-18 规则「票清空=当天完成、恢复的票当天不管」→ 早上清完一整天不再进。按用户新要求改为：0 票不写今日完成（`completed_today=False`），按 60 分钟轮询回来看，有恢复的票继续打；`tests/test_star_tower.py` 对应断言同步更新。
- 回归：新增 `tests/test_priority_and_anniv_fix.py` 8/8 PASS；全套 24 个脚本通过（`test_star_tower` 25/25）。发版 v1.5.57。


### 33. 游戏异常提示弹窗识别（「似乎发生了意想不到的问题…请重启游戏再试一把」）（2026-12-24 10:58，v1.5.58）
- 用户实机截图（`MuMu-20261224-104924-922.png`，夹具 `tests/fixtures_err_popup.png`）：蛋糕犬结算「游戏结果」页上弹出居中弹窗「哎呀！似乎发生了意想不到的问题，请再试试看呢。如果问题依旧，请重启游戏再试一把。」+ 绿色「确认」@(0.50,0.703)，遮住右下「离开」。
- 实测：`is_modal=True`（tl 56 / br 16 / ct 205）；OCR 两行正文 + 确认；`dog_party_leave.png` 在弹窗上仍 0.97 命中 → 旧 `_classify` 会判成 `result`，狂点被弹窗吃掉的「离开」并且每次 `games += 1`（8 次假点击直接标今日完成）。
- 修复：
  - `app/core/nav.py`：新增 `ERR_DLG_WORDS = ("意想不到的问题","意想不到","请再试试看","问题依旧","重启游戏再试","请重启游戏")`，并入 `_net_dialog_scan`（正文命中即算弹窗，仍只点 OCR 定位的「确认」按钮，不盲点）；`CONFIRM_MODAL_WORDS` 同步追加，`tap_continue` / `settle_done` / `back_to_main` / `close_any` / `candy_arena` 的确认弹窗通道也生效；`in_main` / `in_main_fast` 经 `net_dialog_open` 自动排除；日志文案改为「提示弹窗」。
  - `app/tasks/dog_party.py`：`_classify` 最前面判 `nav.net_dialog_open(img)` → `"popup"`；`run()` 新增 popup 分支：先 `dismiss_confirm_modal` 点确认，连续 6 帧关不掉才 `save_fail_shot("dog_party_err_popup")` + 停手，避免误判结算页虚增场次。
- 回归：新增 `tests/test_err_popup.py` 4/4 PASS（弹窗识别、点确认按钮坐标、`_classify` popup vs 正常 result、run 状态机 popup→确认→离开 1 次）；`test_nav_modal_and_shots` / `test_settle_blocker` / `test_dog_party` 10/10 / `test_confirm_rank_modal` / `test_candy_arena` 18/18 / `test_bounty_arena_fix` / `test_priority_and_anniv_fix` 8/8 / `test_star_tower` 25/25 全部 PASS。
- 发版：v1.5.57 已上传 Release（`v1.5.57` id=495542663，精简包 + delta + manifest + patch）、CDN `xiaoji-cdn@v1.5.57` 经 `cdn_api_push.py` 兜底同步、安装器重建、本地覆盖并启动（PID 31740）；v1.5.58 见下一次发版记录。


### 34. 后台挂机降 CPU：画面内容签名缓存 + 后台进程降优先级（2026-12-24 11:15，v1.5.59）
- 用户需求：挂机在后台（看不见窗口）时把占用降到最低，且不影响功能和性能；另问是否有 GPU 推理。
- 现状结论：小鸡辅助 OCR 已走 DirectML（`ocr.engine()` 里 `RapidOCR(det/rec/cls_use_dml=True)`，onnxruntime 1.24.4 本机 providers = DmlExecutionProvider + CPUExecutionProvider，启动日志「try to use DirectML as primary provider」）；模板匹配 `cv2.matchTemplate` 在 CPU（本机 OpenCV 无 CUDA 设备）。CPU 主要耗在挂机等待时每轮重截同画面却重跑模板匹配（全屏 150~225ms/次）与 OCR（0.3~1.4s/次）。
- 修复：
  - `app/core/vision.py`：新增 `frame_sig(img)`（64×36 缩略图 blake2s 8 字节，约 0.5ms）；`find_tpl` / `find_tpl_pos` 改走 `_best_match()`，按「shape + 内容签名 + 模板名 + 搜索框」缓存 2 秒（`_MATCH_CACHE`，上限 512，`clear_match_cache()`）；画面一变签名立刻不同必重算。
  - `app/core/ocr.py`：`_frame_key` 去掉 data 指针、改纯内容签名寻址（64×36），`OCR_CACHE_SEC` 0.4→2.0：挂机等待时重新截的同画面帧直接命中上次 OCR 结果；内容变化必重算。
  - `app/ui/main_window.py`：`_set_bg_priority(bg)` 在 `_sync_preview_timer` 里调用，隐藏/最小化时 `SetPriorityClass(BELOW_NORMAL)`，恢复显示还原 `NORMAL`（只降调度优先级，不影响功能与任务节奏）。
- 实测（1920×1080 实机帧，静态画面）：首次 模板+OCR 1.862s → 同画面新帧 0.030s（约 60 倍）；改内容后正常重算。缓存命中时每轮仅剩 `dev.cap()`（约 5.8ms CPU）与签名计算。
- **开始任务前自动统一分辨率 1280×720**（用户 2026-12-24 需求）：
  - `app/core/mumusdk.py`：`restart_instance` 增加 `tag` 参数（改分辨率重启日志不再写「定时重启」）；新增 `RES_TARGET_CFG=(720,1280,320)` / `RES_TARGET_LANDSCAPE=(1280,720)`、`ensure_resolution()`（`mumu-cli setting -v <idx> -k resolution_mode -val custom -k resolution_width.custom -val 720 -k resolution_height.custom -val 1280 -k resolution_dpi.custom -val 320` → `restart_instance(tag="改分辨率")` → `adb.wm_size()` 复核）、`maybe_fix_resolution()`（`adb.wm_size()` 归一化后已是 1280×720 则零动作；否则改配置+重启；失败只记日志按当前分辨率继续，不阻塞任务）。
  - `app/ui/main_window.py`：新增 `_ensure_res_1280x720(runner, inst)` 与 `_start_with_res_check(runner, inst)`（后台线程检测→改分辨率→`auto_one_sig` 通知主线程开跑）；挂到 `_start_selected`（在线路径）、`_start_all`、`_auto_prepare`（在线早退路径与拉起后成功路径，覆盖「全部开始」）。
  - 验证：MuMu 当前配置 `resolution_mode=phone.1, 1080×1920, dpi 480`；720p 横屏对应配置 `720×1280 / dpi 320`（与「模拟器实例」对话框「竖屏 720×1280」预设一致）。新增 `tests/test_auto_resolution.py` 5/5 PASS（已是 720p 零动作 / 1080p 写配置+重启+复核 / 写配置失败不重启 / 重启失败按原样继续 / wm_size 异常跳过）。
- 回归：新增 `tests/test_bg_cache.py` 2/2 PASS（同内容新帧命中缓存 / 局部变化必重算）；`test_ocr_cache` / `test_err_popup` 4/4 / `test_dog_party` 10/10 / `test_opt_20261223` 10/10 / `test_nav_modal_and_shots` / `test_candy_arena` 18/18 / `test_bounty_arena_fix` 3/3、`test_auto_resolution` 5/5 全部 PASS。

### 35. 720p 多模板适配（老模板保留）+ 自动分辨率改回 1920×1080 + 周年庆骰子只掷了免费的（2026-12-24 20:30，v1.5.60）
- **背景**：v1.5.59 自动把实例切到 1280×720 后，1080 设计的老模板等比缩小到 0.667 倍后细节损失，多个入口掉到阈值以下（实测 16448 当日 720p 失败截图 248 张：王国活动 0.773<0.78 → `tap_kingdom_event` 掉到 OCR 兜底，OCR 把左侧「活动」(0.044,0.408) 排在底部「王国活动」(0.164,0.956) 前面 → 点开左侧活动中心/通行证面板，连锁导致列车 36 / 实验室 30 / 矿山 33 / 贸易 11 / 许愿树 7 次失败；大骚动入口被白色绿勾气泡半遮时只有 0.83~0.87 < 阈值 0.88 → 16 次「大骚动入口没找到」）。
- **多模板适配（用户要求：老模板不能删）**：
  - `app/core/vision.py`：老模板 `res/*.png` 原样保留；新增 `res/720/` 存放 720p 原生截图裁出的同名模板。`alt_tpl_name()` / `match_candidates(img, name)`：画面短边在 720±40 且存在 `res/720/<name>` → 候选顺序为 (720 原生模板, scale=短边/720) → (老模板, scale=短边/1080)；`_best_match` 依次匹配取最高分，原生模板已 ≥0.90 则跳过老模板省 CPU；其他分辨率（1080p 等）只用老模板。`match_region` 支持显式 scale；`find_tpl_all` 同样优先 720 原生模板。
  - 用当日 255 张 720p 真实截图从老模板最佳命中处裁出 17 个原生模板（kingdom_event / kingdom_event_side / riot_entry / anniv_entry / cookie_event / daily_hook / gacha_entry / friend_entry / star_candy / btn_adv / btn_adv_new / btn_close_x / train_title / train_return / mine_title / 大骚动入口 / 大骚动关闭）。验证（164 张 720p 主界面）：王国活动 最低 0.799（原 0.773 且阈值 0.78）、中位 0.895；大骚动入口 最低 0.828（原 0.759）、中位 0.930；Side 版 0.891；friend 0.951；daily_hook 0.984。`pass_entry/pass_entry2` 裁出后反而低于老模板（0.647/0.669 vs 0.782/0.804）→ 不保留。
  - `app/core/nav.py`：`tap_kingdom_event` 的 OCR 兜底改为两遍——优先底部「王国活动」；左侧「活动」只在非主界面时才接受（`in_main_fast(im) is not True`），主界面宁可不点也不点错入口。
  - `app/tasks/chaos.py`：`_open_popup` 入口阈值 0.88→0.80（720p 被绿勾气泡半遮 0.828~0.872 能命中）。
- **自动切分辨率改回 1080×1920**（用户 2026-12-24 20:02 要求）：`mumusdk.RES_TARGET_CFG=(1080,1920,480)` / `RES_TARGET_LANDSCAPE=(1920,1080)`（dpi 480 与 MuMu 默认手机预设 1080:1920:480 一致，同历史 1080p 模板/截图密度）；`main_window` 相关注释文案同步。720p 画面靠 `res/720` 多模板兜底，不再依赖切分辨率。其他设备可用性：`find_install()` 走 `MUMU_INSTALL` 环境变量→注册表→进程→候选目录→全盘扫描，`_cli_path()` 兼容 `nx_main/mumu-cli.exe`、`MuMuManager.exe`、`shell/…`，实例索引由 `resolve_serial()` 按 serial/实例名反查；写配置失败/重启失败只记日志按当前分辨率继续，不阻塞任务。
- **周年庆骰子「只丢了免费的」**：
  - 用户 720p 实机截图（`tests/fixtures_anniv_dice.png`）：骰子 38、复选框「一次使用所有骰子」未勾、剩余 4 次。根因①：720p OCR 把复选框文字读成「次使用所有骰子」（漏「一」），`_has(["一次使用所有骰子"])` 匹配失败 → 用固定坐标 (0.603,0.880)，且绿勾检测用 1080p 绝对像素阈值 1150，而 720p ROI 只有约 1620 像素永远达不到 → 复选框被反复来回点、始终没真正勾上。根因②：日志 12:06 第二次点「掷骰子」后连续 3 次 `unknown`（OCR 文案与旧写法不同/动画），旧逻辑 `no_progress>=3` 直接收工且仍返回成功 → 只掷了免费次数就标「今日完成」。
  - 修复 `app/tasks/anniversary.py`：`CHECK_GREEN_RATIO=0.318` 按 ROI 面积比例判定（`_green_checked` 1080p/720p 通用）；`DICE_USEALL_WORDS`（「一次使用所有骰子/次使用所有骰子/使用所有骰子/所有骰子」）；新增 `_dice_check_all()` 勾选后复核最多 2 次、用文字左边界 `x0-0.03` 定位复选框（实测 0.610，框心 0.611）；`dice_use` 标题词补充「翻滚吧幸运骰子/使用骰子」；新增 `_dice_popup()` 兜底：未分类界面若 OCR 含「骰子」+「使用/投掷/最多/确定/确认/购买」且不是棋盘主界面 → 按使用弹窗处理（最多→一次使用所有骰子→确定/确认类按钮，排除复选框文字）；`unknown` 日志带 OCR 文本、首次即存 `anniv_dice_no_popup`、容忍到 4 次；循环上限 20→30。
- 回归：新增 `tests/test_multi_tpl_720.py` 6/6 PASS（老模板保留 + 720 原生模板存在、按分辨率选候选、720 主界面王国活动/大骚动命中、720 面板 OCR、模板点击走模板不走 OCR、OCR 兜底优先底部且主界面不点左侧「活动」）；`test_anniversary` 6/6（新增 720p 骰子界面 + 漏「一」识别 + 复选框坐标 + `_dice_popup`）；`test_auto_resolution` 5/5（目标改 1080×1920/dpi480）；`test_err_popup` 4/4、`test_bg_cache` 2/2、`test_nav_modal_and_shots`、`test_priority_and_anniv_fix` 8/8 全部 PASS。

### 36. 周年庆热气球「探险完成！」结算层识别 + 自动改分辨率写配置重试（2026-12-25 00:45，v1.5.61）
- **用户截图**：`MuMu-20261225-003652-946.png`（大界面热气球已就绪，balloon 模板 0.968）与 `MuMu-20261225-003659-270.png`（「探险完成！」奖励 50/200 + 「点击画面继续」@(0.50,0.87) 盖在大界面上）。
- **根因**：「探险完成！」时大界面标题「3周年纪念庆典」和「剩余时间」仍可读，`AnniversaryTask._classify` 先判 hub → `_sub_balloon` / `_handle_generic` / `_back_hub` 当成已回到大界面，后续骰子/纪念展对着遮罩空点；`_back_hub` 还会点右上 X 直接退出整个周年庆大界面。
- **修复** `app/tasks/anniversary.py`：新增状态 `balloon_result`（OCR 命中「探险完成」），必须优先于 hub；`_handle_generic` 点「点击画面继续」（OCR 定位，兜底 (0.50,0.87)）；`_sub_balloon` 开头与发车后等待均纳入 `balloon_result` 并按完成处理；`_ensure_hub` / `_back_hub` 遇到结算层先点「点击画面继续」，不点右上 X；`_sub_dice` 的通用结算分支同步纳入。
- **今日运行审计与自动分辨率修复**：2026-12-25 00:00–00:39 两实例全部任务均完成、0 失败（720p 多模板生效：王国活动、大骚动、许愿树、热气球、 共鸣星星塔、糖果擂台赛等正常）。发现 2026-12-24 20:55:38 自动改分辨率时 `mumu-cli setting` 偶发瞬时失败且 stdout 为空 → 两实例仍停在 720×1280，且 16448 每帧都触发「截图方向异常（竖屏帧）→ 自动旋正」（累计 5450 帧）。修复 `app/core/mumusdk.py`：`ensure_resolution` 把 stderr 一并输出，失败时 `find_install(refresh=True)` 重新定位 CLI 后重试一次。手动复测 `mumu-cli setting -v 1 ... 1080×1920/dpi480` RC=0（需重启实例生效，当前正在跑任务故未重启，下次开始任务会自动切回 1920×1080）。
- 回归：新增 `tests/fixtures_anniv/balloon_ready_720.png`、`balloon_result_720.png`；`test_anniversary` 7/7（新增 `test_balloon_expedition_result_overlay_720`）；`test_auto_resolution` 6/6（新增 `test_setting_retries_once_on_transient_failure`）；`test_multi_tpl_720` 6/6 等直接相关测试通过。

### 37. 星星塔点前重新定位 + 详细星级记录 + 纪念展绿气泡领取 + 列车月卡券注意弹窗（2026-12-25 06:30，v1.5.62）
- **星星塔「不点未打」根因与修复**（用户：「星星塔怎么还是会有不点未打的情况，不是说点进关卡然后详细记录星级吗，每个账号独立记录然后就能方便直接判断打哪个」）：
  - 根因：`_pick_target()` 依次扫完 4 座塔（每塔滑到顶）后返回 `best`，**没有切回 best 所在塔/屏**；`_enter_level()` 直接点旧 `cx/cy` → 05:44 选定铁匠塔122层时画面在雪原药草师塔顶，点空；06:01 选定铁匠塔109层时画面在铁匠塔顶，旧坐标实际点到铁匠塔158层（失败截图确认）。
  - `app/tasks/star_tower.py`：新增 `_relocate_target()`——点前 `_goto_tower()` 回目标塔，按「塔+层」定向滑屏（每轮 `_scan_nodes` 复核）把目标层滚到 `NODE_CY_BAND` 可点区域，返回最新坐标；状态非 open/两方向都滑不动/16 次未定位 → 返回 None 不点旧坐标，连续 3 次失败停手并 `note_issue`。`run()` 在 `_pick_target()` 后调用，成功后才 `_enter_level()`。
  - 预览页详细星级：新增 `_preview_tower_floor()`（OCR 读实际塔/层，不符则点 X 退回并 `mismatch` 重新定位，不点「准备战斗」）+ `_record_detail_stars()`（把 `_detail_gold_stars()` 的 0/1/2/3 星按 `serial → 塔 → 层` 立即落盘）；战后回到地图复用该帧 OCR 再补记一次当前屏星级。
  - `_save_stars()` 落盘前重读合并 + 临时文件按 PID 命名，双实例并行不互相覆盖对方账号记录。
  - 用户补充阵容：雪原药草师塔106层改为「永恒砂糖、百合饼干、黑蓝宝石、布丁百汇、风箭手饼干」。
- **3周年纪念展拼完奖励领取**（用户三张 720p 截图 + 「拼完的奖励要点一下领取啊，就是绿色的」）：拼完画卷右下角有绿色气泡（5+5 图标，底色 BGR≈(66,203,143)，实测中心 (0.828,0.800)），不会自动领取。`app/tasks/anniversary.py` 新增 `_is_green_reward_bubble()`（高亮绿面积占比 >0.06），`_sub_museum` 在 `museum_main` 分支优先点该气泡领取，再切右侧箭头去下一画卷；左上灰/绿「领取」是 12 画卷进度里程碑奖励，逻辑保留。
- **熊熊果冻列车月卡交货券没用**（用户：「我月卡卷有，怎么没有用月卡卷交缺的货物」+ 注意弹窗截图）：点「使用」后弹出「注意！持有多种种类交货券时，将优先使用一般交货券。」确认框，旧流程没认也没点「进行」，弹窗挡住缺货数字 → 3 次找不到就 skip_use，整轮 0 次用券（16416 日志 03:54/04:38/05:09/05:53 反复出现）。`app/tasks/train.py` 新增 `_notice_dialog()`：识别注意弹窗 → 勾选「今日不再显示」@(0.551,0.812) → 点绿色「进行」@(0.598,0.703)，然后继续找缺货数字；并校验绿度避免误点蓝色「取消」。
- 回归（只跑直接相关测试，未跑全套）：`test_star_tower` 25/25、`test_star_tower_stars` 6/6（新增 `test_detail_stars_and_multi_instance_merge`、`test_relocate_target_never_clicks_stale_coords`）、`test_star_tower_scroll_speed` 2/2、`test_anniversary` 8/8（新增 `test_museum_green_reward_bubble_claim`，夹具 `fixtures_anniv/museum_green_reward_720.png`）、`test_train_notice_dialog` 2/2（新增夹具 `fixtures_train_notice.png` / `fixtures_train_shortage.png`）。
- **全量日志/截图审计补充修复（同版 v1.5.62）**：
  - **区分两个热气球（没混用）**：`app/tasks/balloon.py` 是王国活动的普通热气球（key `balloon`，用 `CD.shortest_from_ocr` 写 `cd.set_sec("balloon", sec)`，02:03 普通热气球写 1天6小时05分=30h 正常）；`app/tasks/anniversary.py::_sub_balloon` 是周年庆典大界面里的**特别热气球**（key `anniversary`，独立冷却/状态）。16448 02:03:31 日志 `特别热气球 已发车，倒计时 08:02:13 → 一天一次，明天再来` 是 OCR 正确读到 8 小时，但 `_sub_balloon` 把倒计时当「一天一次」并 `return True` → `completed_today=True` 当天不再进。改为 `_balloon_wait()` 解析 `HH:MM:SS` + `_defer_balloon()` 设 `defer_until=now+sec+20s` 并返回 False（runner 按「本轮跳过、已约到…再执行」调度，不算失败、不进 10 分钟重试），界面文案同步改为「按数小时倒计时」。
  - **720p 主界面误点左侧「活动」（连锁入口失败根因）**：`nav.is_plaza()` 依赖旧 `plaza_title.png`（当前游戏主界面左上角已无此标题，实测 1080p/720p 得分恒 0 → 恒 False）→ `tap_kingdom_event()` 在主界面跳过底部模板后进入 `kingdom_event_side.png` 侧栏模板，点到左侧「活动中心」而非底部「王国活动」，造成 16448 贸易/许愿树/矿山/周年庆多次入口失败（04:42 许愿树、04:54 贸易、06:19 矿山）。修复 `is_plaza()` 补 `in_main_fast(img) is True` 兜底，`tap_kingdom_event()` 侧栏模板前也直接用 `in_main_fast(img) is not True` 守卫；实测 720p 主界面改为点底部「王国活动」@(0.182,0.936)。
  - **两实例并发写 MuMu 分辨率配置静默失败**：00:59:36/37 两实例同时调 `mumu-cli setting` 均 rc≠0 且无输出 → 16448 一直停在 720×1280（52 帧竖屏自动旋正）。`app/core/mumusdk.py` 新增 `_setting_lock()` 跨进程文件锁串行化写配置，失败日志补 rc；配合 16448 手动把配置改回 1080×1920/dpi480。
  - 其他审计项（丰饶喷泉奖励弹窗、竞技场弹窗推进、好友列表现场图）经逐帧复核为瞬时过渡/正常调试存证，非系统性缺陷，未改动。
  - 定向回归：`test_multi_tpl_720` 7/7（新增 `test_is_plaza_true_on_720_main_and_side_template_not_used`）、`test_auto_resolution` 6/6、`test_anniversary` 9/9（新增 `test_special_balloon_countdown_defers_by_hours`）、`test_train_notice_dialog` 2/2、`test_star_tower` 25/25、`test_star_tower_stars` 6/6、`test_star_tower_scroll_speed` 2/2。

### 38. v1.5.62 实机回归补丁（2026-12-25 07:23，v1.5.63）
v1.5.62 实机运行后 30 分钟内发现并修复两处回归/漏移植：
- **`is_plaza` 误吞生产入口（v1.5.62 回归）**：为修 720p 侧栏误点把 `is_plaza()` 加了 `in_main_fast()` 兜底，但主街 `in_main_fast` 也是 True，而 `tap_cookie_event()` 在主街遇 `is_plaza True` 直接返回 None → 16448 07:13 生产「没认出饼干活动入口」失败并连锁许愿树失败。修复：`is_plaza()` 恢复只认 `plaza_title.png`；侧栏误点守卫只留在 `tap_kingdom_event()` 的 `in_main_fast(img) is not True`。新增实机夹具 `tests/fixtures_main_production_1080.png`（07:13 失败截屏）与 `test_main_street_production_entry_still_clickable_1080`（主街 is_plaza False + tap_cookie_event 命中模板 @0.043,0.662 + 王国活动走底部模板）。
- **列车月卡券详情页被误判支付弹窗（长年漏移植 APK 2026-12-17 修复）**：v1.5.62 已能过「注意！」弹窗并进入选物品，但 `_is_pay_dialog` 的 `PAY_WORDS` 还含「立即购买/购买确认」→ 缺货物品详情弹窗（底部有绿色立即购买）被当支付确认框，每次只点「取消」关掉详情 → 券永远用不上（实机 05:53 / 07:15 日志反复「检测到购买/支付确认弹窗 → 取消」）。修复：`PAY_WORDS` 对齐 APK（去掉立即购买/购买确认，仅留立即支付/确定要支付/必需花费/必须花费/是否花费/支付吗/确定支付/花费水晶）并加详情弹窗例外（含持有数量/立即购买 且无必需花费等 → 非支付弹窗）；新增 `_find_ticket_yellow()`（详情弹窗底部中间 x 0.40~0.62 / y 0.78~0.92 黄色大块取包围盒中心，右侧购买区黄色钻石不计），`_detail_use_ticket()` 改为优先点中间黄色「月卡券」按钮并复点一次确认详情页关闭。
- 回归：全套 29/29 rc=0（`test_train_notice_dialog` 4/4 新增 `test_pay_dialog_not_confused_with_detail_dialog`、`test_detail_yellow_ticket_button_tapped_not_cancel`；`test_multi_tpl_720` 8/8）。
- 实机验证（v1.5.63，07:29 部署后）：16416/16448 生产任务均一次完成（07:29:53 / 07:30:21，模板命中「一次填满」1.00）；16416 列车于 07:30 进界面本轮无待发列车（全部已发车），月卡券详情页黄按钮路径由新增合成回归覆盖；两实例 16416 已恢复横屏游戏前台（16448 正常横屏）。

### 39. 星星塔满星塔刷200层失效 + 地图星级误读/降级（2026-12-25 19:40，v1.5.64）
- **用户**：「看一下星星塔什么情况，有没有正常运行，然后打满的塔就刷200层有没有正常运行」；「这不会切了一晚上塔吧，然后没做其他任务」。
- **实机核查**：16448 正常（每小时恢复 1 票打 1 场新关，20 轮/3 次失败）；16416 从 01:56 第 3 场打完（月遮塔189）后到 19:25 共 31 轮「共鸣星星塔」全部未完成（累计 23081s，约 6.4 小时；白天票数 4 张一直没用出去），其他任务仍在跑（13–19 点每小时仍完成 9–22 项，生产/矿山/贸易/竞技场/刷图等都正常），只是被星塔长时间屡次重试挤占大量时间。日志表现：反复「选定 铁匠塔第200层/第171层（补星，金星2）」→ 回切「当前状态 full → 不点」→ 3 次后失败；「铁匠塔第200层 2星 → 3星」一天出现 6 次。
- **根因 1：`_star_state` 首偏移早退**。旧版在 dx=0 读到 `open(2金星)` 立即 return，不再看其它偏移；OCR 文字框中心略偏时 ROI 裁掉最左一颗星 → 已完成 3 金星关卡（171/200 等）被误判成「2 星未满」→ `_pick_target` 选它 → `_relocate_target` 复核 full/预览页 3 金星又退出，循环切塔直到失败。修复：所有偏移 `(0,-55,55,-110,110)` 都评估，任一偏移满 3 金星即 full；严格档无 open 才用宽松档。
- **根因 2：`_record_stars` 允许地图误读降级**。地图误读的 2 星直接覆盖已保存的 3 星 → `_tower_is_all_full` 一直 False，满星塔每轮又逐屏找补星、刷 200 层永远轮不到。修复：地图记录只允许首次写入/升星；精确值由预览页 `_record_detail_stars` 覆盖。`_scan_nodes` 同时把「星级记录=3」的层直接判 full，预览页确认满星后跨轮次不再当补星候选。
- **根因 3：满星 200 层永远点不进去**。`_scan_to_200_fast` 产出的 200 层候选 `state="full"`，但 `_relocate_target` 要求 `state=="open"` 才点、`_enter_level` 预览页 3 金星直接 `skip_full` → 即使选中刷 200 也只会判「不点/不打」。修复：新增 `_allow_full_farm(c)`（`farm=True` 且 200 层），回切复核允许 full 并记日志「已满星但为满星塔刷200层→仍点」，预览页 3 金星时仍点「准备战斗」重复刷。
- 回归：`test_star_tower_stars` 10/10（新增 `test_star_state_multi_offset_finds_three_gold`、`test_map_stars_never_downgrade_and_detail_overrides`、`test_recorded_three_star_not_reselected_as_candidate`、`test_full_tower_200_farm_clicks_and_allows_full`）；全套 29/29 rc=0。

### 40. 星星塔「底部队标进度 100% 直刷200 + 逐层星级记录直接选层」（2026-12-25 20:05，v1.5.65）
- **用户方案确认**（三张截图）：进关卡详情页看左侧大金星记录每层星级；塔地图底部 `★ 100%` 即满星直接刷 200 层；`★ 57/60` 未满用逐层记录选补星。要求先方案后动手，本次只改代码与测试，未打包/未发版。
- **实现** `app/tasks/star_tower.py`：
  - 新增 `data/star_tower_meta.json`（与星级同目录，按账号 serial 隔离、原子合并写）：每塔缓存 `progress(★ 100% / x/y)、cur/total/full、progress_ts、scan_ts、stale`；`_bind_stars` 同步绑定。
  - `_read_progress` / `_parse_progress_text`：裁剪底部进度区 `[0.25,0.90,0.55,0.995]` OCR，解析 `100%` 与 `57/60`（含全角/空格/`★` 前缀）。
  - `_pick_tower_info` 替换 `_pick_target` 内原每塔必调 `_scan_tower`：每塔只看当前帧 OCR 塔名+底部队标 → `100%` 直接返回 200 层 farm 候选（不逐屏扫）；未满则 `_record_candidates` 从星级记录按 `_cand_class` 选候选（过滤本轮失效集合 `_skip_targets`），定向交给 `_relocate_target`。
  - 兜底全扫 `_tower_needs_scan`：底部进度读不出、记录层数 <8、meta `stale`（刚打完一场/进度数字变化）、从未完整扫描、超 12h 定时兜底、未满但记录无未满候选、记录候选全部复核失效、认不出塔名/不在 map → 走原 `_scan_tower` 并刷新 `scan_ts/stale`。
  - 记录候选复核失效：`_relocate_target` 状态为 full/locked 或找不到层时加入 `_skip_targets` 不点并换下一个/兜底；`run()` 对记录候选失败不直接计 3 次停手（上限 12 个失效候选/预览页连续 6 次不符才停）；战斗完成 `_meta_mark_stale(tower)` 触发下次该塔刷新；满星 200 farm 仍走 `_allow_full_farm`。
  - 日志新增：`满星塔直刷：X 底部 ★ 100%…`、`星塔按记录选层：X 底部 ★ 57/60，记录 N 层 → 候选 第76层…`、`星塔选层兜底：X <原因> → 逐屏扫描整塔`、`星塔进度记录/记录候选复核状态…`。
- **测试**（夹具取自用户三张实机截图：`tests/fixtures_st_map_xy5760.png` 雪原57/60、`fixtures_st_map_tj100.png` 铁匠100%、`fixtures_st_detail_3star.png` 关卡详情）：`test_star_tower_stars` 10→16（新增底部队标OCR解析、100%直刷200不扫塔、记录直选76层1星、6种兜底全扫场景、记录候选复核失效跳过并升级记录、进度变化标 stale/扫描清 stale）；全套 29 个测试脚本 rc=0。
- **发版**：用户 20:04 确认「更新然后启动」→ v1.5.65 打包、GitHub Release + CDN 同步、桌面安装器更新、本地 `D:/小鸡辅助` 覆盖并启动。

### 41. 未打过的 200 层识别与大骚动/研究室/结算降噪（2026-12-27 01:55，v1.5.66）
- **用户**：「现在怎么星星塔识别不到没打的200层，然后不会打」+ 5 张 1080p 实机截图（「200层一个都没打」）；并要求把 12-27 新版日志/截图审计出的全部问题一次优化到位。
- **200 层根因**（两张 200 层实机截图 + 16448 01:45~01:50 日志实测）：四塔除 200 外全为 3 金星，200 层头顶是 **3 颗 17×18 高对比暗星**，与 Boss 黑色犄角/深色阴影粘连成大连通域，通用暗星过滤（面积 150~1200 / 宽高 24~56）漏判成 `locked` → 既进不了 `open` 补星候选，也进不了 `farm200`（只收 open/full），`data/star_tower_state.json` 四塔 200 全被写 `locked`；同时底部 `★ 57/60`（差 3 星正好是 200 层）因非 `100%` 不走直刷 200 快速路径 → 四塔各逐屏空扫 6 屏后无目标。
- **修复 `app/tasks/star_tower.py`**（A+B+C 全做）：
  - A：`_star_state(..., floor=0)` / `_star_state_at(..., floor=0)` 对 `floor==200` 特判——OCR 命中 200 层标签且非 3 金星一律 `open`，并新增 `_small_dark_stars()` 专用小尺寸高对比暗星计数（17×18、灰度<90、差分>=25）；`_scan_tower` 到顶写 `floor200` 时不再把 200 记成 `locked`。
  - B：新增 `_only_200_left(tk, prog)`（底部进度差 <=6 星、200 未三星、已记录 >=8 层且低层无已知未满星记录）→ `_pick_tower_info` 直接选 200 层（prio=0，不逐屏扫），并写 `open` 覆盖旧 `locked` 脏状态。
  - C：200 层专用暗星判定只在 `floor==200` 启用，历史夹具中普通 `locked` 层（118/128/139 等）不误放行。
  - 新增实机夹具 `tests/fixtures_st_200_dark_tj.png` / `fixtures_st_200_dark_xy.png`；`test_star_tower_stars` 16→18（200 暗星判 open、其余三金星仍 full、57/60 直选 200 且写 open）。
- **大骚动（`app/tasks/chaos.py`）**：两个实例 1.5.65 均复现「第1蓝钮成、第2败、第3成、第4败、第5成」——战后点「退出编队」立即重开弹窗点蓝钮，第一次跳转必失效，脚本再盲点 3 个中央坐标白耗 ~13s 并存 `riot_stage_missing` 误报图。修复：`_engage` 战后先 `nav.back_to_main` 刷新状态；`_open_stage_panel` 去掉 3 个盲点坐标、增加 5 次轮询；`run()` 蓝钮失败时重开弹窗再点一次当前蓝钮，仅连续 3 次真停手才计失败，不再存可恢复重试的现场图。
- **降噪**：`app/tasks/lab.py` 快速选择清单 `0/2 没有进行中的研究` 属正常无可研究项目，短轮询最多 3s 等确认面板，正常空状态不存 `lab_auto_empty`；`app/tasks/arena.py` / `app/tasks/bounty.py` 结算横幅（胜利/失败）展示阶段改日志为「结算横幅展示中（按钮未露出）」，不再刷「没认出点击继续/完成」。
- **回归**：全套 29 个测试脚本 rc=0（`test_star_tower_stars` 18/18、`test_star_tower` 25/25、`test_star_tower_scroll_speed` 2/2）。

### 42. 剧情/认不出界面一律返回键回主界面（2026-12-27 05:50，v1.5.67）
- **用户**：「怎么周年庆典一个没做，有时候会有这种挡住庆典点一下领取就能再进入了」+ 3 张实机图；随后明确方案：「遇到这种剧情或者认不出的就返回键退出到主界面就行了，然后后续再加识别」。
- **实机核查**：v1.5.66 的 200 层修复已生效（04:45~05:22 两实例四塔 200 层全打通，16448 5 场 / 16416 6 场，底部均 `60/60 / 100%`）。但 05:20 打完最后一场后游戏回到星塔选塔页并弹出首次通关剧情「不，怎么会这样…星星塔出现了身分不明的怪物…！在月光被染红之前，得赶紧确认才行！」，右上角亮蓝色 X @(0.965,0.055)。该页 `in_main=False / story_open=False / is_modal=False`（右上亮 X 让 `story_open` 的暗角判据失效），`nav.back_to_main` 退化成每 10 秒点一次 `btn_close_x.png @(0.977,0.057)` 关不掉 → 05:20:51 起糖果擂台赛/实证战场/裂隙守护者/周年庆典全部「回不到主界面 → 停手」连环失败，周年庆典 `anniv_hub_failed_053707/053809.png` 实为该剧情页而非主界面。主界面底部「各种活动进行中！」提示条是用户手动清场后遇到的第二层遮挡。
- **修复**（不新增剧情 OCR 识别，按用户要求先统一返回键）：
  - `app/core/nav.py::back_to_main`：认不出/剧情界面先按返回键（上限 `min(3, max_tries-1)`），连续无效才最多试一次深层面板右上 X，之后仍只走返回键，杜绝同坐标 10 秒一次死循环。
  - `app/tasks/anniversary.py::_ensure_hub`：非 `hub/main/balloon_result` 状态不再直接 `return False`，先 `nav.back_to_main` 清场再重试；主界面没认出周年入口时也返回键清场重试，应对「各种活动进行中！」遮挡。
- **回归**：新增实机夹具 `tests/fixtures_st_story_popup.png`；`test_nav_modal_and_shots` 5/5（新增 `test_unknown_story_popup_uses_back_key_first`）、`test_priority_and_anniv_fix` 8/8、`test_anniversary` 9/9；全套 29 个测试脚本 rc=0。

### 43. 熊熊果冻列车「注意！」弹窗真实时序 + 抵达时间冷却（2026-12-27 18:40，v1.5.68）
- **用户**：「有正确识别熊熊列车吗，怎么到站了没有收跟使用月卡卷，我在饼干人2发现到达了没有去，是时间没准确匹配还是什么原因，顺便再看看有没有其他问题，然后先别直接改，先记录给方案」；看到 18:21:58 注意弹窗截图后：「然后不是说加这个弹窗的识别了吗，怎么卡在这里」；18:30 又补「饼干人这个实例也是这样，有到达的但是没有去，然后月卡卷也没有使用」「时间到底准不准确，应该识别时间然后到达了直接去才对」「应该是发货完识别时间啊，怎么是进入识别，然后下面那个到达了但是倒计时还是44分钟是怎么解释」。
- **实机核查与根因**（记录见 `D:/小鸡辅助/开发文档/待确认方案_20261227_熊熊列车注意弹窗.md`）：
  - 时间识别本身准确：18:30:23 实机图 `抵达时间 00:44:36`，`_read_arrival_rows` 整屏 OCR 读「抵达时间36」后行级放大重读 `抵达时间004436>>` → `44分36秒`（2676s），与画面完全一致。
  - 注意弹窗识别 `_notice_dialog()` 唯一调用点在 `train.py`「点使用」后的 `s_try` 轮询里，但实机是点「使用」进入选货模式、**点缺货物品「2/3」之后才弹出注意弹窗**（14:37/17:50/18:21 三轮日志同构）；点击后只调 `_detail_use_ticket()`，既无 `_notice_dialog()` 也无点击日志 → 弹窗静默吞掉。今日两实例「月卡券：注意弹窗」日志 0 次，等于识别代码从未在实机生效。
  - 次因：`_notice_dialog` 要求 `t == "进行"`，而实机三次 OCR 都把两按钮合并读成「取消进行」→ 恒 False；高清静帧/`fixtures_train_notice.png` 能分开读到「进行」，所以旧夹具测试全绿却漏实机。
  - `_in_train()` 只看左上角标题，弹窗叠屏仍判在列车页 → 绿色发货/使用/归来车头全被遮挡，误报「本轮全部发车完成」并因 `ARR_DLG` 不含弹窗文字而写 1800s 兜底冷却（18:21:54 → 18:52:09），导致 18:18/18:30 画面上的两列归来奖励与缺货玫瑰无人处理。
  - 18:30 画面「下面到达了但倒计时还有 44 分钟」：三条轨道各自独立，顶部 `00:44:36` 是在途那一列的剩余时间，底部带奖励车头是另一列**已归来待领**的列车，二者并存；正确顺序是先领归来奖励/补货发车，再按在途列倒计时写冷却。
- **修复 PC**（`app/tasks/train.py`）：
  - `_notice_dialog()` 放宽「进行」判据：OCR 合并「取消进行」时在按钮行按绿度找绿色带中点（实测绿度 41.5，蓝「取消」为负），绝不点取消。
  - 主循环 `_in_train()` 后统一先拦截注意弹窗；点缺货物品后先 `_notice_dialog()` 再 `_detail_use_ticket()`，详情用券后再补一次；`s_try` 轮询保留拦截。
  - `ARR_DLG` 补 `注意|优先使用一般交货券|今日不再显示`，弹窗帧时间不采信；因注意弹窗中断且无可靠抵达时间时只写 60s 短冷却，不锁 30 分钟。
  - 新增 `captureArrival` 等价逻辑：发车后、领归来奖励后、用券后各记一次真实抵达时间，循环结束再读一次作准；末帧被遮挡时沿用最近一次干净读数并扣掉已过秒数，保证按真实到点时间来收/发。
- **修复降噪**（`app/core/nav.py`）：新增 `benign_back_label()`，已知提示弹窗（注意/优先使用一般交货券/今日不再显示/各种活动进行中）与已知子界面（开采矿脉/矿脉卡清单/停止开采）按返回键清场时用中性日志，不再记「认不出/剧情界面」污染今日 373 条问题收集；星塔剧情等真正未知界面仍按返回键优先并上报。
- **手机版同步**（`D:/小鸡辅助/小鸡辅助-APK/功能/列车.js`）：此前 APK 完全没有注意弹窗识别，本次新增 `noticeDialog(img)`（OCR 合并按钮绿度定位 + `claimPoint` 证据门禁 + 勾选今日不再显示 + 点绿色进行），在 `sTry`、点缺货物品后、主循环三处接入；同步 `ARR_DLG`、`captureArrival()`（发车/领奖/用券后记抵达时间）、末帧沿用与 60s 短冷却。`node --check 功能/列车.js` 通过。
- **回归**：新增实机夹具 `tests/fixtures_train_notice_182158.png` / `fixtures_train_arrival_183023.png`；`test_train_notice_dialog` 4→7（合并按钮、真实 18:21:58 弹窗、`run()` 弹窗时序先于「本轮全部发车完成」、60s 短冷却不写 30 分钟、发车后识别 00:44:36 写 2676s）；全套 29 个测试脚本 rc=0。

### 44. 大骚动跳转后角色站上关卡识别不到（2026-12-27 22:10，v1.5.69）
- **用户**：`MuMu-20261227-215745-899.png`（21:57:45，第4区域地图，角色站在 4-13「惊险环生的白云悬崖」上，头顶白青色当前位置箭头）+「这里大骚动站上去怎么识别不到」；确认「改动吧然后直接更新」。
- **实机核查**（记录见 `D:/小鸡辅助/开发文档/待确认方案_20261227_大骚动站上关卡识别不到.md`）：
  - 16448 21:57:14~21:57:57 三个蓝钮均点出跳转（`图色:蓝色跳转按钮 @(0.750,0.306)`），但每次都 `地图上没找到大骚动关卡，可能没跳过去`；21:46、21:29 同病。
  - 三帧实机图（215745/214616/212944）上 `riot_monster.png` 仅 **0.37**（阈值 0.78）、`riot_badge.png` 仅 **0.34~0.35**（阈值 0.90）——角色立绘+箭头把节点上的紫怪头和底座星徽全挡住；v1.5.66 又删掉「地图中央/中央偏下/中央偏上」三个兜底点，导致 `_open_stage_panel()` 候选为空直接失败（APK 仍保留三个盲点，所以手机版此场景反而可能点中）。
- **修复 PC**（`app/tasks/chaos.py`）：
  - 新增 `_position_arrow(img)`：白青色箭头掩码 `B>195 & G>185 & B-R>25 & G-R>15`，中心区连通域 + 行宽形状过滤（顶宽 ≥35% 最大行宽、底宽 ≤35% 且 ≤10px），落点 `(箭头x, 箭头底y+0.035)`；215745 帧命中 (0.500,0.489)，214616 无箭头帧与主街帧不误报。
  - 新增 `_center_stage_label(img)`：中部 `[0.32,0.30,0.68,0.72]` OCR 找 `N-N` 关卡编号，取离 (0.5,0.55) 最近者，落点 `(cx, cy-0.055)`；三帧均稳定命中 4-13 → (0.499,0.502)。
  - `_open_stage_panel()`：保留紫怪/星徽模板候选；模板全灭时补箭头 + 中心关卡编号候选，每个候选仍走原有「点一下 → riot_panel 模板/OCR 怪物大骚动/剩余次数确认 → 误入普通关返回换下一个」流程，不恢复固定盲点。
- **手机版同步**（`功能/大骚动.js`）：新增 `findPositionArrow(img)`（`R.grabPixels` 降采样行带形状过滤）与 `findCenterStageLabel(img)`（`R.readText` 区域 OCR），模板全灭时作为候选；删除 `地图中央/中央偏下/中央偏上` 三个固定盲点。`node --check 功能/大骚动.js` 通过。
- **回归**：新增实机夹具 `tests/fixtures_riot_map_215745.png` / `fixtures_riot_map_214616.png` / `fixtures_riot_main_street.png`；新增 `tests/test_chaos_map_node.py` 5/5（模板确实低于阈值前提、箭头仅 215745 命中、三帧关卡编号命中且主街不误报、模板全灭时箭头/编号候选点击并确认面板、主街帧零候选不盲点）；全套 30 个测试脚本 rc=0。


### 45. 全任务子功能细分 + 日常签到合并 + 守护之战（2026-12-28 03:45，v1.5.70 待发版）
- **用户**：
  - 「给全部任务的详细配置都加子功能的详细配置，比如矿山的解冻，开采，勘察，矿山战斗可以增加勾选可以决定要不要执行，除了我特意说过的其他的默认全部勾选，全部功能都要细分」
  - 「然后把赠送礼物，领每日奖励，王国通行证，繁星岛并入成一个大任务：日常签到任务」
  - 「1.是的，2.时间是晚上凌晨0点，不是早上五点（跳转+快转）像这样的括号不要带进去，只要功能名字就行」
  - 守护之战 24 张全流程截图 + `新功能：守护之战.txt`；确认「两批一起做一次发版 / 法宝属性默认全部不勾 / 0 点换日 / 仅无限难度开两箱且钻石买票可勾选默认不勾」；并指出「每个裁剪的都好好再重审一遍，我已经看到好几个不符合裁剪模板规则的了」。
- **全任务子功能与日常签到**：
  - 新增 `app/core/features.py` 作为唯一子功能清单；新 key `feat_<分组>_<子项>` 按账号隔离，复用已有 `anniv_* / bounty_buy / coin_buy`；名称只写纯功能名，括号说明进 `hint`；默认全部勾选，仅 `bounty/buy`、`guardian_battle/buy` 与 11 个 `guardian_treasure` 属性默认不勾。
  - 30+ 任务运行流程接入开关；`app/tasks/daily_checkin.py` 合并送礼/免费奖励/通行证/繁星岛四项，0 点换日，子项成功独立记 `dc_*`，失败 10 分钟后只重试失败项；`app/config.py::migrate_daily_checkin` 老配置幂等迁移（原本未勾选的旧任务按账号关闭对应分组子项）。
  - `main_window.py::_add_subfeatures` 统一渲染「子功能」区（全选/全不选/已启用计数/灰字提示）；补齐 runner 旁路 `plaza.mail_due()` 的开关检查。
- **守护之战**（`app/tasks/guardian_battle.py`，继承 `YanshiTask` 复用冒险/赛季导航）：
  - 入口 → 右侧滑到底判断专家/无限解锁 → 点最下面「进入」→ 法宝红点才进并只每天第一票检测（勾选属性、最高 +30、滑动查找、默认全不勾）→ 每账号每赛季一次队伍配置（红哨子/红书/紫闹钟 + 千年古树/魔女饼干/永恒砂糖/火精灵饼干/纯香草饼干，复用 `StarTowerTask._find_visible_treasure` 与 ADB 中文输入，失败取消开战）→ 未装配配料点确认、勇气烽火勾选不再显示后开始 → 挂机等待结算 → 开文物箱（仅无限难度开两个）→ 升阶「点击完成」→ 非无限「下一阶段」/无限「离开」→ 补票弹窗默认取消，勾选买票则每天最多一次 400 钻石。
  - 状态按账号记 `data/guardian_battle_state.json`（赛季、队伍赛季、法宝检查日、完成日、买票日），0 点换日；任务加入 `TASK_ORDER` / `REGISTRY` / `NEW_DEFAULT_TASKS` / `TASK_INTERVAL_MIN`。
- **模板裁剪重审**：按开发手册「只留稳定不变部分、不带边框/多余背景/变化数字」逐张重审 20 张 `res/gb_*.png`，去掉关卡号「12」、价格「2,350」「400」、票数「-1」、数量「补充2个」与按钮边框；10 张实机夹具 `tests/fixtures_guardian/`，矩阵自有夹具全 1.000，独有模板跨画面 ≤0.78。
- **回归**：新增 `tests/test_task_features.py` 7/7、`tests/test_guardian_battle.py` 8/8（模板矩阵、10 图状态机分类、按账号状态、非无限/无限开箱、钻石买票、队伍失败取消、法宝默认不勾）；全套回归全部 rc=0；仅改代码与文档，未打包/发版/覆盖安装。

### 46. 守护之战首轮实机失败修复：进入后不等待加载 → 二次滑准备页（2026-12-28 07:20，v1.5.71）
- **用户**：`MuMu-20261228-071626-368.png`「守护之战失败了，分析一下什么情况」；确认方案后「修复好更新然后点全部开始」。
- **现象**（16416，`2026-12-28.log` 3574–3595）：06:54:53 开始 → 06:55:34 点「进入」@(0.886,0.237)（滑到底后的困难关卡，程序选关正确）→ 06:55:37 再次打印「战斗清单 → 右侧下滑到底」→ 06:56:04「没找到已解锁的绿色进入 → 本轮停手」，未完成；而失败截图 `认不出界面-守护之战：没找到已解锁的绿色「进_20261228_065604.png` 实为**困难准备页**（票 6/8、三队已配、法宝有红点、「开始战斗」在），实际已成功进关。
- **根因**：
  - 主因：点「进入」后主循环仅隔约 3 秒重新截图，关卡加载需 3~10 秒，此时仍判 `list` → 二次调用 `_pick_and_enter` 在准备页上滑屏找「进入」，找不到即判失败。
  - 次因：切页点击后不等画面切换（冒险/赛季/卡片 2 秒未切完就重复点击）；unknown 画面直接按返回键，加载/过渡帧可能把刚进页面退回。
  - 选关滑动点在 x=0.88（「进入」按钮列上），应滑卡片文字列 x≈0.50。
- **修复**（`app/tasks/guardian_battle.py`）：
  - 新增 `_wait_state_change(dev, prev, timeout)`：跳过 `unknown` 过渡帧轮询到新状态；main/adv/season 点击后等待切页，prep 点开始战斗后等待离开准备页，不再重复点击。
  - `_pick_and_enter`：入口与滑动后自检分类（已 `prep` 直接返回 True）；`_scroll_list_bottom` 改 x=0.50 并以「画面不再变化」判到底；`_find_green_enter` 去重取最下面绿色进入；`_difficulty_of` 读按钮上方难度标签判无限难度；点进入后 `_wait_state_change` 最多等 15 秒，仍 list 才重定位补点一次。
  - unknown 画面改为：前 2 次只等待 1.2 秒（过渡帧），第 3 次才按返回键，第 4 次停手存图。
- **回归**：`tests/test_guardian_battle.py` 8→11 用例全过（新增：点击进入后加载帧等待并落准备页、已在准备页不重复选关、`_wait_state_change` 跨加载帧）；全套测试 rc=0。


### 47. 守护之战实机第二轮：队伍未满确认弹窗死循环 + 无解锁关卡当天收口（2026-12-28 12:20，v1.5.72）
- **用户**：「守护之站什么情况，分析一下，然后应该是一天清完票第二天才来，怎么有轮询倒计时，直接优化更新完点全部开始」。
- **现象**：
  - 16416：07:52 进困难准备页，配队伍只搜到 3 只饼干（火精灵/纯香草没搜到），点「开始战斗」弹出「队伍设置确认」（队伍还能配置更多饼干，确定要开始吗？ 取消/开始）；分类器仍判 `prep`，于是反复点开始战斗 176 次直到 MAX_STEPS（2903 秒），票仍是 6/8，一场没打；失败 4 次后一直按 10 分钟冷却轮询。
  - 16448：清单 4 个关卡全部带锁（无绿色「进入」、票 8/8），`_pick_and_enter` 每次判失败 → 10 分钟重试 6 次，UI 一直显示「守护之战」轮询倒计时。
- **修复**（`app/tasks/guardian_battle.py`）：
  - 新增 `team_confirm` 状态：OCR「队伍设置确认 / 确定要开始吗」（框 [0.25,0.28,0.75,0.48] / [0.25,0.45,0.75,0.65]），点 OCR「开始」（框 [0.50,0.64,0.70,0.79]），兜底坐标 (0.597,0.703)。
  - 战斗期标记 `_in_battle`：点开始（prep/队伍确认/配料确认/烽火弹窗）后置真，`unknown` 画面不再按返回键而是持续等待并每 10 秒记一次日志，150 秒无结算才返回键；回到 prep/list/chest/result/item/rankup/ticket 即清除。结果页下一阶段/离开后给 6 秒 `_grace_until` 宽限。
  - 无绿色进入：等 1.2 秒复核一次（若期间切到 prep/ticket 正常继续，仍 list 再找）；复核仍无 → `_no_level=True` → `_finish(True)` 写 `done_day=today`，日志「今日没有已解锁的进入按钮 → 今天不再进」，同日再调直接跳过，不产生轮询倒计时。
  - prep 点开始后画面不变连续 2 次 → 视为已清票（记余票）写 `done_day` 收口；单轮最多 30 场；`MAX_STEPS` 180→800（含战斗等待步数）。
- **夹具/回归**：新增 `tests/fixtures_guardian/11_team_confirm.png`（16416 12:17 实机失败图）、`12_list_locked.png`（16448 全锁清单）；`tests/test_guardian_battle.py` 11→14 用例全过（队伍确认只点一次并顺流到补票、全锁清单当天收口且同日跳过、战斗中黑屏只等待不按返回键）；`gb_list_title` 两张清单页共用标题加入通用按钮豁免。


### 48. 守护之战第三轮实机：战斗期误判赛季页打断战斗（2026-12-28 13:05，v1.5.73）
- **现象**（16416，v1.5.72 首跑）：12:55:15 第 1 场开战，队伍确认/配料/烽火弹窗均正确通过；战斗实际开打（困难 第3章-关卡11，自动战斗约 3 分 40 秒上限）。12:55:25 弹窗关闭瞬间回准备页闪帧，被当 prep 又点一次开始并记成「第 2 场」；12:57:19 战斗中途 OCR 噪声误判成赛季页（`_on_season_page` 只凭单个「守护之战」字样），点屏幕中央 (0.5,0.571) 后等 12 秒，连续 unknown 第 3 次按返回键 → 第 4 次 unknown 判失败；实际战斗还在进行（关卡13，剩 1:48）。
- **修复**（`app/tasks/guardian_battle.py`）：
  - `_on_season_page(img, its)` 必须先命中 `season_card` 模板，或同时读出 ≥2 个赛季标题（公会讨伐战/守护之战/实证战场），杜绝战斗 OCR 噪声误判。
  - 新增 `_in_fight`：`_in_battle` 下连续 2 次 unknown 即确认已进入战斗；此后只认结算类状态（chest/result/item/rankup/ticket），其余（含误判的 season/prep/main 等）一律继续等待并每 10 秒记一次日志；等待上限 150→300 秒；回到结算类状态才清标记。
  - 弹窗点击后加短睡（配料 1.0s / 烽火 2.0s / 队伍确认 0.8s），避免关弹窗回准备页的闪帧被再点一次开始战斗。
- **回归**：`tests/test_guardian_battle.py` 14→15 用例全过（新增：战斗中误判赛季页不得点卡片/按返回键，仍正常开箱进补票）。16448 全锁清单在 v1.5.72 实机已验证：12:55:15「今日没有已解锁的进入按钮 → 今天不再进」并记完成，不再轮询。


### 49. 守护之战第四轮：选关先看当前屏难度逐个看 + 队伍必须 5/5 才算配好（2026-12-28 13:20，v1.5.74）
- **用户**：「没有全部取消然后配置阵容吗」「然后不要下直接下滑找进入啊，优先看上方难度解锁没有再下滑」「根据难度一个个看」。
- **选关修复**（`app/tasks/guardian_battle.py`）：
  - `_pick_and_enter` 不再一上来滑到底：先看当前画面，按难度 简单→普通→困难→专家→大师→无限 逐个读标签（`_difficulty_status`），看哪些行右侧是绿色「进入」并逐行列日志（如「简单:可进入，普通:未解锁…」）；当前屏有就选其中最下面（最高难度）的可进入行直接点；一屏都没有才上滑一屏再看，滑到画面不再变化（到底）仍没有 → `_no_level` 当天收口。最多 7 屏。
  - 之前「直接滑到底」会把上方唯一的已解锁绿灯滑出屏幕（12:55 实机 16448 顶部「猛烈的命运火团」明明有绿色进入却被判全锁）。
- **队伍配置修复**：
  - 只配到部分饼干不再写 `team_season`：新增 `team_count`（`_setup_team` 记实际成功数），5/5 全到位才记本赛季已配；不足则清掉 `team_season` 并日志「本次先这样开打，下次进来重新全部解除再配」；同一轮 `_team_tried` 防止反复进队伍设定。旧状态没有 `team_count` 的视为未配好，下次进准备页自动「全部解除→3 宝物→5 饼干」重配。
  - 搜寻：`COOKIE_SEARCH={"火精灵饼干":"火精灵"}`（星星塔同源：搜全名没结果）；输入后先校验仍在搜寻态，结果卡 OCR 用 `scale=1.5` 读「等级/级」；逐只日志 `（n/5）`。
- **回归**：`tests/test_guardian_battle.py` 15→17 用例全过（当前屏有绿灯不下滑且按难度逐个看、全锁屏下滑一屏后再点、队伍 3/5 不记赛季并下次重配）。


### 50. 守护之战第五轮：队伍必须全部解除后真正配满 5 只饼干 + 3 宝物（2026-12-28 13:58，v1.5.75）
- **用户**：「怎么没配置队伍啊，就上一个怎么可能打得过」（13:41 实机准备页只剩 1 只饼干）。
- **现象与根因**（16417 实机）：v1.5.74 的 `_setup_team` 改为「全部解除 → 逐只搜 5 只饼干 → 装 3 宝物」后，清空队伍会留下「至少必须派出1个饼干 / 确认」模态弹窗（挡住后续所有点击）；脚本点「搜寻」被弹窗吃掉，接着「点清空搜索框 (0.531,0.719)」恰好落在弹窗「确认」上把弹窗关掉，于是 `_on_cookie_search` 判失败 → `team_count 0`，只剩之前旧阵容里 1 只饼干（宝物三件靠模板查找仍装上了）。
- **修复**（`app/tasks/guardian_battle.py`）：
  - `_setup_team` 重写为实机验证流程：队伍设置 → 页签1 → 「全部解除」清空旧阵容 → 检测并点掉「至少必须派出1个饼干」确认（兜底再查一次中间「确认」）→ 「快速上阵」(0.888,0.321) → 确认弹窗「将会自动上阵较强的饼干和宝物。是否确认？」点「确认」(0.598,0.703) → 游戏自动上满 5 只较强饼干 + 3 件宝物。
  - 新增 `_count_team_cookies`（数 [0.20,0.40,0.80,0.72] 内「90级/100级」标签）与 `_read_team_power`（读右上 [0.84,0.11,0.99,0.20] 战力）；配不满最多重点一次快速上阵，`_team_count` 记实际数，5/5 且战力>0 才写 `team_season/team_count`。
  - 移除中文输入法逐只搜寻饼干的老链路与 `StarTowerTask` 依赖；新增 `_find_text` 工具。
- **实机**（16417，13:55）：`BEFORE state = prep` → 点队伍设置/页签1/全部解除/快速上阵/确认 → 「快速上阵后上阵 5/5 只饼干，战力 7,063,096」→「本次队伍配置完成（5/5 只饼干，战力 7,063,096）」→ 返回准备页 `AFTER state = prep`，准备页队伍区 5 只饼干立绘在位。
- **夹具/回归**：新增 `13_team_setup_warn.png`（空队提示弹窗）、`14_team_empty.png`（全部解除后空队）、`15_fast_fill_dialog.png`（快速上阵确认弹窗）、`16_team_filled.png`（快速上阵后 5/5 + 战力 7,063,096）；`tests/test_guardian_battle.py` 17→18 用例全过（`test_setup_team_all_clear_then_fast_fill_5_of_5`：断言 全部解除→空队提示确认→快速上阵→确认 顺序、回到 prep、`_team_count==5`、日志含「上阵 5/5 只饼干，战力 7,063,096」）。全套回归待跑。
- **回归/发版/实机确认**：全套测试脚本 rc=0（`test_guardian_battle.py` 18/18）；打包 `build1575` → GitHub Release v1.5.75（id 500433776，全量 169.4MB / delta 0.61MB / bsdiff 1.88MB）+ `cdn_api_push.py` 4 文件与 tag 均 201；桌面安装器更新；本地 `D:/小鸡辅助` 覆盖（旧 exe 备份 `_开发归档/backup_v1.5.74_exe`）；`tidy_dev.py` → `git commit fbfba85`。启动 v1.5.75 并点「▶ 全部开始」；14:42:10 守护之战在生产环境实跑：清单首屏「普通:可进入，困难:可进入，专家/大师:未解锁」→ 点困难进入 → 「全部解除」→「快速上阵」→确认 →「上阵 5/5 只饼干，战力 7,063,096」→「阵容已全部解除并重配完成（5/5）→ 本次记为本赛季已配置」，状态文件写入 `team_season=2-22 / team_count=5`；随后第 1 场战斗→开箱→下一阶段→升阶→清单难度扫描→再进专家开打，整条链路正常。
- **遗留小瑕疵**：点「未装配配料确认」后约 2 秒准备页闪帧被再次判 `prep` 又点一次「开始战斗」，同一场被多记 1 场（计数偏大，不影响战斗和结算；票数上限内不会触发 30 场上限）。下版可在 `_in_battle` 下短时间 `prep` 视为闪帧等待处理。


### 51. 守护之战第六轮：开战后闪帧不再重复点开始、加载噪声误判队伍层不再按返回键（2026-12-28 14:56，v1.5.76）
- **现象**（v1.5.75 生产实跑 16416，14:42–14:52）：
  - 每次点「未装配配料确认」后约 2 秒画面还停在准备页（闪帧），被再点一次「开始战斗」并记成下一场（14:42:47 第 2 场、14:46:28 第 4 场、14:52:09 第 6 场），实际只打一场 → 场次计数翻倍。
  - 14:46:31–14:46:37 加载/战斗过渡期 OCR 噪声误判成 `treasure_pick`（读到「装备宝物」），`_classify` 后直接进「停在队伍设置层 → 返回键」分支连按 6 次返回键（幸好加载帧忽略，战斗正常结算）。
- **根因**：`_in_battle` 只在 `unknown` 分支里生效；点开始后画面若被认成 `prep` 或队伍设置层状态，会照常重新点开始 / 按返回键；`prep` 状态还会在分支前把 `_in_battle` 清掉。
- **修复**（`app/tasks/guardian_battle.py::run`）：
  - `prep` 且 `_in_battle` 且距 `_battle_start` < 8 秒 → 判闪帧：不清 `_in_battle`、不点开始，`_battle_unknown += 1`（≥2 置 `_in_fight`），首次记「刚开战仍拍到准备页（闪帧）→ 等待加载」，睡 1.5 秒继续。
  - `team_setup/cookie_search/treasure_pick` 分支在 `_in_battle` 下改为只等待（计 `_battle_unknown`、≥2 置 `_in_fight`、10 秒一次日志「战斗中误判为队伍设置层 → 继续等待」），绝不按返回键；只有不在战斗时才按返回键退出队伍层。
- **回归**：`tests/test_guardian_battle.py` 18→19 用例全过（新增 `test_flash_prep_not_retapped_and_battle_team_layer_noise_ignored`：断言只点 1 次开始、无任何 back、日志含闪帧等待）。全套回归待跑。
- **追加修复（实机 14:57 发现，同类问题）**：大师难度「第 5 场」打了 301 秒仍无结算 → 超时按返回键退场、任务未完成。失败截图 `145716` 实为游戏弹窗 **「选择下一组战斗队伍」**：大师/无限难度一关要多队接力，队伍1（7,063,096）全军覆没后要选队伍2（4,235,502）/ 队伍3（6,006,235）点绿色「战斗」继续接力。
  - 新增 `next_team` 状态：`_on_next_team` 认「选择下一组 / 下一组战斗队伍 / 全军覆没(且非最终分数)」；`_in_fight` 分支放行 `next_team`（清 `_in_fight` 保留 `_in_battle`）；`run` 新增分支按三行队伍按钮列 x≈0.742、行 y=0.341/0.483/0.625 逐个测绿色（`_green_at`），点第一个绿色行的「战斗」并重置 `_battle_start` 继续等；OCR 兜底找右侧「战斗」文字；三队全灭才按返回键退出。
  - `BATTLE_TIMEOUT` 300→700 秒（多队接力一场可能 5~10 分钟）。
  - 新增夹具 `17_next_team.png`（14:57 失败截图）与 `test_next_team_dialog_picks_green_battle_and_continues`；`tests/test_guardian_battle.py` 20/20。
- **回归/发版/实机确认**：最终代码全套 32 个测试脚本 rc=0（`test_guardian_battle.py` 20/20）；打包 `build1576b` → GitHub Release v1.5.76（id 500482532，全量 169MB / delta 0.61MB / bsdiff 1.83MB）+ CDN 同步成功（4 文件 + tag v1.5.76）；桌面安装器更新；本地 `D:/小鸡辅助` 覆盖（旧 exe 备份 `_开发归档/backup_v1.5.75_exe`）；`tidy_dev.py`；`git commit`。
- **实机现场**（15:20–15:28）：16417 上 v1.5.75 遗留的「选择下一组战斗队伍」弹窗里，队伍1（7,063,096）与队伍2（4,235,502）都全军覆没，队伍3（6,006,235）绿色「战斗」→ 手动点后通关第1章-关卡11，结算「获得关卡8奖励」→ 开箱 → 结果 → 升阶「大师1 → 精英大师4」→ 回清单（票 3/8，大师仍可进入，无限上锁）。证明多队接力机制真实存在且未按绿色行点击根本过不去。
- **启动**：15:28 启动 v1.5.76（窗口标题「小鸡辅助 v1.5.76」）；因桌面锁屏鼠标注入失效，改用 `PostMessageW` 向主窗口投递 WM_LBUTTONDOWN/UP 点击「▶ 全部开始」成功；15:31 定时重启 MuMu 实例1 后自动连回，2/2 实例继续跑任务（16448 先跑热气球/列车/广场，16416 从海贸/竞技场/矿山继续）。
- **实机确认（15:44，16416，v1.5.76）**：`守护之战` 跳过队伍配置（沿用已记 `team_season=2-22 / team_count=5`）→ 清单「专家:可进入，大师:可进入，无限:未解锁」点大师进入 → 15:44:45 配料确认 → 15:44:47「刚开战仍拍到准备页（闪帧）→ 等待加载」（不再多记第 2 场）→ 15:45:45 队伍1 覆没自动点 `(0.742,0.483)` 换队伍2 → 15:46:21 自动点 `(0.742,0.625)` 换队伍3 → 15:47:42 下一场再自动接力队伍2，全程无返回键误按。大师难度队伍1/2 会被清掉，需队伍3 接力，或该关确实较难需多次尝试（票 3/8 递减）。


### 53. 守护之战第八轮：队伍改回「指定阵容手动配」（不要快速上阵）（2026-12-28 19:50，v1.5.77）
- **用户**：「为什么要切换队伍啊，直接点配置法宝然后上饼干退出不就行，我不是给阵容了，然后不要快速上阵」。
- **改动**（`app/tasks/guardian_battle.py`）：
  - `_setup_team` 去掉「快速上阵」，改回按 `COOKIES`（千年古树 / 魔女饼干 / 永恒砂糖 / 火精灵饼干 / 纯香草饼干）+ `TREASURES`（红哨子 / 老旅人的致胜秘籍 / 紫闹钟）手动配：队伍设置 → 页签1 → 「全部解除」→ `_dismiss_empty_warn` 关掉可能弹出的「至少必须派出1个饼干」→ 点 `TEAM_TREASURE_SLOTS[0]` 开「装备宝物」弹窗，用 `StarTowerTask._find_visible_treasure` 逐件找图标、点 `DIALOG_TREASURE_SLOTS[i]` 装到槽 1/2/3（只开一次弹窗，装完 back 关）→ 点「搜寻」(`OCR/图色:搜寻`) → 逐只：`SEARCH_CLEAR_X` → `SEARCH_INPUT` → `ADBKeyboard` 输名字（`COOKIE_SEARCH` 火精灵饼干→火精灵）→ `keyevent 66` → 校验 `_on_cookie_search` → 结果卡 `SEARCH_CARD_BOX=[0.07,0.78,0.25,1.0]` scale=1.5 读「等级/级」→ 点 `SEARCH_RESULT=(0.14,0.88)` 上阵（日志 `（n/5）`）→ 在搜寻态读队伍区「N级」标签数 + 右上战力给 `_team_count`（`hit_n` 兜底）→ 一次 back 退出搜寻态回准备页；finally 恢复原输入法。
  - 恢复 `from .star_tower import StarTowerTask` 与 `COOKIE_SEARCH`、`TEAM_TREASURE_SLOTS / DIALOG_TREASURE_SLOTS / SEARCH_BTN / SEARCH_INPUT / SEARCH_CLEAR_X / SEARCH_RESULT / SEARCH_CARD_BOX` 常量；v1.5.76 的闪帧 / 队伍层只等待 / `next_team` 接力 / `BATTLE_TIMEOUT=700` 全部保留。
  - 坐标全部按 16417 实机截图重核（`gb_s5` 搜寻态：输入框 y≈0.724、X≈(0.530,0.724)、第一张结果卡中心≈(0.139,0.888)、「搜寻」钮≈(0.046,0.872)；`gb_s12` 空队页；`fixtures_treasure_page1` 弹窗三槽 x≈0.171/0.275/0.380 y≈0.283）；v1.5.74 那组旧坐标 (0.138,0.365)/(0.775,0.235)/… 已废弃。
- **实机**（16417，19:49 与 19:52 两次）：`BEFORE state = prep` → 全部解除 → 宝物槽1 → 三件模板命中 0.98/0.95/0.80 分别装槽 1/2/3 → 搜寻依次上阵 5 只 → 「手动配队后上阵 5/5 只饼干，战力 6,604,425」→「本次队伍配置完成（5/5 只饼干，战力 6,604,425）」→ `AFTER state = prep`；进队伍设置页核实：5 只饼干（90 级火精灵 + 4 只 100 级）+ 顶部 8/12/12 级三宝物，可重复配（两次战力一致，幂等）。本次两次「全部解除」后未弹空队提示（防御逻辑保留）。
- **夹具/回归**：新增 `18_cookie_search.png`（实际搜寻态 gb_s5）、`19_treasure_pick.png`（装备宝物弹窗）；`EXPECTED_STATES` 增 `18→cookie_search / 19→treasure_pick`（矩阵 17→19 张）；`_TeamDev` 改为手动配队状态机 + `_FakeAdb`（校验 ADB_INPUT_B64 解码出的输入词序列）；原 `test_setup_team_all_clear_then_fast_fill_5_of_5` 改为 `test_setup_team_all_clear_then_manual_treasures_and_5_cookies`（断言无快捷上阵、3 宝物名与弹窗槽、输入 5 词、点卡 5 次、顺序 全部解除→空队提示→宝物槽1→槽3→搜寻→结果卡、回 prep、`_team_count==5`）；`tests/test_guardian_battle.py` 20/20。
- **回归/发版**：全套 32 个测试脚本 rc=0（`test_guardian_battle.py` 20/20）；打包 `build1577` → GitHub Release v1.5.77（id 500807557，全量 169.4MB / delta 0.61MB / bsdiff 1.79MB，增量约 2.41MB）；CDN git fetch 失败（exit 128）→ `cdn_api_push.py --tag v1.5.77` 4 文件 + tag 均 201；桌面安装器更新；本地 `D:/小鸡辅助` 覆盖（旧 exe 备份 `_开发归档/backup_v1.5.76_exe`，保留 `_internal/adb`）；`data/guardian_battle_state.json` 记 16417 `team_season=2-22 / team_count=5`；`tidy_dev.py`；`git commit`。


### 54. 周年庆典幸运骰子：「以下道具不足」弹窗不识别一直点卡死（2026-12-28 20:36，v1.5.78）
- **用户**：「看我mumu最新截图文件夹的截图，道具不足弹窗不会识别一直在点卡死」。
- **现象**（16448 生产实跑 20:29–20:33，v1.5.77）：进入「苹果糖饼干的幸运骰子」，骰子 0/1 → 点「掷骰子」后弹「以下道具不足 / 0/1 骰子 / 前往商城 / 右上 X」模态弹窗；之后日志每 6 秒一轮「幸运骰子 「一次使用所有骰子」未勾上（继续尝试）→ 幸运骰子 点「掷骰子」→ 勾选×2」死循环 30 次（约 3.5 分钟）才退出，下轮周年庆再进又循环。
- **根因**：弹窗只盖中间，背景「苹果糖饼干的幸运骰子」标题与右下「掷骰子」按钮仍可 OCR → `_classify` 判 `dice_main`（`museum_shortage` 只认「以下道具不足」且在处理链里不在骰子分支）；`_green_checked` 在遮罩下读不到绿勾 → 反复点复选框+掷骰子；骰子 0/1 永远弹窗，永不推进。
- **修复**（`app/tasks/anniversary.py`）：
  - `_classify`：先于 dice 区块判「以下道具不足」（框 [0.20,0.25,0.80,0.52]）：若同时有「前往商城」([0.28,0.58,0.74,0.84]) 或背景是骰子页（「掷骰子」/「苹果糖饼/幸运骰子」标题）→ 新状态 `dice_shortage`；否则 `museum_shortage`（纪念展绿色「确认」不误判，原独立判断并入此处）。
  - 新增 `_close_shortage(dev, log)`：点弹窗右上 X（OCR X/× 框 [0.60,0.16,0.78,0.36] 命中 (0.68,0.27)，兜底固定 (0.688,0.266)），最多 3 次，仍不关再按返回键；关掉返回 True。
  - `_sub_dice`：`_wait_state` 目标加 `dice_shortage`；循环 `st == "dice_shortage"` → 日志「弹「以下道具不足」（骰子 0/1）→ 骰子已用完，关弹窗收工」→ `_close_shortage` → break 回大界面（投掷 0 次照常收工返回 True）。另加 OCR 漏字兜底：连续两次 `dice_main` 且画面签名差 < 0.8（点掷骰子没任何变化）→ 判被弹窗挡住 → `_close_shortage` 收工，绝不死循环。
  - `_handle_generic` 加 `dice_shortage` 分支调用 `_close_shortage`。
- **实机**（16448，20:38，停掉旧主程序后用调试脚本）：`BEFORE unknown` → `_ensure_hub` 进周年庆 → `_sub_dice`：「点击 幸运骰子图标」→「点「掷骰子」」1 次 →「幸运骰子 弹「以下道具不足」（骰子 0/1）→ 骰子已用完，关弹窗收工」→「点击 道具不足弹窗 X @(0.683,0.272)」→「本轮共投掷 0 次 → 回大界面」→ `sub_dice RESULT True`，`AFTER state = hub`（截图确认回到 3周年纪念庆典大界面）。
- **夹具/回归**：新增 `tests/fixtures_anniv/dice_shortage.png`（用户 MuMu 20261228-203006 截图）；`test_classify_all_16_real_screens` 加 `dice_shortage→dice_shortage`（`museum_shortage→museum_shortage` 不误判）；新增 `test_dice_shortage_popup_recognized_and_closed`（1080p/720p 识别、点 X 关弹窗、不点掷骰子/不点复选框/不按返回键、日志含「以下道具不足」「骰子已用完」）；`test_anniversary.py` 9→10 用例全过。
- **回归/发版**：全套 32 个测试脚本 rc=0（`test_anniversary.py` 10/10）；打包 `build1578` → GitHub Release v1.5.78（id 500866905，全量 169.4MB / delta 0.61MB / bsdiff 1.35MB，增量约 1.96MB）；CDN git fetch 失败（exit 128）→ `cdn_api_push.py --tag v1.5.78` 4 文件 + tag 均 201；桌面安装器更新；本地 `D:/小鸡辅助` 覆盖（旧 exe 备份 `_开发归档/backup_v1.5.77_exe`，保留 `_internal/adb`）；`tidy_dev.py`；`git commit`。

### 55. 隐身窗口只隐藏本程序添加的实例：修掉误隐藏用户实例「饼干人 3」（2026-12-28 21:10，v1.5.79）
- **用户**：「怎么隐藏把我饼干人3也给隐藏了，不是说只隐藏小鸡辅助添加的实例吗」→「把我饼干3弄回来啊，我怎么操作」。
- **现场**：用户自己的 MuMu 实例 idx5「饼干人 3」（adb `127.0.0.1:16544`，pid 26484）主窗口 hwnd 6359184 被 `ShowWindow(SW_HIDE)` 隐藏（`IsWindowVisible=0`，但进程与游戏都在跑）。
- **根因**：① `mumusdk._window_by_name` 精确匹配不到后有 `if name in title: return hwnd` 子串兜底——实例「饼干人」窗口被隐藏后主窗标题变空/`MuMuNxDevice`，`window_for_serial("127.0.0.1:16448")` 走 `_window_for_index` → `_window_by_name("饼干人")` 子串命中「饼干人 3」的 hwnd 6359184；② `main_window._ghost_scope_hwnds` 反查 `window_for_serial` 后未校验标题，把 6359184 收进隐身范围 → `_hide` 连用户实例一起隐藏。
- **修复**：
  - `app/core/mumusdk.py::_window_by_name`：只认「完全相等」或「前缀 + 分隔符（空格/括号）+ 后续不是数字」；「饼干人2」「饼干人-3」「饼干人 3」都不再算「饼干人」。
  - `app/ui/main_window.py::_ghost_scope_hwnds`：反查得到的 hwnd 必须窗口标题（去空白）与实例名（去空白）完全相等才收；按标题直接命中的本身是严格相等。
  - `tests/test_ghost_scope.py`：`test_scope_hwnds` 改断言（改名卡片反查不收、「饼干人」vs「饼干人 3」不收、「饼干人 3」名字一致才收、999 不收），新增 `test_window_by_name_no_prefix_cross_match`；8 用例 ALL PASS。
- **恢复现场**：停掉旧主程序（PID 20972）后对 hwnd 6359184 做 `ShowWindow(SW_RESTORE)` + `SW_SHOW`，窗口恢复可见（1055×633，画面「裂缝守护者 挑战结果」）；`mumusdk.show_window("127.0.0.1:16544")` 对已隐藏的旧窗口单独调用不生效，需直接对 hwnd ShowWindow（或 MuMu 管理器里重新显示/重启该实例）。
- **回归/发版**：全套 32 个测试脚本 rc=0（`test_ghost_scope.py` ALL PASS）；打包 `build1579` → GitHub Release v1.5.79（id 500889355，全量 169.4MB / delta 0.61MB（3 文件）/ bsdiff 1.47MB，增量约 2.08MB）；CDN git fetch 失败（exit 128）→ `cdn_api_push.py --tag v1.5.79` 4 文件 + tag 均 201；桌面安装器更新；本地 `D:/小鸡辅助` 覆盖（旧 exe 备份 `_开发归档/backup_v1.5.78_exe`，保留 `_internal/adb`）；`tidy_dev.py`；`git commit`。
- **现场恢复（补充）**：21:16 前后 MuMu 全部实例播放器进程退出（含用户实例「饼干人 3」旧 hwnd 6359184 消失）；用 `mumu-cli control -v 5 launch` 重新拉起实例5（新 pid 26708，hwnd 259590874，adb 端口漂移 16544→16545，窗口默认可见），再依次 `mumu-cli control -v 1/2 launch` 拉起实例1（pid 24852，16416）与实例2（pid 7160，16449）；16416 停在竖屏 MuMu 桌面、任务只旋正不推进 → `adb shell am start -n com.tencent.cookie/.MainActivity` 进游戏恢复横屏后正常推进；主程序 v1.5.79（PID 2620）重新连接两实例跑任务。隐身开关开着时只隐藏了配置里的「饼干人2」「饼干人」窗口，用户实例「饼干人 3」保持可见（修复生效）。


### 56. 守护之战准备页「战斗开始」文案死循环 + 主循环正常子界面降噪（2026-12-30，v1.5.80）
- **用户**：「排查一下守护之站，以及其他的有没有什么地方要优化的，然后手机版别忘了同步更新」。
- **现象**（16416，12-30 17:58–19:03，约 1 小时）：清单点「无限进入」→ 准备页判 `unknown` → 连按 3 次返回键 → 回清单 → 再点「无限进入」，循环约 1 小时；12-30 日志 9794 行含「守护之战」。失败截图 `127_0_0_1_16416/认不出界面-守护之战：连续#次认不出画面→返_20261230_175914.png` 显示右下按钮文案已变为「战斗开始」，旧 `gb_start_btn.png` 模板命中 0.00，`_classify` 判 `unknown`。
- **修复**（`app/tasks/guardian_battle.py`）：
  - `_on_prep` 兼容「开始战斗 / 战斗开始」（框 [0.72,0.82,1.0,1.0]）并保留左下「队伍设置」双证据，不再只依赖旧模板。
  - 点击开始战斗坐标优先模板，未命中时用 OCR 命中「战斗开始/开始战斗」中心，兜底 (0.900,0.905)。
  - 新增 `_unknown_cycles` 熔断：连续 3 轮「认不出→返回键→又被清单拉回」则当天收手并写 `done_day`，避免占死调度；只有真正推进到 `prep/chest/result/item/rankup/ticket` 才清零；`_unknown_streak == 3` 返回键后清零以便累计轮次。
- **其他优化**（`app/core/nav.py`）：扩展 `BENIGN_SCREEN_WORDS`，把实机抽样证实的正常子界面（王国生产总览、共鸣星星塔、许愿树、未知的地底矿山、第3/第4区域、裂缝守护者、守护之战等）计入「已知子界面」，清场按返回键时不再污染问题收集与失败截图。
- **夹具/回归**：新增 `tests/fixtures_guardian/20_prep_fight_start.png`；`EXPECTED_STATES` 加 20→`prep`；`test_guardian_battle.py` 新增 `test_prep_fight_start_button_variant_recognized` 与 `test_unknown_cycles_finish_day_instead_of_loop`，22/22 通过；全套 32 个测试脚本 rc=0。
- **回归/发版**：全套 32 个测试脚本 rc=0（`test_guardian_battle.py` 22/22）；打包 `build1580` → GitHub Release v1.5.80（id 503898915，精简全量 16.0MB / delta 0.61MB / bsdiff 1.50MB，增量约 2.11MB）；CDN git push 失败（exit 128）→ `cdn_api_push.py --tag v1.5.80` 4 文件 + tag 均 201；桌面安装器更新；本地 `D:/小鸡辅助` 覆盖（旧 exe 备份 `_开发归档/backup_v1.5.79_exe`，保留 `_internal/adb`）；`git commit 1cb6eac`。
- **手机版同步**：用户明确手机版识别精度/OCR 与 PC 不同，已完善流程不改动；仅同步新功能——`lib/配置.js` 新增与 PC `GROUPS` 对齐的 `SUB_GROUPS / TASK_GROUP / getSubOn / setSubOn / isSubAnyOn`（兼容旧 `anniv_* / bounty_buy_diamond / parrot_coin_buy` key），`主.js` 展开细分子功能勾选与调度层跳过，各功能入口与内部子动作加细粒度开关，`功能/周年庆典.js` 同步 v1.5.78 骰子「以下道具不足」弹窗识别与关闭；手机版全部新增代码严格 ES5，`check_syntax.py` 与所有非 XML JS `node --check` 通过。手机版不新增守护之战（只有裂隙守护者）。
