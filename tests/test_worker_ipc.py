"""Synthetic Unix IPC only: no production broker, TCP, config.xml or APs."""
import contextlib
import importlib.util
import io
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
SCRIPTS = ROOT / 'src/opnsense/scripts/OPNsense/OpenWrtAdmin'
spec = importlib.util.spec_from_file_location('worker_ipc', SCRIPTS / 'worker_ipc.py')
ipc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ipc)


class WorkerProtocolTests(unittest.TestCase):
    def test_status_projection_excludes_private_fields(self):
        result = ipc.dispatch({'version': 1, 'action': 'status'}, lambda: {
            'status': 'ok', 'poll_running': False, 'secret': 'never-export',
            'last_poll_summary': {'address': '192.0.2.10'}})
        self.assertEqual(result, {'version': 1, 'ok': True,
                                 'data': {'status': 'ok', 'poll_running': False}})
        self.assertEqual(ipc.validate_reply(result), result)

    def test_request_allowlist(self):
        provider = mock.Mock()
        for request in ({}, {'version': True, 'action': 'status'},
                        {'version': 2, 'action': 'status'},
                        {'version': 1, 'action': 'policy'},
                        {'version': 1, 'action': 'status', 'path': '/tmp/x'}):
            with self.subTest(request=request), self.assertRaises(ipc.ProtocolError):
                ipc.dispatch(request, provider)
        provider.assert_not_called()

    def test_invalid_status_provider(self):
        for source in (None, {}, {'status': 'ok', 'poll_running': 1}):
            with self.assertRaises(ipc.ProtocolError):
                ipc.dispatch({'version': 1, 'action': 'status'}, lambda: source)

    def test_decode_rejects_invalid_duplicate_and_nonobject(self):
        for raw in (b'[]', b'null', b'\xff', b'{', b'{"a":1,"a":2}'):
            with self.assertRaises(ipc.ProtocolError):
                ipc.decode(raw)

    def test_size_and_nonfinite_serialization(self):
        for value in ({'x': 'x' * ipc.MAX_FRAME}, {'x': float('nan')}):
            with self.assertRaises(ipc.ProtocolError):
                ipc.encode(value)

    def test_reply_validation(self):
        for reply in ({}, {'version': True, 'ok': False, 'error': 'unavailable'},
                      {'version': 1, 'ok': False, 'error': 'private exception'},
                      {'version': 1, 'ok': True, 'data': {}},
                      {'version': 1, 'ok': False, 'error': 'unavailable', 'extra': 1}):
            with self.assertRaises(ipc.ProtocolError):
                ipc.validate_reply(reply)

    def test_frames_reject_truncated_oversized_and_batched(self):
        for raw in (b'{}', b'x' * (ipc.MAX_FRAME + 1), b'{}\n{}\n', b'{}\nx'):
            left, right = socket.socketpair()
            with left, right:
                right.sendall(raw)
                right.shutdown(socket.SHUT_WR)
                with self.assertRaises(ipc.ProtocolError):
                    ipc.receive(left, time.monotonic() + 1)

    def test_absolute_deadline(self):
        left, right = socket.socketpair()
        with left, right, self.assertRaises(TimeoutError):
            ipc.receive(left, time.monotonic() + 0.02)

    def test_fragmented_frame(self):
        left, right = socket.socketpair()
        with left, right:
            right.sendall(b'{"version":1}\n')
            self.assertEqual(ipc.receive(left, time.monotonic() + 1), {'version': 1})


class SocketFixtureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'worker.sock'
        # /tmp is deliberately not an accepted production socket ancestor.
        # Exercise real fixture sockets separately from path-policy tests.
        self.guard = mock.patch.object(ipc, 'check_directory')
        self.guard.start()
        self.addCleanup(self.guard.stop)

    def test_real_private_socket_status_and_cleanup(self):
        with ipc.StatusServer(self.path, lambda: {'status': 'ok', 'poll_running': True}) as server:
            thread = threading.Thread(target=server.handle_request)
            thread.start()
            try:
                self.assertTrue(ipc.query_status(self.path, uid=os.getuid())['data']['poll_running'])
                self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
            finally:
                thread.join(3)
            self.assertFalse(thread.is_alive())
        self.assertFalse(self.path.exists())

    def test_existing_regular_file_or_symlink_not_removed(self):
        self.path.write_text('preserve')
        with self.assertRaises(FileExistsError):
            ipc.StatusServer(self.path, lambda: {})
        self.assertEqual(self.path.read_text(), 'preserve')
        self.path.unlink()
        self.path.symlink_to(Path(self.tmp.name) / 'missing')
        with self.assertRaises(FileExistsError):
            ipc.StatusServer(self.path, lambda: {})
        self.assertTrue(self.path.is_symlink())

    def test_client_rejects_nonsocket_or_wrong_mode(self):
        self.path.write_text('not a socket')
        with self.assertRaises(PermissionError):
            ipc.query_status(self.path, uid=os.getuid())
        self.path.unlink()
        with ipc.StatusServer(self.path, lambda: {}) as server:
            os.chmod(self.path, 0o666)
            with self.assertRaises(PermissionError):
                ipc.query_status(self.path, uid=os.getuid())

    def test_no_socket_means_no_fallback(self):
        with self.assertRaises(FileNotFoundError):
            ipc.query_status(self.path)

    def test_cleanup_preserves_replacement_file(self):
        server = ipc.StatusServer(self.path, lambda: {})
        self.path.unlink()
        self.path.write_text('replacement')
        server.server_close()
        self.assertEqual(self.path.read_text(), 'replacement')

    def test_provider_exception_not_disclosed(self):
        def provider():
            raise RuntimeError('secret never-export')
        with ipc.StatusServer(self.path, provider) as server:
            thread = threading.Thread(target=server.handle_request)
            thread.start()
            try:
                self.assertEqual(ipc.query_status(self.path, uid=os.getuid()),
                                 {'version': 1, 'ok': False, 'error': 'unavailable'})
            finally:
                thread.join(3)


class PathAndBridgeTests(unittest.TestCase):
    def test_world_writable_directory_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            os.chmod(directory, 0o777)
            with self.assertRaises(PermissionError):
                ipc.check_directory(Path(directory) / 'worker.sock', os.getuid())

    def test_private_directory_mode_owner_symlink_and_ancestors(self):
        from types import SimpleNamespace
        import stat
        directory = SimpleNamespace(st_mode=stat.S_IFDIR | 0o700, st_uid=0)
        bad = [SimpleNamespace(st_mode=stat.S_IFLNK | 0o700, st_uid=0),
               SimpleNamespace(st_mode=stat.S_IFDIR | 0o700, st_uid=123),
               SimpleNamespace(st_mode=stat.S_IFDIR | 0o777, st_uid=0),
               SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_uid=0)]
        for info in bad:
            with mock.patch.object(Path, 'lstat', return_value=info), \
                 mock.patch.object(Path, 'stat', return_value=info), \
                 self.assertRaises(PermissionError):
                ipc.check_directory('/private/worker.sock', 0)
        with mock.patch.object(Path, 'lstat', return_value=directory), \
             mock.patch.object(Path, 'stat', return_value=directory):
            ipc.check_directory('/private/worker.sock', 0)

    def test_fixed_bridge_rejects_args_and_masks_errors(self):
        with mock.patch.dict(sys.modules, {'worker_ipc': ipc}):
            spec = importlib.util.spec_from_file_location('worker_status', SCRIPTS / 'worker_status.py')
            bridge = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(bridge)
        with mock.patch.object(bridge, 'query_status') as query:
            for args, error in ((['/tmp/socket'], 'invalid_request'), ([], 'unavailable')):
                query.side_effect = RuntimeError('private secret')
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    self.assertEqual(bridge.main(args), 1)
                self.assertEqual(json.loads(output.getvalue()),
                                 {'version': 1, 'ok': False, 'error': error})
            self.assertEqual(query.call_count, 1)

    def test_example_action_fixed_and_not_production(self):
        example = (ROOT / 'examples/configd/actions_openwrtadminipc.conf').read_text()
        self.assertIn('parameters:\n', example)
        self.assertIn('allowed_groups:wheel', example)
        production = (ROOT / 'src/opnsense/service/conf/actions.d/actions_openwrtadmin.conf').read_text()
        self.assertNotIn('worker_status.py', production)
