# Task-38 Abra CLI 与沙箱资源配置同步

本次更新[原生 CLI 指南](../../docs/cli-guide.md)、[沙箱规格](../../docs/resources-config.md)及相关手册和启动样例。仓库 `/SPXvePFS/users/wndai/abra-rollout`，分支 `main`，基线为 `5d1402ad8e454f3948868329aaddcd3b9116e4ec`。

## DinD 临时盘

为保持在途任务使用的提交器和审计代码不变，框架扩展在独立工作区 `/SPXvePFS/users/wndai/abra-rollout/.local/task-38-cli-resources` 从上述基线以分离 HEAD 开发。确认本机调度器已退出、相关平台运行均已结束后，源码提交 `a557ae7970a69c7bb099cc92ebd695c209876525` 已快进合入 `main`。

[配置示例](../../general-rollout/README.md#沙箱资源与提交参数)适用于包含该提交的新批次。单批、跨批和原生多轮在准备时校验全局与分项规格。临时盘可单独配置，超出 15 至 256 GiB、非整数和未知字段会被拒绝。DinD 作答与独立验证共用相同的规格解析，显式容量缺失或不符时归档核验失败。

合入后在 `main` 上复测，84 项离线测试通过。对照基线的 21 组未设盘配置生成的请求逐字节一致。CLI 0.1.21 本地预检覆盖 15、100、256 GiB，未新建云沙箱。仅为新批次配置容量，旧批次按原冻结版本续跑并保留原清单和回执。

## CLI 与样例验收

- 在用户目录安装 `@spxix/abra-cli` 0.1.21，保留在途调度器使用的 0.1.14 和冻结源码。按[框架实际支持的字段](../../general-rollout/README.md#沙箱资源与提交参数)区分原生模板补丁与实验配置。
- [最小样例](../../examples/minimal/run.sh)和受限 DeepSeek 启动器均使用 `--repo abranext`。使用无密钥样例通过本地预检，核对 JSON、TOML、分项覆盖、挂载冲突与缺仓库名拒绝。框架相关 7 项单元测试通过。
- 只读核验 `eval-pre` [Task-36](../../abra-experiments/task-36-abralite-general/evidence.json) 的 DinD Run `b5ca3269-df75-47fb-beb5-d682203ee290` 和 Local Run `e3c52123-6a71-48ae-9290-442465540303`。前者回读 50 GiB 临时盘，后者未返回该字段。未提交新 Run。
