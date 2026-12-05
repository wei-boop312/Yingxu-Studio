# 当前状态

最新摘要（2026-12-03）：按用户最新安排完成代码交接，新增图片实测由用户后续自行进行。当前单SKU V3、Amazon美国站、英语；真实生成候选已判关键缺陷返工，未有正式交付。当前代码批次293单元、149合同、382架构师Python、14原生Studio和生产网页业务等检查通过，详见文末及交接报告；完整AI理解、十图质量和宿主实机矩阵仍未验收，项目总关口未签。下文早期双SKU、旧宿主版本和未运行描述保留为历史记录。

## 2026-12-03：工作台视觉与操作简化

按用户要求改造项目工作台：深绿侧栏、留白布局、真实商品预览、实际通过进度和随项目状态变化的“下一步”；四步入口为商品资料、逐图安排、制作检查、交付。手机布局优先展示下一步按钮，390px 无横向溢出。高级管理和执行说明折叠，原有专家操作保留。

新建流程由商品→SKU→项目三个独立表单合并为商品名称、目标市场和套图模板，一次事务创建元数据；默认 Amazon 美国站/英语、1600×1600 JPEG，可后续调整。新增0077迁移与租户隔离、不可变的请求记录；相同幂等键可核对已创建项目，刷新不自动重发。策划默认带入已确认的事实及有参考的物理面；提供显式“使用建议策划”，只处理就绪、未策划图号，跳过需复核项。高级证据可展开调整，保存策划不触发生成。

本批工作树验证：Ruff格式/规则和mypy Linux/Windows 160文件通过；TypeScript与Vite生产构建通过；新增4项Node策划默认值测试通过并纳入根检查入口；新增4项真实PG入门集成测试通过，既有14项Studio集成测试通过。生产浏览器新建/丢回复恢复/390px检查和完整人工导入、7张批量策划、逐图审核、8/10→10/10 ZIP哈希及文件清单、刷新和案例复用共2场景通过；执行回复丢失模拟另1场景通过。新增浏览器场景生成POST为0，未新增真实模型调用，未改变V3真实画质待人工验收的结论。仅迁移本项目隔离开发/测试数据库。详情见[工作台改版说明](WORKSPACE_REFRESH.md)。

2026-11-19，分支 `codex/project-closure`，由用户授权开始执行完整闭环计划。M3 本地业务验收已通过，当前提交的 CI 和后续执行/质量关口仍待验证。

- M0：新增根级检查/进程入口、锁定的隔离环境、原生测试服务与根级 CI；本机基线和合成双 SKU 样例已记录。
- M1：修复端口/循环/节点参数校验和离线尺寸测试假阳性；旧浏览器直接提交入口已关闭。架构师当前 364 项 Python 测试及 Node 模拟交互检查通过；这不是宿主/GPU 证明。
- M2：新增 0069—0074 迁移，复用原账号和资产，建立 SKU、参考职责、不可变事实/计划、可变图号和市场语言合同；隔离数据库已迁移，未迁移生产。
- M3：新工作台包含资料、策划、人工导入、逐项审核、草稿/正式 ZIP 交付和案例保存。11 项真实 PG/S3 服务测试通过、0 跳过，包含 8/10→10/10、换图审核失效、导出事实修订冲突及跨用户/SKU 拒绝；生产构建的真实浏览器完整流程和 390px 移动端均通过，下载 8 张独立文件的规格/哈希一致；整轮 299 项原生测试通过，0 跳过。BIZ_CLOSED 等待当前提交 CI。
- M4：用户已打开 Comfy Desktop 1.1.9；实际 GET 验证后端 0.43.0、前端 1.57.4、1458 节点、约 8GB 显存。尚未完成统一执行连接、真实提交回收和双会话恢复验收；现有模型以视频模型为主。
- M5：真实双 SKU 商品素材、真实外观理解/重绘与人工画质结论、案例复用和独立恢复仍待完成。未把合成测试或原工程历史授权计为本轮真实模型验收。

执行清单见 [tasks.json](execution/tasks.json)，基线和当前证据见 [证据索引](execution/evidence/README.md)。源码整合来源清单保留为导入时基线；本轮改动另由 Git 与执行记录追踪。

## 2026-12-01：WB-W02-RESTORE-FIX-01 配置备份目录布局修复

在独立工作树 `w02/config-backup-monorepo-fix`（HEAD 617787c）修复 `apps/commerce/src/visual_platform/services/config_backup.py`：`capture_configuration` 原先把 `git --show-toplevel` 与传入的应用配置根做等值断言，而本仓库 Git 根在上层、应用根为 `apps/commerce`，备份创建走到配置采集时必然拒绝；同时 `ls-tree --full-tree` 用应用相对 pathspec，在仓库 scope 下匹配不到 required 配置，仅删根检查不能修复。现区分包含应用的 Git 根与应用配置根，计算并校验仓库内相对前缀，统一在 Git 根执行 `status` 与 `ls-tree` 并给 pathspec 加前缀，再把 `--full-tree` 返回的仓库相对路径还原为应用相对归档名；dirty/untracked 实现拒绝、提交/tree 身份、哈希/大小/allowlist、symlink 拒绝与恢复前校验均保留。

配置快照明确版本化：v1 为独立仓库根（原七字段不变，旧归档仍完整校验并可恢复），v2 为嵌套应用、新增并严格校验 `application_root`（应用根相对 Git 根的 POSIX 前缀）；`application_commit` 是包裹应用的仓库 HEAD，`source_tree` 是该提交整棵仓库树 id（也覆盖兄弟项目），`files[*].path` 与 `configuration/` 下路径始终是应用相对，不是仓库相对，也不把运行中实例/镜像版本推断为快照版本。`apps/commerce/tests/unit/test_config_backup.py` 追加真实临时 Git 仓库回归（嵌套应用、根级/兄弟同名 decoy、提交字节与恢复、tracked/untracked 实现拒绝、symlink/路径越界/秘密排除、v1 旧快照兼容），既有断言与恢复演练未改、未 skip。

验证：仅标准库 AST 语法检查与 `git diff --check` 静态核对；按任务约束未运行/导入项目模块、未运行单测或 CI、未启服务/端口/WSL/Docker/模型。新增回归测试 NOT_RUN，真实 CI 与恢复演练待另验。11/18 历史恢复 exit 1 的内部日志未取得，不能证明其根因；11/30 新重跑在 `browser-production` exit 1、未运行到恢复，本目录缺陷不是该浏览器失败的根因。本阶段未提交/推送/合并，不代表 BIZ_CLOSED 或项目完成。

## 2026-12-01：WB-W02-RESTORE-FIX-R2 第一轮审核定点修订

Codex 第一轮源码审核认可 R1 方向（Git 根与应用根分离、仓库相对前缀 pathspec、应用相对归档名、显式嵌套快照版本与 v1 旧读），但指出两处边界后暂未签收；R1 三份产物与四份源码 hash 已由 Codex 独立核验一致，`diff --check` 通过。本轮在同一独立工作树仅对 R1 未提交产物做两处定点修订，不重建、不回滚、不重写模块、不升级 schema，R1 说明与全部断言原样保留。

一、`safe_prefix` 对 `PurePosixPath('.')` 失守：其 `.parts` 为空而 `as_posix()` 仍为 `.`，`all(空)` 恒真，v2 快照可借此把 `application_root` 伪称为仓库根别名。现明确拒绝 `.` 及任何归一化后无 path components 的前缀，保留 version 整数检查、v1/v2 字段严格性、路径归一化、glob/控制字符/盘符/绝对路径检查；向既有非法前缀回归追加 `.`、`./`、点段、glob 与控制字符边界，只增用例，未放宽任何拒绝。

