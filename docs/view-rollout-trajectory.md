# 在 AgenticFS 查看 Abra rollout 的回答和轨迹

## 我的分析机

| 项目 | 值 |
|---|---|
| SSH 命令 | `ssh wndai@106.14.5.245` |
| SSH 密码文件 | `/SPXvePFS/users/wndai/abra-rollout/.private/analysis-ssh.key`（受限目录，权限 `0600`） |
| rollout 环境 | `eval-pre`，账号见[登录说明](abra-login.md) |
| Sessions 位置 | 分析机 `~/MOUNTS.txt` 中环境标为 `eval-pre` 的授权 Sessions 目录 |

SSH 出现密码提示时读取上述受限密钥文件中的密码（自动化脚本通过 `SSH_ASKPASS` 读取该文件，不在仓库或终端回显明文）。首次在 eval-pre 提交后，存储随会话创建，再由维护者把对应账号的 Space 挂到这台分析机。可用 Run ID、Session ID 和登录账号定位。挂载就绪后，下面的命令会从清单里找到实际路径。

## 快速查看一个 v2 rollout 的全部回答

在**已按[登录说明](abra-login.md)登录 eval-pre 的本机终端**粘贴下面整段，输入本次 Run ID 和受限密钥文件中的 SSH 密码。忘了 Run ID 时用 `abra list` 查看最近 50 条，或用 `abra list --all` 查看全部保留记录。`abra result` 会等待仍在运行的任务完成，只想看进度时用 `abra status "$run_id"`。

```bash
set -o pipefail
read -r -p 'Abra Run ID: ' run_id
read_answers=$(cat <<'REMOTE'
roots=$(awk '$1 == "Environment:" {env=$2}
             $1 == "Sessions:" && env == "eval-pre" {sub(/^Sessions:[[:space:]]*/, ""); print}' "$HOME/MOUNTS.txt") || exit 1
if [ -z "$roots" ]; then
  echo '分析机尚无 eval-pre Sessions 挂载。可在提交机运行 abra result 查看 Session ID，交给挂载维护者。' >&2
  exit 1
fi
jq -r '.[] | [.id, .sample, .state, (.sessionId // "-"), (.taskId // "-")] | @tsv' |
while IFS="$(printf '\t')" read -r case_id sample state sid task; do
  printf '\n%s  sample=%s  state=%s  session=%s  task=%s\n' "$case_id" "$sample" "$state" "$sid" "$task"
  session_dir=$(printf '%s\n' "$roots" | while IFS= read -r root; do
    if [ -d "$root/$sid" ]; then printf '%s\n' "${root%/}/$sid"; fi
  done)
  if [ -z "$session_dir" ] || [ ! -d "$session_dir" ]; then
    echo '未在已授权的 eval-pre 挂载中找到唯一对应的会话目录'
    continue
  fi
  printf '归档目录 %s\n' "$session_dir"
  set -- "$session_dir"/.puck/journal/*.jsonl
  if [ ! -f "$1" ]; then
    echo '当前挂载下未找到这个 session 的 Puck journal'
    continue
  fi
  jq -n --arg task "$task" '
    [inputs | select(.event.runId == $task and .event.type == "answer")]
    | max_by(.localSeq)
    | if . == null then {status: "未找到 answer 事件"} else .event.data end
  ' "$@"
done
REMOTE
)
abra result "$run_id" | ssh wndai@106.14.5.245 "$read_answers"
```

每组输出对应一个 case 的一个 sample。Puck 的 `answer` 事件中，`status: "ready"` 的 `text` 是平台实际发出的回答。命令按该 sample 的 `taskId` 匹配事件，同一 Session 有多次请求也能区分。对于 `abra-cli 0.1.14`，v2 的 `abra result` 提供状态、统计和标识；用返回的 `run_…` 查 `abra task` 或 `abra events` 可能得到 404。

## 按 case 看完整轨迹

先用 `ssh wndai@106.14.5.245` 登录。在**分析机终端**粘贴上一节打印的完整归档目录和 `task` 值。这里的 `task` 是单个 sample 的 Puck 执行 ID。

