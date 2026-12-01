# 当前状态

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
