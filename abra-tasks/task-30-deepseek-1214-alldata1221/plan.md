# Task-30 AllData1221 评测方案与验收

**[AllData1221 全量主批](../../abra-experiments/task-30-deepseek-1214-alldata1221/t30-deepseek-1214-alldata1221.json) 已完成，11 项共 2,679 题全部复判一致，资源已核销。** 依照[需求](brief.md)在 eval-pre 以 128 路作答复用 [Task-23 主批](../task-23-deepseek-1214-genv1-genbiov1/plan.md#样本与判分)的样本，每题一次。[离线报告](summary.html)对比 AllData1221、GenV1 GenBioV1 和原版 1214 KD。

## 服务与版本

[开发机合成请求](../../abra-experiments/task-30-deepseek-1214-alldata1221/checks/service.json)确认模型列表包含 `dsflash1214-alldata1221`。流式与非流式短答、图片辨色、工具调用及续轮均返回 HTTP 200，模型标识、思考、终止和结果核验通过。工具续轮原样回传思考并复用会话，独立请求换号。服务测试不计题额。

- 编排仓库 `/SPXvePFS/users/wndai/abra-rollout` 的 `main` 以 `2a9e0f97e21bad70a5c497730169ab78a6bfd943` 为基线，冻结并推送的运行版本为 `796beb4cda2640b6f90beeeb7a6759d9caf74289`。[模型登记](../../general-rollout/configs/models.json)与会话头接入通过 [161 项测试](../../abra-experiments/task-30-deepseek-1214-alldata1221/checks/tests.json)。
- 为支持网关会话亲和，外层沿用 `/SPXvePFS/users/wndai/.codex/worktrees/task-28-next-data-integration/AbraNext` 的 `codex/task-28-next-data-integration`，[已推送版本](../../abra-experiments/task-28-next-data-integration/gateway/history.json)为 `dfed971a449e83620d13d2982086f9894b70b789`，与本地树一致。每份提交顶层指定该 SHA，复用[已验证镜像](../../abra-experiments/task-30-deepseek-1214-alldata1221/t30-deepseek-1214-alldata1221/build.json)，不增派接入题。
- 作答采用 max 思考，显式指定温度 1、top_p 1 和流式返回。无工具和有工具的上下文分别为 400,000、320,000 tokens，单次输出上限分别为 131,072、65,536。整题作答限 10,800 秒，平台额外预留 1,200 秒用于收尾，独立验证限 1,800 秒。
- Task-23 的[旧裁判入口](../../abra-experiments/task-30-deepseek-1214-alldata1221/checks/judge-legacy.json)实调返回 HTTP 503，改用[已实测的网关入口](../../abra-experiments/task-30-deepseek-1214-alldata1221/checks/judge-gateway.json)。裁判仍为 `deepseek-v4.1-flash-1214`，minimal 思考、温度 0、上限 32,768，沿用分项提示和解析器。只核实到相同模型 ID，四个裁判项与历史成绩对比时需注明路由变化。作答和裁判使用不同模型与独立会话，共用网关账号的额度暂停标识。

## 评测与判分

[清单对齐](../../abra-experiments/task-30-deepseek-1214-alldata1221/t30-deepseek-1214-alldata1221/checks/alignment.json)逐条核对 Task-23 的题序、样本、输入及隐藏参考，全部一致。Task-17 题池索引 SHA-256 为 `4a88705001c352846048a9654d4fc77e8c1c5ac4252034d8f62e162177588cde`。按顺序为 DeepSWE 113、OfficeQA 133、BrowseComp-Plus 150、AutomationBench 120、Apex 12、ArXivMath 151、HLE-Diamond 1,000、MMMU-Pro 300、IFBench 300、AA-LCR 100、AA-OmniScience 300。516 题在 DinD 隔离容器使用工具，2,163 题闭卷。与[公开榜](../task-13-omni/datasets.md#公开评测速查)的主要差异为单采、三个固定子集、离线工具环境和独立裁判。

DeepSWE 只验证已提交补丁，在干净容器测试。OfficeQA、IFBench 保留严格指标。BrowseComp-Plus、HLE-Diamond、AA-LCR、AA-OmniScience 使用模型裁判，最后一项按答对减答错的净分率汇总。有效错答、拒答、提取失败、长度截断、空补丁及应用失败保留首次结果，按分项规则计分。仅核实的基础设施异常每阶段最多补两次，判分故障只重放已归档原件。未知终止、证据冲突与缺测留在原分母并转审计。

## 派发与恢复

[提交预检](../../abra-experiments/task-30-deepseek-1214-alldata1221/t30-deepseek-1214-alldata1221/preflight.json)核对 [eval-pre 账号](../../docs/abra-login.md)、owner、模板与额度。Abra CLI 0.1.14、Node 24.22.3，清空模板普通环境 31 项和私密项 24 项。已核对分析机连接、[共享账号在途和云端存量](../../abra-experiments/task-30-deepseek-1214-alldata1221/t30-deepseek-1214-alldata1221/checks/inventory-f5e60e7728e2.json)，在途 60 个其他 Run，无同模型作答。未新建 FC 模板和镜像。

2026-12-23 06:25:18 UTC [启动](../../abra-experiments/task-30-deepseek-1214-alldata1221/t30-deepseek-1214-alldata1221/checks/launch.json)。按用户指定，作答 128 路，独立验证和裁判各 8 路，沙盒总量 136。按题序跨项补位，排队、未确认和未释放实例保留额度。每次提交先持锁记录 UUID 和请求摘要，状态不明按原 UUID 查询。明确额度耗尽时暂停共享额度新增请求，保留归档和独立判分。出现拥塞或持续降速时按[分钟观测](../../abra-experiments/task-19-deepseek-1214-kd/monitor.py)判断，按原账本调低新增作答。

[控制入口](../../abra-experiments/task-30-deepseek-1214-alldata1221/run.py)使用 `.local/general-rollout/omni/py312/bin/python`，运行期间冻结源码及配置。调度中断时先核对批次状态、运行进程、平台与原回执，在原目录续接，保留已提交和未确认记录。全量初判、无隔离与在途且额度归零后自动复判、汇总、回读和核销。收尾阶段中断只接续相应阶段。

## 启动验收

[首轮回执与平台配置](../../abra-experiments/task-30-deepseek-1214-alldata1221/t30-deepseek-1214-alldata1221/checks/first-wave.json)覆盖 113 个 DeepSWE 和 15 个 OfficeQA 独立 Run。最后一份于 06:25:53 UTC 受理。逐份回读模型、网关地址、会话头、运行镜像、资源与模板净化配置，128 份一致。首个 Run 为 `9c62ce2a-e7f2-4a8d-b2e7-28c2526d6d4d`。

06:28:24 UTC 的[分析机请求核验](../../abra-experiments/task-30-deepseek-1214-alldata1221/t30-deepseek-1214-alldata1221/checks/transport.json)记录 128 个会话均已发起请求，首请求参数与会话头摘要核验 128/128 通过，跨会话标识互异。1,018 次请求中已观测到 997 个响应头，均为 HTTP 200，915 次生成返回、2,574 次工具返回。平台此时仍有运行中的任务显示为 queued，按 Run、会话轨迹及模型返回分列进度。计分以归档和判分账本为准。

## 终验与三模型对比

[评测导出](../../abra-experiments/task-30-deepseek-1214-alldata1221/t30-deepseek-1214-alldata1221/t30-main/evaluation.json)覆盖 2,679 题，未决 0 题。[回读](../../abra-experiments/task-30-deepseek-1214-alldata1221/t30-deepseek-1214-alldata1221/t30-main/retirement.json)通过。2026-12-23 12:37:47 UTC [核销](../../abra-experiments/task-30-deepseek-1214-alldata1221/t30-deepseek-1214-alldata1221/resources.json)确认本批在途为零，模板未变，云端删除调用为零。

[报告生成程序](../../abra-experiments/task-30-deepseek-1214-alldata1221/publish_summary.py)在归档机上校验三路题序和材料摘要，核对本批逐题复判结果，再按每题各轮模型输出累计长度。[上一版发布成绩](../../abra-experiments/task-23-deepseek-1214-genv1-genbiov1/results.json)含 59 题作答超时补测和 1 题原补丁重验。原版 KD 与 [Task-19](../../abra-experiments/task-19-deepseek-1214-kd/comparison.json) 逐项核对。三列均按每项固定题数计分，[汇总与抽查记录](../../abra-experiments/task-30-deepseek-1214-alldata1221/results.json)保留每项同一抽查样本的摘要和运行身份。
