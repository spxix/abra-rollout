# 旧版通用评测框架（已停止开发）

**新实验和功能开发请使用 [general-rollout](../general-rollout/README.md)。** 本目录保留原路径，供历史实验恢复、复算和复现。以下说明适用于旧版框架，复现时以对应批次的冻结版本为准。

每个实验默认可同时运行 128 个作答沙盒和 16 个独立判分沙盒，另有 16 个本地归档判分线程。两个实验可独立派发、恢复及核销。见[双实验实测](../abra-experiments/task-8-general-eval-framework/validation/parallel/README.md)和[回归报告](../abra-tasks/task-8-general-eval-framework/report.md)。

[独立源码包](../abra-experiments/task-8-general-eval-framework/versions/parallel.tar.gz)和[摘要](../abra-experiments/task-8-general-eval-framework/versions/parallel.sha256)对应 Task-8 的 FC 基线，包含完整七项 2,309 题及双实验并行逻辑。历史批次保留原冻结版本。

## 准备复现实验

在工作区根目录操作，或将独立包解压到空目录并备齐同样的环境。使用 Abra CLI 0.1.14 和 [eval-pre 登录身份](../docs/abra-login.md)。工作区根下的受限目录 `.private/` 及子目录权限为 0700，文件为 0600，内置忽略全部文件的 .gitignore。按授权提供 llm 下的服务文件、分析机连接文件和所选基准需要的数据访问及上海 FC、ACR 凭据。保留主机公钥校验。需要联网获取发布方数据时使用已授权网络。

```bash
umask 077
: "${EXPERIMENT:?请设置新的实验名}"
D="$PWD/abra-experiments/$EXPERIMENT"
mkdir -p "$D"
cp -n general-eval/setup/{config,schedule}.json general-eval/models.json "$D/"
PY="$HOME/.cache/abra-leaderboard-official/venv/bin/python"
CLOUD="$HOME/.cache/abra-coding-eval/venv/bin/python"
uv venv --allow-existing --python 3.12 "$(dirname "$(dirname "$PY")")"
uv pip install --python "$PY" -r general-eval/setup/math.txt
uv venv --allow-existing --python 3.12 "$(dirname "$(dirname "$CLOUD")")"
uv pip install --python "$CLOUD" -r general-eval/setup/cloud.txt
```

已有环境可略过安装。AutomationBench 另需 Python 3.13，材料准备程序按锁定依赖构建独立判分环境。先核对三份配置再运行。新实验以自身公开目录名关联受限材料，不能复制其他实验的回执、分数或资源账本。

| 文件 | 使用者需要确认的内容 |
|---|---|
| [config.json](setup/config.json) | 作答连接 service、模型 model、计费池 quota、作答 slots、独立判分 verification_slots、可选实验沙盒总预算 sandbox_slots、本地线程 grading_workers、环境身份、默认模板修订、外层 commit 和镜像摘要。各并发值均按单个实验配置 |
| [schedule.json](setup/schedule.json) | order 只列所选基准。可选 ids 指定唯一题号及项内顺序，分母限定为所选题。validated 按已验基准名记录同链路证据位置，允许直接放量。max_tokens_by_benchmark 按基准限制单次作答输出。judge 独立指定服务、模型与计费池 |
| [models.json](models.json) | 原生 providers 与 models。模型 ID 唯一匹配。连接地址和密钥从授权文件加载。不要在公开文件放密钥。需要独立模型表时用 judge.spec 指定实验目录内的文件 |

```bash
"$PY" -B general-eval/setup/sources.py "$D"
"$PY" -B general-eval/evaluate check "$D"
"$PY" -B general-eval/evaluate run "$D"
```

准备程序下载或核验独立缓存。check 核对身份和选择并冻结摘要，不派发。run 会产生真实调用和云资源费用。FC 模板后台准备，各项就绪后按优先级共享作答槽。新增链路先贯通一题，正常失分也可放量。取消了固定创建窗口。prepare 仅用于独立预建，once 执行一轮，collect 只对账收集一轮。

## 沙盒后端与分阶段运行

新实验的 DeepSWE、OfficeQA 和 AutomationBench 默认使用 DinD。采用样例中配套的外层提交与镜像，见 [Task-10 验收](../abra-tasks/task-10-dind/report.md)。闭卷四项沿用 local。旧批次按原源码快照复算。

在实验 `config.json` 中加入可选的 `backends` 映射。只填写本批选中的沙盒基准。例如下列配置让 DeepSWE 使用 DinD，OfficeQA 使用 FC。

