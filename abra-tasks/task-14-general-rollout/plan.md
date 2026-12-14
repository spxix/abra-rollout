# Task-14 通用训练轨迹采集实施方案

**首批 1,000 题已完成采集、审计、核销和整轨筛选。** 834 条通过六项基础条件，最终交付 770 条，独立回读确认 7,994,986 个监督 tokens。4 题已审未决，保留原分母。[首批执行记录](#首批执行记录)与[整轨筛选复验](#整轨筛选复验)分别记录采集和交付版本。[报告](report.md)按筛后产量统计。Task-14 已结案，续采由 Task-15 承接。

## 核查结论与实施边界

| 核查对象 | 实际能力与本任务的处理 |
|---|---|
| 题池与抽样 | [有效清单](../../abra-experiments/task-13-omni/data/active.json)记录 12 池 521,957 题。除 DeepMath 外，15 个分项的已登记规模均覆盖首批需求。DeepMath 原有难度至少 7 的 31,179 题，[扩池后](../../abra-experiments/task-14-general-rollout/pool/verified.json)共 97,988 题，已覆盖首批低于 7 的 99 个名额。[通用入口](../../general-rollout/README.md#跨批采集入口)消费已验证的有序索引，建池、分层取题和跨批防重由题单生产方完成 |
| 混合派发 | [批次管理](../../general-rollout/core/campaign.py)按分项取尚未分配的题，[调度器](../../general-rollout/core/dispatch.py)按就绪顺序填满空槽。交错排列索引行仍会被重新分组。用同一实验内并行分片和已有调额入口实现跨数据集重叠，按整批验收题数配比 |
| 判分与交付 | [第七轮验收](../task-13-omni/report.md)已验证 582 条独立回读，[独立额度修复](../task-13-omni/traj-audit.md#独立额度专项复验)已通过。沿用结案决定。框架负责逐题判定和每批交付，任务侧按分项、难度及批次归并统计，关联账单，汇总交付清单。验收止于独立读取，训练器接入另属下游 |

每批使用独立实验目录。分片是同批内可单独准备、运行和调额的互斥题组，共用一份题目索引、一份实验配置和一套容量账本。下一批按上批实测重新编制两份输入。采集不依赖 Task-13 实验程序、目录布局或旧验收凭证。

## 版本与数据边界

- **编排与配置。** 仓库 `/SPXvePFS/users/wndai/abra-rollout`。首批采集从 `main` 的 `7e2fb2a70527c75bc9fa8ab4f368ae4f9485e202` 开始，实际运行和归档提交见[首批执行记录](#首批执行记录)。整轨筛选在分支 `codex/task-14-post-rollout` 开发，派生基线 `11189feef2b4d52a23a5cb4602439bbd88f65438`，[筛选实现 `6600aa2456e63d786fe41e4fa0d084478a225dfe`](https://github.com/spxix/abra-rollout/commit/6600aa2456e63d786fe41e4fa0d084478a225dfe) 已快进合入 `main` 并推送到 `origin/main`。后续采集使用含该筛选的版本，运行期间冻结源码、实验脚本和配置。
- **外层运行时。** 复用 `/SPXvePFS/users/wndai/AbraNext` 的 `wndai/task-13-omni` 已验证提交 `257a67623ee1cbf0bb98f15806075146bbacda28`，无需改动外层。按[原版本记录](../task-13-omni/plan.md#执行进展)定位，构建前校验检出和远端提交。每批从自身构建对照锁定 Linux amd64 镜像摘要，提交顶层显式指定 `repo=abranext` 和上述完整 `commit`。
- **数据与环境。** 沿用[发布方版本和协议](../task-13-omni/datasets.md#训练来源与候选池)、[适配器及依赖锁](../../general-rollout/benchmarks/)、[防污染母表](../../abra-experiments/task-13-omni/data/blacklist.json)和 [K3 编码资产](../../general-rollout/training/tokenizer.json)。按[运行环境](../../general-rollout/README.md#环境和材料)准备解释器、独立验证环境和镜像分项所需云 SDK。开发机只做轻编排、预检和轻量验证，批量回源及分词在分析机执行。

按[工作区规范](../../AGENTS.md#存放与对应关系)核对 Git 忽略、目录 0700 和文件 0600。原始数据、转换记录与池索引分别放在 `.data/raw/`、`.data/processed/`、`.data/pools/`。受限题单和训练索引放在 `.data/processed/`，私密凭据只入 `.private/`。实施时在 `abra-experiments/task-14-general-rollout/` 保存任务脚本、配置、脱敏回执、统计和证据引用。原始会话与轨迹保留在同一环境、租户和 owner 的 AgenticFS。脚本按身份和摘要处理，公开输出不含受限明文、密钥或原始响应体。

## DeepMath 扩池与首批抽样

**只变更 DeepMath 的建池难度门槛。** [发布方原件](../../abra-experiments/task-13-omni/data/downloads.json)锁定 `zwhe99/DeepMath-103K` 的 `5cf055d1fe3d7a2eb19719ac020211469736ae44`。历史[源转换](../../abra-experiments/task-13-omni/data/pools.py)和[入池复验](../../abra-experiments/task-13-omni/data/alignment.py)均有旧门槛。只在抽样时改阈值无法覆盖新增范围。

从 103,022 条发布记录按原难度字段取 3 分及以上，保留稳定来源身份。沿用原有去重、题干和长文防污染检查，以正式评分器 [Math-Verify 0.9.0](../../general-rollout/benchmarks/validators.txt) 核验标答可解析性。按[原建池分类口径](../../abra-experiments/task-13-omni/data/round3/deepmath-accepted.json)排除纯选择、合成拒答、实时交互裁判题，受限及待核样本不入池。对材料及规则一致的记录复用可核验的判定，缺少有效凭证的按原协议补齐。仅在建池时使用[关闭思考的 DeepSeek 分类配置](../task-13-omni/history/report-round3.md#配置与边界对照)，与正式裁判分开计量。

按难度核对原始数、各步排除数和去重后入池数，复核 7 分及以上范围与[旧池](../../abra-experiments/task-13-omni/data/round3/deepmath-verified.json)的身份和材料差异。计数闭合、差异有据且全池防污染复扫零命中后，按[现有存储格式](../../general-rollout/core/pool.py)复用相同记录，新增材料不改变旧索引指向。生成新版有效清单和有序池索引，在 [pools.json](../../general-rollout/configs/pools.json) 同步绑定清洗证明、DeepMath 来源指纹、材料与索引摘要、数量和字节数。其余 11 池及母表保持原版。按[入口校验](../../general-rollout/core/assets.py)确认新版可读，旧索引仍可按原版本复现。

### 首批分层

DeepMath 按讨论稿建议比例用最大余数法分配 165 题。建池后核对原始难度值能否无重叠、无遗漏地落入下表，若有层间取值，保留准入资格并在抽样前明确归层。各层分别报告入选率、监督量、耗时和成本。

| 难度 | 3～4.5 | 5～5.5 | 6～6.5 | 7～7.5 | 8～8.5 | 9～10 |
|---|---:|---:|---:|---:|---:|---:|
| 建议占比 | 15% | 20% | 25% | 25% | 12% | 3% |
| 首批题数 | 25 | 33 | 41 | 41 | 20 | 5 |

其他分项沿用[已有分层依据](../task-13-omni/history/plan-round5.md#分项容量与新题优先契约)，按本批题量分配。DeepCoder 兼顾三来源与接口，SWE-rebench 均衡五种语言并优先不同仓库，TMax 覆盖九类。Workplace 兼顾数据划分与参考动作是否为空。科学简答、DR 和 Arena 各按提示长度分位分层，两项指令题按约束数分层。四项视觉题分开按变体和图像面积分层，ChartQA 优先人工题，按原图摘要统计独立覆盖。

### 题单冻结

抽样前固定种子、分层定义和层内稳定顺序。按数据集、稳定题号与采样序号形成样本指纹，关联分项和池记录原字节摘要。跨批排除本任务已占用身份，包含冻结未派、在途、失分和未决。保留分项与层的余量及取用位置。层不足时在冻结前按同分项其余有量层分摊，记录实际偏差。若首批分项总量不足，列明缺口后提请决定，不跨项挪用。

独立重建两次，核对种子、计数、顺序摘要、来源和材料摘要。确认首批只含表定 16 个训练分项，DR 两域和四项视觉分别计数，分片互斥且并集为原单。冻结后直接按单派发，不根据结果、图片、关键词或镜像准备情况换题。

## 作答与判分协议

按[模型声明](../../general-rollout/configs/models.json)和[第六轮实际请求](../task-13-omni/history/report-round6.md#模型配置用量与费用)固定 `gemini-4-carbon-infron` 的 `google/gemini-4-carbon`、HTTPS `/onerouter/v2`、`high` 和服务默认采样。保持客户端 Provider 与 Agent 自动重试为零。单次请求与 HTTP 空闲超时均为 7,200 秒。整题作答限 10,800 秒，含等待和工具执行，原地或独立验证另计。单轮上下文和单次输出上限为 400,000 和 131,072 tokens，工具题为 320,000 和 65,536，保留自动压缩和动态下调。

**先核对正式交付和终止原因，再按分项协议计分。** 最后一步正常提交有效。输出截断、达到步限或整题时限仍未提交记零。答错、拒答、按协议提取失败等模型失分保留首答。平台完成状态单独记录。遇中断、终止不明或证据冲突，核实实际交付及测试证据，能按协议判定的保留结果，证据不足的进入审计。

| 分项 | 沿用协议及与外部实现的差异 |
|---|---|
| DeepCoder、SWE-rebench、TMax | DeepCoder 单轮作答后在独立断网的内层容器（DinD）中按全量测试判分，限 1,800 秒。SWE 作答和官方原地测试均断网，TMax 沿用联网环境与上游测试。后两项放宽作答时限，验证分别为 2,400、300 秒。有效测试失败计零，验证证据不足保留未决。SWE 满分只看正式分 1，不加镜像探针或逐题 Git 历史检查 |
| DeepMath、两项科学简答 | DeepMath 按原提示要求末答入框，仅用原解析器判末答等价，零分不换解析器复判。Science Open 无工具，Science Python 提供题内有状态、题间隔离的断网解释器。两项均按最终答案判分，实际调用 Python 的示范量另计 |
| Workplace、DR Web、DR Finance | Workplace 用原业务工具和相同初态回放，五表全匹配得 1。DR 仅检索本域冻结语料，151 轮，按原模板先提取再判等，不加工具惩罚 |
| Nemotron IF、IFEvalG、Arena | 两项指令题用原检查器，保留逐约束结果。IFEvalG 保留原通过比例，满分记 1，其余有效分记 0。Arena 只发首问，清理后非空记 1，空答记 0，按完成率解释 |
| 四项视觉问答 | 原图单轮短答。DocVQA、InfographicVQA、TextVQA 保留原指标，满分记 1，其余有效分记 0。ChartQA 保留原宽松二值匹配 |

科学简答与 DR 使用[独立裁判](../../general-rollout/benchmarks/_llm_judge.py) `ds41_metagross_tmp_router` 的 `deepseek-v4.1-flash-1017`，固定 `minimal`、温度 0、单次最多 32,768 tokens。各阶段至多三次判定，取首个有效结论，传输失败另计，第三次失败耗尽。裁判截断按实际返回解析，耗尽仍无有效判定则未决。复判只回放归档证据。按训练池分层、单次作答、项目工具环境和统一裁判所得的分项结果用于选样，不合并为公开榜成绩。

## 资源估算与放量条件

**首批重点观察 SWE-rebench 的输入成本和各项监督量集中程度。** [第六轮 Gemini 训练题](../task-13-omni/history/report-round6.md#同题比较)入选 127/160，产生 1,165,052 个监督 tokens。将[各分项汇总量](../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/assessment-f601ff5ff74518b402cdea399f1a0ba4dae0523b1a6bb2492678ff97644571e0.json)分别除以该项 10 道派发题，再乘本批对应题数并求和，得到下列量级。仅用训练来源，DeepMath 历史样本全为 7 分及以上。小样本、难度变化及长工具轨迹会影响估算，首批按实测替换。

| 估算对象 | 按首批配比折算 |
|---|---|
| 入选轨迹 | 约 820 条，整轨 26.4M、监督 10.36M tokens |
| Gemini 作答 | 约 9,600 次平台调用，累计输入 673M、输出 12.9M tokens，SWE 约占输入的 82%。累计作答约 134 槽时，一槽时为一个作答占用一小时 |
| DeepSeek 正式裁判 | 约 255 次请求，输入 0.17M、输出 0.60M tokens。建池分类、构建对照和基础设施恢复另记 |

[旧版服务说明](../../docs/gemini-api-wrapper-v5.0.md#客户端初始化参数)列出 1,800 秒服务端上限，第六轮曾有[六次约 1,800 秒的流内中断](../task-13-omni/gemini-1800s-timeout.md)。用户随后确认上游允许 7,200 秒，[第七轮](../task-13-omni/plan.md#第七轮输入与实现)只离线验过客户端。放量前按当前账号和路由核实服务并发、速率、总时限、空闲中断及内部重试。短请求成功不足以验证长时限。若路由仍受旧时限约束，汇总实际限制和影响后请用户决定放量范围，不自行改模型、档位或时限。

**本次预算按首批冻结题单的 1,000 道不同训练题执行。** 定标和顺延均从原单取题，失分、未决或未入选均不补新题。首批无需另设金额上限，缺少费率或账单不影响启动和放量。结合请求时间、可见请求 ID 和服务侧记录核对用量与失败扣费。有费率时按缓存命中、其余输入、输出及另计费用估算，实扣、估算与缺测分列，缺测不计作零费用。

## 首批贯通与连续派发

### 离线验收

复用[现有离线用例](../../general-rollout/tests/)和合成材料，重点验证本任务相对基线的变化。建池对照覆盖难度低于 3、恰为 3、原门槛两侧、标答不可解析、排除题型、重复和母表命中。核对旧池不可冒充新池、错材料不得派发。用已知正负例复核数学判等、四项二值化、末步提交与截断、六项选样及 K3 长度边界。作答侧不得看到标答、隐藏测试、业务断言或裁判凭据。

用模拟后端验证冻结清单和分片覆盖，核对独立额度下首题、镜像等待、缩容补位与中断恢复。验收要求错误凭证零放量、未确认占用不转让、恢复后无重派，模拟判定、交付和回读成员一致。通过后再进入真实预检和清单内定标。

### 运行预检与镜像准备

在 [eval-pre](../../docs/abra-login.md) 重新核对登录账号、租户、owner、分析机挂载、在途余量和服务额度。[交接状态](../../abra-ops/state.json)仅作历史参考。核对默认模板修订、启动环境、普通与私密环境清空结果，以及覆盖作答、验证和归档的外层时限。按[跨批入口](../../general-rollout/README.md#跨批采集入口)初始化零配额实验。批前盘点并记录存量摘要，核对无归属冲突后跑本批构建对照，验证回答、版本和镜像。构建调用单列，不占训练题数。

构建通过即按[镜像清单](../../general-rollout/backends/mirror.py)增量同步 SWE-rebench、TMax 各 135 题，和无需逐题镜像的分片准备并行。逐题绑定来源、配方、清单和不可变镜像摘要。可信存量只读复用，记录新增标签归属。绑定未齐的分片暂缓，继续其他就绪分片。

### 单并发验收与分片

建议从首批题单按序取 DeepMath、DR Web、DocVQA 各首题，分别作为单题验收分片，**全局并发 1 依次贯通**。三题均在原分母内。按实际请求核对路由、档位、超时、重试、图片字节和多轮思考回传摘要，再核对工具往返、正式交付、归档、判分、复判、K3 计量及带分索引。未实际观察到的工具路径在后续计划内样本单并发补验，不强制模型调用工具。

| 验收凭证 | 通过后可准备的分片 | 剩余题数 |
|---|---|---:|
| DeepMath | 单轮文本，含 DeepCoder、DeepMath、Science Open、Nemotron IF、IFEvalG、Arena | 459 |
| DR Web | 自定义工具，含 Science Python、Workplace、DR Web、DR Finance | 209 |
| DR Web | SWE-rebench、TMax 各独立一片，各自还须通过镜像绑定 | 135＋135 |
| DocVQA | 四项视觉问答 | 59 |

按[首题凭证](../../general-rollout/core/campaign.py)核验模型、运行配置、题单和适用分片。完整提交且链路正常的零分可以放量。跨片入口按冻结顺序核实单题凭证，仅已记载隔离或不通过的前项可顺延。遇孤立异常，保留原结果与分母，只暂停依赖该凭证的分片。若需顺延，仅在原题单内以并发 1 验收下一题。[分项顺延机制](../../general-rollout/core/units.py)与跨片凭证的衔接已通过离线验收，确保凭证绑定实际通过的样本、适用范围不扩大、冻结记录不改写。后续各批从当批清单取验收题，不跨实验复用凭证。

### 容量与恢复

按用户确认的共享账号口径，构建与派发默认仅管理本实验的并发、回执和资源。其他实验的 Run 不参与放量判断。保留平台实际限制、归属冲突、未确认提交、额度暂停和整批核销保护。需要账号独占时可在初始化前指定 `exclusive_account=true`。各片按[统一容量账](../../general-rollout/core/allocation.py)分配并发。Gemini 和 DeepSeek 服务名及额度均独立，实验与分片共享服务槽均设为 0。框架上限为作答 128、裁判 16、独立验证 16、物理沙盒和工具槽各 144，实际取服务可用量、平台余量和框架上限的较小值。先给已就绪分片分配容量，使不同数据集重叠运行。片内按冻结顺序补位，镜像片就绪后及时加入。观察长上下文阶段的吞吐、限流、异常、耗时和消耗再逐步加量。

作答结束且释放资源后立即补位，优先收取有租期的产物，归档、判分与新作答并行。跨片通过现有调额入口先缩后扩，按目标、控制器已确认值与实际保留量的最大值扣减。排队、提交未确认、在途和仍占资源的实例去重保留。用带时间戳的调额和运行记录验证跨项补位，分别报告保留、排队、可见运行、可派发余量、时间加权空闲原因及缺测。

文件锁内先落脱敏 `receipt.json`，按固定 UUID 提交，状态不明先以原 UUID 查 `abra status`。按最小影响范围记录样本、尝试、运行身份、阶段、原因和处置，重启续接原账。明确额度耗尽时持久暂停同额度新增调用，补额或换凭据并实测恢复后再解除。普通 403 或短期限流单独核实。服务持续不可用、身份冲突或账本受损时停相关新增，保留安全收集和独立额度工作。

仅核实基础设施故障且没有有效作答时，凭[原回执和故障证据](../../general-rollout/core/reconcile.py)受控补跑，每阶段最多补两次。仅判分失败时重放摘要核对通过的原产物。恢复条件不符、超过上限或证据仍冲突的单列，不把未决改作模型零分。

## 逐批验收与训练交付

**判分与选样。** 各片用 `certify` 将原件、首判、复判、原始指标及未决依据关联到[同一份生效判定](../../general-rollout/core/decisions.py)。按[六项基础条件](brief.md#题池与质量约束)确定候选，保留各项结论和未入选原因。按分项合并验收片与其余分片，分别核对计划、未派、实际派发、完整提交、归档、有效判分、满分、未决、候选、整轨淘汰和最终入选。派发按不同逻辑样本计，重试不增加题数。完成率、有效判分率和入选率均用该项冻结题数作分母。可复验的已审未决留在判定表，缺少作答归档或仍待处置的分片不能封存，不跳过缺行发布整批。

**首批独立质检。** 从清单、回执和原件独立核对 1,000 题去向，复算可判样本的分数、六项资格和基础候选集合，再与生效判定、报告及导出逐题比对。覆盖工具调用与实际返回、思考保留、原图、压缩前历史、正式交付和异常证据。按分项抽查代表样本，记录 case、sample 及 Run、Session、Task 身份。发现错分、错选、重复或回源不一致，暂停受影响交付并按原件纠正复验。普通报错与重试不单独触发淘汰。

**整轨筛选。** 新训练实验初始化时冻结[规则、提示与裁判](post-rollout.md)。`deliver` 从原件核对候选投影，先查凭据与 DR Web 盲试，再对达到词频门槛的候选用脱敏思考取证。独立确证结论须绑定样本、原件和证据。逐条记录去留、原因、证据段及判定摘要。未能回源、缺少有效判断或协议错配时停止交付，恢复后沿用原件和匹配的缓存。

**有序交付。** 全部分片封存且筛选完成后，按原题序仅导出保留行。另起独立进程以外部保存的 SHA-256、[读取器](../../general-rollout/training/reader.py)、锁定资产和原件权限逐条回读，无需运行账本。核对成员顺序、原件与消息投影摘要、工具定义、图片展开、token 序列、整轨长度和监督区间。固定 K3 XTML 投影 `pi-k3-xtml-1`，保留压缩前历史，不截短长轨。只统计助手生成段及结束标记，排除生成前缀、系统和用户输入、图片及工具返回。无法计量时标记缺测。带分导出或平台输出量均不能替代训练索引。

**资源核销。** 区分采样结束、判分完成、审计结清、核销和正式发布。按片 `retire` 核实作答和独立验证终态、容器退出及挂起处置，额度归零后以 `settle` 核对构建与全部运行身份、批前后存量和新增归属。保留仍由协议引用的长期标签。本方案使用平台单轮环境和 DinD，不主动清理既有云资源。若有临时资源，仅在整批处置完结、零在途和待补跑引用时按创建账本整批预检。任一候选归属不符、预存、受保护或仍被引用，删除调用为零，获准删除后须回读。核销异常只阻断相关清理，未结项据实列出。

## 产量核算与结案

按分项及 DeepMath 难度层统计整轨与监督量分布、独立图数、实际工具使用、累计作答与验证耗时、批次历时和费用。作答、裁判、分类和构建分别对账，包含未入选样本与失败尝试的消耗。可归属费用和共用开销分列。缺少计费或用量记录时说明覆盖范围。

**单位产量取该项入选监督 tokens 总量除以实际派发题数。** 同时核算每百万入选监督 tokens 的费用与耗时。未派发的分项不估产量，已派发且结清后无入选的分项记零产量，单位监督成本和耗时留空。根据累计独立回读通过的监督量、各领域实际占比和可用候选，先确定下一批希望补充的监督量，再按实测单位产量倒推建议派发题数。稀缺来源以剩余量为限，耗尽即停。无可靠实测的分项单列判断，不机械外推或用失分题补量。

Task-14 以首批交付和独立回读为结案范围。后续采集由 Task-15 承接，按方案 F 核算各分项累计监督量缺口。跨批排除全部已冻结题，含未决、失分与筛除样本。

## 首批执行记录

**2026 年 12 月 14 日，首批 `t14-b01` 完成采集和基础资格验收。** 本仓库从[规划基线](#版本与数据边界)在 `main` 依次提交 [扩池与采集实现](https://github.com/spxix/abra-rollout/commit/f8238f4d292cb97c4ed0b573529a3c98e7b3d88a) 和 [共享账号修正](https://github.com/spxix/abra-rollout/commit/d2924dac5a14e9184e077b4a765e352b4ba20f8c)。实际运行提交为 `d2924dac5a14e9184e077b4a765e352b4ba20f8c`，已推送并回读。AbraNext 复用 `/SPXvePFS/users/wndai/.codex/worktrees/task-13-omni/AbraNext`，本地与远端均为上述固定提交。整批核销后将独立验证审计修正、任务脚本及脱敏证据推送到 `main` 的 [`11189feef2b4d52a23a5cb4602439bbd88f65438`](https://github.com/spxix/abra-rollout/commit/11189feef2b4d52a23a5cb4602439bbd88f65438)，已回读确认。原作业继续按运行提交追溯。

| 环节 | 实测结果与复现入口 |
|---|---|
| [扩池](../../abra-experiments/task-14-general-rollout/deepmath.py) | [发布方 103,022 条](../../abra-experiments/task-14-general-rollout/pool/source.json)中低于 3 分 327 条（含原值 −1 的 4 条），缺标答 2 条，题干与长文命中 89 条。其余 102,604 条中[可解析](../../abra-experiments/task-14-general-rollout/pool/parse.json) 101,224 条。原有六层边界覆盖全部合资格取值 |
| [判定复用与增量分类](../../abra-experiments/task-14-general-rollout/classify.py) | 7 分以上（含 7）的候选材料、可解析身份与旧池原字节分别复现原摘要。只复用相同多标签策略的 31,635 条。新增 69,589 条只发送题干，9 组无效输出转单条补判，共 8,771 次请求，输入 6,461,231、输出 227,326 tokens，费用缺测 |
| [版本登记](../../abra-experiments/task-14-general-rollout/publish.py) | DeepMath [入池 97,988 条](../../abra-experiments/task-14-general-rollout/pool/verified.json)，复扫零命中，旧视图 31,179 条可回读。按既定来源身份去重，独立题干摘要 96,857 个。其余 11 池未变，[现有 12 池](../../abra-experiments/task-14-general-rollout/pool/active.json)共 588,766 条 |
| [抽样](../../abra-experiments/task-14-general-rollout/sample.py) | 种子 20261214。以哈希确定层内顺序，采用原分层比例及最大余数法。两遍独立重建[同一有序题单](../../abra-experiments/task-14-general-rollout/pool/sample.json)，16 个分项数量符合需求，DeepMath 六层无偏差且 165 个题干摘要互异。四项视觉 60 张独立原图 |
| [配置](../../abra-experiments/task-14-general-rollout/batch.json)与[账本](../../abra-experiments/task-14-general-rollout/t14-b01/) | 受限题单在 `.data/processed/task-14-general-rollout/t14-b01/index.json`。三个定标分项各将前 3 题顺序拆成单题片，正常贯通后其余两题仍计入本批。其余五片为 457、207、57、135、135 题。顺延仅使用同分项后继，工具凭证须有真实配对往返与后续回合。共 14 片互斥，零配额初始化，镜像任务 270 项 |
| [离线验收](../../abra-experiments/task-14-general-rollout/offline.py) | [专项 11、框架 99、云端模拟 5 项通过](../../abra-experiments/task-14-general-rollout/checks/offline-f861e9424704.json)。隔离模拟覆盖 26 个反例，6 次提交，重启后 4 条入选回读，长轨 120,130 tokens，零删除 |
| [接手盘点](../../abra-experiments/task-14-general-rollout/checks/initial.json) | 北京时间 06:25 核对 eval-pre 账号、租户和 owner 挂载。上海 FC 有 2 个模板、0 个活动沙盒。切换前确认未提交过构建或作答，停止原等待进程，沿用冻结身份。正式[构建预检](../../abra-experiments/task-14-general-rollout/t14-b01/preflight.json)按本实验核对，模板修订 `8566430955a7def9`，清空普通与私密变量 29、24 项。SWE、TMax 存量标签分别为 199、410 个 |
| 构建对照 | [构建与回读](../../abra-experiments/task-14-general-rollout/t14-b01/build.json)通过。Run `c6727b26-ea67-4a97-b47b-b8845ad7c573` 核实 42、版本及 Linux amd64 镜像摘要 `b39d67ac8187afc236d0be25e19a5c5d2094daae7bb3713095eda0a753e24851`。[单独用量](../../abra-experiments/task-14-general-rollout/t14-b01/default/usage.json)为输入 6,604、输出 167 tokens |
| 实际路由 | [同账号同路由模型查询](../../abra-experiments/task-14-general-rollout/t14-b01/default/route.json)返回 200，精确匹配 1 个目标模型。限流头为 2,000、剩余 499，未给出窗口和并发单位。按实际排队、限流与耗时逐步调额。[Science Python 实测](../../abra-experiments/task-14-general-rollout/checks/long-5c11e32fa04d.json)单次最长 2,674.757 秒，正常结束。该路由已跨过旧 1,800 秒时限。服务端 7,200 秒沿用用户确认，空闲熔断与内部重试未返回独立配置 |
| 连续派发 | [任务调度入口](../../abra-experiments/task-14-general-rollout/operate.py)按验收凭证并行准备，镜像分片各自绑定齐后加入。按各片需求和统一容量账调额，已占用额度归原片直至控制器确认释放。每次变动保存在实验目录的 `allocations.jsonl` |
| [DeepMath 贯通](../../abra-experiments/task-14-general-rollout/t14-b01/t14-text-1/accepted.json) | Run `0a2bcec7-e571-46bd-8822-acefdb2a91b8` 一次模型调用 343.662 秒，输入 1,715、输出 3,762 tokens。归档确认请求与空闲上限均 7,200 秒，Provider 和 Agent 重试为零。得分 1，整轨 3,885、监督 3,670 tokens。[独立质检](../../abra-experiments/task-14-general-rollout/checks/quality/t14-text-1.json)与单片核销通过 |
| [DR Web 贯通](../../abra-experiments/task-14-general-rollout/t14-b01/t14-tool-1/accepted.json) | Run `30da1b48-ee81-41f8-98b3-0590be111960`，3 轮作答、5 次工具调用，配对完整，两次裁判请求均有用量。得分 1，整轨 5,479、监督 811 tokens。独立质检与单片核销通过 |
| [DocVQA 贯通](../../abra-experiments/task-14-general-rollout/t14-b01/t14-vision-1/accepted.json) | Run `24d1b056-70ef-4918-925d-13c04b820628`，原图摘要一致，图像展开为 3,216 tokens。得分 1，整轨 3,723、监督 396 tokens。独立质检与单片核销通过 |
| 真实放量 | 北京时间 07:00 起按 16、32、64、96、128 槽逐级放量，07:04:51 达到上限。三道贯通题计入原分母。[1,070 次调额记录](../../abra-experiments/task-14-general-rollout/checks/closeout.json)未越限，文本与工具片交替补位，TMax 在 SWE 仍占 61 槽时取得 67 槽 |
| 离线验证 | DeepCoder 验证会写入静态 `abra.transport` 配置。两条初始隔离记录按[本片入口](../../abra-experiments/task-14-general-rollout/verification.py)核实零通信、无工具和有效测试导出后重放原件，原 UUID 续接，零重提。原始记录在 `t14-text/runs/*/*.transport-audit.json`。核销后修正[通用审计](../../general-rollout/backends/audit.py)，用 72 个验证 Run 的[全部 90 份归档](../../abra-experiments/task-14-general-rollout/checks/verification.json)复验通过 |
| 镜像准备 | [绑定回读](../../abra-experiments/task-14-general-rollout/checks/images.json)覆盖 SWE、TMax 各 135 题。12 项同步中断按原标签恢复。存量复用 15 个标签，新增 390 个长期标签有归属凭证 |
| 采样与判分 | 09:42:56 [1,000 题派发完毕](../../abra-experiments/task-14-general-rollout/checks/dispatch.json)，10:52:46 最后一个 Run 结清。479 个作答 Run、72 个独立验证 Run，各提交一次。14 片封存 996 份有效判分和 4 份 SWE 官方测试无执行证据的已审未决。过滤 8 份均保留原答计零 |
| [质检](../../abra-experiments/task-14-general-rollout/quality.py)与[分项统计](../../abra-experiments/task-14-general-rollout/metrics.py) | 从冻结题单和原件独立核对全部 1,000 题，逐片对照判定、带分导出和汇总。[约束对账](../../abra-experiments/task-14-general-rollout/checks/accounting.json)核验 IFEvalG 59 份有效检查、152 条约束、125 条通过，另 1 题过滤。[分项结果](../../abra-experiments/task-14-general-rollout/checks/metrics.json)含资格、分数及代表样本身份 |
| [核销](../../abra-experiments/task-14-general-rollout/t14-b01/resources.json) | 10:55:24 核实构建、作答、独立验证共 552 个 Run 终态，14 片容量归零。活动沙盒与待清理临时资源均为零，原模板不变，保留长期标签，零删除 |
| [六项资格基线](../../abra-experiments/task-14-general-rollout/checks/delivery.json) | 10:57:01 [独立回读](../../abra-experiments/task-14-general-rollout/checks/readback.json)与[原序质检](../../abra-experiments/task-14-general-rollout/checks/quality/summary.json)一致。834 条，整轨 25,155,510、监督 9,795,676 tokens，51 个图像输入。仅供交付前后对照 |
| [采集阶段测试](../../abra-experiments/task-14-general-rollout/checks/offline-29459fbf0f55.json) | 专项 12、框架 100、云端模拟 5 项全部通过。五项实施备忘分别以新旧分类凭证、跨片顺延和真实工具往返、隔离释放后重启归属、Gemini 请求配置、IFEvalG 逐约束比例核验。 |

## 整轨筛选复验

**[当前交付清单](../../abra-experiments/task-14-general-rollout/checks/whole-v1/delivery.json)采用 `whole-v1`。** [离线验证](../../abra-experiments/task-14-general-rollout/checks/offline-a24fc06aba28.json)通过任务 12 项、框架 107 项、云端模拟 5 项及双 Teacher 合成实验。覆盖凭据误报、404 来源和次数、正常自检、投机门槛、缓存错配、额度暂停、确证证据绑定与重启回读。

首批沿用冻结的采集配置和判分。重新核验 14 片原件，共 1,000 题，六项资格和原索引逐条相符。按[通用框架入口](../../general-rollout/README.md#跨批采集入口)准备环境，将 `general-rollout` 和任务实验目录加入 Python 搜索路径。按以下顺序复验历史批次。

1. [重放程序](../../abra-experiments/task-14-general-rollout/rescreen.py)的 `seed` 核对调查记录与原训练索引摘要，按模型、样本、投影和请求摘要导入有效裁判响应。试算去留表只用于事后比对。
2. 对 `t14-b01` 执行 `deliver`，同时启用 `--post-rollout` 和 `--offline`。按[冻结协议](../../abra-experiments/task-14-general-rollout/t14-b01/post-rollout/whole-v1/protocol.json)回源复算 834 条，64 条进入语义检查，共复用 192 份响应。[筛选汇总](../../abra-experiments/task-14-general-rollout/t14-b01/post-rollout/whole-v1/report.json)与定标结果逐条核对，去留差异为零。
3. 重放程序的 `verify` 从原索引保留行独立重建文件摘要，校验顺序与内容，再由账本外进程执行 `read-training`。[回读](../../abra-experiments/task-14-general-rollout/checks/whole-v1/readback.json)通过 770 条，旧索引保留。复用已有作答和裁判记录，未新增模型请求。
