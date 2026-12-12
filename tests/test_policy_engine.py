from contextlib import closing
import copy
import fcntl
import json
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import uuid

from test_policy_model import snapshot,profile,AP,OTHER
import ap_policy as m

class Clock:
 def __init__(self):self.now=10000
 def __call__(self):return self.now
 def sleep(self,n):self.now+=n

class Remote:
 def __init__(self):self.snapshots={AP:snapshot(),OTHER:dict(snapshot(),router_uuid=OTHER)};self.calls=[];self.fail=False;self.after=False
 def inventory(self):return [dict(router_uuid=k,address=v['address'],label=k) for k,v in self.snapshots.items()]
 def snapshot(self,ap,caps=True):return copy.deepcopy(self.snapshots[ap])
 def prepare(self,ap,ops):self.calls.append(('prepare',ap,ops));return 'a'*32
 def native(self,ap,method,sid,**args):
  self.calls.append((method,ap,args))
  if method=='apply':self.after=True
  if method=='rollback':self.after=False
 def health(self,ap,plan):
  self.calls.append(('health',ap))
  if self.fail:raise m.PolicyError('mock failed BSS check')
 def discard(self,ap,sid):self.calls.append(('discard',ap))

class EngineTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.clock=Clock();self.store=m.Store(Path(self.tmp.name)/'policy',clock=self.clock)
  self.remote=Remote();self.spawn=[]
  self.manager=m.Manager(self.store,self.remote,self.clock,self.spawn.append,self.clock.sleep)
 def setup_group(self,changes=True,members=None):
  p=profile('wifi',dict(kind='ssid',ssid='test',band='all'),{'hidden':'1'} if changes else {'ssid':'test'})
  p=self.manager.save_profile({k:v for k,v in p.items() if k!='id'})['profile']
  group=self.manager.save_group(dict(name='test group',profiles=[p['id']],members=[dict(router_uuid=a) for a in (members or [AP])]))['group']
  return p,group
 def test_single_group_membership_and_revision_guard(self):
  _,g=self.setup_group()
  with self.assertRaises(m.PolicyError):self.manager.save_group(dict(name='other',profiles=[],members=[dict(router_uuid=AP)]))
  g['name']='new'
  with self.assertRaises(m.PolicyError):self.manager.save_group(g,0)
  self.assertEqual(self.manager.save_group(g,g['revision'])['group']['revision'],2)
 def test_preview_is_secret_safe_and_not_an_apply(self):
  _,g=self.setup_group();p=self.manager.preview(g['id'])
  self.assertEqual(p['status'],'ok');self.assertTrue(p['changes'])
  text=json.dumps(p)
  self.assertNotIn('DO_NOT_LEAK',text);self.assertNotIn('raw_files',text)
  self.assertEqual(self.remote.calls,[])
 def test_changed_group_or_expired_preview_is_refused(self):
  p,g=self.setup_group();plan=self.manager.preview(g['id'])
  self.clock.sleep(601)
  with self.assertRaises(m.PolicyError):self.manager.start(plan['plan_id'],str(uuid.uuid4()))
  plan=self.manager.preview(g['id']);g['name']='changed';self.manager.save_group(g,g['revision'])
  with self.assertRaises(m.PolicyError):self.manager.start(plan['plan_id'],str(uuid.uuid4()))
 def test_duplicate_request_or_plan_returns_original_job(self):
  _,g=self.setup_group();plan=self.manager.preview(g['id']);request=str(uuid.uuid4())
  a=self.manager.start(plan['plan_id'],request);b=self.manager.start(plan['plan_id'],request)
  c=self.manager.start(plan['plan_id'],str(uuid.uuid4()))
  self.assertEqual(a['job']['id'],b['job']['id']);self.assertEqual(a['job']['id'],c['job']['id']);self.assertEqual(len(self.spawn),1)
 def test_worker_confirms_only_after_health_gate(self):
  _,g=self.setup_group();plan=self.manager.preview(g['id']);j=self.manager.start(plan['plan_id'],str(uuid.uuid4()))['job']
  self.manager.worker(j['id'])
  result=self.store.job(j['id']);self.assertEqual(result['status'],'verified')
  phases=[c[0] for c in self.remote.calls]
  self.assertLess(phases.index('apply'),phases.index('health'));self.assertLess(phases.index('health'),phases.index('confirm'))
  self.assertNotIn('session',json.dumps(self.manager.public_job(result)))
 def test_worker_waits_for_diagnostic_lock_without_stranding_job(self):
  self.assert_worker_waits(fcntl.LOCK_SH)
 def test_worker_waits_for_deployment_lock_without_stranding_job(self):
  self.assert_worker_waits(fcntl.LOCK_EX)
 def assert_worker_waits(self,lock_mode):
  _,g=self.setup_group();plan=self.manager.preview(g['id'])
  job=self.manager.start(plan['plan_id'],str(uuid.uuid4()))['job']
  waiting=threading.Event();errors=[];flock=fcntl.flock
  def observed_flock(handle,operation):
   if operation & fcntl.LOCK_EX:waiting.set()
   return flock(handle,operation)
  def run():
   try:self.manager.worker(job['id'])
   except Exception as exc:errors.append(exc)
  with (self.store.root/'apply.lock').open('a') as lock:
   flock(lock,lock_mode)
   with patch.object(m.fcntl,'flock',side_effect=observed_flock):
    worker=threading.Thread(target=run);worker.start()
    try:
     self.assertTrue(waiting.wait(2))
     queued=self.store.job(job['id'])
     self.assertEqual(queued['status'],'queued')
     self.assertEqual(queued['pid'],os.getpid())
     self.clock.sleep(31)
     self.assertEqual(self.manager.reconcile_job(job['id'])['job']['status'],'queued')
     self.assertEqual(self.remote.calls,[])
    finally:
     flock(lock,fcntl.LOCK_UN);worker.join(5)
  self.assertFalse(worker.is_alive());self.assertEqual(errors,[])
  self.assertEqual(self.store.job(job['id'])['status'],'verified')
  calls=copy.deepcopy(self.remote.calls)
  self.manager.worker(job['id'])
  self.assertEqual(self.remote.calls,calls)
 def test_cleanup_failure_after_confirm_does_not_attempt_rollback(self):
  _,g=self.setup_group();plan=self.manager.preview(g['id'])
  job=self.manager.start(plan['plan_id'],str(uuid.uuid4()))['job']
  with patch.object(self.remote,'discard',side_effect=RuntimeError('disconnected')):
   self.manager.worker(job['id'])
  result=self.store.job(job['id'])
  self.assertEqual(result['status'],'verified')
  self.assertNotIn('rollback',[c[0] for c in self.remote.calls])
  self.assertIn('cleanup failed',result['aps'][0]['message'])
 def test_failed_canary_rolls_back_and_does_not_touch_next_ap(self):
  _,g=self.setup_group(members=[AP,OTHER]);plan=self.manager.preview(g['id']);j=self.manager.start(plan['plan_id'],str(uuid.uuid4()))['job']
  self.remote.fail=True;self.manager.worker(j['id'])
  result=self.store.job(j['id']);self.assertEqual(result['status'],'failed')
  self.assertEqual([a['phase'] for a in result['aps']],['rolled_back','skipped'])
  self.assertTrue(any(c[0]=='rollback' for c in self.remote.calls));self.assertFalse(any(c[0]=='confirm' for c in self.remote.calls))
  self.assertFalse(any(len(c)>1 and c[1]==OTHER for c in self.remote.calls))
 def test_drift_blocks_mutation_and_noop_still_checks_health(self):
  _,g=self.setup_group(changes=False);plan=self.manager.preview(g['id']);j=self.manager.start(plan['plan_id'],str(uuid.uuid4()))['job']
  self.manager.worker(j['id']);self.assertEqual([c[0] for c in self.remote.calls],['health'])
  plan=self.manager.preview(g['id']);j=self.manager.start(plan['plan_id'],str(uuid.uuid4()))['job'];self.remote.snapshots[AP]['fingerprint']='external-change'
  self.manager.worker(j['id']);self.assertEqual(self.store.job(j['id'])['aps'][0]['phase'],'failed')
 def test_secrets_cannot_be_group_overrides(self):
  _,g=self.setup_group();g['members'][0]['overrides']=[dict(package='wireless',section='ap0',scope='wifi',option='key',value='PRIVATE_KEY')]
  with self.assertRaises(m.PolicyError):self.manager.save_group(g,g['revision'])
 def test_editing_during_apply_is_blocked(self):
  p,g=self.setup_group();plan=self.manager.preview(g['id']);self.manager.start(plan['plan_id'],str(uuid.uuid4()))
  with self.assertRaises(m.PolicyError):self.manager.save_group(g,g['revision'])
 def test_recovery_never_replays_an_interrupted_apply(self):
  _,g=self.setup_group();p=self.manager.preview(g['id']);j=self.manager.start(p['plan_id'],str(uuid.uuid4()))['job']
  job=self.store.job(j['id']);job.update(pid=99999999,status='running');job['aps'][0].update(phase='validating',invoked=True,deadline=self.clock()+180)
  self.store.update_job(j['id'],job,'running');self.manager.reconcile_job(j['id']);self.assertEqual(self.remote.calls,[])
  self.clock.sleep(200);result=self.manager.reconcile_job(j['id'])['job'];self.assertEqual(result['aps'][0]['phase'],'rolled_back');self.assertEqual(self.remote.calls,[])
 def test_root_storage_and_backups_are_restricted(self):
  self.setup_group();self.assertEqual(self.store.root.stat().st_mode&0o777,0o700);self.assertEqual(self.store.path.stat().st_mode&0o777,0o600)
  self.assertTrue(list(self.store.root.glob('library-*.json')))

