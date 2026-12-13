# Task-13 初始调研（历史方案）

> 当前需求见 [brief](../brief.md)，技术依据见[本版调研](survey-round3.md)。下文的选型、预算和配比仅供追溯。

## 第一部分：已确认项目需求与边界条件（需求方输入事实基线）

> **说明**：本部分记录已明确锁定的业务背景、运行底座与职责边界，作为制定设计与执行方案的客观基线。

### 1.1 任务背景与核心目标

* **训练目标**：基于 `Kimi-K3.1-Pro` 基座训练专业领域模型，需配套准备通用领域数据进行合版 SFT（监督微调）以防止通用能力发生灾难性遗忘，并建立轻量化、高区分度的通用能力评测集。
* **核心诉求**：
  1. 审计现有评测基线的能力覆盖缺口，补齐未饱和、代表性强、题量精简且支持官方标准判分的通用基准。
  2. 规划生态来源多元的高质量通用训练母题（Query）与配套验证环境；通用池有效监督输出（`loss_mask=1`）预算设定为 **`150M–200M` Tokens 弹性区间（以约 `160M` 为规划基准，边跑边监控，不硬卡绝对条数或上限）**。
  3. **极简高可执行约束**：拒绝摊大盘子，不搞人工拆改提示词、复杂启发式过滤或机械合成补丁数据，只选头部精品开源项目源。
* **职责终点边界**：当前任务严格到**确定通用评测集**及**采集清洗交付干净的结构化 JSONL 轨迹包**为止；下游模型专用分词转码、训练超参、量化与部署细节由训练团队统一负责，不在本方案范围内。

### 1.2 业务场景与基础条件已知事实

* **专业侧背景**：专业领域训练数据达十亿（`B`）Token 量级（轨迹最长可达 `400K` 上下文），主要为各自带定制 `system prompt` 与 `tools` 的英文 Agentic 交互轨迹（纯闭卷任务不传 `tools`）；实际应用场景偶有中文或其他语种输入，且存在常规读图（多模态视觉输入）需求。
* **微调与交付方式**：采用满上下文 **LoRA** 训练；短期内无强化学习（RL）计划，**以 SFT 结果直接交付**；线上推理预计不开放思考强度调节开关。
* **轨迹生产方式**：**彻底丢弃开源数据集自带的现成静态回复**，统一调用综合能力超越 `Kimi-K3.1-Pro` 且能获取完整思维链（CoT）的外部强 Teacher 模型，**全程锁死最高思考强度**重新刷取轨迹，采集清洗为标准结构化 JSONL 移交下游。
* **两套运行底座与容器生命周期事实**：
  1. **无状态高并发 API 底座**（`tools=[]`，闭卷代码题配套本地无网判题沙箱）。
  2. **类 `Harbor` 的 DinD（Docker-in-Docker）容器化 Agent 底座**：每个 rollout 会话均运行在**独立的外层沙盒 Pod** 中，单次会话仅拉取当前题目所需的单个内层镜像并在同一内层容器内复用完成 `pi agent` 交互与自闭环测试判分；任务结束时主动清理内层容器，剩余镜像层与缓存随外层 Pod 销毁自动清空，**不存在跨任务镜像累积，无需设计额外的镜像定期清理机制**。单 Pod 本地临时盘 `overlay` 初始可用空间约为 **`21 GiB`**（总 `30 GiB`），不在外部维护跨容器有状态服务。
* **配套清洗与判分服务**：调用 **`deepseek-v4.1-flash-1017`**（原生多模态、`1M` 上下文窗口、高并发），仅用于开放对话母题预筛、官方标准采用 LLM Judge 的基准判分及刷轨后的轨迹软缺陷终审。

### 1.3 现有通用评测基线（已固化保留的 7 项）

团队已在 5 个通用维度跑通并固化了以下 7 项评测基准：

* **Math**：`ArXivMath`、`MathArena Apex`
* **Knowledge & Reasoning**：`HLE-Diamond`、`AA-OmniScience Public`
* **Coding**：`DeepSWE v1.1`
* **Search**：`OfficeQA Pro v1`
* **General Agent**：`AutomationBench v1.0.6`

---

## 第二部分：方案制定规则与工程原则（设计准则层）

### 规则 1：单数据集准入门槛——“具备官方/确定性验真抓手 + DinD 内层容器自闭环”

所有训练母题源与新增评测集必须同时满足**判分端**与**环境端**两项硬门槛：

1. **判分端：拒绝无验证抓手的裸静态数据，全面复用官方判分程序**：
   * **客观收敛型任务**（代码、数理、科学简答、视觉图表/文档问答、深度检索）：必须自带**标准答案（Ground Truth）、官方评分量表（Rubric）或官方单元测试套件**，禁入仅含教师长文本回复却无独立标答的蒸馏库。
   * **硬约束生成任务**（硬指令遵循 IF、多格式结构化 Schema 输出、办公工具状态机交互）：无需固定参考文本，但必须自带**确定性校验程序**（官方 Python 规则校验器、语法/Schema 解析器或容器内状态机最终状态断言）。
   * **纯开放对话与写作任务**（严控极小比例，仅取单轮高信息熵人类真实提问以兜底自然交互文风，规避多轮静态日志重刷导致的上下文错位）：通过确定性底线规则（非空、无截断、提问与回复语种一致）配合 `deepseek-v4.1-flash-1017` 质量审计把关。
