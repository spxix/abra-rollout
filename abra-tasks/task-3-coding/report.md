# Abra 双容器编码评测结果

门禁 1～4 已通过。Suwen `deepseek-v4.1-flash-1017` 在 SWE-bench Pro V2 HARD-51 的 **51 题中确认通过 45 题（88.2%）**。全部 51 题均取得有效 0/1 分（45 题通过、6 题有效判为 0、0 题未评分）。独立于 HARD-51 的 OpenLibrary 单样本和双样本共 3 次作答全部通过。从首批模板准备到末批核销，正式两批评测用时 **8 小时 23 分 52 秒**。[51 题逐题结果（CSV）](../../abra-experiments/task-3-coding/batches/hard51-results.csv) · [总分与计时](../../abra-experiments/task-3-coding/batches/hard51-summary.json)

## HARD-51 计分与证据

每题 1 个正式样本，固定分母为 51。逐题按 Run、Session、原题哈希及补丁 SHA-256 锁定用于计分的归档，在同模板的另一干净实例运行发布方 PatchReplayAgent 与 verifier。有效回放有 45 题得 1、4 题得 0，另有 2 题按模型失分规则得 0，0 题未评分。逐题表列出 Run、Session、Task、样本号、补丁 SHA-256、判分目录和官方测试覆盖数。两批逐次尝试保留在原始结果索引。[首批 26 题](../../abra-experiments/task-3-coding/batches/hard51-01/outcomes.json) · [末批 25 题](../../abra-experiments/task-3-coding/batches/hard51-02/outcomes.json)

| 代码仓库 | 题数 | 回放 1 | 回放 0 | 模型规则 0 | 基础设施未评分 |
|---|---:|---:|---:|---:|---:|
| NodeBB/NodeBB | 1 | 1 | 0 | 0 | 0 |
| ansible/ansible | 8 | 7 | 1 | 0 | 0 |
| element-hq/element-web | 4 | 4 | 0 | 0 | 0 |
| flipt-io/flipt | 7 | 7 | 0 | 0 | 0 |
| future-architect/vuls | 4 | 3 | 1 | 0 | 0 |
| gravitational/teleport | 6 | 5 | 0 | 1 | 0 |
| internetarchive/openlibrary | 8 | 7 | 1 | 0 | 0 |
| navidrome/navidrome | 3 | 3 | 0 | 0 | 0 |
| protonmail/webclients | 5 | 4 | 1 | 0 | 0 |
| qutebrowser/qutebrowser | 4 | 4 | 0 | 0 | 0 |
| tutao/tutanota | 1 | 0 | 0 | 1 | 0 |
| **合计** | **51** | **45** | **4** | **2** | **0** |

## 逐样本抽查

| 批次 / case / sample | Session / Task | 核对结果 | 分数 |
|---|---|---|---:|
| hard51-01 / case-002 / 1 | `ses_01M8SMKQHYN01AEB03B1T44KC2` / `run_01M8SMMDF2YVPNGHTASVT2C12X` | 预算到期后冻结补丁，按官方测试结果计分 | 1 |
| hard51-01 / case-008 / 1 | `ses_01M8SMKQJMV79W3QC0M4PV8XST` / `run_01M8SMMDCWN8W51PPP73FYV8RP` | Ansible 缓存测试通过 49/58 项，保留首次 0 分 | 0 |
| hard51-01 / case-022 / 1 | `ses_01M8SPJ28FCCNKEN85NVDKR9DA` / `run_01M8SPJT4M0BAZT76JQTPMT9WG` | Vuls 输出的 146 条记录均通过，但 80 项必测中缺少 TestIsOvalDefAffected，覆盖 79/80 | 0 |
| hard51-01 / case-021 / 1 | `ses_01M8SP51ZNC918EN2FKEVEPHZV` / `run_01M8SP5QVYTS1V87KS863TPS2G` | 首次判分因销毁沙盒返回 503 留下 Harbor 异常；修复 `fc_environment.py` 退避重试与超时透传后，重放同一份归档补丁（`e4e6627c…`）无异常通过 134 条测试 | 1 |
| hard51-02 / case-002 / 1 | `ses_01M8T6NXE6C9ZF5KDMF6NA10RM` / `run_01M8T6PV8F5X43YWK07TKGXN3W` | 补丁新增的代码把 Go 接口的两个返回值当成一个，官方测试包编译失败 | 0 |
| hard51-02 / case-025 / 1 | `ses_01M8T9JWSYWBAHGMZTCMA7W1S6` / `run_01M8T9KJP2064TJ882J2V5N8E9` | 冻结补丁回放时 git apply 返回 1，按补丁应用失败计 0 | 0 |
| hard51-02 / case-018 / 1 | `ses_01M8TCVFGRKK7TXNHV6KSBWM3A` / `run_01M8TCVKWQP9RZEDZTW7QW45BV` | 定向补跑后导出 11,762 字节，独立回放共 5 条测试，覆盖 4/4 项必测 | 1 |

