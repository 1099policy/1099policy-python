"""Console logging is off by default and masks sensitive fields (Notion #519)."""

import contextlib
import io
import json
import time
import unittest
from unittest import mock

import ten99policy
from ten99policy import util

TAX_ID = "123-45-6789"
SECRET = "whsec_dummy_secret_value"
DUMMY_KEY = "sk_test_dummy_not_a_real_key"


class _FakeClient(object):
    name = "fake"

    def __init__(self, body):
        self.body = body
        self.calls = []

    def request_with_retries(self, method, url, headers, post_data=None):
        self.calls.append((method, url, post_data))
        return self.body, 200, {}


class TestConsoleLogging(unittest.TestCase):
    def setUp(self):
        saved = {
            name: getattr(ten99policy, name)
            for name in ("api_key", "api_base", "log", "default_http_client")
        }
        self.addCleanup(lambda: [setattr(ten99policy, k, v) for k, v in saved.items()])
        ten99policy.api_key = DUMMY_KEY
        ten99policy.api_base = "https://api.1099policy.com"
        # The environment variable is read at import time; keep it out of
        # these tests.
        patcher = mock.patch.object(util, "TEN99POLICY_LOG", None)
        patcher.start()
        self.addCleanup(patcher.stop)

        self.client = _FakeClient(
            json.dumps(
                {
                    "id": "cn_1",
                    "first_name": "Ada",
                    "tax_identification": TAX_ID,
                    "webhook": {"secret": SECRET},
                    "message": "{'password': 'hunter2', 'ok': 1}",
                }
            ).encode("utf-8")
        )
        ten99policy.default_http_client = self.client

    def _create(self):
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            ten99policy.Contractors.create(
                first_name="Ada", tax_identification=TAX_ID, password="hunter2"
            )
        self.assertEqual(len(self.client.calls), 1)
        return stderr.getvalue()

    def test_log_is_off_by_default(self):
        self.assertIsNone(ten99policy.log)

    def test_default_call_prints_nothing(self):
        self.assertEqual(self._create(), "")

    def test_info_prints_no_bodies(self):
        ten99policy.log = "info"
        out = self._create()
        self.assertIn("Request to Ten99Policy api", out)
        self.assertNotIn(TAX_ID, out)
        self.assertNotIn("Ada", out)

    def test_debug_masks_sensitive_fields(self):
        ten99policy.log = "debug"
        out = self._create()
        # Bodies are logged...
        self.assertIn("Post details", out)
        self.assertIn("API response body", out)
        self.assertIn("Ada", out)
        # ...without the sensitive values, and never the API key.
        for value in (TAX_ID, SECRET, "hunter2", DUMMY_KEY):
            self.assertNotIn(value, out)
        self.assertIn(util.REDACTED, out)

    def test_bodies_are_not_masked_when_nothing_would_log_them(self):
        # Masking parses and walks the whole body; skip it unless it's logged.
        with mock.patch.object(util, "redact_for_log") as redact_for_log:
            self._create()
        redact_for_log.assert_not_called()

    def test_logging_handler_gets_masked_bodies_with_console_off(self):
        with self.assertLogs("ten99policy", level="DEBUG") as captured:
            out = self._create()
        self.assertEqual(out, "")
        logged = "\n".join(captured.output)
        self.assertIn("API response body", logged)
        for value in (TAX_ID, SECRET, "hunter2", DUMMY_KEY):
            self.assertNotIn(value, logged)

    def test_sdk_still_sends_the_real_values(self):
        self._create()
        _, _, post_data = self.client.calls[0]
        self.assertEqual(json.loads(post_data)["tax_identification"], TAX_ID)


class TestRedact(unittest.TestCase):
    def test_nested_keys(self):
        data = {
            "tax_identification": TAX_ID,
            "Access_Token": "tok",
            "items": [{"client_secret": "s"}, {"name": "x"}],
            "token": None,
        }
        self.assertEqual(
            util.redact(data),
            {
                "tax_identification": util.REDACTED,
                "Access_Token": util.REDACTED,
                "items": [{"client_secret": util.REDACTED}, {"name": "x"}],
                "token": None,
            },
        )

    def test_does_not_change_its_input(self):
        data = {"secret": "s"}
        util.redact(data)
        self.assertEqual(data, {"secret": "s"})

    def test_free_text(self):
        self.assertEqual(
            util.redact("/api/v1/x?email=a%40b.c&password=hunter2&page=2"),
            "/api/v1/x?email=a%40b.c&password=[REDACTED]&page=2",
        )
        self.assertEqual(
            util.redact("{'tax_identification': '123', \"secret\": \"s\"}"),
            "{'tax_identification': '[REDACTED]', \"secret\": \"[REDACTED]\"}",
        )
        self.assertEqual(util.redact("Invalid token"), "Invalid token")

    def test_sensitive_pair_inside_another_value(self):
        self.assertEqual(
            util.redact("note=password=hunter2 ok"),
            "note=password=[REDACTED] ok",
        )

    def test_long_text_is_masked_quickly(self):
        # The first version's pattern backtracked quadratically: 30 KB of
        # word characters took over ten seconds.
        text = "a" * 300000 + " secret=s " + "b.c-" * 50000
        start = time.time()
        masked = util.redact_for_log(json.dumps({"doc": text}))
        self.assertLess(time.time() - start, 2)
        self.assertIn("secret=[REDACTED]", masked)

    def test_redact_for_log(self):
        self.assertIsNone(util.redact_for_log(None))
        self.assertEqual(
            json.loads(util.redact_for_log(b'{"password": "p", "a": 1}')),
            {"password": util.REDACTED, "a": 1},
        )
        self.assertEqual(util.redact_for_log("not json"), "not json")
        self.assertEqual(
            util.redact_for_log(io.BytesIO(b"{}")), "(streamed body, not logged)"
        )


if __name__ == "__main__":
    unittest.main()
