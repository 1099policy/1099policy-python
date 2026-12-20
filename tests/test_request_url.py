"""Requests never leave api_base's host (Notion #520)."""

import json
import unittest
from unittest import mock

import ten99policy
from ten99policy import error
from ten99policy.api_requestor import APIRequestor, _absolute_url
from ten99policy.api_resources.list_object import ListObject

API_BASE = "https://api.1099policy.com"
DUMMY_KEY = "sk_test_dummy_not_a_real_key"


class TestAbsoluteUrl(unittest.TestCase):
    def test_accepts_paths(self):
        self.assertEqual(
            _absolute_url(API_BASE, "/api/v1/contractors"),
            "https://api.1099policy.com/api/v1/contractors",
        )
        self.assertEqual(
            _absolute_url("http://localhost:5000", "/api/v1/x?a=b"),
            "http://localhost:5000/api/v1/x?a=b",
        )
        self.assertEqual(
            _absolute_url("https://api.1099policy.com:443", "/@attacker.invalid/x"),
            "https://api.1099policy.com:443/@attacker.invalid/x",
        )

    def test_rejects_anything_that_is_not_a_single_slash_path(self):
        for url in (
            ".attacker.invalid/x",
            "@attacker.invalid/x",
            "//attacker.invalid/x",
            "/\\attacker.invalid/x",
            ":8443/x",
            "https://attacker.invalid/x",
            "https://api.1099policy.com/x",
            "",
            None,
        ):
            with self.subTest(url=url):
                with self.assertRaises(error.APIError):
                    _absolute_url(API_BASE, url)

    def test_host_check_backs_up_the_path_check(self):
        # A path that starts with one "/" can't change the host today; the
        # second check is there in case that ever stops being true.
        with mock.patch(
            "ten99policy.api_requestor.urlsplit",
            side_effect=[
                mock.Mock(scheme="https", hostname="api.1099policy.com", port=None),
                mock.Mock(scheme="https", hostname="attacker.invalid", port=None),
            ],
        ):
            with self.assertRaises(error.APIError):
                _absolute_url(API_BASE, "/x")

    def test_port_and_scheme_must_match(self):
        def split(final):
            return mock.patch(
                "ten99policy.api_requestor.urlsplit",
                side_effect=[
                    mock.Mock(scheme="https", hostname="api.1099policy.com", port=None),
                    final,
                ],
            )

        # 443 is https's default, so it counts as the same port.
        with split(mock.Mock(scheme="HTTPS", hostname="api.1099policy.com", port=443)):
            _absolute_url(API_BASE, "/x")
        for final in (
            mock.Mock(scheme="https", hostname="api.1099policy.com", port=8443),
            mock.Mock(scheme="http", hostname="api.1099policy.com", port=None),
        ):
            with self.subTest(final=final), split(final):
                with self.assertRaises(error.APIError):
                    _absolute_url(API_BASE, "/x")


class TestListObjectPagination(unittest.TestCase):
    def setUp(self):
        saved = {
            name: getattr(ten99policy, name)
            for name in ("api_key", "api_base", "default_http_client")
        }
        self.addCleanup(lambda: [setattr(ten99policy, k, v) for k, v in saved.items()])
        ten99policy.api_key = DUMMY_KEY
        ten99policy.api_base = API_BASE
        self.client = mock.Mock()
        self.client.name = "mock"
        self.client.request_with_retries.return_value = (
            json.dumps({"object": "list", "data": []}),
            200,
            {},
        )
        ten99policy.default_http_client = self.client

    def _list_object(self, url):
        values = {"object": "list", "data": [{"id": "cn_1"}], "has_more": True}
        if url is not None:
            values["url"] = url
        return ListObject.construct_from(values, DUMMY_KEY)

    def test_hostile_or_missing_url_raises_before_sending(self):
        for url in (
            ".attacker.invalid/x",
            "@attacker.invalid/x",
            "//attacker.invalid/x",
            None,
        ):
            for call in (
                lambda lo: lo.list(),
                lambda lo: lo.next_page(),
                lambda lo: lo.create(name="x"),
                lambda lo: lo.retrieve("cn_1"),
            ):
                with self.subTest(url=url):
                    lo = self._list_object(url)
                    lo._retrieve_params = {}
                    with self.assertRaises(error.APIError):
                        call(lo)
                    self.client.request_with_retries.assert_not_called()

    def test_path_url_still_works(self):
        lo = self._list_object("/api/v1/contractors")
        lo._retrieve_params = {}
        lo.next_page()
        method, url, headers, _ = self.client.request_with_retries.call_args.args
        self.assertEqual(method, "get")
        self.assertTrue(
            url.startswith("https://api.1099policy.com/api/v1/contractors?"), url
        )
        self.assertEqual(headers["Authorization"], "Bearer %s" % DUMMY_KEY)


class TestRequestorUsesTheCheck(unittest.TestCase):
    def test_request_raw_refuses_before_calling_the_client(self):
        client = mock.Mock()
        client.name = "mock"
        requestor = APIRequestor(key=DUMMY_KEY, client=client, api_base=API_BASE)
        with self.assertRaises(error.APIError):
            requestor.request_raw("get", ".attacker.invalid/exfil")
        client.request_with_retries.assert_not_called()


if __name__ == "__main__":
    unittest.main()
