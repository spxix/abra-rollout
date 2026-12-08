# 通用评测模式回归结果

`deepseek-v4.1-flash-1017` 在通用模式下完成全部 261 道纯闭卷题，261 次模型调用、零工具调用。同一运行时在双容器 HARD-51 上通过 43/51 题。闭卷三列实得 AIME 29/30、HMMT 30/33、GPQA 185/198。四列共 312 个固定题位全部取得正式作答与确定评分，无未运行或基础设施未评分样本。[逐题成绩、运行身份与补丁摘要](../../abra-experiments/task-4-general-eval/results/cases.csv) · [汇总与计时](../../abra-experiments/task-4-general-eval/results/summary.json)

## 成绩与协议

| 基准 | 实跑题数 | 本轮固定分母得分 | Task-2 闭卷或 Task-3 编码 | Task-2 沙盒原分 |
|---|---:|---:|---:|---:|
| AIME 2026 | 30 | 29/30（96.7%） | 30/30 | 30/30 |
| HMMT Feb 2026 | 33 | 30/33（90.9%） | 32/33 | 33/33 |
| GPQA Diamond | 198 | 185/198（93.4%） | 175/198 | 181/198 |
| SWE-bench Pro V2 HARD-51 | 51 | 43/51（84.3%） | 45/51 | — |

AIME 有 1 题、HMMT 有 3 题因长度截断计零，其余数学题全部答对。GPQA 实跑 198 题，其中 185 题正确、9 题选错、4 题截断，固定分母正确率 93.4%。评分先核验 Pi 轨迹及回执的结束原因，8 道截断题保留首次记录。HARD-51 有 6 题官方测试未通过、1 题模型补丁引起测试收集失败、1 题补丁应用失败，基础设施未评分 0 题。与 Task-3 的 45/51 逐题配对，2 题由 0 变为 1，4 题由 1 变为 0。[数学判分](../../abra-experiments/task-4-general-eval/runs/closed-math/grades.json) · [GPQA 主批判分](../../abra-experiments/task-4-general-eval/runs/closed-gpqa/grades.json) · [GPQA 075 补跑判分](../../abra-experiments/task-4-general-eval/runs/closed-gpqa-075/grades.json) · [编码判分](../../abra-experiments/task-4-general-eval/runs/hard50/grades.json)

与 Task-2 的闭卷分相比，AIME 少 1 题、HMMT 少 2 题、GPQA 多 10 题。Task-2 曾有 59 题使用本地工具，另有 8 题触发外部操作。此次逐题核验工具表与工具调用记录均为空，模型与推理档位一致，三个首题的输入分别从 6,245、6,147、6,211 tokens 降至 199、101、165。服务路由与运行环境同时变化，每题只有一个正式样本，分差无法单独归因于提示词缩短。[Task-2 报告](../task-2-math-knowledge/report.md) · [首题对照](../../abra-experiments/task-4-general-eval/runs/gate-3a/acceptance.json)

闭卷沿用 Task-2 题集、MathArena 数学提取与符号判等、GPQA 固定选项排列（seed 0）及 `simple-evals` 规则提取。与采用多次采样均值和模型裁判的公开结果相比，本轮保留单次采样、固定题面和确定性评分。编码沿用 SWE-bench Pro V2 的 HARD-51、Pi 原生提示、四个工具和 3,000 秒内层作答限时，在上海 FC 用 Harbor 0.27.0 干净回放。与发布方 Modal / Harbor 0.22 相比，本轮实配磁盘 15 GiB，内核 `vm.overcommit_memory=0`，部分 Go 依赖需要在判分沙盒中预置。[版本与协议](plan.md) · [Task-3 报告](../task-3-coding/report.md)

## 运行时与排程

AbraNext 独立分支 `wndai/general-eval-mode` 冻结于 `c5d487e09b55a568a82e8203ba45fe0554d763a4`，云效 448 产出的 `linux/amd64` 镜像摘要为 `sha256:24a2127bff9624bf5c5757b4d8e6742b0b9daeeace03b73556ecfc2878125f1a`。使用 P1 专享服务 `ds41_metagross_tmp_router`，模型最大输出 65,536 tokens，推理档位 max。原 `coding` 线上负例终态为 `sandbox/start_failed`，缺少平台侧精确拒单原因。同一预热进程在 UID 1001 本地重放时拒绝旧模式且模型请求为零。该子门禁由用户放行，后续正式 Run 均复用冻结镜像。[镜像自检](../../abra-experiments/task-4-general-eval/runs/gate-negative-ci-retry-3/uid-1001.json) · [门禁决策](../../abra-experiments/task-4-general-eval/runs/gate-negative-ci-retry-3/gate-decision.json) · [双路径探针](../../abra-experiments/task-4-general-eval/runs/gate-dual-probe/verified.json)

