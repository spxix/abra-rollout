# Task-11 通用 rollout 框架验收报告

**验收通过。** 专享 DeepSeek（`deepseek-v4.1-flash-1017`）完成七项固定分母 **2,309/2,309** 题结算，零缺测、零未决审计、零待核销云资源。闭卷四项（1,463 题）中三项高于基线，HLE-Diamond 低 1.10 个百分点；工具三项（846 题）原正式单次运行受模型首包长等待影响得 **485/846（57.33%）**，按授权对两侧作答时间耗尽样本补跑并锁定首次未超时结果后为 **529/846（62.53%）**，比同口径 Task-10（519/846）多得 10 分。

## 七项评测成绩与双口径对照

每题单次采样（`sample=1`），贯通首题计入原分母。数学两项和 HLE 目标输出上限为 131,072 token，主基线采用 Task-9 对 Task-8 DeepSeek 的离线截断复算；AA 对照修订后的 Task-8，净指数按 `(正确 − 错误) / 300 × 100` 计算（变化单位为指数点，其余各项为百分点）；工具三项对照 [Task-10 同后端正式来源](../task-10-dind/report.md)，表中同时列出单次原正式成绩与双侧首次未超时条件成绩（`原始 → 条件更新`）。

| 指标 | 已结算 / 分母 | 对照基线（原始 → 条件） | 本轮成绩（原始 → 条件） | 条件变化 | 条件配对（同对 / 同错 / 失分 / 新增） |
|---|---:|---:|---:|---:|---|
| ArXivMath | 151/151 | 75（49.67%） | **89（58.94%）** | +9.27 | 65 / 52 / 10 / 24 |
| Apex 2025 | 12/12 | 7（58.33%） | **9（75.00%）** | +16.67 | 7 / 3 / 0 / 2 |
| HLE-Diamond | 1,000/1,000 | 244（24.40%） | **233（23.30%）** | −1.10 | 160 / 683 / 84 / 73 |
| AA 公开版净指数 | 300/300 | +1.00（净 +3） | **+1.33（净 +4）** | +0.33 点 | 四分类分布见下文 |
| DeepSWE v1.1 | 113/113 | 84 → 84（74.34%） | 77 → **87（76.99%）** | +2.65 | 76 / 18 / 8 / 11 |
| OfficeQA Pro 零容差 | 133/133 | 84 → 85（63.91%） | 78 → **86（64.66%）** | +0.75 | 77 / 39 / 8 / 9 |
| OfficeQA Pro 1% 容差 | 133/133 | 95 → 97（72.93%） | 91 → **101（75.94%）** | +3.01 | 91 / 26 / 6 / 10 |
| AutomationBench v1.0.6 | 600/600 | 335 → 338（56.33%） | 317 → **341（56.83%）** | +0.50 | 302 / 223 / 36 / 39 |