最终采用的补丁中，有 9 份在 3000 秒作答预算耗尽时冻结，其中 3 份得 0 分、6 份得 1 分。

## 批次准备与端到端耗时

**两批的准备阶段实测合计 4 小时 9 分 16 秒**，约占整场 8 小时 23 分 52 秒的 49%。两批顺序执行。每批从账本记下开始准备（`started_at`）计至平台接受主 Run（`accepted_at`），覆盖镜像同步、故障恢复、校验、模板就绪和提交。整场另计作答、独立判分、受控补跑和资源核销。下表时刻均为 12 月 2 日北京时间。[批次时间戳](../../abra-experiments/task-3-coding/batches/hard51-summary.json)

| 批次 | 镜像数 | 开始准备 | 接受主 Run | 准备耗时 | 核销完成 | 批内总耗时 |
|---|---:|---:|---:|---:|---:|---:|
| hard51-01 | 26 | 03:31:08 | 04:26:24 | 55 分 16 秒 | 06:24:44 | 2 小时 53 分 36 秒 |
| hard51-02 | 25 | 06:24:45 | 09:38:45 | 3 小时 14 分 | 11:55:00 | 5 小时 30 分 15 秒 |

### 镜像同步故障与已验证的恢复方案

末批准备耗时最长的是两张 ProtonMail 镜像，case-017 重传用时 **1 小时 48 分 39 秒**，case-016 用时 **1 小时 6 分 31 秒**。这里从各镜像首次发起重传计至 ACR 确认推送成功，包含中断、排查与恢复。首次失败前的传输和此后的模板创建单独计时。两张镜像在申请 FC 模板后，均再用 1 分 51 秒确认私有可用。[末批逐镜像账本](../../abra-experiments/task-3-coding/batches/hard51-02/templates.manifest.json)

| 末批镜像 | 实测故障与处置 |
|---|---|
| case-017 | 压缩镜像 5.39 GiB，目标仓缺少 525,950,936 和 2,065,420,935 字节的两个层。上传两次收到 HTTP 401，其中一次在分段重传启动 3,639 秒后发生，超过签发时剩余的 3,599 秒凭据有效期。断点恢复的前 12 分 37 秒仅确认 128 MiB。切换至实测较快的同一 GitHub CDN 域名地址后，余下 1.93 GB 在 6 分 21 秒内上传完毕，约 4.8 MiB/s。 |
| case-016 | 日志记录分块上传失败（`chunk_upload`），未记录 HTTP 状态，具体原因未确定。按摘要恢复缺失层后，原标签通过核验。 |
| case-018、case-019 | 原传输进程已退出，目标标签连续两次回读均不存在。在原标签上补传，分别用时 6 分 32 秒和 7 分 51 秒。 |

两批还遇到 ACR 标签索引延迟、SSH 推送回执缺失，以及 FC 模板列表与详情短暂返回不同的私有状态。对不确定的推送，按原不可变标签回读并核对源层与派生摘要，匹配即复用，确认进程已退出且标签仍缺失才补传。对模板，按原构建 ID 等待列表和详情均确认私有。[分块失败记录](../../abra-experiments/task-3-coding/batches/hard51-02/transfer-errors.json) · [传输与模板对账](../../abra-experiments/task-3-coding/batches/hard51-02/transfer-reconciliation.json) · [首批索引延迟回执](../../abra-experiments/task-3-coding/batches/hard51-01/registry-index-recovery.json)

