# Task-18 DeepSeek 1017 KD 评测执行计划

**按用户最新要求收口到 DeepSWE 113 题，沿用原账本与原始提交。** [需求](brief.md) · [实验配置](../../abra-experiments/task-18-deepseek-1017-kd/t18-deepseek-1017-kd.json) · [历史交集与成绩摘要](../../abra-experiments/task-18-deepseek-1017-kd/baseline.json)

## 启动前代码复核

**计划阻断项为零，放行。** 在 `/SPXvePFS/users/wndai/abra-rollout` 的 `main` 上复核 `f68694a2f8ec20a63053db1962f1c38f8b577202` 至 `6b0bdf1931771d724f69803fa8a4ad25dd709bb1` 的改动。运行提交为本地 `50bdbec0fbf775edb3a4c477a30565d9d61cdf40`，未推送。框架 116 项和云端模拟 6 项均通过。

- [容量账本](../../general-rollout/core/allocation.py)按目标、生效、保留三者最大值计费，重启保留上次授权。[跨批调度](../../general-rollout/core/scheduler.py)和手工分配共用容量核验。五维超配拒绝、缩容未确认、重启及部分释放后跨批转移通过。旧预设仍为 128。按保留的五个维度复算 [Task-17 KD 的 870 条分配记录](../../abra-experiments/task-17-deepseek-1214/t17-kd/allocations.jsonl)，全部一致。
- [控制器](../../general-rollout/core/controller.py)保留排队、提交未确认及仍在途的占用。工具占用仅统计，[派发](../../general-rollout/core/dispatch.py)不再受[原工具额度堵塞](../task-17-deepseek-1214/report.md#首轮并发)。在纯工具积压下穷举 4,369 种作答与验证占用组合，均可补满 256 作答和 16 验证，含已有 1 个验证时补 15 个。沙盒按作答加验证计，共享服务按作答加裁判计，各 272，独立验证及裁判各限 16。

**编码实现备忘（不改并发计划）。** 实验未配置自动阶梯，沿用现有手工调额入口。工具计数包含验证，实际并发另按区间核实。并发源码无需修改。

## 运行与验收

复用 [Task-17 冻结索引](../../abra-experiments/task-17-deepseek-1214/coverage.json)，受限路径为 `.data/pools/task-17-deepseek-1214/index.json`，摘要见实验配置。实验根目录为 `abra-experiments/task-18-deepseek-1017-kd/t18-deepseek-1017-kd`，已按[跨批入口](../../general-rollout/README.md#跨批采集入口)初始化，初始分配为零。先核对原账本，按现有目录接续。

1. 复核通过后，按[登录说明](../../docs/abra-login.md)核对 eval-pre 账号、在途余量、服务配额、模板净化与超时。外层使用 `/SPXvePFS/users/wndai/.codex/worktrees/task-13-omni/AbraNext` 的 `wndai/task-13-omni`，提交顶层固定 `257a67623ee1cbf0bb98f15806075146bbacda28`，通过构建对照核实镜像和真实生成。私网作答指定 DeepSeek 1017 KD、max。裁判使用 `ds_flash_1214_kd` 的 `deepseek-v4.1-flash-1214`，minimal、温度 0、上限 32,768 tokens。
2. 用文件锁、固定 UUID 和提交前脱敏回执。单并发运行 `t18-deepseek-1017-kd-pilot` 的 1 道 IFBench，核验模型请求、思考回传、归档、评分和复判，正常零分可放行。该题计入分母。主批 `t18-deepseek-1017-kd-main` 其余 2,678 题，按配置优先派工具题，受阻时跨项补位。按最新要求直接分配 256 个作答槽，跟踪限流、排队和配额，核验多轮工具、图片和独立验证链路。按时间线分别报告保留、排队、实际并发、可派余量和空闲原因。
3. 模型失分不重采。仅判分失败时回放原件，核实的基础设施异常按框架上限受控恢复。明确额度耗尽时持久暂停相关新增提交，继续收集和独立判分。逐项复判，未决保留原分母。按原账本核对终态与归属，确认资源释放后核销。

### 2026-12-17 执行记录（UTC）

- 09:32 确认 eval-pre 的 rollout-01 身份，全账号在途 0。上海 FC 存量模板 2、活跃沙盒 0。冻结清单摘要 `fcc677c8…b574`，无待同步的逐题镜像。CLI 0.1.14、Node 24.22.3。按 [预检](../../abra-experiments/task-18-deepseek-1017-kd/t18-deepseek-1017-kd/preflight.json)清空模板环境 33 项、密钥变量 25 项。作答与裁判额度账本均未暂停。
- 09:34 [构建对照](../../abra-experiments/task-18-deepseek-1017-kd/t18-deepseek-1017-kd/build.json)核实 SHA、镜像摘要与真实生成。09:35 至 09:36 IFBench [首题](../../abra-experiments/task-18-deepseek-1017-kd/t18-deepseek-1017-kd/t18-deepseek-1017-kd-pilot/accepted.json)单并发通过。Run `c7a2f229-f8e0-47bb-821c-8459f6a75e7b`，1 次 HTTP 200，思考回传匹配，首响应 512 ms，模型调用 41.6 秒，输出 4,719 token，正常结束、归档与复判一致，得 1 分。首题额度已归零。
- 复现使用[跨批入口](../../general-rollout/README.md#跨批采集入口)，评测解释器仅追加本地 `.local/omni/main-extra`，AutomationBench 使用独立 Python 3.13 环境。构建与整批核销使用云环境。批次首次生成清单后只按原目录续跑。作答预算 10,800 秒，平台单次超时留出 1,200 秒，Run 另留 3,600 秒且闭卷总时限至少 27,600 秒。
- 09:37:54 复查全账号在途为零。09:39:21 完成[主批清单](../../abra-experiments/task-18-deepseek-1017-kd/t18-deepseek-1017-kd/t18-deepseek-1017-kd-main/manifest.sha256)，与首题合计 2,679 题，全部输入与参考摘要和 Task-17 KD 相同。09:39:26 直接按[分配账本](../../abra-experiments/task-18-deepseek-1017-kd/t18-deepseek-1017-kd/allocations.jsonl)执行主批，作答 256、验证 16、裁判 16。09:39:27 首次保留 256 个工具作答，其中 DeepSWE 113、OfficeQA 133、BrowseComp-Plus 10。

### 裁判切换

**四项模型裁判统一为 1214 KD。** 09:46 至 09:48，原 Metagross 1017 对两道 BrowseComp-Plus 返回 5 次 HTTP 503，没有有效判定。09:48:15 暂停新增裁判请求。EAS 查无该服务，其他原版 1017 候选返回 503 或 403。GenBio 1017 是被测微调版，未用作裁判。09:57:45 用原参数实测 1214 KD，模型名、正常终止及合成答案均通过。

保留冻结的提交清单和旧请求证据。经用户指定，[裁判入口](../../abra-experiments/task-18-deepseek-1017-kd/judge.py)仅对主批判分、复判和相应额度检查加载[新裁判记录](../../abra-experiments/task-18-deepseek-1017-kd/t18-deepseek-1017-kd/checks/judge.json)，绑定主批清单、入口及端点摘要。原 5 次传输失败与 1 份隔离记录归入审计，原判分回执保留在对应受限目录的 `judge-metagross-503`。10:00:24 按原 UUID 账本接续，作答、独立验证和裁判恢复 256、16、16 上限。两份受影响的原答均重放判分。10:00:50 已对 4 份 1214 裁决核对模型和服务并离线复判一致。未改作答配置、框架源码或旧批次。主批的 `run`、`certify` 和 `report` 经该入口执行，其余操作仍走原框架。

### 作答降并发与恢复

09:43:49 观测到 256 路作答。10:15 调低目标后在途仍长期超过 220。按[请求记录](../../abra-experiments/task-18-deepseek-1017-kd/t18-deepseek-1017-kd/checks/throughput.jsonl)统计最近一个完整五分钟窗口，10:15 每分钟结束的请求合计输出约 17.6 万 token，12:16 降至 2.9 万，响应头耗时 P95 达 2,665 秒。11:54 至 12:16 主批已判分数停在 52。

12:19:38 暂停新增作答，12:20:56 核对 64 个在途作答 Run 的归属、会话和产物。仅取消所有未完成会话都符合以下条件的 Run：已运行至少 9,000 秒，曾等待响应头至少 600 秒或单个在途请求已达 3,600 秒，且没有完成信号或已交付产物。另 4 个 Run 含持续推进的作答，保留收集。

12:26:48 已取消 60 个 Run 并逐个确认清理完成。用[前后快照](../../abra-experiments/task-18-deepseek-1017-kd/t18-deepseek-1017-kd/checks/cancellation/)核对取消事件、沙盒终止、模型终止原因和交付件。保留同批 18 份完整作答与成绩。216 个中断会话均无有效交付，其中 131 份无最终回答、85 份无提交补丁。6 份另有未提交的工作区差异，仅属诊断产物。按原 Run 保存证据及释放记录，按框架上限补跑，不计模型零分。12:27:57 重新分配 128 个作答槽，其中保留 8 个在途、补入 120 个，验证和裁判各 16。采样参数、作答预算和评分协议保持不变。

### 后续调额与评测范围

12:31:11 观测到 128 路实际作答。12:44 开始收紧补位。13:15 用户重新授权最高 256 并发。使用框架的分项暂停功能，在其他题组之间调整补位顺序，按[调度记录](../../abra-experiments/task-18-deepseek-1017-kd/t18-deepseek-1017-kd/checks/balance.jsonl)依次分配 148、180、204、228、256 路，中间短时调至 246。DeepSWE 始终可派发。各题组共享服务，补位会增加并行处理的请求量。

14:24:05 用户要求先完成 DeepSWE，立即停止其他 10 项新增派发。DeepSWE 已提交 113 题，已判 32 题，余下 81 题均在作答中。14:25 用户将范围缩为仅 DeepSWE。按归属与状态逐个取消其余题组的在途作答，保留已完成结果。范围外取消单独登记，不重跑、不计零，不计入本次分母。

### DeepSWE 专项运行与补跑

14:32:04 已取消范围外 118 个 Run，另有 7 个已完成。158 个中断会话均无交付，按[用户缩减范围](../../abra-experiments/task-18-deepseek-1017-kd/t18-deepseek-1017-kd/checks/deepswe-only/withdrawn.json)退出，不作基础设施重试。保留原清单和所有已完成的回答与评分。主批按原 UUID 接续 DeepSWE 收集和独立验证，其他单元停止新增派发。DeepSWE 无模型裁判，停发范围外裁判请求。

14:34 起按用户追加要求，单独复核 DeepSWE 每一份作答超时记录。只选首轮标签为 `timeout` 且回执确认 10,800 秒预算耗尽的题。沿用 [Task-11 超时补跑](../../abra-experiments/task-11-general-eval-refactor/timeouts.py)和 [Task-17 子集派发](../../abra-experiments/task-17-deepseek-1214/retry_run.py)的办法。补跑账本在原实验目录内，逐份引用原始输入和参考，核对哈希、服务、模型、推理档位、工具、执行提交、镜像、运行预算和已通过的主批协议。原结果保留，不按分数择优。独立测试超时时只重放已归档补丁。

每分钟按 DeepSWE 的[会话计量](../../abra-experiments/task-18-deepseek-1017-kd/t18-deepseek-1017-kd/checks/deepswe-throughput.jsonl)监控已返回请求的等待、出字速度和在途响应。作答额度从 96 降至 68、64、48、12，按实际余量给补跑分配独立小批。14:46:49 开始[首批 6 份超时补跑](../../abra-experiments/task-18-deepseek-1017-kd/t18-deepseek-1017-kd/t18-deepswe-timeout/scope.json)，原批当时约 36 路作答。独立验证跨批合计上限 16。

15:30:31 主批 113 题已判分。15:30:46 对新增 5 道作答超时题补跑。16:33 用户要求收尾，停止最后 2 个 Run 中 3 份未完成补跑，保留首轮超时。16:35:42 确认本任务全部终态，见[内部报告](report.md)。

## DeepSWE 同题比较与核销

以主批冻结清单中 DeepSWE 的 113 题为唯一交付范围。按数据集、题号和采样序号核对 Task-12 的首次结果及[配对摘要](../../abra-experiments/task-18-deepseek-1017-kd/baseline.json)。保留原始 11 项清单。仅对范围内样本调用框架的轨迹核验与判分回放，单独保存结果，不将原主批标为全量完成。逐 Run 核验终态、清理与沙盒退出，核对额外资源和并发账本。

按[报告规范](../../docs/evaluation-report.md)在唯一一份 `summary.html` 中并列两次同题成绩与输出长度。轨迹长度只计已判分且有计量的作答输出，按题累计后计算均值、中位数和 P95。内部报告注明提示、终止与验证条件，抽查两列的 case、sample、Session 和 Task 身份。
