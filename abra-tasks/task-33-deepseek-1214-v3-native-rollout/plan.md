# Task-33 DeepSeek 1214 原生轨迹采集方案

依照[需求](brief.md)，本方案分三步推进：先在 [general-rollout](../../general-rollout/README.md) 中独立注册对齐 Carbon 口径的 `deepseek-v4.1-flash-1214` 网关作答入口，并实现可复用的轮次串联「原生轨迹采集模式」；完成单元测试、合成服务预检与存量镜像绑定后，在 `eval-pre` 对 V3 全部 37 个来源、13,165 道题以 500 路并发直发启动，执行最多 4 轮的早停补采；最后跨轮合并通过轨迹，按正式交付标准完成审阅、OCC 转换、全量回读与云端资源核销。

## 源码版本与运行基线

| 项目 | 锁定依据与边界 |
|---|---|
| 编排仓库 | `/SPXvePFS/users/wndai/abra-rollout`，分支 `main`，派生基线 `6d23c5b7d8e6a8a60c78cc283d10c6051a9cd689`。框架改造完成并推送后在本文登记实际提交 SHA，运行期间冻结。 |
| 外层 Harness | 沿用 [Task-29](../task-29-general-rollout/plan.md) 与 [Task-31](../task-31-deepseek-1214-9source1224/plan.md) 已验证的冻结提交 `dfed971a449e83620d13d2982086f9894b70b789`（复用构建摘要 `465f0306be7295d62e3494ab505f8c496539166c34c3a7c3d05416b4e4e93ed3`），每份提交顶层显式指定该 SHA；本次不改动外层 Harness。 |
| 平台与身份 | `eval-pre`，账号 `rollout-01@pre.internal.simplex.co`，租户与 owner 沿用 [state.json](../../abra-ops/state.json)。 |

## 网关作答注册与生成参数对齐

**独立注册作答入口以彻底隔离裁判与历史特判。** 当前框架对大多数服务并不按模型表中的 `maxTokens` 写死，而是由提交构造阶段统一按「无工具 `400,000 / 131,072`、有工具 `320,000 / 65,536`」生成请求预算；但历史条目 `ds_flash_1214_gateway` 存在一条硬编码特判，会强制将有工具与无工具单轮上限同时覆盖为 `262,144`，且该条目同时被现有裁判与历史实验复盘引用。因此本次保持 `ds_flash_1214_gateway` 原样不动，新增独立网关作答条目 `ds_flash_1214_gateway_rollout`（复用同一网关地址与凭据、指向同一模型 `deepseek-v4.1-flash-1214`、纳入网关白名单与会话亲和头校验），使其自然走标准生成预算路径且与裁判完全解耦。

- **生成参数对齐 Carbon（双方均用各自最高思考档）**：无工具上下文/单轮输出上限为 `400,000 / 131,072`，有工具为 `320,000 / 65,536`；整题超时 `10,800` 秒、保持默认上下文压缩策略与各来源原步限和验证时限；思考档位对齐最高 effort，本次固定使用 `max`（新注册条目仅配置 `max` 映射）；采样参数保持网关 1214 默认标准（`temperature=1.0`、`top_p=1.0`，流式传输），不被裁判参数影响。
- **裁判与质检路由**：答案裁判与 `post-rollout` 整轨筛选继续使用原 `ds_flash_1214_gateway`（裁判固定 `minimal`、`temperature=0`、`32,768`；`post-rollout` 关闭思考、`temperature=0`、`192`），各次调用独立会话。作答与裁判共用底层额度暂停标识 `ds_flash_1214_gateway`，遇真实额度耗尽可协同停派，而配置与请求头互不干扰。

## V3 题集锁定与容器镜像复用

**直接从已验收的 V3 采样清单反建冻结题单。** 已核对受限 V3 采样清单与 [statistics.json](../../data-recipes/general_2026_12_23_v3/statistics.json) 中的 `sample_sha256` 完全一致，共 **13,165 条唯一 `(item, question)` 记录**（`2026-12-23-v2` 占 7,057 条、`2026-12-16-v1.1` 占 6,108 条），覆盖全部 37 个来源，且 37 个来源均已登记在 [pools.json](../../general-rollout/configs/pools.json)。构建题单时按 `sample.jsonl` 与冻结题池重建输入材料摘要并固化 `source_manifest_sha256`，全过程不打印或枚举受限明文与完整题号清单。

**复用已有 ACR 镜像标签，不重复推包。** V3 中需逐题容器镜像的 5 个来源共 **996 题**（TMax 560、SWE-smith 185、SWE-rebench 145、SWE-Gym 103、FeatureBench 3），对应镜像在 Task-15/16/29 采集时均已同步至上海 ACR。预检阶段核对实际 ACR 仓库名与存量摘要（特别核对 Task-29 正式仓 `swe-gym`、`swe-smith-python`、`featurebench` 与框架默认映射的一致性），按不可变摘要标签直接绑定复用，缺项再增量同步；全程保留全部存量标签，云端删除调用次数严格为 0。

