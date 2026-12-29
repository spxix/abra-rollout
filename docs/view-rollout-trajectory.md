# 在 AgenticFS 定位与核验 Abra rollout 轨迹

本页用于 `eval-pre` 运行定位和单例异常核验。批量统计只输出计数与摘要。限制访问的题面、参考答案、会话正文、工具参数和原始响应均不得打印。已有入选索引时直接按[正式训练数据交付手册](trajectory-delivery.md)处理，撰写报告时使用[验收汇总](trajectory-report.md)。

## 我的分析机

| 项目 | 值 |
|---|---|
| SSH 命令 | `ssh wndai@106.14.5.245` |
| SSH 密码文件 | `/SPXvePFS/users/wndai/abra-rollout/.private/analysis-ssh.key`（受限目录，权限 `0600`） |
| rollout 环境 | `eval-pre`，账号见[登录说明](abra-login.md) |
| Sessions 位置 | 分析机 `~/MOUNTS.txt` 中环境标为 `eval-pre` 的授权 Sessions 目录 |

SSH 出现密码提示时读取上述受限密钥文件中的密码（自动化脚本通过 `SSH_ASKPASS` 读取该文件，不在仓库或终端回显明文）。首次在 eval-pre 提交后，存储随会话创建，再由维护者把对应账号的 Space 挂到这台分析机。可用 Run ID、Session ID 和登录账号定位。挂载就绪后，下面的命令会从清单里找到实际路径。

## 从 Run 定位单个样本

在已登录 `eval-pre` 的提交机上设置 `run_id`。平台 v2 使用 `abra status "$run_id"` 查看进度。`abra result` 会等待任务结束，按下列方式汇总状态，避免打印答卷和整批题号。仅在排查具体样本时设置 `CASE_ID`、`SAMPLE`，按两个字段同时匹配。

```bash
set -o pipefail
abra result "$run_id" | python3 -c '
import collections, json, os, sys
rows = json.load(sys.stdin)
print(dict(collections.Counter(r.get("state") for r in rows)))
case, sample = os.getenv("CASE_ID"), os.getenv("SAMPLE")
if case and sample:
    row, = (r for r in rows if str(r["id"]) == case and str(r["sample"]) == sample)
    print({k: row.get(k) for k in ("state", "sessionId", "taskId")})
'
```

`sessionId` 用于查会话，`taskId` 对应 Puck 事件的 `event.runId`。同一会话可有多次请求。`abra task` 和 `abra events` 用于交互任务。Rollout 的 `run_…` 返回 404 时，沿用原 Session 和 Task ID 按下文核验。

## 只读查看沙箱文件

[CLI Guide 第 3.6 节](cli-guide.md) 的 `abra fs` 接受 Session ID。定位单个获授权的非敏感产物时，用 `abra fs ls <session-id>` 查看工作区，`--root session` 切到会话目录。用 `abra fs cat` 读 UTF-8 文本，或用 `abra fs get` 下载指定文件。只读 OSS 挂载点会隐藏，直接访问可能返回 `403 path_forbidden`。

完整轨迹和受限输出仍按下文在 AgenticFS 原位核验。核对单题配置时同时检查冻结的 `cases[].env` 和会话证据，`abra profile --run` 只反映共享模板。

## 单次请求的回答与轨迹

在分析机的 `~/MOUNTS.txt` 中核对环境、租户和任务 owner。把 `session_dir` 设为对应 Sessions 根目录下的目标会话绝对路径，`task` 设为上一步的 Task ID。会话顶层布局使用 `exec_dir="$session_dir"`，独立执行布局按下一节映射到 `.attempts/<executionId>/`。

```bash
python3 - "$session_dir" "$exec_dir" "$task" <<'PYTHON'
import collections, json, sys
from pathlib import Path
session, execution, task = sys.argv[1:]
events, roles = collections.Counter(), collections.Counter()
last = None
for path in (Path(session) / ".puck/journal").glob("*.jsonl"):
    with path.open() as stream:
        for line in stream:
            row = json.loads(line)
            event = row.get("event") or {}
            if event.get("runId") != task:
                continue
            events[event["type"]] += 1
            if event["type"] == "answer" and (last is None or row["localSeq"] > last[0]):
                data = event.get("data") or {}
                last = row["localSeq"], data.get("status"), bool((data.get("text") or "").strip())
for path in (Path(execution) / "state").glob("*.jsonl"):
    active = False
    with path.open() as stream:
        for line in stream:
            row = json.loads(line)
            if row.get("customType") == "runner_request_start":
                active = row["data"]["id"] == task
            if active and (row.get("message") or {}).get("role"):
                roles[row["message"]["role"]] += 1
print(dict(events=events, roles=roles, answer_status=last[1] if last else None,
           has_text=last[2] if last else None))
PYTHON
```

按 `localSeq` 取最后一条 `answer`。`ready` 且文本非空表示平台发出了文本。缺少事件与文本为空分开记录，文件型任务另核 `work/outputs/` 中的产物摘要。主会话按 `runner_request_start` 截取本次请求。启用回答改写时，`state/final-answer-forks/<taskId>/` 中的检查结果、原始回复和平台最终回答可能不同，按 Pi 条目 ID 去重，按 UTC 时间核对顺序。这里只统计消息角色，工具配对和监督范围另按交付流程验收。