二、`test_nested_committed_configuration_symlink_is_refused` 原依赖 `Path.symlink_to`（普通 Windows 用户常无 NTFS symlink 权限），且目标 `../../../.local/runtime.json` 从 `rules/seeds` 多退一层。现改为跨平台真实 Git 夹具：临时仓库内 `hash-object -w --stdin` 写目标文本 blob、`update-index --cacheinfo` 注入 `120000` 条目、仅对该临时仓库 `config --local core.symlinks=false` 后 `checkout-index -f` 落地普通文件，目标修正为 `../../.local/runtime.json`。夹具先断言 `ls-tree` 为 `120000 blob`、工作区为普通干净文件、tracked 与 implementation scope 状态干净，再保留 `symlinks/submodules` 拒绝断言；不 skip、不伪造返回值、不放宽门禁，不改本机/项目 Git 配置。

核对仍仅标准库 AST 文本解析与 `git diff --check`；未运行/导入项目模块、单测、真实 CI、服务/端口/WSL/Docker/模型，新增与既有测试、恢复演练均 NOT_RUN。`W02恢复修复/results/revision-2/` 另存对冻结 HEAD 全量 diff、R1→R2 增量 diff、核对记录与短 RESULT，R1 三份产物不改动。未提交/推送/合并，不标 BIZ_CLOSED 或真实 CI 通过；当前 `browser-production` 失败仍待用户提供 artifact ZIP，不在本修订包处理，也不把静态核对冒充真实 CI 或项目完成。


### Codex 提交前复核

已核验 WorkBuddy R2 四份产物与四份实际源码指纹一致，两项审核意见已落实。Codex 使用项目锁定的 Ruff 0.17.5 规范化测试文件两处排版，AST 指纹逐项一致，未改变语义；两份 Python 文件 lint 与格式检查通过，diff --check 通过。WorkBuddy 原始产物和回执在工作区独立保留。此为源码与静态复核，单元测试、真实 CI、冷恢复和业务关口仍待本提交的 CI 结果验证，未合并或部署。

## 2026-12-01：生产浏览器选择器交互修订

79832af 的两组 CI 均已通过 offline（commerce unit/contracts、frontend unit/build、architect、格式/lint 与 Linux/Windows 静态类型检查）；native 迁移和真实集成返回 0，但两组均止于 browser-production，未执行冷恢复。已从 GitHub 官方 API 下载并校验 PR 组诊断 ZIP：9 个真实生产浏览器用例中 8 个通过，studio 套图闭环在选择 allowed_faces 多选项后等待 aria-expanded=false 超时。组件为多选模式，测试辅助方法只调用 blur，未可靠关闭弹层。

仅修订 e2e/studio.spec.ts 的 choose 辅助方法：选择选项后，只有 aria-expanded 仍为 true 时向当前 combobox 发送 Escape，再执行原有 blur 与闭合断言；单选已关闭时不发 Escape，避免冒泡关闭 Modal。选项定位、角色/名称、闭合断言、8/10 部分交付及全部业务断言保留，未增加等待时间或跳过测试；页面实现未改。Node --check 语法核对与 git diff --check 已通过，实际浏览器和恢复仍待新提交 CI 验证。

## 2026-12-01：WB-W02-ARTIFACT-HYGIENE-01 CI 工件上传清单卫生修订

依据 `W02恢复修复/scope-audit/CODEX-AUDIT-REVIEW.json` 与 `evidence-hygiene.json` 确认的旧工件问题，本轮在冻结 HEAD `77c10df` 的工作树仅做最小可审查补丁：从 `.github/workflows/studio.yml` 的 native `Upload native evidence` 步骤 `upload-artifact.path` 清单移除 `docs/execution/evidence/browser-current.json` 与 `docs/execution/evidence/browser/*.png` 两行。这两行显式把 2026-11-18 Windows 本机、恒定文件名、不随本轮刷新的历史浏览器报告与旧截图打进当前 CI 工件；审阅层已将其列入 `excluded_evidence`，不得作为本轮或本补丁的执行证明。本轮有效证据是 Linux runner 的 `verified-77c10df-browser-production.log`（9 passed）、`browser-controlled-faults.log`（11 passed）与 `native-integration.log`（299 OK）。

仓库内历史文件本身、以及当前证据上传路径 `apps/commerce/work/ci-public/`、`apps/commerce/docs/evidence/*.json`、`apps/commerce/docs/evidence/browser-*.png` 全部保留；未删除测试、断言、历史证据，未改运行流程、依赖、权限、付费控制，未生成额外重复报告，未触碰交付清单覆盖缺口（BR-07）或浏览器 8/10→10/10 增量补齐。offline job 的 `work/offline*` 上传未改。

核对仅标准库文本读写与 `git diff --check` 静态检查；未运行或导入项目模块、单测、原生集成、CI、浏览器、服务/端口/WSL/Docker/GPU/模型，未联网、未付费、未提交/推送。**此补丁待远程隔离 CI 验证**：`77c10df` 先前四检查 CI 全绿是旧提交的结论，不能冒充本补丁通过；本补丁自身尚无 CI 结果，不标 BIZ_CLOSED / EXECUTION_CLOSED / PROJECT_ACCEPTED 或项目完成。产物见 `outputs/映序Studio任务拆分/W02恢复修复/artifact-hygiene/`。

## 2026-12-01：WB-W02-ARTIFACT-HYGIENE-R2 当前截图证据通道补齐

Codex 复核 R1 后指出：删除 `docs/execution/evidence/browser/*.png` 上传条目虽排除了历史截图，但 `apps/commerce/apps/web/e2e/studio.spec.ts` 运行时也把三份**当轮新截图**写到该目录，仅删两行会连带丢失当前视觉证据；「该目录图片均旧」的范围判断过宽，`browser-current.json` 已证明陈旧，不能把同目录所有图片都假定陈旧。本轮在 R1 三份未提交修改之上做最小补齐，不回滚、不重建、不提交推送。

保持 R1 的 `studio.yml` 两行移除与历史文件不变；仅把 `studio.spec.ts` 的 `evidence` 目录从仓库 `docs/execution/evidence/browser` 改为 `apps/commerce/docs/evidence`，三份 screenshot basename 改为 `browser-studio-plan-desktop.png`、`browser-studio-partial-delivery.png`、`browser-studio-mobile.png`，匹配现有上传通道 `apps/commerce/docs/evidence/browser-*.png`。旧 `browser-current.json` 不再进入当前工件；三份新截图改走当前证据通道。测试生成的 `synthetic-studio-partial.zip` 同目录但不匹配 PNG/JSON 上传 glob，未额外上传 ZIP 或凭据。其余 fixture、`commerce`/`python` 路径常量、choose 辅助、全部断言、超时与步骤原样保留；三个新文件名经 `git ls-files` 核对无仓库已跟踪旧副本，checkout 不会带入陈旧同名文件。不修交付清单覆盖缺口或浏览器 8/10→10/10，不变功能需求。

核对仅标准库文本/静态 AST 与 git 只读、`git diff --check`；未运行或导入项目、单测、CI、浏览器、服务，未联网付费、未提交推送。**R2 补丁待 Codex 静态语法核对与远程隔离 CI 验证**：`77c10df` 旧提交四检查全绿不替代本补丁结论，本补丁自身尚无 CI 结果，不标 BIZ_CLOSED / EXECUTION_CLOSED / PROJECT_ACCEPTED 或项目完成。R1 三份产物原样保存在 `artifact-hygiene/`，R2 产物见 `artifact-hygiene/revision-2/`。

## 2026-12-01：WB-W02-MANIFEST-COMPLETE-01 交付清单合同与浏览器 8/10→10/10 补齐

在冻结 HEAD `5a8c357` 的 `w02/config-backup-monorepo-fix` 工作树，按正式工作包对白名单 7 文件补齐 `docs/CODEX_EXECUTION_PLAN.md:103`（BR-07）13 类交付清单合同与浏览器 `8/10→10/10` 覆盖，不缩减目标、不改功能需求、不减既有断言。优先采信 `W02恢复修复/scope-audit/CODEX-AUDIT-REVIEW.json`：不从缺失断言反推缺失实现；真实第二 SKU 为 NOT_APPLICABLE，跨 SKU 技术隔离测试保留；旧看板未更新属证据对账问题，不是当前功能失败。

