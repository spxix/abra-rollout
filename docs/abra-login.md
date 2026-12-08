# Abra CLI 登录与网络说明

## 1. 正常使用（IP 已在白名单）

当前网段已由管理员加入白名单，直接登录即可，无需代理：

```bash
abra login https://eval-pre.simplexfoundry.com rollout-01@pre.internal.simplex.co
```

按提示输入密码完成登录（会话保存在 `~/.config/spx-lab-orchestrator/session.json`），后续直接执行 `abra`、`abra profile` 等命令即可。

## 2. 异常处理（IP 不在白名单）

如果换了机器或网段未加白，登录会报：

```text
POST api/v1/auth/login: 403 non-BFF response: RBAC: access denied
```

这是前置 `istio-envoy` 网关按来源 IP 拦截了请求，有两种处理方式：

- **推荐（找管理员加白）**：查出当前机器直连出口 IP，发给管理员加入对应环境的白名单：
  ```bash
  curl -s --noproxy '*' --max-time 5 -4 ipv4.ip.sb
  ```
- **临时绕过（走已加白的代理出口）**：`abra` 基于 Node.js 原生 `fetch()`，默认不读取 `HTTPS_PROXY`，走代理时**必须同时加上 `NODE_USE_ENV_PROXY=1`**（仅 `proxyon` 不生效）：
  ```bash
  # 单次走代理
  NODE_USE_ENV_PROXY=1 HTTPS_PROXY=http://127.0.0.1:7897 abra login https://eval-pre.simplexfoundry.com pre@simplex.test

  # 或终端已 proxyon 时
  NODE_USE_ENV_PROXY=1 abra profile
  ```
