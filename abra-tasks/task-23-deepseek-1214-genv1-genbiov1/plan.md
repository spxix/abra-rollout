# Task-23 DeepSeek 1214 GenV1 GenBioV1 评测计划

按[需求](brief.md)使用[独立批次配置](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/t23-deepseek-1214-genv1-genbiov1.json)。只新增 `deepseek-v4.1-flash-1214-genv1-genbiov1` 一路，正式派发以双入口真实生成、材料一致和资源预检通过为前提。

## 样本与判分

复用 Task-17 题池索引，SHA-256 为 `4a88705001c352846048a9654d4fc77e8c1c5ac4252034d8f62e162177588cde`。各项顺序、版本、工具和指标沿用 [Task-20 主批](../task-20-deepseek-1214-genv1/plan.md#对照与计分)。按题号、采样序号和摘要逐条核对顺序、输入和隐藏参考，排除训练数据。固定分母依次为 DeepSWE 113、OfficeQA 133、BrowseComp-Plus 150、AutomationBench 120、Apex 12、ArXivMath 151、HLE-Diamond 1,000、MMMU-Pro 300、IFBench 300、AA-LCR 100、AA-OmniScience 300。

相对[公开协议](../task-13-omni/datasets.md#公开评测速查)，本轮单采，包含三个固定子集，工具题离线，采用独立裁判和测试环境。DeepSWE 只验证已提交补丁，干净容器限时 1,800 秒。OfficeQA、IFBench 同报严格指标。BrowseComp-Plus、HLE-Diamond、AA-LCR 和 AA-OmniScience 使用原版 1214 KD，minimal 思考、温度 0、最多 32,768 tokens。AA-OmniScience 主指标为答对减答错的净分率。

复用 [Task-20 四路记录](../../abra-experiments/task-20-deepseek-1214-genv1/comparison.json)，逐列核对原件绑定、裁判身份及汇总。按共同已判题统计胜平负，分列失分原因。逐题累计已判且计量完整的回答输出，含思考与工具调用，排除输入、工具返回及裁判输出。保留 Suwen 历史未判与缺计量。按分项、模型列抽查样本和会话，复核离线网页的分数、长度、缺测与排版。

## 运行约束与验收

- 本仓库 `/SPXvePFS/users/wndai/abra-rollout` 使用 `main`，派生基线 `34746676abdcd58eae83f1c97a6f1cc290f4f242`，[模型表](../../general-rollout/configs/models.json)登记和评测框架冻结在 `dfb2ac2aa622b41162cbb2e0ac35ea180245639e`，未推送。外层复用 `/SPXvePFS/users/wndai/.codex/worktrees/task-13-omni/AbraNext` 的 `wndai/task-13-omni`，顶层显式固定 `257a67623ee1cbf0bb98f15806075146bbacda28`，核对[构建摘要](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/t23-deepseek-1214-genv1-genbiov1/build.json)和运行镜像。
- 开发机使用 `url`，沙盒仅使用 `sandbox_url`。同一模型、max 思考、默认采样、多轮思考回传。单轮输出上限 131,072，多轮每次 65,536，压缩触发线沿用原版 303,616。每题作答 10,800 秒。开发机验证流式和非流式短答，沙盒并发 1 验证同一合成题的实际请求、回答、环境净化、归档和判分，探针不计入正式分母。
- 复用已定标评分器、工具与沙盒链路。确认 eval-pre 身份、配额、模板、在途和云资源存量后，按主批题序连续补位。作答上限 128 路，独立验证和裁判各 8 路，物理沙盒上限 136。按分钟监测排队、保留、实际运行、可派发余量和请求耗时，拥塞时缩量，恢复后回升。持锁先记回执再提交，未确认先查原 UUID。
- 答错、拒答、提取失败、长度截断、空补丁及应用失败保留首份结果计零。核实的基础设施异常每阶段最多补两次，判分故障只重放原件。异常按最小范围隔离，明确额度耗尽即暂停共享额度的新增派发，继续安全收集。未知终止、身份冲突及缺件进入审计。全部判分后正式复判，逐题及运行身份核对通过才核销，回读所有 Run 与资源存量，保留公共及预存资源。

## 负载调节

[分钟观测与调节](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/records.py)沿用 Task-19 的分析机增量采集和调节程序。按分项比较近五分钟已完成请求的输出量、每请求耗时、首个 HTTP 响应头等待中位数及 P95、超一分钟未收到响应头的会话数、HTTP 错误、工具进展和完成题数。首响应头时间与完整生成时间分别判断。长请求只在结束时计入窗口输出，流式生成期间结合在途请求年龄观察。优先用本轮相同题型、相近负载窗口做决策，历史数据仅作参照。

拥塞时通过原账本降低新增作答上限，已开跑会话继续执行。记录目标变动与实际回落时刻，等实际负载降到目标后再判断效果。若延迟下降且总吞吐改善，保持较优档位。若减量无收益且服务稳定，逐步恢复并复核。调整期间保留验证、收集和判分能力，遵守原预算和首次作答规则。

## 执行记录

2026-12-19 UTC，[公网验收](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/probes/public.json)确认 EAS 登记的两条地址均匹配。同步本地受限文件的服务令牌后，模型列表、流式及非流式短答均 HTTP 200，返回模型匹配、思考非空、答案正确、正常结束。平台 CLI 0.1.14，Node 24.22.3，框架 120 项测试通过。当前[预检](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/t23-deepseek-1214-genv1-genbiov1/preflight.json)模板版本 `71d359eb6460681a`，清空 33 个普通与 25 个私密环境项。沙盒探针 [b200e3c3-be27-442b-a2d1-cf6967dccd79](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/probes/runs/b200e3c3-be27-442b-a2d1-cf6967dccd79/receipt.json) 于 16:28:55 [验收通过](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/probes/runs/b200e3c3-be27-442b-a2d1-cf6967dccd79/verified.json)，请求一次 HTTP 200，输出 117 tokens，答案 42，模型、实际端点、输入、镜像和归档核对一致，清理完成。已核对 2,679 题的顺序及材料摘要，516 题 DinD 隔离容器、2,163 题闭卷。

16:29:19 UTC [主批启动](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/t23-deepseek-1214-genv1-genbiov1/checks/launch.json)。[清单与协议对齐](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/t23-deepseek-1214-genv1-genbiov1/checks/alignment.json)通过，首批 113 道 DeepSWE 和 15 道 OfficeQA 的 128 份回执均受理，端点摘要一致。[批次状态](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/t23-deepseek-1214-genv1-genbiov1/t23-main/status.json)与[分钟观测](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/t23-deepseek-1214-genv1-genbiov1/checks/minutes.jsonl)分别记录平台状态和轨迹。运行入口为通用框架的 run，按原目录 t23-main 续接。使用 .local/general-rollout/omni/py312 解释器和 .local/omni/main-extra，云 SDK 只加到云盘点和框架测试进程，AutomationBench 使用独立 Python 3.13 环境。

[收尾程序](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/finish.sh)等待全量判分、控制器退出、额度清零和审计无未决，依次正式复判、[五路对照和网页生成](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/conclude.py)、原件回读和整批资源核销。四路历史回放逐项复现既有成绩，已判题数为 2,679、2,679、2,679、2,677。离线自对照校验覆盖全部 55 个分项成绩、60 个长度单元和 55 条抽查身份。

16:33:36 UTC，DeepSWE 可见作答从 111 到 112 路，滚动首响应头中位数从 2.35 秒升至 4.42 秒、P95 从 8.37 秒升至 12.61 秒，最近一分钟完成请求由 184 降至 139。按[调节记录](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/t23-deepseek-1214-genv1-genbiov1/checks/adjustments.jsonl)将作答目标从 128 调到 96，保留 128 个在途作答。[额度账本](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/t23-deepseek-1214-genv1-genbiov1/allocations.jsonl)分别记录目标、生效与实际占用。