实现侧：`studio_outputs.py::prepare_delivery()` 每条交付记录新增 `plan_revision`/`plan_sha256`，取自 `app.studio_plans` 中与 `output.plan_id` 绑定的真实 `revision`/`sha256`，不另造无绑定版本号；输出版本继续用不可变 `output_id`/`asset_version_id`，审核记录用 `review_id`，真实源文件保持 `source_files=[]` 不伪造。`studio_files.py` 新增 `readable_manifest(manifest)`，把项目/SKU、市场语言用途、计划版本、图号、文件名/哈希/规格、输出版本/审核记录、实际源文件、待补图号及原因、生成时间与交付范围投影为用户可读清单，只输出业务白名单字段，不暴露 object_key/bucket/storage_version_id/request_hash/idempotency_key 或凭据；`archive()` 继续同时写 `manifest.json` 与 `交付清单.txt`。

断言侧：`tests/integration/test_studio.py` 新增 `RECORD_KEYS`（17 键严格集合）、`expected_record()` 与 `assert_delivery_contract()`，期望值全部来自 live 的 plan/import/review/project-view 响应而非 manifest 自证，逐文件绑定 sha256、宽高/mime/字节、output_id/asset_version_id、review_id、plan_revision/plan_sha256、basis 绑定与 eligible；验证 ZIP 成员集合严格等于已审文件名集合加两份清单、无额外未审文件、ZIP sha256、人读与 JSON 一致、敏感字段不出现、`source_files=[]` 不伪造、待补原因存在。新增测试覆盖同一项目 `8/10 partial` 与 `10/10 complete` 两包，补包装参考与 `dimensions`/`package_list` 事实后断言 `impacted_slots==[]`、前 8 张 `plan_stale` 为假且仍 `eligible`，并断言前 8 张记录与 ZIP 字节完全不变、当前 output id 不变、历史交付仍为 partial。`tests/unit/test_studio_files.py` 追加 `ReadableManifest` 纯函数用例，独立构造 manifest 校验 13 类字段、待补原因、草稿审核、源文件内容、敏感字段排除与 `archive()` 两份清单成员集合；既有 `CandidateFiles` 四项断言原样保留。

浏览器侧：`apps/commerce/apps/web/e2e/studio.spec.ts` 在原 `8/10` 下载/哈希/尺寸/人工审核/案例保存/reload/移动端断言之后，于同一合成项目通过 UI 归档 `packaging` 参考并补 `dimensions`、`package_list` 事实（POST `/facts` 断言 201 且 `impacted_slots` 为空），断言策划图9/10 启用且无「依据已变 需复核」，完成两张计划/导入/6 项审核，创建正式 `10/10`、断言「完整范围」，下载 `synthetic-studio-complete.zip` 并用 Python 标准库校验前 8 张记录与字节不变、10 张 sha/尺寸/mime/大小/审核/计划版本绑定、无待补、ZIP 文件集合严格相等、人读与 JSON 关键字段一致、无敏感字段，新增一张当轮截图走既有 `browser-*.png` 证据通道。原图 9/10 禁用断言、`8/10` 全部流程、`test.setTimeout(240000)`、`page.setDefaultTimeout(12000)`、choose 辅助、截图 basename 与无控制台错误断言均未改、未 skip、未放宽时间阈值；顶层 test 名称沿用原有 `8/10` 描述以保持既有断言与差异最小。

核对仅标准库文本/AST 静态解析与 git 只读、`git diff --check`；未导入或运行项目模块/包入口、单测/契约/原生集成、Playwright/浏览器、服务/端口/PG/MQ/S3、WSL/Docker/GPU/模型，未联网付费，未提交/推送/合并。**本补丁自身尚无 CI 结果**：`5a8c357` 远程 CI 已开始但结果待定，且属于旧提交，不能冒充本任务新修改通过；新增与既有测试、真实浏览器、恢复演练、真实 V3 商品质量与逐图签认均 NOT_RUN，不标 BIZ_CLOSED / EXECUTION_CLOSED / PROJECT_ACCEPTED 或项目完成。产物见 `outputs/映序Studio任务拆分/W02交付清单补齐/`，原子写 `协作状态/WORKBUDDY-DONE.json` 与 `DONE-WB-W02-MANIFEST-COMPLETE-01.json` 后停止等待 Codex 验收；不改总看板与 `CODEX-STATE.json`。停止线为本周剩余 20%。

## 2026-12-02：WB-W02-MANIFEST-COMPLETE-R2 初审后定点修订

Codex 已核验 R1 四产物与七源码指纹一致并完成静态初审（`CODEX-FIRST-PASS-REVIEW.json`：verdict `R2_REQUIRED_BEFORE_SUBMISSION`；`all_four_artifact_and_seven_source_hashes_match=true`；`git_diff_check`/`node_parse_only`/`python_ast_parse_all_four`/`ruff0175_lint` 均 PASS；`ruff0175_format` 仅两份测试文件待规范化，由 Codex 在本修订完成后用锁定 Ruff 且验证 AST 等价处理，本轮不安装或运行 Ruff）。本轮按 `NEXT-W02-MANIFEST-COMPLETE-R2.txt`：R1 四产物与 `DONE-WB-W02-MANIFEST-COMPLETE-01.json` 归档原字节保留不改；七源码指纹与 DONE-01 逐一比对一致；仅 4 文件白名单（`apps/web/e2e/studio.spec.ts`、`tests/unit/test_studio_files.py`、两份 STATUS）定点修订，其余三份 R1 源码（`studio_outputs.py`、`studio_files.py`、集成 `test_studio.py`）原字节保留，不回滚、不重建、不扩大范围。

三处定点修订：R2-01 修复已证实的 Select 交互不稳定——`5a8c357` 的 PR `native142722166129` 在选 `amazon` 时 option 鼠标点击被 `ant-form-item-label` 拦截而超时、`native142722131290` 同源码树通过（证据 `verified-5a8c357-browser-production.log` 与 `CODEX-SELECT-INTERACTION-DIAGNOSIS.txt`），不重跑掩盖；`choose` 辅助仅把选项鼠标点击换成有界键盘选择：按 combo 名称精确定位并打开、以 `aria-controls` 关联列表唯一匹配目标 option、断言目标存在（`toHaveCount(1)`）/未 disabled（`aria-disabled`）/有 `id`，比较 combo 的 `aria-activedescendant` 与目标 id，若不同最多按当前选项数量次 `ArrowDown` 且每步用 `expect.poll` 等待 active-id 确实变化（防异步读旧值），严格断言相等后 `Enter` 提交，保留原 conditionalEscape、blur、`aria-expanded=false` 断言。依据 `pnpm-lock.yaml` 锁定 `@rc-component/select@1.12.0`（`OptionList.js:166-225` 支持方向键/Enter/Tab/Escape，不含 Home/End）与 `@playwright/test@1.65.0`（`expect.poll`），产品 Select 已 `virtual=false` 无需改 UI；无 force click、固定 sleep、放宽 timeout、直接 API 替代 UI、盲选第一项、跳过平台、无界循环。R2-02 `test_no_sensitive_storage_or_credential_fields_are_emitted` 深复制 fixture 并向顶层与每条 files 记录注入 8 类虚构 private 字段（object_key/bucket/storage_version_id/request_hash/idempotency_key/password/secret/token）及各自唯一非秘密哨兵，断言所有键名与哨兵值均未进入人读清单、原有业务字段仍正常显示；保留原断言、不用真实凭据、不改业务实现做无依据过滤，使测试真正能检出意外序列化私有字段。R2-03 `test_human_copy_carries_every_contract_field` 补精确绑定断言「项目版本：4」「图号 01（slot_id=slot-0001）」「交付编号：delivery-0001」，不再只依赖宽泛 4/01 子串，保留已有断言。

