# Task-36 接入验收

仅使用自造算术、图文、记忆和工具样本。[结果](../../abra-tasks/task-36-abralite-general/report.md)与[新版验收证据](c3532280db/evidence.json)按提交和 Run ID 定位。原始投影、模型输出和摘要留在对应 owner 的受限会话。脚本只用于接入验收，不参与正式任务派发。

## 本机复现

从 `abra-rollout` 根目录执行，使用 [general-rollout 环境](../../general-rollout/README.md#环境和材料)的 Python 3.12、已初始化的训练工具子模块，以及同级 `AbraLite` 的干净工作树、Node 和锁定依赖。工作树须与待验提交一致。Lite 测试还使用 Python SDK、CLI 和 jq。本次在开发机使用两个独立的 Python 环境。下列命令按本机路径复现。

```bash
T="$PWD/abra-experiments/task-36-abralite-general"
SHA=$(git -C ../AbraLite rev-parse HEAD)
R=$PWD
export PATH="$R/.local/task36-jq/bin:$PATH"
(cd ../AbraLite && npm run typecheck && npm run lint && npm test)
(cd ../AbraLite && PYTHONPATH=packages/python "$R/.local/task36-py/bin/python" -m pytest -q tests)
export PATH="$R/.local/general-rollout/omni/py312/bin:$PATH"
export PYTHONPATH="$R/.local/omni/main-extra:$HOME/.cache/abra-coding-eval/venv/lib/python3.12/site-packages"
(cd general-rollout && python -B -m unittest discover -s tests)
(cd general-rollout && PYTHONPATH=.:tests "$HOME/.cache/abra-coding-eval/venv/bin/python" -B -m unittest fc_contracts)
python -B "$T/check.py"
```

[check.py](check.py) 启动实际 ACP 进程，在测试进程中替换 Docker 传输，用回环 HTTP 服务捕获发出的请求。按父子会话逐个对照完整请求和顺序，核对结构筛选、OCC 格式转换、目标覆盖和回读。可在末尾指定单个场景，如 `dialogue`、`compact`、`fold` 或 `guard`。

运行 `python -B "$T/check.py" --pi` 核验 General 默认提示词。工具场景用回环服务模拟 Carbon 和另一模型 ID，核对流式思考、回传和费用。工具、压缩、折叠和时间提醒四个场景使用模拟的项目 `AGENTS.md`，核对记忆与项目说明的顺序、只读子会话权限、Bash 超时说明和恢复后的提示词。可在 `--pi` 后指定其中的场景。旧版冻结构建沿用不带 `--pi` 的自定义提示词用例。

单独复查历史工具图片时运行 `python -B "$T/check.py" tool_image image_budget`。两组均用 `read` 读取 9 张自造 PNG，关闭摘要压缩，只切换 Microcompact。脚本在关闭会话后读取 JSONL，用 [K3 锁定资产](../../general-rollout/training/tokenizer.json)核验分段和监督区间。需本机已有对应资产、uv 离线可用的 Python 3.11 和 Pillow 11.3.0。

对照组应通过 OCC 回读。折叠组应只在第 10 次请求前切段，并检出首段以工具反馈结束。核对分段与[首版证据](evidence.json)中的 `tool_image_replay`。原生 `read` 会额外返回图片说明，工具文本与请求摘要相应变化，`targets_and_images` 每对数字依次为该段新增监督目标数和图片数。会话 ID、编辑目标 ID 及 JSONL 摘要随运行变化。临时会话随检查结束释放。

## eval-pre 验收与回读

新版本验收会真实消耗资源。先核对 [eval-pre 身份](../../docs/abra-login.md)、全账号在途、额度、默认模板 revision 与 [accept.py](accept.py) 中的控制服务。沿用已验收的公共内层镜像，不创建模板。以下命令只用于授权的接入任务。

```bash
python -B "$T/accept.py" build "$SHA"
python -B "$T/cases.py" "$SHA" local
python -B "$T/cases.py" "$SHA" isolation --pi --cross-uid
python -B "$T/cases.py" "$SHA" context --cross-uid
python -B "$T/cases.py" "$SHA" spill
python -B "$T/verify.py" "$SHA" local isolation context spill
```

构建对照核验默认模式、回答、镜像与 OCI 标签。构建通过后，四个样本各占一个槽位，可并发。每次提交前按目录加锁，冻结输入和带 UUID 的回执。原目录重入按回执查询，状态不明先查原 UUID。只复查已有结果时直接运行 [verify.py](verify.py)，需要本机冻结回执、分析机读权限和锁定的 K3 资产。回读只产生摘要，OCC 临时分段写入内存文件系统并在校验后释放。

隔离用例省略自定义系统提示和工具列表，核对通用身份、默认四工具、Bash 超时覆盖、长行预览与 65 MiB 文件分页。长上下文用例保留自定义系统提示，检查压缩后记忆与落盘全文。仅落盘用例关闭记忆，核验自定义系统提示与落盘文件末行。三项均比对实际探针和指定作答用户。

复查历史版本时沿用各自冻结输入。[`a01a058`](a01a0588fd/evidence.json) 的三项用例不带 `--cross-uid`，隔离用例使用 `--pi`，无 `spill` 用例。2026-12-28 的 Local 使用 `f5471bf3865948d6bd9f9d6e883176a8e3386c32`，两项 DinD 使用 `eb3fd812e5328b5016725fd8948f62ab79bb9513`，隔离用例未加 `--pi`。

## 上游同步

1. 在 Lite 仓库用 `git fetch origin rollout-bio-kd --tags` 更新引用。记录旧基线、新标签解引用后的提交、上游分支和已验收 general SHA。用 `git merge-base --is-ancestor` 和 `git rev-list --left-right --count` 检查分叉及标签关系。
2. 分别用 `git diff --name-only` 比较旧基线到新标签、旧基线到已验收 general。逐项复核交集，以及配置默认值、Pi 事件与日志、工具权限、压缩、镜像布局和请求转换的行为变化。已有等价实现时移除本方对应差异。
3. 获准升级后在独立候选上集成标签。重跑上述离线检查，再按受影响的链路验收。固定通过的完整 SHA、镜像摘要与构建回执摘要。升级失败仍使用上次通过的版本，历史批次、在途配置与原始会话保持冻结。
