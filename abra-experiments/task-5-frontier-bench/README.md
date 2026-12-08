# 七项基准运行与接手

## 独立实验

已有七项均内置在 `./evaluate`。在工作区根目录执行以下命令。模型配置只含服务标识、模型名、上下文、输出预算、推理档位和思考回传开关。服务地址及令牌沿用受限的 `.private/llm/<SERVICE>.env` 中的 `url`、`token`，可选 `models`。禁止在命令行传令牌。新服务文件和模型文件均须为 0600，父目录为 0700。配置按字面读取，不执行 Shell。

```bash
cd /SPXvePFS/users/wndai/abra-rollout
set +x
umask 077
E=abra-experiments/task-5-frontier-bench
mkdir -p .private/models
test -e .private/models/example.env || install -m 600 "$E/model.env.example" .private/models/example.env
OUT=abra-experiments/flash-independent
"$E/evaluate" run --env .private/models/example.env --benchmarks all --concurrency 128 --output "$OUT"
```

用持久终端运行。在另一终端设置相同的工作目录、`E` 和 `OUT` 后查询。退出后按原配置和目录恢复。重复启动同一目录会核对身份与原 UUID。完成后复核结果，不产生第二份作答。

```bash
"$E/evaluate" status --output "$OUT"
"$E/evaluate" events --output "$OUT" --last 20
"$E/evaluate" resume --env .private/models/example.env --output "$OUT"
(cd "$OUT" && sha256sum -c --quiet checksums.sha256)
```

换模型时从模板复制一份新的受限配置并编辑，使用新输出目录。以下示例按 OfficeQA、Apex、AA 的顺序扩跑。

```bash
"$E/evaluate" run --env .private/models/another.env --benchmarks office apex aa --concurrency 128 --output abra-experiments/another-subset
```

- `all` 的稳定顺序为 `arxivmath apex hle aa deepswe office automation`。也可用逗号分隔。DeepSWE 默认全量 113 题（全套合计 2,309 题）。AA 按正负净分计。Office 同报 1% 与零容差。HLE、AA 裁判固定使用本轮专享 1017 服务、medium、温度 0。更换被测配置不改变裁判。
- 可替换模型须兼容既有 OpenAI 接口、Pi 工具和推理配置。HLE 另需原图输入能力。Pi 内部使用最高档，实际请求档位取 `REASONING_EFFORT`。沿用当前开发机的 eval-pre 登录、受限数据、官方评分依赖、分析机和上海云资源。入口复用静态定标与原版摘要，重新核对运行时、模板和首题。一次仅允许一个实验占用同一环境。
- 每项首题可提前并行验收，计入分母和全局额度。主批严格按指定顺序补位。前项没有待提交题时，后项可使用空位。平台排队也占槽，总数最多 128。创建窗口单独计算。资源账本变更串行核对，可与其他项作答、判分重叠。
- `experiment.json` 冻结身份与输入摘要，`runs/*/receipt.json` 先于提交写入。`progress.json`、`operations/current.json` 和事件显示最近一次采样时间与进度。按 `operations/workflow.json` 定位阻断阶段。状态不明先查原 UUID，禁止删回执。首次有效作答固定，已确认零会话的特定 CI 拒绝、创建重试耗尽且无作答、必需产物确认丢失均可按证据补跑，最多两次。已归档产物单独判分。无法证明归属、请求受理或有效性的异常保留现场。
- `<基准>/scores/` 逐题写入，`<基准>/results.json` 和 `summary.json` 按项结算，`excluded.json` 单列缺测。全局结果见 `results.json`，以 `complete.json` 和校验和为完成依据。受限内容只写入原私有任务目录下按输出路径摘要隔离的 `experiments/`。新实验不读取旧成绩，不更新 Task-5 交接，不轮换密钥。全新基准仍需接入题库与评分器。
- 以下无 `--output` 命令仅供原 Task-5 账本接手，包含专属结项动作。独立实验始终指定 `--output`。

## 复用验收范围

入口固定使用提交 `8ce797f1813320b41c15a6f1bbb107ae06637622`。启动时核对镜像、合成导出和定标证据。32 项编排测试覆盖换配置、跨项补位、提交回执丢失后的续查、导出恢复、清理及计分。已核验 1,463 题闭卷输入和 844 题 FC 附件摘要，另用历史 Apex 样本验证归档与判分。真实平台验证覆盖无 Key 探针和合成状态导出。未另跑第二个模型的七项全量实验。[验收记录](g2/formal/export-runtime/reuse.json)