清单 13 类字段、集成层 `8/10→10/10` 与全部既有浏览器断言、图片路径、`test.setTimeout(240000)`、`page.setDefaultTimeout(12000)`、原 `8/10` 下载/哈希/尺寸/人工审核流程均保留，未删测试、未 skip、未放宽时间阈值。核对仅标准库文本/AST 静态解析与 git 只读、`git diff --check`；未导入或运行项目模块/包入口、单测/契约/原生集成、Playwright/浏览器、服务/端口/PG/MQ/S3、WSL/Docker/GPU/模型，未联网付费，未提交/推送/合并，未安装或运行 Ruff。**本补丁自身尚无 CI 结果**：远程隔离 CI 待 Codex 审查后走既有 draftPR，静态 diffcheck 不冒充 CI 通过；新增与既有测试、真实浏览器、真实 V3 商品质量与逐图签认均 NOT_RUN，不标 BIZ_CLOSED / EXECUTION_CLOSED / PROJECT_ACCEPTED 或项目完成。产物见 `outputs/映序Studio任务拆分/W02交付清单补齐/revision-2/`（`changes.diff` HEAD 全量、`r1-to-r2.diff` 精确增量、`verification.json`、`RESULT.txt`），原子写 `协作状态/WORKBUDDY-DONE.json` 与 `DONE-WB-W02-MANIFEST-COMPLETE-R2.json` 后停止等待 Codex 验收；不改总看板与 `CODEX-STATE.json`。停止线为本周剩余 20%。

### Codex 第二轮提交前复核

已核验 WB-W02-MANIFEST-COMPLETE-R2 四份产物及七份源码指纹；有界键盘选择、私有字段哨兵及精确版本/图号断言均已落实。Codex 使用锁定 Ruff 0.17.5 仅规范化两份测试文件，四份 Python 文件前后 AST 指纹完全相同；lint、格式、Node 仅语法解析及两段内嵌 Python AST 检查通过。WorkBuddy 原始产物和回执保持原样。此为源码与静态验收，未导入或执行本地项目、测试、服务或模型；新补丁仍须当前提交的远程隔离 CI 验证，不以旧提交结果替代，不签 BIZ_CLOSED 或真实 V3 商品质量。

## 2026-12-02：WB-W02-M3-EVIDENCE-01 给既有 M3 断言补真实观察留档

按正式工作包在冻结 HEAD `d24e82dd3f23841e3850319e903894fd2e9b571d` 的同一工作树，仅对白名单 6 文件实施：`apps/commerce/tests/integration/test_studio.py`、新增纯标准库 `apps/commerce/tests/integration/studio_evidence.py`、`apps/commerce/apps/web/e2e/studio.spec.ts`、`apps/commerce/scripts/ci_native.py`、两份 STATUS。不改生产 API/数据库 schema/产品 UI/依赖/workflow/根总看板，不提交推送。**本包只给已通过的 M3 行为断言添加「真实运行证据」的采集与汇总机制，不新增任何业务功能，不填假 PASS，不复制历史工件，不扩大 ZIP 上传。**

机制：`ci_native.py` 仅在隔离 CI 运行时显式给既有测试进程传公开元数据——`STUDIO_M3_EVIDENCE=1` 启用开关、`work/ci-public/m3-evidence/` 公共目录、独立 `run_id`（区分新旧运行）、运行时 `GITHUB_SHA` 或实际 `git rev-parse HEAD`（不硬编码 d24）、UTC 起始时间与 fixture 清单真实 SHA256；该目录已被 native artifact 递归上传，故未改 workflow。`studio_evidence.py` 只用标准库，既可由原生测试导入，又在远程 CI 末尾以 CLI `summarize` 汇总；默认本地测试不产生任何报告。每份证据含计划规定 11 公共字段，`observed` 只取自该次实际响应、候选/交付文件字节、断言对照或退出码，在原有断言之后落盘；`result` 由真实 (actual, expected) 断言对照与「观察/断言/元数据/工件引用是否存在」派生，不由 `expected` 反推，也不手填 PASS；汇总严格拒绝缺失、失败、错误提交、错误运行或伪造 PASS 的记录，不因总套件绿补造结论。

覆盖 T03-01..05：导入/待审核/资格、真实 `offline_fixture` 路线与路线拒绝、候选文件真实哈希、未审核与返工/关键错误的 API 层拒绝、换图审核失效与计划/输出/审核绑定、8/10 与 10/10 交付清单及前 8 版本与字节不变对比、包名集合/规格/绑定/包与逐文件 SHA256/JSON 与人读一致的校验数据、打包期事实修订 409 与 failed 以及新增受控存储写入失败 503 且不留 ready/completed。浏览器侧沿原全流程在断言之后保存阶段响应、reload 服务端恢复、8/10→10/10、390px 无横向溢出；`browser-screenshots/index.json` 只指向并哈希本轮现有 `browser-studio-*.png`（不重复造图、不引用历史根 docs 截图）；`m3-delivery-sample/` 仅把本轮浏览器验证过的两个 ZIP 按原字节复制并核对哈希。既有键盘 `choose` 辅助、全部 8/10 与 10/10、隐私哨兵、原有断言、超时与恢复测试全部保留，未 skip、未 force、未固定 sleep、未放宽超时；未触碰真实 V3 原素材，未把合成质量标签当真实商品签收，公共报告只含白名单公开字段，不含原始 HTTP 头、token、email/password、DSN、object_key/bucket/签名 URL。

当前运行的 `m3-business-gate.json` 只写在这个新的公共目录，仓库历史同名文件不改；`m3_behavior` 仅在全部真实观察满足后方可 PASS，但 `BIZ_CLOSED` 保持 `PENDING_ROOT_ACCEPTANCE`：M0-M2 缺失证据、A05 覆盖、真实执行 M4 与真实画质 M5 仍待后续对账，本包不得签 BIZ_CLOSED / EXECUTION_CLOSED / PROJECT_ACCEPTED。

核对仅标准库文本/JSON/AST 静态解析与 git 只读 `diff --check`；未导入或运行项目模块/包入口、任何单测/契约/原生集成、Playwright/浏览器、服务/端口/PG/MQ/S3、WSL/Docker/GPU/模型，未联网付费、未读凭据、未提交推送。**所有新证据当前均 NOT_RUN**：本包只是采集与汇总源码，真实观察须由 Codex 审阅后在 GitHub 隔离 CI 实际执行产生；`d24e82d` 四项 CI 全绿是旧提交结论，不能冒充本补丁通过。产物见 `outputs/映序Studio任务拆分/W02-M3运行证据/`，原子写 `协作状态/WORKBUDDY-DONE.json` 与 `DONE-WB-W02-M3-EVIDENCE-01.json` 后停止等待 Codex 验收；不改总看板与 `CODEX-STATE.json`。停止线为本周剩余 20%。

## 2026-12-02：WB-CORE-A-01 集中实现 M4 执行核心 A（源码交付，未运行）

按 `协作状态/NEXT-WB-CORE-A-01.txt` 在 HEAD `d24e82dd3f23841e3850319e903894fd2e9b571d` 的同一工作树继续：M3 六文件未提交改动全部保留、不回滚/不覆盖；Codex 并行新增的前端 `StudioExecutionPanel.tsx`/`execution.css` 等不修改。本轮只做源码与「只编写、不运行」的回归用例，不生成四件套/大补丁/指纹清单/DONE 标记，最终只交一份简短 `outputs/映序Studio任务拆分/执行核心A/HANDOFF.txt`。

目标与诊断：新增纯标准库 `src/visual_platform/providers/comfyui_target.py`，只接受 `STUDIO_COMFY_URL` 显式 loopback 目标与 operator-bound profile；`version_policy` 为 `unverified/exact/declared_set/minimum`，诊断状态区分不可达/认证失败/响应不兼容/版本未验证/版本不接受/缺节点/缺模型/就绪，并把 `connection_test_ready` 与 `inference_ready` 分离。旧 checkpoint 硬编码 `server_version == "0.43.0"` 与静态安装 `0.46.2` 冒充宿主身份均不沿用。`providers/comfyui.py` 新增 `ComfyAuthenticationRequired(ComfyUnavailable)` 以区分 401/403，不破坏既有 `except ComfyUnavailable` 与 contract 调用序列。

