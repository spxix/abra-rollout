# Task-31 9source1224 评测方案与验收

**[9source1224 全量主批](../../abra-experiments/task-31-deepseek-1214-9source1224/t31-deepseek-1214-9source1224.json) 已完成，11 项共 2,679 题全部复判一致，云端资源已核销。** 依照[需求](brief.md)在 `eval-pre` 以 512 路作答并发完成与 [Task-30 主批](../task-30-deepseek-1214-alldata1221/plan.md)和 [Task-23 主批](../task-23-deepseek-1214-genv1-genbiov1/plan.md#样本与判分)同范围评测，每题一次。[四模型离线报告](summary.html)逐项对比 9source1224、AllData1221、GenV1 GenBioV1 与原版 1214 KD。

## 服务与版本

[开发机合成请求](../../abra-experiments/task-31-deepseek-1214-9source1224/checks/service.json)确认网关模型列表包含 `dsflash1214-9source1224`，缺省 `X-Digest-Session-ID` 返回 HTTP 400。带会话头的流式/非流式短答、工具调用及同会话续轮（回传思考并命中缓存）、纯红图像辨色均返回 HTTP 200，模型标识、思考、终止原因与结果核验通过。裁判入口 `ds_flash_1214_gateway`（`deepseek-v4.1-flash-1214`）同步核验正常。

- 编排仓库 `/SPXvePFS/users/wndai/abra-rollout` 的 `main` 以 `8d859fe1eea33277e1acfab3e4727cdddd91ccdf` 为基线：提交 `3b3e8cf0d6211495539f8dd796ded76b6de310b6` 登记 `dsflash1214_9source1224_gateway`、白名单与 700 路容量上限（204 项单测通过）；运行期发现 `eval-pre` 在 DinD `profile.resources` 新增默认字段 `ephemeralStorageGiB: 50`，提交 `b7b30a8e552f138dd2b4c135115785c8d142d5c7` 修复 [audit.py](../../general-rollout/backends/audit.py) 资源校验并补单测，无中断续接在途任务并重新审计已归档样本。
- 外层 Harness 沿用已验证的 `dfed971a449e83620d13d2982086f9894b70b789`（复用构建 `465f0306be7295d62e3494ab505f8c496539166c34c3a7c3d05416b4e4e93ed3`），每份提交顶层显式指定该 SHA。
- 作答采用 `max` 思考，显式指定 `temperature=1.0`、`top_p=1.0` 和流式返回；无工具/有工具上下文分别为 400,000 / 320,000 tokens，单次输出上限分别为 131,072 / 65,536 tokens；整题作答限 10,800 秒，独立验证限 1,800 秒。
- 模型裁判沿用 `ds_flash_1214_gateway` / `deepseek-v4.1-flash-1214`（`minimal` 思考、`temperature=0`、上限 32,768），共享 16 路裁判并发。

## 评测与判分

[清单对齐](../../abra-experiments/task-31-deepseek-1214-9source1224/t31-deepseek-1214-9source1224/checks/alignment.json)逐条核对 Task-30 / Task-23 的题序与隐藏材料摘要，完全一致（`order: d693f0ba...`，`materials: 2b5d111d...`，Task-17 题池索引 SHA-256 `4a88705001c352846048a9654d4fc77e8c1c5ac4252034d8f62e162177588cde`）。按顺序为 DeepSWE 113、OfficeQA 133、BrowseComp-Plus 150、AutomationBench 120、Apex 12、ArXivMath 151、HLE-Diamond 1,000、MMMU-Pro 300、IFBench 300、AA-LCR 100、AA-OmniScience 300（DinD 工具 516 题 + 闭卷 2,163 题）。

有效错答、拒答、提取失败、长度截断、空补丁及应用失败均保留首次有效结果如实计分。首波 512 路提交时 `browsecomp/652`（`858971da-3f25-41a6-b8d9-f98f70c514e7`）出现 1 次未确认提交（`accepted: false`，平台 404），经 `rollout resume-unconfirmed` 幂等恢复后正常完结。

## 并发表现与终验

2026-12-24 08:43:25 UTC [启动](../../abra-experiments/task-31-deepseek-1214-9source1224/t31-deepseek-1214-9source1224/checks/launch.json)，初始授额 512 路作答（验证与裁判各 16 路，批次上限 700 路）。全程在 512 路下稳定运行，未出现网关限流（`limited=0`、`http_err=0`）或明显排队拥塞（`wait60=0`），无需降并发。

2026-12-24 12:33:35 UTC 全部 2,679 题初判完结；[评测导出](../../abra-experiments/task-31-deepseek-1214-9source1224/t31-deepseek-1214-9source1224/t31-main/evaluation.json)覆盖 2,679 题、未决 0 题；[回读](../../abra-experiments/task-31-deepseek-1214-9source1224/t31-deepseek-1214-9source1224/t31-main/retirement.json)通过；2026-12-24 12:59:38 UTC [核销](../../abra-experiments/task-31-deepseek-1214-9source1224/t31-deepseek-1214-9source1224/resources.json)确认本批与平台在途均为零（`live: 0`, `outside_active: 0`），模板未变，云端删除调用为零。

[报告生成程序](../../abra-experiments/task-31-deepseek-1214-9source1224/publish_summary.py)校验四路题序、材料摘要、复判结果与同题抽查记录，生成[汇总数据](../../abra-experiments/task-31-deepseek-1214-9source1224/results.json)与[四模型离线报告](summary.html)。
