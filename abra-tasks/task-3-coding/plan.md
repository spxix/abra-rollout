# Coding 任务在 Abra 上的双容器分离 rollout 与评测计划

按[任务 brief](brief.md) 在 `eval-pre` 打通「外层 `AbraNext`（经运行时开关 `ABRA_HARNESS_MODE=coding` 切入通用沙盒模式，默认模式保持与上游 `feat/rollout-light-harness` 兼容可合回）主持会话与轨迹归档 + 内层阿里云上海 FC 云沙盒按需承载题目专属镜像 + 独立干净云端实例运行官方 verifier」的评测链路。本轮先以 SWE-bench Pro V2（`v2.0.0`）OpenLibrary 试跑题（不在官方 51 题困难子集内，结果单列）与公用 `deepseek-v4.1-flash-1017` 完成最小端到端闭环验证，通过后优先按 `Pass@1`（每题一次正式作答）分批完成官方困难子集 `HARD-51`（51 题）的提交、补丁归档、独立判分、异常归类与云端资源核销；完成 `HARD-51` 并记录从首批模板准备到末批核销的实际总耗时即可交付本轮规模验证（若 51 题已耗时较多则暂缓 642 题全集）。[阿里云上海 FC/E2B 云沙盒手册](../../docs/aliyun-fc-e2b-sandbox.md) · [公用 DeepSeek 模型配置](../../examples/deepseek/models.json) · [SWE-bench Pro V2 锁定协议](https://github.com/scaleapi/SWE-bench_Pro-os/blob/v2.0.0/v2/README.md#the-locked-protocol)

## 锁定版本与基线资源

| 类别 | 固定标识 / 路径 | 已核实状态与边界 |
|---|---|---|
| 数据集、试跑题与规模子集 | SWE-bench Pro V2 `v2.0.0`（`66f92766bba642462d4bbe5479e83f91f9211862`）<br>`/root/.cache/abra-coding-eval/swe-bench-pro-v2` | 全量 642 题（含 198 道 Go 题）统一指向 `ghcr.io/scaleapi/swe-bench_pro-v2:<instance_id>`。已检出 `v2/tooling/`、`v2/hard51_ids.txt`（本轮正式规模验证目标，51 题）、`v2/SHA256SUMS` 与闭环试跑题 `instance_internetarchive__openlibrary-08ac40d050a64e1d2646ece4959af0c42bf6b7b5-v0f5aece3601a5b4419f7ccec1dbda2071be28ee4`（不在 `HARD-51` 清单内，报告中单列；10 个文件通过 `SHA256SUMS`；`1 CPU / 4096 MiB / 10240 MiB`，作答禁网 `3000s`、判分公网；`linux/amd64` 摘要 `sha256:d0cf406415ea88945fd23e4f050cb6df2e4f7f3faf8f0364d9d82ac4e524d8af`，`WorkingDir="/app"`） |
| 外层 Harness 仓库 | `/SPXvePFS/users/wndai/AbraNext`<br>分支 `wndai/general-agent-sandbox` | 派生自 `origin/feat/rollout-light-harness`（基线 `4e183c5cc5bae33559d452db7af6c596007ab0c6`），保持 `Dockerfile` Agent image contract v1、前置重型编译层缓存与 ACP v2（`UID 1001`，`cwd="/workspace/work"`） |
| 评测模型与生成预算 | Suwen `deepseek-v4.1-flash-1017`<br>[examples/deepseek/models.json](../../examples/deepseek/models.json) | 启用 `reasoning=true`、`thinkingLevelMap={"max": "max"}`、`compat.requiresReasoningContentOnAssistantMessages=true`、`maxTokens=65536`、`contextWindow=262144`；对齐固定版本 `@earendil-works/pi-coding-agent@1.0.0` 原生默认提示词、上下文发现与默认 Auto-Compaction，不设人为 `max_turns` 上限（仅受内层 `3000s` 预算约束），单次 `bash` 缺省超时收紧为 `300s` |
| 云沙盒、判分后端与凭据 | 端点、配额与 SDK 约束见[上海云沙盒手册](../../docs/aliyun-fc-e2b-sandbox.md)<br>私密目录 `.private/` | 保持 `harbor==0.27.0` 与 `e2b==2.31.0` 双版本锁定；因 Harbor 0.27.0 内置 `e2b` 环境要求 `e2b>=2.52.0`（在 `2.31.0` 下缺失异常类型会报 `MissingExtraError`），判分侧统一经 Harbor 自定义环境 `import_path` 入口挂载 `e2b==2.31.0` 兼容后端，继续复用官方回放器与 verifier。镜像统一推入上海内网私有仓 `spx-sandbox/swe-bench-pro-v2`，执行期创建 `abra-experiments/task-3-coding/`（脚本哈希已由 `hard51-protocol.json` 锁定；原 `.private/suwen.key` 现已合并迁入 `.private/llm/deepseek-v41-flash-1017-public.env` 的 `token` 字段，如需重跑本目录冻结脚本可将该 `token` 还原为 `0600` 的 `.private/suwen.key`）。**残余风险**：`abra submit` 顶层 `env.E2B_SANDBOX_API_KEY` 在任务保留期内对共用 `rollout-01` 账号查询控制面模板可读；该 Key 属于评测专用 Team。结项时已在云端轮换并确认历史模板中的旧值返回 401 |

## 实施决策与跨模块契约

### 1. 外层双模兼容、原生提示词对齐与根/子会话分流前置硬门禁

- **双模无损兼容**：未设置 `ABRA_HARNESS_MODE=coding` 时 100% 保持 `feat/rollout-light-harness` 原有生物/科学 rollout 行为与全部单测；开启 `coding` 模式时跳过挂载 `agentic-bind`、`pi-final-answer`、生物 `skills`、`lanturn-proxy` 及外层生物提示词与说明文档，由平台按 `acp/harness.json` 的 `"answer": "last-message"` 收取回复。
- **零自编提示词**：对照 `harbor==0.27.0` 内置 `pi` 适配器，不编写任何自定义软件工程提示词，直接采用 `@earendil-works/pi-coding-agent@1.0.0` 原生默认 System Prompt；内层沙盒就绪后按 Pi 原生候选顺序读取被测仓库自带上下文文档（`AGENTS.override.md` / `AGENTS.md` / `CLAUDE.md` 首个命中项），并将系统提示 `<cwd>` 映射为内层目标目录。
- **前置拒单与根/子会话输入契约**：补齐容器内 `/app/node_modules -> /opt/pi/node_modules` 解析路径。鉴于 Pi 运行时会吞没扩展事件与输入钩子异常，必须在 `acp/main.ts`、`run.ts` 与子代理入口完成扩展绑定后、首次调用 `prompt()` 之前执行前置硬门禁，强制断言扩展加载错误与诊断为空、内层沙盒控制器已登记就绪、`task_spec.json` 合法且所需沙盒凭据已在私有注册表就绪（仅 `connectivity_probe` 模式免传 Key）——**任一校验失败立即抛错退出，确保异常时模型请求数为 `0`、宿主工具执行数为 `0`**。输入契约按会话层级严格分流：**根会话**直接读取随题挂载的原版 `instruction.md`，校验 SHA-256 一致后替换作为首次 `prompt()` 入参（彻底绕开平台追加尾缀）；**子代理会话**原样接收父会话交办的非空委派 `task` 文本，绝不覆盖为 `instruction.md`。

### 2. 内层沙盒自治、限时冻结与无侵入原子补丁导出

- **进程私有凭据、主子共享沙盒与 `3000s` 到期冻结**：扩展启动时将沙盒凭据与按根会话路径索引的控制器存入进程级非可枚举私有注册表，并立即从 `process.env` 删除密钥。仅根主会话负责创建沙盒（实例返回瞬间立即向 `/workspace/work/outputs/sandbox_receipt.json` 写出 `status: "running"` 与 `sandbox_id` 初始回执）、恢复原镜像环境/用户/登录态 `PATH`、按 Harbor 可选策略设置并记录内核内存过量提交模式及基准提交 `BASE_SHA`、定时续期，以及在 `agent_settled`（先于 ACP 置 `idle`）与 `session_shutdown` 幂等收尾。开启 `enable_subagent` 时，子代理直接继承父会话同一内层沙盒、按内层路径加锁的文件写互斥队列及**剩余 `3000s` 作答时间预算**；子代理正常退出时不导出补丁、不销毁沙盒，父会话继续在同一沙盒内工作。内层 `3000s` 作答时间到期时，控制器立即中止主子代理并阻断后续内层写入，冻结并导出截至到期时刻的补丁（回执记录 `budget_exhausted: true`），交由判分侧按官方协议正常回放计分。
- **工具集对齐与严格内层隔离**：`task_spec.json` 默认启用 Pi 标准 4 工具（`read`、`bash`、`edit`、`write`）且 `enable_subagent: false`，同时完整实现可选 `ls`、`find`、`grep`（复用 Pi 原生 `ls`/`find` 定义并做单次列表缓存，独立在内层实现 `grep` 含无 `rg` 回退）与 `subagent` 开关。所有工具强制绑定内层目标目录、隔离外层宿主环境变量，遵循[云沙盒手册](../../docs/aliyun-fc-e2b-sandbox.md)的公开后台命令句柄、超时强杀与精确字节切片约束，异常时直接返回工具错误，绝不回退读写外层容器。
- **无侵入原子导出与销毁解耦**：导出补丁复制独立临时 Git 索引（不触碰原仓库 `.git/index`），兼容 `git 2.34+` 先暂存全部已跟踪改动、再用长写法 `:(exclude,glob)` 排除 `.venv*` 与 `__pycache__` 添加未跟踪文件，随后仅剔除相对 `BASE_SHA` 新增未跟踪的 ELF/Mach-O 编译可执行产物（完整保留合法大体积测试 fixture），全链路零退出码后原子生成含二进制变更的 `model.patch` 落盘外层 `/workspace/work/outputs/` 并记录 `export_ok`、最终模型停止原因与补丁哈希；最后在 `finally` 中销毁沙盒记录 `kill_ok`——若补丁已完整导出且哈希校验通过但销毁失败，单列运维告警跟进清理，不作废有效补丁。

### 3. 轻编排同步、强归属零误删回收与幂等提交

提交、补跑与回收全程共用实验级文件锁，拆分为同步构建（`sync_and_build.py`）、批量提交（`run.py`）与回收判分（`regrade.py`）三支脚本：
- **双端零整包落盘同步与模板/标签新建账本**：按[上海云沙盒手册](../../docs/aliyun-fc-e2b-sandbox.md)由本机提取原镜像配置生成 `10 KiB` Harbor 捕获层；**推送前先调 `GetRepoTag` 记录目标不可变标签是否已存在及原摘要**，再经 `ssh -T` 配合内存环境变量 `credHelpers`（零凭据临时文件）驱动上海分析机 `crane mutate --append --tag` 在 GHCR 与内网 ACR 间流式直推并去重公共层；构建前记录云端存量模板快照 `pre_existing_tids`，构建零 `steps` 模板后将非空 `batch_id`、`template_id`、`build_id`、`pre_existing_tids`、原图/派生双摘要、推送前标签存量快照与本批新建标记 `acr_tag_created_by_batch`（仅推送前确认为 `IMAGE_NOT_EXIST` 且由本批推入时为 `true`）写入 `templates.manifest.json`。
- **模板与镜像标签零误删不变量**：清理入口禁用 `assert`，强制传入独立非空 `expected_batch_id` 并在发出首条删除请求前对本批模板与 ACR 标签执行统一整批先验核查——凡出现批次号缺失或不匹配、模板属保护白名单/`pre_existing_tids`/`public=True` 或 `build_id` 不一致、候选删除标签缺少本批新建证据（如推送前已存在同名同摘要预存标签，`acr_tag_created_by_batch != true`）、或任一模板/标签仍在全局在途及待补跑引用集中，**整批模板 `DELETE` 与 ACR `DeleteRepoTag` 调用次数必须同时严格为 `0` 并抛脱敏异常**；逐条删除遇非预期状态码立即停机对账，删后回读确认本批模板消失、保护/存量模板完好，且仅对有本批新建证据的标签经 `GetRepoTag` 校验当前摘要后删除并回读确认 `IMAGE_NOT_EXIST`。
- **默认环境净化与幂等提交**：自动读取 `abra profile --json` 生成 Merge Patch 将默认模板预置的 29 项 `env` 与 24 项 `secretEnv` 全部置 `null`；顶层显式锁定 40 位小写 `commit` SHA，随 `cases[].files` 同时挂载绝对路径普通文件 `task_spec.json` 与原版 `instruction.md`（单题外层超时 `4200s`），经 `/dev/shm` 匿名描述符配合固定 UUID 与提交前脱敏回执幂等提交；所有落盘与异常前置扫描阻断密钥与原始 HTTP 响应体。

## 回放判分与异常三态分流口径

回收阶段从 AgenticFS 拉回补丁、回执与会话轨迹，核验 `export_ok`、`prompt_sha256`、`patch_sha256` 及根会话结束原因（区分正常结束、内层 `3000s` 作答到期与模型 `length` / ACP `max_tokens` 长度截断），并按本 Run 各样本记录的 `sandbox_id` 逐一确认云端实例已结束。金标阳性对照固定隔离于 `controls/gold/<instance_id>/`，正式样本按 `collected/<run_id>/<attempt>/sample_<s>/<instance_id>/` 隔离；通过 Harbor 自定义环境 `import_path` 挂载 `e2b==2.31.0` 兼容后端（传入对应题目的 `prebuilt_template_id`），在同模板全新干净实例运行官方 `PatchReplayAgent` 与 verifier，按三态分流统计（固定参评总题数为分母）：

1. **有效回放判分（计 `1` 或 `0` 分，不重采）**：主会话非模型长度截断结束（含正常收尾及内层 `3000s` 作答预算到期冻结导出的非空补丁），`replay.json` 中 `task` 匹配、`apply_rc` 为严格整数 `0`，Harbor `exception_info` 为空，且 `verifier/output.json` 含非空有效测试记录产出明确 `reward.txt`（`1` 或 `0`）。
2. **模型失分（计 `0` 分，保留首次有效作答不重采）**：① 主会话触发模型长度截断（Pi `stopReason == "length"` / ACP `stopReason == "max_tokens"`，即便截断前已写出非空补丁仍按工作区规范计 `0` 分）；② 导出校验通过的零字节 `empty_patch`（含 `3000s` 到期时尚无任何改动的空补丁，`patch: null` 且 `patch_bytes == 0`）；③ 整数非零 `apply_rc` 补丁应用失败；④ `apply_rc == 0 && reward == 0 && tests == []` 且经 verifier 运行日志核实明确由模型补丁引入语法、导入或编译失败导致的测试收集报错。
3. **基础设施 / 传输超限 / 判分环境异常（单列或受控重试最多 `2` 次）**：外层平台异常、缺回执/补丁、`export_ok != true` 或哈希不符、补丁超 `32 MiB` 传输上限、Harbor `exception_info` 非空、缺 `verifier/output.json`，或 `reward == 0 && tests == []` 且属测试执行器缺失（如 `command not found`）或判分期网络/环境故障。**若外层补丁已完整归档且哈希吻合、仅干净回放判分阶段遇环境故障，直接重放同一份补丁，不重跑外层模型**；重试后仍异常则单列汇报，绝不静默计作模型 `0` 分。

## 首轮分步验收门禁与扩测规划

按依赖顺序依次通过以下四道门禁完成首题闭环，随后执行 `HARD-51` 规模验证（前一道未通过前不推进下一道）：

1. **门禁 1：`AbraNext` 双模 CI、判分后端与负向/边界单测及 `UID 1001` 容器验证**
   跑通 `.flow/scripts/check.sh` 全部五步检查及实验离线单测，并在成品镜像中以 `UID 1001` 验证：
   - 默认模式原有全量生物单测 100% 零回归；
   - Harbor `e2b==2.31.0` 自定义环境后端离线加载与选项校验通过（不触发 `MissingExtraError`），且 `prebuilt_template_id` 准确传入模拟沙盒创建接口；
   - `prompt()` 前置门禁 4 项负向单测（扩展导入报错、缺 `task_spec.json`、缺 `instruction.md`、题面哈希不符）均断言模型请求数与宿主工具执行数为 `0`；
   - 限时到期与长度截断计分对照单测：构造两个均含非空有效补丁的样本，其一因内层 `3000s` 作答到期冻结结束（停止主子代理继续写入并按回放得分计分），另一因模型 `length` / `max_tokens` 截断结束（直接计 `0` 分），确认两者均保留首次记录且不触发重采；
   - `cleanup` 6 项负向单测（混入另一合法批次、缺 `batch_id`、含白名单/存量/`public=True` 模板、混入同名同摘要预存 ACR 标签、存在在途或待补跑引用、`build_id` 不匹配）均断言整批模板 `DELETE` 与 ACR 标签删除调用次数同时为 `0`，且 `credHelpers` 同步逻辑不产生任何含密钥临时文件；
   - 真实 `git` 子进程导出单测（覆盖缓存目录排除、缓存内已跟踪修改保留、未跟踪编译二进制剔除与合法大体积 fixture 保留）及默认 4 工具单代理 / 全开 7 工具 + `subagent` 双配置单测全部通过——其中 `subagent` 单测下发明显区别于原题 `instruction.md` 的委派子任务，核对子代理实际收到的输入为委派文本、共享同一内层沙盒与剩余作答时间，且子代理退出后沙盒保持存活、父会话可继续工作并导出补丁。
2. **门禁 2：`eval-pre` 无密钥探针与三项版本溯源**
   免传沙盒 Key 提交 1 条 `connectivity_probe`（`samplesPerCase=1, concurrency=1`）：分项核对提交 40 位 `commit` 等于运行镜像 OCI `revision`、Run 与样本镜像匹配预期 `linux/amd64` digest（16 位 `profile.revision` 单独记录）、53 项默认模板环境变量已清空、激活工具精确为默认 4 工具、还原题面哈希一致、无凭据请求上海 FC `GET /templates` **精确返回 `HTTP 401`**，且 AgenticFS 回执归档完整、无 `final-answer-forks`。
3. **门禁 3：首题流式同步、零 `steps` 模板与真实 FC 五项云端基线**
   同步 OpenLibrary 首题镜像至 `spx-sandbox/swe-bench-pro-v2`（记录推送前标签存量快照）并构建零 `steps` 模板，依次核验：① 禁网临时沙盒内 `/app`、`BASE_SHA`、捕获环境变量（含 `PYTEST_ADDOPTS`）与 `PATH` 恢复正常并核销该临时 `sandbox_id`；② 上游 `net`/`leak` 探针（定向替换校验过 SHA-256 的上游模板占位符并经 `bash -n` 检查，确认作答期外部请求全返 `000` 且零答案泄漏）；③ 经 Harbor 自定义环境后端在真实 FC 干净实例跑通官方 `oracle == 1`；④ 同一后端跑通官方 `nop == 0`（测试记录非空）；⑤ 隔离目录 `controls/gold/` 金标经同一后端与 `PatchReplayAgent` 回放 `apply_rc == 0 && reward == 1`。
4. **门禁 4：首题单样本/双样本端到端闭环与按批核销**
   依次完成 OpenLibrary 首题 `samples=1` 与 `samples=2, concurrency=2` 正式试跑：核对工具轨迹全部作用于内层 `/app`、外层仅含输入附件与导出产物、各样本 `sandbox_id` 云端已结束、干净实例回放判分完整；随后按 `expected_batch_id` 执行整批核销，回读确认首题模板消失、本批新建标签 `GetRepoTag` 返回 `IMAGE_NOT_EXIST` 且保护/存量资源完好（首题试跑结果单列）。

**本轮规模验证（`HARD-51` 交付）与后续扩测边界**：门禁 4 闭环通过后，优先按 `samples=1`（每题一次正式作答，脚本保留 `--samples k` 可选）、16～32 题/批即用即删完成官方困难子集 `HARD-51` 全量 51 题规模验证（增量检出逐文件复核 `SHA256SUMS`，外层与 Harbor 判分起步并发 `8～16`）。在 `report.md` 中完整交付 51 题得分、三态异常分类、个例抽查、各批模板与新建标签核销对账，以及**从首批模板准备开始至末批资源核销完毕的端到端实际总耗时**（OpenLibrary 首题试跑单列汇报）。完成 `HARD-51` 即满足本轮规模要求；若 51 题实测耗时已较多则暂缓 642 题全集，后续视耗时与配额再评估扩跑全量 642 题及按数据集分仓接入 Terminal-Bench 2.0（`spx-sandbox/terminal-bench-2`，89 题）与 Terminal-Bench 4.0（`spx-sandbox/terminal-bench-4`，66 题，排除 11 道 `docker-compose` 多容器题与 GPU 题）。

## 执行进展

最终运行时为 `wndai/general-agent-sandbox` 分支的 `d13ba80a2e2a413796f485efb563efb633b74e23`，已从远端回读。门禁 1、2 在此提交重新通过。五步 CI 覆盖 235 项 Harness 测试（含 8 项 coding 测试）、151 项发布策略测试及 54 项交付测试，另有 4 组实验侧离线测试。成品镜像以 UID 1001 通过 8 项测试。缺输入负例产生 0 次模型请求和 0 次工具调用。无密钥探针核对了 OCI 提交、同一 amd64 镜像、53 项环境净化、4 个默认工具、原题哈希以及匿名访问返回的 HTTP 401。[离线验收](../../abra-experiments/task-3-coding/gate-1/offline-kernel.json) · [镜像负例](../../abra-experiments/task-3-coding/runs/image-kernel/verified.json) · [无密钥探针](../../abra-experiments/task-3-coding/runs/fc-probe-kernel/verified.json)

门禁 3 已通过。OpenLibrary 的上海派生镜像与原镜像的 20 个数据层和新增环境捕获层摘要一致。新建 FC 模板默认公开；本批核对账号、唯一别名、模板及构建 ID 后，将其设为私有并回读列表与详情。首题实配 1 CPU、4096 MiB 内存、15360 MiB 磁盘，题目声明的磁盘为 10240 MiB。FC 将内核内存过量提交参数锁定为 0，按 Harbor 可选优化的语义，作答与判分均保留并记录平台值。[资源账本](../../abra-experiments/task-3-coding/batches/openlibrary-pilot/templates.manifest.json) · [可见性回执](../../abra-experiments/task-3-coding/batches/openlibrary-pilot/visibility.json) · [内核取证](../../abra-experiments/task-3-coding/batches/openlibrary-pilot/kernel-capability.json)

作答期 6 个外部地址均返回 HTTP 000。官方探针检出的 `FETCH_HEAD` 在原镜像中已存在，仅指向当前基线和构建时的清洗分支；镜像中对应的临时 Git 包已移除。修复对象、隐藏测试、金标目录与额外 Git 历史的检查均通过。独立实例官方 oracle 得 1、nop 得 0，各有 128 条测试记录。隔离金标回放成功且得 1，四个对照与探针实例已核销。[隔离验收](../../abra-experiments/task-3-coding/controls/probes/instance_internetarchive__openlibrary-08ac40d050a64e1d2646ece4959af0c42bf6b7b5-v0f5aece3601a5b4419f7ccec1dbda2071be28ee4/checks.json) · [Git 引用核验](../../abra-experiments/task-3-coding/batches/openlibrary-pilot/git-reference.json) · [判分定标](../../abra-experiments/task-3-coding/controls/calibration.json)

门禁 4 已通过。OpenLibrary 单样本与双样本共 3 次独立作答均得 1，每份归档补丁在另一干净实例成功应用并产生 128 条测试记录。三份补丁分别为 8,207、3,763、7,977 字节。作答和判分的 6 个实例均已结束。首题模板已消失，本批标签回读 `IMAGE_NOT_EXIST`，两项预存模板仍在。[样本、补丁与判分索引](../../abra-experiments/task-3-coding/batches/openlibrary-pilot/samples.json) · [首题核销账本](../../abra-experiments/task-3-coding/batches/openlibrary-pilot/templates.manifest.json)

### HARD-51 正式批次

正式评测已交付。官方 51 题及其 510 个文件均按发布版清单核验，分两批执行，每批分别为 26 题、25 题。两批共 44 题通过、6 题有效得 0 分、1 题基础设施异常未评分。北京时间从 2026-12-02 03:31:08 首批模板准备，到 2026-12-02 11:55:00 末批资源核销，共 **8 小时 23 分 52 秒**。全程保持每题 1 个正式样本，作答并发 13，模板准备并发 4，独立判分并发 8。[评测报告](report.md) · [冻结版本](../../abra-experiments/task-3-coding/batches/hard51-protocol.json) · [逐题结果](../../abra-experiments/task-3-coding/batches/hard51-results.csv)

首批主 Run 为 `fcf0cce1-9b36-4b78-ad3e-97414ec15ed4`。两题分别在模型调用前创建实例失败、模型结束后导出失败。核对两题均无可用补丁后，定向补跑 `ceabb979-77c6-4521-8da7-e871835eeadf`，两题均通过。三份 Go 补丁因官方公共模块代理连接超时，核对锁定版本、SHA-256 和 Go 校验和后，仅向独立判分实例预置依赖，再使用原补丁运行发布方 verifier。长时间判分调用由 Harbor 执行题目声明的 3000 秒预算。一题在两次允许的判分重试后仍有 Harbor 收尾异常，按协议保留空分。首批合计 23 题通过、2 题有效判为 0、1 题未评分。[首批结果](../../abra-experiments/task-3-coding/batches/hard51-01/outcomes.json) · [判分恢复条件](../../abra-experiments/task-3-coding/batches/hard51-recovery-protocol.json) · [未评分回执](../../abra-experiments/task-3-coding/runs/hard51-01/terminal-infrastructure.json)

末批遇到镜像索引和 FC 私有化状态延迟，按同一不可变标签、发布方完整镜像层和构建 ID 回读核对。四个 ProtonMail 镜像恢复时只传缺失层，其中 2,065,420,935 字节的原始层在 ACR 凭据到期后，从 OCI 返回的已提交偏移继续上传，最终按摘要和字节数核验。25 个私有模板确认后，主 Run `9c57ff37-8af2-44d1-b730-e87be66d1b8b` 取得 24 份完整原补丁，包含 7 份预算耗尽时冻结的补丁。Teleport 的 case-002 因模型新增代码编译失败计 0。case-018 到期导出失败，无补丁字节或哈希，同基线诊断成功后定向补跑。末批使用的定向补跑 Run 为 `710921eb-855f-4881-8f45-7ace49856f0b`。[镜像对账](../../abra-experiments/task-3-coding/batches/hard51-02/transfer-reconciliation.json) · [最终大层核验](../../abra-experiments/task-3-coding/batches/hard51-02/case-017-registry-upload.json) · [导出对照](../../abra-experiments/task-3-coding/batches/hard51-02/case-018-export.json) · [编译失败核验](../../abra-experiments/task-3-coding/batches/hard51-02/case-002-collection.json) · [末批结果](../../abra-experiments/task-3-coding/batches/hard51-02/outcomes.json)

两批共核销 51 个临时模板和 51 个本批新建标签。OpenLibrary 试跑另核销各 1 个，预存的 2 个模板均回读存在。结项已轮换评测专用 FC 密钥，同一数据面端点对旧凭据返回 HTTP 401、新凭据返回 HTTP 200。按实际耗时暂缓 642 题全集。[首批核销](../../abra-experiments/task-3-coding/batches/hard51-01/templates.manifest.json) · [末批核销](../../abra-experiments/task-3-coding/batches/hard51-02/templates.manifest.json) · [密钥轮换](../../abra-experiments/task-3-coding/batches/hard51-key-rotation.json)
