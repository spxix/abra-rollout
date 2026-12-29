# DinD

Docker-in-Docker（DinD）让 Harness 能在 ACS 云沙箱内运行 Docker 容器。默认模板关闭 DinD，通过运行配置中的 `"dind": true` 开启。启用后沙箱内自动注入 `DOCKER_HOST` 与 `/opt/spx-dind/bin/docker`，拉取内网 ACR 免 `docker login`（只读不可 `push`）。一期面向单轮 Rollout（交互模式多轮取消不自动清理内层容器）。

# 1\. 通过 abra CLI 开启 DinD

在 `--config` 文件中设 `"dind": true`；单任务需跑重型或多个内层容器时，一并通过 `resources` 调大规格：

**`config.json`**（最小配置）

```json
{
  "dind": true
}
```

**`config.json`**（ACS 大镜像示例，按需设置[资源规格](resources-config.md)）

```json
{
  "dind": true,
  "resources": {
    "cpuMillis": 4000,
    "memoryMiB": 8192,
    "ephemeralStorageGiB": 100
  }
}
```

```bash
abra run <40-char-commit-sha> --repo abranext --cases cases.json --config config.json
```

`dind`、`resources` 和 `agentConfig` 同级。使用 `abra submit` 时把三者放在请求的 `config` 中，`repo` 和 `commit` 放在请求顶层。提交前用无密钥示例加 `--dry-run` 检查合并结果，提交后用 `abra profile --run <run-id>` 核对资源。

# 2\. 在沙箱（Harness）内运行镜像

直接执行 `docker`（进程环境已带 `DOCKER_HOST=unix:///var/run/dind-service/dind-service.sock` 与 `/opt/spx-dind/bin`）：

**离线计算（默认 `bridge`）**

```bash
IMAGE="acr-spx-cnsh-registry-vpc.cn-shanghai.cr.aliyuncs.com/spx-sandbox/debian:bookworm-slim"

docker run --rm \
  --memory=1g --memory-swap=1g \
  --user "$(id -u):$(id -g)" \
  -v /workspace/work:/job -w /job \
  "$IMAGE" \
  sh -c 'echo ok > /job/out.txt'
```

**内层需联网（加 `--network=host`）**

```bash
docker run --rm --network=host \
  --memory=1g --memory-swap=1g \
  --user "$(id -u):$(id -g)" \
  -v /workspace/work:/job -w /job \
  "$IMAGE" \
  sh -c 'curl -sS -o /dev/null -w "%{http_code}\n" https://www.aliyun.com'
```

**存储挂载与持久化**

- **临时盘。** ACS 开启 DinD 后默认分配 50 GiB，通常约 40 GiB 可写。实例镜像、内层镜像与容器可写层、`/tmp`、`HOME` 和本地 Docker volume 共用这块盘，Pod 销毁时清空。大镜像根据解压和运行峰值调整总容量。

- **会话存储。** 通过 `-v /workspace/work:/job` 将当前会话的 AgenticFS 目录挂进容器。写入 `/job` 的数据在沙箱侧同步可见，使用独立的 100 GiB 配额。只读 OSS 挂载点不能用于写入。

- **软链与属主**：`/workspace/work` 软链到当前会话的 AgenticFS 挂载点，`-v`、`--mount` 与 `pwd -P` 三种写法均可用；写出文件务必配合 `--user "$(id -u):$(id -g)"`，否则属主为 `root:root`，UID `1001` 的 Harness 后续可能无法修改或删除。

# 3\. 参数与约束速查

| **项**      | **写法 / 取值**                                   | **说明**                                                     |
| ----------- | ------------------------------------------------- | ------------------------------------------------------------ |
| `dind`      | `--config` 顶层 `true` / `false`                  | 必须为 JSON 布尔值；传字符串、数字或 `null` 报 `worker/config_invalid` |
| `resources` | `cpuMillis` / `memoryMiB` / `ephemeralStorageGiB` | 内层容器和 Harness 共享实例规格。临时盘仅 ACS 支持，范围 15 至 256 GiB        |
| 内存上限    | `--memory=1g --memory-swap=1g`                    | 务必指定：加限制超限仅容器退出 `137` 且会话继续；不加会先 OOM 杀 Harness 导致整轮 `failed(oom)` |
| 内层网络    | 默认 `bridge` / `--network=host`                  | 默认 `bridge` 无集群 DNS 与外网（不影响 `docker pull`）；内层进程需联网时加 `--network=host` |
| 镜像来源    | 内网 ACR 或外部公开仓库                           | 内网 `acr-spx-cnsh-registry-vpc.cn-shanghai.cr.aliyuncs.com` 免密只读（禁止 `push`）；高并发 Rollout 建议先同步到内网 ACR 避免外部限流 |
| 持久化挂载 | `-v /workspace/work:/job` | 可挂子目录或加 `:ro`，写入的文件由会话存储保留 |
| 磁盘与属主 | `--rm` 与 `--user "$(id -u):$(id -g)"` | 容器退出时清理可写层，写回工作目录时保持属主为 `1001:1001` |
| 其他限制    | 仅 `docker` 本体                                  | 不含 `compose` / `buildx` 插件；冷启动 P50 约增 `8.1s`；`eval-pre` 的 Run 模板可能不显示 `dind` 字段，结合请求与容器回执核验 |

注：在 Harness 代码中封装工具时，用 `execFile('docker', args, { env: process.env })` 保留 `PATH` 与 `DOCKER_HOST`，并在超时或取消时按 `--name` 执行 `docker rm -f` 清理残留容器。完整 CLI 文档见 [CLI Guide](cli-guide.md)。