## 原生轨迹采集模式设计与契约

在 [general-rollout](../../general-rollout/README.md) 中以**轮次串联（Round-Chained）**方式实现可复用的原生轨迹采集模式，复用现有的幂等回执、复判审计、断点续跑与核销底座，避免改动主控制器单样本状态机引入高风险复杂度。跨模块契约与不变量如下：

1. **独立的原生采集用途与防重边界**：在实验配置中新增显式用途 `native`（与 `collection`、`validation` 并列），强制绑定上游 teacher 清单摘要（`source_manifest_sha256`）。初始化 `native` 账本时允许与历史 `collection` 题目重叠，不占用也不破坏后续新题 `collection` 的防重预留检查；同一 `native` 实验内部仍严格锁定配置、题单与轮次映射。
2. **可配置最大尝试次数与早停门禁**：支持配置正整数 `max_attempts`（本次为 `4`）与单轮通过策略 `pass_policy`（默认 `post_rollout`，可选 `hard_gates`）。第 1 轮接收完整题单；第 `k` 轮结算后，框架按冻结口径自动判定每题是否通过——已通过题锁定终态不再派发，仅将未通过题按原题序生成第 `k+1` 轮子批并接续，直至全部通过或达到 `max_attempts`。每轮保留各自独立的固定分母、回执、归档、评分与复判记录，严禁覆盖或删改前轮证据。
3. **正式直发放行**：放开 `direct_dispatch` 对含 `training` 分项实验的限制（要求明确复用已验证外层构建摘要），使原生轨迹采集直接满并发派发，不经过定标、首题验收或阶梯放量。
4. **单轮 `post-rollout` 门禁的降级触发条件**：默认每轮结算执行 `certify`（评分满分 + 六项硬门槛）及 `post-rollout`（`whole-v1.1`），双项通过才早停。若第 1 轮实测中 `post-rollout` 导致轮间等待显著拉长、挤占网关吞吐或引发持续限流（以实测耗时与吞吐记录为依据），通过记录显式口径变更将后续轮次早停条件切为 `hard_gates`（仅判分满分 + 六项硬门槛），全部轮次结束后再对所有通过候选统一执行 `post-rollout`。
5. **跨轮合并交付与 OCC 对接**：扩展交付聚合入口，针对 `native` 实验按冻结 V3 原始题序遍历每道题，唯一选取其**首次满足最终入选条件**的轮次轨迹进入训练导出（每题至多一条），并按同一套分段投影、`deepseek-v4.1-flash-1214` 分词计量、上游 `traj-filter` 审计与 OCC 校验流程产出正式基础资产与合版资产。所有轮次的完整成败记录保留用于计算 Pass@1～Pass@4 与失分归因。

## 并发控制、吞吐调优与异常分流

- **起始并发与动态收敛**：利用框架已验证的 700 路容量上限，第 1 轮以 **500 路作答并发**直接起步，并配套独立验证（初始 32 路）与模型裁判（初始 32 路，作答/裁判合计受总服务并发约束）。运行中持续观测在线活动快照（有效 token 吞吐、新增 429 限流、长等待 ≥60s 与 HTTP 错误率）；若 500 路下出现持续限流、错误率抬升或总吞吐反而低于低并发，则按阶梯下调目标并发（如 400 → 320 → 256 → 192），让在途任务自然结束，直至找到无持续限流且吞吐最高的稳定档位，并在后续轮次沿用该档位。
- **分批重叠执行（每批约 2,000 题，作答与镜像绑定/验收/质检并行）**：将 13,165 道 V3 题目按无交集确定性拆分为 7 批（`t33-b01`～`t33-b07`，每批约 1,200～2,000 题，全量无遗漏无重复）。前 5 批（共 10,000 题）均为无逐题镜像来源，`t33-b01` 立即以 500 路并发直发启动；与此同时后台并行绑定 `t33-b06`（436 题 SWE 镜像 + 1,564 题无镜像）与 `t33-b07`（560 题 TMax 镜像 + 605 题无镜像）的 ACR 镜像。当在途批次进入尾部释放槽位时，立即将空闲额度移交给下一批补位，同时对已完结批次并行执行 `certify`、`post-rollout` 质检与下一轮（r02～r04）准备，全程保持全局有效并发在目标水位（初始 500 路，按吞吐/限流实测下调），同题同一时刻至多存在一个在途轮次。
- **模型失分与基础设施异常边界**：单轮中有效错答、拒答、提取失败、长度截断、空补丁、补丁应用失败或 `post-rollout` 淘汰均如实记为该轮未通过，保留首次原始记录，由下一轮次作为新尝试补采；经核实的平台故障、网络中断或判分环境异常按既有受控恢复机制在当轮内修复或重放归档判分，不白白消耗该题的尝试次数；重试后仍未决的样本单列审计。

