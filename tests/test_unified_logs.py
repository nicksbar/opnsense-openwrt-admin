from contextlib import closing
import importlib.util
import json
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'src/opnsense/scripts/OPNsense/OpenWrtAdmin'
sys.path.insert(0,str(BASE))
import ap_logs as logs
from ap_log_adapter import import_batch

class SearchTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=str(Path(self.tmp.name)/'logs.sqlite');self.now=10000
        self.store=logs.APLogStore(self.path,{'192.0.2.4':'up','192.0.2.16':'down'},max_rows=1000,retention_seconds=1000,clock=lambda:self.now)

    def fill(self,n=125):
        for i in range(n):
            self.store.ingest('192.0.2.4' if i%2 else '192.0.2.16', 'hostapd event '+str(i),
                              received_at=9900+i/10,severity=i%8,hostname='forged-host')

    def test_numbered_pages_totals_and_back_navigation(self):
        self.fill()
        a=self.store.search(row_count=50);b=self.store.search(current=2,row_count=50,snapshot=a['snapshot'])
        c=self.store.search(current=3,row_count=50,snapshot=a['snapshot'])
        self.assertEqual((a['total'],b['total'],len(c['rows'])),(125,125,25))
        ids=[r['id'] for page in (a,b,c) for r in page['rows']]
        self.assertEqual(len(ids),len(set(ids)))
        self.assertEqual(ids,sorted(ids,reverse=True))
        self.assertEqual(self.store.search(current=1,snapshot=a['snapshot'])['rows'],a['rows'])

    def test_snapshot_does_not_shift_when_new_logs_arrive(self):
        self.fill(60);a=self.store.search(row_count=25)
        self.store.ingest('192.0.2.4','new message')
        b=self.store.search(current=2,row_count=25,snapshot=a['snapshot'])
        self.assertEqual(b['total'],60)
        self.assertEqual(a['rows'][-1]['id']-1,b['rows'][0]['id'])
        self.assertEqual(self.store.search()['total'],61)

    def test_combined_filters_and_inclusive_time_bounds(self):
        self.fill()
        result=self.store.search(router_uuid='up',category='authentication',severity='3',valid_from=9901,valid_to=9910,search_phrase='event')
        expected=[r for r in self.store.query(limit=500) if r['router_uuid']=='up' and r['severity']==3 and 9901<=r['received_at']<=9910]
        self.assertEqual(result['rows'],[dict(r,severity_label='Error') for r in expected])
        self.assertGreater(result['total'],0)
        self.assertEqual(self.store.search(category='dfs')['total'],0)

    def test_literal_search_wildcards_quotes_backslashes_unicode(self):
        for message in ['100% _test \\ path', '100X atest', "x' OR 1=1 --", 'café']:
            self.store.ingest('192.0.2.4',message)
        for search in ['%', '_', '\\', "' OR 1=1", 'café']:
            self.assertEqual(self.store.search(search_phrase=search)['total'],1)
        self.assertEqual(self.store.search(search_phrase='192.0.2.4')['total'],4)
        self.assertEqual(self.store.search(router_uuid="' OR 1=1 --")['total'],0)

    def test_retention_and_empty_last_page_are_safe(self):
        self.fill();self.now+=1001
        page=self.store.search(current=999,snapshot=125)
        self.assertEqual((page['current'],page['total'],page['rows']),(1,0,[]))

    def test_invalid_filters_and_budgets(self):
        for kw in [{'current':0},{'current':True},{'row_count':-1},{'row_count':500},{'row_count':26},
                   {'valid_from':100,'valid_to':99},{'valid_from':float('nan')},{'snapshot':2**63},
                   {'category':[]},{'severity':[]},{'severity':'8'},{'search_phrase':'é'*129}]:
            with self.subTest(kw=kw), self.assertRaises((ValueError,TypeError)):
                self.store.search(**kw)

    def test_legacy_migration_preserves_rows_and_old_writers(self):
        path=str(Path(self.tmp.name)/'legacy.sqlite')
        with closing(sqlite3.connect(path)) as db,db:
            db.execute('CREATE TABLE ap_logs(id INTEGER PRIMARY KEY,received_at REAL NOT NULL,router_uuid TEXT NOT NULL,peer_ip TEXT NOT NULL,category TEXT NOT NULL,message TEXT NOT NULL)')
            db.execute("INSERT INTO ap_logs VALUES(1,9900,'up','192.0.2.4','other','old')")
        for _ in range(2):store=logs.APLogStore(path,self.store.sources,clock=lambda:10000)
        row=store.search(severity='unknown')['rows'][0]
        self.assertEqual((row['message'],row['severity_label'],row['hostname']),('old','Unknown',None))
        with closing(store.connect()) as db,db:
            db.execute("INSERT INTO ap_logs(received_at,router_uuid,peer_ip,category,message) VALUES(9901,'up','192.0.2.4','other','old writer')")
        self.assertEqual(store.search(severity='unknown')['total'],2)

    def test_metadata_is_not_identity_and_is_redacted(self):
        record=dict(peer='192.0.2.4',receipt='1970-01-01T02:46:30Z',hostname='down password=secret',severity='3',program='hostapd',message='test')
        self.assertEqual(import_batch(self.store,'up',[json.dumps(record)])['accepted'],1)
        row=self.store.search(severity='3')['rows'][0]
        self.assertEqual(row['router_uuid'],'up');self.assertEqual(row['severity_label'],'Error')
        self.assertNotIn('secret',row['hostname'])
        self.assertEqual(self.store.search(search_phrase='[redacted]')['total'],1)
        for field,bad in [('severity',True),('severity','warning'),('severity',8),('hostname',[]),('hostname','x'*256)]:
            changed=dict(record,**{field:bad})
            self.assertEqual(import_batch(self.store,'up',[json.dumps(changed)])['rejected'],1)

