# 资源规格配置

[原生 Abra CLI](cli-guide.md) 通过 `--config` 或 TOML 的 `config` 设置单次 Run 的云沙箱规格。同一 Run 的会话使用相同的规格设置。CPU 和内存未填时沿用基础模板，ACS 临时盘默认值取决于是否启用 [DinD](dind.md)。

[general-rollout](../general-rollout/README.md#沙箱资源与提交参数) 有自己的实验配置格式。以下示例适用于原生 CLI。

## 1\. 字段与范围

|**字段**|**说明**|**取值范围（整数）**|**默认与限制**|
|---|---|---|---|
|`cpuMillis`|CPU 毫核（`1000` 等于 1 核）|`250` 至 `16000`|沿用基础模板；`fc` 后端须为 `1000` 的整数倍|
|`memoryMiB`|内存（MiB）|`256` 至 `65536`|沿用基础模板|
|`ephemeralStorageGiB`|沙箱临时盘总容量（GiB）|`15` 至 `256`|非 DinD 默认 `15`；DinD 未填默认 `50`；仅 `acs` 支持，`fc` 不支持|

## 2\. 配置方式

### 命令行 `--config`（JSON / JSON5）

以下 ACS 示例保存为 `spec.json`。只调整临时盘时可只保留 `resources.ephemeralStorageGiB`。启用 DinD 需在 `resources` 同级增加 `"dind": true`。

```json
{
  "resources": {
    "cpuMillis": 4000,
    "memoryMiB": 8192,
    "ephemeralStorageGiB": 100
  }
}
```

```bash
abra run <40-char-commit-sha> --repo abranext --cases cases.json --config spec.json
```

`abra start` 同样使用 `--repo` 和 `--config`，不带 `--cases`。使用 `abra submit <run-id> <input-json>` 时，把 `spec.json` 的内容放入请求顶层的 `config` 对象，资源路径为 `config.resources`。仓库名 `repo` 和完整 `commit` 与 `config` 同级。

### TOML 配置（`-f run.toml`）

```toml
repo = "abranext"
commit = "<40-char-commit-sha>"
cases = "./cases.json"

config = '''
{
  resources: {
    cpuMillis: 4000,
    memoryMiB: 8192,
    ephemeralStorageGiB: 100,
  },
}
'''
```

TOML 的 `config` 须为内联 JSON5 字符串；与命令行 `--config` 同传时，后者覆盖同名键。

### 查看与核对

```bash
abra profile                     # 查看环境基础模板默认规格
abra run -f run.toml --dry-run   # 仅在无敏感信息的样例上直接查看输出
abra profile --run <run-id>      # 查看本次实验实际生效的 resources
```

`--dry-run` 核对本地配置合并，不能验证服务端的资源范围和后端能力。提交后用 `abra profile --run <run-id> --json` 核对 `resources`，容器的 `--memory` 等内层限制单独核验。

在 `eval-pre` 回读 [Task-36 的历史 Run](../abra-experiments/task-36-abralite-general/evidence.json) 时，DinD 模板返回了 `ephemeralStorageGiB=50`，Local 模板只返回 CPU 和内存。未返回的字段记为未观测，默认容量只用于预算。

## 3\. 注意事项

- **临时盘为共享空间。** `ephemeralStorageGiB` 由容器可写层、`/tmp`、`HOME`（`/workspace/home`）、实例自身容器镜像（以 `abranext` 为例约 7 至 8 GiB）及 DinD 镜像层共享。默认 `15` GiB 约剩 6\.6 GiB 可写，DinD 默认 `50` GiB 约剩 40 GiB，拉取大镜像按需调大至 `100` 至 `256`。

- **大文件写入工作目录。** 数据集、权重与交付物优先写入 `/workspace/work`（会话存储独立 100 GiB 配额），不占临时盘。

- **严格校验。** 平台对 `--config` 的大小限制为 64 KiB，顶层仅允许 `agentConfig`、`resources`、`dind`，`resources` 下仅允许上表 3 个键；拼写错误、越界或对 `fc` 后端传入 `ephemeralStorageGiB` 会直接报错。
