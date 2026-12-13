# Task-13 实验入口

本目录用于冻结两组独立题单、绑定材料、核对归档及选样。[第六轮配置](round6.json)和[实施记录](../../abra-tasks/task-13-omni/plan.md)给出服务、版本、题序和预算。建池与训练选样严格遵守[完整清单](../../abra-tasks/task-13-omni/brief.md#rollout-前后固定筛选规则)。DR Science 保留历史资产并暂停使用。

## 执行环境

在工作区根目录执行。分析机按 `eval-pre` 的 tenant 和 owner 访问 AgenticFS，私密服务配置留在 `.private/llm`。本地只处理冻结材料、轻量复判和脱敏索引。

```bash
umask 077
export PYTHONPATH="$PWD/.local/omni/main-extra"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
P="$HOME/.cache/abra-leaderboard-official/venv/bin/python"
C="$HOME/.cache/abra-coding-eval/venv/bin/python"
E=abra-experiments/task-13-omni
G=general-rollout
"$P" -B "$E/test_experiment.py"
"$P" -B "$E/data/active.py"
"$P" -B "$E/regression.py" after "$E/round6.json"
.local/omni/data/venv/bin/python -B "$E/sample.py" "$E/round6.json"
```

[选题](sample.py)只读取核验过的来源、既有题池及历史身份。再次生成同一清单时逐字节核对。两组的清单摘要分别在 [DeepSeek](data/round6-deepseek.json) 和 [Gemini](data/round6-gemini.json)，原始索引在 `.data/processed/omni/round6/<模型>/manifest.json`。[历史来源](data/history.json)按轮次列出各模型的冻结题单和派发索引。未派题不计入历史，同题跨模型只计一次。历史数据和重建入口见[数据说明](data/README.md)。

## 批次与运行

[experiment.py](experiment.py) 的 `prepare` 从冻结清单中按分项顺序绑定尚未分批的材料，调用 [general-rollout](../../general-rollout/README.md) 的 `check` 核对。每个批次的 `selection.json`、`config.json`、`schedule.json`、`manifest.json` 和提交回执保持不变。`run` 先核查账号、清空项、在途和配额，再进入框架控制器。以下为首批的实际调用形式，运行中的批次沿用原目录和账本。

```bash
"$P" -B "$E/experiment.py" prepare "$E/round6.json" deepseek pilot
"$P" -B "$E/experiment.py" run "$E/round6.json" deepseek pilot
"$P" -B "$E/assess.py" pilot round6-deepseek-pilot
```

模型参数取 `deepseek` 或 `gemini`。首批并发为 1，计入各自分母。首批验收凭证绑定模型提交和题单摘要。模型配置中的 `batches` 可按阶段指定目录名，验收及汇总按题单摘要和批次阶段定位凭证。同题且全部输入及参考摘要一致时，准备入口用硬链接共享材料，各次作答、判分和验证记录独立保存。`main` 默认处理其余不依赖逐题镜像的分项。逐题镜像批次在批次名后传入分项名。由 `capacity.json` 给各实验预分作答、裁判、验证、工具和沙盒额度。调整时先回收空出的额度，核对 `status.json`、`events.jsonl` 和 `inventory.jsonl` 后再增配，全部实验保留的作答槽位合计不超过 128。未确认提交按原 UUID 查状态，恢复入口见[框架说明](../../general-rollout/README.md)。

## 镜像与资源

[cloud.py](cloud.py) 使用云环境读取 FC 和 ACR 存量。按[创建前快照](checks/round6/mirror-baseline.json)绑定 100 个作答镜像。同步由公用模块按来源摘要和配方执行，禁止额外 SWE 作答或镜像探针。流水保存在 `runtime/mirror`，逐题绑定路径为 `<轮次>/<数据集>/<题号摘要>/bound.json`。确认本轮完成后，使用 `cloud.py` 的 `reconcile` 读取新快照，逐个核对原有与新增标签及引用关系。

```bash
PYTHONPATH="$PWD/$G" "$C" -B -m backends.mirror "$E/runtime" "$E/checks/round6/mirror-baseline.json" .data/processed/omni/round6/images.json 6
"$C" -B "$E/cloud.py" "$E/round6.json" reconcile
```

## 独立复判

[assess.py](assess.py) 的 `audit <批次目录名>` 可在运行期间复验已归档原件。`pilot` 和 `finish` 用于结束后的首批验收和整批对账。[公用复判器](../../general-rollout/core/replay.py)只复用冻结的原件、裁判调用和测试证据，复判记录绑定摘要。模型作答和判分原件留在各自的受限路径。缺少有效判定的样本保留原分母并进入审计。

[K3 计数](k3.py)在分析机从首轮上下文重建含工具和图片的整轨，并按来源散列校验。逐题记录只返回计数与运行身份。训练轨迹的六项判定由 [selection.py](selection.py) 生成。部分正常回合可以没有可见思考，整条轨迹至少一个助手回合须有非空思考。按回合核对响应中已有的可见思考文本摘要，按整轨核对归档和 K3 的回合数与空思考数。已返回的思考内容被遮蔽、截断或丢失时排除，不重采或补写。导出由框架执行并按原件复核，批次 `checks` 下的索引保存判定及对应的 Session、Task、Run。诊断数据不用于二次筛选。

## 批次汇总

所有批次验收后，使用 [report.py](report.py) 按题单顺序汇总判分、入选、同题对照、并发及平台用量。在工作区根目录沿用上述环境执行。去除 `final` 可在运行中查看进度。已归档批次使用 `offline`，按冻结提交核对原件、重放已有判分、重新计量并核对导出。离线复核同时在更名目录验证首批凭证、分批验收和汇总。运行时需能只读访问分析机，复核不请求模型。

```bash
"$P" -B "$E/report.py" "$E/round6.json" offline
```

[第六轮报告](../../abra-tasks/task-13-omni/report.md)链接两组逐题记录和入选索引，归档原件留在 AgenticFS。[首次记录](checks/round6/)保持冻结。[原筛选结果](checks/round6/offline/)保留逐回合非空的历史口径。现行得分与入选名单使用[允许部分回合无思考的复核索引](checks/round6/offline/partial-thinking/)，按正常、报错和截断回合分别统计。`score` 为空的题目保留未决。若有复核分歧，`recorded_score` 保留首次判分，`verification_issue` 指明原因。公用导出保留原判及已核验的独立裁决。

## 历史复现

[第五轮对账](checks/round6/offline/partial-thinking/round5/comparison.json)记录第五轮历史名单与现行规则重选的差集。[原重选结果](checks/round6/comparison.json)保留调整思考规则前的口径。[sources.json](sources.json) 将历轮清单映射到本地 Git 分支 `codex/task13-history` 的具体提交，原有实验脚本可在编排仓库提交 `da888eca1041b93f2ea3c19d03563d615ac83e8a` 查阅。核验历史清单用 `general-rollout/rollout summary`。旧脚本涉及旧路径和旧规则，不作为新批次的依赖。
