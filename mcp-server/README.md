# OxiDNS Next MCP

这个 stdio 服务由 MCP 客户端在本地启动。它通过管理 API 连接 OxiDNS Next，使用单独指定的 DNS 监听地址发起解析测试。已在完整版本 v0.3.1 上验证。需要启用管理 API，历史查询和追踪还需要在入口序列最前面配置 `query_recorder`。

## 接入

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
