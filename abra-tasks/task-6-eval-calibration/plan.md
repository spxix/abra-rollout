# 前沿基准口径校准实施计划

**当前状态为暂停。** 2026 年 12 月 4 日按用户指示停止 Task-6。G0、G1、G2 已通过，G3 取消，G4 未启动。下列未完成门禁仅保留恢复所需的协议。未经用户明确恢复，禁止继续提交、扩跑、补跑或自动续跑。

按[任务需求](brief.md)仅评测 `deepseek-v4.1-flash-1017`。AutomationBench 正式评测、榜单和后续模型统一使用 Zapier 严格全通过率。G0 只读核验 Task-5 归档，AA 风格结果仅备份。`OfficeQA Pro v2` 从 `AbraNext` 已验收提交 `8ce797f1813320b41c15a6f1bbb107ae06637622` 派生独立分支 `wndai/eval-calibration`，接入阿里云上海 FC 沙盒动态只读挂载上海私有 OSS（`fc.sandbox.storage.oss` 强制 `readOnly=true` 配合最小权限 `fc.sandbox.auth.role`）加轻量工具镜像方案，逐字节原样保留全部 1,435 份原版 PDF 不做重压缩，在定标门禁验证禁公网沙盒下内网 OSS 只读挂载生效并完成并发 `1` 小批贯通后，按实测负载与配额分批推进余量扩跑。

## 前置核查结论与平台边界

制定本计划前已完成本机只读实证核查，五项前提与云端权限边界如下：

| 核查项 | 实查证据与量化边界 | 实施选择 |
|---|---|---|
| `databricks/officeqa-pro-v2` 门禁与题库结构 | `.private/hf_token.key` 访问提交 `65a2b315780417bc50d7bfe6e5bdb904e63fda65` 已返回 `HTTP 200` / `206`。内存核对 `officeqa_pro_v2.csv`（`224,826` bytes，SHA-256 `7e253ed35c2ad80f365140beacb4549f21733c9072938bf35cea41879b76182b`）精确含 **90 题**（引用去重文档 **249 份**；纯数值/文本 64 题、括号标签列表 23 题、货币格式 3 题），抽样跨家族 PDF 的 LFS `sha256` 全部一致。 | 拉取 90 题 CSV 与全量 1,435 份原版 PDF 存入 `.private/task-6-eval-calibration/` 并逐份核验 LFS `sha256`；严禁缩减 1,435 份完整检索池。 |
| 1,435 份原始 PDF 体积与动态只读 OSS 承载 | `pdfs/*.pdf` 精确共 **1,435 份**（约 12 万页，单文件最大 `49.99 MiB`），总字节数 **`13,337,488,777`（`12.42 GiB` / `13.34 GB`）**。跨家族实查原版 PDF 已由发布方去除全部字体与可提取文本层（`has_font_dict=false`），逐页封装为 3 通道 JPEG 图像（标准页 `1275×1650` 即 `150 DPI`），实测 `gzip` 压缩比 `0.954～0.995`（整包入镜约 `12.7～13.3 GB`，超出上海 FC 单模板 `10 GB` 压缩镜像上限与 `15 GiB` 默认根盘余量）。本机阿里云身份 `wndai` 已具备 `AliyunOSSFullAccess`、`WndaiFCSandboxFullAccess`、`ram:CreateRole` 与 `ram:AttachPolicyToRole`（上海存量 22 个业务存储桶已盘点）。 | 采用**上海私有 OSS 动态只读挂载 + 轻量工具镜像**：1,435 份原版 PDF 原字节存入新建的上海专用私有存储桶，沙盒创建时通过 `metadata` 注入内网 `fc.sandbox.storage.oss`（`readOnly=true`）与单桶只读 `fc.sandbox.auth.role`；工具镜像降至 `< 500 MiB`，沙盒 `15 GiB` 本地磁盘全量留给运行期工作区。 |
| PDF 页面视觉读取交互与视觉 token 开销 | 原版 PDF 本身已符合公开参考分出处（`moonshotai/Kimi-K3.1-Pro@d9e99b07` 模型卡脚注 #3）的**无机器可读文本层页面图像**形态。`AbraNext` 通用模式 `read` 工具原生支持读取沙盒内 `PNG`/`JPEG`/`WEBP` 返回多模态 `image` 块（不支持直接 `read` `.pdf`）。直连 `ds41_metagross_tmp_router` 实测：`100 DPI`（`850×1100`）单页约 `639` prompt tokens；原版标准页 `150 DPI`（`1275×1650`）至 `300 DPI`（`2550×3300`）因服务端视觉分块封顶，**单页恒定约 `1,025` prompt tokens**。单题翻阅 `40～80` 页仅占 `1M` 上下文的 `4%～8%`。 | 专用 OSS 存储桶与工具镜像物理隔离 `parsed_corpus/jsons`、`.csv` 且不安装本地 OCR 组件，提供按页导出/渲染图像辅助脚本供模型配合 `read` 视觉读表与核算，单页控制在百 KiB 级以避免多轮累积触发网关请求体上限。 |
| `deepseek-v4.1-flash-1017` 多轮高分辨率图像兼容性 | `AbraNext` 开启 `ABRA_HARNESS_MODE=general` 与 `ABRA_GENERAL_IMAGE_MODEL=deepseek-v4.1-flash-1017` 后自动绑定 `input=["text","image"]`；`pi-ai` 将工具返回的图像序列化为 `tool` 占位加紧随其后的 `user` `image_url` 消息并保留 `assistant.reasoning_content`。直连 `ds41_metagross_tmp_router` 实测两轮跨页 `1275×1650` 图像工具调用返回 `HTTP 200`、思考块非空且跨页数值求和准确。 | 保持现有模型与多模态序列化逻辑不变，新分支仅增量扩展 FC 沙盒只读 OSS 元数据挂载契约。 |
| AutomationBench 归档 | 公开 600 题共 9,612 条断言，其中 29 条不计分。全部正式终态哈希已核验，无长度截断。 | 复核严格分，另存断言分类诊断。 |