## 验收门禁

| 门禁 | 验收内容与通过标准 |
|---|---|
| Gate 1：框架回归 | 完成新网关条目登记与原生轨迹采集模式实现；新增单元测试覆盖 `native` 预留隔离、可配置 `max_attempts`、双口径早停筛选与切换、`direct_dispatch` 放行、跨轮唯一选轨合并及新网关参数对齐；全量既有测试套件通过无回归。 |
| Gate 2：预检与镜像绑定 | 核验 `eval-pre` 账号、在途状态与模板环境净化；对 `ds_flash_1214_gateway_rollout` 执行合成探针验证模型标识、会话头、流式输出、`max` 思考回传、工具调用与图像输入；核对并绑定全部 996 题 ACR 镜像（零删除），冻结 13,165 题 V3 索引与配置。 |
| Gate 3：四轮早停采集 | 第 1 轮 500 路直发全量 13,165 题，记录实测吞吐与调优后的稳定并发；按轮完成独立判分、复判与早停筛题，推进至最多 4 轮结束；核对每轮固定分母、无同题并发冲突、有效覆盖率与未决清单。 |
| Gate 4：OCC 交付与核销 | 合并 4 轮通过轨迹完成统一 `post-rollout`、上游 `traj-filter` 审计、OCC 转换、`deepseek-v4.1-flash-1214` 计量与全量回读；逐轮 `retire` 与整实验 `settle` 确认零在途、零云端删除、存量模板与镜像完整；交付 `report.md` 与 `summary.html`（OSS 归档与飞书发卡另待授权）。 |

## 实施进展

