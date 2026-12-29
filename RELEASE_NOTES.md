# OxiDNS Next v0.3.2

同步的 OxiDNS 上游发布版本为 [v1.7.1](https://github.com/svenshi/oxidns/releases/tag/v1.7.1)。

## 变更

- fix(webui): serve nested exports at root and package a standalone MCP service (`e4089452`)
- feat(mcp): support authenticated Streamable HTTP and WebUI settings (`d9567f73`)
- feat(mcp): add DNS diagnostics, log tracing and validated configuration edits (`4893aa17`)
- ci(release): keep a single Linux x86 workflow (`8fa81587`)
- ci(docker): publish the lastest image alias (`81179844`)
- fix(release): supply documented services in Docker config check (`0bd11cf5`)
- fix(release): verify the generated Debian asset by metadata (`fc898e0b`)
- fix(release): account for bundle names in binary versions (`763f591c`)
- ci(release): publish verified Linux x86 artifacts independently (`954f6d17`)