编译与快照：`integrations/comfyui-architect/workflow_architect/studio_compile.py` 复用 `CapabilityRegistry`/`WorkflowValidator` 提供两条分离路径——连接测试仅 `LoadImage→SaveImage` 且明确 `connection_only=True`/`real_model_execution=False`；图像推理编译含 `CheckpointLoaderSimple`/`CLIPTextEncode`/`VAEEncode`/`KSampler`/`VAEDecode`/`SaveImage` 的真实 img2img 工作流，节点/模型/工作流/profile/事实/规格/原图字节哈希不可变绑定，缺模板/节点/模型即拒绝，不下载、不推理。

意图与执行：新增 `0075_studio_execution.sql/.py`（实际 head 为 `0074`）建 `app.studio_execution_intents`/`app.studio_execution_receipts`，启用 RLS 与角色分离；`ops.studio_frozen_basis()` 由数据库自身表构造冻结依据，worker 只能提交编译 snapshot。`ops.advance_studio_intent(...,'start_submission')` 在设置提交标记前锁 `app.studio_projects` 并调 `ops.studio_basis_drift()` 原子重核 plan/fact/spec/source/target/profile，漂移即 definitive 关闭并 RETURN（不抛异常回滚）——修复旧候选 CP-04 竞态；worker 在 freeze 与 start_submission 后均复读状态，只有 `submitting` 且 `submission_started_at` 存在才允许唯一一次 POST。响应丢失进入 `uncertain`，只按已知 `prompt_id` 查 history/queue，不自动重发；文档与 docstring 明确这不是端到端 exactly-once，只是 durable single-submission + reconciliation。租约/fencing 使旧执行者不能覆盖，`complete_studio_intent` 同样校验 fence 与 basis。

回收与接线：只认领可证明属于本意图的输出（history identity、workflow sha、intent id、声明输出节点、单一输出、路径/type/PNG/hash/size/mime 全检），多输出或错误 slot 明确拒绝，不静默取第一张；submission/history/environment/output 原始回执私有保存到 S3 与回执表，候选写入不可变资产后进入 pending 审核，不自动质量通过。`api/main.py` 注册 `studio_connections` 与 Codex 并行的只读 `studio_execution_history` 路由；`ExecutionCreate` 增加 `expected_profile_sha256` 以匹配前端 `executionApi.ts`，并在 API 校验 profile id 与 sha 双重绑定。`scripts/run_local.py`、`scripts/studio.py` 接入 `studio-comfy` 入口；`services/backup.py` 将私有回执纳入备份/恢复清单并用 `to_regclass()` 守卫旧库。

M3 收尾：`test_studio.py` 导入排序定点修正；`studio_evidence.py::_checks_from()` 不再静默丢弃畸形断言，`finalize_record()`/`_derive_result()`/`_validate_entry()` 全部 fail-closed，保留合法 `None == None`；A14 原生用例在换图子场景之外补入「关联事实修订使冻结计划 stale、合格资格失效、正式交付仍 409、冻结 plan/output_spec/review basis 不变、未产生新替换输出」的完整分支并写入同一 A14 证据断言，避免只靠换图签过。新增只编写的回归：`tests/integration/test_studio_evidence_negative.py`（畸形断言/手写 PASS/伪造 None==None/错 run 与 commit/汇总门禁/私有字段投影）、`tests/unit/test_comfy_target_policy.py`（策略一致性、无特权版本、诊断状态、指纹稳定性、模型可验证性）、`tests/unit/test_studio_comfy_protocol.py`（提交标记先于 POST、basis 漂移、响应丢失、回执失败、旧 fence、单一领取、目标/配置漂移、历史身份与多输出拒领）及 `integrations/comfyui-architect/tests/test_studio_compile.py`。

核对仅标准库文本/JSON/AST 静态解析（19 个改动 Python 文件全部通过语法解析、未使用导入启发式无命中）与 git 只读 `diff --check`；未导入或运行项目入口/模块/测试/新 helper/CLI，未启动或探测端口/服务/WSL/Docker/GPU/模型/浏览器，未联网、未读凭据、未付费、未部署、未运行迁移数据库、未提交推送。**全部新增测试 NOT_RUN，本包自身无 CI 结果**：Ruff/Node/mypy/格式与 GitHub 隔离 CI、原生 DB 层单一领取/fence/RLS/迁移应用/备份恢复演练均由 Codex 审阅后统一验证；`d24e82d` 旧 CI 绿不替代本补丁结论。不宣称 M3 关口通过，真实 ComfyUI 执行、真实 V3 商品质量与逐图签认仍 NOT_RUN，不签 BIZ_CLOSED / EXECUTION_CLOSED / PROJECT_ACCEPTED 或项目完成；不改总看板与 `CODEX-STATE.json`。

2026-12-02 Codex 集中集成补充（未运行新业务测试）：
- 新增带租户鉴权、项目锁及 expected_revision 的 PUT /api/v1/studio/projects/{id}/output-spec；复用 OutputSpec 校验，实际变更才递增版本。
- 项目输出规格与冻结计划不一致时，旧计划 stale，已有审核结果不可用于正式交付；不改写冻结计划和历史审核。
- 事实变更回归先批准当前替换结果并断言 eligible，再验证变更后失效；修复 plan_sha256 字段读取。
- 新增规格变更回归，覆盖冻结快照保留、审核失效、正式交付拒绝、过期 revision 和无效规格。
- 当前所有改动 Python 文件 Ruff check 与 git diff --check 通过。未执行本地项目导入/业务测试/服务；隔离 CI、0075 原生数据库协议及真实 V3 质量仍待验证。

2026-12-02 Codex 独立接手执行核心（WorkBuddy 积分用尽）：
- 当前工作由 Codex 直接实施；额度停止按协作状态最新两阶段规则，先50%，恢复后20%。
- 修复0075执行冻结函数跨事务缺少租户上下文、Worker状态读取权限不足；新增受栅栏约束的状态读取函数，未给Worker直接表读写权。
- 冻结与提交按SKU/项目/意图锁顺序检查，校验输入哈希和冻结计划规格；变化后拒绝提交。
- 过期候选按冻结规格保存历史尺寸，不继承项目新规格，也不提升为当前输出。
- 新增原生PG角色/跨事务/租约栅栏/未知提交/事实与规格漂移/历史候选/取消回归代码，均为合成协议输入，不代表真实Comfy或商品图通过。
- A14证据生成包含真实规格修改子场景；前端增加交付规格编辑入口；执行意图公开响应隐藏私有回执路径。
- 本地仅使用可信Ruff进行批量格式与lint；新运行回归、前端类型与构建等待隔离CI。真实模型、V3英语十图商业质量、最终安装恢复仍未验收。

2026-12-02 集中CI首轮714abbb与后续修复：
- 已核验PR原生artifact 15611589936，SHA256 ef9c5376007bd26573d413e541cc7b446efd47cb2921a0e97bb13191de1d6a98：323个原生集成用例仅1项FAIL，为新证据投影器顶层secret未剔除；新执行数据库协议、执行历史及A14相关用例在该次通过。整体原生套件仍FAIL，浏览器及恢复未到达。
- 已核验离线artifact 15611004190，SHA256 980cb12e9fad995c6afb7be653d2928f3c1580a08b6b1f96a8d1651623648f9e：275个单元用例仅模型枚举排序预期1项FAIL；contracts、前端单元、前端构建、architect通过，静态类型阶段因前置失败尚未运行。
- 修正模型排序预期及public_fields顶层私有键过滤。CI静态检查在依赖安装成功后即使业务测试失败也运行，集中暴露问题，不降低断言或跳过检查。
- 追加Flux2 Klein分体模型参考图编译：UNET/CLIP/VAE按角色独立核验，复用官方固定版本单参考图结构，生成受约束API图并交由registry/validator验证。样例profile保持unverified，默认不可执行；保留上游MIT许可证及来源哈希。新增能力/模型角色/不合法参数/冻结绑定/缺节点等回归源码，待下一轮CI。
- 编译不是实际执行；本地模型字节与VAE许可、8GB显存可运行性、V3商品还原和十图视觉质量仍需各自实证。

