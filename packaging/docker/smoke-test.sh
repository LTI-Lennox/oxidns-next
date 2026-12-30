#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail
image=${1:?image required}
config=$(mktemp)
dns="oxidns-smoke-$$"
cleanup() {
    if (( $? != 0 )); then
        docker logs "$dns" || true
    fi
    docker rm -f "$dns" >/dev/null
    rm -f "$config"
}
trap cleanup EXIT

# Exercise a package directory containing webui/ and a private sibling file.
cat > "$config" <<'YAML'
api:
  http:
    listen: ":9199"
    auth:
      type: accounts
      database: ./smoke-auth.sqlite
      bootstrap_token: smoke-test-bootstrap-token
    webui:
      root: "."
plugins:
  - tag: main_sequence
    type: sequence
    args:
      - exec: reject 3
  - tag: udp
    type: udp_server
    args:
      entry: main_sequence
      listen: "127.0.0.1:5335"
YAML
docker run -d --name "$dns" -v "$config:/etc/oxidns-next/config.yaml:ro"     -e OXIDNS_DNS_PORT=5335 "$image"
if smoke_output="$(docker exec -i "$dns" /opt/oxidns-mcp/.venv/bin/python - 2>&1 <<'PY'
import asyncio
import re
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


async def check():
    async with httpx.AsyncClient(
        base_url="http://127.0.0.1:9199",
        transport=httpx.AsyncHTTPTransport(retries=6),
    ) as web:
        home = (await web.get("/")).raise_for_status().content
        assert home == (await web.get("/webui")).content
        assert home != (await web.get("/settings")).raise_for_status().content
        assert b"main_sequence" not in (await web.get("/config.yaml")).content
        script = re.search(rb'src="(/_next/[^"]+\.js)"', home)[1].decode()
        assert "javascript" in (await web.get(script)).headers["content-type"]
        assert (await web.get("/api/mcp/settings")).status_code == 401
        assert (await web.get("/api/config", headers={"Authorization": "Bearer " + "0" * 64})).status_code == 401
        login = (await web.post(
            "/api/auth/bootstrap", json={
                "username": "smoke",
                "password": "smoke-test-password",
                "token": "smoke-test-bootstrap-token",
            }
        )).raise_for_status().json()
        endpoint = "/api/mcp/settings"
        for attempt in range(40):
            response = await web.get(endpoint)
            if response.status_code != 502:
                break
            await asyncio.sleep(0.25)
        assert response.is_success, (response.status_code, response.text)
        settings = response.json()
        assert not settings["has_admin_token"] and not settings["enabled"]
        values = {k: settings[k] for k in ("enabled", "write", "dns_ip", "dns_port")}
        values.update(
            new_admin_token="a" * 64,
            public_origin="http://test.local:9200",
            write=True,
        )
        assert (await web.put(endpoint, json=values)).status_code == 403
        response = await web.put(endpoint, json=values, headers={"X-CSRF-Token": login["csrf_token"]})
        assert response.raise_for_status().json()["has_admin_token"]
        assert "a" * 64 not in response.text and "smoke-test-password" not in response.text

    url = "http://127.0.0.1:9200"
    async with httpx.AsyncClient(base_url=url, transport=httpx.AsyncHTTPTransport(retries=5)) as client:
        assert (await client.post("/mcp")).status_code == 401
        assert (await client.get("/settings", headers={"Authorization": "Bearer test-admin"})).status_code == 401
        admin = {"Authorization": "Bearer " + "a" * 64}
        settings = (await client.get("/settings", headers=admin)).raise_for_status().json()
        assert settings["dns_port"] == 5335 and settings["write"]
        values = {k: settings[k] for k in ("enabled", "write", "dns_ip", "dns_port")}
        values.update(enabled=False, new_token="b" * 64)
        (await client.put("/settings", headers=admin, json=values)).raise_for_status()
        client.headers["Authorization"] = "Bearer test-user"
        assert (await client.post("/mcp")).status_code == 401
        client.headers["Authorization"] = "Bearer " + "b" * 64
        client.headers["Host"] = "test.local:9200"
        assert (await client.post("/mcp")).status_code == 403
        del values["new_token"]
        values["enabled"] = True
        (await client.put("/settings", headers=admin, json=values)).raise_for_status()
        assert (await client.get("/settings")).status_code == 401
        async with streamable_http_client(url + "/mcp", http_client=client) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                status = await session.call_tool("server_status")
                assert not status.isError, status
                for tool in ("runtime_logs", "config_get"):
                    result = await session.call_tool(tool)
                    assert not result.isError, result
                assert "config_apply" in {tool.name for tool in (await session.list_tools()).tools}
                values["write"] = False
                (await client.put("/settings", headers=admin, json=values)).raise_for_status()
                assert (await session.call_tool("config_apply")).isError
                result = await session.call_tool("dns_lookup", {"name": "test.invalid"})
                assert not result.isError and "NXDOMAIN" in result.content[0].text, result


asyncio.run(check())
PY
)"; then
    printf '%s\n' "$smoke_output"
else
    printf '%s\n' "$smoke_output"
    if [[ "${GITHUB_ACTIONS:-}" == true ]]; then
        escaped=${smoke_output//%/%25}
        printf '::error::%s\n' "${escaped//$'\n'/'%0A'}"
    fi
    exit 1
fi
docker exec "$dns" python -c 'from urllib.request import urlopen; urlopen("http://127.0.0.1:9199/")'
