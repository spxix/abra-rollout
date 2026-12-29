# 阿里云上海 FC/E2B 云沙盒与镜像同步手册

适用环境：`eval-pre`（运行在阿里云上海）及同地域阿里云上海（`cn-shanghai`）FC Agent Sandbox（E2B 兼容接口）、上海企业版 ACR `acr-spx-cnsh`（实例 `cri-mpl1ccvmfkrbw3wp`）与上海 VPC 分析机 `106.14.5.245`。

当评测任务要求每道题运行在独立的预置容器镜像中时，外层 `AbraNext` 容器仅主持会话与平台轨迹归档，内层题目沙盒与干净判分实例均由同地域上海 FC Agent Sandbox 按需承载；题目镜像可由 ACR 企业版直接订阅，或经上海 VPC 分析机流式同步入上海内网 ACR，不在开发机维护本地 Docker 镜像存储，也不经过线上单副本 Pre `Dragonite` 服务。本手册给出已实测验证的云资源参数、SDK 兼容约束，以及新数据集批量导入镜像与 FC 模板生命周期 SOP。

Abra 的 [`config.resources`](resources-config.md) 设置外层云沙箱规格。选用 FC 模板时，`cpuMillis` 必须是 1000 的整数倍，不能传 `ephemeralStorageGiB` 或请求级 `agentConfig.features.egress.allow`。下文通过 E2B SDK 创建的独立评测实例使用各自模板，规格单独核对。

## 1. 凭据位置与已核实云资源参数

评测私密凭据统一存放在工作区受限目录 `/SPXvePFS/users/wndai/abra-rollout/.private/`（目录 `0700`、文件 `0600`），严禁在终端输出、日志、回执、异常堆栈或代码库中写入任何密钥明文或未脱敏原始 HTTP 响应体。

| 类别 | 位置 / 标识 | 已核实状态与使用边界 |
|---|---|---|
| 评测专用隔离 Team Key | `.private/direct-e2b.key` | 环境变量 `E2B_SANDBOX_API_KEY`（`e2b` / `harbor` 读 `E2B_API_KEY`），绑定零业务资产的独立空 Team（与线上 `Dragonite` 物理隔离）。实测 `envd 0.5.2`、单实例最大存活 `24h`（`86400s`）、单次 `files.write` 硬上限 **`32 MiB`（`33,554,432` bytes）**、账号上海地域并发池 `300～500`。现存公共内置模板 `code-interpreter-v1`（`o38uplumsgfnfxn7i33g`）与 `base`（`tl5tej2fd6hhdz0xiwsb`）须列入保护白名单。`abra submit` 顶层 `env` 自定义键在任务保留期内对共用 `rollout-01` 账号查询 `GET api/lab/runs/<run-id>/template` 可读，任务结项后须在云端轮换/吊销 |
| 阿里云 OpenAPI AccessKey | `.private/Aliyun-AccessKey.csv` | 对应 `acs:ram::1961882798746698:user/wndai`（含 `AliyunContainerRegistryFullAccess` 与 `WndaiFCSandboxFullAccess`），用于管理 `spx-sandbox` 私有仓、调用 `cr:GetAuthorizationToken` 签发 1 小时短期令牌、调用 `cr:GetRepoTag` / `cr:DeleteRepoTag` 精确核销标签，以及必要时调 `fcsandbox20260509` `CreateTemplate` OpenAPI |
| 上海 FC/E2B 端点 | `E2B_API_URL=https://api.cn-shanghai.e2b.fc.aliyuncs.com`<br>`E2B_DOMAIN=cn-shanghai.e2b.fc.aliyuncs.com` | 无凭据探测 `GET /templates` 稳定返回 `HTTP 401`；单沙盒数据面地址为 `https://49983-<sandbox_id>.cn-shanghai.e2b.fc.aliyuncs.com` |
| 上海企业版内网 ACR | 实例 `acr-spx-cnsh`（`cri-mpl1ccvmfkrbw3wp`）<br>`acr-spx-cnsh-registry-vpc.cn-shanghai.cr.aliyuncs.com` | 公网入口关闭，绑定 `vpc-uf6okcdyd3mwr3pj01mfe` 等 3 个上海 VPC，Bearer 鉴权跳转仅 VPC 内可解析的 `dockerauth-vpc.cn-shanghai.aliyuncs.com`。命名空间 `spx-sandbox` 设 `AutoCreateRepo=False`，按数据集直接使用 kebab-case 本名建立私有仓（如 `spx-sandbox/swe-bench-pro-v2`、`spx-sandbox/terminal-bench-2`、`spx-sandbox/terminal-bench-4`） |
| 上海 VPC 分析机 | `wndai@106.14.5.245`（`ecs-spx-devmachine-cnsh-1`） | 登录说明见[轨迹查看说明](view-rollout-trajectory.md)。实测直拉 GHCR 大层单流达 `7.24 MiB/s`、内网到上海 ACR 约 `22ms`；但**远端 `sshd` 禁用 `-R` 端口转发（`AllowTcpForwarding no`）、未装 `skopeo`、且 `/dev/shm` 总容量仅 `64 MiB`（`67,108,864` bytes）**——严禁传整包镜像 tar 进 `/dev/shm`，需经分析机流式回退时使用远端静态二进制 `~/bin/crane` `v0.22.1`（`go-containerregistry_Linux_x86_64.tar.gz` 官方 `sha256:0ab7a1d6932a213aed964ce97666c3077fe691c8606413674a8b3e0b9ec4cda0`）做注册表间流式传输 |
| 开发机预置环境与代理 | `/root/.cache/abra-coding-eval/venv`<br>`HTTPS_PROXY=http://127.0.0.1:7897` | 已装 `e2b==2.31.0`、`harbor==0.27.0`、`simplex-cli/sdk==0.4.3`、`/usr/bin/skopeo`、`/usr/bin/gh`；本机访问阿里云 OpenAPI、`Template.build` 与 `harbor` 时，`NO_PROXY` 必须包含 `.aliyuncs.com,aliyuncs.com` |