2026-12-02 第二轮e718f28后续集中修复（待新CI）：
- 单元与前端构建已通过；架构编译回归发现旧合成夹具的输入字节哈希与冻结参考哈希不一致。保留新增严格绑定保护，修正正向夹具使用同一份source字节，负例断言不删除。
- Linux静态类型检查失败，但旧artifact配置未包含该日志。补充有界公开静态诊断、两平台集中执行及明确日志上传路径；诊断文件不含运行凭据。
- 为诊断能力映射和缺失节点/模型列表补充明确类型；修复来源元数据行尾格式。尚未认定类型检查通过。

2026-12-02 恢复与重试代码补齐（本批待CI）：
- 19fb14a离线批次已确认单元、contracts、前端单元/构建及架构测试通过；两平台类型诊断定位为三处局部类型问题，本批修正，不使用忽略规则。
- 增加previous_intent_id的同租户/项目/图号外键；新尝试必须关联当前最近尝试，重放仍返回原意图；数据库唯一索引限制每图号一个活动意图。
- 增加不可变人工处理记录、幂等写入、租户隔离与前端入口。记录不改变unknown、费用或执行状态，不赋予重发资格。
- scoped队列删除HTTP200仅代表请求已发送，不能证明pending到running竞态下取消成功；保持待核实及费用未知，原有“不碰全局队列/interrupt”断言保留并补强。
- 集成分支codex/project-closure后续仅跑现有草稿PR完整验证，其他分支push覆盖保留；避免每次同树push与PR重复两套相同检查。已有运行不强行中断。

2026-12-02 21053f9隔离离线全通过；新增回归等待下一稳定批次CI：
- 原生8连接同步竞争同一意图，只允许一个有效租约领取者。
- 生产浏览器增加明确标注“模拟业务API”的执行UI回归：模拟接受后回复丢失，刷新/重载只查询、不重发；处理意见不解除unknown。该测试不冒充真实后端或模型执行。
- 独立备份恢复演练新增实际私有回执字节和人工记录夹具，比较恢复后对象版本指向、SHA256和长度，确认提交marker与unknown保留；夹具无宿主调用和真实模型输出。
- 已观察e718f28实际移动端截图，交付待补项中的内部事实代码改为可读中文；交付机读清单保持原合同字段。

2026-12-02 后续实际失败修正与模型候选：
- 21053f9原生327用例仅1项ERROR：immutable_record已正确拒绝改写，测试却把SQLSTATE 55000预期为默认P0001。本批只修正异常类别，保留真实拒绝改写断言。
- 为后续实际运行选用Comfy-Org/Flux-2-Klein-4B的Apache-2.0 VAE候选，固定revision 5b3abca5c0dc1ecd4eaf3340868d09063fc1c965，LFS SHA256 868fe7b343cc8f3a19dbcfcafbc3d5f888802be3f89bd81b65b3621a066ce8f3，另用独立文件名，不混同旧Dev仓库VAE。profile仍unverified；下载完整性、宿主加载兼容性和实际V3质量分别验证。

2026-12-02 e2b481a原生回归与本批修正：
- 集成与生产浏览器（含明确模拟API的执行UI回归）实际通过；恢复演练prepare失败，定位为新夹具误用ops_admin直接插入新意图表，未将错误当作恢复通过。
- 夹具改用已鉴权API创建连接测试意图、独立app_worker登录调用既有fenced函数构造明确标注synthetic的未知边界与回执；恢复校验使用app_api租户上下文读取。未扩大ops_admin/worker表权限，无宿主调用。
- 输出规格新增独立递增版本；冻结计划与DB basis绑定规格版本，规格改回原值仍使旧审核和提交资格失效；A14及原生提交前漂移回归覆盖该反例。
- 配置读取失败时仍可刷新执行历史，禁止开始制作；不阻断按已知状态记录/取消的业务操作。模拟浏览器回归加入配置503后状态继续更新的断言。
- 本批静态检查通过，以上修复及新版规格保护待集中CI；真实V3推理及商业质量仍未验收。

2026-12-02 受控上传路径的编译兼容修正（待CI）：
- 静态核对已登记ComfyUI源码：LoadImage图片选择器只列输入根目录文件；实际VALIDATE_INPUTS允许存在的受控子目录文件。原编译器把下拉枚举误当作全部可上传路径，可能拒绝已精确读回校验的本次输入。
- 仅对声明image_upload=true的LoadImage，为本次已绑定内容哈希和意图命名空间的路径建立独立验证视图，保留真实object_info原文/摘要，不修改通用validator或放宽模型及其他枚举限制。
- 回归覆盖：支持合法子目录、原始节点清单不被改写、无上传声明时仍拒绝枚举外路径、不可借用其他意图目录。纯编译验证不表示已真实推理。

2026-12-02 M5案例回流实现补齐（尚未验收M5）：
- 新增0076：新项目追溯source_case_id，营销反馈单独追加、带来源/统计期间/记录时间，租户隔离并禁止改写。
- 案例检索与详情、案例结构复用、手工营销反馈API及“案例与反馈”界面已实现。复用只生成新项目与新图号，不复制原SKU事实、原图、计划、成品或审核；目标SKU已有资料仍需重新策划和审核。
- 保存案例时冻结正式交付对应结构与来源范围；旧案例从原始交付清单和不可变计划恢复结构。人工指标未知保持null，不生成CTR、胜出或营销效果结论。
- 新增原生回归覆盖跨产品/SKU复用边界、重放幂等冲突、反馈来源与时间、非法/空指标拒绝、反馈不可变及跨用户不可访问。
- 新增commerce解释器真实调用architect纯编译器的跨包契约回归，含Unicode摘要一致性；不注入fake compiler，不启动宿主或模型。
- 上轮模拟浏览器失败定位为按钮loading图标改变可访问名称导致定位失效；改用同图号的稳定操作定位，并保留回复丢失后的真实禁用和不重发断言，不延长超时或跳过场景。
- 本批仅静态检查完成，新增接口、迁移、前端和回归待集中CI；M4真实目标、真实V3十图质量及全项目关口仍未完成。

## 2026-12-02：案例经验、审核历史及浏览器闭环补齐

c9e872a 的 PR offline/native 两项检查均通过。此批新增保存案例对话框，允许填写真实经验与返工原因；保存接口支持租户绑定的幂等键及正文冲突拒绝。案例冻结交付时间之前最近200条实际审核记录；列表省略该明细，详情按需读取。旧案例可由正式清单与不可变计划重建可复用结构，仍不继承素材、事实、产物或审核资格。

在现有真实服务/浏览器业务用例末尾增加保存、检索、人工反馈、结构复用流程；新增原生断言覆盖保存重放、实际审核记录与旧案例读取。反馈数据明确为合成手填，未知订单保持未知。原业务截图和验收断言保留。本地 Ruff、Node 仅语法解析与 diff 检查通过；新增远端回归待本提交 CI，不代表真实 V3 成图或最终验收通过。

## 2026-12-02：用户范围澄清同步

按用户已确认的单SKU V3与Amazon美国站英语目标，修订任务清单T00-03、T05-01及A25；第二个真实SKU要求改为明确合成B差异与隔离测试，真实V3十图及质量要求保留。新增scope-decisions.md记录决策与权限、证据边界。仅修订验收合同，未据此通过任何关口。

## 2026-12-02：实际CI失败修订与M2观察留档

