"""Private, status-only IPC prototype. Not enabled by the production broker.

One newline-delimited JSON object per connection. No HTTP/network fallback,
paths, commands, credentials or arbitrary policy operations in the protocol.
"""
import json
import os
from pathlib import Path
import socket
import socketserver
import stat
import time

VERSION = 1
MAX_FRAME = 4096
TIMEOUT = 2.0
SOCKET_PATH = Path('/var/run/openwrtadmin/worker.sock')


class ProtocolError(ValueError):
    pass


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ProtocolError('Duplicate field')
        result[key] = value
    return result


def decode(raw):
    try:
        value = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise ProtocolError('Invalid frame') from exc
    if not isinstance(value, dict):
        raise ProtocolError('Object required')
    return value


def encode(value):
    try:
        raw = json.dumps(value, allow_nan=False, separators=(',', ':')).encode() + b'\n'
    except (ValueError, TypeError, RecursionError) as exc:
        raise ProtocolError('Invalid response') from exc
    if len(raw) > MAX_FRAME:
        raise ProtocolError('Frame too large')
    return raw


def receive(connection, deadline):
    chunks = bytearray()
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError('Deadline exceeded')
        connection.settimeout(remaining)
        part = connection.recv(MAX_FRAME + 1 - len(chunks))
        if not part:
            raise ProtocolError('Truncated frame')
        chunks.extend(part)
        if len(chunks) > MAX_FRAME:
            raise ProtocolError('Frame too large')
        if b'\n' in chunks:
            if not chunks.endswith(b'\n') or chunks.count(b'\n') != 1:
                raise ProtocolError('Multiple frames')
            return decode(bytes(chunks[:-1]))
        if len(chunks) == MAX_FRAME:
            raise ProtocolError('Frame too large')


def dispatch(request, status_provider):
    if (set(request) != {'version', 'action'} or
            type(request['version']) is not int or request['version'] != VERSION or
            request['action'] != 'status'):
        raise ProtocolError('Unsupported request')
    # Explicit projection: never return poll summaries, identities or raw errors.
    source = status_provider()
    if (not isinstance(source, dict) or source.get('status') != 'ok' or
            type(source.get('poll_running')) is not bool):
        raise ProtocolError('Invalid worker status')
    return {'version': VERSION, 'ok': True,
            'data': {'status': 'ok', 'poll_running': source['poll_running']}}


def validate_reply(reply):
    if type(reply.get('version')) is not int or reply['version'] != VERSION:
        raise ProtocolError('Unsupported response version')
    if reply.get('ok') is False and set(reply) == {'version', 'ok', 'error'}:
        if reply['error'] not in ('unavailable', 'invalid_request'):
            raise ProtocolError('Invalid error')
        return reply
    if set(reply) != {'version', 'ok', 'data'} or reply.get('ok') is not True:
        raise ProtocolError('Invalid response')
    data = reply['data']
    if (not isinstance(data, dict) or set(data) != {'status', 'poll_running'} or
            data['status'] != 'ok' or type(data['poll_running']) is not bool):
        raise ProtocolError('Invalid status')
    return reply


def check_directory(path, uid):
    parent = Path(path).parent
    # Reject symlinks in every component, including the final socket directory.
    for part in (parent, *parent.parents):
        info = part.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != uid:
            raise PermissionError('Unsafe socket directory')
        if info.st_mode & 0o022:
            raise PermissionError('Writable socket ancestor')
    if stat.S_IMODE(parent.stat().st_mode) != 0o700:
        raise PermissionError('Socket directory must be private')


def query_status(path=SOCKET_PATH, uid=0):
    check_directory(path, uid)
    info = Path(path).lstat()
    if (not stat.S_ISSOCK(info.st_mode) or info.st_uid != uid or
            stat.S_IMODE(info.st_mode) != 0o600):
        raise PermissionError('Unsafe worker socket')
    deadline = time.monotonic() + TIMEOUT
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(TIMEOUT)
        connection.connect(str(path))
        connection.sendall(encode({'version': VERSION, 'action': 'status'}))
        return validate_reply(receive(connection, deadline))


class StatusServer(socketserver.UnixStreamServer):
    """Serial, backlog-bounded prototype: provider must be quick and local.

    Constructor refuses existing paths, including stale sockets. Operator-owned
    lifecycle code must establish that a socket is stale before removing it.
    No daemon, scheduler or AP is started here.
    """
    request_queue_size = 4

    def __init__(self, path, status_provider, uid=0):
        check_directory(path, uid)
        if os.path.lexists(path):
            raise FileExistsError('Socket path already exists')
        self.status_provider = status_provider
        self._identity = None
        super().__init__(str(path), _Handler, bind_and_activate=False)
        try:
            self.server_bind()
            os.chmod(path, 0o600)
            info = Path(path).lstat()
            self._identity = (info.st_dev, info.st_ino)
            self.server_activate()
        except Exception:
            self.server_close()
            raise

    def server_close(self):
        super().server_close()
        if self._identity is not None:
            try:
                info = Path(self.server_address).lstat()
                if (info.st_dev, info.st_ino) == self._identity:
                    Path(self.server_address).unlink()
            except FileNotFoundError:
                pass


class _Handler(socketserver.BaseRequestHandler):
    def handle(self):
        deadline = time.monotonic() + TIMEOUT
        try:
            request = receive(self.request, deadline)
            response = dispatch(request, self.server.status_provider)
        except (ProtocolError, TimeoutError, OSError):
            response = {'version': VERSION, 'ok': False, 'error': 'invalid_request'}
        except Exception:
            response = {'version': VERSION, 'ok': False, 'error': 'unavailable'}
        try:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            self.request.settimeout(remaining)
            self.request.sendall(encode(response))
        except (ProtocolError, OSError):
            pass
