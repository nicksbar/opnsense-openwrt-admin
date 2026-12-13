"""Explicit inventory-scoped SSH host trust using native OpenSSH file semantics.

Keyscan discovers candidates, never authenticates them. Only an independently
verified SHA256 fingerprint can authorize enrollment/replacement. No SSH login,
AP configuration change, arbitrary target/port, or trust deletion endpoint.
"""
from contextlib import contextmanager
import base64
import fcntl
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import time

MAX_FILE = 1048576
MAX_SCAN = 65536
TYPES = {'ssh-ed25519', 'ssh-rsa', 'ecdsa-sha2-nistp256', 'ecdsa-sha2-nistp384', 'ecdsa-sha2-nistp521'}


class TrustError(ValueError):
    pass


def binary(name):
    for parent in ('/usr/local/bin', '/usr/bin'):
        path = str(Path(parent) / name)
        if os.access(path, os.X_OK):
            return path
    raise TrustError('Required native OpenSSH tool is unavailable')


def address(value):
    if not isinstance(value, str) or not value or len(value) > 253:
        raise TrustError('Invalid inventory address')
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        if not re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?', value) or any(
            not label or len(label) > 63 or label.startswith('-') or label.endswith('-')
            for label in value.split('.')
        ):
            raise TrustError('Use a single inventory IP address or DNS hostname')
        return value.lower()


def private_directory(path):
    for parent in (path, *path.parents):
        if parent.is_symlink():
            raise TrustError('Trust storage link refused')
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid():
        raise TrustError('Trust storage owner mismatch')
    path.chmod(0o700)