class UnifiedUITests(unittest.TestCase):
    def test_one_viewer_native_plugin_partial_and_grid(self):
        base=ROOT/'src/opnsense/mvc/app'
        view=(base/'views/OPNsense/OpenWrtAdmin/logs.volt').read_text()
        self.assertIn('partial("OPNsense/Diagnostics/log")',view)
        self.assertIn('.UIBootgrid(',view)
        self.assertIn('rowCount:[25,50,100,200]',view)
        self.assertIn("request.snapshot=snapshot",view)
        self.assertIn(".text(value == null",view)
        self.assertNotIn('.html(',view)
        self.assertIn('ajaxError.apLogs',view)
        self.assertIn('Displayed rows are stale',view)
        for field in ['router_uuid','severity','category','validFrom','validTo','searchPhrase']:
            self.assertIn(field,view)
        menu=(base/'models/OPNsense/OpenWrtAdmin/Menu/Menu.xml').read_text()
        controller=(base/'controllers/OPNsense/OpenWrtAdmin/LogsController.php').read_text()
        self.assertIn('function indexAction()',controller)
        self.assertIn('$this->logsAction()',controller)
        self.assertIn('VisibleName="Logs"',menu);self.assertNotIn('VisibleName="Log File"',menu)
        controls=(base/'views/OPNsense/OpenWrtAdmin/_logging_plan.volt').read_text()
        self.assertNotIn("api('query'",controls)
        self.assertNotIn('AP log history',controls)
        self.assertIn("logging_mode == 'routers'",controls)

    @unittest.skipUnless(shutil.which('node'),'node unavailable')
    def test_javascript_syntax(self):
        text=(ROOT/'src/opnsense/mvc/app/views/OPNsense/OpenWrtAdmin/logs.volt').read_text()
        js='\n'.join(re.findall(r'<script>(.*?)</script>',text,re.S))
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'logs.js';p.write_text(js)
            subprocess.run(['node','--check',str(p)],check=True,capture_output=True)