2. **环境端：统一收敛为“DinD 内层容器自闭环”，单镜像体积适配单 Pod `21 GiB` 可用空间**：
   * **按仓库/按题预构建镜像的任务**（仓库级 SWE、系统终端排障）：官方必须配齐预构建 Docker 镜像或标准 `Harbor` 任务构建目录及测试脚本（单镜像解压及运行期写层实占均在 `1–8 GiB` 以内，天然适配单会话独立外层 Pod 的 `21 GiB` 可用空间），禁入需人工逐题修环境的半成品题库。
   * **全集共用模拟环境或离线检索库的任务**（办公工具状态机、离线多跳深搜）：直接封装为**全集共享的单个轻量化内层镜像**——办公状态机服务直接在内层容器本机回环地址启动闭环交互（整镜像约 `2.5 GiB`）；离线压缩语料与 BM25 索引直接内置于单镜像内按需直读（整镜像解压约 `6.0 GiB`），零外部挂载与跨容器通信依赖。

### 规则 2：全局复杂度收敛与评测轻量化原则——“宁缺毋滥，一缺一补，重型集固定抽样”

1. **训练源宁缺毋滥、多元生态交叉**：全案收敛在 **10 组精选训练数据源**（覆盖 UC Berkeley、Princeton、Harbor、AI2、NVIDIA、LMSYS、HuggingFaceM4 七大开源生态），直接拉取原始旗舰仓库；非核心或干净母题稀缺的类目绝不为凑配额而拼凑次级窄分布数据源。
2. **评测矩阵一缺一补、重型集抽样减负（共 12 项）**：保留现有 7 项基准；针对尚未覆盖的 **5 个核心通用缺口**（系统终端 Agent、多跳网页深搜、硬指令遵循、超长上下文、通用多模态），**每个缺口严格只补 1 个未饱和的社区标杆基准**（共新增 5 项；不再额外部署已饱和或沙箱沉重的闭卷竞赛代码集，工程代码与严密推理分别由 `DeepSWE v1.1`、`Terminal-Bench 2.1` 及数理科学基准把关）。对于原始题量偏大的重型基准（`MMMU-Pro`、`BrowseComp-Plus`、`AutomationBench v1.0.6`），预先固定随机种子一次性抽取 `120–300` 题固化为标准评测子集，后续直接按常规流程评测即可。官方标准判分采用 LLM Judge 的基准（`BrowseComp-Plus`、`AA-LCR v1.1`）统一调用 `deepseek-v4.1-flash-1017` 执行官方判分提示词。

### 规则 3：能力配比与弹性规模原则——“代码工程与数理科学双核护航（72%），纯开放严控（4%）”

围绕 Agentic 基座的核心能力防退化分配权重，拒绝硬卡条数或用开放水数据凑规模：

1. **代码工程（约 `40%`）与数理科学（约 `32%`）构成绝对双支柱（合占约 `72%`）**：桶 1（闭卷算法代码 + 多语言仓库 SWE + Linux 系统终端）维持第一权重但避免畸高；桶 2（高阶数学符号推导 + 无选项理工科开放简答）承接高密度逻辑推理权重。
2. **确定性格式约束适度护航，低优模块与纯开放对话极简兜底（合占约 `28%`）**：桶 4 中带代码/解析器校验的硬指令与五类结构化 Schema 占约 `12%`，**无标答的纯开放单轮对话严控在全盘约 `4%`**（仅维持自然语气）；桶 3（办公工具与离线深搜，约 `6%`）按稀缺干净母题池常规低采样随缘收取；桶 5（通用多模态图表/文档短答，约 `6%`）仅做读图防退化兜底。全盘 **约 `96%` 的训练轨迹具备单测、容器状态、解析器或精确标答验真**。
3. **弹性监控、内生长文与多语种顺带覆盖**：各桶规模均为弹性参考值，跑批时动态监控累计有效 Token 与分桶比例即可，紧俏源采出不足时自然收口，不强刷高采样次数；长上下文依靠多步 SWE/终端/深搜轨迹及桶 4 原生长文档抽取样本自然覆盖（监控全序列 `>64K` 样本占通用池总 Token 比例 $\ge 10\%$ 即可）；多语种依靠真实人类提问与指令集中的天然非英文分布顺带兜底。

### 规则 4：纯 SFT 题型干净原则（无后续 RL 时的防瞎猜与防偷懒设计）

* **训练集禁入纯多项选择题（MCQA）**：科学问答与多模态问答统一采用无选项开放简答题，避免模型在无后续 RL 校准时习得盲猜倾向而推高幻觉率。
* **不混入合成拒答模板集（Abstention SFT）**：避免模型习得“遇难则拒”的偷懒捷径，保持 `Kimi-K3.1-Pro` 原生知识置信度边界。

### 规则 5：`loss_mask=1` 有效预算口径、清洗防倒挂与保留式思考落盘

1. **按 `loss_mask=1` 核算有效输出规模**：标准 SFT 仅在 Assistant 输出（`reasoning_content`、`content`、`tool_calls`）计算损失，输入提示词、图像与环境返回均为 `loss_mask=0`。所有落盘统计均同时记录有效输出 Token 与全序列总 Token，方便下游按需等比例抽样。
2. **`deepseek-v4.1-flash-1017` 防能力倒挂红线**：仅用于开放母题预筛、**严格绑定原题标准答案或评分量表的语义等价核对**及轨迹软缺陷（段落级复读死循环、说教腔、隐式厂商痕迹）扫描；**严禁在无标答/无单测支撑下对强 Teacher 的数理代码输出做盲判**。
3. **多步轨迹完整保留历史思考链（对齐 Preserved Thinking）**：多步工具交互轨迹必须在落盘 JSON 中完整保留所有历史 Assistant 轮次的非空 `reasoning_content`，并确保每轮工具调用与环境返回严格成套闭合。

