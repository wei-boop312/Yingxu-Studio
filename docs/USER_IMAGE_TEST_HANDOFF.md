# V3 图片实测交接

2026-12-03：按用户最新安排，Codex先完成代码，新增图片实测由用户自行进行。此前待答复的单次返工生成问题已被此安排替代，不再等待授权、不自动创建生成意图。代码回归、合成浏览器测试与真实商品画质分别记录；项目总验收没有因此通过。

## 当前可用状态

- 单SKU V3，Amazon美国站，英语；17份原图已归档，8条新增有来源事实已保存，另保留原TOP人工外观事实。只确认TOP面，其余面仍为UNKNOWN。
- 当前已有项目是768×768的实验项目，不是1600商业成品项目。它包含两次历史尝试：首次提交前失败、第二次真实生成后判关键缺陷返工；没有正式交付。
- 实际执行确认开关保持关闭。原图、私有回执、账户、运行配置、数据库与备份位于本机忽略目录，不进入源码包。
- 新增逐图MAIN/GALLERY/DETAIL用途，冻结到策划版本，逐文件进入JSON和易读交付清单。项目级用途仍是默认值，以文件自己的用途为准。
- 网页可以直接选择ComfyUI制作路线；冻结策划只保存计划，另在制作面板检查连接并确认执行。失败或结果未知不会自动重发生成。

## 从当前工作区运行

下列PowerShell命令从仓库根执行，需本机现有隔离服务和`apps/commerce/.local/runtime.json`。不要用旧桌面启动器指向其他项目或历史付费环境。

```powershell
apps/commerce/.venv/Scripts/python.exe scripts/studio.py status api
apps/commerce/.venv/Scripts/python.exe scripts/studio.py start api
node apps/commerce/apps/web/node_modules/vite/bin/vite.js preview --host 127.0.0.1 --port 5173 --strictPort
```

API已经运行时不重复执行start；代码或配置更新后，先用同一入口stop api，再start api。预览命令在自己的终端中运行，浏览器地址为`http://127.0.0.1:5173/#suites`。登录信息仅在本项目`apps/commerce/.local/account.json`内查看，不粘贴到公开报告。

首次解压源码的环境安装见[启动说明](GETTING_STARTED.md)和[运行说明](../apps/commerce/docs/RUNBOOK.md)：锁定依赖需要安装，源码ZIP不包含Python虚拟环境、node_modules、数据库、模型、素材或预编译安装器。现有工作区的前端依赖及生产构建已准备好。

## 明确绑定ComfyUI配置

候选配置为[目标指令模式示例](examples/studio-comfy-flux2-goal-profile.json)。示例故意保留unverified：文件存在和模型名相同，不代表当前宿主已验证。先对照ComfyUI实际版本、模型选择、文件哈希及对应许可，再在私有副本内填写版本政策。

本机最近实际观察为ComfyUI后端0.46.0，不能以Desktop外壳版本1.2.3替代它。如果当前仍是该后端，可按下面创建私有副本；版本变化时应填写实际核对的版本，不照抄旧值。

```powershell
$v3Profile = Get-Content docs/examples/studio-comfy-flux2-goal-profile.json -Raw | ConvertFrom-Json
$v3Profile.version_policy = 'exact'
$v3Profile.accepted_versions = @('0.46.0')
$v3Profile | ConvertTo-Json -Depth 20 | Set-Content -Encoding utf8 apps/commerce/.local/comfy-v3-user-test.json
apps/commerce/.venv/Scripts/python.exe apps/commerce/scripts/studio_comfy_profile.py --profile apps/commerce/.local/comfy-v3-user-test.json --url http://127.0.0.1:8188
```

上述配置命令默认关闭执行，只修改三项Studio本机设置，保留其他设置及原配置备份；不请求ComfyUI、不启动进程、不提交生成。只有用户准备好实测时，才自行在命令末尾加`--enable-execution`，然后重启API。配置写入不等于运行中进程已读取新配置。

此后由用户自行启动专属执行Worker：

```powershell
apps/commerce/.venv/Scripts/python.exe scripts/studio.py start studio-comfy
```

若需关闭新执行，先在网页核对已有尝试，停止本项目Worker，再运行不带`--enable-execution`的同一配置命令并重启API：

```powershell
apps/commerce/.venv/Scripts/python.exe scripts/studio.py stop studio-comfy
```

已被宿主受理的任务不会因停止本项目进程而保证停止；已有prompt应按记录查询，不能清空宿主全局队列。未知状态先查看记录并追加处理意见，刷新只查询，不把重复点击当作恢复。

## 建议的手动验收顺序

1. 打开已有768实验项目，先核对资料与历史返工记录。不要将它改名后当作商业成品。
2. 在逐图策划中选择本图用途、ComfyUI路线、已确认TOP参考及当前事实。新模式`goal_then_appearance`将冻结目标、外观描述和允许面送入模型，营销文案不会自动混成商品事实。[返工目标草稿](execution/v3-rework-candidate-20261203.json)可供校订。
3. 第一张先检查原始宿主输出是否确为768×768，4步，参考字节和输出哈希可核对；不要只看候选缩放后的尺寸。若需要1600商业交付，再建立独立规格项目或明确修订规格并重新审核。
4. 对照原图检查圆角轮廓、比例、原始品牌与印刷图案。出现额外方框、背板、包装、错误字样或无证据部件即返工；生成成功不抵消这些关键缺陷。
5. 商业套图以1600×1600、sRGB、JPEG、max_bytes设为2,999,999（小于3,000,000字节）作为本项目可配置起点。01设MAIN，其余按用途设GALLERY或DETAIL。只有当前有效且逐项审核通过的独立文件才选择正式交付。
6. 先做8张部分交付，再补09尺寸与10包装配件，核对ZIP中的独立文件、manifest.json、易读清单、每图用途、版本和哈希。十图是本项目交付范围，不宣称Amazon一定展示全部十个位置。
7. AI理解仍需真实识别、人工校订和确认；当前手工描述不冒充AI结果。付费供应商保持未启用，本轮没有授权或执行付费识别。需要时由用户另行配置并确认自己的调用。

[十图与五风格策划草案](examples/v3-amazon-us-suite-draft.json)提供10个图号及50条风格/图号提示草稿，仍需用户校订并绑定实际资料版本后冻结，不表示已创建50个制作任务。当前Flux2只以选定的一张原图做图像条件；其他引用保留证据追溯，不冒充多图条件。尺寸和包装图明确推荐已有人工导入路线，以便使用真实视觉、精确图示和可校验排版；这不代替主流程中的AI理解与受约束重绘验收。

## 规则与证据边界

Amazon美国站通用图片要求检索记录见[规则来源](execution/amazon-us-image-rule-notes-20261203.json)。主图需准确展示实际商品、白底、主体充分占画面且无新增营销覆盖；附图适用不同内容规则。当前类目细则、具体ASIN与站点最终展示仍需在Seller Central核对，程序没有宣称自动取得平台合规认证。

现有真实候选是返工；AI理解、完整十图质量、真实宿主双会话/故障矩阵和最终数据快照恢复仍待对应验收。此前独立恢复验证仅覆盖当时快照，后来导入的素材与事实不在那个旧快照内。最终交付后应按[恢复说明](../apps/commerce/docs/OPERATIONS_RECOVERY.md)对最终批次备份。

每次手动实测建议记录：源码提交、项目/图号/计划/意图/prompt编号、后端版本、模型身份、目标尺寸与实际尺寸、原图与候选哈希、审核结论、错误或未知原因及处理意见。不要把密码、签名下载URL或完整私有回执放进公开报告。
