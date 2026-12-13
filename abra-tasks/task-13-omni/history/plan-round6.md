# Task-13 第六轮实施方案

**第六轮覆盖 27 个分项，DeepSeek 批量测试 1,312 题，Gemini 4 Carbon 小规模测试 270 题。** 两组共 1,582 题次，全轮作答并发目标为 128。[第五轮质检整改](traj-audit-round5.md)、迁移和离线回归已完成。两组全部归档，复核后 1,574 题有效、8 题未决，按现行规则入选 703 条。核销时云端在途与待核销临时资源均为零。详见[实跑报告](report-round6.md)和[执行进展](#执行进展)。

[本轮需求](brief-round6.md) · [数据集与协议](datasets-round6.md) · [实验入口](../../../abra-experiments/task-13-omni/README.md) · [第五轮报告](report-round5.md) · [第五轮实施记录](plan-round5.md#第五轮实施记录)

## 实施顺序与验收

### 1. 固定第五轮对照

按[冻结清单](../../../abra-experiments/task-13-omni/data/round5.json)、[逐题索引][samples]和[验收汇总][assessment]对齐样本、批次、运行身份和原判。保留历史处置结果，复用已归档的裁判记录和测试结果，离线回归不调用模型，不补跑未派题，不覆盖原账本。

| 核对目标 | 验收标准 |
|---|---|
| 历史结果与迁移 | 1,312 题逐题一致。1,303 题有效成绩、3 题判分未决、6 题未派，原入选 517 条的样本身份完全一致 |
| 现行规则选样 | 对第五轮已归档的 794 条训练轨迹按[固定规则](#建池与选样)重新选样，逐条解释与历史名单的差异。第五轮额外检查的历史结论不参与新选样 |
| 配置与批次独立性 | 相同原件和配置只改批次名，得分、未决和入选名单不变。更换配置后，各自的评分选项、题池和镜像绑定独立生效，公用目录内容不变 |

### 2. 修正配置、派发与选样

- **服务配置。** 同步修改[模型配置](../../../general-rollout/configs/models.json)和[加载器](../../../general-rollout/configs/service.py)。按服务名选同名条目，再在其中查模型 ID。用两个提供相同模型的服务做离线对照，核对作答和裁判各自的地址与参数。缺少同名服务或对应模型时明确报错，禁止跨服务取参。
- **Gemini 接入。** 与按服务名加载配置一并实施，复用现有作答、工具、判分和归档流程。按[接入与验收要求](#gemini-接入与验收)验证实际请求和原件。
- **按清单派发。** 删除题单冻结后的模型分类、来源对照复判和 MMMU 例外放行。用第五轮冻结清单核对派发输入与题序，确认无额外分类请求。保留文件完整性、附件、隐藏测试隔离及镜像绑定校验。
- **SWE-rebench。** 移除额外镜像探针及其结果读取、统计，移除逐条 Git 历史核查和选样时重复的测试得分判断。用[第五轮 48 份作答](report-round5.md#L73)验证官方测试的 42 份满分、3 份有效零分和 3 份未决分开保留，只有满分通过得分条件。
- **统一选样。** Task-13 只保留一套选样实现，验收、汇总和导出使用同一份结果。核对 K3 全轨长度边界、逐回合思考与工具配对，末次请求用量仅作诊断。部分正常回合无可见思考不按故障处理，不重采、不补写。专项排查已结束。

### 3. 整理框架与实验脚本

| 归属 | 实施内容 |
|---|---|
| [公用框架](../../../general-rollout/) | 复用现有调度、判分和导出入口。把 Task-12、Task-13 共用的构建、提交和版本校验从 Task-11 脚本中提取出来。预检、原件复判、质检和导出对账仅提取跨任务共用部分 |
| 公用评分和输入校验 | 将作答完整性判零和满分二值化拆为独立选项。去掉任务名、轮次名和实验路径分支。框架按清单同步镜像并校验输入、摘要和绑定，只读批次配置 |
| [Task-13 实验目录](../../../abra-experiments/task-13-omni/) | 各轮共用选题和配置生成逻辑。移除跨任务脚本导入、提交函数替换和新轮次对旧轮次脚本的依赖。保留本任务的验收、抽查、轮次比较与成本估算 |
| 轮次与批次配置 | 指定版本、服务、抽样、顺序、预算、评分选项和适用分项。冻结题池引用、清洗凭证、文件摘要和逐题镜像清单。归属账本、回执与运行产物写在实验侧 |

使用同一框架验证两套配置，再以独立实验配置复用已有基准。新任务应能仅凭框架入口、配置和必要的专项代码完成评测，无须导入旧任务脚本或增加任务专属分支。按历史协议核对结果后再清理被替代的实现。

### 4. 迁移数据和源码

1. **核验隔离后迁移。** 按[工作区规范](../../../AGENTS.md#存放与对应关系)核实目标目录权限 `0700`、文件权限 `0600` 和 Git 忽略规则，再将原始数据、必要转换结果和题池索引分别迁入 `.data/raw/`、`.data/processed/` 和 `.data/pools/`。迁移完成前沿用原受限路径，凭据和私密配置留在 `.private/`。
2. **验证可重建性。** 同一版本数据只存一份。重建题池时用 `sample_sha256` 核对样本身份和顺序，按批次清单的文件摘要核对输入和参考。跨分项不得只靠题号摘要去重，避免合并[不同样本](traj-audit-round5.md#数据存储与目录管理整改)。
3. **改用 Git 固定源码。** 新批次直接使用固定提交，记录提交 SHA 和依赖版本。取消按批打包及根目录解压，去除启动、续跑、导出和历史核验对源码包及独立 `runtime.json` 的依赖。按旧清单摘要核对历史版本，标明无法从 Git 还原的部分。
4. **核对后清理。** 通过本节重建核验和[第五轮逐题对账](#1-固定第五轮对照)后，删除 Task-13 历轮全部源码包、解压副本和旧 `runtime.json`，清除已由索引替代的题池副本、可按摘要重建的批次输入与参考副本及无证据价值的临时产物。保留原始数据、必要索引、运行回执、原始作答、裁判记录、测试结果与正式成绩。

### 5. 批量实跑

| 作答模型 | 每项抽样 | 公开评测（11 项） | 训练来源（16 项） | 固定分母 |
|---|---|---:|---:|---:|
| DeepSeek V4.1 Flash 1017 | Apex 全量 12 题，其余各 50 题 | 512 | 800 | 1,312 |
| Gemini 4 Carbon | 各 10 题，含 Apex | 110 | 160 | 270 |

DeepSeek 沿用[第五轮分层抽样方法](plan-round5.md#分项容量与新题优先契约)，用独立种子在各分项内无放回抽样。优先未跑过的题，不足时从历史题中补足。Gemini 从 DeepSeek 各分项题单中预先无放回抽取 10 题。两份题单在作答前一并冻结种子、题序和摘要，记录历史重合数。

两个模型对重合题使用相同的题面、附件、工具和评分协议，各自独立作答一次。两组分别保存运行身份、原件和成绩，不复用历史或另一模型的作答，不按运行结果换题。首次贯通样本计入各自分母。

**直接使用 [general-rollout 的调度](../../../general-rollout/README.md#环境档位与并发)。** 兼容的分项放在同一实验中，由框架自动补位。需要分开运行的实验可同时启动，按框架要求预分并发预算，合计作答并发 128。Task-13 只传配置，不沿用第五轮专用调度脚本，也不另写调度器。

## 版本与进度

| 位置 | 版本依据 |
|---|---|
| 编排与实验 | `/SPXvePFS/users/wndai/abra-rollout`，`main`，起点 `1fdae40d83d99e93be9b2343fac6c1e41beacfd3`。第五轮实跑以各批冻结清单和源码摘要为准，第六轮框架固定于 `601ea6e4782a3baa5850e962824e70110baa5f09`，主批编排与验收入口固定于 `e38bfda9d7b76690bce98b6b0ee9c026ad9a6118` |
| 外层运行时 | 仓库 `/SPXvePFS/users/wndai/AbraNext`，工作树 `/SPXvePFS/users/wndai/.codex/worktrees/task-13-omni/AbraNext`，分支 `wndai/task-13-omni`，派生基线 `51d375fdf470e4246e31d0e7f3a71f75431190a1` |
| 外层实跑版本 | 第五轮已推送提交 `880da4b73c5bc08db718f6a68384fde8b026a32e`，见[构建回执](../../../abra-experiments/task-13-omni/g1/880da4b73c5b/build.json)。第六轮 DeepSeek 复用此版本。Gemini 在同一任务分支推送 `337f3be85aacb65a4abc626b436e97dfeff45016`，构建对照 Run 为 `c757174c-2f79-4aaf-a741-a50690e2d053`。实际作答使用修复版 `2221a6f7371bd81bbeb82a54775cbb5355754d11` |
| 质检后离线整改 | 编排仓库 `main` 从 `d23d84a883a3cece2b1667a1722beb52b0e3e3ef` 固定至 `0b1540051d741deec712f5dbf7992b3f873de1cb`。外层同一分支从 Gemini 实跑提交推送至 `3549cf8180c0b41b107d25207d8ad858b269dfc4`。新外层仅做离线验证，未构建或投放 |
| 思考规则调整 | 编排仓库 `main` 从 `8d415df0542fee0ab9655e3d7a8e80faf8c69c2e` 固定至本地提交 `74445a7d1d1338a6da9fd3fe79731baa2531c5f0`。仅离线重选，外层运行时未变 |

## 执行进展

### 12 月 13 日思考规则调整与离线重选

**[第六轮重选](../../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/assessment-f601ff5ff74518b402cdea399f1a0ba4dae0523b1a6bb2492678ff97644571e0.json)保留原有 637 条，DeepSeek 新增 66 条，合计 703 条。** DeepSeek 入选 576/800，Gemini 入选 127/160。仅调整作答后的思考条件，建池、派发、计分及其余五项条件均未变。无新增模型调用或 rollout。

- [逐题核验](../../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/verified.json)覆盖全部 1,582 份归档，样本身份、得分和 K3 计数与调整前一致。新增轨迹均有部分正常回合未返回可见思考，其余回合的思考内容核验一致。
- [第五轮对照](../../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/round5/comparison.json)复现历史名单 517 条。此前重选 518 条，放宽正常回合的思考要求后再增加 68 条，入选 586 条。
- [离线测试](../../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/tests.json)通过框架 87 项、实验 5 项。覆盖部分或全部回合为空、报错、截断、遮蔽、文本摘要不符和导出计数不符。[更名回归](../../../abra-experiments/task-13-omni/checks/round6/offline/partial-thinking/renamed.json)在 6 个批次目录中重做验收与汇总，逐题结果一致。

### 12 月 13 日原筛选规则下的离线复核

**[复核结果](../../../abra-experiments/task-13-omni/checks/round6/offline/assessment-a60462c7cb5ec3ea15620b1e85dc70b0a313d570ed412a1ac4ed2398f8ba5f6e.json)覆盖 1,582 题，1,574 份有效、8 份未决。** DeepSeek 一份 TMax 原始零分在测试收集阶段中断，复核列为未决。其余原判一致。当时按逐回合思考非空的要求，两组分别入选 510 条和 127 条。未追加作答、裁判请求、付费调用或云资源，原始回执、原分和首次索引保留。

- [原件和导出核对](../../../abra-experiments/task-13-omni/checks/round6/offline/verified-53da4356b3df3946621dcb9d5d625bd4b574acc67fc2efbd94b3f68c7e476243.json)逐条比对身份、判分、K3 和六项选样条件。公用导出包含两份独立裁决，原判共 1,575 份。验收和汇总共用正式交付判断。Gemini 训练题中有 1 题未提交，另有 32 题未获满分。
- 新外层在模型请求后只写一次响应。复核历史轨迹时排除 34 条重复响应，保留终止回合。Gemini 逐请求核出 6 次上游超时、1 次服务错误，均缺用量。科学简答按工具返回统计 Python 执行，分别为 16 次、9 次。
- [更名回归](../../../abra-experiments/task-13-omni/checks/round6/offline/renamed.json)用 6 个新目录执行首批凭证查找、验收、汇总和导出核对，逐题一致。[准备入口](../../../abra-experiments/task-13-omni/checks/round6/offline/preparation.json)使用冻结环境信息和模拟额度，在更名目录准备四个分项，首批凭证摘要一致，19 份材料均复用原文件。[历史题单](../../../abra-experiments/task-13-omni/checks/round6/offline/history.json)按派发索引合并两组记录。重建第六轮两份题单，顺序和摘要未变。复验[第五轮对照](../../../abra-experiments/task-13-omni/checks/round6/comparison.json)仍为历史 517 条、逐回合思考非空口径 518 条。
- MMMU-Pro、BrowseComp 和 AutomationBench 的公用适配器不再读取实验题单。[按源重建](../../../abra-experiments/task-13-omni/checks/round6/offline/materials.json)覆盖这三项共 180 份材料及全部 270 对同题。经权限、身份、输入和参考摘要核验，1,125 对相同文件改用硬链接，回读摘要不变。
- [离线测试](../../../abra-experiments/task-13-omni/checks/round6/offline/tests.json)通过框架 87 项、FC 模拟 4 项、实验 4 项、数据 14 项、外层 48 项。外层类型检查和静态检查通过。[离线入口](../../../abra-experiments/task-13-omni/README.md#批次汇总)只读回源，复核结果与首次索引分开保存。

### 12 月 12 日实跑

以下均为北京时间。编排仓库在原分支固定既有实现 `da888eca1041b93f2ea3c19d03563d615ac83e8a`，选题、核对与镜像同步入口固定为 `7e11de399800ca520491a9b69d389efdcccd7924`。

- [第五轮迁移前对账](../../../abra-experiments/task-13-omni/checks/round6/comparison.json)逐题绑定冻结清单、46 批作答身份、归档摘要、正式计分和独立处置。1,303 题有效、3 题未决、6 题未派，历史入选 517 条。按调整前的六项规则重算 794 条归档训练轨迹，入选 518 条。唯一新增为 SWE 样本 `e3df29d2ba4d`，历史代码来源处置不再参与选样。48 份官方测试中 42 份满分、3 份零分、3 份未决。
- [DeepSeek 清单](../../../abra-experiments/task-13-omni/data/round6-deepseek.json)种子 20261217，1,312 题中 196 题与历史实跑重合。[Gemini 清单](../../../abra-experiments/task-13-omni/data/round6-gemini.json)种子 20261218，从前者每项抽 10 题，270 题中 45 题与历史实跑重合。未派样本没有历史作答，仍按新题处理。
- 19:46 [云端存量](../../../abra-experiments/task-13-omni/checks/round6/mirror-baseline.json)已绑定本轮清单，核实两仓 300 个既有标签、2 个受保护模板、无活跃 FC 实例。按冻结清单同步 100 个逐题镜像。
- [迁移后复核](../../../abra-experiments/task-13-omni/checks/round6/after.json)与迁移前逐题摘要一致。第五轮 1,315 份批次材料全部按文件摘要重建，覆盖 1,306 个已派样本和 9 份未采用的批次材料。用索引重建本轮两份清单，题序和摘要未变。历史源码固定在本地分支 `codex/task13-history` 的 [版本映射](../../../abra-experiments/task-13-omni/sources.json)，分支提交 `913d67b30177a7cbac11f0656efce84628e41e2e`。核对 [284 个文件对象和 128 份清单](../../../abra-experiments/task-13-omni/checks/round6/sources-verified.json) 后，已删除 113 个包及 128 份旧绑定。
- 20:06 DeepSeek [IFBench 首题](../../../abra-experiments/task-13-omni/round6-deepseek-pilot/checks/accepted.json) Run `d3d9a80e-4588-41eb-9812-a9461ba4fd5f` 得 1 分。归档、复判、分词和索引逐条一致。其余无需逐题镜像的 [1,211 题](../../../abra-experiments/task-13-omni/round6-deepseek-main/checks/material.json) 已冻结。主批与构建对照共享 128 个名额。
- Gemini 使用 HTTPS v2，按本轮确认设置将客户端单请求超时设为 3,600 秒，Provider 重试为 0，Agent 自动重试关闭且重试为 0，Wrapper 保留默认重试。整题时限不变。外层 48 项测试通过，含 Pi 加载真实配置文件的本地模拟。首轮图片和工具调用后第二轮返回 503，两轮各发一次，零自动重试，核对 `high`、65,536 输出上限及结构化思考回传。运行时在请求发出前再次校验两层设置。未发起清单外付费探针。
- [独立配置验证](../../../abra-experiments/task-13-omni/checks/round6/independent.json)在三个新目录直接调用公用入口，复用 IFBench 首题，换目录后清单不变，仅更换作答服务后材料和裁判不变。两套索引、镜像、二值计分选项另用[边界测试](../../../abra-experiments/task-13-omni/test_experiment.py)验证。
- [题池迁移](../../../abra-experiments/task-13-omni/checks/round6/pools-verified.json)逐字节重建 85 个题池文件，两份额外题号索引按摘要迁入 `.data/pools`，移除原副本。12 个有效池回读共 521,957 题。[批次材料](../../../abra-experiments/task-13-omni/checks/round6/materials-verified.json)共核对 2,743 份，移除 2,620 份可完整重建的输入与参考共 10,810 个文件。另 123 份涉及旧协议或停用来源的材料保留原件，182 个重复文件共享存储。恢复入口见[数据说明](../../../abra-experiments/task-13-omni/data/README.md)。
- 20:10 由公用控制器为 DeepSeek 主批预留 127 个作答名额，另 1 个用于构建对照。主批与镜像同步、Gemini 接入并行。
- 20:24 [Gemini 外层构建](../../../abra-experiments/task-13-omni/g1/337f3be85aac/build.json)通过。镜像 `sha256:b62df46a922ce1f34d4e28317a7c6b5358402eee48941b13e65a3588dc53b313` 的 revision 与推送提交一致。[客户端复验](../../../abra-experiments/task-13-omni/checks/round6/carbon-offline.json)使用同一版本加载 Pi 设置，在模拟 503 下确认没有重发。主批调度和清理期间，同一份公用运行代码保持冻结。历史入口精简和汇总程序分别固定于 `2e7b38982de283a79021affea48d8e6b37e92a17`、`663f9794f92f66c07c02547eb8314a924c5dfdf2`。
- 20:29 [Gemini 三题预检](../../../abra-experiments/task-13-omni/checks/round6/unstarted/round6-gemini-pilot/checks/preflight-2026-12-12T12-29-15.999217+00-00.json)通过。跨批预检原来将未终结 Run 内已释放样本计入占用。实测原始题数合计 186，控制器实际保留 127。预检入口修订为 `7046a36ac006b0e3b5da44440d801667e42f0153`，按实验核对已生效、待生效和仍保留名额的最大值。三题材料冻结于 `663f9794f92f66c07c02547eb8314a924c5dfdf2`，未改动运行清单和模型设置。首次预检在提交前退出，没有创建 Run。
- 20:52 [镜像同步](../../../abra-experiments/task-13-omni/checks/round6/mirror.log)按原账本核对 SWE 和 TMax 各 50 个镜像，100 个均绑定。两批按编排提交 `ba6ac0920a1dc5b22671662c60c607a5f3b5a3a2` 冻结。首次账号分页返回重复项，提交前退出。按原清单重查通过后，由主批逐步释放名额，21:03 起派发 SWE。
- Workplace 有 1 个样本在工具执行前被参数校验拒绝一次。按[离线复判](../../../abra-experiments/task-13-omni/workplace.py)逐次核对，20 个已执行调用的返回值一致，独立 Gym 与原地计分均为 1。保留原隔离记录和独立裁决。复判实现固定于 `ee870cb695476cea7cb5eed1c941c948ee150073`。
- 21:08 DeepSeek 1,312 题全部派发，[SWE](../../../abra-experiments/task-13-omni/round6-deepseek-swe/checks/material.json) 和 [TMax](../../../abra-experiments/task-13-omni/round6-deepseek-tmax/checks/material.json) 各 50 题。[TMax 全批回源](../../../abra-experiments/task-13-omni/round6-deepseek-tmax/checks/assessment.json)含 3 份超时零分。
- Gemini 首题 Run `4091aadf-9ce5-429d-b8c3-db9ab8dd1c3f` 未进入作答。平台报告 `instance_not_ready`。第 5 次启动期间核实无 Task ID、无模型统计和会话日志后取消。21:12 [终态与清理回读](../../../abra-experiments/task-13-omni/checks/round6/unstarted/round6-gemini-pilot/checks/no-task.json)通过，已按原账本释放该次未启动尝试。保留完整回执和同一份三题清单。
- 离线用该 Run 的脱敏配置启动 ACP。直接传上游路径时绑定成功，改用 agentd 本地路由 `/v1` 时复现请求前设置校验失败。平台只报告启动超时，未给出进程内异常。外层已推送 `2221a6f7371bd81bbeb82a54775cbb5355754d11`，由提交端核对 HTTPS v2，在通用模式按 Carbon 模型 ID 固定客户端设置。相同本地路由下 ACP 绑定通过，48 项测试、类型检查和静态检查通过。构建对照 Run `6a918390-a79e-4bf9-99cb-e6c36cfad66c` 使用 DeepSeek，实验配置和未启动记录汇总固定于 `0e0dd4f98c5bf5cb1c42262a4da059be4666a3ba`。
- 21:19 [DeepSeek SWE 验收](../../../abra-experiments/task-13-omni/round6-deepseek-swe/checks/assessment.json)已按 50 题对账。43 题满分、6 题零分、1 题未决。未决样本 `31be483f86d6` 的官方测试日志显示 Cargo 断网下载失败，原件复判仍为 `no_test_execution`。未补采。按固定规则入选 14 条。
- 21:20 [修复版镜像](../../../abra-experiments/task-13-omni/g1/2221a6f7371b/build.json)通过构建与提交核验，[本地路由模拟](../../../abra-experiments/task-13-omni/checks/round6/carbon-offline-2221a6f7371b.json)在 503 下未重发。首批三题按原清单核对题序和全部材料摘要，修复前后一致。编排固定于 `e26673822832e3205ca72df1b71e753cee1785f8`，按分项记录原件区间的作答并发和耗时。
- 21:31 DeepSeek 主批 1,211 份作答全部归档，1,210 份框架计分和 1 份独立裁决已齐。新镜像构建 Run 曾触发主批外部占用保护。自动回读终态后，原 2 份待验证产物进入独立验证，未重采。
- 21:39 [Gemini 首批验收](../../../abra-experiments/task-13-omni/round6-gemini-pilot/checks/accepted.json)通过。IFBench、DocVQA 和 AutomationBench 三题各得 1 分，计入固定分母。三份会话的客户端超时均为 3,600 秒，Provider 和 Agent 重试均为 0，Agent 自动重试关闭。实际请求共 12 次，图片 1 张，工具调用 26 次。工具题 10 次请求累计回传 45 个历史助手回合，思考及结构化字段摘要均与原响应一致。三题均已回源复判，缺失思考及工具配对异常为零。
- [Gemini 主批](../../../abra-experiments/task-13-omni/round6-gemini-main/checks/material.json)另 267 题，270 个重合样本的完整材料摘要与 DeepSeek 一致。主批启动时预分 124 个作答名额，另 4 个保留给 DeepSeek TMax 尾批。
- 21:43 [Gemini 主批预检](../../../abra-experiments/task-13-omni/round6-gemini-main/checks/preflight-2026-12-12T13-41-10.052463+00-00.json)后，两组作答同时保留 128 个名额。21:47 [DeepSeek 主批导出与索引复核](../../../abra-experiments/task-13-omni/round6-deepseek-main/checks/assessment.json)覆盖 1,211 份有效判分，入选 479 条。
- 21:59 Gemini 270 题全部派发。TMax 有 1 题被服务过滤，框架计零。AA-OmniScience 样本 `4e1ac8733234` 同样收到 `content_filter`，会话保留中途文本。回读确认只有启动和失败事件，无正式交付。按未提交的过滤结果独立计零，未向裁判发送中途文本。复核入口 `3a5708358ff410a750beb3ee750bd4b81e4a4700`。汇总 `a93cd7ffd1441e22da5c04fa4a6a8bb110ef5322` 区分完整提交、内容过滤、平台调用和压缩记录。
- 22:15 回源核对的[五份上游超时证据](../../../abra-experiments/task-13-omni/checks/round6/upstream-timeout-bec72549cd48436a8bd764b281eafd31d88ead34772772d149a10f69f879fc35.json)分别来自 ArXivMath 2 题、Apex 1 题、HLE 2 题。单次请求约 1,800 秒，已收 HTTP 200 和流内超时，均无交付。保留未决，未重发付费请求。

### 12 月 13 日首次汇总与核销

- 00:03 [Gemini 主批](../../../abra-experiments/task-13-omni/round6-gemini-main/checks/assessment.json)收齐。加首批 3 题共 270 份，264 份有效，6 次上游超时中 1 题有可核验的空补丁，另 5 题和 [1 题 OfficeQA 服务错误](../../../abra-experiments/task-13-omni/checks/round6/service-ed2f6d8fd25d25772968a90283f7bb423beb0af2085983475766f610e48926fa.json)保留未决。没有重发付费作答。
- 00:09 全部调度结束。DeepSeek 1,312 题归档，首次判分 1,311 份，1 份 SWE 未决。[首次汇总](../../../abra-experiments/task-13-omni/checks/round6/assessment-65d58d6f10f6e059fcb499739afea1cd023892789232146a4b1213b497f97ec1.json)与[独立索引核对](../../../abra-experiments/task-13-omni/checks/round6/verified-e6a88cf68b5f8bd86b52c7ae05b8707cb2704c0045cb0e20a01c2dcc505fd67e.json)覆盖 1,582 题、270 对同题和两份入选名单。训练分别入选 510/800、127/160。按保留和原件重建的作答峰值分别为 128 和 125，详见[并发与耗时](report-round6.md#并发与耗时)。
- 00:09 [云端回读](../../../abra-experiments/task-13-omni/checks/round6/mirror-audit-2026-12-12T16-09-26.564523+00-00.json)确认新增 150 个标签均有绑定，保留原有 300 个标签和 2 个受保护模板。00:12 [661 个 Run 回读](../../../abra-experiments/task-13-omni/checks/round6/readback-a30cec5eae7a2a8eada90a2bb245252e8504a06a29bed341951f8841bf0c8564.json)完成，660 个完成、1 个未进入作答即取消，容器清理通过，账号在途与待核销临时资源均为零。
- 汇总固定于 `64e1fcabb9a6a2c38b3d255ca53a4c1256d09043`，保留缺失用量的调用以及缩减额度时仍占用的名额。测试路径修正固定于 `6c3750974374bef606bd40b79d7a75549a541dfd`。框架 85 项全部通过，无跳过。FC 模拟 4 项、实验 3 项、数据 14 项均通过，含[超时未提交但原地测试满分](../../../general-rollout/tests/test_limits.py)、[第三次传输失败](../../../general-rollout/tests/test_scale.py#L224)、[同模型跨服务](../../../general-rollout/tests/test_scale.py)及两种批次配置。重建验收汇总摘要未变。

## 共用配置

### 模型分工

DeepSeek 主批沿用 `ds41_metagross_tmp_router` 的 `deepseek-v4.1-flash-1017`。沙盒作答走 VPC，使用 `reasoning_effort=max` 和服务默认采样参数。开发机裁判走公网，独立加载[裁判配置](#裁判配置)。DeepSeek 作答和两组的 DeepSeek 裁判共享 `suwen-metagross` 额度。Gemini 使用独立作答服务和额度。

### 付费模型调用

实施阶段仅安排 Gemini 4 Carbon 的 270 题付费验证，包含首次贯通题。按题次和实际服务请求分别核算，多轮调用、用量和费用按回执对账。其他付费服务和正式 Teacher 采集不在本轮范围内。

### Gemini 接入与验收

1. **服务与路由。** 在 [models.json](../../../general-rollout/configs/models.json) 按服务名 `gemini-4-carbon-infron` 配置 `google/gemini-4-carbon`。已从 HTTP 切换到接口文档的 HTTPS 入口（本机 `docs/gemini-api-wrapper-v5.0.md` 第 22 行）和 `/onerouter/v2`。加载器保留已有的 `/v1` 或 `/v2` 后缀，无版本后缀的旧入口仍补 `/v1`。凭据仅从私密配置读取。
2. **思考与请求参数。** 模型的 `thinkingLevelMap` 将 `high` 映射到 `high`，实验显式指定 `thinking_level=high`。复用[框架的档位选择](../../../general-rollout/backends/abra.py#L79)，[请求验收](../../../general-rollout/backends/audit.py)按批次有效配置核对。离线检查两种路由和两组实际生成的参数，核对窗口、输出上限及代理的 v2 约束（同文第 68 行）。两组沿用同一 DeepSeek 裁判，已冻结题池不重新分类。
3. **端到端验收。** 在 `eval-pre` 从 Gemini 清单内以并发 1 先跑 1～3 题，覆盖文本、图片和多轮工具调用。按脱敏请求记录核对模型、HTTPS 路由、`high` 档和实际输出预算，回源核对逐回合 `thinking`、工具调用与返回、最终交付、判分和导出。链路贯通后按可用额度继续完成余下题目。模型失分照常记分，思考缺失沿用[固定筛选规则](brief-round6.md#rollout-前后固定筛选规则)，不因失分或缺失重采。

### 作答窗口与训练长度

| 任务 | 上下文窗口 | 压缩阈值 | 单次输出上限 |
|---|---:|---:|---:|
| 单轮 | 400,000 | 383,616 | 131,072 |
| Agentic | 320,000 | 303,616 | 65,536 |

表中为两组实际使用的窗口与上限，单位为 tokens。Gemini 的两档上限均已由请求原件核实，见[用量对账](report-round6.md#模型配置用量与费用)。Pi 自动压缩预留 16,384 tokens，按剩余上下文动态调低单次输出上限，无整题累计输出上限。训练长度按 K3 模板独立核算。

### 作答提示与工具

| 作答方式 | 系统消息 | 用户消息与工具 |
|---|---|---|
| 单轮无工具 | 数据集有系统提示则沿用，缺省为空 | 按原协议发送题面、格式要求和附件，无工具 |
| 自定义工具 | 同上，BrowseComp-Plus 用换行占位 | 按原协议发送任务指令，只开放本题声明的函数 |
| Pi 文件和 shell 工具 | 保留 Pi 默认系统提示和工作目录上下文 | 数据集专用系统提示置于用户消息原题之前，开放 `read`、`bash`、`edit`、`write` |

使用 Pi 默认系统提示的任务仅有 [OfficeQA Pro](datasets-round6.md#office)、DeepSWE、SWE-rebench 和 TMax。

### 作答时限、轮数与工具调用次数

所有启用项整题作答限时 10,800 秒。原地验证与独立判分单独计时。按[分项协议](datasets-round6.md#每题作答时限与轮数)执行，达到步限或时限后不追加末轮。下表单位为秒。

| 路径 | 上游原作答 | 现行作答 | 原地验证 | episode | deadline |
|---|---:|---:|---:|---:|---:|
| SWE-rebench | 3,000 | 10,800 | 2,400 | 14,400 | 18,000 |
| TMax | 600 | 10,800 | 300 | 12,300 | 15,900 |
| Workplace | 10,800 | 10,800 | 180 | 12,180 | 15,780 |
| 无原地验证的容器作答 | 10,800 | 10,800 | 无 | 12,000 | 15,600 |
| 单轮本地后端 | 10,800 | 10,800 | 无 | 12,000 | 27,600 |

### 环境与权限

外层使用普通用户。常规工具内层为 2 核、8 GiB，SWE-rebench 与 TMax 外层为 4 核、12 GiB，含内层。SWE-rebench 作答和原地测试均在断网内层容器中执行，TMax 保持既有网络设置。按[各项协议](datasets-round6.md#network)隔离参考和隐藏测试，原地验证在作答结束后注入测试，独立容器验证从归档交付物在干净断网环境中恢复。

## 计分与轨迹

### 作答结束与判分

- 所有启用分项先核对终止原因和最终提交。输出截断、步限仍未提交、整题超时仍未完成提交均记零。最后一步正常提交、动态下调输出上限后正常结束的照常判分。缺失的工具返回不补造。
- 公开评测按[发布方协议及本任务偏差](datasets-round6.md#公开评测速查)分项报告，保留负分。训练来源按[各项协议](datasets-round6.md#训练来源与候选池)判分。IFEvalG、DocVQA、InfographicVQA 和 TextVQA 保留原始指标，满分记 1，其余有效分记 0。Arena 清理后非空记 1，空答记 0，报告完成率。DeepMath 和 ChartQA 沿用原评分器。
- 模型失分保留首次结果，不重采。基础设施异常单列，仅对已核实故障按既定上限恢复。仅判分中断时重放同一归档产物。官方测试给出有效零分时保留零分，缺少有效判定记未决（`score = null`），均保留原件与测试日志。

### 裁判配置

正式裁判固定使用 DeepSeek，`reasoning_effort=minimal`、温度 0、单次上限 32,768 tokens。保留各项提示、分阶段判定和解析规则。裁判输出截断时仍按协议解析，首次有效判定直接采用。无法解析时每阶段最多三次判定，传输失败独立计数，第三次失败即耗尽预算，耗尽仍无有效判断则记未决。

### 建池与选样

**[Task-13 固定筛选规则](brief-round6.md#rollout-前后固定筛选规则)跨轮次持续有效。只有用户本人后续显式要求才能按指定范围变更，须同步 brief、plan、[datasets](datasets-round6.md#filters) 和受影响的现行文档。** 不自行增删条件、阈值、例外或流程。

建池时去除纯选择题、合成拒答题和需要实时交互裁判的算法题，保留原有分项清洗、去重和[防污染范围](../../../abra-experiments/task-13-omni/data/blacklist.json)。沿用已筛好的 12 池，题单确定后直接派发，不按关键词、图片或分项再筛。公开评测按各自协议选题。

只保留同时满足以下六项条件的训练轨迹。作答完整，按协议满分，原件可完整回源复验，K3 整轨不超过 400,000 tokens，至少一个助手回合有非空 `thinking` 且已返回的思考内容无遗漏、遮蔽或截断，工具调用与返回正确配对。允许部分正常回合没有可见思考。SWE-rebench 只用通用 `score == 1` 判断得分。科学简答 Python 按最终答案判分，另计实际调用 Python 的合格轨迹数。诊断标签和导出前材料复核不参与选样。

### DR Tulu 2

仅启用 [Web 和 Finance](datasets-round6.md#tulu)，Science 继续暂缓。

### 轨迹索引

完整会话和事件日志留在 AgenticFS。轻量索引关联样本、原件路径、Run / Session / Task ID、终止原因、分项成绩和选样结果。按样本身份、参考与交付物摘要、评分版本和裁判配置绑定[独立复判](../../../abra-experiments/task-13-omni/README.md#独立复判)账本，逐条对账。按正常、报错和截断三类助手回合分别统计思考缺失次数及涉及的轨迹数。用量与成本以平台账单为准。

## 调度恢复与收尾

开发机仅做轻量编排、预检、离线判分和单元测试。批量回源和 K3 分词在分析机执行，镜像同步在云端执行。只按摘要和索引处理受限样本。

选题、材料准备、镜像同步和离线回归按依赖并行推进。提交前在 `eval-pre` 核对[账号](../../../docs/abra-login.md)、在途占用、实际可用额度、环境净化、版本、镜像和时限。新链路通过离线正负对照后，各自用清单内 1～3 题、并发 1 验证提交、归档和判分。

**验证通过、资源充足时全轮直接开到 128 个作答并发。** 两组按框架配置分配并发，共享平台总预算。DeepSeek 无须等待 Gemini 接入或验收。Gemini 按服务可用额度并行推进。继续并行归档、判分和独立验证。作答与裁判共用服务时，按实际可用总额度配置共享上限，计入裁判占用。局部受阻只影响相关任务，限制解除后恢复。

文件锁下先记录脱敏回执，固定 UUID 幂等提交。状态不明先查原 UUID。明确额度耗尽时暂停共享额度的新增提交，继续收集和判分，实测恢复后按原账本续接。

DeepSeek 和 Gemini 分别按 1,312 题和 270 题逐项对账，分列有效成绩、失败原因、未决和未派，逐列抽查样本与运行身份。训练轨迹入选率的分母分别为 800 和 160。两组同题对照按预先冻结的 270 题列示，缺测单列。按模型报告实际并发、空闲原因、耗时、用量和合格轨迹数，说明 Gemini 后续采集的适用范围。

新增云资源记录创建前存量和归属。整批判分结清且无在途和待补跑引用后，先核验整批归属，任一不符则整批不删，清理后回读核销。

[samples]: ../../../abra-experiments/task-13-omni/checks/round5/sample-index-aad2997921a0c656fccae0ba18654827d25b7d10e56594225154f32f8f19abfc.jsonl
[assessment]: ../../../abra-experiments/task-13-omni/checks/round5/assessment-3e39d6a4ebb3df681fe8228e88f42fb69b229669df5b1538dbd6a5c72d1b5469.json