---

## 第三部分：完整评测、数据与刷轨交付实施方案

### 3.1 通用能力评测矩阵方案（保留现有 7 项 + 5 大缺口各补 1 项 = 共 12 项）

> **关于运行配置的重要说明**：下表最后一列记录的是各新增基准的**官方原生参考配置**（仅供对齐官方方法学参考，**并非硬性执行约束**）。实际开展评测时，上下文窗口、单轮最大生成长度、最大交互步数、采样温度与接口超时时间，均应根据待测模型的实际思考链长度与线上推理服务配置灵活设定。

| 评测维度 | 评测集（版本） | 状态 | 评测题量规模 | 运行底座与官方判分方式 | 官方参考配置（非硬约束，实际评测按需灵活调整） |
| ----- | ----- | ----- | ----- | ----- | ----- |
| **1. SWE & Terminal** | `DeepSWE v1.1` | 保留现有 | `113` 题（91 仓） | 类 `Harbor` 容器底座（按题镜像） | 沿用团队现有固化评测配置 |
| **1. SWE & Terminal** | `Terminal-Bench 2.1` | **新增（终端 Agent）** | **`89` 题** | 类 `Harbor` 容器底座（逐题镜像 + 容器内测试脚本） | `pass@1`；每题超时定义于 `task.toml`（官方跨度 `10 分钟至 3 小时+`，多数默认 `15 分钟`）；Harbor 默认交互上限 `200` 轮 |
| **2. Math** | `ArXivMath` | 保留现有 | 现有题库 | 纯 API + 符号判分 | 沿用团队现有固化评测配置 |
| **2. Math** | `MathArena Apex` | 保留现有 | 现有题库 | 纯 API + 答案判分 | 沿用团队现有固化评测配置 |
| **3. Knowledge & Reasoning** | `HLE-Diamond` | 保留现有 | 现有题库 | 纯 API + 闭卷判分 | 沿用团队现有固化评测配置 |
| **3. Knowledge & Reasoning** | `AA-OmniScience Public` | 保留现有 | 现有题库 | 纯 API + 奖惩计分 | 沿用团队现有固化评测配置 |
| **4. Search & QA** | `OfficeQA Pro v1` | 保留现有 | 现有题库（`133` 题） | 现有报表评测环境 | 沿用团队现有固化评测配置 |
| **4. Search & QA** | `Tevatron/browsecomp-plus` | **新增（多跳网页深搜）** | **`150` 题**（原 830 题固定种子抽样） | 类 `Harbor` 共享单镜像（内置全量 BM25）+ 官方 Judge Prompt | `pass@1`；每步 `search` 返回 Top-5 结果并支持按文档 ID 查阅全文；官方对长思考模型推荐单次生成上限 `40,000` Tokens；Judge 调 `v4.1-flash-1017`（`temperature=0`） |
| **5. General Agent** | `AutomationBench v1.0.6` | 保留现有（轻量化） | **`120` 题**（原 600 题按 6 领域各固定抽 20 题） | 现有工作流评测环境 | 沿用团队现有固化评测配置 |
| **6. Instruction Following** | `allenai/IFBench_test` | **新增（硬指令遵循）** | **`300` 题**（58 类约束） | 纯 API (`tools=[]`) + 官方 `ifbench` 纯代码判分 | `pass@1`；官方默认 `temperature=0`；**判分前须剥离思考链，仅将最终回复正文传入判分器**；同时记录官方主指标 `Loose Accuracy` 与 `Strict Accuracy` |
| **7. Long Context** | `ArtificialAnalysis/AA-LCR`（`v1.1`） | **新增（超长上下文）** | **`100` 题**（30 组文档） | 纯 API (`tools=[]`) + 官方 `v1.1` Judge Prompt | `pass@1`；单题文档均值约 `100K` Tokens（须按元数据指定文件名顺序完整拼接，**严禁截断输入**）；官方对思考模型放开至最大生成上限；Judge 调 `v4.1-flash-1017`（`temperature=0`） |
| **8. General Multimodal** | `MMMU-Pro (Vision-only)` | **新增（通用多模态）** | **`300` 题**（原 1,730 题按 30 学科各固定抽 10 题） | 纯 VLM API + 官方选项提取判分 | `pass@1`；输入图像保持**原始高分辨率不压缩**；采用官方 10 选项（`A–J`）CoT 提示词提取最终选项判分 |

#### 新增 5 项评测集官方数据源与落地注意事项

