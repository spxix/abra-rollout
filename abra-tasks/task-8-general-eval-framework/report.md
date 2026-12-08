# Task-8 通用评测框架与 DeepSeek 回归

**全量 2,309/2,309 题已完成作答、判分与资源核销。** `eval-pre` 上全部 865 个正式 Run 均已完成并结算 **2,309/2,309** 题，无缺测、无未决审计。五项确定性历史重判完成 **1,009/1,009**，1,008 题逐题一致；唯一差异项 `pwntools-tube-multiplexing`（原分 0、重判 1）系同一历史补丁在多线程流控测试中的并发时序非确定性所致，非评分器分歧，不改变历史正式分。全部 115 批临时 FC 模板及派生标签均已核销并回读确认。

复现与复算请查阅[独立复算](../../abra-experiments/task-8-general-eval-framework/comparison.json)、[运行与资源快照](../../abra-experiments/task-8-general-eval-framework/observation.json)、[核销回读](../../abra-experiments/task-8-general-eval-framework/retirement.json)、[使用及扩展指南](../../general-eval/README.md)与[计划](plan.md)。

## 七项结果

每题一次有效作答。除 AA 外，其余七行按 0/1 准确率统计（变化单位为百分点），配对列依次为均得分、均零分、失去分数、新增分数的题数；HLE 的零贡献含 13 例裁判失败。AA 公开版按四分类净指数 `(正确 − 错误) / 300 × 100` 统计（范围 −100 至 +100），表中配对列列出本轮正确/错误/部分/未答分布。

| 指标 | 已结算 / 分母 | 历史 | 本轮 | 变化 | 配对 / 分布 |
|---|---:|---:|---:|---:|---:|
| ArXivMath | 151/151 | 86，56.95% | 80，52.98% | −3.97 | 64 / 49 / 22 / 16 |
| Apex 2025 | 12/12 | 8，66.67% | 7，58.33% | −8.33 | 7 / 4 / 1 / 0 |
| HLE-Diamond | 1,000/1,000 | 254，25.40% | 254，25.40% | 0 | 164 / 656 / 90 / 90 |
| AA 公开版（净指数） | 300/300 | +4.33（123/110/9/58） | +1.00 | −3.33 | 119 / 116 / 16 / 49 |
| DeepSWE | 113/113 | 85，75.22% | 84，74.34% | −0.88 | 73 / 17 / 12 / 11 |
| OfficeQA Pro 零容差 | 133/133 | 79，59.40% | 79，59.40% | 0 | 70 / 45 / 9 / 9 |
| OfficeQA Pro 1% | 133/133 | 95，71.43% | 95，71.43% | 0 | 88 / 31 / 7 / 7 |
| AutomationBench 严格通过 | 600/600 | 334，55.67% | 341，56.83% | +1.17 | 293 / 218 / 41 / 48 |

AA 四分类转移中，14 题从正确转错误（反向 10 题），13 题从未答转错误（反向 9 题）。

数学下降集中在 ArXivMath 基础集（103 题，59→52），六月集 48 题从 27 增至 28。Apex 只净少一题。OfficeQA 两档得失相抵，当轮 16 题只过宽容差。复算文件的 Office 原因标签沿用宽容差，零容差失败应按本列分数统计为 54 题。AutomationBench 有 259 题未通过全部计分断言。DeepSWE 全量 113 题从 85 降至 84，本轮 28 份未过官方测试，1 份（`pwntools-tube-multiplexing`，补丁 `8df3c853...`）在 `test_concurrent_open_close` 已失败后于 `test_sender_pauses_when_receiver_buffer_full` 发生死锁并 1,800 秒超时，计 0。

HLE 全量 1,000 题维持 254（25.40%），得失各 90 题相抵。推理 500 题从 172 降至 166，知识 500 题从 82 增至 88。按输入另分，图像 272 题从 46 增至 50，纯文本 728 题从 208 降至 204。两种划分重叠。

[逐列抽查](../../abra-experiments/task-8-general-eval-framework/validation/closeout/samples.md)列出各得分类别的 case、sample、Run、Session 和 Task，包括终止异常和双容差分歧。历史作答重判可检验评分迁移，单次新采样同时受作答、运行时及裁判变化影响，无法单独归因于模型。数学采用 MathArena 非严格解析，知识项采用 Diamond 和 AA 公开子集、替代裁判。工具项使用禁网 Pi、仅提交补丁、只读文本语料或六域核心集终态断言（最多 50 轮）。与多次采样、不同题集、工具或裁判的公开榜不直接比较。

