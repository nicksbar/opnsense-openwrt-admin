from contextlib import closing
import importlib.util
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import transaction as tx
sys.path.pop(0)


class FakeService:
    def __init__(self, fail_health=False):
        self.events = []; self.fail_health = fail_health
    def before(self): self.events.append('before')
    def stop(self): self.events.append('stop')
    def start(self): self.events.append('start')
    def health(self):
        self.events.append('health')
        if self.fail_health:
            self.fail_health = False
            raise RuntimeError('New service unhealthy')


class TransactionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name); self.root = self.base / 'root'; self.root.mkdir()
        self.bundle = self.base / 'release'; self.bundle.mkdir()
        self.name = tx.release.SCRIPTS + 'broker.py'
        self.path = self.root / self.name; self.path.parent.mkdir(parents=True)
        self.path.write_text('old = True\n'); self.path.chmod(0o640)
        self.payload = self.bundle / 'payload' / self.name; self.payload.parent.mkdir(parents=True)
        self.payload.write_text('new = True\n'); self.payload.chmod(0o644)
        self.manifest = {'schema': 1, 'commit': 'test', 'files': [{
            'path': self.name, 'sha256': tx.release.digest(self.payload.read_bytes()),
            'size': self.payload.stat().st_size, 'mode': 0o644}]}
        (self.bundle / 'manifest.json').write_text(json.dumps(self.manifest))
        db = self.root / tx.DB; db.parent.mkdir(parents=True)
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute('CREATE TABLE fixture (value TEXT)')
            conn.execute("INSERT INTO fixture VALUES ('private fixture')")
        self.plan = tx.release.preflight(self.bundle, self.root)
        self.backup = self.base / 'backup'
        self.service = FakeService()

    def deploy(self, **kwargs):
        return tx.deploy(self.bundle, self.root, self.plan, self.backup,
                         self.service, lint=kwargs.pop('lint', lambda *a: None), **kwargs)

    def journal(self): return json.loads((self.backup / 'journal.json').read_text())


    def test_unknown_activation_refused(self):
        with self.assertRaisesRegex(ValueError, 'Unreviewed activation'):
            self.deploy(activation='anything')

    def test_logging_profile_retains_backup_and_rollback(self):
        self.service.fail_health = True
        with self.assertRaisesRegex(RuntimeError, 'rolled back'):
            self.deploy(activation=tx.LOGGING_PREVIEW)
        self.assertEqual(self.path.read_text(), 'old = True\n')

    def test_logging_service_restarts_configd_and_checks_preview(self):
        with mock.patch.object(tx.LiveService, 'start'), mock.patch.object(tx.LiveService, 'health'), mock.patch.object(tx.subprocess, 'run') as run, mock.patch.object(tx.Path, 'read_text', return_value='[logging-preview]'):
            run.return_value.stdout = '{"preview_only":true,"schema_version":1}'
            service = tx.LoggingPreviewService()
            service.start()
            service.health()
            self.assertEqual(run.call_args_list[0].args[0], ['/usr/local/etc/rc.d/configd', 'restart'])
            run.return_value.stdout = '{}'
            with self.assertRaises(RuntimeError):
                service.health()

    def test_success_backs_up_files_database_and_metadata(self):
        result = self.deploy()
        self.assertEqual(result['status'], 'verified_backend')
        self.assertTrue(result['ui_check_required'])
        self.assertEqual(self.path.read_text(), 'new = True\n')
        self.assertEqual((self.backup / 'files' / self.name).read_text(), 'old = True\n')
        for path, mode in [(self.backup, 0o700), (self.backup/'journal.json', 0o600),
                           (self.backup/'state.sqlite', 0o600)]:
            self.assertEqual(path.stat().st_mode & 0o777, mode)
        with closing(sqlite3.connect(self.backup/'state.sqlite')) as conn, conn:
            self.assertEqual(conn.execute('SELECT value FROM fixture').fetchone()[0], 'private fixture')
        self.assertEqual(self.service.events, ['before','stop','start','health'])

    def test_activation_failure_restores_old_files_and_permissions(self):
        self.service.fail_health = True
        with self.assertRaisesRegex(RuntimeError, 'managed writes'): self.deploy()
        self.assertEqual(self.path.read_text(), 'old = True\n')
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o640)
        self.assertEqual(self.journal()['status'], 'rolled_back')
        self.assertEqual(self.service.events[-3:], ['stop','start','health'])

    def test_drift_refused_before_stop_or_backup(self):
        self.path.write_text('external change')
        with self.assertRaisesRegex(ValueError, 'plan changed'): self.deploy()
        self.assertEqual(self.service.events, [])
        self.assertFalse(self.backup.exists())

    def test_drift_after_stop_not_overwritten(self):
        def stop(): self.path.write_text('external change')
        self.service.stop = stop
        with self.assertRaisesRegex(RuntimeError, 'managed writes'): self.deploy()
        self.assertEqual(self.path.read_text(), 'external change')
        self.assertEqual(self.journal()['status'], 'rolled_back')

    def test_lint_failure_does_not_stop_service(self):
        def fail(*args): raise ValueError('Invalid source')
        with self.assertRaises(ValueError): self.deploy(lint=fail)
        self.assertEqual(self.service.events, [])
        self.assertFalse(self.backup.exists())

    def test_database_backup_failure_recovers_service_without_writes(self):
        (self.root/tx.DB).unlink()
        with self.assertRaisesRegex(RuntimeError, 'managed writes'): self.deploy()
        self.assertEqual(self.path.read_text(), 'old = True\n')
        self.assertEqual(self.service.events[-2:], ['start','health'])

    def test_external_edit_after_activation_failure_causes_conflict(self):
        def fail():
            self.path.write_text('external edit'); raise RuntimeError('activation failure')
        self.service.health = fail
        with self.assertRaisesRegex(RuntimeError, 'rollback failed'): self.deploy()
        self.assertEqual(self.path.read_text(), 'external edit')
        self.assertEqual(self.journal()['status'], 'rollback_failed')

    def test_new_file_is_removed_on_rollback(self):
        self.path.unlink(); self.plan = tx.release.preflight(self.bundle, self.root)
        self.service.fail_health = True
        with self.assertRaises(RuntimeError): self.deploy()
        self.assertFalse(self.path.exists())

    def test_existing_backup_refused(self):
        self.backup.mkdir()
        with self.assertRaises(ValueError): self.deploy()
        self.assertEqual(self.service.events, [])

    def test_double_activation_failure_retains_journal(self):
        def fail(): raise RuntimeError('unhealthy')
        self.service.health = fail
        with self.assertRaisesRegex(RuntimeError, 'rollback failed'): self.deploy()
        self.assertEqual(self.journal()['status'], 'rollback_failed')
        self.assertEqual(self.path.read_text(), 'old = True\n')

    def test_unchanged_release_does_not_restart(self):
        self.path.write_bytes(self.payload.read_bytes()); self.path.chmod(0o644)
        self.plan = tx.release.preflight(self.bundle, self.root)
        self.assertEqual(self.deploy()['status'], 'no_change')
        self.assertEqual(self.service.events, [])

    def test_sqlite_snapshot_includes_committed_wal(self):
        with closing(sqlite3.connect(self.root/tx.DB)) as conn, conn:
            conn.execute('PRAGMA journal_mode=WAL')
            conn.execute("INSERT INTO fixture VALUES ('wal fixture')"); conn.commit()
            self.deploy()
        with closing(sqlite3.connect(self.backup/'state.sqlite')) as conn, conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM fixture').fetchone()[0], 2)

    def test_unsupported_activation_scope_is_refused(self):
        name = tx.release.MVC + 'library/OPNsense/OpenWrtAdmin/test.php'
        p = self.bundle/'payload'/name; p.parent.mkdir(parents=True); p.write_text('<?php'); p.chmod(0o644)
        self.manifest['files'].append({'path': name, 'sha256': tx.release.digest(p.read_bytes()),
                                       'size': p.stat().st_size, 'mode': 0o644})
        (self.bundle/'manifest.json').write_text(json.dumps(self.manifest))
        self.plan = tx.release.preflight(self.bundle, self.root)
        with self.assertRaisesRegex(ValueError, 'Unsupported activation'): self.deploy()
        self.assertEqual(self.service.events, [])

    def test_real_lint_rejects_invalid_python(self):
        self.payload.write_text('this is not valid Python @@@')
        with self.assertRaises(SyntaxError): tx.lint_bundle(self.bundle,self.manifest)

    def dashboard_fixture(self, definition='root_used_pct INTEGER'):
        with closing(sqlite3.connect(self.root/tx.DB)) as conn, conn:
            conn.execute('CREATE TABLE router_status (router_uuid TEXT PRIMARY KEY' +
                         (', '+definition if definition else '') + ')')
            conn.execute("INSERT INTO router_status(router_uuid) VALUES ('fixture-ap')")

    def test_dashboard_migration_preserves_existing_rows(self):
        self.dashboard_fixture('')
        result = self.deploy(migration=tx.DASHBOARD_MIGRATION)
        self.assertEqual(result['status'], 'verified_backend')
        self.assertEqual(self.journal()['migration_result'], 'added_nullable_column')
        with closing(sqlite3.connect(self.root/tx.DB)) as conn, conn:
            self.assertEqual(conn.execute('SELECT router_uuid, root_used_pct FROM router_status').fetchall(),
                             [('fixture-ap', None)])
        with closing(sqlite3.connect(self.backup/'state.sqlite')) as conn, conn:
            self.assertNotIn('root_used_pct', [r[1] for r in conn.execute('PRAGMA table_info(router_status)')])

    def test_dashboard_migration_is_idempotent(self):
        self.dashboard_fixture()
        self.deploy(migration=tx.DASHBOARD_MIGRATION)
        self.assertEqual(self.journal()['migration_result'], 'already_present')

    def test_unreviewed_migration_refused_before_service_stop(self):
        with self.assertRaisesRegex(ValueError, 'Unreviewed'):
            self.deploy(migration='arbitrary')
        self.assertEqual(self.service.events, [])
        self.assertFalse(self.backup.exists())

    def test_incompatible_dashboard_column_rolls_back_files(self):
        self.dashboard_fixture('root_used_pct TEXT NOT NULL DEFAULT 0')
        with self.assertRaisesRegex(RuntimeError, 'managed writes'):
            self.deploy(migration=tx.DASHBOARD_MIGRATION)
        self.assertEqual(self.path.read_text(), 'old = True\n')
        self.assertEqual(self.journal()['status'], 'rolled_back')

    def test_failed_dashboard_activation_keeps_history_and_compatible_column(self):
        self.dashboard_fixture('')
        self.service.fail_health = True
        original_start = self.service.start
        def start():
            original_start()
            with closing(sqlite3.connect(self.root/tx.DB)) as conn, conn:
                # Represents fresh telemetry written by a briefly running broker.
                conn.execute("INSERT INTO fixture VALUES ('new telemetry')")
        self.service.start = start
        with self.assertRaisesRegex(RuntimeError, 'managed writes'):
            self.deploy(migration=tx.DASHBOARD_MIGRATION)
        self.assertEqual(self.path.read_text(), 'old = True\n')
        with closing(sqlite3.connect(self.root/tx.DB)) as conn, conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM fixture').fetchone()[0], 3)
            self.assertIsNone(conn.execute('SELECT root_used_pct FROM router_status').fetchone()[0])
        self.assertEqual(self.journal()['status'], 'rolled_back')

    def test_missing_dashboard_table_recovers_without_creating_one(self):
        with self.assertRaisesRegex(RuntimeError, 'managed writes'):
            self.deploy(migration=tx.DASHBOARD_MIGRATION)
        with closing(sqlite3.connect(self.root/tx.DB)) as conn, conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE name='router_status'").fetchone()[0], 0)
        self.assertEqual(self.journal()['status'], 'rolled_back')

    def test_managed_profile_refuses_active_collector(self):
        saved=self.root/'var/db/openwrt-admin/ap-logging/state.json'
        saved.parent.mkdir();saved.write_text('{"enabled":true}')
        with self.assertRaisesRegex(ValueError,'disable collector'):
            self.deploy(activation=tx.LOGGING_MANAGED)
        self.assertEqual(self.service.events,[])

    def test_managed_actions_allow_only_fixed_commands(self):
        old=b'[status]\ncommand:existing\nparameters:\ntype:script_output\nmessage:old\n'
        new=old+b'\n[logging-test]\ncommand:/usr/local/bin/python3 /usr/local/opnsense/scripts/OPNsense/OpenWrtAdmin/ap_logging.py test\nparameters:%s\ntype:script_output\nmessage:test\n'
        tx.validate_managed_actions(old,new)
        for bad in [new.replace(b' test\n',b' test; reboot\n'),
                    new.replace(b'parameters:%s\n',b'parameters:%s %s\n'),
                    new.replace(b'command:existing',b'command:modified')]:
            with self.assertRaises(ValueError):tx.validate_managed_actions(old,bad)

    def test_logging_view_expiry_is_scoped_and_backed_up(self):
        cache=self.root/'var/lib/php/cache';cache.mkdir(parents=True)
        name='_usr_local_opnsense_mvc_app_views_opnsense_openwrtadmin_general.volt.php'
        (cache/name).write_text('compiled template');(cache/'unrelated.php').write_text('keep')
        self.backup.mkdir()
        tx.expire_logging_views(self.root,self.backup)
        self.assertFalse((cache/name).exists())
        self.assertEqual((self.backup/'compiled-views'/name).read_text(),'compiled template')
        self.assertTrue((cache/'unrelated.php').exists())

    def test_logging_cache_symlink_is_refused(self):
        cache=self.root/'var/lib/php/cache';cache.mkdir(parents=True)
        (cache/'_usr_local_opnsense_mvc_app_views_opnsense_openwrtadmin_general.volt.php').symlink_to(self.path)
        self.backup.mkdir()
        with self.assertRaises(ValueError):tx.expire_logging_views(self.root,self.backup)