a1c2db6离线检查通过、原生集成返回0，生产浏览器9/10通过。失败是原有部分交付用例仍假定保存案例无弹窗，等待旧成功文案；已改为填写新弹窗并确认，保留实际保存与刷新断言。诊断工件15627316937的SHA256为dfe0d6a2dbb4f42e39690a865c365bee1342dd41308e53703e32031e99bb74ce。该次运行未到恢复阶段，不能据此声明恢复通过。

现有原生Studio用例追加M2专项观察留档：待补原因、显式市场语言用途、未知面/跨SKU拒绝、局部事实修订、冻结快照、实际app_api角色跨用户读取隐藏。复用既有证据元数据、断言比较与公开字段过滤，输出到原生工件m2-evidence目录；只记录各项已执行断言，不签整个M2关口。追加旧修订写入409及保存事实未覆盖断言，留档optimistic-update。没有增加重复服务启动或第二轮测试流程。本地仅Ruff/Node解析/diff核对，新变更远端验证待运行。
## 2026-12-03：M1校验实际观察留档

在既有ValidatorBoundaries用例中记录实际端口/断链错误码、合法端口、环路拒绝与共享上游接受、参数类型/枚举/范围、合法边界、缺必填/未知字段、公开服务入口及合成节点合同快照。证据仅在显式隔离CI环境且具备提交和运行身份时生成，独占创建防止覆盖旧证据；每项比较来源于真实校验返回值，并由实际比较结果派生结论。固定节点快照哈希、运行身份和测试起始时间随报告保存。

工作流仅对原离线检查进程传入输出目录，复用同一轮检查与既有work/offline*上传范围，不增加第二轮服务或重复整套检查。报告明确为合成节点合同，不能替代A19宿主对照或模型/商品验收。补充必填拒绝与专属错误码断言；Ruff及diff静态核对通过，新增证据生成仍待下一批远端CI。41e7f8a的离线已通过，原生检查仍在运行，未改写旧报告为当前通过。

## 2026-12-03：冲突证据响应合同修订

41e7f8a离线通过，原生333项仅新加冲突报告断言报错：接口已返回预期409，错误体由统一中间件封装为error.code，测试错误读取detail。本批按现有HTTP错误合同改读error.code，保留revision_conflict与已保存事实不被覆盖的断言。原生工件15628511532，SHA256 f836535099564f6eef0e27ace384a784614f785b861e0f90316e252b72994931。该轮尚未执行浏览器/恢复，不据此宣告通过。


## 2026-12-03：证据路径与根入口绑定

8e1ba5d已在PR头部，但GitHub API与公开Actions页均没有对应检查套件或运行记录；没有活跃任务可等待，未重跑旧提交。新增校验证据的环境配置移至根检查入口，只有实际运行architect检查且CI提交/运行身份齐全时启用；日志引用和报告目录由本次report路径计算，避免固定offline路径错误。工作流恢复此前内容，证据仍随原有工件上传；这不是确认GitHub漏触发根因，下一提交是否创建检查仍须实际观察。本机诊断的重新授权与目标地址问题已提出，未获答复前不执行。

## 2026-12-03：授权后的真实目标只读诊断与M1工件保留

用户明确授权“允许从已打开界面读取地址并只读诊断”。从Comfy Desktop当前运行窗口读取http://127.0.0.1:8188，Desktop界面1.2.3；仅GET system_stats/object_info均200，实际后端0.46.0、1526节点、CUDA显存8585216000字节。Flux2候选所需节点均存在，UNET/文本编码器精确名称已注册，独立Apache来源VAE候选名称未注册；旧flux2-vae.safetensors不据名称视为同一文件。原始系统响应留在本机私有交付目录，公开报告仅白名单字段。没有上传、POST、模型加载或生成；版本策略仍unverified，目标执行关口未通过。

8e1ba5d远端离线完整通过，下载工件15630516442并核对SHA256 94323978b127619f002d0bbd890ea7b68f2842a9c9236b660c0324d8fdf33be0。实际生成七份M1报告，各比较逐项复核；GitHub父提交证据确认runner合并b7c9cf4的源头是8e1ba5d，报告固定保留在evidence/m1-8e1ba5d，不能冒充229ceb8结果。native集成通过，真实套图案例浏览器用例通过；唯一失败为执行接口模拟用例的Escape未关闭处理弹窗，整轮9/10浏览器通过、后续恢复未执行。

执行处理记录弹窗新增明确中文关闭按钮，保存期间禁用；测试等待按钮可用再显式关闭，保留关闭断言、未知状态不重提和配置故障刷新断言；下拉只在确实展开时发Escape。Node语法与diff静态核对通过，修订实际浏览器验证待后续CI。
## 2026-12-03：首次授权V3真实准备失败及定点修复

用户授权隔离服务、项目代码运行及一次V3 768×768/4步本地实测。新专属PG/MQ/S3完成迁移和bootstrap，实际API健康200；主模型4070624520B与文本编码器8044982048B的当前文件SHA匹配固定官方记录，独立VAE336211292B已注册并读回。经真实API导入5.png（原图SHA88424a...、归档PNG SHA6b113d...），建立US/en TOP-only十槽验证项目，仅冻结第一槽计划；这不是商业十图交付，也未伪造尺寸/包装资料齐全。

唯一意图50f03629-460b-5aa9-8c24-34fef6d487fd在准备阶段failed。真实非owner只读数据库确认submission_started_at为空、snapshot为空，一次POST防重标记不存在，故主机生成POST=0、成品=0；未创建第二意图或重发。实际节点数据重建上传前完整哈希a866ec...一致，上传后fadc34...仅五个未参与工作流的目录/图像浏览节点因新增输入目录变化；原完整目录哈希比较导致误拒。用真实plan及节点数据进行纯编译通过，不据此称模型已运行。

修复仍保留并校验完整object_info摘要，上传前后完整快照均归档为environment回执；准备闸门改为精确服务版本及本profile绑定执行节点合同稳定。只有明确image_upload=true的已绑定图像加载器的文件选项枚举排除在合同摘要之外，输入路径/字节仍受精确上传读回和编译命名空间约束；参数、输出、上传标志、模型选择及其余字段变更仍拒绝。新增相关正反例，21项目标策略+16项模拟协议本地测试通过，0真实主机生成调用；真实目录重放证明执行合同摘要前后一致。首次失败原样保留，修复后未再实测。

353fec7远端offline/native两项完整通过（run46926220171），与此后定点修复区分。新修复仍需本提交CI；37项本地通过不能代替远端服务/浏览器/恢复，所有最终关口保持未签。
## 2026-12-03：追加授权后首次真实V3成图回收，质量返工

用户另行授权追加一次同规格实测，独立记录授权与意图，previous_intent_id绑定首个失败记录。第二意图62cb6bcd-60fd-56cc-b101-d19fa40afa5b仅发出一次生成POST；ComfyUI prompt 1add71f0-f319-5769-8b25-2b8d6fff75a1约29763ms执行成功，单一SaveImage节点19产生PNG。图像/参考latent按原官方单参考图尺寸支路执行，因此原始推理1024×1024，候选转换为冻结768×768；不能称原始推理768px，也不是1600px商业十图交付。

提交后回收曾因两个声明FLOAT的输入被宿主从1改为1.0而进入uncertain。冻结图d4353c...与历史图236e5d...逐项比对，只存在cfg和megapixels的整数到浮点类型变化。修复校验仅允许由不可变环境回执中实际FLOAT合同证明的无损转换，仍校验原始工作流摘要、实际prompt/意图元数据和完整节点图；布尔、INT插槽、数值变化、节点类与额外字段均不放行。读取环境回执时同时核对字节数、原始SHA及节点目录SHA。后续编译器对已知FLOAT输入直接生成浮点字面值，避免宿主规范化再改变摘要。18项协议/回执负例及14项纯编译测试通过。