def read_private(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return b''
    with os.fdopen(fd, 'rb') as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.geteuid() or info.st_mode & 0o077 or info.st_size > MAX_FILE:
            raise TrustError('Unsafe or oversized trust file')
        data = source.read(MAX_FILE + 1)
        if len(data) > MAX_FILE:
            raise TrustError('Trust file exceeds bound')
        return data


def publish(path, data):
    if len(data) > MAX_FILE:
        raise TrustError('Trust file exceeds bound')
    fd, name = tempfile.mkstemp(prefix='.trust-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        os.replace(name, path)
        fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def keys(text):
    result = {}
    records = 0
    for line in text.splitlines():
        if not line.strip() or line.startswith('#'):
            continue
        records += 1
        if records > 16:
            raise TrustError('Too many host keys')
        fields = line.split()
        if len(fields) < 3 or fields[0].startswith('@') or fields[1] not in TYPES:
            raise TrustError('Unsupported host key record; review native known_hosts manually')
        try:
            blob = base64.b64decode(fields[2], validate=True)
            size = int.from_bytes(blob[:4], 'big')
            if not 0 < size < 128 or blob[4:4 + size].decode('ascii') != fields[1] or len(blob) > 16384:
                raise ValueError()
        except (ValueError, UnicodeError):
            raise TrustError('Malformed SSH public key') from None
        # Native parser validates curve/point/key structure, not just the envelope.
        parsed = subprocess.run([binary('ssh-keygen'), '-l', '-f', '/dev/stdin'],
                                input=fields[1] + ' ' + fields[2] + '\n', text=True,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
        if parsed.returncode:
            raise TrustError('Invalid native SSH public key')
        fingerprint = 'SHA256:' + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip('=')
        result[fingerprint] = {'type': fields[1], 'fingerprint': fingerprint, 'key': fields[2]}
    if len(result) > 16:
        raise TrustError('Too many host keys')
    return result


class TrustStore:
    def __init__(self, root=Path('/var/db/openwrt-admin')):
        self.root = Path(root)
        private_directory(self.root)
        self.path = self.root / 'known_hosts'
        self.audit = self.root / 'ssh-trust-events.json'

    @contextmanager
    def locked(self):
        fd = os.open(self.root / 'ssh-trust.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'r+b') as lock:
            info = os.fstat(lock.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.geteuid():
                raise TrustError('Unsafe trust lock')
            os.fchmod(lock.fileno(), 0o600)
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise TrustError('Another SSH trust operation is active') from None
            yield

    def snapshot(self, host):
        host = address(host)
        data = read_private(self.path)
        with tempfile.TemporaryDirectory(prefix='owa-trust-') as directory:
            path = Path(directory) / 'known_hosts'
            path.write_bytes(data)
            path.chmod(0o600)
            found = subprocess.run([binary('ssh-keygen'), '-F', host, '-f', str(path)],
                                   capture_output=True, text=True, timeout=5)
            if found.returncode not in (0, 1):
                raise TrustError('Native known_hosts lookup failed')
            trusted = list(keys(found.stdout).values())
        return {'address': host, 'revision': hashlib.sha256(data).hexdigest(),
                'trusted': [{k: row[k] for k in ('type', 'fingerprint')} for row in trusted],
                'state': 'enrolled' if trusted else 'unenrolled'}

    def scan(self, host):
        host = address(host)
        with tempfile.TemporaryFile() as output:
            try:
                proc = subprocess.run([binary('ssh-keyscan'), '-T', '5', '-t', 'ed25519,ecdsa,rsa', host],
                                      stdout=output, stderr=subprocess.DEVNULL, timeout=12)
            except subprocess.TimeoutExpired:
                raise TrustError('SSH host-key scan timed out; no trust changed') from None
            if output.tell() > MAX_SCAN:
                raise TrustError('Host-key response exceeds bound')
            output.seek(0)
            observed = keys(output.read(MAX_SCAN + 1).decode('ascii'))
        if proc.returncode or not observed:
            raise TrustError('No supported host key observed; no trust changed')
        return observed

    def inspect(self, host, scan=False):
        result = self.snapshot(host)
        if scan:
            observed = self.scan(host)
            result['observed'] = [{k: row[k] for k in ('type', 'fingerprint')} for row in observed.values()]
            trusted = {row['fingerprint'] for row in result['trusted']}
            result['comparison'] = 'matches' if trusted & set(observed) else ('changed' if trusted else 'unenrolled')
        events = json.loads(read_private(self.audit) or b'[]')
        result['events'] = [row for row in events if row.get('address') == result['address']][-10:]
        return result

    def commit(self, host, revision, verified, mode, actor, router_uuid):
        host = address(host)
        if mode not in ('enroll', 'rotate') or not isinstance(verified, str) or not re.fullmatch(r'SHA256:[A-Za-z0-9+/]{43}', verified):
            raise TrustError('Choose enrollment/rotation and independently verify the SHA256 fingerprint')
        if not isinstance(actor, str) or not actor.strip() or len(actor) > 128:
            raise TrustError('Authenticated operator identity required')
        with self.locked():
            before = self.snapshot(host)
            if revision != before['revision']:
                raise TrustError('Trust changed; inspect again before confirming')
            if bool(before['trusted']) != (mode == 'rotate'):
                raise TrustError('Enrollment/rotation no longer matches current trust')
            observed = self.scan(host)
            if verified not in observed:
                raise TrustError('Verified fingerprint does not match a current candidate; no trust changed')
            if {row['fingerprint'] for row in before['trusted']} == {verified}:
                raise TrustError('This key is already enrolled; no rotation needed')
            selected = observed[verified]
            data = read_private(self.path)
            # Normalize explicit comma aliases before native removal, preserving the
            # other aliases. Wildcards/CA/revocation records are never rewritten.
            lines = []
            for line in data.decode('utf-8').splitlines():
                fields = line.split()
                if fields and not line.startswith('#') and not fields[0].startswith('@'):
                    hosts = fields[0].split(',')
                    if host in hosts:
                        if any('*' in h or '?' in h or h.startswith('!') for h in hosts):
                            raise TrustError('Pattern-based host trust requires manual native-file review')
                        lines.extend(h + ' ' + ' '.join(fields[1:]) for h in hosts)
                        continue
                lines.append(line)
            with tempfile.TemporaryDirectory(prefix='owa-trust-') as directory:
                path = Path(directory) / 'known_hosts'
                path.write_text('\n'.join(lines) + '\n');path.chmod(0o600)
                # Native -F understands hashed entries. Refuse broad matching rules.
                found = subprocess.run([binary('ssh-keygen'), '-F', host, '-f', str(path)], capture_output=True, text=True, timeout=5)
                for line in found.stdout.splitlines():
                    if not line or line.startswith('#'):
                        continue
                    token = line.split()[0]
                    if token != host and not token.startswith('|1|'):
                        raise TrustError('Non-exact host trust requires manual native-file review')
                removed = subprocess.run([binary('ssh-keygen'), '-R', host, '-f', str(path)],
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
                if removed.returncode:
                    raise TrustError('Native trust replacement failed')
                replacement = path.read_bytes().rstrip(b'\n') + b'\n' + (
                    host + ' ' + selected['type'] + ' ' + selected['key'] + '\n').encode()
            events = json.loads(read_private(self.audit) or b'[]')
            event = {'time': int(time.time()), 'router_uuid': router_uuid, 'address': host,
                     'actor': actor, 'operation': mode, 'before': before['trusted'],
                     'after': [{'type': selected['type'], 'fingerprint': verified}], 'state': 'pending'}
            events = (events + [event])[-128:]
            publish(self.audit, json.dumps(events).encode())
            # Re-check CAS immediately before publication; root/manual writers must
            # use this workflow, not edit the file concurrently.
            if hashlib.sha256(read_private(self.path)).hexdigest() != revision:
                raise TrustError('Trust changed while verifying; inspect again')
            publish(self.path, replacement)
            event['state'] = 'completed'
            try:
                publish(self.audit, json.dumps(events).encode())
            except Exception:
                raise TrustError('Trust may have changed; inspect trust and pending audit before retrying') from None
            return self.inspect(host)
