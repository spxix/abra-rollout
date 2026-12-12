# Task-13 数据冻结与事前审计

**第六轮沿用[有效清单](active.json)中的 12 个已清洗题池。** 按[固定筛选规则](../../../abra-tasks/task-13-omni/brief.md#rollout-前后固定筛选规则)只在建池时筛一次，题单确定后直接派发，不重跑分类、复核或例外放行。DR 仅启用 Web 与 Finance。

使用主解释器在本目录运行 `active.py` 可核对现有题池。第六轮的题池索引迁移和实验侧绑定待实施，见[实施方案](../../../abra-tasks/task-13-omni/plan.md#4-迁移数据和源码)。下列程序说明现有数据的来源和历史建池过程。

## 当前证据与建池入口

| 阶段 | 入口和核验对象 |
|---|---|
| 来源 | [存量版本](sources.json)、[新增版本](alignment-sources.json)、[下载回执](downloads.json)和[新增回执](alignment-downloads.json)。[母表](blacklist.json)记录正式抽样与防污染全集的不同分母 |
| 专项筛选 | 数据环境运行 [alignment.py](alignment.py)，按来源重建或核验冻结索引。受限文件在工作区 `.private/task-13-omni/pools/round3/`。公开 [round3](round3/) 中的同名 JSON 只反映进入分类前的阶段 |
| 题型和复扫 | [admit.py](admit.py)使用主环境及受限分类账本，分类与补判会调用模型。[IFEvalG 复核](../screen_finish.py)另存分层、全量与裁决结果。第三轮的 `*-accepted.json`、`*-verified.json` 分别记录准入与逐行复扫。旧批标记不用于判断当前是否可选 |
| 有效绑定 | 现有适配器按 `accepted_sha256` 定位受限文件。DR 的[启用子集](../../../general-rollout/benchmarks/dr_tulu2/source.json)从[原验收池](round3/dr_tulu2-verified.json)按原顺序逐字节取出，继承原池复扫结果。历史 `--bind` 会改写来源绑定，不用于新批次 |

[逐项说明](../../../abra-tasks/task-13-omni/datasets.md)列出原始规模、排除分布、使用限制及每项的判分口径。

## 首轮历史复现顺序

1. 用 `freeze.py` 按 [sources.json](sources.json) 的提交前缀解析完整 SHA。默认 12 路拉取指定切分，支持传入单个或多个仓名重核。普通 Git 文件核对 blob，LFS 文件核对对象 SHA-256，均复核大小和本地 SHA-256。下载中断沿用分片续传。以 [downloads.json](downloads.json) 中每仓的 `verified == expected` 且无失败为完整条件。受限原件在 `data/raw/<组织>/<仓库>/`，逐文件收据在 `data/manifests/`。
2. 用 `blacklist.py` 核对 12 项评测全量母表和 5 项历史测试集。支持传入单项名称。可选内部增量放 `internal_testsets/*.jsonl`，每行提供 `prompt`。历史源复用工作区 Task-2、Task-3、Task-6 与 general-rollout 缓存，Automation 使用历史隔离解释器与锁定适配器。BrowseComp 调用已锁定上游脚本的原解密函数，逐行读取本地固定分片。所有分层按层名排序、层内字符串 ID 排序，使用单个 Python Random(20261208) 顺序无放回抽样。受限清单在 `data/samples/`，完整题干在 `data/blacklist/`，摘要见 [blacklist.json](blacklist.json)。
3. 用 `ultra.py` 按锁定上游下载器的非归档路径取任务。已准入行的顶层归档指针为空，源仓直接指向 UltraTerminal 的任务树。逐文件核验后按路径排序制成受限 tar，Shell 脚本设可执行位，清单见 `data/ultra_manifest.json`。上游未给这些行发布归档摘要，收据中的 tar SHA-256 仅标识本地封装。任务说明与清单按行比对，作答沿用原件的换行。两个全空切分仍保留原始计数和排除原因。见 [ultra.json](ultra.json)。
4. 用 `test_data.py` 运行离线对照，再用 `pools.py` 按源并行生成候选并全量复扫。可传入 [audit.json](audit.json) 中的源名独立重跑。该阶段 `pools/<源名>.jsonl` 和 `audit.json` 保留初筛结果及已冻结作业引用。若新增内部测试集，须重新建立黑名单并重新审计全部池。已发布清单发生变化会拒绝覆盖，先归档旧证据。
5. Arena 第一次运行仅原子发布按原始题干复扫的历史预筛输入 `data/arena_pending.jsonl`，另由 `data/arena_document_exclusions.json` 记录必须排除的全文重合 ID。按实验入口运行独立模型筛查和 `screen_finish.py`，将明确保留的 ID 数组写入 `data/arena_kept.json`。再次运行 `pools.py arena` 校验 `checks/screen-final.json` 的筛查输入、总量、保留数与文件摘要，未决或未确认记录单列剔除。未决时不得以预筛输入冒充正式池。
6. `pools.py` 在原始题干去重后，复用 AA-LCR 适配器重建 100 份有序全文输入，将随题文档和提示模板的所有窗口加入硬剔除及最终复扫。`document_excluded` 记录复扫前该轮剔除数，Arena 按原始预筛输入计，与模型淘汰可能重叠。`aa_lcr_full_input.sha256` 按官方行序串接每份全文的二进制 SHA-256 再取 SHA-256。外部检索语料和参考答案不作题干。
7. 用 `clean.py` 从初筛池逐行选出最终子集，可传入单源名。对 LaTeX、括号与 Markdown 等不同选项标记、显式选项指令以及数学和科学的单字母歧义答案补筛，额外隔离敏感主题。全部留存行再次复扫。仅当 `clean.json` 标记 `status=accepted`、三项文本命中计数均为零且文件摘要匹配时才可派发。补齐 Arena 时依次运行 `pools.py arena`、`clean.py arena`。
8. 运行 `pools.py --lengths` 可复核 [Structured 输入长度](lengths.json)，原始统计包括历史轮次，初筛统计包括系统提示。最终池是其原文子集。
9. 运行 `pools.py --verify` 重核离线对照、抽样、原件字节与上游对象、候选池哈希和分项计数，结果写入 [delivery.json](delivery.json)。`historical_pools` 指向初筛池，`pools` 指向最终池。逐行按补筛规则重建并与最终文件逐字节比较，`frozen_samples` 按冻结批的 `schedule.json` 核对训练样本均保留。存在未决源或未保留的已选样本时返回非零。历史交付回执在受限目录 `data/receipts/` 按摘要留存。

## 首轮口径与复核边界

- 两侧均做 Unicode NFKC、小写、标点及空白规整。比较所有 13 词窗口与去空白后含中日韩文字的所有 13 字符窗口，逐个精确比较。SWE 镜像仓名另按上游规则还原原仓，UltraTerminal 另核对完整终端任务 ID。
- 选择题采用可复现的题型提示与选项格式过滤。零命中指规则复扫零命中。含可疑安全主题的记录保守隔离，可能同时排除无害样本。混合语言、图像与隐含语义仍需在实跑选样时检查。
- DeepCoder 标准流只接收成对字符串。函数接口将原始参数转为位置参数列表，PrimeIntellect 和 TACO 解开单元素结果外层，LCB 按行解码 JSON 参数与完整 JSON 返回值。保留必要的起始代码，排除交互题及无法无歧义解析的单测。
- Structured 去掉带工具定义和依赖历史助手消息的记录，连续用户消息保序拼接，保留原系统消息。长文档优先标记采用 `o200k_base` 的用户正文 32,768 至 131,072 token 计数，真实请求长度以模型回执为准。IFEvalG 使用锁定 open-instruct 的约束解码器。
- FineVision 只取单图首组问答，保留原始分片位置、行号与图像字节摘要。Workplace 保留官方允许的空动作序列，按初始状态不变判定。
