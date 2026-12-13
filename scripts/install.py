#!/usr/bin/env python3
"""Local source or release-bundle install/upgrade. No downloads, package installs or AP writes."""
import argparse
from contextlib import ExitStack, closing
import fcntl
import json
import os
from pathlib import Path
import platform
import shutil
import sqlite3
import subprocess
import tempfile
import time
import release
import transaction as tx
from logs_rollout import expire_views, expire_menu

STATE = 'var/db/openwrt-admin'
RC = '/usr/local/etc/rc.d/openwrtadmin'


def run(*args):
    subprocess.run(args, check=True, timeout=90, stdout=subprocess.DEVNULL)


def lint(bundle, manifest):
    # runtime.xml is template source, not XML until native rendering.
    from jinja2 import Environment
    for row in manifest['files']:
        p = bundle / 'payload' / row['path']
        if '/templates/' in row['path'] and p.name == 'runtime.xml':
            Environment().parse(p.read_text())
        else:
            tx.lint_bundle(bundle, {'files': [row]})


def snapshot(root, backup):
    """Copy private state without inconsistent SQLite/WAL file copies."""
    state = release.checked_path(root, STATE)
    if not state.exists():
        return
    for p in state.rglob('*'):
        rel = p.relative_to(root).as_posix()
        release.checked_path(root, rel)
        if p.is_symlink():
            raise ValueError('Symlink in private state')
        if not p.is_file() or p.name.endswith(('-wal', '-shm')):
            continue
        target = backup / 'state' / p.relative_to(state)
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if p.suffix == '.sqlite':
            with closing(sqlite3.connect(p.as_uri() + '?mode=ro', uri=True)) as src, closing(sqlite3.connect(target)) as dst:
                src.backup(dst)
                if dst.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                    raise ValueError('Invalid database snapshot')
        else:
            shutil.copyfile(p, target)
        target.chmod(0o600)


def idle(root):
    for name, query in [
        ('policy/policy.sqlite', "SELECT count(*) FROM jobs WHERE status IN ('queued','running')"),
        ('policy/fleet-jobs/journal.sqlite', "SELECT count(*) FROM targets WHERE state IN ('queued','running')")]:
        p = release.checked_path(root, STATE + '/' + name)
        if p.exists():
            with closing(sqlite3.connect(p.as_uri() + '?mode=ro', uri=True)) as db:
                if db.execute(query).fetchone()[0]:
                    raise ValueError('Finish or cancel queued/running jobs before upgrading')


def install(bundle, manifest, root, backup, service):
    """Injectable service/root for synthetic tests; CLI always targets OPNsense /."""
    root, backup = Path(root), Path(backup)
    expected = {r['path']: tx.metadata(release.checked_path(root, r['path'])) for r in manifest['files']}
    service.lint(bundle, manifest)
    idle(root)
    required = sum(r['size'] for r in manifest['files']) * 3 + 32 * 1024**2
    state = release.checked_path(root, STATE)
    if state.exists():
        required += sum(p.stat().st_size * 2 for p in state.rglob('*') if p.is_file())
    if shutil.disk_usage(backup.parent).free < required:
        raise ValueError('Insufficient backup space')
    backup.mkdir(mode=0o700)
    records = []
    for i, row in enumerate(manifest['files']):
        p = release.checked_path(root, row['path'])
        if expected[row['path']] is not None:
            (backup / str(i)).write_bytes(p.read_bytes())
            (backup / str(i)).chmod(0o600)
        records.append(dict(row, before=expected[row['path']], backup=str(i)))
    def journal(status):
        tx.atomic_write(backup / 'manifest.json', json.dumps({'status': status, 'files': records}).encode(), 0o600)
    journal('prepared')
    changed = []
    try:
        service.stop()
        idle(root)
        snapshot(root, backup)
        journal('installing')
        for row in records:
            p = release.checked_path(root, row['path'])
            if tx.metadata(p) != row['before']:
                raise ValueError('Installed files changed during preflight')
            tx.atomic_write(p, (bundle / 'payload' / row['path']).read_bytes(), row['mode'], 0, 0)
            changed.append(row)
        views = [Path(r['path']).stem for r in records if r['path'].endswith('.volt')]
        expire_views(root, backup, views)
        expire_menu(root, backup)
        service.start()
        service.health()
        journal('verified_backend')
    except BaseException:
        journal('rollback_started')
        try:
            service.stop()
            for row in reversed(changed):
                p = release.checked_path(root, row['path'])
                if release.digest(p.read_bytes()) != row['sha256']:
                    raise ValueError('Rollback conflict; inspect backup manifest')
                old = row['before']
                if old is None:
                    p.unlink()
                else:
                    data = (backup / row['backup']).read_bytes()
                    if release.digest(data) != old['sha256']:
                        raise ValueError('Corrupt backup')
                    tx.atomic_write(p, data, old['mode'], old['uid'], old['gid'])
            expire_views(root, backup, [Path(r['path']).stem for r in records if r['path'].endswith('.volt')])
            if any(row['before'] for row in records):
                service.start()
            journal('rolled_back')
        except BaseException:
            journal('rollback_failed')
            raise
        raise
    return backup