## 评分器与裁判

数学 163、OfficeQA 133 双口径、AutomationBench 600 全部复现。AutomationBench 官方严格指标依赖部分得分函数初始化缓存，首次漏调导致 334 个正例均失分，修正后全量复验一致。保留[错误对照](../../abra-experiments/task-8-general-eval-framework/diagnostics/automation.jsonl)和[重判](../../abra-experiments/task-8-general-eval-framework/automation.jsonl)。DeepSWE 按正式轮归档核对[全部 113 份摘要](../../abra-experiments/task-8-general-eval-framework/patch.jsonl)，排除同名工程补丁。全部 113 份在干净实例执行官方测试，112 份逐题一致；唯一差异项 `pwntools-tube-multiplexing`（补丁 `5207f3f6...`）在 Task-5 原判时于 `TestFlowControl::test_sender_resumes_after_drain` 发生多线程死锁并 1,800 秒超时（[Task-5 回执](../../abra-experiments/task-5-frontier-bench/g2/formal/backfill-2/replays/pwntools-tube-multiplexing/grade.json)），本次干净环境重判未撞上竞态窗口、7.86 秒全过（[重判记录](../../abra-experiments/task-8-general-eval-framework/deep/pwntools-tube-multiplexing/historical/result.json)），属多线程流控并发调度非确定性而非评分器分歧，不改变历史正式分 0。

HLE 和 AA 共 1,300 份历史判定可解析复现。[六例同回答复判](../../abra-experiments/task-8-general-eval-framework/judge-check.json)中五例一致，aa-0133 从部分变正确，影响净指数 0.33 点。小样按类别抽取，不能外推总体翻转率。

**HLE 固定预算使本批确认正确数从 254 降至 252，按千题分母减少 0.20 个百分点。** [旧协议](../../abra-experiments/task-8-general-eval-framework/hle-fixed/original/comparison.json)允许截断后扩至 32,768，得到 254 正确、740 错误、2 未决。新协议与锁定官方脚本一致使用 4,096 和完整分母。替代裁判仍为 DeepSeek，medium、温度 0，保留网关 JSON 类型要求。含首次最多三次是框架选择。无有效判定的截断、解析失败按相同预算重试。用尽计 judge_failed，贡献零并单列。

[迁移账本](../../abra-experiments/task-8-general-eval-framework/hle-fixed/ledger.json)复用 973 个有效首判。其余 23 题保留首次 4,096，旧扩容记录仅作证据。只追加 38 次裁判请求，8 题止于第二次，15 题止于第三次，未重采。原正确中 4 仍正确、3 转失败。原错误中 1 转正确、5 仍错误、8 转失败。原未决两题均转失败。连同补齐的 4 道 HLE-Diamond（2 正确、2 错误），全量 1,000 题合计 254 正确、733 错误、13 裁判失败。此规则同样适用于 Kimi 作答。

## 调度、异常与核销

[观测](../../abra-experiments/task-8-general-eval-framework/validation/closeout/observation.json)覆盖北京时间 16:31:46 至 23:04:28。128 槽在有效观测的 23,327.5 秒内按时间加权保留 95.98%，另缺测 234.1 秒。空闲中可派未派 1.60 槽时，等待就绪 5.75，尾段 26.02。Apex 首题仍占位时已补入 ArXivMath 127 题。平台 queued 与请求等待重叠，队列缺测 164 秒。轨迹可见的 21,252.5 秒内平均 111.88 个等待响应，另缺测约 2,075 秒。实际模型计算占用未知。

全部 846 次 FC 作答创建（OfficeQA 133、AutomationBench 600、DeepSWE 113）均首次返回 201，峰值同时创建 16。没有失败样本可估算重试恢复率，无依据另设创建窗口。[审计](../../abra-experiments/task-8-general-eval-framework/validation/closeout/audit.json)区分 Run 和题级状态。105 个 failed 与 6 个预算取消均有可验终态，分别得分 30 和 3 题。后六例在控制器退出后加锁采纳。172 条重复判分事件来自同一 Run 的本地并发写回，按题只计一次，已修正重复启动并测试。两次独立测试环境清理重试沿用已验归档。32 个延迟终止确认最终均回读 404。

