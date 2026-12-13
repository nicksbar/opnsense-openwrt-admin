import importlib.util
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location('local_install', SCRIPTS / 'install.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class FakeService:
    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    def lint(self, *args): self.calls.append('lint')
    def stop(self): self.calls.append('stop')
    def start(self): self.calls.append('start')
    def health(self):
        self.calls.append('health')
        if self.fail: raise RuntimeError('synthetic health failure')


class InstallTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.root = self.base / 'root'; self.root.mkdir()
        self.bundle = self.base / 'bundle'
        self.rel = m.release.SCRIPTS + 'broker.py'
        self.payload = self.bundle / 'payload' / self.rel
        self.payload.parent.mkdir(parents=True)
        self.payload.write_bytes(b'# new\n')
        self.row = dict(path=self.rel, sha256=m.release.digest(self.payload.read_bytes()), size=6, mode=0o644)
        self.manifest = {'files': [self.row]}
        self.target = self.root / self.rel
        self.backup = self.base / 'backup'

    def install(self, service):
        # Test roots are portable to non-root CI; assert intended ownership separately.
        original = m.tx.atomic_write
        def write(path, data, mode, uid=None, gid=None):
            return original(path, data, mode)
        with patch.object(m.tx, 'atomic_write', side_effect=write):
            return m.install(self.bundle, self.manifest, self.root, self.backup, service)

    def test_clean_install(self):
        service = FakeService(); self.install(service)
        self.assertEqual(self.target.read_bytes(), b'# new\n')
        self.assertEqual(service.calls, ['lint','stop','start','health'])
        self.assertIn('verified_backend', (self.backup/'manifest.json').read_text())

    def test_upgrade_preserves_private_state(self):
        self.target.parent.mkdir(parents=True); self.target.write_bytes(b'# old\n')
        state = self.root/m.STATE; state.mkdir(parents=True)
        db = state/'state.sqlite'
        with sqlite3.connect(db) as c:
            c.execute('create table sample (value)'); c.execute('insert into sample values (7)')
        self.install(FakeService())
        self.assertEqual((self.backup/'0').read_bytes(), b'# old\n')
        with sqlite3.connect(self.backup/'state/state.sqlite') as c:
            self.assertEqual(c.execute('select value from sample').fetchone()[0], 7)
        self.assertEqual((self.backup/'state/state.sqlite').stat().st_mode & 0o777, 0o600)

    def test_failure_restores_old_source(self):
        self.target.parent.mkdir(parents=True); self.target.write_bytes(b'# old\n')
        with self.assertRaises(RuntimeError): self.install(FakeService(fail=True))
        self.assertEqual(self.target.read_bytes(), b'# old\n')
        self.assertIn('rolled_back', (self.backup/'manifest.json').read_text())

    def test_first_install_failure_removes_new_source(self):
        with self.assertRaises(RuntimeError): self.install(FakeService(fail=True))
        self.assertFalse(self.target.exists())

    def test_busy_fleet_refused_before_stop(self):
        p = self.root/m.STATE/'policy/fleet-jobs/journal.sqlite'; p.parent.mkdir(parents=True)
        with sqlite3.connect(p) as c:
            c.execute('create table targets (state)'); c.execute("insert into targets values ('queued')")
        service = FakeService()
        with self.assertRaises(ValueError): self.install(service)
        self.assertEqual(service.calls, ['lint'])

    def test_lint_failure_does_not_stop(self):
        service = FakeService()
        with patch.object(service, 'lint', side_effect=ValueError('bad source')):
            with self.assertRaises(ValueError): self.install(service)
        self.assertEqual(service.calls, [])

    def test_symlink_destination_refused(self):
        self.target.parent.mkdir(parents=True); self.target.symlink_to(self.payload)
        with self.assertRaises(ValueError): self.install(FakeService())

    @unittest.skipUnless(importlib.util.find_spec("jinja2"), "Jinja2 unavailable")
    def test_native_template_not_parsed_as_plain_xml(self):
        name = 'usr/local/opnsense/service/templates/OPNsense/OpenWrtAdmin/runtime.xml'
        p = self.bundle/'payload'/name; p.parent.mkdir(parents=True)
        p.write_text('<root>{% if true %}ok{% endif %}</root>')
        with patch.object(m.tx, 'lint_bundle') as plain:
            m.lint(self.bundle, {'files':[{'path':name}]})
            plain.assert_not_called()

    def test_start_releases_logging_lock_for_native_hook(self):
        import fcntl
        with (self.base/'lock').open('w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            service = m.Service(lock)
            with patch.object(m, 'run'), patch.object(m.tx.LiveService, 'start'):
                service.start()
            with (self.base/'lock').open() as other:
                fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_stop_takes_logging_lock_before_touching_services(self):
        import fcntl
        with (self.base/'lock').open('w') as lock, (self.base/'lock').open() as other:
            fcntl.flock(other, fcntl.LOCK_EX)
            with self.assertRaises(BlockingIOError):
                m.Service(lock).stop()
