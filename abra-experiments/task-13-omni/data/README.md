# Task-13 数据与历史材料

第六、七轮共用 [12 个有效题池](active.json)和[有序索引摘要](indices.json)，合计 521,957 题。[题型清洗及防污染规则](../../../abra-tasks/task-13-omni/datasets.md#filters)在建池时执行。第六轮口径见[历史协议](../../../abra-tasks/task-13-omni/history/datasets-round6.md#filters)。冻结清单后不再分类、复筛或换题。

## 数据位置

| 位置 | 内容 |
|---|---|
| `.data/raw/omni` 和 `.data/raw/general-rollout` | 发布方原件，分别由[来源清单](sources.json)、[补充来源](alignment-sources.json)和各基准来源摘要锁定 |
| `.data/processed/omni` | 历史清单、分类凭据、转换结果、受限资产索引和镜像存量 |
| `.data/processed/records` | 各池按原始字节去重的材料，同一数据集的不同版本共享记录 |
| `.data/pools` | 只存有序索引，按偏移、字节数、记录摘要和题号摘要定位 |
| `.data/processed/general-rollout/experiments` | 批次受限输入、参考、原件回源凭据、裁判调用和验证证据 |

以上目录和文件分别使用 `0700`、`0600` 并由 Git 忽略。对账按数据集、样本身份和文件摘要完成。受限题面与参考答案仅由程序处理。

## 核对和重建

[active.py](active.py) 校验[防污染母表](blacklist.json)、清洗凭据、索引、材料和整体题序。用[实验入口](../README.md#执行环境)中的主解释器运行。历史建池版本在 Git 提交 `da888eca1041b93f2ea3c19d03563d615ac83e8a`，本轮没有新的分类请求。DR Science 的离线资产和[处理代码](../dr_search.py)保留。

[题池迁移凭证](../checks/round6/pools-verified.json)绑定各版记录数和全量回读摘要。[历史材料凭证](../checks/round6/materials-verified.json)覆盖每个批次样本及文件集合。需要恢复历史批次时，在工作区根目录用主解释器执行 `"$P" -B "$E/data/restore.py" <历史批次目录名>`，变量沿用实验入口。脚本在隔离目录重建，按冻结清单验证后才写回。不能完整重建的原始版本仍在原批次材料目录内，相同内容共享存储。

## 建池代码

[下载校验](freeze.py)、[母表核对](blacklist.py)、[去重](dedup.py)、[题型规则](filters.py)、[候选整理](pools.py)、[清洗](clean.py)和[分项适配](alignment.py)用于核查历史协议。[离线用例](test_data.py)使用 `.local/omni/data/venv/bin/python`。历史分类服务脚本与原批次配置在上述 Git 提交中维护，当前抽样只读索引。
