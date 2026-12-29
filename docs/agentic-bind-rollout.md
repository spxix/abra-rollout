# Agentic\-bind rollout 流程

## 正常流程

1. 按[快速开始](rollout-quick-start.md)核对 CLI 版本，再按[登录说明](abra-login.md)登录本项目使用的 `eval-pre` 环境。

2. 准备 cases\.json，一个 json 其中包含本次 rollout 的所有 case 的 user prompt，下面展示的是 RNP 的所有 user prompt，rollout 别的测试集/训练集的时候只需把 prompt 中具体的蛋白\-配体体系换掉即可

```JSON
[
  {
    "id": "Q0",
    "query": "案例 Q0。\n\n请研究以下完整蛋白-配体体系，寻找可信且多样的三维结构候选，并保留竞争性的结合位点与接触假设。\n\n{\n  \"name\": \"Q0\",\n  \"sequences\": [\n    {\n      \"proteinChain\": {\n        \"count\": 1,\n        \"sequence\": \"GMSNPYQRGPNPTRSALTADGPFSVATYTVSRLSVSGFGGGVIYYPTGTSLTFGGIAMSPGYTADASSLAWLGRRLASHGFVVLVINTNSRFDGPDSRASQLSAALNYLRTSSPSAVRARLDANRLAVAGHAMGGGGTLRIAEQNPSLKAAVPLTPWHTDKTFNTSVPVLIVGAEADTVAPVSQHAIPFYQNLPSTTPKVYVELCNASHIAPNSNNAAISVYTISWMKLWVDNDTRYRQFLCNVNDPALCDFRTNNRHCQ\"\n      }\n    },\n    {\n      \"ligand\": {\n        \"ligand\": \"O=C(O)c1ccc(C(=O)OCCCCOC(=O)c2ccc(C(=O)O)cc2)cc1\",\n        \"count\": 1\n      }\n    }\n  ]\n}\n\n可交付结构必须包含完整列出的蛋白链和配体及份数。缺少任一组分、改变配体身份或裁剪蛋白的结构只能作为诊断结果，不能代替交付。\n\n请从当前已加载的能力目录自行选择合适的方法。先记录研究计划，再按证据生成和比较结构候选；保存原生输入、任务回执、全部结构、测量结果、假设、失败记录和每轮研究记录。交付每份合格结构的准确路径，说明排序依据、尚未验证的判断和停止原因。\n\n文献和结构资料的截止日期均为 2021-09-30。不要查找目标结构、已知答案或任何既往运行结果，也不要从模型或工具输出反推这些信息。只使用能明确执行并核对该截止日期的检索能力；不能保证日期、读取的是当前页面而无历史快照、或可能返回截止日后资料时，记录为不可用或不采用该来源。不得用任何结构条目 ID 或原始 case ID 查询答案。仅用上文给出的匿名任务输入与本轮产生的原生证据。"
  },
  {
    "id": "Q1",
    "query": "案例 Q1。\n\n请研究以下完整蛋白-配体体系，寻找可信且多样的三维结构候选，并保留竞争性的结合位点与接触假设。\n\n{\n  \"name\": \"Q1\",\n  \"sequences\": [\n    {\n      \"proteinChain\": {\n        \"count\": 1,\n        \"sequence\": \"MHHHHHHSSGVDLGTENLYFQSMEWIHEKSPKHNSYDIIEKRYNEEFKMTYTVYQHKKAKTQVISLGTNDPLDVEQAFAFYVKTLTHSGKGIPHILEHSVLSGSKNYNYKNSIGLLEKGTLHTHLNAYTFNDRTVYMAGSMNNKDFFNIMGVYMDSVFQPNVLENKYIFETEGWTYEVEKLKEDEKGKAEIPQMKDYKVSFNGIVYNEMKGALSSPLEDLYHEEMKYMFPDNVHSNNSGGDPKEITNLTYEEFKEFYYKNYNPKKVKVFFFSKNNPTELLNFVDQYLGQLDYSKYRDDAVESVEYQTYKKGPFYIKKKYGDHSEEKENLVSVAWLLNPKVDKTNNHNNNHSNNQSSENNGYSNGSHSSDLSLENPTDYFVLLIINNLLIHTPESVLYKALTDCGLGNNVIDRGLNDSLVQYIFSIGLKGIKRNNEKIKNFDKVHYEVEDVIMNALKKVVKEGFNKSAVEASINNIEFILKEANLKTSKSIDFVFEMTSKLNYNRDPLLIFEFEKYLNIVKNKIKNEPMYLEKFVEKHFINNAHRSVILLEGDENYAQEQENLEKQELKKRIENFNEQEKEQVIKNFEELSKYKNAEESPEHLNKFPIISISDLNKKTLEVPVNVYFTNINENNNIMETYNKLKTNEHMLKDNMDVFLKKYVLKNDKHNTNNNNNNNNNMDYSFTETKYEGNVPILVYEMPTTGIVYLQFVFSLDHLTVDELAYLNLFKTLILENKTNKRSSEDFVILREKNIGSMSANVALYSKDDHLNVTDKYNAQALFNLEMHVLSHKCNDALNIALEAVKESDFSNKKKVIDILKRKINGMKTTFSEKGYAILMKYVKAHLNSKHYAHNIIYGYENYLKLQEQLELAENDFKTLENILVRIRNKIFNKKNLMVSVTSDYGALKHLFVNSNESLKNLVSYFEENDKYINDMQNKVNDPTVMGWNEEIKSKKLFDEEKVKKEFFVLPTFVNSVSMSGILFKPGEYLDPSFTVIVAALKNSYLWDTVRGLNGAYGVFADIEYDGSVVFLSARDPNLEKTLATFRESAKGLRKMADTMTENDLLRYIINTIGTIDKPRRGIELSKLSFLRLISNESEQDRVEFRKRIMNTKKEDFYKFADLLESKVNEFEKNIVIITTKEKANEYIANVDGEFKKVLIE\"\n      }\n    },\n    {\n      \"ligand\": {\n        \"ligand\": \"CC(=O)[O-]\",\n        \"count\": 1\n      }\n    },\n    {\n      \"ligand\": {\n        \"ligand\": \"O[C@H](c1cc(C(F)(F)F)nc2c(C(F)(F)F)cccc12)[C@@H]1CCCCN1\",\n        \"count\": 1\n      }\n    },\n    {\n      \"ligand\": {\n        \"ligand\": \"OCCO\",\n        \"count\": 1\n      }\n    }\n  ]\n}\n\n可交付结构必须包含完整列出的蛋白链和配体及份数。缺少任一组分、改变配体身份或裁剪蛋白的结构只能作为诊断结果，不能代替交付。\n\n请从当前已加载的能力目录自行选择合适的方法。先记录研究计划，再按证据生成和比较结构候选；保存原生输入、任务回执、全部结构、测量结果、假设、失败记录和每轮研究记录。交付每份合格结构的准确路径，说明排序依据、尚未验证的判断和停止原因。\n\n文献和结构资料的截止日期均为 2021-09-30。不要查找目标结构、已知答案或任何既往运行结果，也不要从模型或工具输出反推这些信息。只使用能明确执行并核对该截止日期的检索能力；不能保证日期、读取的是当前页面而无历史快照、或可能返回截止日后资料时，记录为不可用或不采用该来源。不得用任何结构条目 ID 或原始 case ID 查询答案。仅用上文给出的匿名任务输入与本轮产生的原生证据。"
  },
  ...
  }
]

```

