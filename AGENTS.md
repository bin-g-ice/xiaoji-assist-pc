# 给 AI 编码代理的强制约定（小鸡辅助 PC 版）

本文件供任何模型 / 接手者进入仓库时第一时间读取，确保换模型也能无缝继续开发。

## 必读顺序

1. `DEVELOPMENT.md` —— 开发手册与全部规范（架构、命令、业务规则、坑位、发版流程）
2. `WORKLOG.md` —— 每轮变更记录（当前最新到第 38 节）
3. `README.md` —— 面板功能与用户侧说明
4. `app/version.py` —— 当前版本（唯一真源）

## 不可违反的硬规则

- **运行时与源码边界**：`D:\小鸡辅助` 顶层只保留运行时（`小鸡辅助.exe`/`_internal`/`data`/`installed.txt`/`调试`）、源码与文档目录、`_开发归档`。运行时文件和 `data/` 绝不移动、绝不入库。
- **只留最新版**：`_开发归档` 与 `release/out` 不保留旧版本；整理用 `tools/tidy_dev.py`（可 `--dry-run`），旧产物送回收站，清单追加写入 `整理清单.txt`。
- **版本唯一真源**：`app/version.py::APP_VERSION`；发版前确保 GitHub Release 资产齐全（全量 zip + version.json + manifest + 增量 + 补丁），否则热更新不生效。
- **实机测试实例**：只用 `饼干人2 = 127.0.0.1:16416`，不要动其他账号。
- **识别与安全**：不得绕过 `nav._gtap/_gswipe` 安全闸、居中弹窗 X 优先、`ADB_INPUT_B64` 中文输入、失败截图指纹去重；固定阵容成功后跳过 `_apply_synergy`，配置失败取消开战。
- **饼干名**：以 `app/tasks/star_tower.py::LINEUP` 为准（淘气饼干、薄荷巧克力饼干），不要加模糊别名。
- **构建防拦截**：`build_exe.py` 的混淆缓存只归档/改名，不用 `shutil.rmtree`；输出被占用用 `XJ_DISTPATH`。

## 每次开发结束必须做

1. **同步更新 `DEVELOPMENT.md`**（本手册）—— 若发现手册与代码不符，先修手册再改代码。
2. **追加 `WORKLOG.md`** 一节：时间、版本、现象、根因、修复、回归结果。
3. 加/跑全套回归 `for f in tests/test_*.py; do ./.venv/Scripts/python.exe "$f"; done`，要求全部 rc=0。
4. 涉及发版：更新 GitHub Release + 桌面安装器 + 本地覆盖安装，并 `git commit`。
5. 跑 `tools/tidy_dev.py`，保证只留最新版本。

当前基线：**v1.5.72**（第 44 节：大骚动跳转后角色站上关卡被立绘遮挡 → 箭头+中心关卡编号定位，PC/APK 同步），30 个测试脚本（`test_chaos_map_node` 5/5 含当前位置箭头/中心关卡编号与主街不误报；`test_auto_resolution` 6/6 含瞬时失败重试；`test_anniversary` 9/9 含特别热气球按小时延迟与纪念展绿色奖励气泡；`test_train_notice_dialog` 7/7 含注意弹窗合并按钮、run() 时序与发车后抵达时间冷却断言；`test_multi_tpl_720` 8/8 含 is_plaza 不误判主街；`test_star_tower_stars` 18/18 含点前重新定位、详细星级记录、多偏移满星判定、满星200层刷取、100%直刷、200层三暗星与57/60直选；`test_nav_modal_and_shots` 5/5 含星塔剧情弹窗返回键优先；其余见 WORKLOG 29–41）（后续提交见 `git log`）。
注：v1.5.72 含守护之战斗整第二轮修复（队伍设置确认弹窗/战斗等待/全锁收口），v1.5.71 含守护之战加载等待修复（v1.5.70 起的守护之战 + 全任务子功能细分/日常签到合并）；实机调试仍只在 127.0.0.1:16416，发版前须先给方案等确认。