全量 115 批临时模板（首轮 111 批 + 后续 4 批 DeepSWE）及全部派生标签均已核销，[16:10:11 UTC 回读](../../abra-experiments/task-8-general-eval-framework/retirement.json)确认本实验零待核销资源、零在途 Run。平台记录 35,366 次调用，其中 8 次报告错误，输入 2,918,876,271、输出 99,161,906 token（原 2,301 题统计口径）。缺可信单价，费用留空。

## 框架验收边界

沿用 CLI、标准服务加载器、AbraNext 和 Pi。原生模型表与服务文件分别声明模型和连接。归档按实际配置核对输出上限、嵌套扩展、档位和可见路由，按语义比较数字及对象，验证工具后的思考回传。HLE、AA 裁判独立。原封存包在独立目录通过 13 项本地与 6 项云逻辑测试。[隔离对照](../../abra-experiments/task-8-general-eval-framework/validation/closeout/isolation.json)覆盖三种配置、缺材料拒绝和历史读取拒绝。主机禁止挂载命名空间，Python 访问审计从中途启用，无法证明早期及原生子进程全程隔离。丢回执等部分故障采用模拟，受理或归属不明仍须核证。

- [DeepSeek 回放](../../abra-experiments/task-8-general-eval-framework/validation/deepseek-replay.json)覆盖首批 2,301 份原归档、272 组原图和 33,057 次回传核对，未发现不一致；后续补齐的 8 题直接在新版归档逻辑上采集验证。

### Kimi 两种服务均以官方 max 为目标

[Moonshot 发布说明](https://huggingface.co/moonshotai/Kimi-K3.1-Pro)默认以 max 报告成绩。两种配置均在 Pi 选择 max，使用 max_tokens。新实验按[使用指南](../../general-eval/README.md)选择版本。比较时同时记录实际请求值。

| 服务 | 目标档 | 实际请求 | 依据与验证 |
|---|---|---|---|
| Infron | max | `reasoning.effort=xhigh` | [统一接口](https://infron.ai/docs/features/reasoning-and-thinking)最高档为 xhigh。[历史回放](../../abra-experiments/task-8-general-eval-framework/validation/infron/verified.json)命中 moonshotai、standard。另有下文 OfficeQA 在线验证 |
| EAS | max | `reasoning_effort=max` | 服务直接接受官方档名。[独立实测](../../abra-experiments/task-8-general-eval-framework/validation/eas-max/verified.json)确认安装档位和两轮请求，端点及返回模型匹配。流中未标明上游 |

[Kimi Code 官方映射](https://www.kimi.com/code/docs/en/kimi-code/models.html)将第三方 xhigh 对应到 max。该表适用于 Kimi Code。Infron 最终转发值和两种服务的实际内部预算均不可见。原封存包使用的 [EAS xhigh 样例](../../abra-experiments/task-8-general-eval-framework/validation/eas/verified.json)及[服务探测](../../abra-experiments/task-8-general-eval-framework/validation/eas/service.json)保留供历史复现。

两条 Kimi 链路各有两次 HTTP 200、原图摘要匹配、一次工具调用、非空思考回传匹配和正确终答。未启动 Kimi 全量，未恢复 Task-7。

## 双实验并发与独立核销

**两个实验可以各用 128 个作答槽，归档判分默认各 16 个线程。** 每个实验可单独配置 grading_workers。模板准备不再占用判分线程。相同计费池继续共享额度耗尽暂停状态。并行修订未改变既有成绩。

[双实验验证](../../abra-experiments/task-8-general-eval-framework/validation/parallel/README.md)覆盖 25 项测试、双控制器实跑和资源核销。EAS 与 Infron 各运行一次 OfficeQA 的 office-21，两档均为 1/1。Infron 在 EAS 在途时成功派发，EAS 在 Infron 仍列为在途时通过核销检查。后者据前者的删除记录完成核销。两项小样仅用于链路验收。

[Abra 双 Run](../../abra-experiments/task-8-general-eval-framework/validation/abra-capacity/README.md)实测 256 个已初始化实例同时就绪约 90.7 秒。[FC 短测](../../abra-experiments/task-8-general-eval-framework/validation/parallel/capacity/combined.json)实测 288 个实例同时运行，其中 32 个模拟判分占用。两次测试均未对模型服务施加 256 路推理负载。所有验证资源已核销。
