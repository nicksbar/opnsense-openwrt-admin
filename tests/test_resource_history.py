import json
from pathlib import Path
import sqlite3
import sys
import unittest
from datetime import datetime, timezone, timedelta
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src/opnsense/scripts/OPNsense/OpenWrtAdmin'))
import resource_history as h


class ResourceHistoryTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        h.initialize(self.db)

    def item(self, at='2026-12-01T12:00:00+00:00', available=20, reachable=1, uptime=1000, router='ap-a'):
        return dict(router_uuid=router, updated_at=at, reachable=reachable, uptime_seconds=uptime,
            load_1m=0.5, root_used_pct=12,
            resource_metrics=h.memory_metrics({'memory': {'total': 100, 'available': available,
                                                         'free': 5, 'cached': 50}}))

    def rows(self, start='2026-12-01T00:00:00+00:00', end='2026-12-02T00:00:00+00:00', routers=None):
        return h.read(self.db, start, end, routers or [])

    def test_five_minute_buckets_and_interval_transitions_preserve_history(self):
        for minute in [0, 1, 5]:
            h.write(self.db, self.item(at=f'2026-12-01T12:{minute:02d}:00+00:00'), interval_minutes=5)
        rows = self.rows()['rows']
        self.assertEqual([r['samples'] for r in rows], [2, 1])
        self.assertEqual([r['resolution_seconds'] for r in rows], [300, 300])
        # Coarsening cannot overlap the preceding five-minute bucket.
        h.write(self.db, self.item(at='2026-12-01T12:11:00+00:00'), interval_minutes=60)
        rows = self.rows()['rows']
        self.assertEqual(rows[-1]['hour_bucket'], '2026-12-01T12:10:00+00:00')
        self.assertEqual(rows[-1]['resolution_seconds'], 3000)
        # A finer preference finishes that partial bucket before taking effect.
        h.write(self.db, self.item(at='2026-12-01T12:12:00+00:00'), interval_minutes=1)
        h.write(self.db, self.item(at='2026-12-01T13:00:00+00:00'), interval_minutes=1)
        rows = self.rows()['rows']
        self.assertEqual(rows[-2]['samples'], 2)
        self.assertEqual(rows[-1]['resolution_seconds'], 60)

    def test_legacy_hourly_payload_and_invalid_intervals(self):
        h.write(self.db, self.item())
        payload = json.loads(self.db.execute('SELECT payload FROM router_resource_hourly').fetchone()[0])
        del payload['resolution_seconds']
        self.db.execute('UPDATE router_resource_hourly SET payload=?', (json.dumps(payload),))
        h.write(self.db, self.item(at='2026-12-01T12:30:00+00:00'), interval_minutes=5)
        h.write(self.db, self.item(at='2026-12-01T13:00:00+00:00'), interval_minutes=5)
        self.assertEqual([r['samples'] for r in self.rows()['rows']], [2, 1])
        for value in [0, 61, True, '5', 1.5]:
            with self.assertRaises(ValueError):
                h.write(self.db, self.item(), interval_minutes=value)

    def test_native_setting_is_projected_and_bounded(self):
        from xml.etree import ElementTree as ET
        root = Path(__file__).resolve().parents[1] / 'src/opnsense'
        model = ET.parse(root / 'mvc/app/models/OPNsense/OpenWrtAdmin/OpenWrtAdmin.xml')
        field = model.find('.//settings/resource_interval_minutes')
        self.assertEqual([field.findtext(k) for k in ['Default', 'MinimumValue', 'MaximumValue']], ['5', '1', '60'])
        template = (root / 'service/templates/OPNsense/OpenWrtAdmin/runtime.xml').read_text()
        self.assertIn("settings.get('resource_interval_minutes', '') | e", template)
        form = ET.parse(root / 'mvc/app/controllers/OPNsense/OpenWrtAdmin/forms/general.xml')
        self.assertTrue(any(f.findtext('id') == 'settings.resource_interval_minutes' for f in form.findall('field')))

    def test_native_available_is_not_raw_free_or_cache(self):
        m = h.memory_metrics({'memory': dict(total=100, available=80, free=1, cached=79)})
        self.assertEqual(m['available_pct'], 80)
        self.assertEqual(m['free_bytes'], 1)
        self.assertNotIn('used_bytes', m)
        for available in [None, -1, 101, float('nan'), float('inf'), '20', True]:
            m = h.memory_metrics({'memory': dict(total=100, available=available)})
            self.assertIsNone(m['available_pct'])
            self.assertIsNone(m['available_bytes'])
        self.assertIsNone(h.memory_metrics({'memory': []})['available_pct'])
        self.assertIsNone(h.memory_metrics({'memory': {'total': 0, 'available': 0}})['available_pct'])
        self.assertEqual(h.memory_metrics({'memory': {'total': 100, 'available': 0}})['available_pct'], 0)

    def test_extrema_counts_weighted_means_and_unreachable_samples(self):
        for minute, value, reachable in [(0, 40, 1), (1, 0, 1), (2, 80, 0), (3, None, 1)]:
            h.write(self.db, self.item(at=f'2026-12-01T12:{minute:02d}:00+00:00', available=value, reachable=reachable))
        row = self.rows()['rows'][0]
        self.assertEqual(row['samples'], 4)
        self.assertEqual(row['reachable_samples'], 3)
        self.assertEqual(row['metrics']['available_pct'], dict(min=0, max=40, mean=20, count=2))
        self.assertEqual(row['critical_samples'], 1)
        self.assertEqual(row['warning_samples'], 1)
        self.assertEqual(row['metrics']['load_1m']['count'], 3)

    def test_missing_memory_unknown_unreachable_and_hour_gap_not_backfilled(self):
        h.write(self.db, self.item(available=None))
        h.write(self.db, self.item(at='2026-12-01T14:00:00+00:00', reachable=0))
        rows = self.rows()['rows']
        self.assertEqual(len(rows), 2)
        self.assertNotIn('available_pct', rows[0]['metrics'])
        self.assertEqual(rows[1]['metrics'], {})
        self.assertTrue(all(row['critical_samples'] == 0 for row in rows))
        self.assertEqual(self.rows(routers=['unknown'])['rows'], [])

    def test_duplicate_backwards_time_and_timezone_are_not_double_counted(self):
        item = self.item();self.assertTrue(h.write(self.db, item))
        self.assertFalse(h.write(self.db, item))
        item['updated_at'] = '2026-12-01T11:59:00+00:00'
        self.assertFalse(h.write(self.db, item))
        item['updated_at'] = '2026-12-01T14:01:00+02:00'
        self.assertTrue(h.write(self.db, item))
        self.assertEqual(self.rows()['rows'][0]['samples'], 2)

    def test_uptime_reset_crosses_hour_and_outage_without_inventing_reboot_cause(self):
        h.write(self.db, self.item(uptime=30000))
        h.write(self.db, self.item(at='2026-12-01T13:00:00+00:00', reachable=0, uptime=None))
        h.write(self.db, self.item(at='2026-12-01T14:00:00+00:00', uptime=20))
        rows = self.rows()['rows']
        self.assertEqual([r['uptime_resets'] for r in rows], [0, 0, 1])
        self.assertNotIn('last_uptime', rows[-1])

    def test_policy_at_collection_not_retroactive(self):
        h.write(self.db, self.item(available=15), warning=20, critical=10)
        h.write(self.db, self.item(at='2026-12-01T12:01:00+00:00', available=15), warning=10, critical=5)
        row = self.rows()['rows'][0]
        self.assertEqual(row['warning_samples'], 1)
        self.assertEqual(row['last_warning_pct'], 10)

    def test_row_byte_and_age_caps_do_not_touch_other_history(self):
        self.db.execute('CREATE TABLE fleet_fixture (value TEXT)')
        self.db.execute("INSERT INTO fleet_fixture VALUES('keep')")
        for hour in range(5):h.write(self.db, self.item(at=f'2026-12-01T{hour:02d}:00:00+00:00'))
        now=datetime(2026,12,2,tzinfo=timezone.utc)
        h.prune(self.db, now, 90, max_rows=3)
        self.assertEqual(len(self.rows()['rows']),3)
        size=self.db.execute('SELECT length(CAST(payload AS BLOB)) FROM router_resource_hourly LIMIT 1').fetchone()[0]
        h.prune(self.db, now, 90, max_bytes=size+5)
        self.assertLessEqual(self.db.execute('SELECT coalesce(sum(length(CAST(payload AS BLOB))),0) FROM router_resource_hourly').fetchone()[0],size+5)
        self.assertEqual(self.db.execute('SELECT value FROM fleet_fixture').fetchone()[0],'keep')
        h.prune(self.db, now+timedelta(days=91), 90)
        self.assertEqual(self.rows()['rows'],[])

    def test_query_cap_and_range_are_explicit_not_silent(self):
        for hour in range(4):h.write(self.db,self.item(at=f'2026-12-01T{hour:02d}:00:00+00:00'))
        with mock.patch.object(h,'QUERY_LIMIT',2):
            result=self.rows(start='2025-01-01T00:00:00+00:00')
        self.assertTrue(result['range_clipped']);self.assertTrue(result['truncated'])
        self.assertEqual(len(result['rows']),2)
        self.assertIn('02:00:00',result['rows'][0]['hour_bucket'])
        self.assertEqual(self.rows(routers=['ap-a'])['rows'][-1]['router_uuid'],'ap-a')

    def test_additive_upgrade_preserves_legacy_table(self):
        self.db.execute('CREATE TABLE legacy_stats (samples INTEGER)')
        self.db.execute('INSERT INTO legacy_stats VALUES(45)')
        h.initialize(self.db)
        self.assertEqual(self.db.execute('SELECT samples FROM legacy_stats').fetchone()[0],45)
        self.assertEqual(self.rows()['rows'],[])
