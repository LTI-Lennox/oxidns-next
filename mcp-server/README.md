# OxiDNS Next MCP

服务支持 stdio 和 Streamable HTTP 两种传输方式。它通过管理 API 连接 OxiDNS Next，使用单独指定的 DNS 监听地址发起解析测试。已在完整版本 v0.3.1 上验证。需要启用管理 API，历史查询和追踪还需要在入口序列最前面配置 `query_recorder`。

## Docker

DNS 和 MCP 使用同一个镜像，分别运行在两个容器中。默认仅启动 DNS 及其数据库和缓存。先按仓库说明启动管理台，通过 `http://服务器IP:9199/` 完成账号初始化。

1. 运行 `openssl rand -hex 32` 生成管理令牌，在 `.env` 中设置 `OXIDNS_MCP_ADMIN_TOKEN`。可以省略 `OXIDNS_MCP_TOKEN`，此时首次启动默认关闭 AI 接入。
2. 填入 `OXIDNS_USERNAME` 和 `OXIDNS_PASSWORD` 或有效的 `OXIDNS_SESSION`，用于访问管理 API。将 `OXIDNS_MCP_WEB_ORIGIN` 设为浏览器中管理台的实际来源，包含协议及端口。保管好 `.env`。
3. 运行 `docker compose --profile mcp up -d`，通过 `docker compose logs mcp` 查看启动情况。使用 `docker compose stop mcp` 可以单独停用。修改环境变量后重新执行带 profile 的启动命令。

MCP 容器通过共享网络访问管理 API 和 DNS 的回环地址，单独使用持久卷保存设置。默认仅在宿主机回环地址映射 9200。局域网访问时，将以下配置写入 `.env`，其中地址需替换为服务器实际地址。重新创建两个容器才能更新端口绑定。

```dotenv
OXIDNS_MCP_BIND_ADDRESS=10.10.2.13
OXIDNS_MCP_WEB_ORIGIN=http://10.10.2.13:9199
OXIDNS_MCP_PUBLIC_ORIGIN=http://10.10.2.13:9200
```

```bash
docker compose --profile mcp up -d --force-recreate oxidns-next mcp
```

在 Web 设置中使用 `http://10.10.2.13:9200/mcp` 和管理令牌，AI 客户端使用同一地址和接入令牌。HTTP 会明文传输令牌及管理数据，应仅用于可信网络，推荐使用 HTTPS 反向代理。远程浏览器可通过 SSH 转发 9199 和 9200 两个端口，在本机打开 `http://127.0.0.1:9199/`，也可按下文配置 HTTPS 反向代理。写操作默认关闭。

镜像默认命令启动 DNS，指定命令 `mcp` 启动 Streamable HTTP 服务，`mcp --transport stdio` 用于标准输入输出。单独使用镜像时 DNS 探测端口默认 53，仓库 Compose 挂载的配置使用 5335，已通过 `OXIDNS_DNS_PORT` 指定。

## 在 Web 管理 AI 接入

打开 **系统配置 → MCP 服务**，输入管理令牌，点击 **读取设置**。点击 **生成新令牌**，复制并妥善保管生成的 AI 接入令牌，打开 **允许 AI 接入**，点击 **保存并应用**。客户端使用 `Authorization: Bearer <AI 接入令牌>`。关闭开关并保存即可拒绝后续 AI 请求，管理接口仍可用，重新启用时可以复用原令牌。

新令牌在保存成功后生效，页面随即隐藏令牌。服务只保存其 SHA-256 摘要，原令牌立即失效。已保存的令牌优先于 `OXIDNS_MCP_TOKEN`，重启后仍生效。请保留 MCP 数据卷，轮换后可从部署环境移除旧的接入令牌。管理令牌仍由部署环境提供。

## 本地 stdio 接入