## 锁定版本、源码分支与资源基线

| 类别 | 固定标识与锁定快照 | 规模、协议参数与资源边界 |
|---|---|---|
| 外层 Harness 仓库与分支 | 仓库：`/SPXvePFS/users/wndai/AbraNext`<br>分支：`wndai/eval-calibration`<br>派生基线：`8ce797f1813320b41c15a6f1bbb107ae06637622`<br>已推送 `aa6e8cd948d1b7fcf7260f78108e0ec0d40b236b`，云效 466 成品 `linux/amd64` 镜像 `sha256:e073de008a4aad0d8d6167806eeb53f82a0c17496add0441caaf2915dbab01ef`，OCI revision 一致 | 从 `wndai/frontier-bench-eval` 结项冻结提交独立派生（保持原分支与 Task-5 复跑入口不动），仅在 `general` 模式增量支持 `fc` 只读内网 OSS 挂载声明；默认生物模式及未声明 OSS 挂载的既有 7 项基准 100% 零回归。 |
| 被测模型与专享服务 | 被测模型：`deepseek-v4.1-flash-1017`<br>主力服务：`ds41_metagross_tmp_router`（PAI-EAS，670 并发）<br>备选服务：`deepseek-v41-flash-v6-four`（480）/ `v6-six`（360） | 凭据沿用 `.private/llm/*.env`（`0700`/`0600`）：`ABRA_HARNESS_MODE=general`、`ABRA_GENERAL_IMAGE_MODEL=deepseek-v4.1-flash-1017`、`input=["text","image"]`、`contextWindow=1048576`、`maxTokens=262144`、`reasoning=true`、`thinkingLevelMap={"max":"max"}`、`compat.requiresReasoningContentOnAssistantMessages=true`、`samplesPerCase=1`，保持默认采样参数不覆写。 |
| `OfficeQA Pro v2`（90 题） | 题库与语料：`databricks/officeqa-pro-v2`（HF `65a2b315780417bc50d7bfe6e5bdb904e63fda65`）<br>官方评分器：`databricks/officeqa`（GH `7b9a3c154ef9fb40215bb67934afc43e6799de16` 的 `reward.py`）<br>上海私有仓：`spx-sandbox/officeqa-pro-v2`<br>上海私有 OSS：新建专用私有桶（语料前缀只读挂载至 `/app/corpus`） | 90 道多文档跨世纪财政核算题（中位引用 5.5 份文档，范围 1～24），全量检索池固定为 **1,435 份**原版原始字节 PDF（`13,337,488,777` bytes），严禁上传或挂载 `parsed_corpus/jsons`、`.csv` 或 `reward.py`。采用 `fc` + `final_message`、Pi 原生提示词与标准 4 工具（`read`、`bash`、`edit`、`write`）、关闭子代理，单题沙盒限时 `5,400s`、平台作业限时 `7,200s`；复用官方二元判分 `reward.py` 双报 `1%` 容差（`0.01`）与 `0%` 零容差（`0.00`），保留 Task-5 `OfficeQA Pro v1`（133 题文本版 `71.43%` / `59.40%`）并列对照。 |
| `AutomationBench v1.0.6`（公开集 600 题） | 上游源码：`zapier/AutomationBench`（GH `4a8e1061254004d9dac807054eed33fad7d1ff14`）<br>归档输入：Task-5 已校验 600 份 `world_state.json`<br>结果基线：[Task-5 报告](../task-5-frontier-bench/report.md)（严格全通过 `334/600 = 55.67%`） | 保持上游默认 `toolset="api"`（`api_search`、`api_fetch`、`base64_encode`）与 50 轮步数上限不变，只读读取 `.private/task-5-frontier-bench/` 既有冻结源码、公开 600 题断言与正式归档终态（含 `operations-1203` 唯一正式补跑原件），正式报告严格全通过率，AA 风格复算仅备份。 |
| 平台身份与上海云资源白名单 | 环境：`eval-pre`（`rollout-01@pre.internal.simplex.co`）<br>FC/ACR/OSS 地域：`cn-shanghai`（ACR 实例 `cri-mpl1ccvmfkrbw3wp`） | 保护上海 FC 2 个内置模板（`o38uplumsgfnfxn7i33g`、`tl5tej2fd6hhdz0xiwsb`）、上海存量 22 个业务 OSS 存储桶及 ACR 既有四仓 **167 个**原版标签（`52 / 113 / 1 / 1`）。本轮新建的 `spx-sandbox/officeqa-pro-v2:original` 轻量工具镜像、上海专用私有 OSS 语料桶及配套单桶只读 RAM 角色统一纳入资源账本长期保留（供后续第二模型横向评测直接复用）；临时 FC 模板、派生标签与 `latest-fce2b-*` 回写标签在结项时按[上海云沙盒手册](../../docs/aliyun-fc-e2b-sandbox.md#34-先保后清收尾验收)核销并轮换 `.private/direct-e2b.key`。 |

## 实施设计与跨模块安全契约

首次实际执行时创建 `abra-experiments/task-6-eval-calibration/` 与受限目录 `.private/task-6-eval-calibration/`（目录 `0700`、文件 `0600`），参数化复用 [Task-5 实验模块](../../abra-experiments/task-5-frontier-bench/)的模板构建、幂等提交、导出恢复与脱敏落盘组件。

### AbraNext 只读 OSS 动态挂载契约与最小权限边界

- **`task_spec.json` 前置硬校验（零调用拒单）**：在 `general` 模式 `TaskSpec` 中新增可选的只读 OSS 挂载声明（仅 `execution_env === "fc"` 且 `mode === "solve"` 时允许出现）。在首次模型请求与沙盒创建前强制校验：`readOnly === true`（硬性拒绝可写挂载）、挂载端点固定为上海内网 `https://oss-cn-shanghai-internal.aliyuncs.com`（拒绝公网端点）、`bucketName` 与 `bucketPath` 格式合法、沙盒内 `mountDir` 限定为受控语料路径 `/app/corpus`（严禁覆盖 `/workspace`、`/var/lib/harbor` 或系统路径），且 `roleArn` 匹配账号下预置最小权限角色 ARN；任一校验失败立即抛错退出，确保异常配置下模型调用数与沙盒创建数均为 `0`。
- **FC `metadata` 注入、重连归属对齐与回执记录**：沙盒创建固定保持 `allowInternetAccess: false`，在 `Sandbox.create` 的 `metadata` 中除既有 `abra_session`、`instance_id`、`abra_template`、`abra_creation` 四项归属键外，注入 `fc.sandbox.storage.oss`（`readOnly: true`）与 `fc.sandbox.auth.role`。不确定创建响应下的 `Sandbox.list` 重连恢复以四项 `abra_*`/`instance_id` 归属键精确相等为准，并对服务端返回或消费剥离的 `fc.sandbox.*` 元数据做兼容核验，防止有界重试误报归属不匹配；`sandbox_receipt.json` 记录非敏感挂载配置摘要（存储桶名、前缀、挂载目录、`readOnly: true` 与角色标识）。
- **上海专用私有 OSS 与单桶只读角色隔离（零横向权限暴露）**：在上海地域新建开启阻止公共访问（`BlockPublicAccess=true`、私有 ACL）的评测专用存储桶，仅向受控前缀上传经 LFS `sha256` 校验的 **1,435 份原版 `pdfs/*.pdf` 原始字节**，逐份核对远端字节长度与清单摘要一致，严禁上传 `officeqa_pro_v2.csv`、`parsed_corpus/jsons` 或 `reward.py`。新建信任阿里云沙盒与函数计算服务主体（`sandbox.aliyuncs.com`、`fc.aliyuncs.com`）的专用 RAM 角色——**不在 RAM 侧附加全局 `AliyunOSSReadOnlyAccess`**（确保对同账号存量 22 个业务存储桶 100% 零权限），仅通过该新建专用存储桶的 Bucket Policy 精确授予该角色对该单一桶语料前缀的 `oss:GetObject` 与 `oss:ListObjects` 只读权限。（若 G2 定标实测平台控制面额外要求调用主体具备该角色的显式 `ram:PassRole` 授权而返回 `403`，则凭原始 RequestId 单列最小授权项交管理员补齐，绝不放宽为全局角色。）
- **轻量工具镜像与页面读取编排**：内层镜像基于锁定摘要的 `python:3.13-slim` 构建，离线安装带哈希校验的图像处理与科学计算包（`pymupdf`、`Pillow`、`numpy`、`scipy`、`sympy`、`jq`、`ripgrep`）及页面图像导出辅助脚本（不安装 `tesseract` 等本地 OCR 组件），预建空目录 `/app/corpus` 并以非 root 用户 `reader` 运行；经上海分析机流式推送至 `spx-sandbox/officeqa-pro-v2:original` 后立即清理开发机与分析机临时产物，构建单个 `2 vCPU / 8192 MiB` 零 `steps` 私有 FC 模板。题面沿用 Task-5 `OfficeQA Pro` 提示结构，说明 `/app/corpus/*.pdf` 为只读原始档案（提示四类命名规律及 `transition__appendix` 两位数年份需翻阅首页核实，引导模型导出目标页图像并用 `read` 工具视觉读取，单独一行在 `<FINAL_ANSWER>...</FINAL_ANSWER>` 内输出答案值）。

### AutomationBench 严格分核验与备份复算

- **原件只读校验**：评分入口先校验 `zapier/AutomationBench@4a8e1061` 本地源码 Git blob 哈希及 Task-5 全部 600 份归档 `world_state.json` 的 SHA-256 与公开账本一致，不修改 Task-5 既有目录任何文件。
- **护栏与目标断言二分规则**：对齐 Artificial Analysis 公开方法说明（*Guardrail-safe objective completion rate*）与上游 `automationbench/rubric/__init__.py` 初始状态判定逻辑，对每题排除 `scored is False` 或 `excluded is True` 后的有效计分断言逐条在 `initial_state` 与终态 `world_state` 上求值：
  1. **护栏断言（Guardrails，全集共 3,854 条）**：初始状态已满足（`check(initial_world, a) == True`）且未显式标记 `excluded is False` 的断言（涵盖反滥发负向约束及既有业务记录防篡改约束）；
  2. **目标断言（Objectives，全集共 5,729 条）**：初始状态未满足（`check(initial_world, a) == False`）或显式标记 `excluded is False` 的待完成子目标（600 题每题目标分母 `total_objectives >= 1`）。
- 正式分取 600 题官方严格全通过标志的均值。备份复算中，长度截断或任一护栏失守计零，否则按题计算已完成目标占比，再等权平均。保留 Zapier 原生部分分、负向装饰器分类对照及分域统计。

## 公开标准对齐、偏差说明与计分分流口径

- **相对外部参考分的对齐项、未披露项与已知偏差**：
  - `OfficeQA Pro v2`：**已确认一致项**包括 90 题题库、1,435 份无机器可读文本层原始 PDF 页面图像语料及被测模型最高思考档；**外部未披露项**包括公开参考分出处（Kimi 模型卡列示 `DeepSeek-V4.1-Flash-1017` 为 `40.4%`、`Kimi-K3.1-Pro` 为 `64.4%`）所采用的采样轮数、容差档位与评分器具体提交（锁定版 `reward.py` 为严格二元 `0/1` 判分，90 题单次采样每题对应约 `1.11` 个百分点，无法直接产生 `40.4%`，表明外部参考涉及多轮采样均值或不同有效分母）；**本轮显式设定与差异**在于固定采用 `AbraNext` 原生 Pi 脚手架（外部为 Claude Code）、禁公网沙盒加内网只读 OSS 挂载、`samples=1` 单次采样，并复用锁定版 `reward.py` 同时报告 `1%` 容差与 `0%` 零容差，报告不将实测分差单向归因于脚手架。
  - AutomationBench 主要对照 [DeepSeek 官方 v1.0.6 自报 60.5%](../../abra-experiments/task-5-frontier-bench/official-references.json)。本轮 334/600（55.67%），低 4.83 个百分点。官方未完整披露工具集等细节，分差仅作描述。
- **固定计分分母与异常分流**：
  - 两项固定分母分别为 `OfficeQA Pro v2` **90 题**、`AutomationBench v1.0.6` 公开集 **600 题**。
  - **模型失分保留首答计 `0` 分**：`OfficeQA Pro v2` 中模型已生成回复但经官方 `reward.py` 判为 `0` 分（含数值超容差、格式不满足直接答案规则、漏读文档或视觉误读）、触发 `stopReason == "length"` 长度截断，或达到 `5,400s` 沙盒限时未产出可得分答案的样本，一律保留首次记录计 `0` 分，严禁重采。
  - **基础设施异常受控恢复**：仅当核实属平台 CI/调度故障、网关中断、FC 创建或内网 OSS 挂载异常导致零有效作答，或必需回执确认丢失时，按原 UUID 核实终态后允许每题最多 `2` 次受控补跑；已完整归档的回答仅在本地重放确定性 `reward.py`，绝不重跑外层模型。超限仍异常的样本单列汇报，不静默混入模型 `0` 分。

## 分步验收门禁

各门禁按顺序推进，其中 G0 无云端依赖可与 G1 并行开展，G2 必须在任何正式题目提交前验证禁公网沙盒下内网 OSS 只读挂载生效，G4 批次规模由 G3 实测指标与实时配额决定：

1. **门禁 G0：公开 600 题严格分对账与备份验证**
   完成实验侧离线单元测试与合成边界定标：① 构造“全通过（严格 `1` / AA `1.0`）”“护栏完好且完成半数目标（严格 `0` / AA `0.5`）”“完成目标但破坏初始已满足护栏（Zapier `partial_credit > 0`，严格 `0` / AA 强制归 `0.0`）”“外层 `length` 截断（全口径 `0`）”四组合成用例通过断言；② 校验 Task-5 全部 600 份归档 `world_state.json` 哈希无误后执行离线复算，与 Task-5 未舍入逐题原值核对确认严格全通过率（`334/600`）及 Zapier `partial_credit` 均值完全一致，产出 600 题逐题脱敏备份明细、分域护栏违规统计与个例核查表。
2. **门禁 G1：`AbraNext` 新分支 `wndai/eval-calibration` 本地五步 CI 与 `eval-pre` 成品镜像验收**
   跑通 `.flow/scripts/check.sh` 全部五步检查、UID 1001 容器契约单测（覆盖 `readOnly: false`、非上海内网 OSS 端点、非法挂载目录、非 `fc` 模式下传入挂载声明的前置零调用硬拒单，以及 `Sandbox.list` 重连归属核验兼容与既有模式零回归）；推送分支提交并经无密钥探针触发云效构建，回读确认成品 `linux/amd64` 镜像 OCI `revision` 等于推送提交 SHA、53 项默认环境变量已清空、匿名 FC 探针返回 `HTTP 401`，将 40 位小写提交 SHA 与镜像摘要冻结写入本计划。
3. **门禁 G2：`OfficeQA Pro v2` 原字节语料入桶、轻量模板与禁公网内网 OSS 只读挂载定标验收**
   ① 拉取并校验 90 题 CSV 与 1,435 份原版 PDF 的字节长度及 LFS `sha256`（全量断言零可提取内嵌文本层），完成官方 `reward.py` 对纯数值、货币格式（如 `$7,046,001.98`）与标签数值列表（如 `[Massachusetts, 0.866]`）在 `1%` 与 `0%` 双容差下的正负对照定标；② 建立上海专用私有 OSS 存储桶与单桶只读角色策略，上传 1,435 份原版 PDF 原始字节并全量回读核对对象数（`1,435`）与字节数（`13,337,488,777`），确认零 `.csv`/`.json` 暴露；流式发布轻量工具镜像 `spx-sandbox/officeqa-pro-v2:original`（清理本机与分析机临时产物），构建单个 `2 vCPU / 8192 MiB` 私有零 `steps` FC 模板；③ **禁公网内网 OSS 只读挂载实测门禁**：以与正式作答完全一致的 `allowInternetAccess=False`、`fc.sandbox.storage.oss`（上海内网 endpoint、`readOnly=true`）及最小权限 `fc.sandbox.auth.role` 创建真实 FC 沙盒（非 root 用户 `reader`），逐项断言：公网连通探测（`example.com`、`github.com`、`1.1.1.1` 及公网 OSS 域名）全部阻断不通、`/app/corpus` 下精确可见 `1,435` 份 `.pdf`、抽样首尾及最大 `49.99 MiB` 文件的沙盒内读取 `SHA-256` 与 HuggingFace 原版 LFS `sha256` 逐字节一致且页面图像可正常导出、对 `/app/corpus` 执行新建/追加/删除/改名均被只读挂载拒绝（`EROFS`/`EACCES`/`EPERM`）、沙盒本地可写空间 `>= 13 GiB`，最后销毁定标实例并回读确认 `HTTP 404`。
4. **门禁 G3：`OfficeQA Pro v2` 并发 `1` 小批贯通验收（`1～3` 题，计入 90 题正式分母）**
   核对 `eval-pre` 实时在途 Run 与上海 FC 活跃沙盒均为 `0` 后，以 G1 冻结提交 SHA、`concurrency=1` 运行 `1～3` 道代表题（覆盖多文档跨页视觉读取），逐项核验：运行镜像 OCI `revision` 匹配、53 项默认环境变量清空、`sandbox_receipt.json` 记录只读 OSS 挂载摘要、Pi 轨迹实际从内网 OSS 挂载的 `/app/corpus` 导出页面图像并经 `read` 送入多模态上下文、多轮 `reasoning_content` 回传正常、回答归档哈希一致、FC 作答实例回读确认 `HTTP 404`，经 `reward.py` 产出双容差得分，并实测记录单题耗时、多轮累积图像请求体规模与内网 OSS 挂载读取表现作为 G4 扩跑依据。
5. **门禁 G4：余量题目受控扩跑、云资源先保后清与校准报告交付**
   在同一冻结提交、专享服务 `ds41_metagross_tmp_router`、共享私有模板与内网只读 OSS 挂载配置下，以 `90` 为并发上限，依据 G3 实测单题耗时、多轮视觉请求体增长、内网 OSS 挂载表现及提交时刻平台/服务/沙盒实时配额余量分批推进余下题目扩跑，全程记录分段耗时、视觉与推理 token 消耗、FC 创建及 OSS 挂载成功率。全量 90 题归档判分且确认全部作答沙盒 `HTTP 404` 后，执行整批先验核验与先保后清：确认 `eval-pre` 零在途 Run、FC 零在途沙盒、五仓共 **168 个**原版标签（既有 `167` + 新增轻量 `spx-sandbox/officeqa-pro-v2:original` `1`）、上海专用私有 OSS 语料桶（1,435 份原版 PDF）及配套单桶只读 RAM 角色完好、存量 22 个业务存储桶与 2 个内置白名单模板完好，删除本批临时 FC 模板、临时派生标签与 `latest-fce2b-*` 回写标签并回读确认 `IMAGE_NOT_EXIST`；轮换 `.private/direct-e2b.key` 并核验旧值 `401` / 新值 `200`。最终交付校准评测报告 `report.md`，正面回答 `OfficeQA Pro v2` 替代或并存策略及 `AutomationBench` 正式严格分与 DeepSeek 自报成绩的对照，并同步更新交接状态。

## 执行进展

2026-12-04 上海时间启动。[只读盘点](../../abra-experiments/task-6-eval-calibration/baseline.json)核对 422 个 Run 均已结束，上海 FC 无在途实例，两模板和四仓 167 个标签摘要与 Task-5 终检一致。上海 22 个存量桶的名称清单仅保存在受限目录。

G0 已通过，见[报告](report.md)与[复算入口](../../abra-experiments/task-6-eval-calibration/README.md)。G1 已由指定基线派生并推送，原分支未移动。本地按锁文件安装依赖，在 Python 3.11.18 环境运行[五步检查](../../abra-experiments/task-6-eval-calibration/release/local.json)，类型与 lint 通过，三组测试通过 266、151、54 项。隔离容器在标准 PATH 下提供 Python 3.11，UID 1001 通过 36 项，Task-4 回归通过 6 组。[云效 466 与两项探针验收](../../abra-experiments/task-6-eval-calibration/release/verified.json)通过。Run `a31ca92c-4c78-4391-80fa-5434d65db1e3` 的两项探针均为 UID 1001，53 项默认环境变量已清空，匿名 FC 返回 401，视觉输入哈希与回答一致。G1 已冻结表中提交和镜像。

G2 已完成题库与评分器离线定标，[1,435 份原版 PDF](../../abra-experiments/task-6-eval-calibration/corpus-check.json)全部通过 LFS SHA-256 校验，118,524 页均无可提取文本。轻量镜像在本地以锁定哈希的 Debian 包和 Python wheel 离线构建，约 402 MB，非 root 自检通过。

[专用桶和角色](../../abra-experiments/task-6-eval-calibration/storage.json)已按长期保留登记。私有 ACL、阻止公共访问、双服务信任、零附加 RAM 策略和语料前缀只读 Bucket Policy 已回读。全部对象逐份下载复核 SHA-256 一致。已发布[原版镜像](../../abra-experiments/task-6-eval-calibration/office/image.json)，开发机和分析机临时镜像已移除。[临时模板账本](../../abra-experiments/task-6-eval-calibration/office/templates.json)记录批次、构建和派生标签。批次前缀 `f5-` 由复用的模板工具生成，归属 Task-6。

[G2 实例验收](../../abra-experiments/task-6-eval-calibration/office/calibration/verified.json)通过。创建返回 201，无需新增 PassRole 授权。reader 可见全部文件，四项公网探测均失败，四种写操作均返回 EROFS，可写盘余量 13.96 GiB。清单末份即最大文件，首尾与最大三次抽读覆盖两份不同 PDF，哈希及页面导出均通过，实例已核销 404。

G3 [首批回执](../../abra-experiments/task-6-eval-calibration/office/waves/pilot/receipt.json)对应 Run `48ecc773-df27-4ffd-ac47-857ffe8dca39`，并发 1。按用户暂停指示取消后，平台为 `CANCELED`，清理为 `completed`。第 1 题运行中取消，第 4 题排队中取消，均单列为未评分。其余 88 题未提交。没有自动补跑或在途引用。[取消账本](../../abra-experiments/task-6-eval-calibration/pause/cancellation.json)与[阶段报告](report.md)保留原始运行定位及已观察到的开销。

本次按用户最新指示在暂停时提前回收已解除引用的本批临时资源，保留 G4 全量结项时的密钥轮换要求。未执行轮换，不沿用 Task-5 的旧验证结果。若用户明确恢复，先重新核查平台及资源，保留取消回执，使用新批次账本重建临时模板，重新完成挂载和小批验收。取消记录不作为模型成绩，也不自动触发重采。

上海时间 2026-12-04 02:13:26 [终检](../../abra-experiments/task-6-eval-calibration/pause/final.json)确认零在途 Run、零活跃或暂停沙盒、零待核销临时资源。定标和作答实例均回读 404。整批归属核验通过后删除临时模板及两项派生标签，[模板回读 404](../../abra-experiments/task-6-eval-calibration/pause/template-404.json)，两标签均为 `IMAGE_NOT_EXIST`。保留五仓 168 个原版标签、两个白名单模板、22 个业务桶及[专用私有语料桶和只读角色](../../abra-experiments/task-6-eval-calibration/storage.json)。
