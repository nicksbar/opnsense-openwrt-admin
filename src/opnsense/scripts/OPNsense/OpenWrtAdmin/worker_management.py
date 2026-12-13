"""Bounded private worker RPC. Only root/configd can reach this socket.

The web process stages JSON in its private spool; configd receives only a random
request identifier, never secrets or commands in argv or configd logs.
"""
import json
import os
from pathlib import Path
import pwd
import re
import socket
import socketserver
import stat
import sys
import threading
import time
from worker_ipc import check_directory, decode

SOCKET = Path('/var/run/openwrtadmin/management.sock')
SPOOL = Path('/var/run/openwrtadmin-requests')
MAX_REQUEST = 1048576
MAX_RESPONSE = 16777216
TIMEOUT = 185
ROUTES = {
    'GET': {'/v1/status', '/v1/routers', '/v1/clients', '/v1/config-sync-job', '/v1/config-backups'},
    'POST': {'/v1/stats', '/v1/poll-now', '/v1/router-actions', '/v1/config-sync', '/v1/config-restore', '/v1/policy'},
}


def frame(value, limit):
    raw = json.dumps(value, allow_nan=False, separators=(',', ':')).encode() + b'\n'
    if len(raw) > limit:
        raise ValueError('Frame exceeds limit')
    return raw


def receive(conn, limit, deadline):
    data = bytearray()
    while len(data) <= limit:
        conn.settimeout(max(0.001, deadline - time.monotonic()))
        if time.monotonic() >= deadline:
            raise TimeoutError('RPC deadline')
        chunk = conn.recv(min(65536, limit + 1 - len(data)))
        if not chunk:
            raise ValueError('Truncated RPC')
        data.extend(chunk)
        if b'\n' in chunk:
            if not data.endswith(b'\n') or data.count(b'\n') != 1 or len(data) > limit:
                raise ValueError('Invalid framing')
            return decode(bytes(data[:-1]))
    raise ValueError('Frame exceeds limit')


def validate(request):
    from urllib.parse import urlsplit, parse_qs
    if set(request) != {'version', 'method', 'path', 'payload'} or type(request['version']) is not int or request['version'] != 1:
        raise ValueError('Invalid RPC envelope')
    method, path = request['method'], request['path']
    if not isinstance(method, str) or not isinstance(path, str) or len(path) > 4096:
        raise ValueError('Invalid route')
    parsed = urlsplit(path)
    if parsed.scheme or parsed.netloc or parsed.fragment or parsed.path not in ROUTES.get(method, set()):
        raise ValueError('Unsupported route')
    allowed = {'/v1/config-sync-job': {'job_id'}, '/v1/config-backups': {'router_uuid', 'config_type'}}.get(parsed.path, set())
    query = parse_qs(parsed.query, keep_blank_values=True)
    if set(query) - allowed or any(len(v) != 1 for v in query.values()):
        raise ValueError('Invalid query')
    if method == 'GET' and request['payload'] is not None:
        raise ValueError('GET payload')
    if method == 'POST' and not isinstance(request['payload'], dict):
        raise ValueError('Object payload required')
    return request


def query(request):
    validate(request)
    check_directory(SOCKET, 0)
    info = SOCKET.lstat()
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o600:
        raise PermissionError('Unsafe socket')
    with socket.socket(socket.AF_UNIX) as conn:
        conn.settimeout(2)
        conn.connect(str(SOCKET))
        conn.settimeout(TIMEOUT)
        conn.sendall(frame(request, MAX_REQUEST))
        return receive(conn, MAX_RESPONSE, time.monotonic() + TIMEOUT)


