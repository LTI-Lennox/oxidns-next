# SPDX-License-Identifier: GPL-3.0-or-later
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import httpx
from http_service import Settings, http_app
from mcp.server.fastmcp import FastMCP


class HttpTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.file = Path(directory.name) / "settings.json"
        env = patch.dict(
            os.environ,
            {
                "OXIDNS_MCP_SETTINGS": str(self.file),
                "OXIDNS_MCP_TOKEN": "test-client",
                "OXIDNS_MCP_ADMIN_TOKEN": "test-admin",
                "OXIDNS_MCP_WEB_ORIGIN": "https://web.example.org",
            },
        )
        env.start()
        self.addCleanup(env.stop)
        self.admin = {"Authorization": "Bearer test-admin"}
        self.client = {"Authorization": "Bearer test-client"}
        self.defaults = Settings(dns_ip="127.0.0.1", dns_port=5335)

    def connect(self, update):
        app = http_app(FastMCP("test"), self.defaults, update)
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:9200"
        )

    async def test_control_access_and_persistence(self):
        update = Mock()
        async with self.connect(update) as client:
            self.assertEqual(
                (await client.get("/settings", headers=self.client)).status_code, 401
            )
            self.assertEqual(
                (await client.post("/mcp", headers=self.admin)).status_code, 401
            )
            self.assertEqual((await client.post("/mcp")).status_code, 401)
            values = self.defaults.model_dump(mode="json")
            values.update(enabled=False, dns_port=53)
            response = await client.put(
                "/settings",
                headers={**self.admin, "Origin": "https://web.example.org"},
                json=values,
            )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(
                response.headers["access-control-allow-origin"],
                "https://web.example.org",
            )
            self.assertEqual(
                (await client.post("/mcp", headers=self.client)).status_code, 403
            )
            self.assertEqual(update.call_args.args[0].dns_port, 53)
            self.assertNotIn("test-admin", self.file.read_text())
        async with self.connect(update) as client:
            self.assertEqual(
                (await client.get("/settings", headers=self.admin)).json(),
                {
                    **values,
                    "can_write": False,
                    "has_token": True,
                    "has_admin_token": True,
                    "public_origin": "",
                },
            )

    async def test_reject_invalid_or_unauthorized_settings(self):
        update = Mock()
        async with self.connect(update) as client:
            values = self.defaults.model_dump(mode="json")
            for fields, status in [
                ({"write": True}, 403),
                ({"dns_port": 65536}, 422),
                ({"dns_ip": "bad"}, 422),
            ]:
                response = await client.put(
                    "/settings", headers=self.admin, json={**values, **fields}
                )
                self.assertEqual(response.status_code, status)
            response = await client.put(
                "/settings",
                headers={**self.admin, "Origin": "https://other.example.org"},
                json=values,
            )
            self.assertEqual(response.status_code, 403)
            update.assert_called_once_with(self.defaults)
            self.assertFalse(self.file.exists())

    async def test_rotate_disable_restart_and_reenable(self):
        values = self.defaults.model_dump(mode="json")
        rotated = {"Authorization": "Bearer " + "a" * 64}
        async with self.connect(Mock()) as client:
            response = await client.put(
                "/settings",
                headers=self.admin,
                json={**values, "enabled": False, "new_token": "a" * 64},
            )
            self.assertTrue(response.json()["has_token"])
            self.assertNotIn("token_hash", response.json())
            self.assertNotIn("a" * 64, self.file.read_text())
            self.assertEqual(
                (await client.post("/mcp", headers=self.client)).status_code, 401
            )
        async with self.connect(Mock()) as client:
            self.assertEqual(
                (await client.post("/mcp", headers=rotated)).status_code, 403
            )
            self.assertEqual(
                (await client.post("/mcp", headers=self.client)).status_code, 401
            )
            result = await client.put("/settings", headers=self.admin, json=values)
            self.assertTrue(result.json()["enabled"])
            self.assertTrue(result.json()["has_token"])

    async def test_admin_only_bootstrap(self):
        os.environ["OXIDNS_MCP_TOKEN"] = ""
        async with self.connect(Mock()) as client:
            result = await client.get("/settings", headers=self.admin)
            self.assertFalse(result.json()["enabled"])
            self.assertFalse(result.json()["has_token"])
            values = self.defaults.model_dump(mode="json")
            result = await client.put("/settings", headers=self.admin, json=values)
            self.assertEqual(result.status_code, 422)
            result = await client.put(
                "/settings", headers=self.admin, json={**values, "new_token": "b" * 64}
            )
            self.assertTrue(result.json()["enabled"])


    async def test_legacy_password_is_removed_from_disk(self):
        data = self.defaults.model_dump(mode="json")
        data.update(management={"username": "old-account", "password": "old-password"})
        self.file.write_text(json.dumps(data))
        async with self.connect(Mock()) as client:
            response = await client.get("/settings", headers=self.admin)
            self.assertEqual(response.status_code, 200)
        self.assertNotIn("management", self.file.read_text())
        self.assertNotIn("old-password", self.file.read_text())