## 从 Portal、Workbench 或旧版 Sandbox 定位

| 手上的标识 | 如何定位 |
|---|---|
| Abra Run ID | 用 `abra result` 查目标 `id` 和 `sample` 对应的 `sessionId`、`taskId`。Puck journal 中的 `event.runId` 对应这个 `taskId`。 |
| Portal 业务 Task / Session | 从有权查看的任务详情或管理员提供的映射中取得目标业务 Attempt 的 owner、`sandboxSessionId`、`sandboxTaskId`、`sandboxExecutionId`。有重跑时按 attempt 编号和状态选择；页面 public token 或展示编号只用于定位业务记录。 |
| Workbench 业务 Session | 一次业务会话可以有多个请求。请按业务 Session 取得 `runtimeSessionId`，再核对目标请求或历史执行。 |
| Sandbox Session / Execution | `ses_…` 定位用户 Space 内的 `sessions/<sessionId>/`；具有执行目录的布局用 `.attempts/<executionId>/`，其中 executionId 通常以 `exe_` 开头。业务 attemptId、clientSessionId 和 Pod UID 各有独立含义。 |
| v1 Sandbox Task | 已知平台 `task_…` 时，可用 `abra task "$task_id"` 读任务输出，`abra events "$task_id"` 查事件。 |

先在 `~/MOUNTS.txt` 中匹配 **eval-pre、租户和任务 owner**。一个 SSH 账号可以挂载多个 SimpleX Space，应使用包含该 Session ID 的授权目录。只有业务 ID 时，请业务方或管理员提供映射；普通分析账号可以全程通过已有映射和只读挂载查看。

| 授权 Space 内的位置 | 可读内容 |
|---|---|
| `sessions/<ses_…>/.puck/journal/*.jsonl` | Puck v2 的平台事件流。 |
| `sessions/<ses_…>/.attempts/<exe_…>/` | 按执行隔离的布局。用目标 Attempt 映射出的 executionId 设置 `exec_dir="$session_dir/.attempts/$execution_id"`。 |
| 执行目录下的 `inputs/`、`work/`、`work/outputs/` | 准备好的输入、运行时工作文件、已生成的交付文件。 |
| 执行目录下的 `state/`、`home/` | Runner 状态、会话或事件日志、Agent 自己的 home。某些版本另有 `.dag-filter/` 派生数据。 |
| 会话顶层 `.platform/` 或 `work/`、`state/`、`home/` | 前者可包含执行绑定、manifest 和平台元数据。历史布局或 Puck 可把工作目录放在会话顶层；分析特定重跑时优先使用映射指定的执行目录。 |

Agent 运行时看到的 `/workspace/…` 是容器内路径。在分析机上，从授权 Space 的持久目录读取。只在选中的 session 或 execution 里搜索。

## 常见问题

| 现象 | 怎么查 |
|---|---|
| `abra status/result` 对已知 Run 返回 404 | 按[登录说明](abra-login.md)核对 eval-pre 的账号和 Run ID。 |
| 找不到 `ses_…`、`exe_…` 或 journal | 先确认维护者已挂载该 owner 的 eval-pre Space，再核对目标 Attempt 和目录布局。历史执行可能已清理；保留业务记录不代表保留了全部文件。 |
| 有 `run.completed` 但没读到回答 | 按该 task 统计 Puck 事件，检查有无 `answer`、其状态及结束原因。文件型结果另查 `work/outputs/`。 |
| `Read-only file system` 或文件在变化 | `/mnt/agenticfs/` 是在线只读视图，运行中的日志仍会增长。将分析结果写到持久的 SSH 用户 home，需要复现时保留任务结束后的快照。 |
| `Permission denied` 或 `whoami` 报 UID 无映射 | 重新登录并核对授权路径。仍失败时，把环境、ID、路径、报错和时间交给管理员核对账号或挂载。 |

分析机上可先用 `command -v jq rg python3` 核对工具。临时文件放 `/tmp`，长期脚本、虚拟环境和分析结果放 `~`；长任务可用 `tmux` 保持。分析机升级或重建后，以当前账号说明和挂载清单为准。

## 核验工具返回进入下一轮模型请求

从同一个 case/sample 的平台行读取 `stats.model.calls/errors` 与 `stats.tools.calls/errors`。在该 Session 的 Pi journal 中，按 `runner_request_start.data.id` 定位本次 Task，将 assistant 的 `toolCall.id` 与后续 `toolResult.toolCallId` 配对。检查后续 assistant 消息成功结束，并使用只在该工具返回中出现的值。可独立重算的随机数摘要适合作为定向验收。最后按相同 Task 取 Puck 的最后一条 `answer`，核对状态为 `ready`，用摘要核对预期输出。

模型档位可对照 Run profile 与 Pi 消息的 `thinkingLevel`。思考历史回传另查模型级 compat、前轮 thinking 块标识、后续响应及错误数。Pi journal 记录的是会话消息。报告中应说明是否取得了实际 HTTP 请求体；只需保留模型、档位、调用 ID、工具返回摘要及核验结果。[Task 1 归档读取与多轮核验](../abra-experiments/task-1-easy-bench/run.py)
