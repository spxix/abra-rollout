# Kimi-K3.1-Pro H20 部署与启停

2026 年 12 月 2 日在阿里云 PAI EAS 乌兰察布工作空间 `282471` 的 `tmp_1102` 配额完成单副本验收。北京时间 18:49，四台八卡 H20 上的模型经 HTTPS 鉴权网关对 `3 + 4` 返回 `7`，HTTP 200，结束原因为 `stop`。18:51 回读确认服务已停，节点实例和配额工作负载均为 0，32 张卡已释放。[验收与停服回执](../abra-experiments/kimi-k31-pro-pai/receipt.json)

日常使用直接启动已保留的服务 `kimi_k31_pro_wndai_h20_v03`，服务 ID 为 `eas-m-6d76204wxsxndzs220`，配置版本为 3。本次从提交该配置到收到首个正确回答约 9 分 40 秒。停服后已通过 EAS 的 `StartService --DryRun true` 重启预检。

## 启动已保留的服务

以下命令在 Bash 中执行。当前开发机已保存阿里云 CLI 3.5.4 的本机入口，在同一 shell 执行下行即可使用工作区的 `wndai` 身份。其他机器使用已登录且有权管理该服务的 `aliyun`。

```bash
export PATH="$HOME/.cache/abra-rollout/pai-cli-3.5.4/bin:$PATH"
```

先确认至少有 4 台空闲整机、32 张空闲卡。空闲卡数为 `total - used`。本服务调度优先级为 1，关闭公共资源弹性溢出。

```bash
export PAI_REGION=cn-wulanchabu
export K31_SERVICE=kimi_k31_pro_wndai_h20_v03
eas() { aliyun eas "$@" --region "$PAI_REGION" --ClusterId "$PAI_REGION" --ServiceName "$K31_SERVICE"; }

aliyun paistudio GetQuota --region "$PAI_REGION" --QuotaId quota1ppipsbxyz2 \
  --Verbose true --cli-query 'QuotaDetails.{total:AllocatableQuota.GPU,used:AllocatedQuota.GPU,empty_nodes:NodeStatistics.EmptyNodeNum}'
eas DescribeService --cli-query '{uid:ServiceUid,status:Status,ready:RunningInstance}'
```

确认服务 ID 与上文相符且状态为 `Stopped` 后启动。若 CLI 超时，先查状态，确需重试时复用本次的 `K31_START_TOKEN`。

```bash
K31_START_TOKEN=$(python3 -c 'import uuid; print(uuid.uuid4())')
eas StartService --ClientToken "$K31_START_TOKEN"
eas ListServiceInstances --cli-query 'Instances[].{pod:InstanceName,node:HostName,gpu:Gpu,state:Status,restarts:RestartCount}'
eas DescribeService --cli-query '{status:Status,ready:RunningInstance,message:Message}'
```

一个副本包含四个节点实例，编号为 rank 0 至 3，网关将请求交给 rank 0。加载权重期间可重复执行后两条查询。排查启动时，将上一步返回的实例名传给 `eas DescribeServiceLog --InstanceName "$POD" --PageSize 50`。服务就绪后执行推理验收。

## 推理验收

使用 Python 3 和 `requests`，沿用上述环境变量与 CLI 身份。脚本从 EAS 读取该服务的网关地址与令牌，仅输出模型列表和推理结果。此发布版对外提供模型名 `kimi-k3.1-pro`。

```bash
python3 - <<'PY'
import json
import os
import subprocess
import requests

region = os.environ["PAI_REGION"]
name = os.environ["K31_SERVICE"]
service = json.loads(subprocess.check_output([
    "aliyun", "eas", "DescribeService", "--region", region,
    "--ClusterId", region, "--ServiceName", name,
]))
assert service["Status"] == "Running" and service["RunningInstance"] >= 1
url = service["InternetEndpoint"].replace("http://", "https://", 1).rstrip("/")
client = requests.Session()
client.trust_env = False
client.headers["Authorization"] = service["AccessToken"]
models = client.get(url + "/v1/models", timeout=30, allow_redirects=False)
models.raise_for_status()
print([m["id"] for m in models.json()["data"]])
reply = client.post(url + "/v1/chat/completions", timeout=120, allow_redirects=False, json={
    "model": "kimi-k3.1-pro",
    "messages": [{"role": "user", "content": "What is 3 + 4? Reply with only the digit."}],
    "temperature": 0,
    "max_tokens": 256,
})
reply.raise_for_status()
data = reply.json()
choice = data["choices"][0]
print(reply.status_code, data["model"], choice["message"]["content"], choice["finish_reason"])
assert data["model"] == "kimi-k3.1-pro"
assert choice["message"]["content"].strip() == "7" and choice["finish_reason"] == "stop"
PY
```

