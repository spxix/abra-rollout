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

2026-12-19 UTC，[公网验收](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/probes/public.json)确认 EAS 登记的两条地址均匹配。同步本地受限文件的服务令牌后，模型列表、流式及非流式短答均 HTTP 200，返回模型匹配、思考非空、答案正确、正常结束。平台 CLI 0.1.14，Node 24.22.3，框架 120 项测试通过。主批[预检](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/t23-deepseek-1214-genv1-genbiov1/preflight.json)模板版本 `71d359eb6460681a`，清空 33 个普通与 25 个私密环境项。沙盒探针 [b200e3c3-be27-442b-a2d1-cf6967dccd79](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/probes/runs/b200e3c3-be27-442b-a2d1-cf6967dccd79/receipt.json) 于 16:28:55 [验收通过](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/probes/runs/b200e3c3-be27-442b-a2d1-cf6967dccd79/verified.json)，请求一次 HTTP 200，输出 117 tokens，答案 42，模型、实际端点、输入、镜像和归档核对一致，清理完成。已核对 2,679 题的顺序及材料摘要，516 题 DinD 隔离容器、2,163 题闭卷。

16:29:19 UTC [主批启动](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/t23-deepseek-1214-genv1-genbiov1/checks/launch.json)。[清单与协议对齐](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/t23-deepseek-1214-genv1-genbiov1/checks/alignment.json)通过，首批 113 道 DeepSWE 和 15 道 OfficeQA 的 128 份回执均受理，端点摘要一致。[批次状态](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/t23-deepseek-1214-genv1-genbiov1/t23-main/status.json)与[分钟观测](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/t23-deepseek-1214-genv1-genbiov1/checks/minutes.jsonl)分别记录平台状态和轨迹。运行入口为通用框架的 run，按原目录 t23-main 续接。使用 .local/general-rollout/omni/py312 解释器和 .local/omni/main-extra，云 SDK 只加到云盘点和框架测试进程，AutomationBench 使用独立 Python 3.13 环境。

[收尾程序](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/finish.sh)等待全量判分、控制器退出、额度清零和审计无未决，依次正式复判、[五路对照和网页生成](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/conclude.py)、原件回读和整批资源核销。四路历史回放逐项复现既有成绩，已判题数为 2,679、2,679、2,679、2,677。离线自对照校验覆盖全部 55 个分项成绩、60 个长度单元和 55 条抽查身份。

16:33:36 UTC，DeepSWE 可见作答从 111 到 112 路，滚动首响应头中位数从 2.35 秒升至 4.42 秒、P95 从 8.37 秒升至 12.61 秒，最近一分钟完成请求由 184 降至 139。按[调节记录](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/t23-deepseek-1214-genv1-genbiov1/checks/adjustments.jsonl)将作答目标从 128 调到 96，保留 128 个在途作答。[额度账本](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/t23-deepseek-1214-genv1-genbiov1/allocations.jsonl)分别记录目标、生效与实际占用。

## 超时补测与原补丁重验