工具三项按 OfficeQA 1% 容差合计，原正式运行为 514 对 485（−3.43 个百分点，配对 427 / 274 / 87 / 58），双侧未超时条件更新后为 519 对 529（+1.18 个百分点，配对 469 / 267 / 50 / 60）；双方原本均未耗尽作答时间的 765 对中，Task-11 同样以 478 对 471 领先 7 分。单次原正式结果保留实际运行期的超时影响，条件比较用于衡量排除作答时间耗尽后的协议与代码表现。与外部公开榜的采样次数、工具环境及替代裁判差异见[实施计划](plan.md#协议与固定分母)。

## 失败分类与逐列抽查

- **闭卷四项失败分布。** ArXivMath 失分 62 题，含正常判错 55、输出触及 131,072 上限截断 7；Apex 失分 3 题均为正常判错，零截断；HLE-Diamond 失分 767 题，含裁判判错 691、作答长度截断 58、裁判满三次实际返回均截断无有效裁决（`judge_failed`）18；AA 公开版 300 题分布为正确（A）115、错误（B）111、部分正确（C）13、未答（D）61。
- **工具三项失败分布。** DeepSWE 原正式批失分 36 题，含官方测试未通过 21、作答到期空补丁 12、独立测试 1,800 秒超时 2、补丁应用失败 1；未超时补跑后 12 道空补丁清零，失分 26 题为测试未通过 23、独立测试超时 2、应用失败 1。OfficeQA（同批回答双容差判分）原正式批 1% 容差未通过 42 题（含 16 题作答到期，零容差未通过 55 题）；未超时补跑后 1% 容差未通过 32 题，另有 15 题仅过宽容差（零容差未通过 47 题）。AutomationBench 原正式批未全通过 283 题（含 33 题作答到期；112 题触及 50 步上限，其中 41 题按官方终态断言得分）；未超时补跑后未全通过 259 题（共 116 题触及 50 步上限）。

下表逐列抽查样本均为 `sample=1`，完整配对与历史来源见[原正式配对](../../abra-experiments/task-11-general-eval-refactor/comparison/primary.json)与[双侧未超时配对](../../abra-experiments/task-11-general-eval-refactor/timeouts/matched.json)。

| 基准与抽查类别 | case | sample | 本轮结果 | Session ID | Task ID |
|---|---|---:|---|---|---|
| ArXivMath（新增得分） | `arxiv-0001` | 1 | 1（`correct`） | `ses_01M96P28WH5TP64WNFP4A337F5` | `run_01M96P2D7S84S57KQ52EKVA3ME` |
| Apex 2025（新增得分） | `1` | 1 | 1（`correct`） | `ses_01M96P281A3CHJC5C7V4X70AAB` | `run_01M96P2C749MJ9MZFY6XYFXWKP` |
| HLE-Diamond（有效正确） | `hle-diamond-0010` | 1 | 1（`yes`） | `ses_01M96S3Y3X9ETTZGCKFHNBZZSQ` | `run_01M96S40BZSEXY3ZMSQP78K6MW` |
| HLE-Diamond（三次裁判截断） | `hle-diamond-0069` | 1 | 0（`judge_failed`） | `ses_01M96TAY358Z2J5WBHWEKPYM5F` | `run_01M96TB0B6JK7BH0BEN4JMZ38H` |
| AA 公开版（未答转正确） | `aa-0001` | 1 | +1（`A`） | `ses_01M96P2CX3ZMYQMXEBB3FWZ44E` | `run_01M96P2H7J2EKXQ5FCCJSZ97HC` |
| DeepSWE（原正式通过） | `abs-module-cache-flags` | 1 | 1（`correct`） | `ses_01M96P2CMMY403Z6K6RW0BHPRK` | `run_01M96P2GQS0JRA9RDEEFNH0CQZ` |
| DeepSWE（原到期补跑通过） | `bandit-incremental-cache-control` | 1 | 1（`correct`） | `ses_01M97MN2RZB0JW8XRNPYGQY09K` | `run_01M97MP74S3M0ZP555BXVJSS3C` |
| OfficeQA（零容差 0 / 1% 容差 1） | `office-4` | 1 | 0 / 1 | `ses_01M96PQSCSNTWS59QXSBPJ4E4V` | `run_01M96PS0VZHX2EDAQQV1NCG691` |
| AutomationBench（严格全通过） | `sales-501` | 1 | 1（`correct`） | `ses_01M96P2GA3JR8YBETVSPR90B0Z` | `run_01M96P2JP8WFHC5HB4JZVRPJ7W` |

## 框架重构与调度验收

- **代码精简与分层。** [新框架](../../general-rollout/README.md)非测试 Python 源码从 5,138 行降至 4,868 行（净减 5.3%，不含后期新增的裁判恢复与默认异常统计时为 4,470 行、减 13.0%），命令行入口从 1,532 行缩至 97 行，按编排核心、平台/云后端与基准适配拆分；外层 `AbraNext` 通用模式生产文件净减 66 行，移除生产路径故障演练与按镜像维护的差异特例。
- **协议与双后端兼容。** [历史复算](../../abra-experiments/task-11-general-eval-refactor/gates/history.json)逐题匹配 Task-8、Task-10 与 Task-4 GPQA 共 3,353 题次的分值和失败分类。工具三项默认走 DinD；[显式 FC 兼容批](../../abra-experiments/task-11-general-eval-refactor/task11-fc/report.json)三项各一题独立结清并完成九个临时模板与派生标签回读核销（其中 OfficeQA 与 AutomationBench 样本仅覆盖作答预算到期收尾路径）。
- **调度效率与资源核销。** 尚有待派题阶段作答槽时间加权预留率为 98.75%，计入长尾收尾后全程为 90.13%（低于 Task-8 的 95.98%）；慢模型裁判与确定性评分共用本地判分线程，归档后待判峰值达 228 题，全程吞吐未较历史提速。[默认异常报告](../../abra-experiments/task-11-general-eval-refactor/timeouts/diagnostics.json)已原生输出各基准异常率、耗时分位数及基线同题分差。[最终盘点](../../abra-experiments/task-11-general-eval-refactor/inventory/2026-12-07T08-05-39.985311+00-00.json)确认零在途运行、零活跃 FC 实例，受保护模板与 108 个原版镜像摘要完好。

## 修复与超时归因结论

- **工具兼容修复。** AutomationBench 已修复对象参数校验误拒与工具异常反馈覆盖，本轮 600 条正式轨迹零检出同类参数误拒。
- **裁判传输恢复。** HLE 对 16 道受网关 504 或读取超时影响的样本沿用原作答补足有效裁决，得分由 229 修订为 233；流式小批首事件等待仍达 694～734 秒，未见稳定性优势，默认保留非流式并将传输故障独立退避。
- **作答超时归因。** Task-10 补跑 20 题、Task-11 补跑 61 题均按各自原版本与原时限一次未超时完成。Task-11 原超时组有 **96.5%** 的作答墙钟时间消耗在收到模型响应头之前（首请求超过 60 秒的 57 题中有 56 题最终到期），同版本补跑时首请求等待中位数降至 0.51～0.64 秒，排除容器执行与预算计时回归。作答与裁判共用同一专享服务，现有客户端记录尚不能单独量化两者并发竞争造成的超时比例。

[原始成绩与耗时详析](../../abra-experiments/task-11-general-eval-refactor/comparison/analysis.md) · [双侧翻转汇总](../../abra-experiments/task-11-general-eval-refactor/timeouts/comparison.json) · [81 次补跑记录](../../abra-experiments/task-11-general-eval-refactor/timeouts/attempts.json) · [运行版本与复现入口](plan.md)