```bash
read -r -p 'eval-pre 归档目录（上一节输出的完整路径）: ' session_dir
read -r -p 'Puck Task ID (run_...): ' task
exec_dir="$session_dir"  # Puck 会话顶层布局
ls -la "$session_dir"

# 平台实际发出的全部事件，按序号排列，保留事件时间、文本、结束原因和统计
jq -nc --arg task "$task" '
  [inputs | select(.event.runId == $task)] | sort_by(.localSeq)[]
' "$session_dir"/.puck/journal/*.jsonl
```

要还原平台事件之间发生了什么，再看同一执行的主会话、改写记录和产物。下面的命令适用于 Puck 的会话顶层布局；遇到 `.attempts/` 时，按下一节先设好 `exec_dir`。

```bash
# 主会话原始消息、模型回复、工具调用和工具返回。仅显示这一请求到下一请求之前的记录。
for log in "$exec_dir"/state/*.jsonl; do
  [ -f "$log" ] || continue
  jq -nc --arg task "$task" '
    foreach inputs as $r (false;
      if $r.customType == "runner_request_start" then $r.data.id == $task else . end;
      if . then $r else empty end)
  ' "$log"
done

# 启用了回答改写时，查看本任务各次改写及检查结果
fork_dir="$exec_dir/state/final-answer-forks/$task"
if [ -d "$fork_dir" ]; then
  find "$fork_dir" -maxdepth 1 -type f -name '*.jsonl' -exec \
    jq -c 'select(.customType == "rewrite-attempt" or .customType == "filter_passed" or .customType == "filter_failed")
           | {timestamp, event: .customType, attempt: .data.attempt,
              text: (.data.text // .data.result.content)}' {} +
fi

# 该执行写出的交付文件
if [ -d "$exec_dir/work/outputs" ]; then
  find "$exec_dir/work/outputs" -type f -print
fi
```

主会话的 `message.role == "assistant"` 记录模型原始回复，`filter_passed.data.text` 记录通过检查的改写文本。两者都可能和 Puck 的 `answer` 不同。对齐时间线时，Pi 使用 `timestamp`，Puck 使用 `event.time`，末尾的 `Z` 表示 UTC。改写分支会复制主会话历史，合并时按 Pi 条目的 `id` 去重。上面的主会话命令从请求开始读；要看模型选择等会话初始化记录，直接打开对应的 `state/*.jsonl`。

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
| 有 `run.completed` 但没读到回答 | 展开该 task 的全部 Puck 事件，检查有无 `answer`、其状态及结束原因。文件型结果另查 `work/outputs/`。 |
| `Read-only file system` 或文件在变化 | `/mnt/agenticfs/` 是在线只读视图，运行中的日志仍会增长。将分析结果写到持久的 SSH 用户 home，需要复现时保留任务结束后的快照。 |
| `Permission denied` 或 `whoami` 报 UID 无映射 | 重新登录并核对授权路径。仍失败时，把环境、ID、路径、报错和时间交给管理员核对账号或挂载。 |

分析机上可先用 `command -v jq rg python3` 核对工具。临时文件放 `/tmp`，长期脚本、虚拟环境和分析结果放 `~`；长任务可用 `tmux` 保持。分析机升级或重建后，以当前账号说明和挂载清单为准。

## 核验工具返回进入下一轮模型请求

从同一个 case/sample 的平台行读取 `stats.model.calls/errors` 与 `stats.tools.calls/errors`。在该 Session 的 Pi journal 中，按 `runner_request_start.data.id` 定位本次 Task，将 assistant 的 `toolCall.id` 与后续 `toolResult.toolCallId` 配对。检查后续 assistant 消息成功结束，并使用只在该工具返回中出现的值。可独立重算的随机数摘要适合作为定向验收。最后按相同 Task 取 Puck 的最后一条 `answer`，核对状态为 `ready` 及其正文。

模型档位可对照 Run profile 与 Pi 消息的 `thinkingLevel`。思考历史回传另查模型级 compat、前轮 thinking 块标识、后续响应及错误数。Pi journal 记录的是会话消息。报告中应说明是否取得了实际 HTTP 请求体；只需保留模型、档位、调用 ID、公开工具返回及核验结果。[Task 1 归档读取与多轮核验](../abra-experiments/task-1-easy-bench/run.py)