## 2. 已核实的平台与 SDK 兼容约束

1. **SDK 精确锁死 `2.31.0`、Harbor 自定义环境桥接与关闭 Key 前缀正则拦截**：
   - 阿里云[官方 E2B 兼容说明](https://help.aliyun.com/zh/functioncompute/e2b-compatibility-explanation)明确标注 **`e2b@2.51.0+` 暂不支持 `Sandbox.create()` 与 `Sandbox.connect()`**。Python 侧固定 `e2b==2.31.0`，Node.js 侧必须精确声明 `"e2b": "2.31.0"`（禁用 `^`/`~` 浮动范围），并在创建/构建时显式关闭客户端 `^e2b_[0-9a-f]+$` 校验（Python `validate_api_key=False`、Node `validateApiKey: false`、Harbor CLI `E2B_VALIDATE_API_KEY=false`）。
   - `harbor==0.27.0` 的 `e2b` 扩展声明依赖 `e2b>=2.52.0`，其内置 `harbor.environments.e2b` 在 `e2b==2.31.0` 下因缺失 `ServiceBusyException` 导入失败而在创建沙盒前抛 `MissingExtraError`；联用时保持两个锁定版本不变，通过 Harbor `EnvironmentFactory` 自定义环境入口（`--environment-import-path` / `import_path`）加载适配 `e2b==2.31.0` 的 `BaseEnvironment` 子类，继续复用官方 agent 与 verifier。
2. **`e2b@2.31.0` 超时单位、公开后台命令重载与字节视图约束**：
   - Python SDK 超时参数单位为**秒**（`timeout=900`、`set_timeout(900)`），Node SDK 单位为**毫秒**（`timeoutMs: 900_000`、`sandbox.setTimeout(900_000)`）。
   - Node SDK 中 `commands.start` 为私有方法，后台流式执行须调用公开重载 `sandbox.commands.run(cmd, { ..., background: true })` 获取 `CommandHandle` 后 `wait()`：非零退出码会抛 `CommandExitError`（须捕获转为正常退出码返回），且客户端超时或取消仅调用 `disconnect()` 断流而不终止沙盒内进程，必须在 `finally` 中显式调用 `handle.kill()`（`SIGKILL`）。
   - Node SDK `files.write` 传入二进制 `Buffer` 时须按 `(byteOffset, byteOffset + byteLength)` 截取精确底层 `ArrayBuffer` 视图，防止写入 Node `Buffer` 池相邻脏字节。
3. **阿里云 FC 零 `steps` 模板限制与 Harbor 镜像元数据捕获层**：
   - 上海 FC 模板构建仅支持基础镜像导入与 `envdInject`，**不支持 `Template` 内联 `steps`（`.set_user` / `.set_workdir` / `.run_cmd`，非空 `steps` 直接报错）**。
   - 同时 E2B `commands.run` 不继承原容器镜像 `OCI Config` 的 `Env` 与 `User`（见 `harbor/environments/e2b.py` 实测说明，直接裸跑会丢失被测镜像的语言工具链 `PATH`、`GOPATH`、测试重跑参数与无头显示变量）。因此在推入 ACR 时须通过 `crane mutate --append` 追加含 `/var/lib/harbor/image-{env,user}` 的轻量捕获层（约 `10 KiB` 未压缩 tar，过滤 `HOME`/`USER`/`PWD` 等宿主机登录态及 `E2B_*` 变量），模板构建保持零 `steps` 的 `Template().from_image(vpc_image, username=..., password=...)`（同时记录返回的 `template_id` 与 `build_id`；若多 VPC 自动推导命中不支持可用区，切 `fcsandbox20260509` `CreateTemplate` 显式指定 `cri-mpl1ccvmfkrbw3wp` 与上海已绑 VPC/交换机/安全组）。
4. **先保留原题镜像、内网派生与 ACR `GetRepoTag` 精确核销**：
   - 经 `ssh -T` 向上海分析机 `/dev/shm` 独占 `0700` 临时目录传入 `10 KiB` 捕获层，并通过 `DOCKER_CONFIG` 静态 `credHelpers` 从进程内存环境变量向 `crane` 供短期令牌（不使用写出 base64 凭据文件的 `crane auth login`）。
   - **先保留发布方原版。** 按下节的仓名和摘要标签保存原版。逐个校验 `GetRepoTag` 与平台清单完整摘要一致。已存在且一致时直接复用。
   - **内网临时派生与 FC 回写清理**：评测时在上海 VPC 内直接从已保留的 `<acr_repo>@<source_digest>` 执行 `~/bin/crane mutate --append <meta.tar> --tag <acr_repo>:<tmp_tag>` 追加 10 KiB 环境捕获层（临时 Tag 须用 `source_digest.removeprefix("sha256:")[:12]`，总长 `<= 63` 字符）。调用 `Template().from_image(...)` 构建模板时，阿里云 FC 会在**同一 ACR 仓库**自动回写带 `/.fce2b/entrypoint` 的构建产物标签 `latest-fce2b-<build_id[:8]>-<build_id[9:12]>`，且删除 FC 模板时不会自动清理该标签。
   - **先确认保留、再清理临时产物**：清理不使用有分页盲区的 `ListRepoTag`。先通过 `GetRepoTag` 确认原版摘要标签对应的镜像完好且摘要与发布方一致；再仅将本批新建的临时派生标签与对应 `latest-fce2b-*` 构建标签纳入删除候选，经 `GetRepoTag` 校验后调用 `DeleteRepoTag` 并回读确认 `IMAGE_NOT_EXIST`（底层 OSS 存储由企业版实例异步 GC 回收）。

## 3. 新数据集镜像批量导入与 FC 模板生命周期 SOP

**先导入发布方原版镜像。** 逐题使用原版的 DinD 任务按 3.1 和 3.2 核验后直接按摘要绑定。仅需 Harbor 环境捕获层的 FC 模板按 3.3 派生，再按 3.4 核销。历史 FC 流程参考实现位于 [sync_and_build.py](../abra-experiments/task-3-coding/sync_and_build.py)、[registry_ranges.py](../abra-experiments/task-3-coding/registry_ranges.py) 与 [registry_upload.py](../abra-experiments/task-3-coding/registry_upload.py)。

### 3.1 建仓与镜像命名规则

- **正式仓库按数据集及实际子集命名。** 上海企业版 ACR 在 `spx-sandbox` 下使用小写字母、数字和连字符。去掉任务编号、批次编号和日期。SWE-Gym、SWE-smith 的 Python 子集和 FeatureBench 分别使用 `swe-gym`、`swe-smith-python`、`featurebench`。保留历史 `swe-smith` 仓和已冻结的旧仓引用。建仓前核验同名仓的用途、仓库 ID、权限和存量摘要，正式仓必须为私有仓且标签不可变。
- **正式镜像用清单摘要定址。** 固定 `linux/amd64` 清单和配置，目标标签为 `sha-<清单 SHA-256 前 24 位>`，运行时按完整 digest 引用。遇到同名标签须比对完整摘要，完全相同才复用。旧任务使用题号标签的示例只适用于已冻结的历史批次。
- **订阅仓与正式仓分开。** [制品订阅](https://help.aliyun.com/zh/acr/user-guide/subscribe-to-image-tags)保留源标签。多个来源使用 `latest` 时，在私有中转仓 `<数据集名>-subscription-<序号>` 内按需订阅，例如 `featurebench-subscription-1`。不在正式仓同步 `latest`。先核对[实例规则配额](https://help.aliyun.com/zh/acr/product-overview/differences-between-personal-edition-instances-and-enterprise-edition-instances)和存量规则，保存实例、仓库、规则及标签快照。每次变更前保存 UUID 回执。只更新本次创建且配置与回执一致的规则，在上一任务完成、已核验标签并完成正式挂载后复用。只允许替换本次专属中转仓内已核销的临时标签，严禁覆盖未知标签或修改他人规则。
- **先核验，再在 ACR 实例内挂载。** 订阅启用加速，精确匹配源标签，指定 `linux/amd64`。核对订阅任务和标签明细终态，再查目标仓完整 digest。通过[实例内挂载](../abra-experiments/task-29-general-rollout/registry_copy.py)复用同实例内的配置和镜像层，原样写入已核验的 manifest 并回读数据面与管理面。不能确认一致的镜像不派发。保留原有回退传输和逐层摘要校验。迁移标签前先保留旧账本，迁移后对全部引用、模板、在途实例、目标摘要及归属做整批核验，只回收本次创建且无引用的资源。
- **临时产物全清**：跑上海 FC 评测时产生的临时派生标签（`v2r1-<short_sha>-<batch>`）、FC 模板（`template_id`）及 FC 自动回写的 `latest-fce2b-<build_id[:8]>-<build_id[9:12]>` 标签，一律在评测收尾时核销。

### 3.2 批量导入原版镜像

1. **锁定源摘要**：在开发机通过 `skopeo --override-os linux --override-arch amd64 inspect --raw` 读取并锁定每道题的 `linux/amd64` 源摘要 `sha256:...`。
2. **先复用，再选择传输路径。** 同仓已有正确摘要标签时直接复用。同实例其他仓已有相同镜像时优先[跨仓挂载](../abra-experiments/task-29-general-rollout/registry_copy.py)，保留原引用。缺失的 Docker Hub 镜像优先按 3.1 使用 [ACR 加速制品订阅](../abra-experiments/task-29-general-rollout/subscription.py)。[并行队列](../abra-experiments/task-29-general-rollout/native_queue.py)按完整摘要去重，仅使用已核实归属的规则。先同步当前需求，再按预计题序预取。逐题核验绑定后即可派发，无需等待整片。预取不占正式题额。
   - **回退条件。** 不支持订阅或订阅无法取得锁定清单时，再按源仓选择逐层校验的流式传输。遇到摘要冲突先隔离，禁止覆盖。以下 `sync_and_build.py retain` 仅用于维护已冻结的题号标签。
   ```bash
   /root/.cache/abra-coding-eval/venv/bin/python \
     abra-experiments/task-3-coding/sync_and_build.py retain \
     --source-repo <upstream_registry/repo> \
     --acr-repo spx-sandbox/<dataset> \
     --workers 4 \
     <tag_1> <tag_2> ...
   ```
   - 仓库不存在时自动创建私有不可变仓；每道题先查 `GetRepoTag`，若已存在且摘要与发布方一致则直接跳过。
   - 历史任务经上海分析机 `~/bin/crane copy --platform linux/amd64` 流式直推，跨题公共层自动去重。
   - **大层慢速 / 401 自动回退**：当源仓为 `ghcr.io/...` 且常规 `crane copy` 失败时，脚本自动切入断点续传回退——对 `>= 128 MiB` 缺失层实时测速选择当前 DNS 最快的 GitHub CDN IPv4 节点，4 路 8 MiB 分段拉取、每 64 MiB 重签 ACR 短期凭据并按 OCI 上传会话偏移续传，大层全部落库并 `HEAD` 校验后重跑 `crane copy` 写入 `<instance_id>` 清单。
3. **索引回读确认**：推送完成后以退避轮询调用 `GetRepoTag`（应对 ACR 管理面索引短暂延迟），确认返回 `Code == "success"` 且摘要等于发布方 `source_digest`。

### 3.3 评测期临时模板构建与私有化

1. **内网临时派生**：在上海 VPC 内直接从已保留的 `spx-sandbox/<dataset>@<source_digest>` 用 `crane mutate --append` 追加 10 KiB `/var/lib/harbor/image-{env,user}` 环境捕获层，推为短命派生标签 `v2r1-<short_sha>-<batch>`（不回拉公网源仓，单题数秒完成）。
2. **构建零 `steps` FC 模板并设为私有**：记录构建前云端存量模板 `pre_existing_tids`，调用 `Template().from_image(...)` 构建模板后立即记录 `template_id`、`build_id` 以及对应的 FC 回写标签 `latest-fce2b-<build_id[:8]>-<build_id[9:12]>`；模板就绪后核对归属并将可见性 `PATCH` 为 `public=False`，分别回读列表与详情均确认私有后才可提交评测。

### 3.4 先保后清收尾验收

整批提交、补跑与判分全部结项后执行收尾（`sync_and_build.py cleanup <batch> --expected-batch-id <batch>`）：

1. **零在途与先验核验**：确认 `eval-pre` 零在途 Run、上海 FC 零在途沙盒、无其他未结项批次引用；**先逐题通过 `GetRepoTag` 确认原版摘要标签存在且摘要未变**，任一校验失败则整批中止（删除调用次数严格为 `0`）。
2. **逐项删除临时产物**：删除本批 FC 临时模板、临时派生标签 `v2r1-*` 与 FC 回写的 `latest-fce2b-*` 标签。
3. **回读验收**：确认本批模板消失且受保护/预存模板完好，所有 `v2r1-*` 与 `latest-fce2b-*` 的 `GetRepoTag` 均返回 `IMAGE_NOT_EXIST`，所有受保护的原版标签仍返回 `success` 与原摘要。

**永久终止批次的回收。** 用户明确终止并授权清理后，按固定回执列出全部实际提交及尝试，逐项核实终态、判分与产物归档。仅当未提交部分永久关闭，且没有待恢复、重放、补跑或其他引用时，才可独立记录资源结清证明。完整保留原资源清单和评分分母，证明中明确实际提交范围及未提交数量。按上述整批预检、删除和回读流程核销，暂停或仍可能续跑的批次不能使用此口径。[实测账本](../abra-experiments/task-7-kimi-k31-pro/operations/retirement/final.json)

### 3.5 常见故障与处置

| 现象 | 原因 | 处置方式 |
|---|---|---|
| `crane copy` 成功后 `GetRepoTag` 仍返回 `IMAGE_NOT_EXIST` | ACR 管理面标签索引短暂滞后于数据面写入 | 对同一不可变标签退避轮询回读（总计约 90s），匹配 `source_digest` 即视为就绪 |
| 单个 GB 级大层传输超 1 小时收到 HTTP 401 或速率跌至几百 KiB/s | ACR 临时令牌有效期 1 小时；GitHub CDN 同域名不同 IPv4 速度差异明显 | 由 `retain_source` 自动切入 `upload_missing_large_layers`（CDN 测速 + 64 MiB 重签凭据 + OCI 偏移断点续传） |
| 模板建完后出现在公共列表 | FC E2B 接口新建模板默认 `public=True` | 建完立即 `PATCH {"public": false}` 并同时回读模板列表与详情接口确认 |
| 删除 FC 沙盒实例返回 `HTTP 503`（`failed to delete FC session; retry`） | 平台瞬时会话删除失败或超时 | [fc_environment.py](../abra-experiments/task-3-coding/fc_environment.py) 已在 `stop()` 内按 `(0, 2, 4, 8, 16)s` 退避重试 `kill()`，并在报错时反查 `get_info()`：重试成功或确认 404 即正常完成 Harbor 评分，耗尽重试仍存活才抛错保留待核销 |
| 长时间 verifier 在 `commands.run` 触发 `TimeoutException` | `e2b` Python SDK 未传 `timeout` 时采用较短默认超时，早于题目声明的 verifier 限时 | `exec()` 显式传 `timeout=timeout_sec or 0`（已合入 `fc_environment.py`），由 Harbor 按题目声明预算统一控制超时 |

## 4. 官方参考链接

[产品概述](https://help.aliyun.com/zh/functioncompute/product-overview-of-fc-agent-sandbox) · [使用约束](https://help.aliyun.com/zh/functioncompute/usage-constraints-of-fc-agent-sandbox) · [E2B 兼容说明](https://help.aliyun.com/zh/functioncompute/e2b-compatibility-explanation) · [构建和管理模板](https://help.aliyun.com/zh/functioncompute/build-a-custom-image-template) · [多版本订阅计划差异](https://help.aliyun.com/zh/functioncompute/feature-differences-in-the-multi-version-subscription-plan-for-cloud-sandboxes) · [ACR 企业版 GetRepoTag](https://help.aliyun.com/zh/acr/developer-reference/api-cr-2018-12-01-getrepotag)
