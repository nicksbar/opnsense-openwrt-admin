"""Synthetic resource/freshness tests; never contact an AP."""
import unittest
from datetime import datetime, timezone, timedelta
from unittest import mock
import test_broker


class HealthTests(unittest.TestCase):
    setUp = test_broker.BrokerStateTestCase.setUp
    tearDown = test_broker.BrokerStateTestCase.tearDown
    def test_every_threshold_boundary(self):
        for code, values in (
            ("memory_available_pct", [(20, "ok"), (19, "warning"), (10, "warning"), (9, "critical")]),
            ("root_used_pct", [(84, "ok"), (85, "warning"), (94, "warning"), (95, "critical")]),
            ("load_1m", [(1.99, "ok"), (2, "warning"), (3.99, "warning"), (4, "critical")]),
        ):
            for value, severity in values:
                with self.subTest(code=code, value=value):
                    args = dict(memory_available_pct=50, root_used_pct=50, load_1m=0)
                    args[code] = value
                    result = self.state.health_evidence(**args)
                    self.assertEqual(result["severity"], severity)
                    reason = next(r for r in result["reasons"] if r["code"] == code)
                    self.assertEqual(reason["observed"], value)
                    self.assertTrue(reason["action"])

    def test_missing_metrics_never_healthy(self):
        for args in ((None, None, None), (None, 50, 0), (50, None, 0), (50, 50, None)):
            self.assertEqual(self.state.health_evidence(*args)["severity"], "unknown")

    def test_critical_is_not_hidden_by_missing_metrics(self):
        self.assertEqual(self.state.health_evidence(None, 95, None)["severity"], "critical")

    def test_parse_health_retains_disk_evidence(self):
        health = self.state.parse_health({"memory": {"total": 100, "available": 50},
                                         "root": {"total": 100, "used": 96}, "load": [0]})
        self.assertEqual(health["root_used_pct"], 96)
        self.assertTrue(health["status_text"].startswith("Critical"))

    def test_freshness_and_reachability_override_resources(self):
        now = datetime.now(timezone.utc)
        for age, reachable, expected in ((0, 1, "current"), (0, 0, "unreachable"),
                                         (100000, 1, "stale"), (-60, 1, "stale")):
            with self.subTest(age=age, reachable=reachable):
                with self.state._db_context() as conn:
                    conn.execute("DELETE FROM router_status")
                    conn.execute("""INSERT INTO router_status
                        (router_uuid,address,reachable,updated_at,memory_used_pct,root_used_pct,load_1m)
                        VALUES (?,?,?,?,?,?,?)""",
                        ("test", "192.0.2.1", reachable, (now-timedelta(seconds=age)).isoformat(), 50, 50, 0))
                row = self.state.router_rows()[0]
                self.assertEqual(row["health"]["state"], expected)
                self.assertEqual(row["health"]["severity"], "ok" if expected == "current" else "unknown")

    def test_resource_health_does_not_assert_radio_health(self):
        self.assertEqual(self.state.health_evidence(50, 50, 0)["scope"], "Resource metrics only")

    def test_live_custom_thresholds_and_invalid_pairs(self):
        settings = {'health_memory_warning':'12', 'health_memory_critical':'5',
                    'health_disk_warning':'70','health_disk_critical':'90',
                    'health_load_warning':'3','health_load_critical':'6'}
        with mock.patch.object(self.state, 'load_config', return_value={'settings':settings}):
            self.assertEqual(self.state.health_evidence(14,2,0)['severity'],'ok')
            self.assertEqual(self.state.health_evidence(11,2,0)['severity'],'warning')
            self.assertEqual(self.state.health_evidence(4,2,0)['severity'],'critical')
            self.assertEqual(self.state.health_evidence(50,70,0)['severity'],'warning')
            self.assertEqual(self.state.health_evidence(50,2,6)['severity'],'critical')
            settings['health_memory_critical']='20'
            self.assertEqual(self.state.health_policy()['health_memory_warning'],20)
            self.assertEqual(self.state.health_policy()['health_memory_critical'],10)
            settings.update(health_disk_warning='bad',health_load_warning='999',health_stale_polls='0')
            policy=self.state.health_policy()
            self.assertEqual(policy['health_disk_warning'],85)
            self.assertEqual(policy['health_load_warning'],2)
            self.assertEqual(policy['health_stale_polls'],3)

    def test_tunable_stale_window_is_not_resource_warning(self):
        with self.state._db_context() as conn:
            conn.execute('DELETE FROM router_status')
            conn.execute('''INSERT INTO router_status
              (router_uuid,address,reachable,updated_at,memory_used_pct,root_used_pct,load_1m)
              VALUES (?,?,?,?,?,?,?)''', ('test','192.0.2.1',1,
              (datetime.now(timezone.utc)-timedelta(seconds=240)).isoformat(),50,2,0))
        with mock.patch.object(self.state,'load_config',return_value={'settings':{'health_stale_polls':'5'}}):
            self.assertEqual(self.state.router_rows()[0]['health']['state'],'current')
        with mock.patch.object(self.state,'load_config',return_value={'settings':{'health_stale_polls':'3'}}):
            row=self.state.router_rows()[0]
            self.assertEqual(row['health']['state'],'stale')
            self.assertEqual(row['health']['severity'],'unknown')
