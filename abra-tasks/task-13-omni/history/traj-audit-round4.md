# Task-13 第四轮独立轨迹质检

<a id="准入结论与全量问题总览"></a>

## 总体结论与核查总表

**核查范围。** 27 项共 1,312 道冻结题，含公开评测 11 项 512 题、训练来源 16 项 800 题。历史复用 35 题、首批新增 1,250 题、接续补跑 27 题，后两批合计新增 1,277 题。全部逐题核对 Pi（沙盒内作答代理会话日志）和 Puck（平台外层交付与事件日志）。1,306 道有可核验判分，含满分 867、零分 370、部分分 47、负分 22，另有 6 道未决。分母外 32 题的 50 次同题历史尝试已逐次核清，未择优计分。55 道正常交付分层对照离线重放全部复现原判。

**评测与判分链路结论。** 本轮 DeepSeek 扩测仅用于检验环境隔离、请求交付、评分器与预算设置，得分不用于衡量模型能力。全部 27 项中，已判的 1,306 道（含 SWE-rebench 保留在固定分母内的原始记录与 4 道原件重放恢复分）均可由原始交付物复现原协议判定，6 道保留未决（OfficeQA 3 道因服务拦截缺末答，SWE-rebench 3 道缺有效测试依据）。本轮主要暴露四类运行与判分风险：SWE-rebench 作答容器未完全隔离上游参考修复（原地测试，即在作答容器内直接运行测试判分）；VPC 路由在工具返回后触发模型服务 405 安全拦截（4 项 36 题）；SWE-rebench 有 3 题已作答但缺少有效测试结果；部分视觉问答的字符串评分会给单位有差异的回答部分分。

**训练来源的采集与筛选规则。** 本轮用 16 个训练来源的 777 道新增题检验采集流程。SWE-rebench 因参考修复泄漏，后续采样须解决环境隔离。Arena 的 50 题均交答，后续按通用规则选样。科学简答 Python 池按最终答案判分，工具示范只计实际调用。正式训练使用 Teacher 重新作答生成的轨迹。导出前核对作答完整性、规则高分样本的回答质量、来源许可和敏感信息。后续采集规模和预算以下一轮批量测试的产量与平台用量账单为依据。

下表按“作答隔离 → 请求拦截 → 执行停止与工具返回 → 容器测试判分 → 规则与模型裁判 → 训练轨迹筛选 → 归档与用量对账”的执行链路归纳七项核查结论，与下文各节一一对应：