class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    request_queue_size = 8

    def __init__(self, dispatch):
        check_directory(SOCKET, 0)
        self.dispatch = dispatch
        self.slots = threading.BoundedSemaphore(8)
        # Lifecycle removes only a proven stale socket before startup.
        if os.path.lexists(SOCKET):
            raise FileExistsError('Management socket already exists')
        super().__init__(str(SOCKET), Handler, bind_and_activate=False)
        try:
            self.server_bind()
            os.chmod(SOCKET, 0o600)
            self.identity = SOCKET.stat().st_ino
            self.server_activate()
        except Exception:
            self.server_close()
            raise

    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            request.close()
            return
        try:
            super().process_request(request, address)
        except Exception:
            self.slots.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.slots.release()

    def server_close(self):
        super().server_close()
        if hasattr(self, 'identity'):
            try:
                if SOCKET.lstat().st_ino == self.identity:
                    SOCKET.unlink()
            except FileNotFoundError:
                pass


class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        try:
            req = validate(receive(self.request, MAX_REQUEST, time.monotonic() + 3))
            response = self.server.dispatch(req)
        except Exception:
            response = {'ok': False, 'status': 0, 'body': None, 'timed_out': False, 'error': 'Worker request failed; inspect job status before retrying.'}
        try:
            self.request.settimeout(3)
            self.request.sendall(frame(response, MAX_RESPONSE))
        except (OSError, ValueError):
            pass


def take_request(identifier):
    if not re.fullmatch(r'[0-9a-f]{32}', identifier):
        raise ValueError('Invalid request identifier')
    uid = pwd.getpwnam('www').pw_uid
    info = SPOOL.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != uid or stat.S_IMODE(info.st_mode) != 0o700:
        raise PermissionError('Unsafe request spool')
    fd = os.open(SPOOL / identifier, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid not in (0, uid) or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1 or info.st_size > MAX_REQUEST:
            raise PermissionError('Unsafe request file')
        # Consume before dispatch: no replay on configd retry or stale spool.
        (SPOOL / identifier).unlink()
        with os.fdopen(fd, 'rb', closefd=False) as source:
            raw = source.read(MAX_REQUEST + 1)
        if len(raw) > MAX_REQUEST:
            raise ValueError('Request exceeds limit')
        return validate(decode(raw))
    finally:
        os.close(fd)


def prepare():
    # Root creates runtime paths, never follows attacker-provided directories.
    parent = SOCKET.parent
    if not os.path.lexists(parent):
        parent.mkdir(mode=0o700)
    check_directory(SOCKET, 0)
    user = pwd.getpwnam('www')
    if not os.path.lexists(SPOOL):
        SPOOL.mkdir(mode=0o700)
        os.chown(SPOOL, user.pw_uid, user.pw_gid)
    info = SPOOL.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != user.pw_uid or stat.S_IMODE(info.st_mode) != 0o700:
        raise PermissionError('Unsafe spool directory')


def lock_runtime():
    import fcntl
    prepare()
    fd = os.open(SOCKET.parent / 'worker.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    # Exclusive lock is held for the process lifetime; never remove a live socket.
    for path in (SOCKET, SOCKET.parent / 'worker.sock'):
        if os.path.lexists(path):
            info = path.lstat()
            if not stat.S_ISSOCK(info.st_mode) or info.st_uid != 0:
                raise PermissionError('Unexpected runtime object')
            path.unlink()
    return fd


def main():
    try:
        if len(sys.argv) == 2 and sys.argv[1] == '--status':
            request = {'version': 1, 'method': 'GET', 'path': '/v1/status', 'payload': None}
        elif len(sys.argv) == 2 and sys.argv[1] == '--poll':
            request = {'version': 1, 'method': 'POST', 'path': '/v1/poll-now', 'payload': {}}
        elif len(sys.argv) == 2:
            request = take_request(sys.argv[1])
        else:
            raise ValueError('Request required')
        result = query(request)
    except Exception:
        result = {'ok': False, 'status': 0, 'body': None, 'timed_out': False, 'error': 'Worker unavailable; inspect job status before retrying.'}
    print(json.dumps(result, separators=(',', ':')))
    return 0 if result.get('ok') else 1


if __name__ == '__main__':
    sys.exit(main())
