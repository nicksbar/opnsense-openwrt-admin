"""Offline HTTP handler tests: no listener, APs, services or credentials."""
import io
from email.message import Message
from unittest import TestCase, mock
from test_broker import load_broker_module


class BrokerBoundaryTests(TestCase):
    def setUp(self):
        self.module = load_broker_module()
        self.handler = object.__new__(self.module.BrokerHandler)
        self.handler.headers = Message()
        self.handler.headers['Host'] = '127.0.0.1:9783'
        self.handler.headers['Content-Type'] = 'application/json'
        self.handler.rfile = io.BytesIO(b'{}')
        self.handler.path = '/v1/poll-now'
        self.handler._send = mock.Mock()
        self.module.STATE = mock.Mock()

    def reject(self, code, method='POST'):
        getattr(self.handler, 'do_' + method)()
        self.assertEqual(self.handler._send.call_args.args[0], code)
        self.assertEqual(self.module.STATE.mock_calls, [])
        self.assertEqual(self.handler.rfile.tell(), 0)

    def test_internal_php_request_allowed(self):
        self.handler.do_POST()
        self.module.STATE.trigger_poll.assert_called_once_with()
        self.assertEqual(self.handler._send.call_args.args[0], 200)

    def test_browser_origins_rejected_including_null(self):
        for origin in ('https://example.invalid', 'null', 'http://localhost:9783', ''):
            with self.subTest(origin=origin):
                self.handler.headers['Origin'] = origin
                self.reject(403)
                del self.handler.headers['Origin']

    def test_browser_fetch_metadata_rejected(self):
        for name in ('Sec-Fetch-Site', 'Sec-Fetch-Mode', 'Sec-Fetch-Dest'):
            self.handler.headers[name] = 'same-origin'
            self.reject(403)
            del self.handler.headers[name]

    def test_host_rebinding_missing_and_duplicate_rejected(self):
        for host in ('example.invalid:9783', '127.0.0.1:80', None):
            del self.handler.headers['Host']
            if host is not None:
                self.handler.headers['Host'] = host
            self.reject(403, 'GET')
        self.handler.headers['Host'] = '127.0.0.1:9783'
        self.handler.headers['Host'] = '127.0.0.1:9783'
        self.reject(403)

    def test_simple_form_and_missing_content_type_rejected(self):
        for value in ('text/plain', 'application/x-www-form-urlencoded', 'multipart/form-data', None):
            del self.handler.headers['Content-Type']
            if value is not None:
                self.handler.headers['Content-Type'] = value
            self.reject(415)

    def test_ambiguous_framing_rejected_before_body_read(self):
        for value in ('-1', 'invalid', '+2', '２'):
            self.handler.headers['Content-Length'] = value
            self.reject(400)
            del self.handler.headers['Content-Length']
        self.handler.headers['Transfer-Encoding'] = 'chunked'
        self.reject(400)
        del self.handler.headers['Transfer-Encoding']
        self.handler.headers['Content-Length'] = '2'
        self.handler.headers['Content-Length'] = '2'
        self.reject(400)

    def test_poll_now_obeys_body_limit(self):
        self.handler.headers['Content-Length'] = '1048577'
        self.reject(413)

    def test_internal_status_read_allowed(self):
        self.handler.path = '/v1/status'
        self.handler.do_GET()
        self.module.STATE.status_payload.assert_called_once_with()