class ShellTests(unittest.TestCase):
 def test_staging_uses_native_session_and_quotes_payload_not_eval(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d)
   ubus=root/'ubus';ubus.write_text('''#!/usr/bin/env python3
import sys,json
p=json.loads(sys.argv[-1])
if sys.argv[3:5]==['session','create']:print(json.dumps({'ubus_rpc_session':'a'*32}))
else:
 assert p['ubus_rpc_session']=='a'*32
 with open('calls','a') as f:f.write(json.dumps([sys.argv[3:5],p])+'\\n')
''');ubus.chmod(0o700)
   jf=root/'jsonfilter';jf.write_text("#!/bin/sh\nprintf '%s\\n' aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n");jf.chmod(0o700)
   class R(m.Remote):
    def ssh(self,ap,script):
     subprocess.run(['sh','-n'],input=script,text=True,check=True)
     return subprocess.run(['sh'],input=script,text=True,capture_output=True,check=True,cwd=root,env=dict(os.environ,PATH=str(root)+':'+os.environ['PATH'])).stdout
   value="literal' $(touch SHOULD_NOT_EXIST)"
   r=R();sid=r.prepare(AP,[dict(package='wireless',section='ap0',option='ssid',value=value)])
   self.assertEqual(sid,'a'*32);self.assertFalse((root/'SHOULD_NOT_EXIST').exists())
   calls=[json.loads(l) for l in (root/'calls').read_text().splitlines()]
   self.assertEqual(calls[-1][1]['values']['ssid'],value)
