# Task-19 DeepSeek 1214 GenBio KDv1 评测计划

**本次新增 2,679 次计划作答。服务探针、历史题单和并发配置已核验，正式评测尚未启动。** 按[需求](brief.md)使用[通用 rollout 跨批入口](../../general-rollout/README.md#跨批采集入口)，复用 Task-17 的题单和两路历史结果。新实验目录为 `abra-experiments/task-19-deepseek-1214-genbio-kdv1/`，首次准备正式批次时创建。

## 固定题单与历史对照

以 [Task-17 覆盖清单](../../abra-experiments/task-17-deepseek-1214/coverage.json)为准，复用 `.data/pools/task-17-deepseek-1214/index.json`，SHA-256 为 `4a88705001c352846048a9654d4fc77e8c1c5ac4252034d8f62e162177588cde`。已用当前版本目录核验来源、去重和材料指纹，并核对两路历史首题与主批清单。11 项的项内顺序摘要、2,679 份输入与参考摘要均一致。新批每次派发前核对对应分片的输入和参考摘要，主批放行前合并首题与主批清单复核顺序和覆盖。

下表按主批优先级列出[历史合并成绩](../../abra-experiments/task-17-deepseek-1214/comparison-after-retry.json)。除净分外，数值为已确认答对或通过的题数。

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

历史 KD 已判 2,679 题，Suwen 取首轮及补跑合并后的 2,678 份有效判分，未判的 HLE-Diamond 保留在原分母。已核对[长度统计](../../abra-experiments/task-17-deepseek-1214/output-lengths.json)绑定上述合并结果。Suwen 另有 1 份已判分的 AutomationBench 作答缺计量，两路长度统计题数分别为 2,679 和 2,677。

## 模型、环境与判分

- **作答服务。** [模型表](../../general-rollout/configs/models.json)使用 `ds41_1214_genbio_kdv1_tmp_router` 和 `deepseek-v4.1-flash-1214-genbio-kdv1`。服务只公布这个完整模型名，短名请求也返回完整名。按 [Task-17 KD](../../abra-experiments/task-17-deepseek-1214/t17-kd.json) 使用 max 思考档和原采样默认值。开发机走 `url`，沙盒只走 `sandbox_url`，不切换服务。
- **执行版本。** 工作区 `/SPXvePFS/users/wndai/abra-rollout` 使用 `main`，登记基线为 `50bdbec0fbf775edb3a4c477a30565d9d61cdf40`，本地登记提交为 `902b5d251322e7e7733f7dc4cac398b3c9bd393a`，未推送。对照 Task-17 实跑提交 `002a4031654dc12e7e85a9ded93bfaa061ba2546`，基准适配器和版本目录无改动。启动前记录正式运行提交并冻结配置。外层复用 `/SPXvePFS/users/wndai/.codex/worktrees/task-13-omni/AbraNext` 的 `wndai/task-13-omni`，请求顶层固定 `257a67623ee1cbf0bb98f15806075146bbacda28`，核对[原镜像摘要](../../abra-experiments/task-17-deepseek-1214/t17-kd/build.json)。
- **评测协议。** 沿用[逐项数据版本、模板、工具和评分依据](../task-13-omni/datasets.md#公开评测速查)。相对外部榜，使用单采、三项固定子集和独立 DeepSeek 裁判。工具题使用隔离的离线容器，BrowseComp-Plus 仅开放本地检索，OfficeQA 使用本地公报，MMMU-Pro 不随机猜测。作答时限 10,800 秒。隐藏参考和测试与作答隔离，DeepSWE 仅收已提交补丁，同版干净容器独立测试 1,800 秒。
- **模型裁判。** BrowseComp-Plus、HLE-Diamond、AA-LCR 和 AA-OmniScience 共 1,550 题，统一使用 [Task-18 的原版 1214 KD 裁判](../task-18-deepseek-1017-kd/plan.md#裁判切换)，服务为 `ds_flash_1214_kd`，模型为 `deepseek-v4.1-flash-1214`。从首次冻结即写入独立裁判配置，固定[裁判参数](../../general-rollout/benchmarks/_llm_judge.py)为 minimal、温度 0、输出上限 32,768 tokens。启动前用合成正负对照验证模型身份、裁决和复判。禁止使用被测微调版自判或自动换裁判。Task-17 两路原分均由 1017 裁判给出，保留原分，不重判。四项差值同时受作答和裁判变化影响，另列其余七项的同口径结论。

## 并发与验收

**沿用 Task-17 单路额度，作答最高 128、独立验证 8、裁判 8、物理沙盒 136。** 作答与验证共用沙盒。按原 KD 路由保守共用配额时，作答与裁判合计上限 136。若确认账号额度独立，按[共享服务规则](../../general-rollout/README.md#环境档位与并发)单独核算。所有批次合计受上述上限约束。

[容量账本](../../general-rollout/core/allocation.py)拒绝旧字段 `tool_slots`。[控制器](../../general-rollout/core/controller.py)的 `tool_reserved` 只统计工具作答及独立验证占用。[派发器](../../general-rollout/core/dispatch.py)离线穷举 129 × 9 种作答和验证占用组合，各分项放行且积压充足时均能补满 128 个工具作答和 8 个验证。按上述限额模拟分配 129 个作答槽时，账本拒绝超配。实际运行量另用时间戳核实。

1. **提交前。** 按[登录说明](../../docs/abra-login.md)核对 `eval-pre` 身份、实际在途和可用额度。冻结模型、裁判、题单、镜像和超时预算，清除共享模板继承的普通与私密环境变量。盘点存量资源，校验构建对照。用文件锁、提交前脱敏回执和固定 UUID，提交不明先查原 UUID。
2. **小批与主批。** 并发 1 运行首道 IFBench，核对请求、思考回传、有效归档、判分与复判。正常失分可放行，首题计入分母。主批 2,678 题，按表中顺序跨项补位。先按 Task-17 单路首档 64 作答观察多轮耗时、限流、积压与超时，确认余量后最多至 128，拥塞时回调。各分项先核实对应的工具、图像、模型裁判或独立验证链路。记录保留、排队、可见运行、可派余量和加权空闲原因。
3. **异常与核销。** 保留首次有效作答，按协议处理截断、步限、超时、空补丁等失分。仅核实的基础设施故障可受控补跑，每阶段最多补两次。判分异常只重放已验哈希的原件。明确额度耗尽时持久暂停该额度的新增请求，继续安全收集。冲突或未交付单列待审，保持原分母。复判和审计完成后核对全部 Run 终态、资源归属与零引用，再核销本批资源并回读。

## 对比与交付

按基准、题号和采样序号对齐，复核材料摘要，禁止首轮与合并结果重复计数。内部 `report.md` 按项列出微调版对两路历史结果的分差和共同判分题数，统计同题胜、平、负以及失分、未决和长度变化。OfficeQA 和 IFBench 补列严格指标。逐列抽查 case、sample、Session 和 Task，保留机器可读结果与证据入口。

按[报告规范](../../docs/evaluation-report.md)和 [Task-17 示例](../task-17-deepseek-1214/summary.html)生成单份离线 `summary.html`，标题注明版本、日期、11 项和每路 2,679 题。两表列序统一为 **GenBio KDv1、1214 KD、1214 Suwen**。

- **成绩表**按题单顺序展示百分比、得分分子与固定分母，次行写平均输出。AA 净分为答对数减答错数，部分正确及未尝试计零。标记四个模型裁判项，表注写明微调版用 1214 KD、两路历史结果用 1017，并说明未判分口径。不跨项合成总分。
- **轨迹长度表**仅取有计量的已判分作答，逐题累计各轮输出，含思考和工具调用，排除输入、工具返回和裁判。按微调版均值降序，使用同一零起点刻度，列出各路统计题数、均值、中位数和 P95。全体统计用逐题数据重算，缺测不补零。逐格核对两表均值，断网检查桌面、手机和打印布局，清除运行身份和本机路径。

## 服务验收记录

2026-12-17 UTC，开发机公网非流式与流式请求均返回 HTTP 200、预期答复和正常结束标记。私网由 `eval-pre` 单并发执行合成算术题，[验收回执](../../abra-experiments/service-checks/ds41_1214_genbio_kdv1_tmp_router/20261217/runs/8c1c5021-d93a-4aa0-b38a-e033a3338b46/verified.json)确认一次 HTTP 200，返回 42，思考、请求身份、私网地址和归档核验通过。Run `8c1c5021-d93a-4aa0-b38a-e033a3338b46` 已完成清理，不计入正式分母。登记后用框架重新生成同一请求，正文 SHA-256 与提交前回执一致。
