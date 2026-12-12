import importlib.util
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

BASE=Path(__file__).resolve().parents[1]/'src/opnsense/scripts/OPNsense/OpenWrtAdmin'
sys.path.insert(0,str(BASE))
import ap_logging as m

UP='00000000-0000-0000-0000-000000000001'
DOWN='00000000-0000-0000-0000-000000000002'

class ManagedTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.data=self.root/'data';self.data.mkdir(mode=0o700)
        self.snippet=self.root/'syslog.d'/'ap.conf';self.snippet.parent.mkdir()
        self.config=self.root/'syslog.conf';self.config.write_text('@include "/usr/local/etc/syslog-ng.conf.d/*.conf"\n')
        for name,value in [('DATA',self.data),('SNIPPET',self.snippet),('SYSLOG_CONFIG',self.config)]:
            p=patch.object(m,name,value);p.start();self.addCleanup(p.stop)
        lockpatch=patch('ap_operation.ROOT',self.data/'operations');lockpatch.start();self.addCleanup(lockpatch.stop)
        self.mapping={UP:['192.0.2.4'],DOWN:['192.0.2.16']}
        self.settings=dict(enabled=True,port=5514,days=7,mib=8,address='192.0.2.1',mapping=self.mapping,forwarded={})
        m.write_json(self.data/'state.json',self.settings)
        p=patch.object(m,'current_plan',return_value=('192.0.2.1',self.mapping,{UP:'up',DOWN:'down'}));p.start();self.addCleanup(p.stop)

    def test_policy_rejects_bad_values(self):
        for a in [(53,7,32),(5514,0,32),(5514,7,1),(True,7,32)]:
            with self.assertRaises(ValueError):m.policy(*a)

    def test_renderer_only_native_scoped_transport(self):
        s=m.render('192.0.2.1',5514,self.mapping)
        self.assertIn('program("',s);self.assertIn('log-fifo-size(256)',s)
        self.assertIn('netmask("192.0.2.4/32")',s)
        self.assertNotIn('0.0.0.0',s);self.assertNotIn('file("',s)
        for address in ['127.0.0.1','0.0.0.0','bad']:
            with self.assertRaises(ValueError):m.render(address,5514,self.mapping)

    def test_sqlite_cap_permissions_and_filters(self):
        store=m.open_store(self.settings)
        self.assertEqual((self.data/'logs.sqlite').stat().st_mode&0o777,0o600)
        with closing(store.connect()) as db:
            self.assertEqual(db.execute('PRAGMA max_page_count').fetchone()[0],2048)
        self.assertTrue(store.ingest('192.0.2.4','ath11k crashed token=secret'))
        self.assertFalse(store.ingest('192.0.2.5','bad'))
        rows=m.logs(UP,'wifi_driver',0)['logs']
        self.assertEqual(len(rows),1);self.assertNotIn('secret',rows[0]['message'])
        self.assertEqual(m.logs(DOWN,'all',0)['logs'],[])
        self.assertEqual(m.logs('all','boot',0)['logs'],[])

    def test_larger_existing_db_refuses_smaller_cap(self):
        store=m.open_store(self.settings)
        with closing(store.connect()) as db,db:
            db.execute('CREATE TABLE bulk(data BLOB)')
            db.execute('INSERT INTO bulk VALUES(zeroblob(1048576))')
        store.pages=1
        with self.assertRaises(ValueError):store.connect()

    def test_activation_rollback_restores_state_and_snippet(self):
        original=b'# previous managed snippet\n';self.snippet.write_bytes(original)
        with patch.object(m.subprocess,'run'),patch.object(m,'reload_syslog',side_effect=[RuntimeError('reload failed'),None]):
            with self.assertRaises(RuntimeError):m.enable(5514,7,8)
        self.assertEqual(self.snippet.read_bytes(),original)
        self.assertEqual(m.state(),self.settings)
        self.assertTrue(list(self.data.glob('activation-*.json')))

    def test_unmanaged_snippet_not_overwritten(self):
        self.settings['enabled']=False;m.write_json(self.data/'state.json',self.settings)
        self.snippet.write_text('unmanaged')
        with patch.object(m.socket,'socket'):
            with self.assertRaises(ValueError):m.enable(5514,7,8)
        self.assertEqual(self.snippet.read_text(),'unmanaged')

    def test_disabling_requires_restore(self):
        self.settings['forwarded']={UP:{'phase':'applied'}};m.write_json(self.data/'state.json',self.settings)
        with self.assertRaises(ValueError):m.disable()

    def test_disable_failure_restores_snippet_and_state(self):
        self.snippet.write_text('managed')
        with patch.object(m,'reload_syslog',side_effect=[RuntimeError('fail'),None]):
            with self.assertRaises(RuntimeError):m.disable()
        self.assertEqual(self.snippet.read_text(),'managed');self.assertTrue(m.state()['enabled'])

    def old_fields(self):return dict(log_ip=None,log_port=None,log_proto=None,log_remote=None)

    def test_forwarding_backup_precedes_apply_and_delivery(self):
        old=self.old_fields();calls=[]
        def write(ident,fields):
            backup=m.state()['forwarded'][ident]
            self.assertEqual(backup['original'],old);self.assertEqual(backup['phase'],'prepared');calls.append(fields)
        with patch.object(m,'status',return_value={'ready':True}),patch.object(m,'read_fields',return_value=old),patch.object(m,'write_fields',side_effect=write),patch.object(m,'test_delivery',return_value={'status':'ok','delivered':True}):
            self.assertTrue(m.forward(UP)['delivered'])
        self.assertEqual(calls[0]['log_ip'],'192.0.2.1')
        self.assertEqual(m.state()['forwarded'][UP]['phase'],'applied')

    def test_existing_destination_needs_explicit_replacement(self):
        old=dict(self.old_fields(),log_ip='192.0.2.99')
        with patch.object(m,'status',return_value={'ready':True}),patch.object(m,'read_fields',return_value=old),patch.object(m,'write_fields') as write:
            with self.assertRaises(ValueError):m.forward(UP)
            write.assert_not_called()

    def test_delivery_failure_restores_original(self):
        old=self.old_fields();new=dict(log_ip='192.0.2.1',log_port='5514',log_proto='udp',log_remote='1')
        with patch.object(m,'status',return_value={'ready':True}),patch.object(m,'read_fields',side_effect=[old,new]),patch.object(m,'write_fields') as write,patch.object(m,'test_delivery',side_effect=RuntimeError('no delivery')):
            with self.assertRaises(RuntimeError):m.forward(UP)
            self.assertEqual(write.call_args_list[-1].args,(UP,old))
        self.assertNotIn(UP,m.state()['forwarded'])

    def test_failed_rollback_is_retained(self):
        old=self.old_fields()
        with patch.object(m,'status',return_value={'ready':True}),patch.object(m,'read_fields',side_effect=[old,RuntimeError('AP down')]),patch.object(m,'write_fields',side_effect=RuntimeError('AP down')):
            with self.assertRaises(RuntimeError):m.forward(UP)
        self.assertEqual(m.state()['forwarded'][UP]['phase'],'rollback_failed')

    def test_restore_refuses_external_change(self):
        self.settings['forwarded']={UP:{'original':self.old_fields(),'managed':dict(self.old_fields(),log_ip='192.0.2.1')}}
        m.write_json(self.data/'state.json',self.settings)
        with patch.object(m,'read_fields',return_value=dict(self.old_fields(),log_ip='192.0.2.8')),patch.object(m,'write_fields') as write:
            with self.assertRaises(ValueError):m.restore(UP)
            write.assert_not_called()

    def test_status_requires_worker_and_listener(self):
        self.snippet.write_text(m.render('192.0.2.1',5514,self.mapping))
        with patch.object(m,'listener',return_value=True):
            self.assertFalse(m.status()['ready'])
            m.write_json(self.data/'worker.json',{'heartbeat':time.time(),'running':True})
            self.assertTrue(m.status()['ready'])
        with patch.object(m,'listener',return_value=False):self.assertFalse(m.status()['ready'])

    def test_uci_only_four_fields_and_shell_escaping(self):
        fields=dict(self.old_fields(),log_ip="x'; touch /tmp/nope; '")
        with patch.object(m,'ssh',return_value='') as ssh,patch.object(m,'read_fields',return_value=fields):
            m.write_fields(UP,fields)
        script=ssh.call_args.args[1]
        self.assertIn('uci commit system',script);self.assertIn('/etc/init.d/log restart',script)
        self.assertNotIn('wifi',script);self.assertNotIn('network restart',script)
        self.assertIn('uci changes system',script)

    def test_readback_absent_and_empty_values(self):
        with patch.object(m,'ssh',return_value='log_ip\t0\t\nlog_port\t1\t\nlog_proto\t1\tudp\nlog_remote\t1\t1\n'):
            result=m.read_fields(UP)
        self.assertIsNone(result['log_ip']);self.assertEqual(result['log_port'],'')

    def test_full_database_eviction_remains_under_cap(self):
        store=m.open_store(self.settings)
        message=('ordinary log message '*300)[:4096]
        for _ in range(2300):self.assertTrue(store.ingest('192.0.2.4',message))
        self.assertLessEqual((self.data/'logs.sqlite').stat().st_size,8*1048576)
        with closing(store.connect()) as db:
            self.assertLess(db.execute('SELECT count(*) FROM ap_logs').fetchone()[0],2300)

    def test_backup_history_is_bounded(self):
        for i in range(20):m.write_json(self.data/('forward-'+UP+'-'+str(i).zfill(3)+'.json'),{})
        m.trim_backups('forward-'+UP+'-',10)
        self.assertEqual(len(list(self.data.glob('forward-*.json'))),10)

    def test_opnsense_packaged_ssh_path_is_supported(self):
        with patch.object(m.os,'access',side_effect=lambda p,mode:p=='/usr/local/bin/ssh'):
            self.assertEqual(m.ssh_binary(),'/usr/local/bin/ssh')
        with patch.object(m.os,'access',return_value=False):
            with self.assertRaises(ValueError):m.ssh_binary()

    def test_delivery_probes_retry_the_same_marker_until_received(self):
        self.settings['forwarded']={UP:{'phase':'applied'}};m.write_json(self.data/'state.json',self.settings)
        clock=iter(range(100))
        with patch.object(m,'status',return_value={'ready':True}),patch.object(m,'ssh') as ssh,patch.object(m,'open_store') as store,patch.object(m.uuid,'uuid4') as marker,patch.object(m.time,'monotonic',side_effect=lambda:next(clock)),patch.object(m.time,'sleep'):
            marker.return_value.hex='test-marker'
            store.return_value.query.side_effect=lambda **kw:[{'message':'owa-delivery-test-marker'}] if ssh.call_count>=2 else []
            result=m.test_delivery(UP)
            self.assertTrue(result['delivered']);self.assertEqual(result['attempts'],2)
            self.assertEqual(ssh.call_args_list[0].args,ssh.call_args_list[1].args)
        self.assertIn('verified_at',m.state()['forwarded'][UP])

    def test_failed_probes_remain_bounded(self):
        self.settings['forwarded']={UP:{'phase':'applied'}};m.write_json(self.data/'state.json',self.settings)
        clock=iter(range(100))
        with patch.object(m,'status',return_value={'ready':True}),patch.object(m,'ssh') as ssh,patch.object(m,'open_store') as store,patch.object(m.time,'monotonic',side_effect=lambda:next(clock)),patch.object(m.time,'sleep'):
            store.return_value.query.return_value=[]
            with self.assertRaisesRegex(RuntimeError,'not received'):m.test_delivery(UP)
            self.assertGreater(ssh.call_count,0);self.assertLessEqual(ssh.call_count,4)
        self.assertNotIn('verified_at',m.state()['forwarded'][UP])
