import importlib.util
import json
import os
import pathlib
import sys
import tempfile
import unittest
from unittest.mock import patch

BASE = pathlib.Path(__file__).resolve().parents[1] / 'src/opnsense/scripts/OPNsense/OpenWrtAdmin'
sys.path.insert(0, str(BASE))
import ap_logs
import ap_log_importer as importer

UP = '00000000-0000-0000-0000-000000000001'
DOWN = '00000000-0000-0000-0000-000000000002'

class ImporterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)
        self.store = ap_logs.APLogStore(str(self.root / 'state.sqlite'),
                                       {'192.0.2.4': UP, '192.0.2.16': DOWN},
                                       clock=lambda: 1000, retention_seconds=100)
        subject = 'openwrt_ap_' + UP.replace('-', '')
        self.directory = self.root / subject
        self.directory.mkdir(mode=0o700)
        self.path = self.directory / (subject + '_20261212.log')
        self.path.touch(mode=0o600)

    def record(self, message='hostapd handshake complete', **changes):
        row = dict(peer='192.0.2.4', receipt='1970-01-01T00:16:30Z', message=message)
        row.update(changes)
        return (json.dumps(row) + '\n').encode()

    def run_import(self, **kw):
        return importer.import_file(self.store, self.root, UP, self.path.name, **kw)

    def test_restart_does_not_reimport(self):
        self.path.write_bytes(self.record())
        self.assertEqual(self.run_import()['accepted'], 1)
        self.assertEqual(self.run_import()['accepted'], 0)
        self.assertEqual(len(self.store.query()), 1)

    def test_append(self):
        self.path.write_bytes(self.record())
        self.run_import()
        with self.path.open('ab') as out: out.write(self.record('radar detected'))
        self.assertEqual(self.run_import()['accepted'], 1)
        self.assertEqual(len(self.store.query()), 2)

    def test_rename_keeps_inode_cursor_and_new_file_is_read(self):
        self.path.write_bytes(self.record())
        self.run_import()
        moved = self.path.with_name(self.path.name + '.1')
        self.path.rename(moved)
        self.assertEqual(importer.import_file(self.store, self.root, UP, moved.name)['accepted'], 0)
        self.path.write_bytes(self.record('new event'))
        self.assertEqual(self.run_import()['accepted'], 1)

    def test_truncate_and_regrow_different_content(self):
        self.path.write_bytes(self.record('old message'))
        self.run_import()
        self.path.write_bytes(self.record('brand new and longer message'))
        self.assertEqual(self.run_import()['accepted'], 1)

    def test_partial_record_waits(self):
        raw = self.record()
        self.path.write_bytes(raw[:-8])
        self.assertEqual(self.run_import()['accepted'], 0)
        with self.path.open('ab') as out: out.write(raw[-8:])
        self.assertEqual(self.run_import()['accepted'], 1)

    def test_oversized_drain_persists_between_calls(self):
        self.path.write_bytes(b'x' * 50000 + b'\n' + self.record())
        total = {'accepted': 0, 'rejected': 0}
        for _ in range(6):
            batch = self.run_import(max_records=1)
            for key in total: total[key] += batch[key]
        self.assertEqual(total, {'accepted': 1, 'rejected': 1})

    def test_record_budget_leaves_next_event(self):
        self.path.write_bytes(self.record() * 3)
        self.assertEqual(self.run_import(max_records=1)['accepted'], 1)
        self.assertEqual(self.run_import()['accepted'], 2)

    def test_byte_budget(self):
        self.path.write_bytes(self.record() * 300)
        result = self.run_import(max_bytes=16385)
        self.assertLessEqual(result['bytes_read'], 16385)
        self.assertGreater(result['accepted'], 0)
        self.assertLess(result['accepted'], 300)
        self.run_import()
        self.assertEqual(len(self.store.query(limit=500)), 300)

    def test_transaction_rolls_back_checkpoint_and_events(self):
        self.path.write_bytes(self.record() * 2)
        original = self.store._ingest
        count = 0
        def fail(*args, **kwargs):
            nonlocal count
            count += 1
            if count == 2: raise OSError('simulated full disk')
            return original(*args, **kwargs)
        with patch.object(self.store, '_ingest', fail):
            with self.assertRaises(OSError): self.run_import()
        self.assertEqual(self.store.query(), [])
        self.assertEqual(self.run_import()['accepted'], 2)
        self.assertEqual(self.run_import()['accepted'], 0)

    def test_malformed_and_wrong_owner_advance_without_ingesting(self):
        self.path.write_bytes(b'{bad}\n' + self.record(peer='192.0.2.16'))
        self.assertEqual(self.run_import()['rejected'], 2)
        self.assertEqual(self.run_import()['rejected'], 0)
        self.assertEqual(self.store.query(), [])

    def test_file_and_directory_symlinks_refused(self):
        self.path.unlink()
        self.path.symlink_to(self.root / 'state.sqlite')
        with self.assertRaises(OSError): self.run_import()
        self.path.unlink()
        self.directory.rmdir()
        self.directory.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(OSError): self.run_import()

    def test_fifo_and_hardlink_refused(self):
        self.path.unlink()
        os.mkfifo(self.path, 0o600)
        with self.assertRaises(ValueError): self.run_import()
        self.path.unlink()
        os.link(self.root / 'state.sqlite', self.path)
        with self.assertRaises(ValueError): self.run_import()

    def test_unsafe_permissions_refused(self):
        self.path.chmod(0o666)
        with self.assertRaises(ValueError): self.run_import()
        self.path.chmod(0o600)
        self.directory.chmod(0o777)
        with self.assertRaises(ValueError): self.run_import()

    def test_paths_and_budgets(self):
        for name in ['../state.sqlite', self.path.name + '.gz', 'unrelated.log']:
            with self.assertRaises(ValueError): importer.import_file(self.store, self.root, UP, name)
        for kw in [{'max_records': 0}, {'max_records': True}, {'max_bytes': 1}]:
            with self.assertRaises(ValueError): self.run_import(**kw)