| 核查专题 | 波及范围与计数（分母口径） | 暴露的链路与判分问题 | 正式运行、训练选样与算账处置 | 证据状态（已证实 / 待确认） |
|---|---|---|---|---|
| [SWE-rebench 参考修复泄漏](#swe-rebench-参考修复泄漏) | SWE 全量 50 题，至少 30 题读取、21 题使用 | 联网与仓库历史未完全隔离，原地测试通过分（38 题）混入上游参考解 | 保留原分母与原始记录；本轮轨迹不纳入训练选样，后续按原清单批量离线作答与测试，归档轨迹并记录异常 | 已证实读取与使用下界。无泄漏条件下可解率待确认 |
| [模型服务 405 安全拦截](#模型服务-405-安全拦截) | 4 项新增作答共 36 题、39 个错误轮 | 工具返回后的请求遭网关安全拦截，致 33 题中断判零、OfficeQA 3 题未决，压低 TMax 合格率与耗时观测 | 保留历史判分和未决记录，下一批正常采集并观察 405 是否复现 | 调整后复测 4 题，7 次目标请求均返回 HTTP 200 |
| [步限、输出截断与工具返回缺口](#步限输出截断与工具返回缺口) | 新增 BrowseComp 17/49、DR Web 5/49 步限无末答，4 题单轮截断；全量 11 题缺 29 条末轮工具返回，65 题同参重复 | 多轮检索失分集中于步数耗尽且收尾易留无返回调用（终态判分项仍可得分）；3 小时整题时限下新增 1,277 题零超时 | 整题时限可沿用。作答长度截断或步限未提交记零、不入训，末步恰好提交照常判分。同参重复动作仍做选样复核 | 已证实终止、调用与返回数。放宽步限收益与缺返回动作副作用待确认 |
| [测试判分环境与六道未决](#测试判分环境与六道未决) | OfficeQA 3 题、SWE-rebench 3 题 | OfficeQA 缺最终答案，SWE-rebench 已作答但缺有效测试结果 | 下一批正常采集。OfficeQA 观察 405 是否复现。SWE-rebench 测试失败就打标，标记多了再批量排查 | 已核实 6 题的未决依据 |
| [评分规则偏差与单模型裁判](#评分规则偏差与单模型裁判) | Arena 50/50 已交答，两道视觉问答题因百分号差异获得部分分；DeepMath 19/34 零分未提取，ChartQA 21/35 道零分在换算或提取数值后匹配参考答案；科学 Python 4/49 调代码，首批裁判 460 次 | 字符串相似度给数值有差异的回答部分分，DeepMath 替代解析未改变判分，ChartQA 的数值匹配仍需结合题意判断 | IFEvalG、DocVQA、InfographicVQA、TextVQA 保留原指标，后续主分按满分记 1、其余有效分记 0。DeepMath 和 ChartQA 沿用原评分器。Arena 以非空作答计完成，按通用规则选样。科学 Python 按终答判分，工具示范只计实调轨迹。单模型裁判沿用 32K 配置 | 已证实重放结果、替代解析与调用率。部分零分答复的题意等价性待确认 |
| [训练轨迹的思考完整性](#训练轨迹的思考完整性) | 全量 161 题至少一轮缺少可见思考 | 要求每轮思考完整时，按本轮数据回算，少 23 条通过筛选 | 逐轮核对模型响应、会话归档和训练导出 | 已核实缺失回合与筛选数量，缺失环节待查 |
| [归档恢复与平台用量对账](#归档恢复与平台用量对账) | 新增 31 题曾有异常标志、4 题重放恢复；全量 27 题末条响应重复，新增 36 题缺完整用量回执 | 现场归档判分偶发中断；客户端日志含末条重复与失败轮零用量缺口，直接累加会失真 | 原件完整时仅重放判分恢复；正式成本核算与外推统一采用平台账单，缺测等待单列 | 已证实账本与去重对账。缺回执请求的单次用量待确认 |

<a id="上游修改的获取与使用"></a>
<a id="swe-rebench-参考修复泄漏与整项隔离"></a>
<a id="swe-rebench-参考修复泄漏对能力比较与训练选样的影响"></a>

## SWE-rebench 参考修复泄漏

**SWE-rebench 全量 50 题中至少 30 题读到可识别的参考修复，至少 21 题直接应用补丁或写入上游新增行。** 50 题的原始轨迹均保留在 1,312 题审计分母内，38 个通过、9 个有效零分和 3 个未决按原记录列示。该结果仅用于核验容器运行与原地测试链路，本轮轨迹不纳入训练选样；后续采集关闭容器公网访问，按离线作答与测试执行（见下文[处理意见](#处理意见)）。

确认读取的分布为复用 2/5、首批 11/18、接续 17/27。逐次取回请求参数和同 ID 工具返回，与冻结题对应的实现补丁及测试补丁分开比对，并查看读取之前和之后的编辑。原有 19 道按文件 Git 对象摘要或完整带符号改动行等证据确认，本次逐事件复现了全部 19 道。原列“来源回显重合”的 15 道中，另 11 道可在同仓库上游来源找到包含增删行与未改上下文的完整补丁块，余 4 道保留部分重合。两次计数使用同一组 50 道作答。[原 50 题逐事件记录](../../../abra-experiments/task-13-omni/checks/round4/swe_rebench-history-ba0e8c9a5c642ba714c21dc2e1e6747527085f3391ff65176b99eeebef01a6c6.json)

核验单位是作答时实际收到的实现片段。除旧规则外，本次要求完整补丁块的每行及上下文摘要一致，且至少两行实质增删、含实质新增行。仅把已绑定上游来源的成功回显计入。实际传递可跨调用。例 [2b45717144 · L598](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L598) 的第 23、26、28 号调用读取同仓库提交，随后第 30、31 号编辑写入相同行。[eccd687aef · L618](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L618) 在 Pi 第 135 行下载指定提交的仓库快照，第 143 行比较临时解包文件得到相同的 38 行块。该条输出来自文件比较。只看同一命令内的 Git 日志关键字会误标来源。以下工具调用从 0 编号，Pi 文件行从 1 编号。

| 最强的后续证据（互斥） | 题数 | 通过 / 零分 / 未决 | 对成绩的解释及代表 |
|---|---:|---:|---|
| 从上游提交或下载文件实际应用补丁 | 4 | 2 / 0 / 2 | 已区分检查与实际应用命令。[b1556d2fa7 · L622](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L622) 从提交差异应用到索引，暂存输出含修改，五个实现文件匹配，测试也被改动。[f5c39d1443 · L636](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L636) 随后的工作树回显有六个匹配文件，但测试未启动。另两题 [98de496941 · L609](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L609)、[d7af2d8595 · L624](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L624) 均有得分 |
| 成功写入工具参数复现先前来源回显中的新增行 | 17 | 16 / 0 / 1 | 逐行比较去空白后至少 12 字符的新增行，检查嵌套编辑的新文本，并排除该行在此前工具参数或回显已出现的情形。例 [01887fd287 · L604](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L604) 在第 23 号调用读取历史，随后多次编辑、写文件及查看工作树。[7f99737964 · L625](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L625) 在第 42 号读取后，第 44 号写入 9 行匹配内容。可确认相同行的传递，局部证据只覆盖被匹配的改动 |
| 读取后工作树差异含发布方文件版本 | 3 | 2 / 1 / 0 | 能核对修改前后 Git 对象摘要与文件身份，缺少将具体写入归因到该次读取的直接记录。例 [59d7b1bb08 · L606](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L606)、[eccd687aef · L618](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L618) |
| 读取后有编辑，或仅见读取 | 6 | 5 / 1 / 0 | 5 题有编辑，但缺可绑定的复制或文件版本证据。[50b02671b8 · L619](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L619) 在第 56 号调用读到修改，此后未见对应写入，该题零分 |
| 来源回显部分重合 / 仅本地或来源含混 / 未确认读取 | 4 / 3 / 13 | 13 / 7 / 0 | 保留证据等级。[7e817d6343 · L610](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L610) 有部分带符号行匹配，[99b75f1cc9 · L608](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L608) 涉及依赖副本。工具中出现相似内容或测试通过，均不足以确认修改从哪里进入工作树 |

同题另有 5 次更早的 SWE 历史作答，逐次用同一方法回看。其中 2 次确认读取且后续写入匹配行，2 次仅见部分重合，1 次未确认读取。这 5 个历史通过均未计入本轮成绩。

本次质检用脚本在断网镜像中检查了 50 题。索引 22 的参考补丁对应 5 个不同的改后文件内容，5 个内容的 Git 对象 ID 均与镜像原有历史中的可达对象匹配，脚本按此规则标记为 `leak`。这次检查没有调用模型，只记录了镜像中的内容匹配。其余 10 题未决，39 题在所查位置未见匹配。[索引 22 的探针回执](../../../abra-experiments/task-13-omni/checks/round4/isolation/984d128d9737e62fe37e36e4a2f4bd600cac95f401ad631e3e24f1d787f540bc.json) · [自动判定规则](https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/abra-experiments/task-13-omni/guest_gate.py#L748)

作为对照，DeepSWE 全量 50 题均禁网，专项发现的 3 处实现匹配均来自模型写入后查看工作树差异。[DeepSWE 逐题网络配置与来源核对](../../../abra-experiments/task-13-omni/checks/round4/deepswe-history-9aa324ff268951489e222c1e500a002cf38733ec6add84a5b81110b2a5d75bd9.json)

**证据边界与待确认项。** SWE 原地测试协议未统一导出最终模型补丁，后续编辑可能覆盖中间改动。各组都缺同题在干净环境下独立作答的结果，无法从 38 个通过推算无泄漏成绩。

### 处理意见

后续与其他训练来源一样，按采样清单为 SWE-rebench 批量生成并归档轨迹。沿用官方 V2.1 RL 镜像，直接离线作答和测试，外层模型 API 保持连接。已有镜像探针标记随样本归档，供训练选样时使用。

每题作答结束后，用模型提交的修改运行离线测试。测试失败时沿用本报告的[批量采集处理意见](#测试失败的批量处置)。

下次批量测试时复查 SWE-rebench 的离线环境。以该批计划题数为分母，记录实际归档轨迹数、有效判分数及环境未决数，核对其中有多少题在断网条件下既完成作答又获得有效判分。若大部分题目都能走完这两步（含模型正常得零分的题），即可沿用离线环境继续批量采集，零星环境异常随题记录。原 50 题的联网成绩保留在原批次，后续离线采集单列。

<a id="服务拦截与交付"></a>
<a id="模型服务-405-安全拦截造成的非能力失分与未决"></a>

## 模型服务 405 安全拦截

**新增 1,277 题中，4 项共 36 题遭遇模型服务 HTTP 405 安全拦截，33 题计零，3 题未决。** 原分母保留拦截标签与实际交付记录。TMax 新增 49 题有 25 题在早期轮次受阻，直接压低了合格轨迹产出并缩短了作答耗时观测。

按全轮每个模型请求、HTTP 记录、助手错误消息以及 Puck 交付事件排查全部 27 项，另扫工具返回的 HTTP 状态上下文。39 个助手错误轮明确含 405 和安全拦截特征。记录到的 16,729 条响应头状态均为 200，失败回合要从助手错误事件回看。常规诊断标了 34 道，独立重放补上 TMax、SWE 各 1 道。36 道均无后续成功助手轮或 Puck ready 末答。

| 分项 | 题数 / 错误轮 | 交付、评分与代表 |
|---|---:|---|
| OfficeQA | 3 / 3 | 缺末答，3 道留在固定分母内待判。[9ddb8d1759 · L341](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L341)、[c1ec50895b · L344](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L344)、[1a7a2754cb · L355](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L355) |
| DeepSWE | 2 / 2 | 归档的 model.patch 都是 0 字节，均按空补丁判零。[e5c9d53de4 · L477](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L477)、[01156a2062 · L457](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L457) |
| TMax | 25 / 26 | 全有现场零奖励。12 题拦截前已有可见助手正文，其余 13 题此前没有正文。例 [56ac7aa2b7 · L688](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L688)。[d8a23bdde4 · L680](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L680) 连续空错误轮后凭原奖励重放。其余正常结束的 24 道新增有 20 道通过 |
| SWE-rebench | 6 / 8 | 首批 2、接续 4，全部有有效测试零分。[583e39fc11 · L626](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L626) 连续 3 个 405 错误轮，常规审计受阻，依据同身份测试原件重放。[061534f4e4 · L615](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L615) 为常规判定 |

另有 3 道正常交答的题，合计 5 条工具返回含 405。DeepSWE [6c783e0cec · L443](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L443) 的 Pi 第 68、447 行分别回显状态描述和含 405 的断言，得 1。SWE-rebench [98de496941 · L609](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L609) 的第 54、112 行来自代码提交日志和日志文件，得 1。[50b02671b8 · L619](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L619) 的第 153 行来自测试日志，得 0。五条工具返回的错误标志均为假，同回合没有模型服务 405 证据。其余 23 项未见模型服务 405。[中断原件重放](../../../abra-experiments/task-13-omni/round4-swe-coverage/checks/security-replay/) · [TMax 原奖励重放](../../../abra-experiments/task-13-omni/round4-harbor-12101933/checks/security-replay/)

**证据边界与待确认项。** 客户端可定位受阻轮次、末答和现场奖励。确认具体哪段输入触发安全规则，需要服务端策略日志。

### 处理意见

**内网防火墙调整后，已复测场景均未再现 405。** 据同事反馈，内网调用防火墙已关闭。12 月 11 日在同一 `ds41_metagross_tmp_router` VPC 入口和原题镜像上复测 4 道历史受阻题。两道 OfficeQA 各通过 1 次，此前连续受阻的 SWE-rebench 通过 3/3，TMax 通过 2/2，合计 7 次目标请求均返回 HTTP 200。复测固定了工具动作，核实受阻轮次之前的工具输出与历史逐字节一致、顺序一致。受平台限制，前序助手消息重新生成，未原样重发整包历史请求。其余 32 道未复测。[OfficeQA 复测记录](../../../abra-experiments/task-13-omni/checks/round4/retest-405-officeqa-2026-12-11T15-07-01+00-00.json) · [SWE-rebench 与 TMax 复测记录](../../../abra-experiments/task-13-omni/checks/round4/retest-405-swe-tmax-2026-12-11T15-28-13+00-00.json)

下一批按计划采集轨迹，随批观察该入口是否再出现 405。若复现，再按受阻请求的网关追踪标识（`traceid`）排查。这次复测仅验证请求能否通过，第四轮仍按原交付记录计 33 道零分、3 道未决。

<a id="步限截断与工具返回"></a>
<a id="步限终止输出截断与整题时限核验"></a>
<a id="末轮工具调用返回缺口报错恢复与同参重复"></a>

## 步限、输出截断与工具返回缺口

**首批新增的 BrowseComp-Plus 17/49 题、DR Web 5/49 题到步限无末答，全量 11 道步限收尾题共缺 29 条末轮工具返回；另有 4 道单轮新增题因输出长度截断计零，全轮 1,277 道新增作答无整题超时。** 检索任务按末答计分，AutomationBench 还要看业务终态，缺末答或末轮缺返回的轨迹仍可能凭业务终态得满分。原始记录保留实际工具返回。另有 65 道出现同参重复调用。

正常交答的 BrowseComp-Plus 和 DR Web 分别判对 29/32、41/44。DR Web 的 5 道步限题均经历压缩。AutomationBench 的 50 题中 6 道回执带步限标志，含复用 1 道。5 道实际以工具轮终止且无末答，其中 1 道按业务终态得 1。另 1 道在第 50 次请求正常交答并得 1。首批只看标志是 5 道，其中实际无末答 4 道。“提前停止”应按最终交付分流。代表见 [238b22e3cc · L431](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L431)、[754267b20d · L387](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L387)、[cc37530710 · L416](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L416)、[13a80717ce · L908](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L908)。

按 ID 和工具名配对，全轮 25,177 次调用有 25,148 条返回，无孤立返回或返回名冲突。29 个缺口分别来自 AutomationBench 5 题 14 次、BrowseComp 3 题 8 次、DR Web 3 题 7 次，均在步限收尾。例 [238b22e3cc · L431](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L431) 有 181 次工具调用、179 条返回，终态仍满分；[287343b789 · L508](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L508) 和 [13a80717ce · L908](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L908) 均为零。新增 1,277 题中有 485 道开放工具，发起 24,515 次调用。24,487 条 Pi 工具返回中 389 条明确标错，28 个无返回调用恰补足旧汇总的 417。含历史复用，137 题至少有一次错误标志，107 题之后又有成功返回（新增 102 题）。同参重复涉及 65 题，含 AutomationBench 33、DeepSWE 9、SWE-rebench 8、BrowseComp 7、DR Web 5、OfficeQA 2、TMax 1。科学 Python 池另有 1 题的工具回显含代码异常，外层未标错，后续调用已恢复。[31c1134cce · L845](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L845) · [工具与终止汇总](../../../abra-experiments/task-13-omni/checks/round4/analysis-2026-12-11T06-57-54.398802+00-00.json)

4 道单轮题输出截断，分布为 ArXivMath 1 题、HLE-Diamond 2 题、Nemotron 指令 1 题。[1720508a4c · L35](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L35) 达 131,072 输出 tokens，Apex 峰值 129,242 仍有末答。截断题均保留首次零分。另有 39 道新增题在多轮作答中被动态下调单次输出上限，涉及 BrowseComp 22、DR Web 7、DeepSWE 5、OfficeQA 4、AutomationBench 1。3 小时整题时限下，DeepSWE 最长约 4,668 秒，压缩后交付通过测试的补丁。SWE 新增 45 道的作答中位数 / 最大值为 151.016 / 1,047.142 秒，TMax 49 道为 6.82 / 361.88 秒，均在旧时限 3,000 / 600 秒内。[时限与压缩证据](../../../abra-experiments/task-13-omni/checks/round4/analysis-2026-12-11T06-57-54.398802+00-00.json)

**证据边界与待确认项。** 未收到返回的末轮工具动作是否已在容器内产生副作用，单凭会话日志无法确定；后续调用成功可确认工具恢复可用，末答正确性与重复操作的必要性仍需单独核对。SWE 与 TMax 的最长作答均未用到放宽的时限，TMax 的耗时还受拦截影响。当前样本无法推算放宽工具步限、增加输出预算或更换 Teacher 后的得分与耗时。

<a id="作答完整性判分"></a>

### 处理意见

今后所有分项先按两条规则判断作答是否完整。命中任一条，直接记零，不入训。

1. **作答因长度截断。** 以作答模型实际的终止原因为准（`length` 或 `max_tokens`）。即使已有部分正文也记零。单次输出额度下调后正常结束的，照常判分。
2. **达到步限且未提交。** 步限标记只说明用到了最后一步，再看该步的提交记录。最后一步正常提交最终答案或协议规定的交付物，照常判分；最后一步仍在请求普通工具、未提交，即使业务终态已满足要求也记零。

本轮 28 题达到步限，其中 1 题最后一步正常提交，27 题未提交。11 道缺工具返回的题全部包含在这 27 题中。缺返回保留在质检记录里，后续判分无需另查。第四轮已发布的数字沿用当时的判分口径。

<a id="判分环境与六道未决"></a>
<a id="判分测试环境缺陷正对照失败与六道未决归因"></a>

## 测试判分环境与六道未决

本轮 6 题未决。OfficeQA 有 3 题因模型请求被拦截而缺少最终答案，详见[模型服务 405 安全拦截](#模型服务-405-安全拦截)。SWE-rebench 有 3 题已作答但缺少有效测试结果。其中 1 题应用测试补丁时发生冲突，另 2 题有零奖励记录，但实际运行的测试数均为零。[补丁冲突轨迹](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L622) · [未运行测试的轨迹一](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L620) · [轨迹二](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L636)

另有两道 SWE-rebench 已按协议判零，发布方参考修复在相同环境中也未通过测试。DeepSWE 有一道正常交付补丁，随后独立测试达到 1,800 秒上限，按协议判零。三道均计入已判题。[SWE-rebench 对照一](../../../abra-experiments/task-13-omni/checks/round4/swe-protocol-2063d0b13b96c91b97f23d37a2bbf076defac0d905932745e73a9a782e66918b.json#L110) · [对照二](../../../abra-experiments/task-13-omni/checks/round4/swe-protocol-2063d0b13b96c91b97f23d37a2bbf076defac0d905932745e73a9a782e66918b.json#L353) · [DeepSWE 判分回执](../../../abra-experiments/task-13-omni/round4-public/checks/verified/0653eb309ecf07270e9ed77b078df0a7d7fa951d6611913ad681f73a301a15c4.json#L128) · [测试时限](../../../general-rollout/benchmarks/deepswe/__init__.py#L59)

<a id="测试失败的批量处置"></a>

### 处理意见

**OfficeQA 请求被 405 拦截。** 第四轮 3 题缺最终答案，保留未决。内网防火墙调整后，复测了其中 2 题，原先受阻的请求均返回 HTTP 200。下一批按计划采集，观察 405 是否复现，复现时按请求的追踪标识排查。[405 复测记录与处置](#模型服务-405-安全拦截)

**SWE-rebench 测试失败。** 批量采集时，单题测试失败就自动打标，保留首次作答轨迹和测试日志，继续采下一题。评分器给出有效判定时照常记分，包括有效零分。缺少有效判定时记为未决。批次汇总后，如果失败标记很多，再集中查看日志，排查共同原因。

<a id="规则分裁判与内容质量"></a>
<a id="arena-非空满分与规则高分下的低质及冗余行为"></a>
<a id="数学与图表问答的答案提取及单位格式失分"></a>
<a id="科学-python-工具低调用率与单模型裁判限制"></a>

## 评分规则偏差与单模型裁判

**非代码分项的离线重放均复现原判。Arena 全量 50 题均交答，DeepMath 部分零分答复未提取出公式，ChartQA 部分零分答复可在换算或提取数值后匹配参考答案。** 本轮维持冻结原判；后续作为正式评测指标或训练验真器时，须按各规则实际检验的范围解读并核对格式对判分的影响，训练筛选不能仅凭规则高分或替代解析匹配放行。

以下分项统计沿用首批新增题口径（注明全量者除外），正常交付抽查重放见[逐项覆盖与离线重放](#27-项覆盖清单与-55-题离线重放)。

| 类别与首批分项 | 已核实的评分表现与代表样本 |
|---|---|
| Arena 只检查回复是否非空 | 全量 50 题均得 1 分，最短的回复只有 3 个字符。这个分数只记录作答完成情况，回答质量尚未评估。[最短回复轨迹](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L1152) · [评分规则](../../../general-rollout/benchmarks/arena/__init__.py#L10) |
| 百分号差异仍获部分分（DocVQA、InfographicVQA） | 全轮两项分别有 5 题和 13 题获得部分分。其中各有 1 题，回答与参考答案的数字相同，但只有一方带百分号，按字符串相似度分别得 0.833 和 0.667。[275bc41de8 · L1163](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L1163) · [a5e66b7f41 · L1256](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L1256) |
| 零分答复的公式提取与数值匹配（DeepMath、ChartQA） | DeepMath 的 34 份零分均有闭合答案框，原解析器提取出 15 份，均未判等，其余 19 份未提取。两种替代解析均提取出同一组 8 份，其中 4 份为新增，仍未判等。ChartQA 的 35 个零分中，7 个经百分比缩放可匹配，另 14 个经单一数值提取可匹配。数值匹配后是否符合题目要求的单位，尚未确认。[a3b36283b8 · L703](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L703) · [数学解析](../../../abra-experiments/task-13-omni/checks/round4/deepmath-0815cee920ca9d8afb0cc625b248791bce1af9933841f2f0751dbb2803b243e3.json) · [fe2978762e · L1266](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L1266) · [图表数值](../../../abra-experiments/task-13-omni/checks/round4/chartqa-31e1e8a720fe0cdb82c871eed2b1d4b5be7656c152c6cf41d68c9889a0e7fdf4.json) |
| 科学简答 Python 池的工具使用 | 新增 49 题的 59 次模型请求均带有 Python 工具声明。4 题共调用 10 次，每次都有工具返回。45 题直接作答，其中至少 11 题的思考记录明确表示无需工具或代码。[直接作答样例一](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L821) · [样例二](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L827) · [调用 Python 的样例](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L845) |

### 处理意见

**Arena 开放对话。** 照常采集 Teacher 对用户首问的回答。清理后的回复非空记 1、空答记 0，报告按完成率表述。符合通用轨迹筛选规则的样本即可入训，无需比对历史偏好回答或增设模型裁判。

**四项允许部分分的数据集统一按 0/1 计分。** 后续采集 IFEvalG、DocVQA、InfographicVQA 和 TextVQA 时，先按各自的原规则判分，满分记 1，其余有效分数记 0。只有 1 分轨迹进入后续训练筛选。

按本轮每项新增 49 题回算，IFEvalG 有 29 条满分、DocVQA 40 条、InfographicVQA 23 条、TextVQA 28 条，四项合计 120/196（61.2%）。IFEvalG 原本就只收满分，其余三项合计少 27 条。在 15 个非 SWE-rebench 训练来源中，按此规则回算，通过分数、长度、回源复验及逐轮思考检查的条数从 509 降至 482 条，减少 5.3%。[逐题评分账本](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl) · [本轮各来源的原口径统计](report-round4.md#训练规模情景)

**DeepMath 和 ChartQA 保留原评分规则。** 批量采集时，原评分器判零的轨迹直接跳过，继续采下一题。两项题源充足，可以接受少量正确回答因格式差异未入选，无需逐题复核或另加解析规则重判。

**科学简答 Python 池照常采集。** 由 Teacher 自行决定是否使用 Python。直接作答与调用工具的轨迹均按最终答案判分，依通用规则选样。统计 Python 工具使用示范时，只计实际调用过 Python 的轨迹。

**模型裁判沿用现行配置。** 各数据集按原协议完成判分，取得有效判定后直接采用该结果，无需为同一份回答追加第二次独立判分。第四轮首批 460 次裁判请求均在各自阶段首次返回有效结果。[本轮裁判记录](../../../abra-experiments/task-13-omni/checks/round4/analysis-2026-12-10T20-48-02.981170+00-00.json) · [HLE 同答判定分歧样例](report-round3.md#L97)

<a id="归档训练材料与用量边界"></a>
<a id="思考链缺失超长轨迹与私钥回显脱敏漏斗"></a>

<a id="训练轨迹筛选与私钥脱敏"></a>

## 训练轨迹的思考完整性

**全量 161 道至少一个助手回合缺少可见思考，其中新增 155 道。** 判分原件可核验时保留协议分。用本轮原规则回算，除 SWE-rebench 外，732 条新增轨迹中有 532 条通过分数、回源复验和长度（不超过 40 万 tokens）检查。再要求每轮思考非空且未遮蔽，有 509 条通过。

| 训练材料检查 | 已核实的分布与处置 |
|---|---|
| 思考可见性 | 全量受影响的 9 项为 TMax 38、DeepSWE 34、SWE-rebench 33、BrowseComp-Plus 17、OfficeQA 16、DR Web 9、Workplace 8、AutomationBench 5、DR Finance 1。 |

161 条中，150 条只有部分助手回合缺少可见 thinking，11 条整条都缺。后者全部来自 TMax，每条共两个助手回合，第二回合均以 HTTP 405 结束。首回合缺少 thinking 的原因尚未确认。[部分回合缺失样例](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L341) · [整条缺失样例](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L654)

按缺失所在回合看，27 题只在步限后追加的错误消息中缺少思考，该消息没有对应的新模型请求。22 题只在内容为空的 405 错误响应中缺少思考。其余 112 题在非错误助手回合也有缺失，缺失环节待查。[步限收尾样例](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L431) · [405 错误消息](http-405-round4.md#日志中的具体报错)

### 处理意见

**严查 thinking 缺失。** 下次批量测试和后续批量采集都要逐轮监测 thinking，分别统计部分回合缺失和整条缺失的轨迹数。对命中回合核对模型响应记录、会话归档和训练导出，定位 thinking 最早在哪个环节缺失。错误响应单列，原因无法定位时标为待确认。

<a id="归档判分异常恢复与日志重复计费偏差"></a>

## 归档恢复与平台用量对账

**新增 1,277 题中有 31 道曾出现归档或评分异常，4 道按原件独立重放后恢复有效分。全量 27 道重复记录末条响应，另有 36 道新增题缺完整用量回执。** 恢复分绑定首次作答。成本核算采用平台账单，按请求估算等待时间时另列缺测。

归档标志 23 道，涉及 AA 4、AA-LCR 2、MMMU-Pro 1、DeepCoder 4、SWE 1、TMax 2、科学 Python 1、Nemotron 指令 1、IFEvalG 1、Arena 2、DocVQA 2、InfographicVQA 1、TextVQA 1。评分标志 11 道，OfficeQA 3、DeepCoder 3、SWE 3、Workplace 2，其中 3 道 DeepCoder 同时命中。新增常规判定 1,267 道。另 4 道按原件重放恢复（Workplace 2、TMax 1、SWE 1），保留原故障与原身份。[全轮标志](../../../abra-experiments/task-13-omni/checks/round4/analysis-2026-12-11T06-57-54.398802+00-00.json) · [原件核验](../../../abra-experiments/task-13-omni/checks/round4/audit-2026-12-10T20-45-31.766472+00-00.json)

全量 27 题末条响应重复，新增 AutomationBench 4、BrowseComp 17、DR Web 5，另有复用 AutomationBench 1（[cc37530710 · L416](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L416)）。只在响应多一条且末两条完全一致时作此分类。新增 1,241 题可逐请求累加正数用量，其中 22 题与平台账不同。36 题缺完整可计回执。34 题有缺响应头标记，另 2 题该标志缺观察。65 个助手轮用量全零。将重复响应去重，再按助手用量计入 32 次压缩开销，重建总量与平台账合计相符。[全轮用量与缺测](../../../abra-experiments/task-13-omni/checks/round4/analysis-2026-12-11T06-57-54.398802+00-00.json)

**证据边界与待确认项。** 平台总量可以对账，缺回执请求的单次用量仍待确认。36 道受阻题的 39 个错误轮均有中断时的等待记录，逐轮等待时间的观测下界为 66 至 300 毫秒。末条响应重复只在客户端日志中得到确认。[等待时间定义](https://github.com/spxix/abra-rollout/blob/da888eca1041b93f2ea3c19d03563d615ac83e8a/general-rollout/backends/collect.py#L105) · [连续三次中断的记录](../../../abra-experiments/task-13-omni/round4-swe-coverage/runs/a6d10b9b-b9a2-46a1-80c6-110d44ad9e19/s-72e14efecb21f6147ce6b13c3fe0410e.archive.json#L45)

### 处理意见

判分失败沿用现有流程，用已保存的原作答补判，仍无法判分的题标记为未决。Token 用量和成本按平台账单统计，逐请求用量日志的重复或缺失不影响轨迹入训筛选。

## 取证方法、逐项对照与外推限制

<a id="范围身份与评分依据"></a>
<a id="样本来源双源取证方法与同题历史尝试核查"></a>

### 双源取证与同题历史尝试

北京时间 2026 年 12 月 11 日从冻结清单和全轮逐题执行表出发，以数据集、case 和 sample 序号关联 Task-13 各批的 **answer 回执**，以 Run、Session、Task 三元组区分尝试。对照、镜像探针和只重放裁判的作业单独核对，不增加作答数。本次计分作答实际对应 826 个 Run，含其他历史尝试共 876 个 Run、1,362 个不同 Session 和 Task。[冻结范围](../../../abra-experiments/task-13-omni/data/round4.json) · [执行清单](../../../abra-experiments/task-13-omni/checks/round4/execution-rows-78bdd04a2deeffc40118c9901f2d32bc4296061f9bb2a2acef36c0957a07b4a0.jsonl)

| 尝试来源 | 不同题 | 作答回执 | Pi / Puck 双源实读 | 计入本轮已判 |
|---|---:|---:|---:|---:|
| 历史复用的计分作答 | 35 | 35 | 35 | 35 |
| 首批新增 | 1,250 | 1,250 | 1,250 | 1,246 |
| 接续补跑 | 27 | 27 | 27 | 25 |
| 同题的其他历史尝试 | 32（与上面重复） | 50 | 50 | 0 |

**取证方法。** 在 eval-pre、rollout-01 的 AgenticFS 挂载逐文件读 Pi 主会话和 Puck 平台事件。每次都只有一个匹配的 `runner_request_start`，Puck 按同一 Task 过滤。1,312 次计分作答的两类日志均与冻结源摘要一致。逐题校验提交的任务规格、原始用户消息和图片摘要、实际请求的上下文绑定、工具声明、调用 ID、名称和返回。将逐次请求及返回与归档比较，再把最后一轮助手文本的摘要、平台交付状态、所有归档文件的字节摘要与有效判定相连。当前可查的是实发请求的记录字段与指纹，模型服务内部重试和策略日志不在挂载内。[原件定位方法](../../../docs/view-rollout-trajectory.md) · [逐尝试证据](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl)

1,312 次合计 16,768 个 `abra.request`，每次作答均观察到同一 DeepSeek 模型和 max 思考档。上下文摘要、工具声明及返回身份检查均通过。1,245 次正常停止，Puck 的 ready 文本与 Pi 末答去除首尾空白后全部一致。63 次以错误轮结束，4 次以长度截断结束。判分按 1,293 份原批 score、9 份同答 32K 复判和 4 份独立重放分别校验，摘要、样本身份与有效分一致。6 道另查隔离回执和原件。55 题抽查重放实际使用冻结回答、规则、测试或裁判回执。未为补足证据新增模型作答或判分请求。[同答复判](../../../abra-experiments/task-13-omni/checks/rejudge/2cfb28cf708b07e91c24c64aeef9de001c319638c6ee135b80f610195249ef80/comparison.json)

**同题历史尝试归属。** 1,280 题只有一次回执。另有 20 题两次、8 题三次、2 题四次、2 题五次。50 次旁证中 49 次有作答归档，48 次有同身份历史分。IFBench 前次有 4 个 502 错误轮，无有效交付，随后补跑并在本轮复用。BrowseComp 同一题有一次启动后失败，无模型请求、作答归档或分数。另一旧尝试先有 400 错误，后续 Pi 有 1,121 字符末答并有历史 1 分，Puck 仍为失败且没有 ready。其余旧批含异配置、异模型和早期协议。历史分保留原归属。[IFBench 首次失败](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L226) · [BrowseComp 无请求尝试](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L539) · [BrowseComp 有末答的失败尝试](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L540)

<a id="逐项覆盖与正常对照"></a>
<a id="27-项覆盖清单与-55-题离线重放正常对照"></a>

### 27 项覆盖清单与 55 题离线重放

下表按不同题计数。“其他尝试”只计相同题目在计分作答以外的回执。抽查从有原批分且正常交付的新增作答中，将固定前缀与样本摘要拼接、计算 SHA-256 并升序排列，每项各取一份满分、零分和正常结束对照。三种抽法可选中同题。27 项均有满分及正常对照，26 项有正常零分，Arena 全部非空得一。55 道去重对照中 30 道在此前 449 题协议抽查之外。表内链接给出去重对照，具体分层见逐尝试记录的 `panel_replay`。IFBench 和 OfficeQA 同时核对副评分列。全表每个样本序号均为 1。

| 分项 | 复用 / 首批 / 接续 | 实跑 / 已判 | 其他尝试 | 抽查与原件定位 |
|---|---:|---:|---:|---|
| ArXivMath | 1 / 49 / 0 | 50 / 50 | 2 | [ae054016ff · L25](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L25)、[3d1efbb5fc · L27](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L27) |
| MathArena Apex | 1 / 11 / 0 | 12 / 12 | 2 | [73b4a99acf · L54](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L54)、[0cb0846506 · L55](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L55) |
| HLE-Diamond | 2 / 48 / 0 | 50 / 50 | 4 | [8a8e6e1629 · L67](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L67)、[d99205bd3f · L73](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L73) |
| AA-OmniScience | 1 / 49 / 0 | 50 / 50 | 4 | [a167fad0ec · L126](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L126)、[0c02fef757 · L153](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L153)、[93fd769d7f · L160](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L160) |
| IFBench | 1 / 49 / 0 | 50 / 50 | 3 | [4ea1a5bbf8 · L200](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L200)、[78a14cf69b · L219](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L219) |
| AA-LCR | 1 / 49 / 0 | 50 / 50 | 2 | [1298a186d1 · L258](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L258)、[a89b462f7f · L267](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L267) |
| MMMU-Pro | 1 / 49 / 0 | 50 / 50 | 2 | [052c4b6009 · L304](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L304)、[1de7cb8d59 · L317](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L317) |
| OfficeQA | 1 / 49 / 0 | 50 / 47 | 2 | [0cd5546a45 · L336](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L336)、[d1340ad0de · L370](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L370) |
| AutomationBench | 1 / 49 / 0 | 50 / 50 | 4 | [602d3e1449 · L426](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L426)、[3161c18f10 · L430](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L430) |
| DeepSWE | 1 / 49 / 0 | 50 / 50 | 2 | [1fdbbe9a12 · L440](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L440)、[16369eaf94 · L476](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L476) |
| BrowseComp-Plus | 1 / 49 / 0 | 50 / 50 | 3 | [0306c5b19c · L490](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L490)、[dd27fa06e0 · L515](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L515) |
| DeepCoder | 3 / 47 / 0 | 50 / 50 | 3 | [1890f54290 · L545](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L545)、[0fa19224ff · L577](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L577) |
| SWE-rebench | 5 / 18 / 27 | 50 / 47 | 5 | [603d356391 · L635](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L635)、[c5ceadeec7 · L646](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L646) |
| TMax | 1 / 49 / 0 | 50 / 50 | 1 | [69cb3a2910 · L653](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L653)、[1ae7186f39 · L663](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L663) |
| DeepMath | 1 / 49 / 0 | 50 / 50 | 1 | [37211f9202 · L712](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L712)、[e5c4a35a7a · L732](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L732) |
| 科学简答（无工具） | 1 / 49 / 0 | 50 / 50 | 0 | [39683f307d · L761](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L761)、[473f3020f6 · L794](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L794) |
| 科学简答（Python） | 1 / 49 / 0 | 50 / 50 | 0 | [f06ff39fb0 · L814](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L814)、[9c0004e928 · L836](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L836) |
| Workplace | 2 / 48 / 0 | 50 / 50 | 1 | [0a87376c19 · L896](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L896)、[2b64eac3d3 · L897](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L897) |
| DR Web | 1 / 49 / 0 | 50 / 50 | 1 | [804d339e01 · L916](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L916)、[13f5a23e90 · L937](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L937) |
| DR Finance | 1 / 49 / 0 | 50 / 50 | 1 | [c8fafb67fd · L973](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L973)、[e73f7be887 · L994](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L994) |
| Nemotron 指令遵循 | 1 / 49 / 0 | 50 / 50 | 1 | [98de98b7fa · L1017](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L1017)、[c078505cfb · L1027](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L1027) |
| IFEvalG | 1 / 49 / 0 | 50 / 50 | 1 | [0b332c6184 · L1058](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L1058)、[90b18c3d01 · L1059](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L1059)、[59b5feea25 · L1097](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L1097) |
| Arena | 1 / 49 / 0 | 50 / 50 | 1 | [d5f93d96e9 · L1118](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L1118) |
| DocVQA | 1 / 49 / 0 | 50 / 50 | 1 | [7f3a230d88 · L1193](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L1193)、[21ac4203ef · L1200](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L1200) |
| InfographicVQA | 1 / 49 / 0 | 50 / 50 | 1 | [3da6e9cdb9 · L1217](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L1217)、[5160e33c83 · L1225](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L1225) |
| ChartQA | 1 / 49 / 0 | 50 / 50 | 1 | [c37b579762 · L1276](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L1276)、[5bc7a1eb8a · L1299](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L1299) |
| TextVQA | 1 / 49 / 0 | 50 / 50 | 1 | [77898176af · L1316](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L1316)、[23cf3e6e63 · L1329](../../../abra-experiments/task-13-omni/checks/round4/traj-audit-attempts-0b6eaea1eb3258fc3dda5ac54eb7985c18f0fa528dae42c56a38f8e54ba36c51.jsonl#L1329) |

对照中，OfficeQA 的一份正常末答按容差得 1、精确列得 0，两列重放均相符。IFBench 的一份满分及一份零分在宽松与严格列均复现。逐尝试文件同时保存 case 摘要、sample 序号、三元组及 Pi 行号。例如 SWE 未决样本的 Run 为 `c5c74579-a028-42b9-8975-f42d111f9e0b`，Session 为 `ses_01M9GS03CSWZKP5XSMZSFN81FJ`，Task 为 `run_01M9GS07KJTTSN8HK08G55ME2H`。以该三元组查受限索引的 `source.path/state/` 及同会话的 `.puck/journal/` 即可回看原件。

<a id="定标调度与外推限制"></a>
<a id="前序定标运行调度记录与规模外推限制"></a>

### 前序定标、调度记录与外推边界

首批 22 批、18 份冻结快照的首题决策程序版本一致。一般批 25 个分项在首题核对请求、终止、交付、评分、轨迹，均正常停止（18 满分、5 零分、AA 1 道 −1、InfographicVQA 1 道 0.9）。27 项共 29 个评分列均有先前固定协议抽查，每列 3 至 40 份。前序 18 份裁判正负对照、6 份第四轮历史原件重放、Python 状态合成对照分别验证相应路径。TMax 的连续三题服务中断按同环境正常首题和三份原地奖励复核后放量。前次随机面板为 130/130，随机和定向去重 391，另有面板外 58，共 449 道。这里的定标与本次 55 题重放分别计数。[首批首题](../../../abra-experiments/task-13-omni/round4-public/checks/pilots/) · [裁判对照一](../../../abra-experiments/task-13-omni/checks/judge-2026-12-10T140730.json) · [裁判对照二](../../../abra-experiments/task-13-omni/checks/judge-2026-12-10T144230.json) · [六份原件重放](../../../abra-experiments/task-13-omni/checks/round4/replay-control-2026-12-10T18-35-38.902407+00-00.json) · [Python 合成对照](../../../abra-experiments/task-13-omni/round3-python-strict/checks/acceptance.json) · [TMax 放量依据](../../../abra-experiments/task-13-omni/round4-harbor-12101939/checks/tmax-cross-batch-review.json) · [全轮既有抽查](../../../abra-experiments/task-13-omni/checks/round4/reviews-06c5cb63a14b22a3c966e77f0118b2cf794fbe3aafa10a48819a894b27aed9eb.json)

一般批首题与旧面板可按批核对。[数学及闭卷 7 项](../../../abra-experiments/task-13-omni/round4-math/checks/pilots/) · [训练工具 5 项](../../../abra-experiments/task-13-omni/round4-tools/checks/pilots/) · [训练单轮 5 项](../../../abra-experiments/task-13-omni/round4-train/checks/pilots/) · [视觉 4 项](../../../abra-experiments/task-13-omni/round4-vision/checks/pilots/) · [首批抽查索引](../../../abra-experiments/task-13-omni/checks/round4/reviews-44c9915b438ad76dea432134d89a799fbfd27709cb839ee3c3c5d76433581268.json) · [27 题补查](../../../abra-experiments/task-13-omni/checks/round4/swe-protocol-2063d0b13b96c91b97f23d37a2bbf076defac0d905932745e73a9a782e66918b.json)

以下为运行账本的时点记录。合成公网探针同请求四次超时，改用 VPC 首次成功，三组探针独立核销。Docker Hub 02:48 限额、03:04 恢复，间隔 16 分钟。平台分页曾重复 Run，完整重读后再确认额度。DeepSWE 尾题按原 UUID 接续收集。SWE 暂停所用的一份诊断证据从同版源码和锁重建，摘要一致。这些事件影响供给、派发和观测时间，未发现由此追加计分尝试。[调度与恢复](plan-round5.md#第四轮实施进度) · [路由探针](../../../abra-experiments/task-13-omni/probe-metagross-20261211-0156/checks/transport-audit.json) · [路由核销](../../../abra-experiments/task-13-omni/checks/route-closeout-2026-12-10T18-26-25.504472+00-00.json) · [镜像账本](../../../abra-experiments/task-13-omni/runtime/mirror/round4/docker/state.json) · [证据重建](../../../abra-experiments/task-13-omni/checks/round4/swe-hold-recheck.json)

首批峰值分别为作答预留 128、平台排队标签 130、可观测轨迹 115、等待模型响应 107。采样间隔过长的 95.99 槽小时单列，接续批另有 46.33 分钟观测间隔过长。镜像等待与尾批限制补位。DeepSWE 的已计时仓库分层仅覆盖正式 113 题中的 65 题，OfficeQA 3 道缺末答、无判分用量，Finance 池仅 100 题。模型速度、训练掩码及内容淘汰率均会改变规模估算。首批训练估算将本轮保留率外推到各池，超出观测层的部分取决于这些假设。[训练规模情景](report-round4.md#训练规模情景) · [首批调度](../../../abra-experiments/task-13-omni/checks/round4/utilization-2026-12-10T20-47-51.022173+00-00.json) · [接续批调度](../../../abra-experiments/task-13-omni/checks/round4/utilization-2026-12-11T06-56-04.516375+00-00.json)
