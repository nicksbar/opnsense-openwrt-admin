#!/usr/bin/env python3
"""Narrow OPNsense plugin deployment. Never changes firewall/AP configuration."""
from contextlib import closing
import argparse
import configparser
import fcntl
import json
import os
import platform
import shutil
import sqlite3
import stat
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path
import release

DB = 'var/db/openwrt-admin/state.sqlite'
LOGGING_PREVIEW = 'logging-preview-v1'
LOGGING_MANAGED = 'managed-ap-logging-v1'
LOGGING_PATHS = {
    release.SCRIPTS + 'ap_syslog_config.py',
    release.MVC + 'controllers/OPNsense/OpenWrtAdmin/Api/LoggingController.php',
    'usr/local/opnsense/service/conf/actions.d/actions_openwrtadmin.conf',
}
MANAGED_PATHS = LOGGING_PATHS | {
    release.SCRIPTS + name for name in ('ap_logs.py','ap_log_adapter.py','ap_log_importer.py','ap_logging.py')
} | {release.MVC + 'controllers/OPNsense/OpenWrtAdmin/Api/SettingsController.php'}
MANAGED_ACTIONS = {
    'status': ('status',''), 'enable': ('enable','%s %s %s'),
    'disable': ('disable',''), 'forward': ('forward','%s %s'),
    'restore': ('restore','%s'), 'test': ('test','%s'),
    'query': ('logs','%s %s %s'), 'reconcile': ('reconcile',''), 'guard': ('guard',''),
}


def validate_managed_actions(old, new):
    before=configparser.ConfigParser(interpolation=None,delimiters=(':',))
    after=configparser.ConfigParser(interpolation=None,delimiters=(':',))
    before.read_string(old.decode());after.read_string(new.decode())
    for section in before.sections():
        if section not in after or dict(before[section])!=dict(after[section]):
            raise ValueError('Existing configd action changed')
    for section in set(after.sections())-set(before.sections()):
        if not section.startswith('logging-') or section[8:] not in MANAGED_ACTIONS:
            raise ValueError('Unsupported configd action')
        action,parameters=MANAGED_ACTIONS[section[8:]]
        row=after[section]
        expected='/usr/local/bin/python3 /usr/local/opnsense/scripts/OPNsense/OpenWrtAdmin/ap_logging.py '+action
        if (row.get('command')!=expected or row.get('parameters')!=parameters or
                row.get('type')!='script_output' or set(row)!={'command','parameters','type','message'}):
            raise ValueError('Unsafe logging command definition')


LIVE_PREFIX = release.MVC + 'views/OPNsense/OpenWrtAdmin/'


