# Task-18 DeepSeek 1017 KD 评测执行计划

**已完成离线初始化，尚未提交评测。下一步先复核并发改动。** [需求](brief.md) · [实验配置](../../abra-experiments/task-18-deepseek-1017-kd/t18-deepseek-1017-kd.json) · [历史交集与成绩摘要](../../abra-experiments/task-18-deepseek-1017-kd/baseline.json)

## 启动前代码复核（待完成）

在 `/SPXvePFS/users/wndai/abra-rollout` 的 `main` 上，比较基线 `f68694a2f8ec20a63053db1962f1c38f8b577202` 与本地提交 `6b0bdf1931771d724f69803fa8a4ad25dd709bb1`。尚未推送。框架 116 项离线测试通过，代码复核仍待完成。启动前记录复核结论、证据及实际运行版本。

- 核对[容量账本](../../general-rollout/core/allocation.py)和[跨批调度](../../general-rollout/core/scheduler.py)。原作答预设保持 128，本实验显式上限 256。验证跨批调额、缩容、重启时排队、提交未确认和仍在途的占用不会提前释放，超配会被拒绝。
- 核对[派发](../../general-rollout/core/dispatch.py)和[控制器](../../general-rollout/core/controller.py)。工具作答与普通作答共用 256 槽，工具占用只统计。用合成积压验证 256 个工具作答与 16 个独立验证可以同时保留，已有 1 个验证时可补齐其余 15 个。复查[旧批次堵塞案例](../task-17-deepseek-1214/report.md#并发与调度)及冻结历史账本的回读。
- 沙盒上限 272 覆盖作答和独立验证。作答与裁判同网关、同档位，实际计费池未确认，按共享配额核算。共享服务上限 272 覆盖 256 作答和 16 裁判。验证两类额度各自生效，任一侧满载时不得挤占另一侧预留容量。

## 运行与验收

复用 [Task-17 冻结索引](../../abra-experiments/task-17-deepseek-1214/coverage.json)，受限路径为 `.data/pools/task-17-deepseek-1214/index.json`，摘要见实验配置。实验根目录为 `abra-experiments/task-18-deepseek-1017-kd/t18-deepseek-1017-kd`，已按[跨批入口](../../general-rollout/README.md#跨批采集入口)初始化，初始分配为零。先核对原账本，按现有目录接续。

1. 复核通过后，按[登录说明](../../docs/abra-login.md)核对 eval-pre 账号、在途余量、服务配额、模板净化与超时。外层使用 `/SPXvePFS/users/wndai/.codex/worktrees/task-13-omni/AbraNext` 的 `wndai/task-13-omni`，提交顶层固定 `257a67623ee1cbf0bb98f15806075146bbacda28`，通过构建对照核实镜像和真实生成。私网作答指定 DeepSeek 1017 KD、max。裁判沿用 Metagross 1017、minimal、温度 0、上限 32,768 tokens。
2. 用文件锁、固定 UUID 和提交前脱敏回执。单并发运行 `t18-deepseek-1017-kd-pilot` 的 1 道 IFBench，核验模型请求、思考回传、归档、评分和复判，正常零分可放行。该题计入分母。主批 `t18-deepseek-1017-kd-main` 其余 2,678 题，按配置优先派工具题，受阻时跨项补位。根据首批耗时、限流、排队和配额分档放量，核验多轮工具、图片和独立验证链路。按时间线分别报告保留、排队、实际并发、可派余量和空闲原因。
3. 模型失分不重采。仅判分失败时回放原件，核实的基础设施异常按框架上限受控恢复。明确额度耗尽时持久暂停相关新增提交，继续收集和独立判分。逐项复判，未决保留原分母。按原账本核对终态与归属，确认资源释放后核销。

## 全量结果与同题比较

本次按[现行公开协议](../task-13-omni/datasets.md#公开评测速查)跑满全部 11 项，保留冻结子集。按数据集、题号和采样序号与 Task-12 的 `task12-formal` 首次结果配对，核对双方清单、判分摘要及[交集摘要](../../abra-experiments/task-18-deepseek-1017-kd/baseline.json)。分母在评测前固定，禁止按成绩或交付状态缩小交集。

| 范围 | 分项与题数 | 合计 |
|---|---|---:|
| 两次共有 | DeepSWE 113、OfficeQA Pro 133、AutomationBench 120、Apex 12、ArXivMath 151、HLE-Diamond 1,000、AA-Omniscience 300 | 1,829 |
| 本次新增 | BrowseComp-Plus 150、MMMU-Pro 300、IFBench 300、AA-LCR 100 | 850 |

AutomationBench 按本次 120 题从历史 600 题中取交集，历史通过 68 题。OfficeQA 原始数据和评分器一致，本次沿用 Task-17 的检索、精度和推理格式指引。标注提示、输出预算、工具环境及裁判档位差异，避免将分差单独归因于服务。历史与本次均按各自冻结协议取分。

同一份 `summary.html` 先列全量结果，再列同题对比，两部分各含成绩表和轨迹输出长度表。按[报告规范](../../docs/evaluation-report.md)分别核对分母、指标和逐题输出量。交集两列使用同一题单，缺测单列。轨迹长度只计已判分且有计量的作答输出，按题累计后计算均值、中位数和 P95。内部报告逐列抽查并保留 case、sample、Session 和 Task 身份。