根据[追加需求](brief.md#追加实验--作答超时补测与独立测试重验)，[选题与调度入口](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/supplement.py)只读主批首判，按样本身份和原件摘要绑定结果，交叉验证作答计时耗尽标记与终止原因。仅对主批的作答超时每题独立重采一次，长度截断、测试失败和正常失分不重采。按原序建独立清单，补测仍超时也使用补测结果。主批运行期间和结束时复核新增超时，扣除已纳入补测的样本，非空才追加批次。正式复判后要求补测样本并集与主批作答超时集合完全一致、分批互斥，样本、输入、参考、服务、端点、思考、工具、预算及裁判均与主批一致。

[独立验证入口](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/recheck.py)扫描主批和补测批次的测试超时，逐份核实原补丁、测试包、基础提交、镜像和原裁决。每份只在独立的干净容器重验一次，仍限时 1,800 秒，核对离线模型配置、零模型调用、运行身份、输出和判分回放。原验证保留。后续复核从原 UUID 取件，禁止重复发起同一份重验。

两批按实际保留额度共用最多 128 个作答、8 个裁判和 8 个验证槽位。主批工具题已完成，验证槽位分给补测 7 路和单独重验 1 路。两批起初各保留 4 路裁判，补测接近结束后改为主批 7 路、补测 1 路。跨批按实际释放量补位，限额调整均经原账本确认。监测首响应、长等待、已完成输出速率、活跃请求时长和剩余预算。各批分别正式复判并回读原件，整体验收额外核销重验、探针及所有新增 Run。

原始记录与历史对照保持不变。合并计分时，全部作答超时位置采用对应补测，所有选中验证超时位置用同一补丁的新测试结论，其他位置逐题核对身份与结果未变。分别统计新增正确数、分差、再超时、其他失败、输出成本和缺测。补测在不同服务负载下重新采样，变化同时包含采样波动。

### 批次记录

2026-12-20 04:59 UTC，[账号与云端盘点](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/supplement/inventory-2026-12-20T045951.json)确认无外部 Run 和活跃 FC 沙盒。补测准备时主仓 main 为 `e7a3a5df273e85ae76d5416600bcc1519e4533bf`，相对初次冻结提交，通用评测源码无改动。外层提交、镜像和模板版本沿用主批。主批 37 道 DeepSWE、1 道 OfficeQA、21 道 BrowseComp 的作答超时均核实为用尽 10,800 秒。[范围](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/supplement/t23-timeout/checks/scope.json)与[材料对齐](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/supplement/t23-timeout/checks/alignment.json)已冻结。05:01:01 启动[首个补测批次](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/supplement/t23-timeout/checks/launch.json)，首份 Run 为 `2e82837d-c93b-456b-9f72-8c618501eb73`。主批独立测试超时的原验证为 `dbc6cbc1-d136-4e38-9911-66f9dd3dbaca`，重验为 `a458d457-feb3-40aa-8ffd-00407e527293`。

05:12:52 UTC，59 份补测回执全部受理，主批和补测共保留 89 路。05:19:30 将两批目标降至 77。按近五分钟已结束且输出至少 500 tokens 的请求估算，05:19 与 05:32 的单路速度中位数分别为 DeepSWE 41.3、49.3 token/s，BrowseComp-Plus 34.5、43.4 token/s。后续优先按约 78 路补回主批，视并发和响应变化再调。[跨批调节记录](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/supplement/adjustments.jsonl)按时间保存分配与占用。

主批[独立重验](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/supplement/verification/t23-test-7ef150b2379c216b4e/result.json)在原时限内再次返回退出码 124，补丁和测试输入摘要一致，调用模型零次，清理完成。[两轮对照入口](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/impact.py)在各批收尾后核对题集、替换表、历史列、验证重放及所有运行回执，按基准计算分差和逐题输出变化，保留逐题审计记录。

06:20 UTC，DeepSWE 与 BrowseComp-Plus 单路约 25–26 token/s，响应头 P95 最高 33.5 秒，两批合计从 78 路降到约 50 路。核对[全账号快照](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/supplement/inventory-2026-12-20T062221.json)，未发现本账号其他在途作答。约 50 路与 60 路交替观测后，07:04 首响应头恢复，逐步升至约 71、78 和 86 路。07:49 主批积压 85 份待判，调整两批裁判上限。跨批合计裁判峰值 8 路。

07:26 UTC，IFBench 的一次不完整归档触发隔离。比对相同会话和运行回执后，用 [Task-19 取件程序](../../abra-experiments/task-19-deepseek-1214-kd/recapture.py)挂接本任务路径，持锁重取同一原件，保留首次快照。主批按[原账本续接](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/t23-deepseek-1214-genv1-genbiov1/checks/resume.json)，未新建该题作答。08:13 补测与 08:18 主批均清零在途、完成初判，最终超时差集为空。主批与补测均完成正式复判、原件回读及容器退出核验。

补测编排和原补丁重验入口冻结于 `e7f280029812bae602971ce5705fac4ba9a6b81f`，通用框架与外层 Harness 均未改版。补测沿用主批的 run、certify、retire、settle 流程，独立验证由原补丁重验入口回放判分。[汇总入口](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/impact.py)核对 59 个作答位置和 1 个独立验证位置，保留[首轮记录](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/comparison.json)、[逐题记录](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/supplement/replacements.json)和[汇总审计](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/supplement/comparison.json)。加 `--publish` 可离线读取已验收的审计记录，统一生成[五路结果](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/results.json)及[网页](summary.html)。成绩、失分、同题胜平负、交付与长度均取相同的最终作答。历史四路不改动。已核对 55 个成绩格、60 个长度格和 55 条抽查，断网测试覆盖 320 至 1,920 像素的 12 种视口，A4 横向打印为两页。

## 调度与运行核验

[开发机](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/probes/public.json)和[沙盒](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/probes/runs/b200e3c3-be27-442b-a2d1-cf6967dccd79/verified.json)均实际请求目标模型。初始鉴权返回 401，核实 EAS 登记的双地址后，只同步本地受限配置中的本服务令牌。开发机模型列表、非流式及流式短答和沙盒短答均成功。未修改云端配置。

2026-12-19 16:29 至 12-20 08:18 UTC，主批从派发到首判结束约 15 小时 49 分。补测于 05:01 至 08:13 与主批重叠。主批[调节记录](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/t23-deepseek-1214-genv1-genbiov1/checks/adjustments.jsonl)和[跨批记录](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/supplement/adjustments.jsonl)保留派发上限变更。128 路启动，首响应变慢时减量，单轮任务期间按负载回升至 112 路。补测全部受理时合计 89 路，降至约 77 路后长请求提速。06:20 工具题与 IFBench 同时变慢，短时降至约 50 路。07:04 延迟回落，先后恢复到约 71、78、86 路。没有取消在途作答。

| 核验项 | [主批运行统计](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/t23-deepseek-1214-genv1-genbiov1/checks/operations.json) | [补测运行统计](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/supplement/t23-timeout/checks/operations.json) |
|---|---:|---:|
| 作答 Run / 独立验证 Run | 2,155 / 62 | 59 / 21 |
| 作答保留 / 轨迹可见 / 作答区间重叠峰值 | 128 / 128 / 128 | 59 / 59 / 59 |
| 首个 HTTP 响应头等待中位数 / P95，秒 | 2.04 / 15.80 | 1.22 / 19.19 |
| 有效观测 / 缺测，秒 | 41,194 / 15,737 | 3,009 / 8,540 |
| 排队状态缺测，秒 | 13,061 | 269 |
| 个别轨迹缺测，槽秒 | 78,668 | 1,443 |
| 可派发余量峰值 | 0 | 0 |
| 尾批空闲 / 共享配额限制，槽秒 | 46,735 / 7,351 | 46,084 / 0 |

合计控制器峰值为作答 128、验证 6、裁判 8、作答与验证合计 128。另有原补丁重验单独预留 1 路，在两批合计低于 90 路时执行。平台排队标记峰值 128，可与轨迹实际生成重叠。作答区间从首次模型请求计至作答结束，含工具时间。响应头等待不等于首 token 延迟。每占用或空闲一个槽位一秒计一槽秒。相邻快照间隔超过中位数三倍的时段归为缺测，补测尾段快照稀疏，不外推全程利用率。主批另有 473 秒整段轨迹观测缺失。

主批 10 次相邻基准切换均观测到重叠。12-19 19:21:49 UTC，尚有 55 道 OfficeQA 在途时首道 BrowseComp-Plus 获得槽位。12-20 07:34:41，36 道 AA-LCR 与 3 道 AA-OmniScience 同时在途。核对依据为[主批调度事件](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/t23-deepseek-1214-genv1-genbiov1/t23-main/events.jsonl)与[补测调度事件](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/supplement/t23-timeout/t23-resample/events.jsonl)。

[主批审计](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/t23-deepseek-1214-genv1-genbiov1/checks/audit.json)记录 5 次活动观测超时、3 次取件错误和 1 次归档审计异常。IFBench 的一次不完整快照通过[重取同一会话](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/t23-deepseek-1214-genv1-genbiov1/checks/recapture/f4509f71-0df9-4ff6-a7d3-ad2e8f04316c/s-d1c5500841563d07b27d9568b120a3da/verified.json)恢复，原件重放得 1 分。主批和补测作答 HTTP 200 分别为 27,700 和 9,484 次，另有 4 次和 1 次无状态码，均为 DeepSWE 作答预算耗尽时的末次请求。裁判共 1,117 次 HTTP 200。

## 再次超时的诊断

[逐题分析](timing-analysis.html)与正式成绩分开。对 59 题共 118 个会话核对身份、归档哈希和计量，聚焦 13 道 DeepSWE 与 4 道 BrowseComp-Plus。用平台原始请求、消息和工具时间戳切分互斥区间，对齐同基准、输入输出量相近的请求，估算服务减速占用的时间。17 题即使全部得分，也不改变与四路对照的分项胜负关系。未启动第三轮。

[分析入口](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/timeout_review.py)默认从本地脱敏时间记录复算，`--collect` 从原会话只读核对并提取计数和时间。使用 domain-abra 1.0.13 的区间切分与并集算法。[统计数据](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/supplement/timing/timing-data.json)与[工具明细](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/supplement/timing/tool-stats.csv)保留逐题摘要、时段对照和工具分布。离线网页已验证筛选与 CSV 导出。