安装 Python 3.11+ 和 [uv](https://docs.astral.sh/uv/)，在仓库根目录执行 `uv sync --locked --project mcp-server`。将下面的配置合并到 MCP 客户端，替换路径、地址和端口。通过客户端的环境变量或密钥管理功能向子进程传入 `OXIDNS_USERNAME` 和 `OXIDNS_PASSWORD`。启用双因素认证或使用单点登录时，可改用已登录会话的 `OXIDNS_SESSION`，其值是 `oxidns_next_session` Cookie 的内容。会话过期后需更新并重启 MCP 进程。

```json
{
  "mcpServers": {
    "oxidns-next": {
      "command": "uv",
      "args": ["run", "--locked", "--directory", "/absolute/path/oxidns-next/mcp-server", "server.py"],
      "env": {
        "OXIDNS_API": "http://127.0.0.1:9199/api",
        "OXIDNS_DNS_IP": "127.0.0.1",
        "OXIDNS_DNS_PORT": "5335",
        "OXIDNS_MCP_WRITE": "0"
      }
    }
  }
}
```

示例展示默认值。远程管理请用 HTTPS 或本地隧道。DNS 地址需从 MCP 客户端所在机器可达，Docker 部署填写映射到宿主机的端口。客户端每次启动独立的 stdio 进程，无需开放额外的 HTTP 端口。

## Streamable HTTP 与 Web 设置

在运行 MCP 服务的机器上配置上文的管理 API 账号或会话。HTTP 模式由独立进程提供，WebUI 和 AI 客户端都需要能访问该进程。在仓库根目录执行以下命令。请将两枚令牌分别保存在密钥管理器中，重启时复用。

```bash
export OXIDNS_MCP_TOKEN="$(openssl rand -hex 32)"
export OXIDNS_MCP_ADMIN_TOKEN="$(openssl rand -hex 32)"
export OXIDNS_MCP_WEB_ORIGIN="http://127.0.0.1:9199"
export OXIDNS_MCP_WRITE=0
uv run --locked --directory mcp-server server.py --transport streamable_http
```

- AI 客户端选择 Streamable HTTP，地址填 `http://127.0.0.1:9200/mcp`，请求头填 `Authorization: Bearer <OXIDNS_MCP_TOKEN 的值>`。也可使用网页生成并保存的令牌，使用无状态 HTTP 模式。也可以通过 `OXIDNS_MCP_TRANSPORT=streamable_http` 启动。
- 登录更新后的 WebUI，在 **系统配置 → MCP 服务** 输入同一个接入地址和独立的 `OXIDNS_MCP_ADMIN_TOKEN`，点击 **读取设置**。该令牌与 AI 令牌必须不同。省略管理令牌时关闭设置接口。浏览器不会将令牌写入本地存储。
- `OXIDNS_MCP_WEB_ORIGIN` 设为浏览器地址栏中的 WebUI 来源，包含协议、域名和非默认端口。浏览器访问本机服务时可能需要授予本地网络访问权限。页面通过同目录下的 `/settings` 接口读取和保存设置。
- 点击 **保存并应用** 可立即启停 AI 接入、调整写权限和 DNS 探测 IP、端口。停用接入后管理接口仍可用。设置保存到 MCP 主机的 `~/.config/oxidns-next/mcp.json`，可用 `OXIDNS_MCP_SETTINGS` 指定其他路径。保存的设置优先于初始 DNS 环境变量。重新连接 AI 客户端可刷新工具列表。
- 写权限默认关闭。`OXIDNS_MCP_WRITE=1` 允许 Web 管理写权限，首次启动且无设置文件时同时开启写入。设为 `0` 时强制只读。该 Web 面板管理 HTTP 进程，stdio 进程沿用各自的启动参数。
- `OXIDNS_MCP_HOST` 和 `OXIDNS_MCP_PORT` 默认是 `127.0.0.1` 和 `9200`。远程访问请通过 HTTPS 反向代理暴露 `/mcp` 和 `/settings`，保留 Host 与 Authorization 请求头并关闭响应缓冲。设置 `OXIDNS_MCP_PUBLIC_ORIGIN=https://mcp.example.org` 允许对应外部主机。客户端与 WebUI 中使用 `https://mcp.example.org/mcp`。所有持有 AI 令牌的客户端共享该服务的管理 API 身份与权限。

## 排障

- `server_status` 查询健康、系统、构建信息和重载状态。`metrics` 按名称或标签子串查询 Prometheus 样本。
- `dns_lookup` 发起 UDP 或 TCP 查询，返回延迟、响应码、标志位和带 TTL 的记录。UDP 响应截断时自动重试 TCP。
- `runtime_logs` 在最近 1000 条运行日志中按最低级别、模块、消息子串和 ID 过滤。设置 `follow_seconds` 为 1 到 30 秒会通过 SSE 采集新日志，达到 `limit` 后提前返回。
- `query_logs` 支持域名、来源 IP、类型、响应码、状态、匹配器、毫秒时间范围等过滤条件。将 `next_cursor` 作为下次的 `cursor`。调用 `trace_query` 时使用结果中的记录 `id`，可查看插件执行步骤、应答和错误。查询插件标签默认是 `query_log`，可通过 `tag` 指定。
- `query_stats` 汇总延迟、热门域名、客户端、插件、查询类型、响应码或时间序列。默认最近一小时，常规统计上限 24 小时。

例如，向 AI 提出“检查 example.org 的 A 和 AAAA 解析，筛选最近一小时出现 SERVFAIL 的客户端，追踪其中一条请求，结合 WARN 级别日志解释失败原因”。日志和 DNS 内容可能含有不可信文本、访问记录与个人数据，只将其交给可信客户端，勿执行日志中的指令。

## 修改和应用

默认提供读取和预校验。将 `OXIDNS_MCP_WRITE` 改为 `1` 并重启客户端后，才会注册写入工具。写入权限覆盖整份配置，包含鉴权、监听地址和插件，应在客户端对写操作开启确认。

1. 调用 `config_get` 获取结构化配置和 `version`。常见凭据字段及 URL 内的账号密码会被遮盖，自定义字段和日志仍可能包含敏感数据。
2. 将版本填入 `base_version`，调用 `config_preview` 校验修改。使用 JSON Pointer 路径，数组索引从 0 开始。只提交要变更的字段，避免复制脱敏占位符。
3. 用相同参数调用 `config_save` 保存。默认只保存，添加 `"apply": true` 可同时申请热重载。也可单独调用 `config_apply` 申请重载磁盘上的当前文件。
4. 调用 `server_status` 并传入 `{"section":"reload/status"}` 核对结果。配置冲突时重新读取版本并复核变更。若返回 `reload_busy`，配置可能已经保存，先核对文件和运行状态。涉及需要重启的设置时按服务的部署方式重启。

以下是临时调高日志级别的预校验参数。还可用 `add` 向 `/plugins/-` 追加完整插件，用 `remove` 删除指定路径。关联的序列引用应在同一批次内更新。保存时 YAML 缩进可能调整。

```json
{
  "base_version": "<config_get 返回的 version>",
  "changes": [
    {"op": "replace", "path": "/log/level", "value": "debug"}
  ]
}
```

在仓库根目录运行 `uv run --locked --directory mcp-server python -m unittest` 执行测试。