恢复程序在传输层禁止所有主机非GET操作，仅对已有prompt读取历史/文件；实际回收后同意图succeeded，候选SHA61cadfdfe0341262029a92fe58061b724fe617fef2071480285e0467f1734013。实际原图对照发现新增方形外框/包装盒状边缘、字标形态字距变化，已写入critical=true/rework审核，eligible=false；正式交付实测HTTP409拒绝。技术链一次通过，商品内容不通过，最终关口未签。

独立VAE的注册、实际加载与这一次推理观察已更新来源元数据，不扩大许可保证或普适兼容承诺。真实图片仅保存在本机交付目录，不上传Git。一次实测结束后关闭本项目执行确认开关并重启所拥有API，实际连接接口验证execution_enabled=false；未停止用户ComfyUI、未清队列、未自动新增生成。新源码仍需对应提交远端CI，不能以353fec7全绿冒充本修复已全绿。

## 2026-12-03：推理尺寸绑定冻结规格

实测已如实记录原始1024与候选768。后续Flux2编译不再把缩放参考图尺寸直接连接到EmptyFlux2LatentImage与Flux2Scheduler，而从冻结output_spec计算采样宽高，两者一致；按Flux2的16px网格向上取整并在basis和执行快照披露sampling_dimensions与策略，候选仍精确执行最终规格。768×768保持768原生采样；1600×900明确记录1600×912采样、1600×900交付，不暗示两者相同。参考编码分支及独立源字节绑定保留。15项纯编译回归通过；未新增任何模型调用，真实新尺寸画质仍未验证，旧实测证据原样保留。


## 2026-12-03：353fec7原生专项证据固定归档

下载原生工件15629764785并核对SHA256 925e0ec24a46b0c5dd7bb48b595ee17e0095f96b51691ab7dcaf6dab223d557a，GitHub父提交证明runner a00ae8e...来自353fec7及固定main。七份M2报告的22个实际比较逐项复核，源报告原样保留；另保留真实服务/浏览器的合成案例复用观察和冷恢复结果。恢复验证包含0076 schema、106个对象引用、61表、私有执行回执122字节哈希、未知提交标记和处理意见。它证明合成恢复夹具，不证明当前本机V3真实产物已做备份恢复，也不签M5或整个项目。索引已明确历史提交与当前待验提交边界。

## 2026-12-03：真实 V3 独立备份恢复

从干净提交519fd637ba45d09a28d7e83e6afb9dacce75e019的专属隔离源创建实际备份，使用官方 EDB PostgreSQL17.12 客户端（ZIP官方SHA256与可执行签名核对，未安装服务器）。全新独立 PostgreSQL17/S3 恢复通过：61表、8对象引用、24份配置文件、0076迁移；源和目标集群标识不同，恢复前目标数据库和对象服务为空。旧登录保持NOLOGIN，会话撤销，配置快照未自动应用到运行实例。

随后直接比对源与恢复库的真实业务记录：两个意图、两条处理意见、5份回执、一个候选和一条审核完全一致（对象版本号按恢复规则重新绑定）。重新读取目标对象，候选SHA256与768×768尺寸、5份回执字节数/哈希全部一致；首次提交标记为空、关联重试成功及critical rework均保留。操作意见原文哈希一致。报告见execution/evidence/v3-real-restore-20261203.json；原始备份、凭据和图片仅保留本地忽略目录。

本轮生成POST为0；未启动恢复后API或模型。核对使用恢复管理员，不能据此声明恢复普通用户RLS或商品质量通过。全项目关口仍未签收，当前提交的新代码CI仍待观察。周额度最近剩余68%，第一停止线为50%。

## 2026-12-03：Windows 整批离线回归修复

本批285项单元全部通过、0跳过；Ruff和diff检查通过。保留此前失败：首次15项配置备份夹具因Git空配置环境值在Windows原生继承中丢失而初始化失败；显式复制当前完整环境后剩余符号链接夹具调用同样修复。临时仓库设置core.autocrlf=false，避免本机全局换行设置改变测试字节。没有删除Git策略配置或改全局设置，没有降低配置归档的dirty/路径/哈希校验。记录见execution/evidence/windows-unit-batch-20261203.json；不是当前提交原生CI或真实商品质量验收。


## 2026-12-03：冻结画面目标进入模型指令

发现旧两种提示来源只消费外观/文案，虽冻结goal却没有传给模型。新增显式goal_then_appearance模式：消费已冻结画面目标、外观、允许面和保真约束，不自动把营销文案当商品事实。旧模式行为保留；选择新模式会改变配置哈希，旧意图/快照不变。Flux2及checkpoint编译共17项、目标策略22项通过，验证目标进入文本编码器、目标变更影响工作流哈希、空目标拒绝、营销文案排除；不是模型画质实测。候选示例studio-comfy-flux2-goal-profile.json仍为unverified，不启用真实执行。


## 2026-12-03：完整 V3 素材与有界事实实际导入

重新核对R6的17份原图SHA256、大小和尺寸全部一致；实际归档17份参考（复用原TOP、16次新上传），16份UNKNOWN面不擅自改成已知面。通过当前隔离API实际保存8条新增事实：尺寸、有界包装正向列示、内存、芯片、Android营销表述、多设备投屏营销表述、H.265/4K/60fps和WiFi频段。Android版本号13、投屏具体协议/性能等未知继续未知；未把营销图当实测。保留原TOP人工外观事实及试图历史，不以R6更宽外观描述覆盖它。记录见v3-import-source-recheck/v3-material-import/v3-facts-import/v3-readiness-after-import-20261203.json。没有模型调用、生成意图或新增交付。

注意：此前实际备份恢复证明的是导入前快照；本批新增素材/事实不在该旧快照内，最终交付前需对最终数据批次备份，不能用旧快照声称当前全部资料已恢复。真实AI理解尚未运行。


## 2026-12-03：代码交接批次与用户自行实测

用户最新安排为先完成代码、图片实测由用户后续自行进行。停止等待旧的追加返工问题，不新增任何生成意图或宿主POST，实际执行确认保持0。补齐PlanWrite逐图MAIN/GALLERY/DETAIL用途，冻结到策划并从输出实际绑定的历史计划进入交付清单；用途改版使旧输出正式资格失效，草稿仍保留旧用途。网页策划开放ComfyUI选项，但冻结计划不会提交生成。新增studio_comfy_profile.py本机配置命令，默认关闭执行、保留配置备份、原子替换、不探测宿主/启动进程；只有用户手动指定enable-execution才能开启后续确认执行。

当前工作区批次实际通过293项单元、149项合同、382项架构师Python及两组Node入口（内部包含多组模拟交互）、14项原生Studio业务、1项生产浏览器完整业务（8/10→10/10、移动端、案例复用）、1项生产浏览器模拟执行（含逐图用途、ComfyUI策划零生成、丢响应恢复）和双平台各159文件类型检查。生产前端类型/构建通过，保留依赖use-client和大chunk警告。首次静态格式检查发现上一批Git夹具格式未统一，已仅格式化并通过全部静态检查；首轮新增浏览器定位器标签写错的失败已修正，未改断言绕过业务。

报告execution/evidence/code-handoff-regression-20261203.json明确工作区改动及文件哈希，不伪称旧HEAD已验证新源码。15项原发现的代码对应与明确边界见execution/code-scope-audit-20261203.json；未签整项销项。十图/五风格50条策划草稿、当前规则来源和用户实测步骤见USER_IMAGE_TEST_HANDOFF.md。源代码包另记录提交与ZIP哈希，不含模型、素材、私有账户或已安装依赖，不冒充离线安装器。真实AI理解、V3十图质量、实机故障/并发及最终数据批次恢复仍待验，项目三道关口未通过。

## 2026-12-06：项目资料上传

核对开发分支既有源码和资料已同步到远程；新增项目资料索引并链接启动、工作台改版、实测交接、任务清单、SOP及来源许可。此次仅整理文档，不上传凭证、私有配置、数据库备份或模型权重，不改变验收状态。
