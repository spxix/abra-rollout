# Task-6 实验入口

**当前已暂停。** 未经用户明确恢复，不执行提交、建资源、补跑或扩量。下列命令仅说明各入口用途。原批次回执与取消证据必须保留。

在本目录使用 `./run`。入口选择已验收的本机解释器，禁止写入 Python 字节码，并以仅属主可读写的权限创建受限文件。源码与归档依赖保留在 Task-5 原处，只读使用。版本、资源边界和门禁见[计划](../../abra-tasks/task-6-eval-calibration/plan.md)。

## AutomationBench

`./run automation` 离线核验发布方 Git blob、600 份题目和正式终态哈希，执行边界定标，逐题对账。已有输出必须逐字节一致。正式榜单仅使用[汇总](summary.json)的 `total.strict / total.n`。[逐题账本](cases.jsonl)保留 sample、运行身份、终态哈希和备份诊断。AA 风格分仅备查。

## OfficeQA Pro v2

| 入口 | 行为与证据 |
|---|---|
| `./run release` | 首次提交无 FC 密钥的构建探针，有[回执](release/receipt.json)时查询原 UUID。[验收](release/verified.json)固定运行镜像。 |
| `./run corpus` | 从锁定的发布版本恢复受限缓存，逐份比对 LFS 哈希并遍历页面检查文本层。[语料核验](corpus-check.json)仅记录汇总。 |
| `./run office` | [评分定标](reward-check.json)。正式计分直接向锁定版官方评分器传入完整回复。 |
| `./run storage provision` | 首次创建专用桶和角色，按[存储账本](storage.json)续传并全量回读。只有 PDF 可入桶。`./run storage verify` 只读核验策略、存量、对象名及长度。 |
| `./run tools_image build` | 用[固定基础镜像](image/Dockerfile)和已校验的依赖离线构建。工具 `pdf-page` 按从 1 开始的页码导出 JPEG。 |
| `./run tools_image publish` | 经上海分析机发布原版镜像，建立本批临时模板。重复操作先查发布和模板账本。 |
| `./run mount_check` | 创建真实禁公网定标实例，验证挂载、读取、页面导出与写拒绝，最后核销实例。已有回执先核对创建结果。 |

正式提交受前述门禁约束。`./run rollout launch pilot` 以并发 1 提交第 1、4 题。`./run rollout collect pilot` 查原 Run、归档首答并在本地判分。小批证据包括每轮图像哈希、后续模型调用和思考块。离线使用固定 Pi 序列化器复算消息字节数和 `reasoning_content`，不含系统提示、工具定义、HTTP 头及其他请求字段。按实测和实时余量选择后续批次，用独立批名和显式 `--ids`、`--concurrency` 提交。模型失分不重采，基础设施异常先核对原 UUID 和已有归档。

`./run finish` 涉及删除与轮换。仅在 90 题全量归档判分、零待补跑、逐实例 404、存量和本批归属核验通过后使用。长期保留专用桶、角色和原版镜像。