def atomic_write(path, data, mode, uid=None, gid=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='.openwrt-admin-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data); stream.flush(); os.fsync(stream.fileno())
            os.fchmod(stream.fileno(), mode)
            if uid is not None: os.fchown(stream.fileno(), uid, gid)
        os.replace(name, path)
    finally:
        if os.path.exists(name): os.unlink(name)


def metadata(path):
    if not path.exists(): return None
    if not path.is_file(): raise ValueError('Not a regular file: ' + str(path))
    s = path.stat()
    return {'sha256': release.digest(path.read_bytes()), 'mode': stat.S_IMODE(s.st_mode),
            'uid': s.st_uid, 'gid': s.st_gid}


def snapshot_db(root, backup):
    source = release.checked_path(root, DB)
    if not source.exists():
        raise ValueError('Existing broker database required; this is not a first-install tool')
    target = backup / 'state.sqlite'
    # Read-only source connection also handles WAL correctly.
    with closing(sqlite3.connect(source.as_uri() + '?mode=ro', uri=True, timeout=10)) as src, src:
        with closing(sqlite3.connect(target)) as dst, dst:
            src.backup(dst)
            if dst.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ValueError('Database backup failed integrity check')
    target.chmod(0o600)


DASHBOARD_MIGRATION = 'dashboard-root-used-v1'


def migrate_dashboard(root):
    """One reviewed, backward-compatible addition; never rebuild or drop a table.

    Old broker queries name their columns, so rollback keeps the nullable column
    and all telemetry. Restoring a stale whole-DB snapshot would lose history.
    """
    path = release.checked_path(root, DB)
    with closing(sqlite3.connect(path.as_uri() + '?mode=rw', uri=True, timeout=10)) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        columns = conn.execute('PRAGMA table_info(router_status)').fetchall()
        if not columns: raise ValueError('Expected router_status table missing')
        existing = next((r for r in columns if r[1] == 'root_used_pct'), None)
        if existing is not None:
            if existing[2].upper() != 'INTEGER' or existing[3] or existing[4] is not None or existing[5]:
                raise ValueError('Incompatible existing root_used_pct column')
            return 'already_present'
        conn.execute('ALTER TABLE router_status ADD COLUMN root_used_pct INTEGER')
        if conn.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            raise ValueError('Post-migration integrity check failed')
    return 'added_nullable_column'


def lint_bundle(bundle, manifest):
    # Validate all sources, not only changed ones. No modules are executed.
    import xml.etree.ElementTree as ET
    for row in manifest['files']:
        p = release.checked_path(bundle, 'payload/' + row['path'])
        if p.suffix == '.py': compile(p.read_bytes(), str(p), 'exec')
        elif p.suffix in ('.php', '.inc'):
            subprocess.run(['/usr/local/bin/php', '-l', str(p)], check=True,
                           stdout=subprocess.DEVNULL, timeout=15)
        elif p.suffix == '.xml': ET.fromstring(p.read_bytes())
        elif p.suffix == '.sh' or row['mode'] == 0o755:
            subprocess.run(['/bin/sh', '-n', str(p)], check=True, timeout=15)


class LiveService:
    def __init__(self):
        self.expected_routers = None

    def status(self):
        result = subprocess.run(['/usr/local/bin/python3',
            '/usr/local/opnsense/scripts/OPNsense/OpenWrtAdmin/worker_management.py',
            '--status'], capture_output=True, text=True, check=True, timeout=5)
        reply = json.loads(result.stdout)
        if reply.get('ok') is not True or not isinstance(reply.get('body'), dict):
            raise ValueError('Private worker status unavailable')
        return reply['body']

    def before(self):
        d = self.status()
        summary = d.get('last_poll_summary') or {}
        count = summary.get('routers', 0)
        if d.get('status') != 'ok' or not count or summary.get('reachable') != count:
            raise ValueError('Healthy broker with all APs reachable required before deployment')
        self.expected_routers = count

    def stop(self):
        probe = subprocess.run(['/usr/local/etc/rc.d/openwrtadmin', 'onestatus'],
                               stdout=subprocess.DEVNULL, timeout=15)
        if probe.returncode == 0:
            subprocess.run(['/usr/local/etc/rc.d/openwrtadmin', 'onestop'], check=True, timeout=30)
        elif probe.returncode != 1:
            raise RuntimeError('Unable to determine broker process state')
        # Detect failed stop before taking a supposedly quiescent DB snapshot.
        try: self.status()
        except (OSError, ValueError): return
        raise RuntimeError('Broker still responds after stop')

    def start(self):
        self.started = time.time()
        subprocess.run(['/usr/local/etc/rc.d/openwrtadmin', 'onestart'], check=True, timeout=30)

    def health(self):
        from datetime import datetime
        until = time.monotonic() + 120
        while time.monotonic() < until:
            try:
                d = self.status(); s = d.get('last_poll_summary') or {}
                finished = datetime.fromisoformat(d.get('last_poll_finished') or '').timestamp()
                if (d.get('status') == 'ok' and finished >= self.started
                        and s.get('routers') == self.expected_routers
                        and s.get('reachable') == self.expected_routers): return
            except (OSError, ValueError, TypeError): pass
            time.sleep(2)
        raise RuntimeError('New broker did not complete a healthy all-AP poll')


class LoggingPreviewService(LiveService):
    """Reload fixed configd definitions on activation and rollback; never syslog."""
    def start(self):
        subprocess.run(['/usr/local/etc/rc.d/configd', 'restart'], check=True, timeout=60)
        super().start()

    def health(self):
        super().health()
        path = Path('/usr/local/opnsense/service/conf/actions.d/actions_openwrtadmin.conf')
        if '[logging-preview]' in path.read_text():
            result = subprocess.run(['/usr/local/sbin/configctl', 'openwrtadmin',
                                     'logging-preview'], check=True, capture_output=True,
                                    text=True, timeout=30)
            plan = json.loads(result.stdout)
            if plan.get('preview_only') is not True or plan.get('schema_version') != 1:
                raise RuntimeError('Read-only preview activation failed')


class ManagedLoggingService(LoggingPreviewService):
    def health(self):
        super().health()
        result=subprocess.run(['/usr/local/sbin/configctl','openwrtadmin','logging-status'],
                              check=True,capture_output=True,text=True,timeout=30)
        if json.loads(result.stdout).get('status')!='ok':
            raise RuntimeError('Managed logging status failed')


def expire_logging_views(root, backup):
    """Volt partial changes need parent-cache expiry; retain generated files privately."""
    saved=backup/'compiled-views'
    for name in ('index','general','_logging_plan'):
        relative='var/lib/php/cache/_usr_local_opnsense_mvc_app_views_opnsense_openwrtadmin_'+name+'.volt.php'
        path=release.checked_path(root,relative)
        if path.exists():
            saved.mkdir(mode=0o700,exist_ok=True)
            shutil.move(str(path),str(saved/path.name))


def deploy(bundle, root, approved, backup, service, lint=lint_bundle, migration=None, activation=None):
    """Called with trusted hooks in tests; CLI permits only the live root."""
    if activation not in (None, LOGGING_PREVIEW, LOGGING_MANAGED):
        raise ValueError('Unreviewed activation profile')
    if migration not in (None, DASHBOARD_MIGRATION):
        raise ValueError('Unreviewed database migration')
    root = Path(root).resolve(); bundle = Path(bundle).resolve(); backup = Path(backup).absolute()
    if backup.exists() or backup.is_symlink(): raise ValueError('Backup directory already exists')
    release.checked_path(Path('/'), str(backup).lstrip('/'))
    if not backup.parent.is_dir() or backup.parent.is_symlink():
        raise ValueError('Existing non-symlink backup parent required')
    if bundle == backup or bundle in backup.parents: raise ValueError('Backup cannot be inside bundle')
    manifest = release.verify(bundle)
    current = release.preflight(bundle, root)
    if current != approved: raise ValueError('Installed files or approved release plan changed')
    changed = [r for r in current['files'] if r['action'] != 'unchanged']
    if not changed: return {'status': 'no_change'}
    # Narrow rollout: refuse service hooks, PHP/ACL/model/configd/syslog changes.
    unsupported = [r['path'] for r in changed if not (
        r['path'] == release.SCRIPTS + 'broker.py' or r['path'].startswith(LIVE_PREFIX) or
        (activation == LOGGING_PREVIEW and r['path'] in LOGGING_PATHS) or
        (activation == LOGGING_MANAGED and r['path'] in MANAGED_PATHS))]
    if unsupported: raise ValueError('Unsupported activation scope: ' + ', '.join(unsupported))
    payload = {r['path']: release.checked_path(bundle, 'payload/' + r['path']).read_bytes()
               for r in manifest['files']}
    modes = {r['path']: r['mode'] for r in manifest['files']}
    # Validate the captured bytes from a private staging directory, not a
    # mutable source path that might change between verification and lint.
    with tempfile.TemporaryDirectory(prefix='openwrt-admin-lint-') as scratch:
        for row in manifest['files']:
            atomic_write(Path(scratch) / 'payload' / row['path'],
                         payload[row['path']], row['mode'])
        lint(Path(scratch), manifest)
    # Pin validated bytes even if the source directory changes later.
    if any(release.digest(payload[r['path']]) != r['sha256'] for r in manifest['files']):
        raise ValueError('Bundle changed during validation')
    if activation == LOGGING_PREVIEW:
        action_path = 'usr/local/opnsense/service/conf/actions.d/actions_openwrtadmin.conf'
        if action_path in payload:
            target = release.checked_path(root, action_path)
            old_actions = target.read_bytes()
            addition = b'\n[logging-preview]\ncommand:/usr/local/bin/python3 /usr/local/opnsense/scripts/OPNsense/OpenWrtAdmin/ap_syslog_config.py --preview-json\nparameters:\ntype:script_output\nmessage:Preview centralized AP logging from saved inventory (read-only)\n'
            if payload[action_path] not in (old_actions, old_actions.rstrip(b'\n') + b'\n' + addition):
                raise ValueError('Only fixed read-only logging action may be appended')
    if activation == LOGGING_MANAGED:
        saved=release.checked_path(root,'var/db/openwrt-admin/ap-logging/state.json')
        if saved.exists() and json.loads(saved.read_text()).get('enabled'):
            raise ValueError('Restore forwarding and disable collector before this deployment profile')
        action_path='usr/local/opnsense/service/conf/actions.d/actions_openwrtadmin.conf'
        if action_path in payload:
            validate_managed_actions(release.checked_path(root,action_path).read_bytes(),payload[action_path])
    service.before()
    records = []
    for row in changed:
        path = release.checked_path(root, row['path'])
        old = metadata(path)
        records.append({'path': row['path'], 'old': old,
                        'new_sha256': row['release_sha256'],
                        'new_mode': modes[row['path']]})
    # Require enough space for snapshot, old/new files and a 16MiB reserve.
    db = release.checked_path(root, DB)
    need = sum(len(payload[r['path']]) for r in changed) * 3
    need += (db.stat().st_size * 2 if db.exists() else 0) + 16 * 1024 * 1024
    if shutil.disk_usage(backup.parent).free < need: raise ValueError('Insufficient backup storage')
    backup.mkdir(mode=0o700)
    journal = {'status': 'prepared', 'commit': manifest['commit'], 'files': records,
               'database_restore': 'manual-only; retain backward-compatible additive column',
               'migration': migration, 'error_type': None}
    def save():
        atomic_write(backup / 'journal.json', (json.dumps(journal, indent=2)+'\n').encode(), 0o600)
    for row in records:
        if row['old'] is not None:
            data = release.checked_path(root, row['path']).read_bytes()
            if release.digest(data) != row['old']['sha256']: raise ValueError('Backup source drift')
            p = backup / 'files' / row['path']
            p.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            atomic_write(p, data, 0o600)
    save()
    applied = []; stop_attempted = False
    try:
        stop_attempted = True
        service.stop()
        snapshot_db(root, backup)
        if release.preflight(bundle, root) != approved: raise ValueError('Target drift before write')
        # Include modes/ownership in the drift guard, not just file hashes.
        for row in records:
            if metadata(release.checked_path(root, row['path'])) != row['old']:
                raise ValueError('Destination metadata changed')
        journal['status'] = 'installing'; save()
        for row in records:
            path = release.checked_path(root, row['path'])
            old = row['old']
            # Record intent before replacement so a post-replace failure is recoverable.
            applied.append(row)
            journal['write_intent'] = row['path']; save()
            atomic_write(path, payload[row['path']], row['new_mode'],
                         old['uid'] if old else 0, old['gid'] if old else 0)
            journal['applied'] = [item['path'] for item in applied]; save()
        if migration:
            journal['migration_result'] = migrate_dashboard(root); save()
        if activation == LOGGING_MANAGED: expire_logging_views(root,backup)
        service.start(); service.health()
        journal['status'] = 'verified_backend'; save()
        return {'status': 'verified_backend', 'changed': len(records), 'backup': str(backup),
                'ui_check_required': True}
    except Exception as exc:
        journal['error_type'] = type(exc).__name__
        journal['status'] = 'rolling_back'; save()
        try:
            if applied:
                # Do not replace files under a still-running new broker.
                service.stop()
                for row in reversed(applied):
                    path = release.checked_path(root, row['path']); old = row['old']
                    now = metadata(path)
                    if now == old: continue
                    if (now is None or now['sha256'] != row['new_sha256']
                            or now['mode'] != row['new_mode']):
                        raise RuntimeError('Rollback conflict; refusing to overwrite external edits')
                    if old is None: path.unlink()
                    else:
                        data = release.checked_path(backup, 'files/' + row['path']).read_bytes()
                        if release.digest(data) != old['sha256']: raise RuntimeError('Corrupt backup')
                        atomic_write(path, data, old['mode'], old['uid'], old['gid'])
            if stop_attempted:
                service.start(); service.health()
            journal['status'] = 'rolled_back'; save()
        except Exception as rollback_error:
            journal['status'] = 'rollback_failed'
            journal['rollback_error_type'] = type(rollback_error).__name__; save()
            raise RuntimeError('Deployment AND rollback failed; inspect restricted backup journal') from rollback_error
        raise RuntimeError('Deployment aborted; managed writes rolled back and backend health restored') from exc


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('bundle', type=Path); p.add_argument('--plan', required=True, type=Path)
    p.add_argument('--backup', required=True, type=Path)
    p.add_argument('--approve-live', action='store_true')
    p.add_argument('--activation', choices=[LOGGING_PREVIEW,LOGGING_MANAGED])
    schema = p.add_mutually_exclusive_group(required=True)
    schema.add_argument('--assert-no-schema-change', action='store_true')
    schema.add_argument('--migration', choices=[DASHBOARD_MIGRATION])
    args = p.parse_args()
    if not args.approve_live:
        p.error('Explicit --approve-live required')
    if platform.system() != 'FreeBSD' or os.geteuid() != 0 or not Path('/usr/local/sbin/opnsense-version').exists():
        p.error('Only a root OPNsense shell is supported')
    lock = Path('/var/run/openwrt-admin-deploy.lock')
    if lock.is_symlink(): p.error('Symlink lock refused')
    with lock.open('a') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = deploy(args.bundle, Path('/'), json.loads(args.plan.read_text()), args.backup, ManagedLoggingService() if args.activation==LOGGING_MANAGED else LoggingPreviewService() if args.activation else LiveService(), migration=args.migration, activation=args.activation)
        print(json.dumps(result))


if __name__ == '__main__': main()