## 停服与资源核销

```bash
K31_STOP_TOKEN=$(python3 -c 'import uuid; print(uuid.uuid4())')
eas StopService --ClientToken "$K31_STOP_TOKEN"
eas DescribeService --cli-query '{uid:ServiceUid,status:Status,ready:RunningInstance}'
eas ListServiceInstances --cli-query 'TotalCount'
aliyun paistudio ListQuotaWorkloads --QuotaId quota1ppipsbxyz2 --region "$PAI_REGION" \
  --PageSize 100 --cli-query "Workloads[?WorkloadId=='eas-m-6d76204wxsxndzs220'].{id:WorkloadId,gpu:ScheduledResource.GPU}"
```

等到服务为 `Stopped`、运行副本与节点实例均为 0，且配额中没有该服务的调度记录。若配额工作负载超过 100 条，翻页查完。EAS 保留服务配置，下一次仍可使用 `StartService`。

## 固定版本与重建

| 项目 | 本次配置 |
|---|---|
| 引擎 | `spxix/sglang` 的 `release/k3.1/v0.3`，提交 `77a0bcd1e15bd2aca15c51c368e6e2bc935ed870` |
| 发布包 | `k3.1-v0.3-h20.tar.gz`，SHA-256 为 `ace1057529804d28886c663bf4ea5b88d446d8a6d2d856baac6f21929e533306` |
| 权重 | `moonshotai/Kimi-K3.1-Pro@d9e99b0792a5e93b78ea9bea62a68167e36ddd9e`，由 CPFS 只读挂载 |
| 运行形状 | `metadata.instance=1`、`unit.size=4`、每节点 8 GPU。TP32、EP32、DCP16、FP8 KV、最大运行请求 56、服务端口 10002 |

已校验的发布包保存在服务配置所列的工作空间私有 OSS 路径，启停直接复用该对象。四个节点共用 CPFS 工作目录，分别校验启动脚本、源码包与权重版本，设置 `RANK` 和 `MASTER_ADDR` 后运行原版 `serve-h20.sh`。服务配置固定了镜像摘要、权重只读挂载、每节点 64 GiB 共享内存、运行目录和鉴权网关。

Humming 会为推理算子写入编译缓存。本次由零 GPU 的 CPU 作业一次性将发布方的种子缓存复制到服务专属 CPFS 目录。各节点通过本地符号链接，将原版脚本要求的路径指向这份可写副本。后续启动直接复用。若从空目录恢复，先在已挂载乌兰察布 CPFS 的 CPU 环境运行缓存预置脚本，并确认目标目录中已有 `.seed-complete` 后再分配 GPU。若 worker 在权重加载后退出，检查共享运行目录的 `log/worker-<rank>.log`。本次只读缓存曾在四个节点均触发 `OSError: [Errno 30] Read-only file system`。[缓存预置脚本](../abra-experiments/kimi-k31-pro-pai/prepare-cache.sh)

[官方发布包](https://github.com/spxix/sglang/releases/tag/k3.1-v0.3)及[本次服务配置](../abra-experiments/kimi-k31-pro-pai/service.json)可用于重建。

若服务已删除，可在工作区根目录从保留配置重建。先用 `ListServices` 核对同名服务不存在，再复核上文容量。每次新建前记下 UUID。提交状态不明时先按服务名查询，重试使用同一 UUID。

```bash
K31_CREATE_TOKEN=$(python3 -c 'import uuid; print(uuid.uuid4())')
aliyun eas CreateService --WorkspaceId 282471 --region "$PAI_REGION" \
  --ClientToken "$K31_CREATE_TOKEN" --body-file abra-experiments/kimi-k31-pro-pai/service.json
```

重建会分配新的服务 ID，后续核销使用新 ID。4 副本的资源需求为 16 台整机、128 张 H20，本次只验收单副本。
