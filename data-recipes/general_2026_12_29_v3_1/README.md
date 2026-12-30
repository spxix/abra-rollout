# 通用蒸馏 V3.1 采样配方

`general_2026_12_29_v3_1` 由 Carbon V1.1、V2 的已验收原轨不放回混排得到。本地合版位于 `/SPXvePFS/users/wndai/general-rollout-traj/mixtures/general_2026_12_29_v3_1/`。本地验收和 OSS 归档核验均通过。目录内按文件名排序读取全部 JSONL，图片路径相对目录解析。勿重复拼入父版或 V3。

OSS 地址为 `oss://oss-spx-biodata-cnsh/training/occ/general_2026_12_29_v3_1/c785ceca85e5/`，资产 ID 为 `occ_c785ceca85e5ba63`。见[归档核验回执](../../abra-experiments/task-38-general-data-v3-1-resampling/checks/occ/archive.json)。

[配方](recipe.yaml) · [统计](statistics.json) · [筛选和比较报告](../../abra-tasks/task-38-general-data-v3-1-resampling/report.md) · [验收摘要](../../abra-experiments/task-38-general-data-v3-1-resampling/checks/occ/verified.json)

本版使用修订后的筛选结果，覆盖未发布的初稿。修订前后差异见[时序复核记录](../../abra-experiments/task-38-general-data-v3-1-resampling/checks/occ/review.json)。

## 来源与选择

从 [V3](../general_2026_12_23_v3/README.md) 复现顺序和来源，合并 V1.1 的 SWE-rebench、TMax 差集。保留 V1.1 两个 DR 来源，移除 FinQA、TAT-QA、HotpotQA、ORBIT，继续排除旧版四个短答视觉源。按完整原轨复查重复、错误与恢复证据，同输入单轮 DeepCoder 只取一条。数学、科学、对话和办公全部保留。

- [扫描器](../../abra-experiments/task-38-general-data-v3-1-resampling/scan.py)核对父版、原判、告警、逐轮工具状态和 1214 计量。检测连续相同调用与响应、重复失败、相邻重复推理段等信号。末次 Python 异常单查先前结果、异常前输出、后续推导和错误结果引用信号。
- [排序器](../../abra-experiments/task-38-general-data-v3-1-resampling/ranking.py)按域合并存量与差集。SWE 对同命令修复、失败改测和稀缺 FeatureBench 示范给予优先权。优先组要求实现修改后有独立测试通过，排除同轮代码改写和同轮异常。若有测试报错，通过轮须晚于最后一次测试异常。普通末改后通过组保留域内综合效率百分位均值至少 0.38 的记录。终端保留有独立测试、断言、结果回读者及有结构化成功退出和交付信号的直接执行组。失败、成功重试、后续检查必须分属依次递增的三轮，才计入重试并检查。其余合格轨迹退出本版，父版不变。
- 效率按域计算并列中秩，五项等权。有效操作轮比例越高越好，重复读取或失败占比、重复思考字符占比、检查后剩余轮数、首改前思考占比越低越好。同档同分再按监督量升序和原轨 ID 排序。未对长度设上限。只有普通 SWE 通过组在档内截取，其余按行为档取舍。
- `frozen` 模式将两个父版的回执 SHA-256、受限清单 SHA-256 和实际监督总数绑定在配方内。清单按原轨 ID 升序，每行绑定原轨 ID、版本、资产 ID 和原轨字节摘要。最终顺序按 `SHA256("20261223/order/" + 原轨 ID)` 升序，完整保留原分段。配方总量是已选成员监督量之和。旧前缀采样模式不变。

## 在原工作区离线复现

使用仓库根目录的 Bash、Task-29 依赖环境和锁定的上游子模块。需保留 Task-29 受限目录及其父版资产、Task-24 复核表、Task-33 已验收的同题计量索引。后者仅取同题标记。先对照[输入与代码指纹](../../abra-experiments/task-38-general-data-v3-1-resampling/bindings.json)。数据与缓存均不入库。

```bash
set -euo pipefail
source abra-experiments/task-29-general-rollout/env.sh
T=task-38-general-data-v3-1-resampling
E=abra-experiments/$T
W=.data/processed/$T/2026-12-29-v3.1
P=.data/processed/task-29-general-rollout/occ
R=data-recipes/general_2026_12_29_v3_1
M=../general-rollout-traj/mixtures/general_2026_12_29_v3_1
git check-ignore -q "$W/selection.jsonl"
"${py[@]}" "$E/test_ranking.py"
"${py[@]}" -m unittest discover -s general-rollout/tests -p test_occ.py
"${py[@]}" general-rollout/occ verify "$P" --recipe data-recipes/general_2026_12_23_v3/recipe.yaml --workers 2 --offline
"${py[@]}" "$E/scan.py"
"${py[@]}" "$E/ranking.py" profile
"${py[@]}" "$E/ranking.py" freeze
"${py[@]}" general-rollout/occ mix "$W" --recipe "$R/recipe.yaml" --offline
"${py[@]}" general-rollout/occ extract-recipe "$M" --output "$W/extracted"
cmp "$R/recipe.yaml" "$W/extracted/recipe.yaml"
cmp "$R/statistics.json" "$W/extracted/statistics.json"
"${py[@]}" -c 'from pathlib import Path; import sys; from training.occ.mix import run; w=Path(sys.argv[1]).resolve(); run(w,w/"extracted/recipe.yaml",verify_only=True)' "$W"
"${py[@]}" "$E/verify.py"
"${py[@]}" "$E/render.py"
```

`scan` 重算受限行为摘要 `signals.jsonl`。`profile` 只输出各档统计。`freeze` 核对逐轨去向 `decisions.jsonl`、清单 `selection.jsonl` 与配方。已有合版时 `mix` 按原件与统计进行核对，目录不重写。基础资产和合版工作目录分离，父版使用 `occ verify`，合版使用同一校验流程的 `mix.run(verify_only=True)`，另由[独立程序](../../abra-experiments/task-38-general-data-v3-1-resampling/verify.py)比对父版字节、完整顺序、图像、工具和监督覆盖。`render` 从同一验收结果刷新页面与报告表格。

逐轨证据仅在 `.data/processed/task-38-general-data-v3-1-resampling/2026-12-29-v3.1/` 中，目录 0700、文件 0600。`mixtures/2026-12-29-v3.1/` 下的 `sample.jsonl` 是最终交付顺序，`validation.json` 是上游回读记录。任一摘要不符先核对环境和输入，勿删除或替换既有数据。
