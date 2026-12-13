#!/usr/bin/env python3
"""Offline release builder and read-only target preflight. Never installs files."""
import argparse
import hashlib
import json
import os
import stat
import subprocess
from pathlib import Path, PurePosixPath

MVC = 'usr/local/opnsense/mvc/app/'
SCRIPTS = 'usr/local/opnsense/scripts/OPNsense/OpenWrtAdmin/'
EXACT = {
    'opnsense/service/conf/actions.d/actions_openwrtadmin.conf':
        'usr/local/opnsense/service/conf/actions.d/actions_openwrtadmin.conf',
    'opnsense/service/templates/OPNsense/Syslog/local/openwrtadmin.conf':
        'usr/local/opnsense/service/templates/OPNsense/Syslog/local/openwrtadmin.conf',
    'etc/inc/plugins.inc.d/openwrtadmin.inc': 'usr/local/etc/inc/plugins.inc.d/openwrtadmin.inc',
    'etc/rc.d/openwrtadmin': 'usr/local/etc/rc.d/openwrtadmin',
    'etc/rc.syshook.d/start/90-openwrt-admin': 'usr/local/etc/rc.syshook.d/start/90-openwrt-admin',
    'etc/rc.syshook.d/stop/90-openwrt-admin': 'usr/local/etc/rc.syshook.d/stop/90-openwrt-admin',
}
for _name in ('+TARGETS', '+CHMOD', 'runtime.xml'):
    _source = 'opnsense/service/templates/OPNsense/OpenWrtAdmin/' + _name
    EXACT[_source] = 'usr/local/' + _source

PREFIXES = tuple(MVC + kind + '/OPNsense/OpenWrtAdmin/'
                 for kind in ('controllers', 'library', 'models', 'views')) + (SCRIPTS,)
EXECUTABLES = {SCRIPTS + 'brokerctl.sh', *[p for p in EXACT.values() if '/rc.' in p]}


def safe_relative(value):
    p = PurePosixPath(value)
    if not value or p.is_absolute() or any(x in ('', '.', '..') for x in value.split('/')):
        raise ValueError('Unsafe path: ' + value)
    return p


def allowed(value):
    safe_relative(value)
    return value in EXACT.values() or value.startswith(PREFIXES)


def destination(source):
    safe_relative(source)
    if source in EXACT:
        return EXACT[source]
    if source.startswith('opnsense/mvc/app/'):
        target = 'usr/local/' + source
    elif source.startswith('opnsense/scripts/OPNsense/OpenWrtAdmin/'):
        target = 'usr/local/' + source
    else:
        raise ValueError('Source is outside managed paths: ' + source)
    if not allowed(target):
        raise ValueError('Destination is outside managed paths: ' + target)
    return target


def checked_path(root, relative):
    """Reject symlinks in every component, not merely the final file."""
    safe_relative(relative)
    root = Path(root).resolve()
    current = root
    for part in PurePosixPath(relative).parts:
        current /= part
        if current.is_symlink():
            raise ValueError('Symlink is not permitted: ' + relative)
    return current


def digest(data):
    return hashlib.sha256(data).hexdigest()


def build(repo, output):
    repo, output = Path(repo).resolve(), Path(output).absolute()
    # Do not accidentally stage into tracked source or over an existing release.
    if output == repo or repo in output.parents:
        raise ValueError('Release output must be outside the checkout')
    raw = subprocess.check_output(['git', 'ls-files', '-z', 'src'], cwd=repo)
    sources = sorted(x.decode() for x in raw.split(b'\0') if x)
    records = []
    for source in sources:
        target = destination(source.removeprefix('src/'))
        p = checked_path(repo, source)
        if not p.is_file():
            raise ValueError('Missing source file: ' + source)
        data = p.read_bytes()
        records.append((target, data, 0o755 if target in EXECUTABLES else 0o644))
    if not records:
        raise ValueError('No release files')
    output.mkdir(mode=0o700, parents=False, exist_ok=False)
    manifest = {'schema': 1, 'commit': subprocess.check_output(
        ['git', 'rev-parse', 'HEAD'], cwd=repo, text=True).strip(), 'files': []}
    for target, data, mode in records:
        p = output / 'payload' / target
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        p.chmod(mode)
        manifest['files'].append({'path': target, 'sha256': digest(data), 'size': len(data), 'mode': mode})
    (output / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    return manifest


def verify(bundle):
    bundle = Path(bundle)
    m = json.loads(checked_path(bundle, 'manifest.json').read_text())
    if m.get('schema') != 1 or not m.get('files'):
        raise ValueError('Invalid manifest')
    seen = set()
    for row in m['files']:
        name = row['path']
        if not allowed(name) or name in seen:
            raise ValueError('Unmanaged or duplicate destination: ' + name)
        seen.add(name)
        p = checked_path(bundle, 'payload/' + name)
        if not p.is_file():
            raise ValueError('Payload is not a regular file: ' + name)
        data = p.read_bytes()
        mode = 0o755 if name in EXECUTABLES else 0o644
        if (digest(data) != row['sha256'] or len(data) != row['size']
                or row['mode'] != mode or stat.S_IMODE(p.stat().st_mode) != mode):
            raise ValueError('Checksum, size or mode mismatch: ' + name)
    actual = set()
    for base, dirs, files in os.walk(bundle / 'payload', followlinks=False):
        for name in dirs + files:
            p = Path(base) / name
            if p.is_symlink():
                raise ValueError('Symlink in payload')
        actual.update(str((Path(base) / name).relative_to(bundle / 'payload')) for name in files)
    if actual != seen:
        raise ValueError('Unlisted payload files')
    return m


def preflight(bundle, root):
    """Hash destination files only; never read config.xml, keys or broker DB."""
    m = verify(bundle)
    changes = []
    for row in m['files']:
        p = checked_path(root, row['path'])
        if p.exists() and not p.is_file():
            raise ValueError('Destination is not a regular file: ' + row['path'])
        old = digest(p.read_bytes()) if p.exists() else None
        mode = stat.S_IMODE(p.stat().st_mode) if p.exists() else None
        info = p.stat() if p.exists() else None
        changes.append({'path': row['path'], 'installed_sha256': old,
                        'installed_mode': mode,
                        'installed_uid': info.st_uid if info else None,
                        'installed_gid': info.st_gid if info else None,
                        'release_sha256': row['sha256'],
                        'action': 'create' if old is None else
                        ('unchanged' if old == row['sha256'] and mode == row['mode'] else 'replace')})
    return {'commit': m['commit'], 'files': changes, 'deletions': [],
            'install_supported': False,
            'message': 'Read-only plan. Backup, lint, activation and rollback gates are still required.'}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='command', required=True)
    b = sub.add_parser('build'); b.add_argument('output', type=Path)
    for name in ('verify', 'plan'):
        s = sub.add_parser(name); s.add_argument('bundle', type=Path)
        if name == 'plan': s.add_argument('--root', type=Path, default=Path('/'))
    args = p.parse_args()
    if args.command == 'build': result = build(Path(__file__).resolve().parents[1], args.output)
    elif args.command == 'verify': result = verify(args.bundle)
    else: result = preflight(args.bundle, args.root)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
