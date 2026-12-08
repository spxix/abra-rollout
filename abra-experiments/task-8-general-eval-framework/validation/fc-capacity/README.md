# 上海 FC 正式规格短时容量验证

北京时间 2026-12-05 00:11，使用 AutomationBench 正式镜像独立构建禁网模板，每实例 2 vCPU、8 GiB。创建前无在途 Abra Run 和 FC 实例。分段增加至 1、32、128、256、272 个实例，最多 24 个创建请求并发。平台分页清单按批次和唯一实例标识核对 running，达到 256 用时 24.91 秒，达到 272 用时 29.87 秒。全部 272 次首次创建均为 HTTP 201，P50 为 796 毫秒，P95 为 2,130 毫秒。

本次覆盖 128 + 128 作答和额外 16 个同规格实例的短时驻留量。未调用模型、执行正式题、施加持续计算或通过 Abra 派发。其他镜像冷启动、长期吞吐、Abra 并发及跨实验调度仍需分别判断。

- [实际配置与创建前存量](formal/instances-test/receipt.json)、[分段观测](formal/instances-test/waves.json)、[逐次创建](formal/instances-test/instances/)
- [全部实例终止回读](formal/instances-test/termination.json)记录 272 个 HTTP 204 和 272 个 HTTP 404。独立[模板账本](formal/automation/templates.json)及两个临时标签通过[整批核验](formal/retirement-preflight.json)，00:12:18 [回读核销](formal/retirement.json)，当时上海 FC 活跃实例为零。
- 此前内置模板仅创建一例，清单可见性有延迟，已[单独核销](retirement.json)，未计入正式规格结果。local-error 为网络请求前的本地失败记录。
