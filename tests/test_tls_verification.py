"""The SDK must refuse a server whose certificate it can't verify (Notion #518).

These tests start a real HTTPS server on 127.0.0.1 with a self-signed
certificate made by the openssl command line tool, and point the SDK at it.
"""

import http.server
import os
import shutil
import ssl
import subprocess
import tempfile
import threading
import unittest
import warnings
from unittest import mock

import ten99policy
from ten99policy import error
from ten99policy.http_client import RequestsClient

try:
    import requests
except ImportError:
    requests = None

try:
    import pycurl
except ImportError:
    pycurl = None


DUMMY_KEY = "sk_test_dummy_not_a_real_key"


class _RecordingHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.seen_authorization.append(self.headers.get("Authorization"))
        body = b'{"id": "cn_1", "object": "contractor"}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@unittest.skipIf(requests is None, "requests not available")
@unittest.skipIf(shutil.which("openssl") is None, "openssl not available")
class TestSelfSignedCertificate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.mkdtemp()
        cert = os.path.join(cls.tmpdir, "cert.pem")
        key = os.path.join(cls.tmpdir, "key.pem")
        subprocess.run(
            [
                "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                "-keyout", key, "-out", cert, "-days", "1",
                "-subj", "/CN=127.0.0.1",
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        cls.server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), _RecordingHandler
        )
        cls.server.seen_authorization = []
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
        cls.server.socket = context.wrap_socket(
            cls.server.socket, server_side=True
        )
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.api_base = "https://127.0.0.1:%d" % cls.server.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        shutil.rmtree(cls.tmpdir, ignore_errors=True)

    def setUp(self):
        self.server.seen_authorization.clear()
        saved = {
            name: getattr(ten99policy, name)
            for name in ("api_key", "api_base", "verify_ssl_certs", "default_http_client")
        }
        self.addCleanup(lambda: [setattr(ten99policy, k, v) for k, v in saved.items()])
        ten99policy.api_key = DUMMY_KEY
        ten99policy.api_base = self.api_base
        # Build the client from the module settings, as a customer's first
        # call would.
        ten99policy.default_http_client = None

    def _retrieve(self):
        return ten99policy.Contractors.retrieve("cn_1")

    def test_verification_is_on_by_default(self):
        self.assertIs(ten99policy.verify_ssl_certs, True)

    def test_default_settings_reject_self_signed_certificate(self):
        # verify_ssl_certs is left at the module default here.
        with self.assertRaises(error.APIConnectionError) as ctx:
            self._retrieve()
        self.assertIn("Could not verify Ten99Policy's SSL certificate", str(ctx.exception))
        self.assertFalse(ctx.exception.should_retry)
        self.assertEqual(self.server.seen_authorization, [])

    def test_verify_true_rejects_self_signed_certificate(self):
        ten99policy.verify_ssl_certs = True
        with self.assertRaises(error.APIConnectionError):
            self._retrieve()
        self.assertEqual(self.server.seen_authorization, [])

    def test_verify_false_still_connects(self):
        ten99policy.verify_ssl_certs = False
        with warnings.catch_warnings():
            # urllib3 warns about every unverified request; that's expected.
            warnings.simplefilter("ignore")
            contractor = self._retrieve()
        self.assertEqual(contractor["id"], "cn_1")
        self.assertEqual(self.server.seen_authorization, ["Bearer %s" % DUMMY_KEY])

    def test_requests_client_passes_the_setting(self):
        session = mock.Mock()
        session.request.return_value = mock.Mock(status_code=200, content=b"{}", headers={})
        for setting in (True, False):
            client = RequestsClient(verify_ssl_certs=setting, session=session)
            client.request("get", "https://example.invalid", {})
            self.assertIs(session.request.call_args.kwargs["verify"], setting)

    def test_requests_client_passes_a_ca_bundle_path(self):
        session = mock.Mock()
        session.request.return_value = mock.Mock(status_code=200, content=b"{}", headers={})
        client = RequestsClient(verify_ssl_certs="/etc/ssl/proxy-ca.pem", session=session)
        client.request("get", "https://example.invalid", {})
        self.assertEqual(
            session.request.call_args.kwargs["verify"], "/etc/ssl/proxy-ca.pem"
        )


@unittest.skipIf(pycurl is None, "pycurl not available")
class TestPycurlVerification(unittest.TestCase):
    def _setopts(self, verify):
        from ten99policy.http_client import PycurlClient

        with mock.patch("ten99policy.http_client.pycurl.Curl") as curl_class:
            curl = curl_class.return_value
            curl.getinfo.return_value = 200
            client = PycurlClient(verify_ssl_certs=verify)
            client._request_internal("get", "https://example.invalid", {}, None, False)
            return curl.setopt.call_args_list

    def test_verifies_peer_and_host_by_default(self):
        calls = self._setopts(True)
        self.assertIn(mock.call(pycurl.SSL_VERIFYPEER, 1), calls)
        self.assertIn(mock.call(pycurl.SSL_VERIFYHOST, 2), calls)

    def test_verify_false_turns_both_off(self):
        calls = self._setopts(False)
        self.assertIn(mock.call(pycurl.SSL_VERIFYPEER, 0), calls)
        self.assertIn(mock.call(pycurl.SSL_VERIFYHOST, 0), calls)


if __name__ == "__main__":
    unittest.main()
