from pathlib import Path
import sqlite3
import fcntl
from contextlib import closing
import sys
import tempfile
import unittest
from unittest import mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import policy_rollout as m
class Service:
 def __init__(self,fail=False):self.fail=fail;self.prepared=False;self.restored=False
 def lint(self,payload):pass
 def prepare(self):self.prepared=True
 def activate(self):
  if self.fail:raise RuntimeError('activation failed')
 def health(self):pass
 def rollback(self):self.restored=True
class PolicyRolloutTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.root=Path(self.tmp.name)/'root';self.root.mkdir();(self.root/m.base.DATA).mkdir(parents=True)
  self.backup=Path(self.tmp.name)/'backup'
  self.rel=m.base.SCRIPTS+'ap_policy.py';(self.root/self.rel).parent.mkdir(parents=True)
  ownership=mock.patch.object(m.base.os,'fchown')
  self.chown=ownership.start();self.addCleanup(ownership.stop)
 def test_first_install_new_modules_and_backup(self):
  service=Service();r=m.deploy({self.rel:b'new'},{self.rel:None},self.root,self.backup,service)
  self.assertEqual(r['status'],'verified_backend');self.assertTrue(service.prepared)
  self.assertEqual((self.root/self.rel).read_bytes(),b'new')
  self.chown.assert_called_once_with(mock.ANY,0,0)
 def test_failed_activation_removes_new_files_and_recovers(self):
  service=Service(True)
  with self.assertRaises(RuntimeError):m.deploy({self.rel:b'new'},{self.rel:None},self.root,self.backup,service)
  self.assertFalse((self.root/self.rel).exists());self.assertTrue(service.restored)
 def test_existing_library_and_active_jobs_refuse_before_stop(self):
  p=self.root/'var/db/openwrt-admin/policy/policy.sqlite';p.parent.mkdir()
  with closing(sqlite3.connect(p)) as db,db:db.execute('CREATE TABLE jobs(status TEXT)')
  service=Service()
  with self.assertRaises(ValueError):m.deploy({self.rel:b'new'},{self.rel:None},self.root,self.backup,service)
  self.assertFalse(service.prepared)
  with closing(sqlite3.connect(p)) as db,db:db.execute("INSERT INTO jobs VALUES('running')")
  with self.assertRaises(ValueError):m.deploy({self.rel:b'new'},{self.rel:None},self.root,self.backup,service)
  self.assertFalse(service.prepared)
 def test_out_of_scope_and_drift_refuse(self):
  with self.assertRaises(ValueError):m.deploy({'etc/passwd':b'x'},{'etc/passwd':None},self.root,self.backup,Service())
  (self.root/self.rel).write_bytes(b'external')
  with self.assertRaises(ValueError):m.deploy({self.rel:b'new'},{self.rel:None},self.root,self.backup,Service())
 def test_missing_existing_file_refuses(self):
  rel=m.base.SCRIPTS+'broker.py'
  with self.assertRaises(ValueError):m.deploy({rel:b'new'},{rel:None},self.root,self.backup,Service())

 def library(self):
  p=self.root/m.POLICY/'policy.sqlite';p.parent.mkdir(exist_ok=True)
  with closing(sqlite3.connect(p)) as db,db:
   db.executescript("CREATE TABLE objects(id TEXT,kind TEXT,revision INTEGER,payload TEXT);CREATE TABLE plans(id TEXT,created REAL,payload TEXT,job_id TEXT);CREATE TABLE jobs(id TEXT,request_id TEXT,plan_id TEXT,created REAL,updated REAL,status TEXT,payload TEXT);")
   db.execute("INSERT INTO objects VALUES('saved','profile',3,'private fixture')")
  return p
 def test_upgrade_explicit_consent_and_snapshot(self):
  p=self.library();service=Service()
  with self.assertRaises(ValueError):m.deploy({self.rel:b'new'},{self.rel:None},self.root,self.backup,service)
  self.assertFalse(service.prepared)
  result=m.deploy({self.rel:b'new'},{self.rel:None},self.root,self.backup,service,upgrade_existing=True)
  self.assertEqual(result['status'],'verified_backend')
  snapshot=self.backup/'policy.sqlite';self.assertEqual(snapshot.stat().st_mode&0o777,0o600)
  with closing(sqlite3.connect(snapshot)) as db:self.assertEqual(db.execute('SELECT revision FROM objects').fetchone()[0],3)
 def test_active_job_and_locked_apply_refuse_before_stop(self):
  p=self.library();service=Service()
  lock=p.with_name('apply.lock');lock.touch(mode=0o600)
  with lock.open('r+') as f:
   fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
   with self.assertRaises(BlockingIOError):m.deploy({self.rel:b'new'},{self.rel:None},self.root,self.backup,service,upgrade_existing=True)
  self.assertFalse(service.prepared)
  with closing(sqlite3.connect(p)) as db,db:db.execute("INSERT INTO jobs(status) VALUES('queued')")
  with self.assertRaises(ValueError):m.deploy({self.rel:b'new'},{self.rel:None},self.root,self.backup,service,upgrade_existing=True)
  self.assertFalse(service.prepared)
 def test_rollback_keeps_current_policy_library(self):
  p=self.library();service=Service(True)
  with self.assertRaises(RuntimeError):m.deploy({self.rel:b'new'},{self.rel:None},self.root,self.backup,service,upgrade_existing=True)
  self.assertTrue(service.restored);self.assertFalse((self.root/self.rel).exists())
  with closing(sqlite3.connect(p)) as db:self.assertEqual(db.execute('SELECT revision FROM objects').fetchone()[0],3)
 def test_job_queued_during_stop_recovers_before_file_writes(self):
  p=self.library();service=Service()
  def prepare():
   service.prepared=True
   with closing(sqlite3.connect(p)) as db,db:db.execute("INSERT INTO jobs(status) VALUES('queued')")
  service.prepare=prepare
  with self.assertRaises(ValueError):m.deploy({self.rel:b'new'},{self.rel:None},self.root,self.backup,service,upgrade_existing=True)
  self.assertTrue(service.restored);self.assertFalse((self.root/self.rel).exists())
 def test_unknown_schema_and_symlink_refuse(self):
  p=self.library();service=Service()
  with closing(sqlite3.connect(p)) as db:db.execute('PRAGMA user_version=1')
  with self.assertRaises(ValueError):m.deploy({self.rel:b'new'},{self.rel:None},self.root,self.backup,service,upgrade_existing=True)
  self.assertFalse(service.prepared)
  with closing(sqlite3.connect(p)) as db:db.execute('PRAGMA user_version=0')
  p.with_name('apply.lock').symlink_to(p)
  with self.assertRaises(ValueError):m.deploy({self.rel:b'new'},{self.rel:None},self.root,self.backup,service,upgrade_existing=True)
  self.assertFalse(service.prepared)

 def test_legacy_readable_lock_is_safe_but_other_writable_lock_refused(self):
  p=self.library();lock=p.with_name('apply.lock');lock.touch();lock.chmod(0o666);service=Service()
  with self.assertRaises(ValueError):m.deploy({self.rel:b'new'},{self.rel:None},self.root,self.backup,service,upgrade_existing=True)
  self.assertFalse(service.prepared)
  lock.chmod(0o644)
  result=m.deploy({self.rel:b'new'},{self.rel:None},self.root,self.backup,service,upgrade_existing=True)
  self.assertEqual(result['status'],'verified_backend')

 def test_dhcp_client_upgrade_scope_and_cache_expiry(self):
  helper='usr/local/opnsense/mvc/app/library/OPNsense/OpenWrtAdmin/DhcpHelper.php'
  view=m.MVC.format(kind='views')+'clientstats.volt'
  self.assertIn(helper,m.PATHS);self.assertIn(view,m.PATHS)
  self.assertNotIn(helper,m.NEW);self.assertNotIn(view,m.NEW)
  cached=self.root/'var/lib/php/cache/_usr_local_opnsense_mvc_app_views_opnsense_openwrtadmin_clientstats.volt.php'
  cached.parent.mkdir(parents=True);cached.write_text('old compiled template')
  service=Service()
  m.deploy({self.rel:b'new'},{self.rel:None},self.root,self.backup,service)
  self.assertFalse(cached.exists())
  self.assertEqual((self.backup/'compiled-views'/cached.name).read_text(),'old compiled template')