状态为最近一次轮询快照。查看 `observed_at` 和 `progress.json` 区分本地待提交、已占槽和已判分。创建窗口按跨会话未确认完成的创建数保守放行，平台队列和镜像激活会影响实际吞吐。每项 `summary.json` 分列创建与必需产物的首次成功、恢复和最终成功，恢复分母为零时比率为空。初始定标、鉴权、归属或摘要异常如无法自动确认，请保留目录，先核对失败阶段、最近回执及原实例，排除阻断后使用同目录恢复。

## 导出失败的恢复顺序

1. 查看 `<基准>/exports/<Run ID>/<题号>.json`。区分作答结束、导出、落盘复核与最终 404。按步骤检查 HTTP、服务码、请求标识、异常类型、字节和耗时。缺失字段保留为空。
2. 每个产物最多追加两次传输尝试，退避带抖动。必需文件为已提交的 `model.patch` 或 `world_state.json`。合法空补丁按零分处理，工作区差异仅供诊断。必需文件落盘并回读校验后才主动正常销毁。
3. 导出耗尽时停止续租，申请最多 15 分钟恢复窗口，实际可用时间以租约和实例状态为准。入口按原实例、会话、创建标识核对归属，最多三次接续核验。只读取原状态，或从已停止工作的原实例再导出同一提交差异。恢复成功先在私有目录固定原件与摘要，再核销。进程中断请在窗口内用原命令恢复。控制器离线时由 FC 租约到期回收，恢复后仍需确认 404。
4. 若实例已消失且原件确实不可恢复，单列原异常并按每题最多两次的正式上限补跑。已确认落盘但归档暂不可见、身份冲突、未知提交状态或超过上限均须调查。轨迹重建只作诊断。判分失败只重放已校验原件。禁止按分数选择尝试。
5. `operations/events.jsonl` 和 `operations/decisions/` 记录恢复和创建窗口变化。单个偶发故障先独立处理。集中失败或持续限流时窗口从 110 降至 22，间隔至少 1.1 秒，累计 22 份干净记录后恢复。每个待创建样本只占一个创建名额。

## 首行历史账本

以下命令仅用于原实验。工作目录为本文件所在目录。查询优先使用离线快照，在线查询会读取平台状态。原实验执行和恢复共用同一把锁，验收通过后会执行已授权的专属轮换。结项后如需新成绩，请在独立目录启动。

```bash
./evaluate status --offline
./evaluate status
./evaluate events --last 20
./evaluate resume
sha256sum -c --quiet checksums.sha256
```

首行成绩见[报告](../../abra-tasks/task-5-frontier-bench/report.md)、[逐题明细](results.jsonl)和[指标](operations/metrics.json)。闭卷、DeepSWE 正式轮及两项共享环境分别位于 `g1/`、`g2/formal/` 和 `g3/`。工程轮、合成探针、导出异常的诊断重建均单独留档。首行与后续入口的运行时差异见[计划](../../abra-tasks/task-5-frontier-bench/plan.md#执行状态)。

## 接入全新基准

在独立实验目录放置公开的 `campaign.json`、受信任的 Python 适配器以及冻结输入清单。模型、题集、代码或镜像变动时使用新目录，旧回执保持只读。清单只保存标识和文件路径，凭据由适配器在运行时读取。命令中的路径指向新实验目录。

```bash
./evaluate run --campaign /path/to/campaign.json
./evaluate status --campaign /path/to/campaign.json
./evaluate events --campaign /path/to/campaign.json --last 20
./evaluate resume --campaign /path/to/campaign.json
```

清单字段为 `model`、`benchmark`、40 位 `commit`、含 `sha256:` 前缀的 `image_digest`、相对路径 `adapter` 和相对路径数组 `inputs`。首次启动冻结清单、适配器和所有列出的输入文件哈希。新模型须先配置对应服务及能力，新增基准须提供题目适配与评分器。仅替换标识不会自动完成这些适配。

适配器按顺序提供 `preflight`、`calibrate`、`pilot`、`evaluate`、`settle`、`summarize` 六个函数，每个接收清单字典和该阶段专属目录，返回目录内含 `passed=true` 的脱敏 JSON 证据路径。框架统一锁定身份、记录事件、校验门禁哈希、跳过已通过阶段并续接未完成阶段。阶段函数须按原 UUID 和归属账本幂等恢复。可复用 `operations.event`、`rates`、`policy_steps`，在该实验 `operations/current.json` 发布同口径采样。新适配器负责其平台提交、判分和资源授权，不会触发 Task-5 的密钥轮换。已用合成适配器验证中断续跑及身份漂移拦截。