```json
{
  "backends": {
    "deepswe": "dind",
    "office": "fc"
  }
}
```

首次 `check` 将解析结果写入 `backends.json` 和版本摘要，恢复时沿用该文件。同一批次禁止改后端。DinD 直接使用内网原版摘要，外层申请 4 vCPU 和 12 GiB，内层禁网并限制为 2 vCPU 和 8 GiB。无需 FC 密钥或派生模板。DeepSWE 用首次归档补丁在干净沙盒独立判分，DinD 判分 Run 不调用模型。工具在容器内执行失败时保留工具反馈，AutomationBench 按官方规则返回异常文本并保存状态。传输失败单独审计。纯 DinD 的 `retire` 只核对归档和运行账本。混合批次仍对全部 FC 候选执行整批删除前核验。

AutomationBench 的 `api_fetch` 对模型仍声明 JSON 字符串参数。官方实现也接受对象，因此适配层在 Pi 校验前将非空 `params`、`body` 对象编码为 JSON 字符串，空对象仍按官方缺省值处理。该修复同时适用于 FC 和 DinD，仅涉及 AutomationBench。历史 FC 341/600、DinD 原正式 335/600 和[按首次未超时更新](../abra-tasks/task-10-dind/report.md)的 DinD 338/600 均来自修复前，见[命中范围](../abra-tasks/task-10-dind/report.md#automationbench-参数误拒与剩余分差)。

使用 `run "$D" --pilot deepswe` 可在完整分母内只派该项首题，并等待判分和结算。依次对其余项使用同一入口。使用 `run "$D" --slot-limit 8` 可临时降低作答上限，恢复原上限时省略该选项。切换控制器前在实验目录创建 `pause-controller`，等当前轮退出后移除标记。继续运行使用原目录。

提交未确认时，先按回执 UUID 查询。只有平台明确返回未受理且保留列表无记录，才能用 `resume-unconfirmed "$D" --run-id UUID` 按原摘要重投。已有回答仅判分失败时保留原件。经核实的 DinD 基础设施故障使用 `release-infra "$D" --evidence 文件` 登记，证据放在实验目录，记录 run、id、failure、infra_confirmed 和可回查依据。作答补跑还须核实 no_valid_answer。判分 Run 已归档但因环境故障未形成有效评分时，提供 verification_sha256 绑定该次判分归档。先检查独立判分的 incident.json 和原件，退出 124 或退出 0 且已有官方奖励时禁止用这个入口重判。每题每阶段最多补跑两次。保留原回执和 attempts 记录。模型失分禁止重采。

DeepSWE 初始工作区按原版镜像和后端校验。FC 的 Arktype、Pebble、Valibot 镜像中有符号链接省略了前导 `./`，DinD 保留 Git 记录的拼写。两端分别锁定差异摘要，见 [Task-10 实测](../abra-tasks/task-10-dind/plan.md#执行进展与版本记录)。遇到新差异时保留原件，核对镜像、提交和文件变化后再决定判分。

## 两个实验独立运行

使用同一个工作区，在同一父目录下放两个不同名称的实验。各实验目录的末级名称也用于定位受限材料，须在工作区内唯一。建议为本次并行实验使用独立父目录。不要复制回执或资源账本。两边都用支持并行的新版本。

每个实验独立设置以下参数，按实际可用额度调整。首次提交前设置常规预算。运行中临时降低作答上限用 `--slot-limit`。需要持久调整作答并发时，先在轮次边界停稳控制器，核对在途 UUID 和版本。在原 `schedule.json` 中用正整数 `generation_slots` 覆盖作答上限，将已有回执的版本摘要保留在 `prior` 中，保持 `config.json`、模型、题目和协议不变。重新 check 并在原目录续跑。已有回执继续占位，显式沙盒总预算仍有效。

| 配置或任务 | 单实验默认 | 两实验合计 |
|---|---:|---:|
| `slots` 作答 | 128 | 256 |
| `verification_slots` 独立 DinD 判分 | 16 | 32 |
| `grading_workers` 归档及判分共用 | 16 | 32 |
| Run 状态查询线程 | 10 | 20 |
| FC 模板准备线程 | 5 | 10 |

`verification_slots` 和 `grading_workers` 分别默认 16。各并发值取正整数。作答额度耗尽仅暂停该额度的新调用。独立 DinD 判分仍可派发。HLE 和 AA 的模型裁判另计额度，FC 独立测试使用归档判分线程和 FC 实例。模板准备独立进行。

若平台容量有限，先给各实验分配可用份额，分别设置 `sandbox_slots`。省略或为 null 时按两类上限之和计算。该值只约束本实验的外层沙盒。总预算紧张且没有判分在途时，先给待判补丁一个空位，然后优先补足生成，再派其余判分。已提交任务继续运行。纯 DinD 同时满载 144 个沙盒需预留 576 vCPU、1728 GiB。按实际资源和其他实验负载调整。[历史同账号观测](../abra-experiments/task-10-dind/concurrency/history.json)使用不同规格，平台管理端上限未公开给当前账号。

两类 Run 共用 UUID 回执、文件锁和核销流程。排队、回执未确认及仍占用的实例继续预留。`status.json` 和事件快照中的 `generation_*`、`verification_*` 分列容量、预留和剩余，`reserved` 为合计。两类剩余都受同一个 `sandbox_free` 限制，直接相加可能重复计算。`eligible` 和 `verification_eligible` 是本轮通过门禁的派发数量。快照在提交前采集，轮内新增见 reserve 事件。平台 queued 可持续到结束，结合 activity 和归档时间核对实际执行。

例如在两个终端分别将 `EXPERIMENT` 设为 `pair/kimi-eas` 和 `pair/kimi-infron`，按上节各自准备文件。在各自的 config.json 里按下表选择 service 和 model，按真实计费池填写 quota。两个 schedule.json 中保留相同的 DeepSeek 裁判及其 quota。两个终端分别对自己的目录执行 check 和 run 即可。无需共同启动或按固定顺序退出。

- 平台和 FC 的容量由同一账号共享。控制器不会替两个实验合并限速。相同额度使用同一工作区和相同 quota，明确耗尽时共享暂停标记。不同作答额度相互独立。
- 有可派样本时，按同级目录的唯一 UUID 回执、实验名、账号、租户和提交版本核对其他在途 Run。已识别的实验不占本实验槽位。无法识别时保留在途收集和判分，暂停新增派发。status.json 中 peer_runs 和 unknown_runs 为本轮检查结果，空值表示未检查。
- 每个使用 FC 的实验单独创建模板和临时标签，按自身题分、终态、产物摘要和实例回读核销。已确认无引用的同级实验可以继续运行。未知 Run、资源重名、仍有引用或摘要冲突会阻止整批删除。核销依据见 retirement-runs.json 和 retirement-preflight.json，完成回读见 retirement.json。
- 两边都核销前保留各自原目录。后启动的一方可能在创建前记录到另一方的临时标签。若标签已经消失，须用对应仓库、归属、摘要和已落盘的删除记录解释。核销中断后从原目录重试 retire，不重新作答。

## 切换模型与裁判

只改作答连接、模型和实际计费池，保留独立 DeepSeek 裁判。服务名对应受限目录 llm 中同名 .env。共享计费池使用相同 quota。下面三种配置均以 Pi 的 max 档运行，上下文 1,048,576，模型表中的默认输出上限为 262,144。

**新实验用[默认日程](setup/schedule.json)时，ArXivMath、Apex、HLE-Diamond 每次作答请求最多输出 131,072 token。** AA、DeepSWE、OfficeQA 和 AutomationBench 仍用模型表的 262,144。裁判预算独立。日程中的 `max_tokens_by_benchmark` 是可选映射，值必须是正整数且不超过模型上限。未指定的基准沿用模型表。历史日程未配置此字段时维持原值。

控制器按每个 Run 所属基准生成独立模型配置，核对安装值，归档时校验实际出站摘要。DeepSeek 使用 `max_completion_tokens`，两路 Kimi 使用 `max_tokens`。检查 `runs/<Run ID>/profile.json` 的 `max_tokens` 和归档校验结果。不同上限映射不能用 `prior` 混入同一实验。

| 作答连接 | 模型 ID | 已核验范围 |
|---|---|---|
| ds41_metagross_tmp_router | deepseek-v4.1-flash-1017 | Suwen 七项回归，reasoning_effort 为 max，使用 max_completion_tokens |
| kimi-k31-pro-infron | moonshotai/kimi-k3.1-pro | 同提交历史图像工具轨迹回放，reasoning.effort 为 xhigh，使用 max_tokens，服务返回 moonshotai 和 standard |
| kimi-k31-pro-eas | kimi-k3.1-pro | 直接发送 reasoning_effort=max，使用 max_tokens。已核对端点和返回模型，流中没有独立上游标识 |

**两种 Kimi 配置都以官方最高档 max 为目标。** [Moonshot 发布说明](https://huggingface.co/moonshotai/Kimi-K3.1-Pro)默认用 max 报告成绩。Pi 统一选择 max，[模型表](models.json)中的 thinkingLevelMap 决定各接口实际收到的值。

- Infron 使用统一接口。[Infron 文档](https://infron.ai/docs/features/reasoning-and-thinking)把 xhigh 定义为最高档，因此发送 `reasoning.effort=xhigh`。[Kimi Code 文档](https://www.kimi.com/code/docs/en/kimi-code/models.html)也将第三方 xhigh 对应到 Kimi max。该对照说明选档依据，Infron 转发给 Moonshot 的最终值尚不可见。
- EAS 实测直接接受 `reasoning_effort=max`，因此保留官方档名，无需经 xhigh 转换。

报告中可统一标注「目标档 max」，同时保留各自请求字段。两条链路均验证工具后的非空思考回传。实际内部预算是否相同仍未知。评测结果和限制见[Task-9](../abra-tasks/task-9-kimi-k31-pro/report.md)。新实验从当前模型表复制配置。已冻结实验保留原表及对应请求证据。

HLE 和 AA 均沿用 Suwen DeepSeek 裁判。HLE 每次固定 4,096，截断无判定或解析失败时沿用原回答和同一预算，含首次最多三次。用尽后单列 judge_failed，在完整分母下贡献 0。缺作答、身份冲突和未确认请求仍需审计。AA 按四类判定计算净指数。

## 观测、恢复与核销

- 另一终端用 `"$PY" -B general-eval/evaluate status "$D"` 查看最近调度快照。status.json 是调度时点，summary.json 是汇总时点。运行结束可用 report 从原件复算。完整分母缺题时查看已知贡献和可能区间。费用缺少授权计价依据时留空。
- events.jsonl 按时间记录派发和故障。runs 保存 UUID、输入摘要和状态。scores 按题位唯一计分。activity.json 的 pending_response 表示轨迹已请求且尚未见响应结束。平台 queued 可能与之重叠。预留率、请求等待和实际计算占用须分开解释。
- 需要有序停止时在实验目录创建 pause-controller，等锁释放后移走标记。在途平台任务继续运行。恢复执行同一 run。受理不明时查原 UUID，保留槽位。不得换号盲投。更换本地实现须先停稳并核对冻结快照，prior 仅登记核实过的同实验版本。
- 审计先看原 Run、Session、Task、阶段与受限原件摘要。已归档回答、终态和补丁只重放原件。模型失分不重采。自动同件处理次数耗尽、身份冲突或外层补跑资格不明时需查证，不能清账重置次数。明确额度耗尽会持久暂停同计费池。补额后停稳控制器，使用 recover-quota 实测恢复再续跑。
- FC 预算终止先核验导出和实例身份。仅对归属明确、已静止且仍在租期内的实例续取。归属冲突停止相关删除。整批无引用且结算后自动核销，独立恢复用 retire。先核验全部候选，再删除并回读。retirement.json 仅覆盖本账本当批资源。核销后的实验仅供复算。

平台可能在任务已经执行时仍返回 queued。status.json 分开记录平台排队、运行、预留和判分占槽，activity.json 的 guest_states 与 pending_response 提供最近一次会话观测。两类观测可能重叠，不能相加。没有回执的会话记为未知。

## 扩展和验证

同类数据沿用发布方锁定材料、可见输入和独立参考摘要。闭卷接入见 [math_cases.py](math_cases.py) 与 [knowledge.py](benchmarks/knowledge.py)。工具环境见 [cases.py](cloud/cases.py)。协议变化同时核对 [archive.py](archive.py) 的工具、原图、思考和产物约束，以及 [scoring.py](scoring.py) 或独立测试实例的判分。新基准在入口登记选择、材料、判分及分母，复用同一调度和账本。只换兼容服务时先用图像和工具小样核对实际请求、路由、响应及下一轮回传。

```bash
"$PY" -B -m unittest discover -s general-eval
PYTHONPATH=general-eval "$CLOUD" -B -m unittest cloud.test_resources
```

新增评分协议先用已知正负例和边界例定标。恢复测试须区分模拟、历史回放与真实平台行为。旧任务复现仍使用各自冻结版本。
