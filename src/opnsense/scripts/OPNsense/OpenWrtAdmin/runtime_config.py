"""Private model/template snapshot; workers never read full firewall config.

The fixed configd generator uses OPNsense's native Config/Template modules.
Render in a private staging root because the native renderer is not atomic.
"""
import fcntl
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import time
import uuid
import xml.etree.ElementTree as ET

DIRECTORY = Path('/var/db/openwrt-admin/runtime')
SNAPSHOT = DIRECTORY / 'runtime.xml'
MAX_BYTES = 2 * 1024 * 1024


def private_directory(path, create=False):
    path = Path(path)
    for part in [*reversed(path.parents), path]:
        if part.is_symlink():
            raise ValueError('Unsafe runtime configuration directory')
        if part.exists():
            info = part.stat()
            sticky_ancestor = part != path and info.st_mode & stat.S_ISVTX
            if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid()
                    or (info.st_mode & 0o022 and not sticky_ancestor)):
                raise ValueError('Unsafe runtime configuration directory')
    if create:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.stat().st_mode & 0o077:
        raise ValueError('Runtime configuration directory must be private')


def validate(raw):
    if len(raw) > MAX_BYTES or b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():
        raise ValueError('Invalid runtime configuration')
    root = ET.fromstring(raw)
    if root.tag != 'opnsense' or root.get('runtime_schema') != '1':
        raise ValueError('Unsupported runtime configuration schema')
    if root.find('./OPNsense/OpenWrtAdmin/settings') is None or root.find('./OPNsense/OpenWrtAdmin/routers') is None:
        raise ValueError('Incomplete runtime configuration')
    routers = root.findall('./OPNsense/OpenWrtAdmin/routers/router')
    seen = set()
    if len(routers) > 256:
        raise ValueError('Runtime inventory exceeds limit')
    for router in routers:
        ident = str(uuid.UUID(router.get('uuid', '')))
        if ident in seen or not (router.findtext('address') or '').strip():
            raise ValueError('Invalid runtime inventory')
        seen.add(ident)
    return root


def read_root(path=SNAPSHOT):
    path = Path(path)
    private_directory(path.parent)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_mode & 0o077 or info.st_nlink != 1):
            raise ValueError('Unsafe runtime configuration file')
        return validate(stream.read(MAX_BYTES + 1))


def publish(raw, directory=DIRECTORY):
    directory = Path(directory)
    private_directory(directory)
    validate(raw)
    destination = directory / 'runtime.xml'
    if destination.is_symlink():
        raise ValueError('Unsafe runtime configuration file')
    fd, name = tempfile.mkstemp(dir=directory, prefix='.runtime-')
    try:
        with os.fdopen(fd, 'wb') as out:
            os.fchmod(out.fileno(), 0o600)
            out.write(raw)
            out.flush()
            os.fsync(out.fileno())
        os.replace(name, destination)
        dfd = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def generate(directory=DIRECTORY, config_path='/conf/config.xml'):
    # Config access is confined to the native generator, never consumer fallback.
    directory = Path(directory)
    private_directory(directory, create=True)
    lock = os.open(directory / 'generate.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(lock, 'w') as handle:
        deadline = time.monotonic() + 10
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise TimeoutError('Runtime configuration generation is busy') from None
                time.sleep(0.05)
        try:
            sys.path.insert(0, '/usr/local/opnsense/service')
            from modules import config, template
            with tempfile.TemporaryDirectory(prefix='.generate-', dir=directory) as stage:
                renderer = template.Template(target_root_directory=stage)
                renderer.set_config(config.Config(config_path).get())
                renderer.generate('OPNsense/OpenWrtAdmin')
                staged = Path(stage) / str(SNAPSHOT).lstrip('/')
                with staged.open('rb') as stream:
                    publish(stream.read(MAX_BYTES + 1), directory)
        except Exception:
            # Never continue using an older snapshot after failed regeneration.
            (directory / 'runtime.xml').unlink(missing_ok=True)
            raise


def main():
    try:
        generate()
        print(json.dumps({'status': 'ok', 'schema': 1}))
    except Exception:
        # Native template exceptions may embed configuration/keys. Never echo.
        print(json.dumps({'status': 'error', 'message': 'Runtime configuration unavailable; regenerate before continuing.'}))
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