- **Gate 1 已通过**：编排仓库提交 `a22da8aad0249ce95fb732c0e0c1492bef8fb35f` 与 `74ac83cd9bc7c4f9b962c719c94cc748710d9fdd`（209 项主测试 + 6 项 `fc_contracts` 全过），已独立登记 `ds_flash_1214_gateway_rollout`（仅 `max` 映射）并实现 `core/native.py` 轮次串联模式。
- **Gate 2 已通过**：[服务合成探针](../../abra-experiments/task-33-deepseek-1214-v3-native-rollout/checks/service.json)全项通过；冻结 13,165 题 V3 索引（[摘要](../../abra-experiments/task-33-deepseek-1214-v3-native-rollout/checks/v3-index-summary.json)）并按无交集拆为 7 批（`t33-b01`–`t33-b07`，[batches.json](../../abra-experiments/task-33-deepseek-1214-v3-native-rollout/checks/batches.json)）；复用冻结外层构建 `465f0306be7295d62e3494ab505f8c496539166c34c3a7c3d05416b4e4e93ed3` 并完成全部 996 题 ACR 存量镜像绑定（零删除），R2–R4 直接复用 R1 绑定（零 ACR 请求）。
- **Gate 3 已通过**：7 批 × 4 轮（28 轮次，总计 17,451 次尝试）在 500 路作答并发下重叠执行 12.37 小时完结，全程零 429 限流与额度暂停，单轮均保持 `post_rollout` 门禁未降级；Pass@1–Pass@4 依次为 85.26% / 90.13% / 92.06% / 93.12%（12,259 条无重复通过轨，R4 终态未决 13 题单列审计）。
- **Gate 4 已通过（首阶段 R1–R4）**：36 个基础资产（`2026-12-25-v1`）与合版 [`general_ds_flash_1214_native_2026_12_25_v1_0`](../../data-recipes/general_ds_flash_1214_native_2026_12_25_v1_0/README.md)（11,912 原轨、61,683,209 监督 tokens）已通过 `occ verify --offline` 与 `extract-recipe` 逐字节校验，[任务报告](report.md)与[汇总页面](summary.html)已交付；全部 28 轮 shard 于 `2026-12-26T00:15:58Z` 完成 `retire` / `settle` 核销（[settlement.json](../../abra-experiments/task-33-deepseek-1214-v3-native-rollout/checks/settlement.json)，自有 13,321 Run 全部终态、全平台在途 0、云端删除 0、模板与 ACR 标签完整）；OSS 归档与飞书发卡待用户另行明确授权。
- **阶段二追加 4 轮（R5–R8）与原生 V1 正式封板已通过**：从冻结 V3 索引扣除首阶段已过 OCC 的 11,912 题构建 1,253 题补采索引（[ext-index-summary.json](../../abra-experiments/task-33-deepseek-1214-v3-native-rollout/checks/ext-index-summary.json)），在 `t33-ext/` 下复用 179 个首轮 ACR 镜像（零 ACR 请求）以 500 路并发完成 R5–R8（3,567 次尝试，筛后挽回 602 条，其中原 347 条 OCC 排除/未决池挽回 341 条）。合并 R1–R4 洁净轨 11,912 条与 R5–R8 完好轨 579 条（排除 R6 23 条流式 SSE 断连残片）经正式 OCC 审计后，封板发布**原生 V1**：36 个基础资产（`2026-12-27-v1`）与合版 [`general_ds_flash_1214_native_2026_12_27_v1_0`](../../data-recipes/general_ds_flash_1214_native_2026_12_27_v1_0/README.md)（**12,301 原轨 / 93.44%、67,290,646 监督 tokens、115,859,661 整轨 tokens、1,266 图**），已通过 `occ verify --offline` 与 `extract-recipe` 逐字节校验，更新[任务报告](report.md)与[汇总页面](summary.html)。全部 32 轮于 `2026-12-27T18:02:36Z` 完成核销（[settlement-v1.json](../../abra-experiments/task-33-deepseek-1214-v3-native-rollout/checks/settlement-v1.json)，自有 16,406 Run 全部终态、全平台在途 0、云端删除 0）；OSS 归档与飞书发卡待另行明确授权。
- **框架主干收口已完成（提交 `55d050f109c390beece8c09b90d40fdf6afaf6ff`）**：全部 4 项改造已合入 `general-rollout/` 主干并通过全量回归（**220 项单元测试 + `fc_contracts.py` 全过**，较基线新增 9 组收口与坏轨拦截用例；保持单一全局 `max_attempts`）：
  1. **稳定性与外挂补丁收回**：`core/controller.py` 与 `backends/abra.py` 实现 `accepted: false` 自动核验 `abra status`、404 原 UUID 有界重提（上限 2 次）及超限/HTTP 413/非 404 显式写入 `holds`；新增 `core/transport.py` 并接入 `core/grade.py` 与 `core/prepare.py`，自动对 >45 MiB DinD 附件分块并在沙盒内 SHA-256 重组校验；`benchmarks/multi_if/__init__.py` 增加 `langdetect` 线程锁；`training/post_rollout.py` 支持 `focus` 显式 `"N"` 无损归一化与 3×180s `REVIEW_UNRESOLVED` 隔离；`core/decisions.py`、`core/reconcile.py`、`training/reader.py` 与 `training/segments.py` 安全隔离 `source["verified"]==false`、本地隔离缺 `answer.json` 及流式 SSE `stopReason=="error"` 残片；`core/native.py` 与 `core/campaign.py` 在 `native` 续轮自动复用 R1 ACR `bindings/` 及 `mirror/**/reused.json`（含 TMax 二级子目录）。
  2. **公共 OCC 确定性结构门禁与 `traj-filter` 质量复核前移（`collection` + `native` 共用）**：新增 `training/occ_gate.py` 并在 `core/campaign.py`、`core/native.py` 与 `rollout` 中统一接入 `pass_policy`（默认 `occ_ready`，保留 `post_rollout` 与 `hard_gates` 降级档）。在 `certify` 之后、`post-rollout` 之前零裁判成本执行 `segments.validate_pairing` + `validate_occ.py`，`post-rollout` 后衔接上游 `traj-filter` 规则扫描与双轮质量裁判；`native` 模式下不合规轨当轮未通过自动进入下轮重试，`collection` 模式直接扣除真实结构与质量淘汰监督量。
  3. **验收门禁**：新增 [test_hardening.py](../../general-rollout/tests/test_hardening.py) 覆盖 4 类坏轨（未声明工具名、未声明工具参数、`<think>` 泄漏、`reasoning_loop`）在双模式结算的真实拦截，以及上述全部稳定性与 ACR 复用用例，全量 220 项单测与 `fc_contracts.py` 全部通过无回归。
- **OSS 归档已完成，飞书发卡待凭据**：已于 `2026-12-27T18:40:30Z` 使用 `spx-foundry-internal 0.6.12`（`data-pre.simplexfoundry.com/bioinfra`）完成原生 V1 全部 37 份资产（36 基础 + 1 合版 `occ_192534bc4a558f52`）的 OSS 归档与逐文件远端回读校验（[archive.json](../../abra-experiments/task-33-deepseek-1214-v3-native-rollout/checks/occ-v1/archive.json)）；37 份 Data Card 离线校验全过，因本机未配置 `FEISHU_TENANT_ACCESS_TOKEN`，尚未执行实发（`feishu_messages: 0`）。