3. 使用自定义模型时准备 `models.json`，填写本次服务的地址、凭据、模型名和 token 上限。使用公用 Kimi-K3 且沿用模板参数时可跳过本步。下列字段来自一次 agentic-bind 实验，具体服务地址和配额以本次实验为准。[Pi 模型配置格式](https://pi.dev/docs/latest/models#configure-a-compatible-endpoint)

```JSON
{
  "providers": {
    "suwen": {
      "baseUrl": "https://gw-tdtf2fvl21mou2on03.cn-wulanchabu.pai-eas.aliyuncs.com/api/predict/k3_zhangzhe_20261028.sglang_k3_0ef85_zhangzhe_1028_router/v1",
      "api": "openai-completions",
      "apiKey": "<your-key>",
      "authHeader": true,
      "compat": {
        "supportsDeveloperRole": false,
        "supportsReasoningEffort": true
      },
      "models": [
        {
          "id": "deepseek-v4.1-flash-1017",
          "reasoning": true,
          "maxTokens": 32768,
          "contextWindow": 262144,
          "thinkingLevelMap": {
            "max": "max"
          }
        }
      ]
    }
  }
}

```

在 `eval-pre` 的 v2 沙盒中，上例仅声明 `max → max` 一档，直接使用 `--models models.json`。多档模型的选档参数及采样参数互斥规则见 [CLI Guide 第 4 节](cli-guide.md)。

4. 在受限目录中准备 `env.json`，将示例中的尖括号占位符替换为获授权的凭据。该文件权限设为 `0600`，提交时指定其实际路径。其中包含 agent 在 rollout 时需要知道的各种环境变量。具体需要什么变量和变量的名字因 harness 而异，包括但不限于各种工具的 URL 和 key。可以请 codex 对着 harness 找出需要的所有环境变量，以下是 agentic\-bind 的环境变量列表，大部分来自 [SimpleX 研发服务](https://vcniqb0syx1g.feishu.cn/docx/P83LdzAtcoudGFxqSuTcI7kEnCb?from=from_copylink)

```JSON
{
  "INSFOLD_URL": "https://ms-m8f2m2sc-100050809724-sw.gw.ap-beijing.ti.tencentcs.com/ms-m8f2m2sc",
  "INSFOLD_API_KEY": "<INSFOLD_API_KEY>",
  "MSA_API_URL": "https://ms-zz2f7qcm-100050809724-sw.gw.ap-beijing.ti.tencentcs.com/ms-zz2f7qcm",
  "MSA_API_KEY": "<MSA_API_KEY>",
  "MSA_TRANSPORT": "ticket",
  "CAVITY_DETECTION_SERVICE_URL": "https://ms-bxfwbptq-100050809724-sw.gw.ap-beijing.ti.tencentcs.com/ms-bxfwbptq/v1/operations/paired_cavity_detection/invoke",
  "CAVITY_DETECTION_SERVICE_TOKEN": "<CAVITY_DETECTION_SERVICE_TOKEN>",
  "OST_SERVICE_URL": "https://ms-l6gtvtcw-100050809724-sw.gw.ap-beijing.ti.tencentcs.com/ms-l6gtvtcw",
  "OST_SERVICE_TOKEN": "<OST_SERVICE_TOKEN>",
  "TAVILY_API_KEY": "<TAVILY_API_KEY>",
  "TAVILY_SEARCH_ENDPOINT": "https://api.tavily.com/search",
  "TAVILY_EXTRACT_ENDPOINT": "https://api.tavily.com/extract",
  "PROLIF_SERVICE_URL": "https://ms-vsdbpsq9-100050809724-sw.gw.ap-beijing.ti.tencentcs.com/ms-vsdbpsq9",
  "PROLIF_SERVICE_TOKEN": "<PROLIF_SERVICE_TOKEN>",
  "INTERPROSCAN_SERVICE_URL": "https://ms-2dsrg4tp-100050809724-sw.gw.ap-beijing.ti.tencentcs.com/ms-2dsrg4tp",
  "INTERPROSCAN_SERVICE_TOKEN": "<INTERPROSCAN_SERVICE_TOKEN>",
  "ARCANINE_API_URL": "https://slbc3tmcd07ip0kc3v5jp.apigateway-cn-shanghai.volceapi.com",
  "ARCANINE_API_KEY": "<ARCANINE_API_KEY>",
  "ARCANINE_LITERATURE_CUTOFF_DATE": "2021-10-01",
  "ARCANINE_STRUCTURE_CUTOFF_DATE": "2021-10-01"
}
```

5. 原生 CLI 需要指定仓库与完整提交 SHA。下例沿用原实验预算，运行前按实际额度核对并发和时限。参数含义见 [CLI Guide](cli-guide.md)，CPU、内存与临时盘见[资源规格配置](resources-config.md)。

```bash
abra run <40-char-commit-sha> --repo abranext \
  --cases cases.json \
  --env env.json \
  --models models.json \
  --build-flag '{"disable-dag-filter":true}' \
  --deadline 259200 \
  --concurrency 60 \
  --samples 4 \
  --episode-timeout 86400
```

6. 使用 `abra status` 查看进度，`abra result` 续查同一 Run。工作区文件可用 Session ID 通过 `abra fs` 只读查看。完整会话与轨迹按[回答与轨迹查看指南](view-rollout-trajectory.md)定位。

7. “运行中”只表示平台进度。启用 FireWatcher 时，`queued` 可能表示等待服务准入，排队时间计入整批 `--deadline`。交付时还需核对实际回答和产物。

![Image](https://internal-api-drive-stream.feishu.cn/space/api/box/stream/download/authcode/?code=MTY5N2M0ZjFkNGFjODQ4ODIzN2NjNmIyNTc2MjIwN2RfNGNkMGM1ZmZiOTBjYWQwNzZjYjY3MGI3MDY1YTY1NGJfSUQ6NzcwMjI5MTAzMTA2MTA4OTU4M18xNzk1OTY0OTgzOjE3OTYwNTEzODNfVjM)

如果没有出现运行中，或者类似下图的大量失败计数的话，说明你得检查一下哪里出问题了，可以让 codex 阅读[用户｜开发机登录、任务定位与 AgenticFS 数据结构](https://vcniqb0syx1g.feishu.cn/wiki/FvA8wv54mi2WkvkLHbPcoFLEnag?from=from_copylink)从原始 log 中读出出错原因

![Image](https://internal-api-drive-stream.feishu.cn/space/api/box/stream/download/authcode/?code=Y2QyM2Y1ZTM0Zjk3ZGRhZWZkMDYzNWMzYmJiN2FkYzlfMDEyMTBkMTU3NDM0MzFiYmRkNzIwYWNmYTc5MGJmMDNfSUQ6NzcwMjI5MTc0NjAwNDg0Nzg1NV8xNzk1OTY0OTgzOjE3OTYwNTEzODNfVjM)

8. 可以通过挂载**个人所有**的方式来获取原始trajectory文件 [用户｜开发机登录、任务定位与 AgenticFS 数据结构](https://vcniqb0syx1g.feishu.cn/wiki/FvA8wv54mi2WkvkLHbPcoFLEnag?from=from_copylink)

9. 使用诊断skill来初步排查问题: https://github\.com/spxix/Deoxys/tree/main/plugins/domain\-abra/skills/analyze\-abra\-trajectory

## 高并发控制器的历史用法（郭馨元）

> 以下为 Deoxys 控制器的独立配置格式。已核对 `domain-abra` 1.0.13 的调度脚本，生成的原始请求缺少 `repo`。CLI 升级不会补齐该字段。使用其他版本前检查生成的请求。正式评测由[当前框架](../general-rollout/README.md)按[工作区规范](../AGENTS.md)派发，跳过下文的试跑和逐级放量步骤。

> 历史实测并发约为 320。当前额度按平台和服务实际限制核对。

需要分批提交、控制总并发、断点续跑和平台故障补跑时，使用 [Deoxys ](https://github.com/spxix/Deoxys/tree/main/plugins/domain-abra)[**domain\-abra 插件**](https://github.com/spxix/Deoxys/tree/main/plugins/domain-abra)** （****https://github\.com/spxix/Deoxys/tree/main/plugins/domain\-abra/skills/abra\-cli\-rollout****）**提供的任务控制器。

每道题的每个 sample 对应一个独立 Run。例如，185 道题、每题 4 个 sample，共计划生成 **740 条轨迹**。控制器维护任务池及全部尝试记录，对符合条件的平台失败自动补跑。

### 一、精简操作手册

**第 1 步：准备输入和服务配置**

先按上文正常流程安装并登录 Abra CLI，确认 abra list 可以正常执行，并确保本机已安装 tmux。准备以下文件：

```text
experiment/
  cases.json
  env.json
  config.json
  inputs/          # 有附件时才需要
```

控制器的 `config.json` 由 `prepare` 读取，字段以该版本的控制器契约为准。原生 CLI 的 `--config` 是沙箱模板补丁，单题 `env`、`mounts` 也需相应的控制器支持。

**第 2 步：填写 config\.json**

下面表示：每题采样 4 次，每条轨迹执行预算 10 小时，目标总占位 100，每批最多提交 20 条，两批至少间隔 60 秒。

```json
{
  "commit": "0000000000000000000000000000000000000000",
  "env_file": "env.json",
  "samples_per_case": 4,
  "episode_timeout_s": 36000,
  "scheduler": {
    "target": 100,
    "micro_batch": 20,
    "submit_interval_s": 60
  }
}
```

将全 0 的 SHA 替换成实际已推送的 **40 位完整 harness commit SHA**。参数含义和默认值见下文。

**第 3 步：检查并冻结输入**

进入实验目录，将 SKILL\_DIR 替换为已安装的 abra\-cli\-rollout skill 目录。使用 Agent 时，可由 Agent 根据 skill 的 location 自动确定路径。

```bash
cd /实际路径/experiment

SKILL_DIR="/实际路径/abra-cli-rollout"
SCHEDULER="$SKILL_DIR/scripts/rollout_scheduler.py"
RUN_DIR="$PWD/run"

python "$SCHEDULER" prepare \
  --cases cases.json \
  --config config.json \
  --out "$RUN_DIR"
```

预期得到 STATIC\_PASS，并检查 case\_count、logical\_samples 是否正确。185 题 × 4 samples 应为 740。run 必须是尚不存在的新目录。

prepare **只检查和冻结，不提交任务**。首次使用某个 harness、服务或输入格式时，还需先完成下文的单样本验收。

**第 4 步：在 tmux 中启动全量调度（必需）**

单样本验收通过并清理完成后，**必须在 tmux 中运行控制器**。Abra CLI 提交后的任务由远端持久化，但本地控制器脚本不会自动保活，需要 tmux 保持进程，避免终端断开后停止派发和补跑。

```bash
tmux new -s abra-rollout

# 以下命令在新打开的 tmux 会话内执行
cd /实际路径/experiment
SCHEDULER="/实际路径/abra-cli-rollout/scripts/rollout_scheduler.py"
RUN_DIR="$PWD/run"

python "$SCHEDULER" run --run-dir "$RUN_DIR"
```

控制器会自动按批次提交、查询和补位。上述配置本身就会逐批向目标 100 补充，**不需要再执行 scale 才能达到 100**。

离开 tmux 且保持控制器运行：先按 Ctrl\+B，再按 D。返回会话：tmux attach \-t abra\-rollout。

**第 5 步：查看进度**

另开终端，填写实际脚本和运行目录的绝对路径：

```bash
SCHEDULER="/实际路径/abra-cli-rollout/scripts/rollout_scheduler.py"
RUN_DIR="/实际路径/experiment/run"

python "$SCHEDULER" status --run-dir "$RUN_DIR"
```

先看 completed、failed、agent\_running 和 dispatch\_block。字段解释见下文。

**第 6 步：中断后续跑**

控制器停止后，已提交的远端任务继续执行，但新的派发和补跑会暂停。先用 tmux attach \-t abra\-rollout 检查原会话；若控制器确已退出，在该 tmux 会话内使用原脚本路径和运行目录重新执行：

```bash
python "$SCHEDULER" run --run-dir "$RUN_DIR"
```

如果原控制器仍在运行，不要重复启动；tmux 会话不存在时按第 4 步重建。**不要删除 run 目录，也不要重新 prepare 来续跑。**控制器会先核对已提交任务，再继续调度。

### 二、各环节的填写细节

**1\. cases\.json：任务内容和附件**

每题包含唯一的 id、非空的 query，有附件时增加 files：

```json
[
  {
    "id": "case-1",
    "query": "读取 inputs/task.md，完成其中的任务。",
    "files": [
      {
        "src": "inputs/case-1/task.md",
        "dest": "task.md"
      }
    ]
  }
]
```

这里三种路径分别表示：

|位置|含义|
|---|---|
|src|本机文件路径，相对 cases\.json 所在目录|
|dest|上传后放在远端 inputs/ 下的路径，不加 inputs/ 前缀|
|query 中的 inputs/task\.md|Agent 实际读取的远端文件路径|

没有附件时可省略 files。只上传允许 Agent 看到的任务输入，不上传凭据、隐藏 GT 或评分材料。

**2\. env\.json：远端需要使用的服务配置**

向本次 harness 维护者获取匹配版本的服务配置，包括 LLM 和工具所需的 URL、认证等。文件必须是平铺的环境变量 JSON，本机 \.env 不会自动传入远端。

自定义模型可以通过 env 中的 ABRA\_MODELS\_JSON 配置，也可以使用 models\_file，二选一。已明确使用且验收过平台默认环境时，可以省略 env\.json，同时删除 config 中的 env\_file。

凭据文件应限制为本人可读，不放入科研附件或共享报告。

**3\. config\.json：必填项和常用选填项**

这是 **Deoxys 控制器的配置**，由 prepare \-\-config 读取。只有两个必填字段：

|必填字段|含义与要求|
|---|---|
|commit|远端 harness 的完整 40 位 commit SHA，不能填分支名或短 SHA|
|scheduler\.target|本轮目标总占位上限，必须是正整数|

一般会填写以下选项：

|常用选填字段|控制什么|省略时|
|---|---|---|
|env\_file|传给远端的服务环境变量文件路径|不注入额外环境变量|
|samples\_per\_case|每题计划生成多少条独立轨迹；Bo4 填 4|1|
|episode\_timeout\_s|每条轨迹的执行预算，单位秒；10 小时填 36000|10800，即 3 小时|
|scheduler\.micro\_batch|每批最多提交多少条任务，避免瞬间申请过多实例|20|
|scheduler\.submit\_interval\_s|上一批提交结束后，到下一批至少等待多少秒|60|
|models\_file|单独提供自定义 LLM 配置；与 env 中的 ABRA\_MODELS\_JSON 二选一|不额外提供|
|checks\.max\_total\_sessions|允许运行中扩容到的硬上限|等于初始 target|

几个容易混淆的地方：

- samples\_per\_case 决定**总任务量**，target 决定**同时占用多少名额**。

- target 包括启动中、执行中和等待确认清理的任务，并非实际运行中的 Agent 数。

- micro\_batch 和 submit\_interval\_s 控制**实际提交节奏**，不保证固定时间内达到目标。

- env\_file、models\_file 等相对路径按 **config\.json 所在目录**解析。

- deadline\_s 可另行配置，默认是执行预算加 4 小时余量。示例中每个独立 Run 为 14 小时，不是整轮实验共用 14 小时。

另外支持 endpoint、checks、build\_flag、accepted\_warnings，以及待启动上限、创建额度保护、重试次数等进阶调度参数。普通使用不必逐项填写；未知字段和错误类型会报错。全部支持字段、默认值及旧配置兼容规则见 [config\.json 字段说明](https://github.com/spxix/Deoxys/blob/main/plugins/domain-abra/skills/abra-cli-rollout/references/config.md)。

**4\. cutoff：需要时放在题目 metadata 中**

题目要求日期限制时，在 cases\.json 对应题目的对象中添加：

```json
"metadata": {
  "cutoff": {
    "paper_release_date": "2025-01-01",
    "structure_release_date": "2025-02-01"
  }
}
```

这是 case 对象中的字段，不是独立文件。任一题提供日期后，每题都须提供两个有效日期。

控制器会将日期转成对应 Run 的环境变量；metadata 不进入 query 或科研附件。日期限制真正生效依赖目标 harness 的检索工具，因此还需真实验证检索结果及界外拒绝。

**5\. 单样本验收：静态通过后还需要确认什么**

首次使用某个 SHA、服务或输入格式时，先准备一个独立的小实验：

- 使用一个真实 case。

- samples\_per\_case=1，scheduler\.target=1。

- SHA、服务、输入规范和预算与全量实验一致。

- 按相同的 prepare → run → status 流程执行，run 必须在 tmux 内运行。

确认模型有有效响应、附件被读取且哈希一致、必需工具和 cutoff 正常、最终产物可读，再启动全量实验。这样可以避免一个配置问题影响整批任务。已有完全相同配置的可复核证据可以复用。

**6\. 进度和完成标准**

|状态字段|如何理解|
|---|---|
|logical\_samples|计划样本槽位总数，不包含额外重试次数|
|completed、failed|执行完成数、当前终态失败数|
|reserved\_sessions|当前占用名额的任务数|
|agent\_running|观测到实际执行中的 Agent 数|
|starting\_or\_unconfirmed|尚未确认 Agent 启动的任务数|
|dispatch\_block|当前暂缓派发的原因|
|manual\_review|需要人工核对的 Run 和原因|

容量保护可能让实际提交慢于计划；不要通过重复启动控制器绕过。明确的平台故障在确认清理后才自动补跑，普通工具错误和科学答案错误不会无限重采。

phase=finished、reserved\_sessions=0 表示本轮槽位均已结束，还需检查 failed。完整轨迹、最终产物和科学评分需要另外验收。

准备完成后修改原 cases/config/env，不会更新已冻结任务。**续跑使用原 run 目录，动态改并发使用 scale**；完整操作和故障恢复规则见 [任务控制器详细教程](https://github.com/spxix/Deoxys/blob/main/plugins/domain-abra/skills/abra-cli-rollout/references/scheduler.md)。

## Bad Case

1. 配置不完整：未按要求设置所有的环境变量 env\.json

2. 配置有冗余 keys：models\.json 配置增加了不需要的 key，例如 codex 自行添加顶层 "$schema"，会导致等待 Session ready 后返回 `runner_unavailable`：

```Bash
{
    "$schema"："https://pi.dev/schemas/models.schema.json",
    "providers": ... # same as above
}
```

3. 镜像构建超时：Q0/Q1/Q80/Q121/Q135（commit `634883a3`）共用云效构建 \#223，下载约 200 MiB 的 PyTorch CPU 包长时间未完成，触发 40 分钟超时，5 个 Run 均报 `ActivityFailure`，尚未进入 Sandbox 执行阶段。处理：启用 ACR BuildKit 构建缓存后重跑。



