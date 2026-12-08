# 两个独立评测实验的并发与核销

**2026 年 12 月 5 日在 eval-pre 验证通过。** 两个控制器分别配置 128 个作答槽和 16 个归档判分线程。两组真实 OfficeQA 样例均完成提交、归档、判分和独立核销。上海 FC 另经短测确认 288 个同规格实例可同时存活。[最终回读](verified.json)记录实验身份和资源范围。

工作区和[解压后的独立包](package-tests.log)各通过 25 项测试。命令行检查确认省略判分并发时[默认取 16](check-missing.json)，可[改为 3](check-3.json)，并[拒绝 0](invalid-limit.log)。

## 验证范围

| 检查 | 证据与结论 |
|---|---|
| Abra 双 Run | [前次平台实测](../abra-capacity/README.md)两组各 128，完成初始化后同时就绪 90.724 秒，无模型调用 |
| 控制器并发 | [测试记录](tests.log)包含两个控制器各调度 128 个可派题位、各 16 个模拟归档判分任务同时到达同步点。覆盖配置校验、未知 Run 停派、共享缓存并发准备、额度暂停、回执丢失、核销中断和归属冲突 |
| FC 实例数量 | [两套模板](capacity/receipt.json)来自同一 OfficeQA 正式镜像，每实例 2 vCPU、8 GiB、禁网。先创建[两组各 128](capacity/answers.json)，再各用 16 个线程创建额外实例。[清单](capacity/combined.json)同时列出 288 个 running 实例。额外实例模拟判分占用，未执行 32 份真实补丁测试 |
| 模型链路 | 下表为同一题 office-21、sample 1，每实验分母 1。两边均实发 5 次模型请求、核对 4 次后续回传，零容差和 1% 容差均通过。两次运行独立于正式回归和历史分数 |

| 服务 | Run | 逐题成绩与 Session、Task | 核销 |
|---|---|---|---|
| EAS | e7c0afef-02d0-4dce-8431-ddadec7b64e8 | [1/1](task8-parallel-eas/scores/office-21.json) | [回读](task8-parallel-eas/retirement.json) |
| Infron | e9566c5f-5659-45d2-99a6-b65c26fb5fd0 | [1/1](task8-parallel-infron/scores/office-21.json) | [回读](task8-parallel-infron/retirement.json) |

本次分开验证平台、控制器和实例容量。没有同时发送 256 个长推理请求，没有测出平台硬上限。模型服务吞吐、其他镜像启动时间、模板验收和延迟退出仍可能影响可用容量。

## 跨实验时序与资源清理

以下均为北京时间。[Infron 派发记录](task8-parallel-infron/events.jsonl)在 00:29:28 识别仍在途的 EAS，00:29:30 获平台受理。00:31:39 [EAS 核销检查](task8-parallel-eas/retirement-runs.json)识别尚在途的 Infron，确认无本批模板引用，00:31:42 完成回读。[Infron 创建前快照](task8-parallel-infron/office/templates.json)含 EAS 的两个临时标签。核对 [EAS 归属和删除记录](task8-parallel-eas/office/templates.json)后，Infron 于 00:31:52 独立核销。两套模板和四个临时标签均已回收，原始镜像标签及摘要保留。

FC 压测首次释放有 284 次 HTTP 204、4 次未直接确认。其中 3 个仍存活的实例按批次、模板和槽位核对后[重试释放](capacity/retry.jsonl)。[最终回读](capacity/termination.json)为 288/288 返回 404，无遗留。实例退出后才开始两条模型链路。压测记录不计入模型成绩。
