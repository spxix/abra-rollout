# 正式训练数据交付手册

**正式交付使用 OCC JSONL。** 适用于 `eval-pre` 的 general-rollout 训练任务。先把每个来源的全部合格原轨交付为独立基础资产，再按配方生成可单独读取的通用合版数据。完成本地全量验收、登记和报告后即可交付。OSS 归档和飞书发卡分别授权。

| 当前已有结果 | 继续操作 |
| --- | --- |
| 归档回答和判分，尚无入选索引 | [确认交付输入](#确认交付输入)，完成基础资格和整轨筛选 |
| 已验收的训练索引 | [生成基础资产](#生成基础资产)，按完整原轨审计，按分段写 OCC |
| 已验收的基础资产，只调整配比 | [配方与通用合版数据](#配方与通用合版数据)，复用基础资产与计量证据 |
| 只需调整报告或页面 | [更新报告和 HTML](trajectory-report.md)，无需重做采集、审阅或导出 |
| 归档请求超时或回执待登记 | [独立归档与发卡](#独立归档与发卡)，先查原数据 ID 和内容摘要 |
| 需要回查旧版 Parquet | [历史 Parquet 读取与修订](#历史-parquet-读取与修订) |

## 目录与正式标识

交付根目录默认在代码仓库同级的 `general-rollout-traj/`。每份资产对应一个可独立读取的目录，直接按完整数据 ID 定位。

| 相对路径 | 内容 |
| --- | --- |
| `datasets/<data_id>/` | 同版本、同数据集、同模型配置和同筛选口径的全部合格轨迹。调度批次合并为一份基础资产 |
| `mixtures/<data_id>/` | 实际合版 OCC 数据、图片及含配方和采样统计的 README |
| `legacy/<版本>/` | 历史 Parquet、原件索引及适用时的分段索引 |
| `reports/` | 历史报告和仅供本地管理的 `assets.json` |

新来源先在[来源映射](../general-rollout/training/occ/sources.json)登记发布方全名、冻结版本、实际使用的子集与语言。用[命名函数](../general-rollout/training/occ/naming.py)把正式名称和 `YYYY-MM-DD-vN` 或带小版本号的版本分别按 `re.sub(r'[^a-zA-Z0-9]+', '_', name).strip('_').lower()` 规范化，用下划线连接。示例为 `swe_gym_verified_2026_12_23_v2` 和 `general_2026_12_23_v3`。不加 `abra_` 前缀。先检查重名和配方引用，不按内部简称、采集批号或目录修改时间选取来源。

资产目录只保留 `README.md`、`<data_id>.jsonl` 或按序编号的 `part-*.jsonl`、基准来源的 `benchmark_query_ids.txt` 和需要的 `images/`。README 应说明来源、使用范围、模型、筛选、数据量、原件位置和读取方法。避免另建 `occ/`、版本外层目录或 `cards/`。训练侧按文件名排序，逐个读取目标目录内的全部 JSONL，按相对路径读取图片。不要把合版及其基础来源重复加入同一训练输入。

## 训练计量与基础资格

**当前训练筛选与正式交付统一采用 DeepSeek V4.1 Flash 1214（`deepseek-v4.1-flash-1214`）。** 以 [OCC 计量配置](../general-rollout/training/occ/measure.py)锁定分词器、模板和图像展开方式，保留思考。教师推理请求的输出预算和服务端用量另行记录。

[基础资格](../general-rollout/core/decisions.py)要求正常完成、协议满分、原件与复判一致、完整原轨不超过 400,000 tokens、至少一轮非空思考且已返回的思考完整、工具调用与返回配对。长度按分段前的原轨计一次。交付后按[分段计量](#监督范围与全量回读)汇总，重放历史可能增加总长度。

**核对筛选依据。** 新训练实验在顶层指定 `training_tokenizer` 为 `deepseek-v4.1-flash-1214`，[原轨计量](../general-rollout/training/flash.py)与 [OCC 计量](../general-rollout/training/occ/measure.py)复用同一编码器。先核对首次判定长度时实际使用的分词版本，发现版本不符时须从原轨重新计量并复核候选去留。只复算入选索引会漏掉提前排除的原轨。已冻结的历史实验按原版规则复现，跨版本比较时另按统一口径重算。

## 确认交付输入

在仓库根目录使用 Bash 和可导入项目依赖的 Python 3.12，准备 PyYAML、Pillow、锁定的 tokenizers 与[计量资产](../general-rollout/training/occ/measure.py)，可用 `OCC_MODEL_PATH` 指向同一哈希的参考目录。按[原件定位说明](view-rollout-trajectory.md)核对环境、租户、owner 与分析机读取权限。`$WORK` 是本次交付专用的受限绝对路径，放在 Git 忽略的 `.data/processed/` 下，目录 `0700`、文件 `0600`。它与交付根目录分开，保留原件引用、缓存、逐轨索引和验收证据。

1. 用 `git submodule update --init third_party/train-data-skills` 检出[锁定版本](../general-rollout/training/occ/__init__.py)。核对 `.agents/skills/` 下的 `traj-filter`、`convert-to-occ` 和 `release-data` 相对链接。升级时同步更新子模块和版本锁，运行[回归测试](../general-rollout/tests/test_occ.py)，保持上游脚本原样。
2. 新训练实验按批运行 `python general-rollout/rollout certify "$BATCH"`，再按实验运行 `python general-rollout/rollout deliver "$CAMPAIGN"`。前者确认[基础资格](#训练计量与基础资格)，后者执行[整轨筛选](../general-rollout/training/post_rollout.py)和索引回读。已完成时直接核对 `training.json`、`post-rollout/<策略>/report.json`、判定及 `.data/processed/general-rollout/experiments/<实验目录名>/exports/` 内索引的摘要。
3. 准备[导入配置](../general-rollout/training/occ/capture.py) `$CONFIG`。同一版本先核对教师配置、Judge 及筛选策略的实际差异。只有已有回溯证据证明对入选结果无影响的历史策略修订，才可按同一口径合并。

| YAML 字段 | 取值 |
| --- | --- |
| `campaigns` | 含 `experiment.json`、`runtime.json` 和 `training.json` 的实验目录列表。相对路径从仓库根目录解析 |
| `version`、`model` | 基础版本和教师 provider。每个实验只含一个教师，省略 `model` 时从首个实验读取，后续逐一核对 |
| `items` | 按实验内数据集键填写 `name` 和 `category`。逐项对照正式来源映射 |
| `raw`、`root` | 可披露的原件位置说明和可选的交付根目录绝对路径。不得填写凭据、签名链接或原始请求 |

## 生成基础资产

[正式入口](../general-rollout/occ)按 `capture → ingest → review → measure → release` 执行。只有审阅阶段会为缺少有效证据的告警调用质量裁判。全程复用教师原件。以下示例用 128 路 Judge，实际受已授权容量约束。

```bash
set -euo pipefail
umask 077
python general-rollout/occ deliver "$WORK" --config "$CONFIG" --judge-workers 128
python general-rollout/occ verify "$WORK" --offline
```

- **原轨与风险信号。** 核对冻结索引、投机审阅记录、原件与回放摘要。[导入器](../general-rollout/training/occ/ingest.py)按段界去掉 Compact 重放的历史，按完整原轨调用上游 `load_traj_example.py` 和 `spot_check_example.py`。核对输入与受检原轨集合。记录实际运行的检查，默认未开启可选 CJK 漂移。只在 Skill 文档描述的语义检查须另有证据。
- **审阅上限。** 原有投机行为最多 3 次有效交叉审阅。新增质量审阅复用已有充分证据，其余按原轨合并所有风险，首轮综合判断。优先提供命中前后过程、工具失败后的恢复和最终结果，使用脱敏片段。常规工具报错本身不能定为淘汰。首轮放行即结束，疑似淘汰或无法有效判断才进入一次独立复核，第二轮不接收首轮结论。
- **分歧与恢复。** 按[裁决规则](../general-rollout/training/occ/verdict.py)核对原因和命中证据。淘汰结论要指向同一实质问题，多信号归因还要核对共同命中的轮次。首轮未能判定时采用第二轮有效结论，仍有争议的单列未决。单条最多 3+2 次有效审阅，答案判分、服务异常重试和缓存命中单独记账。额度耗尽暂停相关新增请求并通知负责人，恢复后用原目录续接。`review "$WORK" --offline` 只复用已有证据。
- **格式异常。** 上游 `validate_occ.py` 校验每段。若停在 `release.pending.json`，对照原件和段界逐类归因。转换错误统一修正并重建受影响的中间结果。只有核实为原始字段不合规或真实 Compact 段以工具反馈结束等问题时，才保留证据并整轨排除。禁止补写助手回答、删改正文或放宽校验器。

确认待核清单全部属于原始数据问题后，将同内容的清单确认为 `$WORK/release.json`，保留原清单。依次执行 `python general-rollout/occ measure "$WORK"`、`python general-rollout/occ release "$WORK"` 和上述 `verify`。其他中断从相应子命令续接，沿用相同输入、工作目录和账本。

## 监督范围与全量回读

**以最终 OCC 文件和绑定的计量记录为准。** `measure` 沿用[训练计量配置](#训练计量与基础资格)。整轨 tokens 为同一原轨所有分段完整编码长度之和，含输入和重放历史。有效监督 tokens 只计算未屏蔽的助手目标。`verify` 核对计量版本、输入与输出摘要并全量读取交付文件，复用已绑定的逐段计量。

| 检查 | 通过条件 |
| --- | --- |
| 上游格式与目录 | 直接调用 `validate_occ.py` 检查全部 JSONL，`check_release_dir.py` 检查每份基础和合版目录。基准清单与实际题目一致 |
| 内容与工具 | 按 LF 逐行读取。核对 `id`、`trajectory_id`、`question_id`、独立 `reasoning_content`、图片引用及摘要。`function.arguments` 为 JSON 字符串，调用和返回逐一配对 |
| 去重与监督 | 按原轨和分段核对身份与内容摘要。连续保留同轨全部分段，重放历史用 mask 屏蔽，每个原始助手轮恰好计损一次。按题分组防止训练集和验证集交叉 |
| 数量与来源 | 核对受检、确认排除、未决和实际入选集合。各来源原轨数、段数、整轨 tokens、有效监督 tokens 回加到本版总量。无过采样时验证无重复，合版逐轨回指基础版本 |

基础资产证据在 `$WORK/catalog/<版本>/`，包括 `tracks.jsonl`、`summary.json`、`validation.json`、`excluded.json` 及适用时的 `unresolved.json`。`catalog/versions.json` 汇总各版。任何摘要、配对、监督或来源不一致均先定位差异，不能靠删行补齐。

## 配方与通用合版数据

在 `data-recipes/<合版数据 ID>/` 维护 `recipe.yaml`、`statistics.json` 和 `README.md`。按[实测配方](../data-recipes/general_2026_12_23_v3/README.md)指定 `name`、`version`、`data_id`、`total`、`unit` 和 `seed`。单位可选 `tracks`、`full_tokens` 或 `supervision_tokens`。各来源填写正式 `data_id` 和 `version`。跨工作目录时用 `catalogs` 将来源版本映射到对应的 `catalog/` 目录。

先处理全取 `all`、排除 `exclude`、指定条数 `count` 和指定预算 `target`，再按 `weight` 分配余额。供给不足时 `shortage` 支持报错 `error`、截到可用量 `cap` 或向仍有余量的加权来源重分 `redistribute`。默认关闭 `oversample`。按种子确定原轨顺序，取最接近目标的完整前缀，等距时选较短者。记录实际偏差，配比不影响基础资产的保留范围。

```bash
python general-rollout/occ mix "$WORK" --recipe "$RECIPE" --offline
python general-rollout/occ verify "$WORK" --recipe "$RECIPE" --offline
```

`$RECIPE` 指向配方文件。第二条命令同时复核基础资产和合版。比对 `$WORK/mixtures/<版本>/` 的 `sample.jsonl`、`statistics.json`、`validation.json` 和仓库统计，核对逐来源可用量、目标、实际采样条数、采样率、监督量与占比。逐轨清单留在受限目录。调整配方时保留原产物，另指定输出版本。

合版 README 内嵌原配方、实际统计及复现说明。用 `python general-rollout/occ extract-recipe "$MIXTURE" --output "$DEST"` 从正式合版目录提取至目录外，检查长度和 SHA-256，再与仓库文件逐字节比较。验收后更新[报告和 HTML](trajectory-report.md)。

## 判分变更后的重新交付

保留首次结果、固定分母和替换映射。按[评分器恢复流程](benchmark-eval-architecture.md#结构化回答提取与判分恢复)用原归档重放受影响的判分，只对新增候选或失效证据执行必要筛选。按原题位置核对增减，列出修复前后的满分、入选和有效监督量。复用计量须匹配原件、分段、监督范围和分词配置。重新验收受影响的基础资产，再按实际供给生成并核验合版。保留旧版与归档凭证，禁止把已绑定的远端资产 ID 指向不同内容。

## 独立归档与发卡

`reports/assets.json` 的 `assets` 按正式数据 ID 索引。每项记录 `data_id`、`type`、相对根目录的 `path`、`asset_id`、`oss_uri` 和 `sha256`。未归档时资产 ID 和 OSS 地址为空。清单只在本地维护。先锁定名称、目录和内容，再比对授权范围、全量验收记录与本地指纹。每次只上传获准的 `dataset` 或 `mixture` 目录。

使用[内部客户端](https://github.com/spxix/spx-foundry-cli/blob/4639f60a/docs/internal.md) `spx-foundry-internal` 0.6.12（本机隔离路径 `/root/.local/share/spx-occ-0.6.12/bin/spx`）。`OCC_SPX` 指向该可执行文件；登录态过期或本机曾登录旧 `prod` 域名（`data.simplexfoundry.com`，该域名上 `/v1/training/occ` 返回 404）时，直接提醒用户执行 `spx login --no-browser --gateway https://data-pre.simplexfoundry.com/bioinfra`，并用 `spx asset occ ls --limit 1` 核实鉴权与路由正常后再归档。**以下命令会实际归档，仅在明确授权后执行。**

```bash
python general-rollout/occ upload "$WORK" --data-id "$DATA_ID"
```

1. [归档程序](../general-rollout/training/occ/publish.py)先核对本地内容，对未绑定的资产用 `spx asset occ push` 的 `--dry-run` 生成文件清单，按数据 ID 和 `content_md5` 查询已有内容。唯一命中即复用。上传超时先按原 ID 查询后台提交，结果不明时保留现场，禁止盲目重传。
2. 对照 `spx asset occ get` 回读的数据 ID、资产 ID、OSS 地址、目录摘要、文件数、总字节及逐文件相对路径、字节数和 MD5，核实后再登记。已绑定的 `upload` 直接返回本地记录，远端复核需另行查询。已核实的外部回执可用 `upload "$WORK" --data-id "$DATA_ID" --receipt "$RECEIPT" --offline` 补录。
3. 归档不自动发卡。`card "$WORK" --data-id "$DATA_ID" --offline` 按本地清单动态预览 `[Data Card] <data_id>` 标题和四行正文，不生成 Markdown 草稿。仅另行获准时通过 `send-card` 指定同一工作目录、数据 ID 和 `--chat-id`。合版整卡发布范围须单独确认。[飞书接口](https://open.feishu.cn/document/uAjLw4CM/ukTMukTMukTM/reference/im-v1/message/create?lang=en-US)仅完成离线模拟验证。

## 历史 Parquet 读取与修订

以下步骤仅适用于历史文件。OCC 数据使用上面的正式命令。

### 1. 确定版本和交付目录

| 用途 | 路径 |
| --- | --- |
| 受限暂存 | `.data/processed/<任务目录名>/<版本>/` |
| 正式目录 | `/SPXvePFS/users/wndai/general-rollout-traj/legacy/<版本>/` |
| 共享目录 | `/SPXvePFS/share/users/wndai/general-rollout-traj/legacy/<版本>/` |

版本用 `YYYY-MM-DD-vN`。首次交付用 `v1`，追加批次或变更训练内容时发布新快照，保留历史版本。修订说明、纠正名称或补充原件索引沿用原版本。共享时保留 `general-rollout-traj/legacy/<版本>/` 目录结构。

正式目录和共享目录放 `part-*.parquet`、`agenticfs-index.jsonl` 和 `README.md`。**自 v1.1 起还必须交付 `segments.jsonl`。** 脚本、模板和脱敏验收结果留在对应的 `abra-experiments/<任务目录名>/`，交付范围和结论写入对应的任务文档。面向训练人员的 [收集报告](trajectory-report.md) 单独存放。

#### v1.1 及后续分段版本

按[已回读的 v1.1 格式](../abra-experiments/task-29-general-rollout/checks/2026-12-16-v1.1.json)，Parquet 一行对应一个独立训练段。对按文件名排序的所有行与 `segments.jsonl` 做严格等长配对，核对段指纹 `id`。用 `original_id` 查原件索引的 `id`。同轨各段须相邻、段序从零连续，原件索引只保留一行。无切分时段指纹等于原轨指纹。

每段独立编码。可见助手轮范围为 `[retained_from, target_end)`，计损范围为 `[target_start, target_end)`。屏蔽本段前 `target_start - retained_from` 个助手轮。逐轨检查计损范围无缝覆盖每个原助手轮一次，重放历史和压缩摘要只作输入。按[分段回读程序](../abra-experiments/task-29-general-rollout/readback.py)独立复算图像、编码摘要和有效监督量，在共享目录运行对应版本 README 的示例。抽样与混合需按原轨保留全部分段。

**分词版本与位置。** 使用 `deepseek-v4.1-flash-1214` 时，按[锁定的模板和图像处理配置](../abra-experiments/task-29-general-rollout/flash_measure.py)保留全部思考，展开图像后按助手轮次重新定位监督区间。索引中的 `position` 和 `original_position` 属于导出时的编码，切换模板后不得直接用作偏移。核验每个原助手轮对应的目标序列和去重计数，单列超过上下文上限的段及受影响目标数。

下文中四列与原件索引逐行对应、只读两列核对原件顺序的示例仅适用于未切分的 v1。分段版本若直接沿用该读法，会在首个切点后错配原件，并重复监督历史助手轮。

### 2. 锁定生效索引

1. 从最后一批已验收的[累计清单](../abra-experiments/task-16-general-rollout/t16-b05/checks/cumulative.json)按顺序取各批的筛选版本、正式训练索引路径和摘要，逐批核对交付凭证与独立回读记录。历史批次有修订时以清单引用为准，禁止按文件修改时间选取或合并同一批的多个版本。
2. 对照冻结的抽样清单，逐行核对批次、筛选版本、题目指纹、数据集和行号。只导出已入选、作答完整、原件与回放均验证通过的记录。复算每批及累计条数、整轨 tokens、监督 tokens 和图片数。
3. 跨批检查题目指纹、用例、消息与工具的联合摘要、训练 token 序列摘要。发现重复、缺行、顺序或统计不符时停止发布，先查清单和版本引用，不静默删行、补样或改判。

#### 历史 Parquet 的重判回填

默认保留已发布版本。用户明确要求同名覆盖时，先归档原验收回执和混合清单，逐文件校验替换件。切换正式与共享目录后，从原路径全量回读，核对原件、分段、混合成员及有效监督量，更新当前回执后再清理冗余副本。

先校验有效题单、原替换清单和首次决定，将复判摘要、对应原件和增量筛选结果按原位置关联。仅新增合格轨迹需要导出。逐段复用已验证的编码结果时，先核对父版文件、消息和工具指纹、计量版本及目标区间。对新增段以相同配置重新编码，并和筛前原件交叉核对。

按实际有效监督量重算混合预算。冻结来源版本、排除项、原轨指纹、种子、排序、前缀边界和父子位置。一条原轨的所有段同时保留或排除。全量回读各版 Parquet 和两份索引，验证来源、段序、目标连续性及标识与编码唯一性。逐文件比对正式和共享目录的摘要与权限，执行 README 读取示例。[重交付实现](../abra-experiments/task-29-general-rollout/json-replay/redeliver.py)

### 3. 生成交付文件

#### Parquet

按清单顺序分片，分片名补零以保证按文件名排序即可恢复原序。批次大小接近时每批一个分片，使用 Zstandard 压缩。通过[训练读取器](../general-rollout/training/reader.py)恢复上下文压缩前的完整对话，逐条核对内容摘要。每行仅含四个非空字段。

| 字段 | 写入规则 |
| --- | --- |
| `id` | 使用读取器的 `fingerprint([messages, tools])`，与训练索引中的 `projection_sha256` 一致。改名、换分片或跨版本复用时保持不变。 |
| `dataset` | 与最新周报和 README 对齐的数据集名称。同一来源的不同任务或工具配置按数据集名称区分。 |
| `messages` | JSON 数组。保留原始消息和内容块顺序、对象键序、系统提示、用户输入、助手的 `reasoning_content` 与回复、`tool_calls` 和工具返回。图片保留在原位置的 `image_url` 数据 URI 中。 |
| `tools` | JSON 数组。保留完整工具定义，无工具写 `[]`。调用参数保持对象类型。 |

分类只写入 README。不要增加分词结果、监督标记、独立思考或图片、工具调用副本、评分、质检或平台元数据。

#### AgenticFS 原件索引

从验收过的原件引用生成 UTF-8 JSONL，每行只含 `id`、`dataset`、`session_id`、`task_id`、`agenticfs_path`。前两项与 Parquet 同序逐行对应。最后一项指向同一环境、租户和任务 owner 下的主会话原始文件，形如 `/mnt/agenticfs/eval-pre/<租户>/<owner>/sessions/<session_id>/state/<文件名>.jsonl`。

文件名取自原件清单，不按会话 ID 猜测。当前实现要求每条轨迹对应一个主会话文件。若清单引用多个文件，先核实拼接关系，不能只取第一个。索引不含正文、图片或凭据，按受限数据管理。

#### 下游 README

沿用最新汇总中的中文分类和数据集名称，用「分类」「数据集名称」两列维护唯一映射。按相同名称介绍来源和任务特点，简述采集模型、生成配置、截止日期、验证与质检标准。由回读结果生成按分类和按数据集的两张分布表。

- 两表都列条数、条数占比、整轨 tokens、监督 tokens、监督量占比和平均长度。占比分别以全量条数和全量监督 tokens 为分母，平均长度为本组整轨 tokens 除以本组条数。
- 说明嵌套字段、思考、工具和图片的读法，给出能直接运行的流式读取示例及单独查原件的方法。内部任务编号、平台操作、模板验收过程和文件摘要留在项目内。

### 4. 导出和全量验收

以下为[十批交付](../abra-tasks/task-16-general-rollout/plan.md#十批正式训练集补充交付)实测入口。在仓库根目录使用 Bash。开发机使用 Python 3.12、PyArrow 24 和已缓存的 Pillow 13，分析机须能读取对应的 [AgenticFS](view-rollout-trajectory.md)。确认受限暂存目录已被 Git 忽略，目录权限为 `0700`、文件为 `0600`。全程使用版本锁，日志只输出计数、摘要和脱敏错误。

```bash
set -euo pipefail
umask 077
T=abra-experiments/task-16-general-rollout
PY="$HOME/.cache/abra-leaderboard-official/venv/bin/python"
run=(uv run --offline --no-project --python "$PY" --with pillow==13.0.0 python -B)
"${run[@]}" "$T/verify_parquet.py" --help
```

**首次发布**按下列顺序执行。示例脚本已固定 `2026-12-16-v1` 的清单、批次、名称、数量和验收记录路径。仅用于复现当时的[说明模板](../abra-experiments/task-16-general-rollout/README.md.in)与验收记录。已有版本直接按第 5 节处理。

```bash
"${run[@]}" "$T/export_parquet.py"
"${run[@]}" "$T/verify_parquet.py"
"${run[@]}" "$T/verify_parquet.py" --index-only
"${run[@]}" "$T/publish_parquet.py"
```

| 步骤 | 通过条件 |
| --- | --- |
| [导出](../abra-experiments/task-16-general-rollout/export_parquet.py) | 索引和原件一致。先写临时分片，写完再改名。中断后可从相同输入续跑，已有分片也须通过全量回读。 |
| [Parquet 回读](../abra-experiments/task-16-general-rollout/verify_parquet.py) | 逐行核对四列、唯一 ID、数据集、消息顺序和内容。按调用 ID 与工具名配对，检查函数定义与参数。解码全部用户和工具图片，核对格式与数量。按数据集及全量复算统计。 |
| 训练一致性 | 编码端只接收回读的 `messages` 和 `tools`，使用[原版锁定配置](../general-rollout/training/tokenizer.json)重新编码。逐条比对 token 序列摘要、参与损失计算的 token 范围和计数，任何差异均阻止发布。 |
| 原件核验 | `--index-only` 在分析机逐文件核对真实路径、可读性及内容摘要。当前单文件交付还要求轨迹 ID、会话 ID、任务 ID、文件路径各自唯一。 |
| [发布](../abra-experiments/task-16-general-rollout/publish_parquet.py) | [回读记录](../abra-experiments/task-16-general-rollout/checks/2026-12-16-v1.json)和[原件核验记录](../abra-experiments/task-16-general-rollout/checks/agenticfs-index.json)均与清单绑定。写入索引和 README，核对文件集合、权限和内容摘要，再在同一文件系统内将暂存目录整体移入正式位置。 |

### 5. 同版修订与共享验收

**已有版本。** 导出程序会拒绝覆盖正式目录，发布程序只校验已有目录。修订时在受限暂存区准备替换件。只改说明或补索引时逐文件确认 Parquet 未变。改数据集名称时逐行确认只有 `dataset` 按映射变化，同步索引、统计和 README，重新全量验收。核验通过后替换同版对应文件，保留原件直到两处回读通过。

**共享副本。** 将正式版本复制到授权的共享位置，先在目标文件系统暂存，校验后再发布。逐文件比较两处内容，并在共享目录运行 README 的读取示例，核对总条数和分布表。以下命令沿用第 4 节的环境，检查已发布的两个目录，并只读前两列核对索引行序。

```bash
version=2026-12-16-v1
src="/SPXvePFS/users/wndai/general-rollout-traj/legacy/$version"
dst="/SPXvePFS/share/users/wndai/general-rollout-traj/legacy/$version"
diff -qr -- "$src" "$dst"
"${run[@]}" - "$dst" <<'PY'
import json
import sys
from pathlib import Path
import pyarrow.parquet as pq

root = Path(sys.argv[1])
def keys():
    for path in sorted(root.glob("part-*.parquet")):
        with pq.ParquetFile(path) as part:
            for batch in part.iter_batches(columns=["id", "dataset"]):
                yield from batch.to_pylist()

seen = set()
with (root / "agenticfs-index.jsonl").open(encoding="utf-8") as index:
    for row, line in zip(keys(), index, strict=True):
        ref = json.loads(line)
        if row["id"] in seen or any(row[k] != ref[k] for k in row):
            raise ValueError("重复 ID 或索引行不匹配")
        seen.add(row["id"])
if not seen:
    raise ValueError("空交付目录")
print(len(seen), "条轨迹与索引逐行一致")
PY
```

**接收方访问。** 在接收方实际使用的开发机和授权身份下，分别验证能列出版本目录、读取 README、打开 Parquet 和读取索引。再在有对应 AgenticFS 挂载的机器上验证能按索引打开原件。共享盘和原件权限分开记录。只用发布账号通过时，明确标注接收方访问尚未验证。不要为排障放开公共目录或受限数据权限。

**交付通知。** 给出共享目录和可单独获取的索引路径、版本、文件数、磁盘占用、轨迹数、分类与数据集数、两种 token 总量、验收结果及访问条件。Git 只提交程序、模板、文档和脱敏汇总，禁止提交 Parquet、原件索引或轨迹正文。
