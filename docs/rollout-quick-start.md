# Rollout 快速开始

如何使用 CLI 运行一组测试用例。自定义模型时，按 [CLI Guide 第 4 节](cli-guide.md)配置 v2 的模型地址、推理档位和采样参数。单模型仅声明一个思考档位时，一份 `models.json` 即可。

## DeepSeek benchmark

在已登录 `eval-pre` 的提交机上使用受限目录中的启动脚本与服务配置。操作说明包含参数、示例和凭据文件格式。[DeepSeek 操作说明](../.private/llm/README.md) · [多轮验收记录](../examples/deepseek/README.md)

**需要**：

- **Node\.js** 22\.9\+（用 `nodejs --version` 来确定）

- **AbraNext** 的仓库访问权限（用于向导内搜索 commit；缺少权限找 @许冬）

- 本项目使用 **eval-pre**，登录命令、账号和网络配置见 [Abra CLI 登录说明](abra-login.md)。

- **可访问Workbench 的网络环境**（Hint：目前就是公司办公室内网）

**运行在**：

建议是你自己的个人电脑上。当然，开发机上也可以。

## 1\. 安装

> 使用 CLI 0.1.14 时，`abra run --cases` 默认使用 v2。若改用 `abra submit` 提交原始 JSON，请显式填写 `"sandbox": "v2"`。[CLI Guide 第 3.5 节](cli-guide.md)



```bash
npm config set @spxix:registry https://npm.simplexfoundry.com/
npm install -g @spxix/abra-cli
abra --help
```

## 2\. 准备用例

创建 `cases.json`，将 `query` 替换为真实问题，保持每条用例的 `id` 唯一：

```json
[
  { "id": "case-1", "query": "计算 1 + 1。" },
  { "id": "case-2", "query": "计算 2 + 2。" }
]
```

```JSON
[
  {
    "id": "case-1",
    "query": "分析上传的 inputs/data.csv",
    "files": [
      { "src": "./data.csv", "dest": "data.csv" }
    ]
  }
]
```

- 会将运行 CLI 的本地电脑的数据集所在目录的 `./data.csv` 放到沙盒的 `/workspace/inputs/data.csv`。

    - **注意**：不要依赖此路径格式。**告诉 Agent 在 ****`inputs/`**** 下即可**，**不要在 prompt 里硬编码 ****`/workspace`**** 前缀**，因为这一部分没有经过讨论，目前也没有确定下来，随时可能改动。

    - **注意**：src 的相对路径是相对于 case\.json 所在的目录，而**不是**运行 `abra` 时终端所在的目录。

## 3\. 打开交互向导

```bash
abra
```

本项目的 BFF 地址为 `https://eval-pre.simplexfoundry.com`，使用[登录说明](abra-login.md)中的账号。

随后按向导操作：

1. **实验模式**：选择 **Rollout — 运行数据集**。

2. **AbraNext commit**：搜索选择提交，或粘贴完整的 40 位 commit SHA。

3. **环境变量 JSON 文件**：没有额外配置时直接回车。

4. **Cases JSON 文件**：输入 `cases.json`的完整路径。

5. **并发数、采样数和超时**：按需填写，或直接回车使用默认值。

首次构建 AbraNext 镜像可能较慢（预计 10\-15 分钟）。提交后，终端会显示 Run ID 和每条用例的进度，完成后输出各次采样的状态、Session ID 和 Task ID。记下 Run ID；关闭终端不会取消后台实验。

后续启动新实验时，再次运行 `abra` 即可。

## 4\. 查看实验进度

执行以下命令，将 `<run-id>` 替换为启动时显示的 Run ID。忘记 ID 时先用 `list` 查找：

```bash
abra list               # 列出最近的实验及 Run ID
abra status <run-id>    # 查看当前阶段和用例完成情况
abra result <run-id>    # 持续显示进度，完成后输出结果
```

关闭终端后，可用 `result` 重新连接同一次实验。

## 5\. 查看用例输出

实验结果中的每条记录对应一次采样，包含用例 ID、采样序号、状态及已创建的 Session / Task ID。v2 按[回答与轨迹查看指南](view-rollout-trajectory.md)读取 eval-pre 的 Puck 回答。v1 可复制其中的 `taskId` 查询：

```bash
abra task <task-id>     # 查看任务状态和输出
abra events <task-id>   # 查看任务事件流
```

需要停止实验时，执行 `abra cancel <run-id>`；客户端会等待资源回收完成。

# 常见问题（遇到问题先看我！）

**Q：访问不了 Workbench，报错 BFF 403**

A：浏览器访问 URL 试试。如果也报错，说明你不在公司内网里，被 IP 白名单拦截了。可以在公司试试；或者如果长期 remote，让 @刘卫平帮忙添加你的公网 IP 到 IP 白名单中。如果不报错，检查一下你的账号密码是否正确，复制的时候前后是否有多余字符。



**Q：启动后卡住了，等了半小时都没反应。**

A：CI 构建有时会因为 GitHub 网络问题卡住，但最多 30 分钟就会自动超时报错退出。请携带 run\-id、session\-id 和 task\-id 问 @许冬。

