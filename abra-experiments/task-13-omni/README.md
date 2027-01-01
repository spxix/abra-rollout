# Task-13 实验入口

[第七轮需求](../../abra-tasks/task-13-omni/brief.md) · [整改与验收方案](../../abra-tasks/task-13-omni/plan.md) · [第七轮筛选规则](../../abra-tasks/task-13-omni/brief.md#rollout-前后固定筛选规则) · [验收报告](../../abra-tasks/task-13-omni/report.md) · [独立质检](../../abra-tasks/task-13-omni/traj-audit.md) · [第一至第六轮复核](../../abra-tasks/task-13-omni/rollout-readiness-review.md)

本目录保存历轮题单、配置、运行证据及复现入口。新实验使用[通用入口](../../general-rollout/README.md#跨批采集入口)。这里的选题、历轮对照和同题分析只用于本任务。

| 位置 | 复验用途 |
|---|---|
| [第七轮账本](round7/) | 构建、分片回执、调额、正式判定、交付与资源核销 |
| [第七轮对照](checks/round7/) | 跨轮对比、时间线、平台回读与独立读取摘要 |
| [离线验收](checks/round7/offline/) | 历史回放、规模及[独立额度修复后的测试结果](checks/round7/offline/tests-d64b8a6dd28c.json) |
| [独立审计](checks/round7/audit/) | 审计程序、脱敏结果和[摘要清单](checks/round7/audit/SHA256SUMS)，按[原审计版本与复验入口](../../abra-tasks/task-13-omni/traj-audit.md#样本定位与复验入口)定位 |

Git 保留源码、任务文档、配置及已入库摘要。批次目录、逐题记录和审计目录沿用原工作区，文档中的本机证据链接需要相应目录。原始轨迹留在 AgenticFS。以下操作按用途独立使用，历史批次无须重新提交或核销。

## 执行环境

在工作区根目录执行。分析机按 `eval-pre` 的 tenant 和 owner 访问 AgenticFS，私密服务配置留在 `.private/llm`。本地只处理冻结材料、轻量复判和脱敏索引。

```bash
umask 077
export PYTHONPATH="$PWD/.local/omni/main-extra:$PWD/general-rollout"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
P="$HOME/.cache/abra-leaderboard-official/venv/bin/python"
C="$HOME/.cache/abra-coding-eval/venv/bin/python"
E=abra-experiments/task-13-omni
G=general-rollout
X="$E/round7"
```

## 第七轮复现

单独复验并发控制时，沿用上面的环境执行 `"$P" -B "$E/acceptance.py" capacity tests`。该入口包含历史缩容回放、模拟提交、丢回包重启和全新目录贯通。下列完整离线命令还会访问历史材料和归档。

[验收程序](acceptance.py)按冻结摘要核对材料、第五轮名单、第六轮双模型全量回放和独立读取。历史复判只使用既有裁判输出与测试证据。全新目录贯通使用模拟平台、真实 K3 资产及本机 `.local/general-rollout/k3-check` 的读取依赖。原始题单在 `.data/processed/omni/round7/deepseek/manifest.json`，对应[脱敏摘要](data/round7-deepseek.json)和[实验配置](round7.json)。

```bash
"$P" -B "$E/acceptance.py" tests materials fifth sixth capacity scale
.local/omni/data/venv/bin/python -B "$E/sample.py" "$E/round7.json"
```

[实跑目录](round7/)保存预检、构建对照、分片及调额账本。批名为 `r7-pilot`、`r7-main`、`r7-swe`、`r7-tmax`。镜像同步和整批核销使用 `$C`，逐题镜像的准备与控制器共享[云 SDK 依赖](../../general-rollout/README.md#环境和材料)。镜像存量、来源与逐题绑定在 `.data/processed/general-rollout/campaigns/round7/images/`。首次作答与独立验证按固定 UUID 保留。批内 `decisions.json` 汇集正式判定和证据摘要，`evaluation.json` 定位带分索引。

以[训练交付摘要](round7/training.json)和[独立回读结果](checks/round7/independent.json)核对本批索引。下列命令不提交模型任务。`compare` 按题序和生效判定核对带分索引及训练名单，`readback` 只读查询本账号并保存带时间戳的终态快照。结果见[第七轮报告](../../abra-tasks/task-13-omni/report.md)。

```bash
H=40259514a29f8be888a48ddc63ce2ca6938a6e298796b90ea55b84d9a3b2e5c5
I=.data/processed/general-rollout/experiments/round7/exports/training-$H.jsonl
"$P" -B "$G/rollout" read-training "$I" --sha256 "$H"
"$P" -B "$E/report.py" "$E/round7.json" compare
"$P" -B "$E/report.py" "$E/round7.json" readback
```

## 第六轮历史批次

以下为历史操作记录，绑定[第六轮配置](round6.json)和[当轮实施方式](../../abra-tasks/task-13-omni/history/plan-round6.md)。

```bash
"$P" -B "$E/test_experiment.py"
"$P" -B "$E/data/active.py"
"$P" -B "$E/regression.py" after "$E/round6.json"
.local/omni/data/venv/bin/python -B "$E/sample.py" "$E/round6.json"
```

[选题](sample.py)只读取核验过的来源、既有题池及历史身份。再次生成同一清单时逐字节核对。两组的清单摘要分别在 [DeepSeek](data/round6-deepseek.json) 和 [Gemini](data/round6-gemini.json)，原始索引在 `.data/processed/omni/round6/<模型>/manifest.json`。[历史来源](data/history.json)按轮次列出各模型的冻结题单和派发索引。未派题不计入历史，同题跨模型只计一次。历史数据和重建入口见[数据说明](data/README.md)。

[experiment.py](experiment.py) 仅供离线回放和数据核对。第六轮准备与提交脚本保存在编排提交 `7e2667acb5f35cffe9249fccb1de709f91f004c9`。原始批次清单、分片和提交回执仍在各自目录。新任务统一使用[通用入口](../../general-rollout/README.md)。

### 镜像与资源

[cloud.py](cloud.py) 使用云环境读取 FC 和 ACR 存量。按[创建前快照](checks/round6/mirror-baseline.json)绑定 100 个作答镜像。同步由公用模块按来源摘要和配方执行，禁止额外 SWE 作答或镜像探针。流水保存在 `runtime/mirror`，逐题绑定路径为 `<轮次>/<数据集>/<题号摘要>/bound.json`。当轮使用 `cloud.py` 的 `reconcile` 读取快照，逐个核对原有与新增标签及引用关系。以下同步命令涉及云资源写入，仅用于定位历史操作。

```bash
PYTHONPATH="$PWD/$G" "$C" -B -m backends.mirror "$E/runtime" "$E/checks/round6/mirror-baseline.json" .data/processed/omni/round6/images.json 6
"$C" -B "$E/cloud.py" "$E/round6.json" reconcile
```

### 独立复判

[assess.py](assess.py) 的 `audit <批次目录名>` 可在运行期间复验已归档原件。`pilot` 和 `finish` 用于结束后的首批验收和整批对账。[公用复判器](../../general-rollout/core/replay.py)只复用冻结的原件、裁判调用和测试证据，复判记录绑定摘要。模型作答和判分原件留在各自的受限路径。缺少有效判定的样本保留原分母并进入审计。

[K3 计数](k3.py)在分析机从首轮上下文重建含工具和图片的整轨，并按来源散列校验。逐题记录只返回计数与运行身份。训练轨迹的六项判定由 [selection.py](selection.py) 生成。部分正常回合可以没有可见思考，整条轨迹至少一个助手回合须有非空思考。按回合核对响应中已有的可见思考文本摘要，按整轨核对归档和 K3 的回合数与空思考数。已返回的思考内容被遮蔽、截断或丢失时排除，不重采或补写。导出由框架执行并按原件复核，批次 `checks` 下的索引保存判定及对应的 Session、Task、Run。诊断数据不用于二次筛选。

### 批次汇总

所有批次验收后，使用 [report.py](report.py) 按题单顺序汇总判分、入选、同题对照、并发及平台用量。在工作区根目录沿用上述环境执行。已归档批次使用 `offline`，按冻结提交核对原件、重放已有判分、重新计量并核对导出。离线复核同时在更名目录验证首批凭证、分批验收和汇总。运行时需能只读访问分析机，复核不请求模型。

```bash
"$P" -B "$E/report.py" "$E/round6.json" offline
```

[第六轮报告](../../abra-tasks/task-13-omni/history/report-round6.md)链接两组逐题记录和入选索引，归档原件留在 AgenticFS。[首次记录](checks/round6/)保持冻结。[原筛选结果](checks/round6/offline/)保留逐回合非空的历史口径。现行得分与入选名单使用[允许部分回合无思考的复核索引](checks/round6/offline/partial-thinking/)，按正常、报错和截断回合分别统计。`score` 为空的题目保留未决。若有复核分歧，`recorded_score` 保留首次判分，`verification_issue` 指明原因。公用导出保留原判及已核验的独立裁决。

## 历史复现

[第五轮对账](checks/round6/offline/partial-thinking/round5/comparison.json)记录第五轮历史名单与现行规则重选的差集。[原重选结果](checks/round6/comparison.json)保留调整思考规则前的口径。[sources.json](sources.json) 将历轮清单映射到本地 Git 分支 `codex/task13-history` 的具体提交，原有实验脚本可在编排仓库提交 `da888eca1041b93f2ea3c19d03563d615ac83e8a` 查阅。核验历史清单用 `general-rollout/rollout summary`。旧脚本涉及旧路径和旧规则，不作为新批次的依赖。
