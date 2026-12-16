# Task-17 双服务评测执行计划

**已登记两个服务，待新会话在 eval-pre 同时启动。** 本任务尚未提交 Run。按[需求](brief.md)用 [general-rollout 跨批入口](../../general-rollout/README.md#跨批采集入口)运行两组独立实验。每路目标 128 作答并发，共享资源按实际余量分配。

## 题单与派发顺序

从 [Task-13 正式协议](../task-13-omni/datasets.md#公开评测速查)和[取题规则](../../abra-experiments/task-13-omni/sample.py)生成一份受限索引，保留项内原题序。三项固定子集沿用原样，不重抽。第七轮的 512 道公开回归题和 800 道训练题不适用于本次评测。两路均关闭训练，按[版本目录](../../general-rollout/configs/pools.json)校验来源、材料、各项计数与有序索引 SHA-256。只输出摘要。

| 优先级 | 分项 | 框架标识 | 每路题数 |
|---:|---|---|---:|
| 1 | DeepSWE | `deepswe` | 113 |
| 2 | OfficeQA Pro | `office` | 133 |
| 3 | BrowseComp-Plus | `browsecomp` | 150 |
| 4 | AutomationBench | `automation` | 120 |
| 5 | Apex 2025 | `apex` | 12 |
| 6 | ArXivMath | `arxivmath` | 151 |
| 7 | HLE-Diamond | `hle_diamond` | 1,000 |
| 8 | MMMU-Pro Vision-only | `mmmu_pro` | 300 |
| 9 | IFBench | `ifbench` | 300 |
| 10 | AA-LCR | `aa_lcr` | 100 |
| 11 | AA-OmniScience Public | `aa` | 300 |

主批优先派发耗时长的工具题，让独立验证和其他作答重叠。分项首题验收、镜像准备、工具槽或限流阻塞时，立即扫描后项补位，解除后恢复优先级。不要等整项结束再启动下一项。

## 版本与服务

工作区 `/SPXvePFS/users/wndai/abra-rollout` 的 `main` 登记基线为 `d73cc21e53b7bb5aa3db9a12177baed8023113df`。执行前记录实际框架提交。外层使用 `/SPXvePFS/users/wndai/.codex/worktrees/task-13-omni/AbraNext` 的 `wndai/task-13-omni`，核验远端后在请求顶层固定 `257a67623ee1cbf0bb98f15806075146bbacda28`。两路先完成构建对照，核对镜像摘要一致，再启动评测。历史[构建记录](../../abra-experiments/task-16-general-rollout/t16-b05/build.json)仅供核对。

两路均从[模型配置](../../general-rollout/configs/models.json)指定服务，请求 `deepseek-v4.1-flash-1214`，思考档位 `max`，使用相同的默认采样策略。凭据由框架从对应私有配置加载。

| 服务 | 开发机 | 沙盒 | 实验目录名 |
|---|---|---|---|
| `ds_flash_1214_kd` | `url` | `sandbox_url` | `t17-kd` |
| `ds_flash_1214_suwen` | `url` | `url` | `t17-suwen` |

HLE-Diamond、AA-OmniScience、AA-LCR 和 BrowseComp-Plus 沿用 `ds41_metagross_tmp_router` 的 `deepseek-v4.1-flash-1017` 和[原裁判配置](../../general-rollout/benchmarks/_llm_judge.py)。保留独立 DeepSeek 裁判与发布方裁判的差异，其余项目沿用原评分器。Suwen 开发机响应名为 `deepseek-flash`。首题分别核对请求模型、归档模型、响应别名和思考回传。保留原模型校验，若归档身份不符，隔离该路核查。别名本身无法确认后端版本。

## 并行启动与恢复

1. 按[登录说明](../../docs/abra-login.md)核对账号、租户、owner、实际在途、沙盒余量、服务额度、模板环境净化和超时。先查已有回执和资源归属。实验放在 `abra-experiments/task-17-deepseek-1214/` 下，各自使用上表目录、独立锁、固定 UUID 回执、配额账本和结果。批名用各自目录名加 `-pilot` 或 `-main`。重启从原目录接续，提交状态不明先查原 UUID。
2. 两路并行，各以并发 1 跑同一道 IFBench 首题。独立完成提交、归档、评分与复判，验收合格即放行本路。正常零分也可通过。首题计入分母，主批各余 2,678 题。工具、图像和独立测试链路在相应分项首批核实。
3. 使用 `allocate` 与 `run` 分路调额。两个实验的账本不会自动合计，统一核算平台余量、在途保留和实际共享额度。余量允许时先各 64 作答、24 工具，再按实测延迟、限流和可用资源升至各 128 作答、48 工具。独立验证共 16、裁判共 16，初始各路各 8。验证占工具和沙盒，满配需容纳 256 作答及最多 16 验证。容量不足时等分可用余量，释放确认后再转配。服务和裁判按真实额度关系配置，密钥不同不能证明配额独立。
4. 按[工作区规则](../../AGENTS.md#连续派发与故障隔离)隔离异常。额度耗尽暂停共用该额度的新增提交，独立服务继续。模型失分不重采，仅判分故障重放归档原件。核实为基础设施故障才按框架上限补跑。未决保留在原分母。

## 交付与进展

首题启动后回报两路 Run ID、实际并发及共享余量。记录冻结摘要和正式运行身份。按分项核验两路题集一致，报告配对差异、有效评分、未决、耗时、实际并发、输入及输出 TPM 和缓存命中。按每百万 tokens 未命中输入 0.30 美元、缓存读取 0.006 美元、输出 1.20 美元估算作答费用。缓存命中从总输入扣除，缺测单列，裁判另计。两路分别核销并核对共享资源后交付报告。

2026-12-16 已用模拟索引验证两路各自的分片覆盖、优先级和 64、128 两档配额。正式题单、平台余量与沙盒链路待启动时核验。