同步流程已固化为通用 SOP：先锁定发布方 `linux/amd64` 镜像摘要，经上海分析机用 `crane copy` 将未改动原版镜像按原题名 `<instance_id>` 永久保留在上海 ACR 内网仓（已存在且摘要一致时直接跳过）；常规同步失败时自动切入断点续传回退，对 `>= 128 MiB` 缺失层实时测速择优 GitHub CDN IPv4 节点，4 路 8 MiB 分段拉取、每 64 MiB 重签 ACR 凭据并按 OCI 上传会话偏移续传。评测期在上海内网由已保留的 `<instance_id>` 临时追加约 10 KiB 环境捕获层并构建零 `steps` 私有 FC 模板；收尾时先确认 `<instance_id>` 完好，再一并核销 FC 模板、临时派生标签及 FC 回写的 `latest-fce2b-*` 标签。并新增跨数据集批量导入子命令 `retain`。[同步与构建](../../abra-experiments/task-3-coding/sync_and_build.py) · [分段读取](../../abra-experiments/task-3-coding/registry_ranges.py) · [断点上传](../../abra-experiments/task-3-coding/registry_upload.py) · [完整镜像同步 SOP](../../docs/aliyun-fc-e2b-sandbox.md#3-新数据集镜像批量导入与-fc-模板生命周期-sop) · [case-017 分段回执](../../abra-experiments/task-3-coding/batches/hard51-02/case-017-registry-upload.json)

### 单张镜像与整批传输估时

按两批冻结的源摘要读取 51 份 GHCR 镜像清单，逐份核验 SHA-256，再汇总清单中的压缩层大小。逐镜像相加为 **82.86 GiB**，按层摘要去重后为 **679 层、57.52 GiB**。单张镜像压缩大小的中位数为 1.21 GiB，最大为 5.39 GiB。[首批源摘要](../../abra-experiments/task-3-coding/batches/hard51-01/templates.manifest.json) · [末批源摘要](../../abra-experiments/task-3-coding/batches/hard51-02/templates.manifest.json)

**单张从同步开始到模板可用**，可用「目标仓缺失的压缩层字节数 ÷ 有效传输速率」，再加镜像校验与模板创建时间估算。取 case-017 恢复末段实测的 4.8 MiB/s，并假设没有长时间重试，中位镜像完全冷传约 **6～8 分钟**。case-017 按现场缓存只缺 2.59 GB，约 **10～15 分钟**，若 5.39 GiB 全部冷传则约 **20～25 分钟**。这里的速率是单个大层在多路读取下的合计值。前述 1 小时 48 分 39 秒衡量的是实际故障恢复窗口。

**整批完全冷启动的纯传输时间**，按「57.52 GiB ÷ 所有镜像任务的持续合计带宽」估算，假设共享层跨镜像只传一次。下表仅覆盖层传输，镜像校验与模板创建另计。

| 持续合计带宽 | 51 张镜像纯传输估时 | 条件 |
|---:|---:|---|
| 4.8 MiB/s | 约 3 小时 25 分 | 按单个大层实测速率串行折算 |
| 9.6 MiB/s | 约 1 小时 42 分 | 合计带宽达到该速率的两倍 |
| 19.2 MiB/s | 约 51 分钟 | 4 个镜像任务各自持续达到 4.8 MiB/s |

### 镜像准备与模型作答的并发收益

本轮镜像及模板准备并发 **4**，模型作答并发 **13**，独立判分并发 **8**。提高镜像并发，只有在持续合计带宽上升时才会缩短上表的传输时间。本轮未测得 4 个任务全程的合计吞吐。末批的模板就绪时间也显示了分批提交的机会。从开始准备算起，约第 41 分钟已有 13 个私有模板可用，约第 150 分钟已有 24 个，实际到第 194 分钟才提交整批。后续可让已就绪的小批先开始作答，与剩余镜像传输重叠，这部分收益尚待实测。[末批模板就绪记录](../../abra-experiments/task-3-coding/batches/hard51-02/templates.manifest.json) · [提交回执](../../abra-experiments/task-3-coding/runs/hard51-02/receipt.json)

模型作答并发可单独估算。两批主 Run 从提交接受到归档共处理 51 题，以两段耗时之和计算，13 槽实测为 **16.4 题/小时**。按各批原始题序和逐题实测 `stats.runMs`，将下一题分配给最早空闲的槽。以 13 槽排程为基准，仅将增加槽位节省的时间从实测总耗时扣除，保持单题用时、提交归档开销、镜像准备、补跑与判分耗时不变。整场吞吐增幅以同一 51 题、8 小时 23 分 52 秒为基准。[首批逐题时长](../../abra-experiments/task-3-coding/runs/hard51-01/platform.json) · [末批逐题时长](../../abra-experiments/task-3-coding/runs/hard51-02/platform.json)

| 模型作答并发 | 两批主 Run 处理率 | 两批合计节省 | 整场吞吐增幅 |
|---|---:|---:|---:|
| 13 槽，本轮实测 | 16.4 题/小时 | 基准 | 基准 |
| 16 槽，条件推算 | 18.4 题/小时 | 约 20 分钟 | 约 4% |
| 两批分别 26、25 槽，条件推算 | 28.1 题/小时 | 约 78 分钟 | 约 18% |

16 槽处于本轮冻结的 8～16 作答并发范围内。每批一次放满属于超出该范围的容量情景，其收益取决于模型服务在更高并发下维持单题速度。

## 资源核销与异常处置

正式批次与 OpenLibrary 试跑合计核销 52 个 FC 临时模板、52 个临时派生标签及 52 个 FC 建模板回写的 `latest-fce2b-*` 标签；逐项回读确认模板消失、临时标签均返回 `IMAGE_NOT_EXIST`，两项预存模板保留。上海 ACR `spx-sandbox/swe-bench-pro-v2` 仓内最终按发布方原题名 `<instance_id>` 保留全部 52 个与 GHCR 摘要一致的原版镜像，无其他残留标签。评测专用 FC 密钥已轮换，对同一模板列表端点实测旧值返回 401、新值返回 200。[首批账本](../../abra-experiments/task-3-coding/batches/hard51-01/templates.manifest.json) · [末批账本](../../abra-experiments/task-3-coding/batches/hard51-02/templates.manifest.json) · [镜像保留与清理回执](../../abra-experiments/task-3-coding/batches/acr-image-retention.json) · [密钥轮换回执](../../abra-experiments/task-3-coding/batches/hard51-key-rotation.json)

首批两题发生外层基础设施故障，一题在 FC 创建实例时失败，模型调用为 0，另一题模型结束后补丁导出失败。两题均无可核验的补丁，按相同题面、提交 SHA 和模板定向补跑后得 1。另三题判分时无法访问 Go 公共模块代理，核对依赖版本和官方校验和后，仅向独立判分实例预置公开依赖，重放原补丁，三题均取得有效 1 分。针对 `case-021` 暴露的长测试超时与 `DELETE 503` 收尾异常，在 [fc_environment.py](../../abra-experiments/task-3-coding/fc_environment.py) 中固化两项修复（`exec()` 显式透传 `timeout=timeout_sec or 0` 由 Harbor 接管限时；`stop()` 遇 `503: failed to delete FC session; retry` 按退避重试 `kill()` 并在报错时反查 `get_info()` 确认 404）。随后复用上海仓保留的原版镜像重放同一份归档补丁（无重跑模型），在干净实例无异常通过 134 条测试取得正式 1 分，临时模板与 `latest-fce2b-*` 标签已同步核销。[case-021 补判回执](../../abra-experiments/task-3-coding/batches/hard51-01-case021-replay/replay-result.json) · [首批外层补跑](../../abra-experiments/task-3-coding/runs/hard51-01/outer-retry.json) · [判分网络证据](../../abra-experiments/task-3-coding/batches/hard51-01/verifier-go-network.json)

末批主 Run 有 17 题正常结束，7 题在 3000 秒时冻结补丁，均通过归档校验。24 题按原补丁确认 20 题通过、4 题得 0。剩余的 ProtonMail case-018 在预算到期时导出失败，未形成可核验的补丁。同模板、同 Git 基线的独立导出对照成功后，只对该题定向补跑。[末批首次判分](../../abra-experiments/task-3-coding/runs/hard51-02/grades.json) · [导出对照](../../abra-experiments/task-3-coding/batches/hard51-02/case-018-export.json) · [补跑与判分](../../abra-experiments/task-3-coding/runs/hard51-02-infra-1/grades.json)

按本轮 51 题的实际耗时，暂缓 642 题全集和后续 Terminal-Bench 扩测。

## OpenLibrary 首题与判分定标

官方参考实现和空作答分别得到 1 和 0，均产生 128 条测试记录。另从隔离目录回放官方金标补丁，成功应用且得 1。正式试跑沿用同一私有模板，使用 3 个独立作答实例、3 个独立判分实例。归档目录均只出现补丁与沙盒回执，FC 清单确认上述实例全部结束。清理后首题模板消失、ACR 标签返回 `IMAGE_NOT_EXIST`、两项预存模板完好。[对照试验](../../abra-experiments/task-3-coding/controls/calibration.json) · [资源核销](../../abra-experiments/task-3-coding/batches/openlibrary-pilot/templates.manifest.json)

| 批次与样本 | Session / Task | 补丁字节 | 工具调用 | 独立判分 |
|---|---|---:|---|---:|
| 单样本，case-001 / 1 | `ses_01M8SGDHZYPHRPMAV1972H03NS` / `run_01M8SGDP6EZRXWYAHD1A3YENM4` | 8,207 | 56 次 bash | 1 |
| 双样本，case-001 / 1 | `ses_01M8SGY5XVVDX1QJH8A5Z07NSD` / `run_01M8SGYA270EX5KYN8TPDJ4AXR` | 3,763 | 45 次 bash | 1 |
| 双样本，case-001 / 2 | `ses_01M8SGY5YVDCYXKKVVJT474764` / `run_01M8SGYVTR7RBY0XWT5HRJ8A4G` | 7,977 | 57 次 bash、6 次 edit | 1 |

三次作答的 Git 基线均为 `1e32ae3ec085dc3ab8611b88b56baf6354fa0762`。三份补丁的哈希不同，分别核对原始 Session、补丁字节、干净实例与官方测试结果。单样本 Run 为 `eb16e501-9228-4703-8275-e14d0a1cda29`，双样本 Run 为 `dd15256e-040f-4b76-a774-8ddf0d1fec07`。[单样本](../../abra-experiments/task-3-coding/runs/openlibrary-single/grades.json) · [双样本](../../abra-experiments/task-3-coding/runs/openlibrary-double/grades.json)

## 运行条件与可比性

门禁 1 在冻结提交上通过 235 项 Harness 测试，成品镜像以 UID 1001 验收。平台缺输入负例记录 0 次模型请求和 0 次工具调用。门禁 2 核对运行镜像的 OCI revision 与提交一致，53 项预置环境配置已清空，无密钥访问 FC 返回 HTTP 401。[离线门禁](../../abra-experiments/task-3-coding/gate-1/offline-kernel.json) · [成品镜像负例](../../abra-experiments/task-3-coding/runs/image-kernel/verified.json) · [无密钥探针](../../abra-experiments/task-3-coding/runs/fc-probe-kernel/verified.json)

本轮使用 SWE-bench Pro V2 `v2.0.0`，`deepseek-v4.1-flash-1017` 每题一次正式作答。平台锁定 AbraNext 提交 `d13ba80a2e2a413796f485efb563efb633b74e23`。默认四种工具为 read、bash、edit、write，子代理关闭，作答禁网且限时 3000 秒，判分用另一实例运行发布方 PatchReplayAgent 和 verifier。发布方基线使用 Modal 与 Harbor 0.22，本轮使用上海 FC 与 Harbor 0.27.0。首题 FC 实配磁盘为 15 GiB，声明为 10 GiB。内核过量提交参数为平台只读的 0。门禁 3 已核对上述条件下的官方正负对照。[冻结协议与配置](plan.md) · [运行时与模型验收](../../abra-experiments/task-3-coding/runs/fc-probe-kernel/verified.json) · [发布方验收记录](https://github.com/scaleapi/SWE-bench_Pro-os/blob/66f92766bba642462d4bbe5479e83f91f9211862/v2/GATE.md)
