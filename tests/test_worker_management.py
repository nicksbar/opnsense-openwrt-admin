"""Synthetic full transport gates; never initialize production state."""
import importlib.util
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src/opnsense/scripts/OPNsense/OpenWrtAdmin'))
import worker_management as m


class ManagementTests(unittest.TestCase):
    def request(self, method='GET', path='/v1/status', payload=None):
        return dict(version=1, method=method, path=path, payload=payload)

    def test_all_routes(self):
        for method, paths in m.ROUTES.items():
            for path in paths:
                m.validate(self.request(method, path, {} if method == 'POST' else None))

    def test_route_rejection(self):
        for req in [self.request(path='/etc/passwd'), self.request(path='http://localhost/v1/status'),
                    self.request(path='/v1/status?bad=1'), self.request(path='/v1/status#bad'),
                    self.request('DELETE'), self.request(payload={}),
                    self.request('POST', '/v1/policy', []),
                    self.request(path='/v1/config-sync-job?job_id=a&job_id=b'),
                    dict(self.request(), version=True), dict(self.request(), command='id')]:
            with self.assertRaises(ValueError):
                m.validate(req)

    def test_frames_and_deadline(self):
        for raw in [b'{}\n{}\n', b'[]\n', b'{"a":1,"a":2}\n', b'x' * 101]:
            a,b=socket.socketpair()
            with a,b:
                a.sendall(raw)
                a.shutdown(socket.SHUT_WR)
                with self.assertRaises(ValueError): m.receive(b, 100, time.monotonic()+1)
        a,b=socket.socketpair()
        with a,b:
            with self.assertRaises((TimeoutError, OSError)): m.receive(b, 100, time.monotonic()+.01)
        with self.assertRaises(ValueError): m.frame({'x':'x'*100},10)

    def test_socket_roundtrip_concurrency_cleanup(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(m,'check_directory'), mock.patch.object(m,'SOCKET',Path(d)/'sock'):
            server=m.Server(lambda req: {'ok':True,'status':200,'body':{'status':'ok'},'timed_out':False,'error':None})
            thread=threading.Thread(target=server.serve_forever);thread.start()
            try:
                # query checks ownership separately; tests execute as current uid.
                with socket.socket(socket.AF_UNIX) as c:
                    c.connect(str(m.SOCKET)); c.sendall(m.frame(self.request(),m.MAX_REQUEST))
                    self.assertTrue(m.receive(c,m.MAX_RESPONSE,time.monotonic()+2)['ok'])
                self.assertEqual(m.SOCKET.stat().st_mode & 0o777,0o600)
            finally:
                server.shutdown();thread.join();server.server_close()
            self.assertFalse(m.SOCKET.exists())

    def test_spool_consumed_once_and_symlinks_rejected(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(m,'SPOOL',Path(d)), mock.patch.object(m.pwd,'getpwnam',return_value=type('User',(),{'pw_uid':os.getuid()})()):
            p=Path(d)/('a'*32); p.write_text(json.dumps(self.request()));p.chmod(0o600)
            self.assertEqual(m.take_request('a'*32),self.request())
            with self.assertRaises(FileNotFoundError): m.take_request('a'*32)
            p.symlink_to('/etc/passwd')
            with self.assertRaises(OSError): m.take_request('a'*32)
            for id in ('../bad','a'*33,'--poll',''):
                with self.assertRaises(ValueError): m.take_request(id)

    def test_production_has_no_tcp_binding_or_php_fallback(self):
        broker=(ROOT/'src/opnsense/scripts/OPNsense/OpenWrtAdmin/broker.py').read_text()
        main=broker[broker.index('def main():'):]
        self.assertNotIn('BrokerHTTPServer(',main)
        php=(ROOT/'src/opnsense/mvc/app/library/OPNsense/OpenWrtAdmin/BrokerClient.php').read_text()
        self.assertNotIn('curl_',php);self.assertNotIn('http://',php)
        self.assertIn("'openwrtadmin management', [$id]",php)

    def test_release_health_uses_private_transport(self):
        sys.path.insert(0,str(ROOT/'scripts'))
        import transaction
        value={'ok':True,'body':{'status':'ok'}}
        with mock.patch.object(transaction.subprocess,'run',return_value=type('Result',(),{'stdout':json.dumps(value)})()) as run:
            self.assertEqual(transaction.LiveService().status(),value['body'])
            self.assertIn('--status',run.call_args.args[0])
        with mock.patch.object(transaction.subprocess,'run',return_value=type('Result',(),{'stdout':'{"ok":false}'})()):
            with self.assertRaises(ValueError): transaction.LiveService().status()
