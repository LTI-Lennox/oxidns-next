# SPDX-License-Identifier: GPL-3.0-or-later
import unittest
from unittest.mock import AsyncMock, patch

from server import Change, Filters, api, config_document, config_get, config_preview


class ConfigTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.data = {
            "version": "original",
            "content": """# keep this comment
log:
  level: info
storage:
  redis:
    url: redis://user:password@localhost/0
plugins:
  - tag: example
    type: forward
    args:
      headers:
        Authorization: Bearer secret
""",
        }
        self.request = AsyncMock(return_value=self.data)
        mock_api = patch.object(api, "request", self.request)
        mock_api.start()
        self.addCleanup(mock_api.stop)

    async def test_preview_does_not_expose_or_overwrite_secrets(self):
        original = await config_get()
        self.assertNotIn("password", str(original))
        self.assertNotIn("Bearer secret", str(original))
        self.request.side_effect = [self.data, {"ok": True}]
        preview = await config_preview(
            "original",
            [
                Change(op="replace", path="/log/level", value="debug"),
                Change(
                    op="add", path="/plugins/-", value={"tag": "new", "type": "cache"}
                ),
                Change(op="remove", path="/plugins/0"),
            ],
        )
        self.assertEqual(preview["config"]["log"]["level"], "debug")
        self.assertEqual(
            preview["config"]["plugins"], [{"tag": "new", "type": "cache"}]
        )
        self.assertNotIn("password", str(preview))
        self.assertEqual(self.request.call_args.args, ("config/validate", "POST"))
        yaml = self.request.call_args.kwargs["body"]["content"]
        self.assertIn("redis://user:password@localhost/0", yaml)
        self.assertIn("# keep this comment", yaml)

    async def test_stale_version_and_invalid_path(self):
        change = Change(op="remove", path="/plugins/9")
        with self.assertRaisesRegex(ValueError, "Config changed"):
            await config_document([change], "stale")
        with self.assertRaisesRegex(ValueError, "Invalid change"):
            await config_document([change], "original")
        self.assertTrue(
            all(call.args == ("config",) for call in self.request.call_args_list)
        )

    def test_query_recorder_rcode(self):
        params = Filters(rcode="NXDOMAIN", qname_exact="example.test").params()
        self.assertEqual(
            params, {"rcode": "Non-Existent Domain", "qname_exact": "example.test"}
        )