class Service(tx.LiveService):
    def __init__(self, logging_lock=None):
        super().__init__()
        self.logging_lock = logging_lock

    lint = staticmethod(lint)

    def stop(self):
        if self.logging_lock is not None:
            fcntl.flock(self.logging_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if Path(RC).exists():
            # rc.d onestop returns nonzero when already stopped. Probe first.
            result = subprocess.run([RC, 'onestatus'], capture_output=True, timeout=20)
            if result.returncode == 0:
                run(RC, 'onestop')
                probe = subprocess.run([RC, 'onestatus'], capture_output=True, timeout=20)
                if probe.returncode != 1:
                    raise RuntimeError('Worker did not stop')
            elif result.returncode != 1:
                raise ValueError('Cannot determine worker state')

    def start(self):
        run('/usr/local/etc/rc.d/configd', 'restart')
        # All source files are now coherent. The native startup hook takes this
        # lock itself to reconcile saved local logging; do not block our child.
        if self.logging_lock is not None:
            fcntl.flock(self.logging_lock, fcntl.LOCK_UN)
        super().start()

    def health(self):
        # Empty inventory is valid on first install; require private worker readiness.
        for _ in range(60):
            try:
                if self.status().get('status') == 'ok':
                    return
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
            time.sleep(1)
        raise RuntimeError('Private worker did not become ready')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true', help='install after confirmation (default: preview only)')
    parser.add_argument('--bundle', type=Path, help='verified release directory (no Git required)')
    args = parser.parse_args()
    if platform.system() != 'FreeBSD' or not Path('/usr/local/opnsense/version/core').exists():
        parser.error('Run on OPNsense')
    if os.geteuid() != 0:
        parser.error('Run as root')
    if args.bundle is None and not shutil.which('git'):
        parser.error('Git is required; install it before running this source installer')
    try:
        import jinja2  # noqa: F401 -- verify before creating backups or stopping services
    except ImportError:
        parser.error('Jinja2 is required by native OPNsense template generation')
    os.umask(0o077)
    repo = Path(__file__).resolve().parents[1]
    if args.bundle is None and subprocess.check_output(['git', 'status', '--porcelain', '--untracked-files=no'], cwd=repo).strip():
        parser.error('Commit or discard tracked edits before installing')
    with tempfile.TemporaryDirectory(prefix='owa-install-') as tmp:
        bundle = args.bundle.resolve() if args.bundle else Path(tmp) / 'release'
        if args.bundle is None:
            release.build(repo, bundle)
        manifest = release.verify(bundle)
        changes = [r for r in manifest['files'] if tx.metadata(release.checked_path('/', r['path'])) !=
                   {'sha256': r['sha256'], 'mode': r['mode'], 'uid': 0, 'gid': 0}]
        print(f"Release {manifest.get('version', 'source')} ({manifest['commit'][:12]}): {len(changes)} files to install/update")
        if not args.apply:
            print('Preview only. Run again with --apply to install.')
            return
        if not changes:
            print('Installed files already match. No restart needed.')
            return
        if input('Back up and install; briefly stop the worker? Type yes: ') != 'yes':
            parser.error('Installation cancelled')
        parent = Path('/root/openwrt-admin-backups')
        release.checked_path('/', str(parent).lstrip('/'))
        parent.mkdir(mode=0o700, exist_ok=True)
        if parent.stat().st_mode & 0o077:
            parser.error('Backup directory must be root-private (0700)')
        with ExitStack() as stack:
            # Share locks with UI mutations and existing deployment helpers.
            logging_lock = None
            for rel in ['var/run/openwrt-admin-deploy.lock', STATE+'/ap-logging/control.lock', STATE+'/policy/apply.lock']:
                p = release.checked_path('/', rel)
                p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                fd = os.open(p, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
                lock = stack.enter_context(os.fdopen(fd, 'r+'))
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                if rel.endswith('/control.lock'):
                    logging_lock = lock
            backup = parent / ('release-' + str(time.time_ns()))
            try:
                install(bundle, manifest, '/', backup, Service(logging_lock))
            finally:
                print('Recovery files:', backup)
        print('Installed. Open Services > OpenWrt Admin. Check inventory, clients and logs.')
        print('AP settings and firmware were not changed. Keep the backup private.')


if __name__ == '__main__':
    main()