数学余量 61 题按原并发 48 完结。GPQA 余量主批 196 题为一个 Run（提交并发 128），第 075 题以相同冻结镜像与服务配置单独补跑（Run `54e8ce83-d27a-4559-a328-9ae7da5a6961`，Session `ses_01M8VTN084TPVVWZM1R58D0Z8B`，Task `run_01M8VTN4N85YZC01GSSAT1G56T`，零工具调用、得 1 分）；HARD-51 余量 50 题为一个 Run（提交并发 128）。按 Puck 任务起止事件回算，主批同时运行峰值分别为 104 和 49（起止事件配对 196/196、50/50）。HARD-51 的 Harbor 本地编排为 25 路，每次回放使用独立 FC 沙盒。主 Run 有 1 题在 FC 初始化阶段失败，零模型调用、零补丁。仅该故障题使用原模板受控补跑 1 次。[GPQA 时间区间](../../abra-experiments/task-4-general-eval/runs/closed-gpqa/task-intervals.json) · [GPQA 075 核验](../../abra-experiments/task-4-general-eval/runs/closed-gpqa-075/verified.json) · [编码时间区间](../../abra-experiments/task-4-general-eval/runs/hard50/task-intervals.json) · [故障证据](../../abra-experiments/task-4-general-eval/runs/hard50/fc-initialization-failures.json) · [逐题采用的作答](../../abra-experiments/task-4-general-eval/runs/hard50/scoring-set.json)

判分时还核对必测项覆盖。Vuls 第 22 题首轮只收集到 79/80 项必测，模块下载超时。补齐已核验的 Go 模块后，原补丁通过。Flipt 第 18 题的模型补丁在 `go.mod` 指定了未发布的依赖版本，Go 官方模块代理与校验数据库都返回 404，官方测试无法收集，计模型 0 分。Go 缓存仅用于独立判分沙盒。[Vuls 重放](../../abra-experiments/task-4-general-eval/runs/hard50/verifier-recovery-case022.json) · [Flipt 依赖版本核验](../../abra-experiments/task-4-general-eval/runs/hard50/unpublished-go-dependency.json)

HARD-51 两批从准备开始至最后核销的连续时间为 1 小时 26 分 12 秒，含两批之间的闭卷作业。相较 Task-3 的 8 小时 23 分 52 秒缩短 82.9%。两段编码批次实际占用时间合计 1 小时 4 分 51 秒，其中准备至主 Run 接受合计 5 分 24 秒，Task-3 相同准备口径为 4 小时 9 分 16 秒。此次直接使用上海 ACR 内网原图，作答和判分并发也同时提高。[分段计时](../../abra-experiments/task-4-general-eval/results/summary.json)

## 逐列抽查与验收

| 题目（均为 sample 1） | Session | Task | 结果 |
|---|---|---|---|
| AIME 015 | `ses_01M8VP6R8XB4ACYXYZ655Y8XPG` | `run_01M8VP7PYB0T44HN06A5V8ZZED` | 长度截断，计 0 |
| HMMT 007 | `ses_01M8VP6VWC7Y8F0FVBRVREC89G` | `run_01M8VP7QXQPVBQX8BB82NS5692` | 长度截断，计 0 |
| GPQA 018 | `ses_01M8VPQZBRBJN3DWMFQY74NW0P` | `run_01M8VPRP3PN3XB8AHVPEYZ3TAT` | 选项错误，计 0 |
| HARD-51 001 · NodeBB | `ses_01M8VNGBNCJ0GMMZP81A7V182P` | `run_01M8VNGG6MTPPPG28PE045VCYG` | 11,157 字节补丁，311 项测试，得 1 |

51 题各自核验外层工作目录、内层仓库基线、补丁哈希与判分沙盒身份。NodeBB 首题的模型补丁和官方 gold 补丁分别在同一模板的独立沙盒成功应用，两次均得到 1 分。首题核销后才创建余下 50 个私有模板。51 个正式作答沙盒逐个 GET 均为 HTTP 404，补齐了其中 11 个未获即时删除确认的记录。[沙盒终态](../../abra-experiments/task-4-general-eval/batches/solve-termination.json)

全部判分后按账本核销本轮共 51 个临时模板和 102 个临时标签，回读确认 `eval-pre` 零在途 Run、上海 FC 零在途沙盒，仅保留 2 个白名单模板。52 个原版镜像逐标签摘要匹配。评测 FC 密钥已轮换，旧值 HTTP 401、新值 HTTP 200。[模型补丁回放](../../abra-experiments/task-4-general-eval/runs/gate-3b/grades.json) · [金标回放](../../abra-experiments/task-4-general-eval/runs/gate-3b/gold.json) · [最终清单](../../abra-experiments/task-4-general-eval/batches/final-inventory.json) · [密钥验证](../../abra-experiments/task-4-general-eval/batches/key-rotation.json) · [证据校验和](../../abra-experiments/task-4-general-eval/results/checksums.sha256)