1. **`Terminal-Bench 2.1`**：
   * **官方任务主仓与镜像仓（`89` 题）**：GitHub 主仓 [`https://github.com/harbor-framework/terminal-bench-2-1`](https://github.com/harbor-framework/terminal-bench-2-1)、HuggingFace 镜像仓 [`https://huggingface.co/datasets/harborframework/terminal-bench-2.1`](https://huggingface.co/datasets/harborframework/terminal-bench-2.1) 及配套评测框架 [`https://github.com/laude-institute/harbor`](https://github.com/laude-institute/harbor)。注意任务配置文件名为 `task.toml`。
2. **`Tevatron/browsecomp-plus`（固定抽取 `150` 题子集）**：
   * **评测题库（原 `830` 题，用官方仓库自带脚本与密钥解密明文后，固定随机种子均匀抽取 `150` 题作为评测集）**：[`https://huggingface.co/datasets/Tevatron/browsecomp-plus`](https://huggingface.co/datasets/Tevatron/browsecomp-plus)
   * **10 万篇离线网页语料（`1.76 GB`，全量保留不删减以维持原始检索难度）**：[`https://huggingface.co/datasets/Tevatron/browsecomp-plus-corpus`](https://huggingface.co/datasets/Tevatron/browsecomp-plus-corpus)
   * **预构建检索索引（仅拉取 `bm25/` 子目录，约 `2.13 GB`，全量保留）**：[`https://huggingface.co/datasets/Tevatron/browsecomp-plus-indexes`](https://huggingface.co/datasets/Tevatron/browsecomp-plus-indexes)
   * **官方评测与判分仓库**：[`https://github.com/texttron/BrowseComp-Plus`](https://github.com/texttron/BrowseComp-Plus)（复用官方评估脚本的判分提示词，底层判分模型替换为 `deepseek-v4.1-flash-1017`）。
3. **`allenai/IFBench_test`**：
   * **300 道测试题**：[`https://huggingface.co/datasets/allenai/IFBench_test`](https://huggingface.co/datasets/allenai/IFBench_test)
   * **官方纯代码判分库**：[`https://github.com/allenai/IFBench`](https://github.com/allenai/IFBench)（官方脚本单次运行同时输出 `Loose` 与 `Strict` 两套准确率，均予以落盘记录）。
4. **`ArtificialAnalysis/AA-LCR`（`v1.1`）**：
   * **100 道题元数据、`v1.1` 标答、30 组提取文本包与官方判分提示词**：[`https://huggingface.co/datasets/ArtificialAnalysis/AA-LCR`](https://huggingface.co/datasets/ArtificialAnalysis/AA-LCR)。注意该仓库中题目元数据表与提取后的文档正文压缩包分离存放，评测准备时需同步下载正文包，并**严格按元数据表指定的文件名顺序拼接每道题对应的文档全文**（打乱拼接顺序会影响评测得分），再调用 `deepseek-v4.1-flash-1017` 运行官方 `v1.1` Judge System Prompt。
5. **`MMMU-Pro (Vision-only)`（固定抽取 `300` 题子集）**：
   * **纯图像渲染题库（从 `vision` 子集 `test` 切分的 `1,730` 题中，按 30 个学科各固定随机种子抽取 `10` 题作为 `300` 题评测集）**：[`https://huggingface.co/datasets/MMMU/MMMU_Pro`](https://huggingface.co/datasets/MMMU/MMMU_Pro)。

---

### 3.2 通用 SFT 训练集配比与选型方案（弹性参考 `~160M` `loss_mask=1` / 5 大能力桶 / 2 套底座）

#### 3.2.1 两套极简运行底座与弹性预算总览

全案训练轨迹采集完全复用 **2 套标准运行底座**，总规模以 **`~160M` 有效输出 Tokens（`150M–200M` 弹性区间）** 为参考锚点，跑批过程中监控累计有效 Token 数与分桶比例，**不硬卡固定采集条数**：

1. **无状态高并发 API 批处理器（`tools=[]`，占有效输出约 `69%` / `~110M`）**：覆盖纯闭卷算法代码（采集后送本地无网沙箱跑单测）、高阶数学与开放科学简答、硬指令与五类结构化 Schema、极少量单轮开放写作及多模态图表/文档问答。
2. **类 `Harbor` DinD 容器化 Agent 底座（内层容器 `pi agent` 自闭环，占有效输出约 `31%` / `~50M`）**：每次 rollout 在独立外层沙盒 Pod 中拉起对应内层容器完成交互与原地测试判分：
   * **按仓/逐题预构建镜像（约 `25%` / `~40M`）**：多语言仓库 SWE（`SWE-smith`）与 Linux 系统终端（`UltraTerminal`）。
   * **全集共享单镜像（约 `6%` / `~10M`）**：办公工具状态机（`workplace_assistant`，共享约 `2.5 GiB` 轻量镜像）与离线异构深搜（`dr-tulu2`，共享约 `6.0 GiB` 内置语料与索引镜像）。

| 桶编号与通用能力模块 | 参考 `loss_mask=1` 规模（参考占比） | 预估全序列落盘规模 | 采样策略与弹性监控要求 | 运行底座与镜像形态 | 精选开源旗舰数据源（共 10 组任务源） |
| ----- | ----- | ----- | ----- | ----- | ----- |
| **桶 1：代码、仓库 SWE 与系统终端（第一支柱）** | **约 `65M`** (~40%) | 约 `170M` | 闭卷代码约 `25M` + 仓库 SWE 约 `30M` + 终端约 `10M`（`cyber` 封顶 `200` 条，终端随缘采出不硬凑） | 无状态 API + 本地单测 / 类 `Harbor`（按仓或逐题镜像） | `agentica-org/DeepCoder-Preview-Dataset` + `SWE-bench/SWE-smith-{py,go,rs,js,cpp,java}` + `harness-hub/UltraTerminal` |
| **桶 2：闭卷数理与开放科学推理（第二支柱）** | **约 `50M`** (~32%) | 约 `55M` | 高阶数学约 `32M` + 开放科学简答约 `18M`（母题池超 22 万道，按累计 Token 达标自然停机） | 无状态 API (`tools=[]`) | `zwhe99/DeepMath-103K` (难度 $\ge 5$) + `nvidia/Nemotron-RL-Science-v1` (`so_openq` 纯简答) |
| **桶 3：通用办公 Agent 与离线多跳深搜（宁缺毋滥）** | **约 `10M`** (~6%) | 约 `38M` | 办公工具约 `5M` + 离线深搜约 `5M`（干净母题池小，常规采样采出多少算多少） | 类 `Harbor`（两类任务各共用 1 个共享单镜像） | `nvidia/Nemotron-RL-agent-workplace_assistant` + `allenai/dr-tulu2-{web,finance,science}` |
| **桶 4：硬指令、五类 Schema 与极少量单轮写作** | **约 `25M`** (~16%) | 约 `36M` | **代码校验硬指令与五类 Schema 约 `19M` (~12%)**；**纯开放单轮对话严控约 `6M` (~4%)** | 无状态 API (`tools=[]`) | `Nemotron-RL-instruction_following` + `allenai/IF_multi_constraints_upto5` + `Structured-Outputs-v2` + `lmarena-ai/arena-human-preference-140k` |
| **桶 5：通用多模态图表/文档识读（极简兜底）** | **约 `10M`** (~6%) | 约 `22M` | 抽取约 `5,000` 张唯一图像的首轮短问答，达标或刷完即止 | 无状态 VLM API (`tools=[]`) | `HuggingFaceM4/FineVision`（`docvqa` / `chartqa` / `infographic_vqa` / `textvqa`） |
| **通用池弹性参考合计** | **约 `160M`** (100%) | **约 `321M`** | **全盘约 `96%` 具备确定性程序或精确标答验真，按累计 Token 与比例动态收口** | **2 套标准运行底座** | **覆盖七大一线开源团队项目源** |

#### 3.2.2 各分桶数据源详情、容器/验真要求与参考刷轨策略

> **刷轨生成上限统一原则**：由于外部强 Teacher 全程开启最高思考强度（长 CoT），所有刷轨请求的单轮最大生成长度与超时时间均应给足充裕余量（如单轮生成上限建议设在 `32K–64K` 区间，避免长思考或大段结构化输出被硬截断造成废片），正常短回复由模型自然结束即可。

1. **桶 1：代码、仓库 SWE 与系统终端（参考约 `65M` / `~40%`）**
   * **1A. 闭卷高难算法代码（参考约 `25M`，`tools=[]`）**：
     * **数据源**：[`https://huggingface.co/datasets/agentica-org/DeepCoder-Preview-Dataset`](https://huggingface.co/datasets/agentica-org/DeepCoder-Preview-Dataset)（分别拉取 `primeintellect`、`taco`、`lcbv5` 三个独立子集的训练集，合计 `24,651` 道母题，跳过 `codeforces` 子集与测试集）。
     * **沙箱验真要求**：建议低采样（如 `pass@2`）；由于库内混合了标准输入输出（`stdin/stdout`）与指定函数入口两类题目，本地无网单测沙箱需同时兼容这两类测试点的执行与限时内存保护，100% 通过全部测试点方可入库。
   * **1B. 多语言代码仓库 SWE（参考约 `30M`，类 `Harbor` 按仓镜像）**：
     * **数据源**：Princeton 官方 6 个分语言独立仓（总母题池达 **`83,100+` 道**，配套公开预构建 Docker 镜像）：Python 主仓 [`https://huggingface.co/datasets/SWE-bench/SWE-smith-py`](https://huggingface.co/datasets/SWE-bench/SWE-smith-py)（约占本项配额一半），以及多语言分仓 [`SWE-bench/SWE-smith-go`](https://huggingface.co/datasets/SWE-bench/SWE-smith-go)、[`SWE-bench/SWE-smith-rs`](https://huggingface.co/datasets/SWE-bench/SWE-smith-rs)、[`SWE-bench/SWE-smith-js`](https://huggingface.co/datasets/SWE-bench/SWE-smith-js)、[`SWE-bench/SWE-smith-cpp`](https://huggingface.co/datasets/SWE-bench/SWE-smith-cpp)、[`SWE-bench/SWE-smith-java`](https://huggingface.co/datasets/SWE-bench/SWE-smith-java)（合占另一半）。
     * **容器初始化防作弊与判分要求**：由于 `SWE-smith` 镜像为同仓库多题共享，且数据集补丁字段记录的是构造故障的破坏补丁，内层容器启动后、Agent 介入前**必须完成两步初始化**：① 检出当前题目对应的故障分支/实例状态；② **彻底清理或抹平容器内的 Git 提交历史与远端仓库信息**，防止模型通过查看最近一次提交差异直接读取故障注入代码作弊。交互结束后按 `SWE-smith` 官方评测流程重置测试文件并断言目标测试全过且既有测试零回归（建议全轨迹上下文放开至 `200K`）。
   * **1C. Linux 系统终端排障与 CLI 处理（参考约 `10M`，类 `Harbor` 逐题镜像）**：
     * **数据源**：[`https://huggingface.co/datasets/harness-hub/UltraTerminal`](https://huggingface.co/datasets/harness-hub/UltraTerminal)（仅拉取 `knowledge_work`、`hard`、`cyber` 三个切分，整类排除 `coding` 切分）及配套任务目录仓库 [`https://huggingface.co/datasets/harness-hub/harness-adapters`](https://huggingface.co/datasets/harness-hub/harness-adapters)。
     * **容器拉取与采样要求**：主仓仅存放题目元数据与路径指针，启动容器前需从关联的 `harness-adapters` 仓库同步对应题目的 `Harbor` 任务目录（含镜像构建文件、`task.toml` 与测试脚本）。**硬性限制 `cyber` 类最终入库条数不超过 `200` 条**（防权限策略题过拟合），优先采样 `knowledge_work` 与 `hard` 准入题目（常规 `pass@2–3`，随缘采出自然收口，绝不为凑数放宽 `cyber` 上限）。
2. **桶 2：闭卷数理与开放科学推理（参考约 `50M` / `~32%`）**
   * **2A. 高阶数学推导（参考约 `32M`，`tools=[]`）**：
     * **数据源**：[`https://huggingface.co/datasets/zwhe99/DeepMath-103K`](https://huggingface.co/datasets/zwhe99/DeepMath-103K)（筛选难度分 $\ge 5.0$ 且标答非空的题目，可用池超 `75,000` 道）。
     * **验真要求**：建议 `pass@2`；提取最终答案通过 `math-verify` / SymPy 做符号等价校验。
   * **2B. 跨学科开放科学简答（参考约 `18M`，`tools=[]`）**：
     * **数据源**：[`https://huggingface.co/datasets/nvidia/Nemotron-RL-Science-v1`](https://huggingface.co/datasets/nvidia/Nemotron-RL-Science-v1)（加载 **`so_openq` 切分，共 `151,142` 道**纯无选项理工科开放推理简答题，零选择题）。
     * **验真要求**：建议 `pass@2`；调用 `deepseek-v4.1-flash-1017` 严格对照原题校准标答做语义等价与推理结论一致性核验。
3. **桶 3：通用办公 Agent 与离线多跳深搜（参考约 `10M` / `~6%`）**
   * **3A. 日常办公多工具调用（参考约 `5M`，共用 1 个 `nemo-gym` 内层镜像）**：
     * **数据源**：[`https://huggingface.co/datasets/nvidia/Nemotron-RL-agent-workplace_assistant`](https://huggingface.co/datasets/nvidia/Nemotron-RL-agent-workplace_assistant)（合并训练集与验证集共 `1,805` 行并按首轮用户指令去重，覆盖邮件、日历、项目、CRM、报表五类业务工具；配套环境见 [`https://github.com/NVIDIA-NeMo/Gym`](https://github.com/NVIDIA-NeMo/Gym)）。
     * **容器与验真要求**：仅向模型暴露原题定义的办公工具集（**禁用通用命令行与文件读写工具**），给足多步长思考容器总超时时间；交互结束后请求容器本机 `nemo-gym` 校验接口断言数据库最终状态达标。
   * **3B. 离线异构网页、财报与文献深搜（参考约 `5M`，共用 1 个离线检索内层镜像）**：
     * **数据源（共 `1,331` 道母题，语料与索引压缩态共 `3.74 GB`）**：[`https://huggingface.co/datasets/allenai/dr-tulu2-web`](https://huggingface.co/datasets/allenai/dr-tulu2-web)（`1,131` 题）、[`https://huggingface.co/datasets/allenai/dr-tulu2-finance`](https://huggingface.co/datasets/allenai/dr-tulu2-finance)（`100` 题）、[`https://huggingface.co/datasets/allenai/dr-tulu2-science`](https://huggingface.co/datasets/allenai/dr-tulu2-science)（`100` 题，带加权评分量表）。
     * **容器内存保护与验真要求**：共享内层镜像需为 Lucene 检索分配充足的 JVM 堆内存（如 `1 GiB`），并在按文档 ID 查阅 `2.58 GB` 网页 Parquet 语料时采用按需单条过滤读取，禁止将整张语料表一次性读入容器内存引发 OOM。适度放宽采样（如 `pass@3–4`），由 `deepseek-v4.1-flash-1017` 对照 `web`/`finance` 标答判等价、对 `science` 按加权评分量表断言得分 $\ge 0.8$ 入库。
4. **桶 4：硬指令遵循、多格式结构化与极少量单轮写作（参考约 `25M` / `~16%`）**
   * **4A. 多元硬指令与五类结构化 Schema（参考约 `19M` / `~12%`，`tools=[]`）**：
     * **数据源**：
       * 经典硬指令：[`https://huggingface.co/datasets/nvidia/Nemotron-RL-instruction_following`](https://huggingface.co/datasets/nvidia/Nemotron-RL-instruction_following)（原始池 `17,616` 条）
       * AI2 多约束硬指令：[`https://huggingface.co/datasets/allenai/IF_multi_constraints_upto5`](https://huggingface.co/datasets/allenai/IF_multi_constraints_upto5)（原始池 `95,000+` 条，与 `IFBench_test` 测试约束零交集）
       * 五类结构化输出：[`https://huggingface.co/datasets/nvidia/Nemotron-RL-Instruction-Following-Structured-Outputs-v2`](https://huggingface.co/datasets/nvidia/Nemotron-RL-Instruction-Following-Structured-Outputs-v2)（全库 `62,700+` 条，仅筛选不带工具定义的纯闭卷样本，覆盖 JSON / YAML / XML / TOML / CSV 生成、转换与长文档抽取，优先保留一批 `32K–128K` 长文档输入题以补充无工具长上下文样本）。
     * **校验器依赖与验真要求**：注意 `IF_multi_constraints_upto5` 使用的 29 类训练约束不包含在独立 `ifbench` PyPI 包中，验真时须直接引入 AI2 官方 [`allenai/open-instruct`](https://github.com/allenai/open-instruct) 仓库中的 `IFEvalG` 指令校验模块；`Structured-Outputs-v2` 需预留更宽裕的单轮生成上限以容纳长思考加完整结构化文本。**全部样本必须剥离思考链后，仅对最终回复正文运行规则校验器与对应格式 Schema 解析器**，100% 通过入库。
   * **4B. 极少量单轮真实人类开放写作与对话（参考约 `6M` / 严控 `~4%`，`tools=[]`）**：
     * **数据源**：[`https://huggingface.co/datasets/lmarena-ai/arena-human-preference-140k`](https://huggingface.co/datasets/lmarena-ai/arena-human-preference-140k)（原始会话 `135,634` 条，仅抽大约三四千条高质量首轮人类提问兜底日常自然语气）。
     * **验真要求**：单次采样 `pass@1`（采用 Teacher 推荐写作温度）；经非空无截断检查、提问与回复语种一致性检查及 `deepseek-v4.1-flash-1017` 去说教腔审计后入库。
5. **桶 5：通用多模态读图理解与 OCR（参考约 `10M` / `~6%`，极简防退化兜底）**
   * **数据源**：[`https://huggingface.co/datasets/HuggingFaceM4/FineVision`](https://huggingface.co/datasets/HuggingFaceM4/FineVision)（官方已完成对原版 `MMMU` 等 66 项基准的图像级去重）。仅加载 **`docvqa`、`chartqa`、`infographic_vqa`、`textvqa`** 4 个无选项短答案子集（合计约 `54,800` 张唯一图像行）。
   * **抽样与验真要求**：由于该库每行将同一张图的多道独立短问答打包成了对话列表，**每张图像行仅抽取第一组单轮问答**（确保抽出的约 `5,000` 条样本对应 `5,000` 张完全不重复图像，且不把无上下文依赖的同图拼盘问答当多轮刷轨）；原图保持原始分辨率直传 VLM Teacher，刷轨后由 `deepseek-v4.1-flash-1017` 结合原图与原题标答做等价与推理一致性核验。

---

### 3.3 去重、数据提取要求速查表与双阶清洗交付流水线

#### 3.3.1 10 组训练数据源提取与刷轨前过滤要求速查表

所有母题入池前统一对 **3.1 节 12 项公开评测集的原始全量母表（非仅抽样子集）+ 内部测试集执行文本 `13-gram` 硬去重**。特别地，针对纯图片渲染的 `MMMU-Pro (Vision-only)`（无文本题干，常规文本去重无法直接命中），**须同步提取 `MMMU-Pro` 同题异态 `standard (10 options)` 子集全量 1,730 题的纯文本题干并入全局 `13-gram` 去重黑名单**，以彻底封堵跨模态同源题泄漏。各数据源具体提取与过滤要求如下：

| 训练数据源（HuggingFace Repo） | 目标子集 / 切分要求 | 核心数据提取要求（适配源仓真实结构） | 刷轨前过滤与专项去重要求 |
| ----- | ----- | ----- | ----- |
| `agentica-org/DeepCoder-Preview-Dataset` | 分别加载 `primeintellect`、`taco`、`lcbv5` 三个子集的训练集（不拉 `codeforces` 与测试集） | 提取题面描述与单元测试用例（区分标准输入输出型与函数调用型测试结构） | 剔除题面中包含交互式题目（interactive problem）字样的样本，并过全局评测集 `13-gram` 去重 |
| `SWE-bench/SWE-smith-{py,go,rs,js,cpp,java}` | 6 个分语言仓各自的训练集 | 提取实例标识、所属仓库名、预构建镜像名、问题描述及测试校验所需元数据 | 按所属仓库名称，**整仓剔除** `DeepSWE v1.1` 所涉及的全部 `91` 个代码仓库 |
| `harness-hub/UltraTerminal`（配 `harness-adapters`） | 加载 `knowledge_work`、`hard`、`cyber` 三个切分（**排除 `coding`**） | 提取任务 ID、指令文本，并按行内路径指针从关联仓 `harness-adapters` 拉取对应 Harbor 任务目录 | ① 仅保留标记允许用于训练的样本；② 按任务 ID 硬剔除 `Terminal-Bench 2.1` 全部 `89` 道题；③ `cyber` 采出上限封顶 `200` 条 |
| `zwhe99/DeepMath-103K` | 训练集 | 提取数学题干、精确最终标答与难度评分 | 仅保留难度评分 $\ge 5.0$ 且最终标答非空的样本 |
| `nvidia/Nemotron-RL-Science-v1` | **`so_openq`** 切分 | 从题目字段（或嵌套请求输入参数）提取问题文本，同时提取校准参考标答 | 过滤参考标答非空的开放简答样本 |
| `nvidia/Nemotron-RL-agent-workplace_assistant` | 合并训练集与验证集 | 从嵌套的请求创建参数中解出输入消息列表与工具 Schema，同时提取顶层状态校验标答 | 按首轮用户提问纯文本精确去重 |
| `allenai/dr-tulu2-{web,finance,science}` | 三个仓库均显式指定加载问题子集（语料与索引单独打包进共享镜像） | 提取问题文本以及参考答案或科学文献加权评分量表 | 全量 `1,331` 题入池，执行对全量 `BrowseComp-Plus` 与 `OfficeQA Pro v1` 的 `13-gram` 去重 |
| `Nemotron-RL-instruction_following` + `IF_multi_constraints_upto5` + `Structured-Outputs-v2` | 各仓默认训练集 | 从各自的消息列或嵌套请求参数列提取用户提示词，并提取绑定的约束参数或目标格式 Schema 定义与类型 | **剔除请求参数中带有工具定义的样本**（确保纯 `tools=[]`）；`Structured-Outputs-v2` 优先保留 `32K–128K` 长文档抽取样本 |
| `lmarena-ai/arena-human-preference-140k` | 训练集 | 解析首轮用户消息中的结构化文本内容块并拼接为纯文本字符串 | ① 拼接后的纯文本字数 $\ge 40$ 且精确去重；② 调 `v4.1-flash-1017` 筛除残缺提问、低熵寒暄、数理代码题及强时效作废提问 |
| `HuggingFaceM4/FineVision` | 仅加载 `docvqa`、`chartqa`、`infographic_vqa`、`textvqa` 四个子集 | 提取原图，并从对话列表中**仅提取首轮第一组用户提问与短标答** | 图像最短边 $\ge 256$ 像素且短标答非空；叠加上文 `MMMU-Pro` 全量纯文本题干黑名单去重 |

#### 3.3.2 轨迹采集规范（定制 Prompt/Tools 与思考链保留）

1. **按任务显式定制 `system prompt` 与 `tool set`（保持原始工具命名）**：在类 `Harbor` 内层容器中运行 `pi agent` 时，按各数据集任务规范注入对应的系统提示词与工具 Schema（SWE 与终端挂载编码/命令行工具；`workplace_assistant` 仅挂载原始业务表工具并禁用命令行/文件读写；`dr-tulu2` 仅挂载本地检索与文档阅览工具；纯闭卷任务不注入 Agent 系统提示词且严格保持 `tools=[]`），暴露给 Teacher 的工具函数名与原环境保持 1:1 一致。
2. **统一结构化落盘并全程保留历史思考链**：按 OpenAI Chat Completions 兼容 JSON 结构记录每轮 `reasoning_content`、`content`、结构化 `tool_calls` 及对应 `role: "tool"` 返回；多步交互轨迹**必须完整保留每一个历史 Assistant 轮次的非空 `reasoning_content`**。
3. **固定前缀缓存**：固定每类任务的 `system` 与 `tools` JSON 键顺序以最大化命中外部 Teacher 接口的 Prefix Caching。

#### 3.3.3 刷轨后：“本地确定性规则初筛 $\rightarrow$ `v4.1-flash` 软缺陷终审”

1. **第一关：本地纯代码确定性规则初筛**
   * **验证器达标**：本地代码单测、内层容器测试脚本（SWE、终端、本机 `nemo-gym` 状态断言）、硬指令校验器与五类 Schema 解析器（仅校验剥离思考链后的最终正文）均须 100% 通过。
   * **非空无截断与工具调用成套闭合断言**：任一 Assistant 轮次思考链为空或因触达长度上限被截断即整条丢弃；强制断言每轮发出的工具调用 ID 集合与紧随其后的环境返回 ID 集合严格 1:1 闭合（拦截超时或异常中断残留的半截轨迹）；不设工具调用次数下限。
   * **工具名前缀精准规范化与显式身份自指拦截**：**仅针对结构化工具调用的函数名字段（及明确的工具调用标签）**剥离外部模型偶发带出的内置命名空间前缀（如 `default_api:`、`functions.`、`multi_tool_use.`），使其与工具定义严格一致——**严禁在思考链或回复正文中对 `functions.` 等词做无边界全局替换**，以免破坏代码/SWE 思考过程中合法的变量名与文件名；同时仅拦截显式第一人称身份自指（如自称 Claude / Gemini / ChatGPT），不误杀正常技术专有名词。
   * **参数 Schema 强校验与语种一致性检查**：对所有工具调用参数执行 JSON Schema 类型校验；对桶 4 单轮开放对话执行语言识别，确保回复语种与提问语种一致。
2. **第二关：`deepseek-v4.1-flash-1017` 全窗口软缺陷终审（`1M` 窗口整条扫描）**
   * **带标答/量表的语义等价核对与蒙题拦截**：针对桶 2 开放科学简答、桶 3 `dr-tulu2` 及桶 5 多模态问答，严格对照原题标答、评分量表或原图做等价核验，剔除思考推导自相矛盾却巧合蒙对简短结论的轨迹。
   * **隐式厂商痕迹、段落级死循环与说教腔拦截**：全量扫描剔除隐晦暴露外部教师安全/系统策略声明的样本、长思考链出现段落级病态死循环复读（CoT Looping）的样本，以及桶 4 单轮开放对话中的机械说教腔样本。

#### 3.3.4 采集交付物清单（移交下游训练侧）

1. **标准结构化 JSONL 轨迹包**：按 5 大能力桶分目录交付终审通过的完整轨迹（含全轮次历史 `reasoning_content`、`content`、`tool_calls`、`role: "tool"` 返回与 `tools` 定义列表，桶 5 附关联原图文件）。
2. **双口径 Token 与长文分布统计附表**：随数据附上 5 大桶的 `loss_mask=1` 有效输出 Token 统计、全序列总 Token 统计及 `>64K` 真实长上下文轨迹占比表，供下游训练团队直接转码合版或按需等比例抽样。
