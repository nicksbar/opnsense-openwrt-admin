import importlib.util
import pathlib
import sqlite3
import tempfile
import unittest

PATH = pathlib.Path(__file__).resolve().parents[1] / 'src/opnsense/scripts/OPNsense/OpenWrtAdmin/ap_logs.py'
spec = importlib.util.spec_from_file_location('ap_logs', PATH)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class LogsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.now = 10000
        self.store = m.APLogStore(str(pathlib.Path(self.tmp.name) / 'logs.sqlite'),
                                 {'192.0.2.4': 'example-a', '192.0.2.16': 'example-b'},
                                 max_rows=3, retention_seconds=100, clock=lambda: self.now)

    def test_allowlist(self):
        for peer in ('192.0.2.2', 'not-an-ip'):
            self.assertFalse(self.store.ingest(peer, 'example-a kernel crash'))
        self.assertEqual(self.store.query(), [])

    def test_payload_hostname_cannot_select_ap(self):
        self.store.ingest('192.0.2.4', '<3>example-b hostapd: handshake failed')
        row = self.store.query()[0]
        self.assertEqual(row['router_uuid'], 'example-a')
        self.assertEqual(row['category'], 'authentication')

    def test_categories(self):
        examples = {'ath11k firmware crashed': 'wifi_driver', 'Out of memory: Killed process': 'memory',
                    'DFS-CAC-COMPLETED': 'dfs', 'eth0: Link is Down': 'uplink',
                    'Linux version 6.12': 'boot', 'ordinary message': 'other'}
        for text, expected in examples.items():
            self.assertEqual(m.classify(text), expected)

    def test_redaction(self):
        self.store.ingest('192.0.2.4', 'password="two words" psk=abc token:xyz sae_password=foo')
        msg = self.store.query()[0]['message']
        for secret in ('two words', 'abc', 'xyz', 'foo'):
            self.assertNotIn(secret, msg)
        self.assertEqual(msg.count('[redacted]'), 4)

    def test_private_key_and_controls(self):
        self.assertEqual(m.sanitize('-----BEGIN OPENSSH PRIVATE KEY-----\nabc'), '[private key record omitted]')
        self.assertEqual(m.sanitize(b'a\x00\nb'), 'a  b')
        self.assertNotIn('\n', m.sanitize(b'bad\xff\n'))

    def test_size_limits(self):
        self.assertFalse(self.store.ingest('192.0.2.4', b'x' * 8193))
        self.assertTrue(self.store.ingest('192.0.2.4', 'é' * 4096))
        self.assertLessEqual(len(self.store.query()[0]['message'].encode()), 4096)
        self.assertFalse(self.store.ingest('192.0.2.4', '  \n'))

    def test_row_limit(self):
        for i in range(10):
            self.store.ingest('192.0.2.4', str(i))
        self.assertEqual([r['message'] for r in self.store.query()], ['9', '8', '7'])

    def test_expiry_uses_receive_time_even_without_ingestion(self):
        self.store.ingest('192.0.2.4', 'Jan 1 1970 hostapd message')
        self.now += 101
        self.assertEqual(self.store.query(), [])

    def test_filter_and_cursor(self):
        self.store.ingest('192.0.2.4', 'hostapd: handshake')
        self.store.ingest('192.0.2.16', 'DFS-RADAR-DETECTED')
        self.store.ingest('192.0.2.4', 'ath11k error')
        self.assertEqual(len(self.store.query(router_uuid='example-a')), 2)
        self.assertEqual(len(self.store.query(category='dfs')), 1)
        newest = self.store.query(limit=1)[0]
        self.assertEqual(len(self.store.query(before_id=newest['id'])), 2)
        self.assertEqual(self.store.query(router_uuid="' OR 1=1 --"), [])

    def test_invalid_queries(self):
        for kwargs in ({'limit': 501}, {'limit': True}, {'category': 'made-up'}, {'before_id': -1}):
            with self.assertRaises(ValueError):
                self.store.query(**kwargs)

    def test_persistence(self):
        self.store.ingest('192.0.2.4', 'ath11k error')
        second = m.APLogStore(self.store.path, self.store.sources, clock=lambda: self.now)
        self.assertEqual(second.query()[0]['message'], 'ath11k error')

    def test_empty_retention_does_not_reuse_snapshot_or_cursor_ids(self):
        for i in range(3):
            self.store.ingest('192.0.2.4', f'old-{i}')
        snapshot=self.store.search(row_count=25)['snapshot']
        self.now+=101
        self.assertEqual(self.store.query(),[])
        reopened=m.APLogStore(self.store.path,self.store.sources,retention_seconds=100,
                             clock=lambda:self.now)
        reopened.ingest('192.0.2.4','new')
        self.assertGreater(reopened.query()[0]['id'],snapshot)
        self.assertEqual(reopened.search(row_count=25,snapshot=snapshot)['rows'],[])
        self.assertEqual(reopened.query(before_id=snapshot),[])

    def test_legacy_schema_migration_preserves_ids_and_old_writers(self):
        path=str(pathlib.Path(self.tmp.name)/'legacy.sqlite')
        with sqlite3.connect(path) as db:
            db.execute('''CREATE TABLE ap_logs(id INTEGER PRIMARY KEY,
                received_at REAL NOT NULL, router_uuid TEXT NOT NULL,
                peer_ip TEXT NOT NULL, category TEXT NOT NULL, message TEXT NOT NULL)''')
            db.execute("INSERT INTO ap_logs VALUES(41,10000,'example-a','192.0.2.4','other','legacy')")
        store=m.APLogStore(path,self.store.sources,retention_seconds=100,clock=lambda:self.now)
        row=store.query()[0]
        self.assertEqual((row['id'],row['message'],row['severity'],row['hostname'],row['transport']),
                         (41,'legacy',None,None,None))
        self.now+=101
        self.assertEqual(store.query(),[])
        store=m.APLogStore(path,self.store.sources,retention_seconds=100,clock=lambda:self.now)
        with sqlite3.connect(path) as db:
            db.execute('''INSERT INTO ap_logs(received_at,router_uuid,peer_ip,category,message)
                VALUES(?,'example-a','192.0.2.4','other','old writer')''',(self.now,))
        self.assertEqual(store.query()[0]['id'],42)
        self.assertEqual(store.search(row_count=25,snapshot=41)['rows'],[])


if __name__ == '__main__':
    unittest.main()
