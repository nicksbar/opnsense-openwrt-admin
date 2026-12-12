import copy
import importlib.util
from pathlib import Path
import unittest

PATH = Path(__file__).resolve().parents[1] / 'src/opnsense/scripts/OPNsense/OpenWrtAdmin/ap_diagnostics.py'
spec = importlib.util.spec_from_file_location('ap_diagnostics', PATH)
d = importlib.util.module_from_spec(spec)
spec.loader.exec_module(d)


def sample(t=10, uptime=100, count=5):
    return {'AP': 'private-ap.example', 'observed_at': t, 'uptime': uptime,
            'password': 'never-export', 'memory': {'total': 100, 'available': 6},
            'radios': [{'up': True, 'ssid': 'private-ssid', 'key': 'never-export'}],
            'uplink': {key: count for key in d.COUNTERS}}


class DiagnosticsTests(unittest.TestCase):
    def test_allowlist_and_no_mutation(self):
        inputs = [[sample()]]; before = copy.deepcopy(inputs)
        report = d.build_report(inputs)
        self.assertEqual(inputs, before)
        for secret in ('private-ap', 'private-ssid', 'never-export', 'password'):
            self.assertNotIn(secret, str(report))
        self.assertEqual(report['timeline'][0]['available_memory_pct'], 6)
        self.assertIsNone(report['timeline'][0]['uplink_delta']['rx_errors'])

    def test_delta(self):
        row = d.build_report([[sample()], [sample(70, 160, 8)]])['timeline'][-1]
        self.assertEqual(row['uplink_delta']['rx_dropped'], 3)
        self.assertFalse(row['uptime_decreased'])

    def test_reset_and_counter_decrease_are_not_negative_events(self):
        row = d.build_report([[sample()], [sample(70, 1, 8)]])['timeline'][-1]
        self.assertTrue(row['uptime_decreased'])
        self.assertIsNone(row['uplink_delta']['rx_errors'])
        row = d.build_report([[sample()], [sample(70, 160, 1)]])['timeline'][-1]
        self.assertIsNone(row['uplink_delta']['rx_errors'])

    def test_bounds_and_order(self):
        for inputs in ([[]] * 121, [[sample()] * 33], [[sample(), sample()]], [[sample()], [sample()]]):
            with self.assertRaises(ValueError): d.build_report(inputs)
        with self.assertRaises(ValueError):
            d.build_report([[dict(sample(),AP=f'ap-{i}')] for i in range(33)])
        row = sample(); row['radios'] *= 17
        with self.assertRaises(ValueError): d.build_report([[row]])

    def test_invalid_numbers(self):
        for value in (True, float('nan'), float('inf'), -1, '100', 2**64):
            row = sample(); row['uptime'] = value
            with self.assertRaises(ValueError): d.build_report([[row]])
        row = sample(); row['memory']['available'] = 101
        self.assertIsNone(d.build_report([[row]])['timeline'][0]['available_memory_pct'])


class DiagnosticHistoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import sys
        sys.path.insert(0, str(PATH.parent))
        import ap_diagnostic_store
        cls.store = ap_diagnostic_store

    def raw(self):
        import json
        return '\n__OWA_RADIOS__\n'.join([json.dumps({'uptime':100,'memory':{'total':100,'available':5},'password':'never-export'}), json.dumps({'private-radio':{'up':True,'interfaces':[{'ssid':'private-ssid','key':'never-export'}]}})]) + '\n__OWA_LINK__\n' + json.dumps({'statistics':{'rx_errors':2},'address':'private-address'}) + '\n__OWA_BOARD__\n' + json.dumps({'board_name':'linksys,mx4200v1','kernel':'6.12.112','release':{'version':'25.12.6','revision':'r123-abcdef'},'password':'never-export'}) + '\n__OWA_SLOT__\n1\n'

    def test_parser_allowlist_and_identity(self):
        row=self.store.parse_observation(self.raw(), 'internal-identity', 100)
        self.assertEqual(row['boot_slot'],'1')
        self.assertEqual(row['radios'][0]['BSS_count'],1)
        for text in ('never-export','private-ssid','private-radio','private-address'):
            self.assertNotIn(text,str(row))
        report=d.build_report([[row]])
        self.assertNotIn('internal-identity',str(report))
        self.assertEqual(report['timeline'][0]['firmware']['release'],'25.12.6')

    def test_private_history_retention_and_time_range(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            h=self.store.History(tmp,clock=lambda:1000000)
            with h.locked():h.append([[sample()]][0])
            self.assertEqual(h.read(),[[]])
            with h.locked():h.append([sample(999999)])
            self.assertEqual(len(h.report({'private-ap.example'},1)['timeline']),1)
            self.assertEqual(h.report({'other'},1)['timeline'],[])
            self.assertEqual(h.path.stat().st_mode & 0o777,0o600)
            for hours in (0,169,True,'24'):
                with self.assertRaises(ValueError):h.report(set(),hours)

    def test_history_lock_symlink_and_bounds(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            h=self.store.History(tmp)
            with h.locked():
                with self.assertRaises(BlockingIOError):
                    with h.locked():pass
            h.path.symlink_to(Path(tmp)/'elsewhere')
            with self.assertRaises(ValueError):h.read()
        with self.assertRaises(ValueError):self.store.parse_observation('x'*1048577,'ap',1)
        with self.assertRaises(ValueError):self.store.parse_observation('{}','ap',1)

    def test_batch_and_byte_bounds(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            h=self.store.History(tmp,clock=lambda:10000)
            for i in range(125):
                with h.locked():h.append([sample(9000+i,100+i)])
            self.assertEqual(len(h.read()),120)
            self.assertLessEqual(h.path.stat().st_size,self.store.LIMIT)

    def test_log_summary_excludes_raw_text_and_uses_matching_aliases(self):
        import sqlite3,tempfile
        from pathlib import Path
        from contextlib import closing
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'logs.sqlite'
            with closing(sqlite3.connect(path)) as db,db:
                db.execute('CREATE TABLE ap_logs(router_uuid TEXT, received_at REAL, category TEXT,message TEXT)')
                db.executemany('INSERT INTO ap_logs VALUES(?,?,?,?)', [('private-ap.example',100,'dfs','never-export'),('other',100,'memory','private-ssid')])
            report=self.store.log_summary(path,[[sample(100)]],90,110)
            self.assertEqual(report['status'],'ok')
            self.assertEqual(report['events'],[dict(ap='ap-1',minute=60,category='dfs',count=1)])
            self.assertNotIn('private-ap',str(report));self.assertNotIn('never-export',str(report))
            self.assertEqual(self.store.log_summary(path,[],0,110)['status'],'unavailable')

    def test_same_second_collection_is_not_duplicated(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            h=self.store.History(tmp,clock=lambda:100)
            for i in range(2):
                with h.locked():h.append([sample(100)])
            self.assertEqual(len(h.read()),1)

    def test_history_spans_groups_without_weakening_batch_bounds(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            h=self.store.History(tmp,clock=lambda:100)
            groups=[{f'ap-{group}-{i}' for i in range(8)} for group in range(5)]
            for identities in groups:
                with h.locked():
                    h.append([dict(sample(100),AP=ap) for ap in sorted(identities)])
            self.assertEqual(sum(map(len,h.read())),40)
            for identities in groups:
                report=h.report(identities,1)
                self.assertEqual(len(report['timeline']),8)
                self.assertEqual(report['collection']['unsampled_aps'],0)
            with h.locked():
                with self.assertRaises(ValueError):
                    h.append([dict(sample(100),AP=f'oversized-{i}') for i in range(33)])
            self.assertEqual(sum(map(len,h.read())),40)


class DiagnosticEngineTests(unittest.TestCase):
    def setUp(self):
        import test_policy_engine as engine
        engine.EngineTests.setUp(self)

    def test_partial_failure_stays_explicit_and_never_mutates(self):
        import test_policy_engine as engine
        import ap_diagnostic_store as store
        import json
        group=self.manager.save_group(dict(name='Home',profiles=[],members=[dict(router_uuid=engine.AP),dict(router_uuid=engine.OTHER)]))['group']
        def ssh(mid,script):
            self.assertEqual(script,store.SCRIPT)
            if mid==engine.OTHER:raise RuntimeError('never-export-key')
            return DiagnosticHistoryTests().raw()
        self.remote.ssh=ssh
        result=self.manager.dispatch('diagnostic_collect',dict(group_id=group['id']))
        self.assertEqual(sorted(r['status'] for r in result['results']),['ok','unavailable'])
        self.assertEqual(len(result['report']['timeline']),1)
        self.assertEqual(self.remote.calls,[])
        self.assertNotIn('never-export',json.dumps(result))
        self.assertNotIn(engine.AP,json.dumps(result['report']))
        self.assertEqual(len(self.manager.dispatch('diagnostic_report',dict(group_id=group['id']))['report']['timeline']),1)
        for hours in (0,169,True,'24'):
            with self.assertRaises(engine.m.PolicyError):self.manager.diagnostics(group['id'],hours)

    def test_missing_group_is_not_a_remote_call(self):
        import uuid
        self.remote.ssh=lambda *args:self.fail('must not call SSH')
        with self.assertRaises(Exception):self.manager.diagnostics(str(uuid.uuid4()))
