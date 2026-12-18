# Task-19 DeepSeek 1214 KD 评测计划

**新增 2,679 份 GenBio KDv1 作答，另对 Task-17 的 2,983 份历史作答用原版 1214 KD 重判。** 评测和资源核销完成，历史重判有 2,982 份有效、1 份裁判截断。详见[内部报告](report.md)和[三路对比](summary.html)。按[需求](brief.md)使用[通用 rollout 跨批入口](../../general-rollout/README.md#跨批采集入口)，实验目录为 `abra-experiments/task-19-deepseek-1214-kd/`，实验名 `t19-deepseek-1214-kd`。

## 固定题单与历史对照

以 [Task-17 覆盖清单](../../abra-experiments/task-17-deepseek-1214/coverage.json)为准，复用 `.data/pools/task-17-deepseek-1214/index.json`，SHA-256 为 `4a88705001c352846048a9654d4fc77e8c1c5ac4252034d8f62e162177588cde`。已用当前版本目录核验来源、去重和材料指纹，并核对两路历史清单。11 项的项内顺序摘要、2,679 份输入与参考摘要均一致。新批一次冻结全量 2,679 题，派发前核对顺序、覆盖及输入和参考摘要。

下表按主批优先级列出[重判前的历史合并成绩](../../abra-experiments/task-17-deepseek-1214/comparison-after-retry.json)。除净分外，数值为已确认答对或通过的题数。四个模型裁判项的历史分仅作核对，正式对比取新裁决。

| 基准与主指标 | 固定题数 | 1214 KD | 1214 Suwen |
|---|---:|---:|---:|
| DeepSWE v1.1 解决数 | 113 | 92 | 86 |
| OfficeQA Pro v1，1% 容差 | 133 | 96 | 95 |
| BrowseComp-Plus 固定子集 | 150 | 109 | 106 |
| AutomationBench v1.0.6 固定子集，严格通过 | 120 | 68 | 70 |
| Apex 2025 | 12 | 12 | 11 |
| ArXivMath | 151 | 110 | 115 |
| HLE-Diamond | 1,000 | 327 | 328，未判 1 |
| MMMU-Pro Vision-only 固定子集 | 300 | 249 | 246 |
| IFBench 宽松 | 300 | 239 | 234 |
| AA-LCR v1.1 | 100 | 79 | 87 |
| AA-OmniScience Public v1.1 净分 | 300 | −3 | +12 |

历史 KD 已判 2,679 题，Suwen 取首轮及补跑合并后的 2,678 份有效判分，未判的 HLE-Diamond 保留在原分母。已核对[长度统计](../../abra-experiments/task-17-deepseek-1214/output-lengths.json)绑定上述合并结果。Suwen 另有 1 份已判分的 AutomationBench 作答缺计量，重判前两路长度统计题数分别为 2,679 和 2,677。

## 模型、环境与判分

- **作答服务。** [模型表](../../general-rollout/configs/models.json)使用 `ds41_1214_genbio_kdv1_tmp_router` 和 `deepseek-v4.1-flash-1214-genbio-kdv1`。服务只公布这个完整模型名，短名请求也返回完整名。按 [Task-17 KD](../../abra-experiments/task-17-deepseek-1214/t17-kd.json) 使用 max 思考档和原采样默认值。开发机走 `url`，沙盒只走 `sandbox_url`，不切换服务。
- **执行版本。** 工作区 `/SPXvePFS/users/wndai/abra-rollout` 使用 `main`，登记基线为 `50bdbec0fbf775edb3a4c477a30565d9d61cdf40`，模型登记提交 `902b5d251322e7e7733f7dc4cac398b3c9bd393a` 已推送至 `origin/main`。对照 Task-17 实跑提交 `002a4031654dc12e7e85a9ded93bfaa061ba2546`，基准适配器和版本目录无改动。正式运行提交与冻结配置见[执行记录](#执行记录)。外层复用 `/SPXvePFS/users/wndai/.codex/worktrees/task-13-omni/AbraNext` 的 `wndai/task-13-omni`，请求顶层固定 `257a67623ee1cbf0bb98f15806075146bbacda28`，核对[原镜像摘要](../../abra-experiments/task-17-deepseek-1214/t17-kd/build.json)。
- **评测协议。** 沿用[逐项数据版本、模板、工具和评分依据](../task-13-omni/datasets.md#公开评测速查)。相对外部榜，使用单采、三项固定子集和独立 DeepSeek 裁判。工具题使用隔离的离线容器，BrowseComp-Plus 仅开放本地检索，OfficeQA 使用本地公报，MMMU-Pro 不随机猜测。作答时限 10,800 秒。隐藏参考和测试与作答隔离，DeepSWE 仅收已提交补丁，同版干净容器独立测试 1,800 秒。
- **唯一裁判。** 新作答和历史重判均固定 `ds_flash_1214_kd` 的 `deepseek-v4.1-flash-1214`。已核对 [Task-17 KD 配置](../../abra-experiments/task-17-deepseek-1214/t17-kd.json)和 [Task-18 实际裁判记录](../../abra-experiments/task-18-deepseek-1017-kd/t18-deepseek-1017-kd/checks/judge.json)，服务、模型、当前裁判端点摘要一致。2026-12-17 16:40 UTC 回读两个模型列表，裁判仅列原版，作答仅列带 `-genbio-kdv1` 后缀的微调版。启动时两条判分路径均核对服务、端点摘要、请求与响应模型，身份不符停发该路。禁止混用微调版、Suwen 或 1017。固定[裁判参数](../../general-rollout/benchmarks/_llm_judge.py)为 minimal、温度 0、输出上限 32,768 tokens。

## 历史作答重判

四项每路固定 1,550 题。已按 [Task-17 合并规则](../../abra-experiments/task-17-deepseek-1214/retry_compare.py)核验原批和 Suwen 补跑的清单和生效裁决摘要。按样本去重，补跑只填首轮未决位置。下表为需新裁决的作答数，原裁判请求中的重试不增加样本。

| 分项 | 原版 KD | Suwen |
|---|---:|---:|
| BrowseComp-Plus | 115 | 117 |
| HLE-Diamond | 977 | 974 |
| AA-LCR | 100 | 100 |
| AA-OmniScience | 300 | 300 |
| **合计** | **1,492** | **1,491** |

- **选取原件。** 两路各保留 58 份规则零分，合计步限 64、截断 51、空答 1。Suwen 的 1 道 HLE-Diamond 无交付，保持未判。其余七项每路 1,129 题沿用原判。按原服务、分项、题号和采样序号绑定入选 Run、Session、Task、输入、参考和归档摘要，使用[原件回读](../../general-rollout/core/archive.py)从 AgenticFS 核验末答。缺件和摘要冲突隔离待审，禁止重采或按原分填补。
- **独立判分。** 使用 Task-19 实验目录的独立重判入口，复用[正式判分](../../general-rollout/core/grade.py)的清洗、提示、解析和重试规则，只更换裁判。给两路历史回答分设新裁判账本和受限存储，绑定原件及裁判身份，保留首次有效新裁决，重启只补未决。禁止向 Task-17 原目录写入或复用旧裁判缓存。[离线回放](../../general-rollout/core/replay.py)只核验已记录的判决，不能产生新裁决。公开结果只保存脱敏摘要。
- **核对。** 用离线用例检查错模型、错原件、误用旧缓存及重复派发。正式重判直接处理入选全集，逐份核对原答哈希、实际裁判身份、判定和离线复判。最终新裁决数加未决数应为 2,983，原有证据摘要保持不变。失败单列，不回退到 1017。

## 直接启动与并发控制

**全量单批直接按 128 路作答启动，最高 128。** 沿用 [Task-17 单路并发](../task-17-deepseek-1214/report.md#首轮并发)，独立验证 8，裁判合计 8，物理沙盒 136。作答和验证共用沙盒。新作答判分与两路历史重判共用裁判额度，优先处理新作答，其余额度补历史重判，调额先确认释放。共享配额按作答与全部裁判合计最多 136 核算。补跑也计入总量。

1. **执行前。** 按[登录说明](../../docs/abra-login.md)核实 `eval-pre` 身份、在途、可用额度和云端存量。冻结题单、服务、源码、镜像与超时，清除模板继承的普通和私密环境变量。用文件锁、提交前脱敏回执及固定 UUID，状态不明先查原 UUID。
2. **全量派发。** 不新增算术探针、IFBench 首题批次、分项单题门禁或重判试跑。复用已核验的镜像和服务回执。[跨批入口](../../general-rollout/core/campaign.py)核验复用的构建摘要，[分项派发](../../general-rollout/core/units.py)通过显式配置跳过首题门禁。保留版本核验、配额和审计，其他任务仍走原门禁。离线核对首轮在满额时能选出 128 题，无额外验证作答，重启不重复派发。按表中顺序跨项补位，运行中核对模型、思考、图像、工具、归档和判分。
3. **监测与调额。** 从启动起每分钟分项检查最近五分钟及当前在途，单列 DeepSWE。对比完成请求数、输出 token 吞吐、首响应等待中位数和 P95、未返回请求的等待时长、工具进度和剩余预算。若等待明显拉长且吞吐下降或会话停滞，立即收紧全局补位、降低作答目标，必要时暂停新增。全场吞吐正常也要处理单项拥塞。观察控制器确认值和实际在途回落，确认等待缓解、推进恢复后再逐步回升，最多 128。记录调额前后数据、保留、排队、实际运行、可派余量和加权空闲原因。
4. **卡滞取消与补跑。** 降并发只限制新增，须同时筛查已长时间无响应的旧请求。对照同路正常耗时、连续观测的首包或流式停顿、工具活动及剩余预算，排除正常长推理与测试。确认拥塞卡死且无有效交付时主动取消，避免等到整题超时。按 [Task-18 取消记录](../task-18-deepseek-1017-kd/plan.md#作答降并发与恢复)核实归属，平台按 Run 取消，仅当所有未完成会话均符合条件才执行。优先将多轮长任务分为可独立取消的 Run，仍按总并发派发。取消前后核对交付和终止证据，保留同 Run 已完成结果。确认终态及清理后，按原账本为受影响样本登记新尝试，低并发补跑，恢复时复用各次固定 UUID。
5. **失分与核销。** 保留首次有效作答，截断、步限、空补丁等模型失分不重采。基础设施异常每阶段最多补两次。[取消入口](../../abra-experiments/task-19-deepseek-1214-kd/cancellation.py)和[释放核验](../../general-rollout/core/reconcile.py)已适配拥塞取消，需留存取消意图、前后快照、无交付证明与释放回执。仅判分故障重放原件。明确额度耗尽暂停相关新增，继续安全收集。冲突和未决单列，保留原分母。复判、审计和资源归属核对完成后再核销本批资源并回读。

[Task-18 的监测教训](../task-18-deepseek-1017-kd/report.md)是总吞吐掩盖了 DeepSWE 的排队，减少其他任务后该项每轮等待中位数从约 107 秒降至 0.9 秒。[容量账本](../../general-rollout/core/allocation.py)已拒绝 `tool_slots`，`tool_reserved` 仅统计占用。按本任务限额离线穷举 1,161 种作答和验证占用组合，已放行且积压充足时可补满 128 个工具作答和 8 个验证，129 个作答槽的分配被拒绝。

## 对比与交付

按基准、题号和采样序号对齐，复核材料摘要，禁止首轮与合并结果重复计数。内部 `report.md` 分开列出两组对比。先在统一裁判下逐项比较微调版与两路原版的分差、共同判分数、同题胜平负、失分、未决和长度变化。再将同一历史回答的 1017 和 1214 裁决配对，按服务与分项列出原分、新分、分差和判定分歧，区分新未决与规则零分。OfficeQA 和 IFBench 补列严格指标。逐列抽查 case、sample、Session 和 Task，保留机器可读结果与证据入口。

按[报告规范](../../docs/evaluation-report.md)生成单份离线 [summary.html](summary.html)，标题注明版本、日期、11 项和每路 2,679 题。两表共用一份能力分类映射，服务列序统一为 **1214 GenBio KDv1（微调）、1214 KD（原版）、1214 Suwen**。

- **成绩表**按能力分类分组，分类按题单首次出现的顺序排列，类内保留题单顺序。展示百分比、得分分子与固定分母，次行写平均输出。AA 净分为答对数减答错数，部分正确及未尝试计零。四个模型裁判项仅展示三路统一由原版 1214 KD 判定的结果，表注说明统一裁判及未判分口径。不跨项合成总分。
- **轨迹长度表**按新裁决确定已判分集合，仅取有计量的已判分作答，逐题累计各轮输出，含思考和工具调用，排除输入、工具返回和全部裁判输出。跨分类按微调版均值全局降序，使用同一零起点刻度，列出各路统计题数、均值、中位数和 P95。全体统计用逐题数据重算，缺测不补零。逐格核对两表均值，断网检查桌面、手机和打印布局，清除运行身份和本机路径。

## 评测前已有的服务验收记录

以下验收在正式评测指令之前完成，Task-19 未重做探针。2026-12-17 UTC，开发机公网非流式与流式请求均返回 HTTP 200、预期答复和正常结束标记。私网已由 `eval-pre` 完成合成算术题，[验收回执](../../abra-experiments/service-checks/ds41_1214_genbio_kdv1_tmp_router/20261217/runs/8c1c5021-d93a-4aa0-b38a-e033a3338b46/verified.json)确认一次 HTTP 200，返回 42，思考、请求身份、私网地址和归档核验通过。Run `8c1c5021-d93a-4aa0-b38a-e033a3338b46` 已完成清理，不计入正式分母。登记后用框架重新生成同一请求，正文 SHA-256 与提交前回执一致。

## 执行记录

2026-12-17 UTC，工作区 `main` 的开发起点为 `078a68069cae3d5d7e74755c8bb4b4cf33f91f50`，提交时父版本为 `3f8ea6fe81f6cbf7e7a2d70702f5a1ce8d1bc698`。正式框架提交 `38cb23a7edf146f7a84d1bdc008d94e58524477f`，评测和报告提交已推送至 `origin/main`，三路报告版本为 `63f3d7714fad671191b28fcadc67ea1b10cd5f01`。使用 Python 3.12、Node 24.22.3、Abra CLI 0.1.14。评测解释器为 `.local/general-rollout/omni/py312/bin/python`，运行时加载 `.local/omni/main-extra`，云 SDK 路径仅用于盘点、构建和核销，避免干扰 AutomationBench 的独立 Python 3.13 环境。启动前 119 项离线测试通过。

- [预检](../../abra-experiments/task-19-deepseek-1214-kd/t19-deepseek-1214-kd/preflight.json)核对 eval-pre 账号、平台模板版本和镜像，清除 33 个普通环境变量与 25 个私密变量。另有两个外部 Run，各一会话。上海 FC 有两个存量模板、零活跃沙盒。用已有构建回执核对镜像，无新增探针或镜像任务。
- [主批配置](../../abra-experiments/task-19-deepseek-1214-kd/t19-deepseek-1214-kd.json)启用直接派发和多轮题独立 Run。[核对记录](../../abra-experiments/task-19-deepseek-1214-kd/t19-deepseek-1214-kd/checks/alignment.json)确认与 Task-17 两路顺序、输入、参考完全一致。16:51:15 首批派发，113 道 DeepSWE、15 道 OfficeQA 共 128 个独立 Run 全部接受。[首份回执](../../abra-experiments/task-19-deepseek-1214-kd/t19-deepseek-1214-kd/t19-main/runs/5baa6cd2-1b89-4c1a-bcd1-c329668db252/receipt.json)及同级目录记录固定 UUID。
- [分钟监测](../../abra-experiments/task-19-deepseek-1214-kd/monitor.py)在分析机增量读取请求、响应头、结束和工具事件。[观测记录](../../abra-experiments/task-19-deepseek-1214-kd/t19-deepseek-1214-kd/checks/minutes.jsonl)按分项保留近五分钟计数与输出量，等待分布按中位数、P95、最大值排列。响应头之后的在途时长只用于筛查。早期扫描期间新开始的请求用扫描结束时刻核对，首两次非空观测的负在途时长舍弃。[调额](../../abra-experiments/task-19-deepseek-1214-kd/regulate.py)根据分项等待、请求完成和输出变化调整新增作答，核对控制器确认及实际保留数。
- 16:53 启动[重判](../../abra-experiments/task-19-deepseek-1214-kd/rejudge.py)。[原件选择](../../abra-experiments/task-19-deepseek-1214-kd/records.py)按生效记录核对 1,492 份 KD 和 1,491 份 Suwen。新旧裁判调用同用 8 个进程间文件锁，新作答等待时暂停占用新名额的历史请求。两路历史重判各自保存原件绑定与判决，逐份在线判定后离线复判。重启复用原目录。原历史长度逐题重算与 Task-17 匹配。
- 17:14 本地编排进程退出。核对 128 份原回执及平台状态，126 个运行中、2 个已完成。17:17 起由独立进程按原账本接续，分钟监测保留。22:06 核对同一会话和同一沙盒回执后[重新收集](../../abra-experiments/task-19-deepseek-1214-kd/recapture.py)一份未完整归档的 HLE-Diamond，保留初次取件证据。
- 18:49 完成两路历史重判。[离线核验](../../abra-experiments/task-19-deepseek-1214-kd/verify_history.py)复核 2,983 份原件和新裁判记录。2,982 份有效，Suwen 有 1 份 HLE-Diamond 连续三次裁判截断，按约定单列。两路历史来源摘要与重判前一致。
- 22:46:33 最后一批派出，22:56:07 作答完成，23:00:54 新作答全部判完。共 1,633 个作答 Run 和 92 个独立验证 Run。未发现长期卡死且无交付的样本，未取消或补采。控制器正常退出，[额度账本](../../abra-experiments/task-19-deepseek-1214-kd/t19-deepseek-1214-kd/allocation.json)的目标、已生效与保留额度归零。
- 23:01 主批正式复判通过，[导出索引](../../abra-experiments/task-19-deepseek-1214-kd/t19-deepseek-1214-kd/t19-main/evaluation.json)覆盖 2,679 题。[审计](../../abra-experiments/task-19-deepseek-1214-kd/t19-deepseek-1214-kd/checks/audit.json)核对作答、裁判及图片，首判分数差异 0。[统一对比](../../abra-experiments/task-19-deepseek-1214-kd/comparison.json)覆盖 8,037 个独立会话。两表共 33 个成绩格、36 个长度格均逐格校验，320 至 1,320 像素断网预览及双页打印通过。收尾复跑 119 项框架测试和 6 项 FC 模拟测试，全部通过。
- 23:16 主批原件回读与核销完成，23:17 [整批核销](../../abra-experiments/task-19-deepseek-1214-kd/t19-deepseek-1214-kd/resources.json)通过。复用构建与本批共 1,726 个 Run 全部终态，上海 FC 存量模板未变，零活跃沙盒，零删除。

## 离线复核入口

使用 Python 3 运行 [publish.py](../../abra-experiments/task-19-deepseek-1214-kd/publish.py) 即可重新生成网页。脚本只读取仓库内的 [三路对比](../../abra-experiments/task-19-deepseek-1214-kd/comparison.json)、[运行统计](../../abra-experiments/task-19-deepseek-1214-kd/t19-deepseek-1214-kd/checks/operations.json)和[失分与分组统计](../../abra-experiments/task-19-deepseek-1214-kd/t19-deepseek-1214-kd/checks/declines.json)，无需凭据或逐题原件。

失分分析使用 `compare.py --declines` 按已归档的三路结果复算。AA 按发布方领域和子主题分组，生物相关涵盖健康与医学、生命科学。另将心理学、化学、地理与环境科学整体纳入复算，检查交叉领域分组对结论的影响。

从原始证据复核时，沿用上述解释器和原账本。[历史核验](../../abra-experiments/task-19-deepseek-1214-kd/verify_history.py)默认仅回放已有裁判记录。主批使用 `rollout certify` 校验归档、计量和判分。依次运行[分项运行统计](../../abra-experiments/task-19-deepseek-1214-kd/operations.py)和[三路对齐与计分](../../abra-experiments/task-19-deepseek-1214-kd/compare.py)，再生成网页，可从原始证据复现两表。只读复核无需重启控制器或在线重判。
