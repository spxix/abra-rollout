# DinD

Docker in docker能力，即在沙箱中，运行docker镜像

说明：适用于 Sandbox v2。所有默认模板默认关闭 DinD，仅在 `--config` 显式设 `"dind": true` 时开启。沙箱内已自动注入 `DOCKER_HOST` 与 `/opt/spx-dind/bin/docker`，拉取内网 ACR 免 `docker login`（只读不可 `push`）；一期面向单轮 Rollout（交互模式多轮取消不自动清理内层容器）。

# 1\. 通过 abra CLI 开启 DinD

在 `--config` 文件中设 `"dind": true`；单任务需跑重型或多个内层容器时，一并通过 `resources` 调大规格：

**`config.json`**（最小配置）

```json
{
  "dind": true
}
```

**`config.json`**（调大微虚拟机规格，默认2u4g）

```json
{
  "dind": true,
  "resources": {
    "cpuMillis": 4000,
    "memoryMiB": 8192
  }
}
```

```bash
# Rollout（--cases 默认使用 Sandbox v2）
abra run <commit> --sandbox v2 --cases cases.json --config config.json
```

可与 `--models`、`--env`、`agentConfig` 组合使用；

# 2\. 在沙箱（Harness）内运行镜像

直接执行 `docker`（进程环境已带 `DOCKER_HOST=unix:///var/run/dind-service/dind-service.sock` 与 `/opt/spx-dind/bin`）：

**离线计算（默认 ****`bridge`****）**

```bash
IMAGE="acr-spx-cnsh-registry-vpc.cn-shanghai.cr.aliyuncs.com/spx-sandbox/debian:bookworm-slim"

docker run --rm \
  --memory=1g --memory-swap=1g \
  --user "$(id -u):$(id -g)" \
  -v /workspace/work:/job -w /job \
  "$IMAGE" \
  sh -c 'echo ok > /job/out.txt'
```

**内层需联网（加 ****`--network=host`****）**

```bash
docker run --rm --network=host \
  --memory=1g --memory-swap=1g \
  --user "$(id -u):$(id -g)" \
  -v /workspace/work:/job -w /job \
  "$IMAGE" \
  sh -c 'curl -sS -o /dev/null -w "%{http_code}\n" https://www.aliyun.com'
```

**存储挂载与持久化**

- **默认走临时盘**：容器根文件系统（`/`、`/tmp` 等）、镜像层与本地 Docker volume 均在微虚拟机本地 `30 GiB` 临时盘（初始可用约 `21 GiB`），同一实例内可复用，会话结束或 Pod 销毁即清空。

- **持久化须挂 ****`/workspace/work`**：通过 `-v /workspace/work:/job`（支持子目录如 `-v /workspace/work/sub:/job` 或加 `:ro` 只读）将当前会话的 AgenticFS 目录挂进容器。写入该目录的数据直接落盘在 AgenticFS（不占本地 `30 GiB` 临时盘），沙箱侧 `/workspace/work` 同步可见。

- **软链与属主**：`/workspace/work` 软链到当前会话的 AgenticFS 挂载点，`-v`、`--mount` 与 `pwd -P` 三种写法均可用；写出文件务必配合 `--user "$(id -u):$(id -g)"`，否则属主为 `root:root`，UID `1001` 的 Harness 后续可能无法修改或删除。

# 3\. 参数与约束速查

| **项**      | **写法 / 取值**                                   | **说明**                                                     |
| ----------- | ------------------------------------------------- | ------------------------------------------------------------ |
| `dind`      | `--config` 顶层 `true` / `false`                  | 必须为 JSON 布尔值；传字符串、数字或 `null` 报 `worker/config_invalid` |
| `resources` | `cpuMillis` / `memoryMiB`                         | 内层容器与 Harness 共用微虚拟机算力，重型任务按需调大        |
| 内存上限    | `--memory=1g --memory-swap=1g`                    | 务必指定：加限制超限仅容器退出 `137` 且会话继续；不加会先 OOM 杀 Harness 导致整轮 `failed(oom)` |
| 内层网络    | 默认 `bridge` / `--network=host`                  | 默认 `bridge` 无集群 DNS 与外网（不影响 `docker pull`）；内层进程需联网时加 `--network=host` |
| 镜像来源    | 内网 ACR 或外部公开仓库                           | 内网 `acr-spx-cnsh-registry-vpc.cn-shanghai.cr.aliyuncs.com` 免密只读（禁止 `push`）；高并发 Rollout 建议先同步到内网 ACR 避免外部限流 |
| 持久化挂载  | `-v /workspace/work:/job`（可挂子目录或加 `:ro`） | 仅挂载目录落盘到当前会话的 AgenticFS（不占本地 `30 GiB` 临时盘），`-v`、`--mount`、`pwd -P` 均可用；未挂载路径（`/`、`/tmp`、镜像层、本地 volume）均在临时盘，Pod 销毁即清空 |
| 磁盘与属主  | `--rm` 与 `--user "$(id -u):$(id -g)"`            | 单 Pod 本地临时盘 `overlay` 初始可用约 `21 GiB`（总 `30 GiB`），加 `--rm` 防写满；写回 `/workspace/work` 时传 `--user` 保持属主为 `1001:1001`（避免 `root:root`） |
| 其他限制    | 仅 `docker` 本体                                  | 不含 `compose` / `buildx` 插件；冷启动 P50 约增 `8.1s`；当前 `abra profile` 暂不显示 `dind` 字段 |

注：在 Harness 代码中封装工具时，用 `execFile('docker', args, { env: process.env })` 保留 `PATH` 与 `DOCKER_HOST`，并在超时或取消时按 `--name` 执行 `docker rm -f` 清理残留容器。完整 CLI 文档见 [CLI Guide](https://vcniqb0syx1g.feishu.cn/wiki/CU5QwqHYwiRs1qkmOxocSuJFnuc)。

