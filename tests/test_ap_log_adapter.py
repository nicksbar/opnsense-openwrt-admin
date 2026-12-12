import importlib.util
import json
import pathlib
import tempfile
import unittest

BASE = pathlib.Path(__file__).resolve().parents[1] / 'src/opnsense/scripts/OPNsense/OpenWrtAdmin'
def module(name):
    spec = importlib.util.spec_from_file_location(name, BASE / (name + '.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

adapter, logs = module('ap_log_adapter'), module('ap_logs')

class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = logs.APLogStore(str(pathlib.Path(self.tmp.name) / 'logs.sqlite'),
                                    {'192.0.2.4': 'up', '192.0.2.16': 'down'}, clock=lambda: 1000,
                                    retention_seconds=100)

    def record(self, **changes):
        row = dict(peer='192.0.2.4', receipt='1970-01-01T00:16:30Z',
                   hostname='untrusted', message='ath11k firmware crashed password=test')
        row.update(changes)
        return json.dumps(row)

    def test_receipt_identity_category_and_redaction(self):
        self.assertEqual(adapter.import_batch(self.store, 'up', [self.record()])['accepted'], 1)
        row = self.store.query()[0]
        self.assertEqual(row['received_at'], 990)
        self.assertEqual(row['router_uuid'], 'up')
        self.assertEqual(row['category'], 'wifi_driver')
        self.assertNotIn('test', row['message'])

    def test_cross_ap_spoofed_hostname_and_unknown_peer(self):
        for peer in ['192.0.2.16', '192.0.2.9', 'invalid']:
            self.assertEqual(adapter.import_batch(self.store, 'up', [self.record(peer=peer)])['rejected'], 1)
        self.assertEqual(self.store.query(), [])

    def test_invalid_records(self):
        for record in ['[]', 'null', '{', b'\xff', 'x' * 16385,
                       self.record(receipt='bad'), self.record(receipt='1970-01-01T00:16:30'),
                       self.record(message=[]), self.record(receipt='1970-01-01T00:20:00Z')]:
            self.assertEqual(adapter.import_batch(self.store, 'up', [record])['rejected'], 1)

    def test_old_records_do_not_become_fresh(self):
        self.assertEqual(adapter.import_batch(self.store, 'up',
                         [self.record(receipt='1970-01-01T00:01:00Z')])['expired'], 1)
        self.assertEqual(self.store.query(), [])

    def test_budget_does_not_lose_next_record(self):
        records = iter([self.record(), self.record()])
        self.assertEqual(adapter.import_batch(self.store, 'up', records, max_records=1)['accepted'], 1)
        self.assertEqual(next(records), self.record())

    def test_bad_budget_and_unknown_owner(self):
        for value in [0, 501, True]:
            with self.assertRaises(ValueError):
                adapter.import_batch(self.store, 'up', [], value)
        with self.assertRaises(ValueError):
            adapter.import_batch(self.store, 'missing', [])

    def test_store_rejects_invalid_receipts(self):
        for value in [True, float('nan'), float('inf'), 1001, 1, '990']:
            self.assertFalse(self.store.ingest('192.0.2.4', 'message', received_at=value))

    def test_storage_error_propagates(self):
        def fail(*a, **kw):
            raise OSError('disk full')
        self.store.ingest = fail
        with self.assertRaises(OSError):
            adapter.import_batch(self.store, 'up', [self.record()])

    def test_native_program_context_is_preserved_for_classification(self):
        record=self.record(message='AP-STA-CONNECTED',program='hostapd')
        self.assertEqual(adapter.import_batch(self.store,'up',[record])['accepted'],1)
        row=self.store.query()[0]
        self.assertTrue(row['message'].startswith('hostapd: '))
        self.assertEqual(row['category'],'authentication')

    def test_invalid_program_is_rejected(self):
        self.assertEqual(adapter.import_batch(self.store,'up',[self.record(program=[])])['rejected'],1)
