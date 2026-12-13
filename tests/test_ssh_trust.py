"""Synthetic OpenSSH fixtures only: no network, credentials or AP changes."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src/opnsense/scripts/OPNsense/OpenWrtAdmin'))
import ssh_trust as m

class TrustTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.root=Path(self.tmp.name);self.store=m.TrustStore(self.root/'trust')
  self.candidates=[]
  for i in range(2):
   path=self.root/('key'+str(i))
   subprocess.run([m.binary('ssh-keygen'),'-q','-t','ed25519','-N','','-f',str(path)],check=True)
   fields=path.with_suffix('.pub').read_text().split()
   self.candidates.append(m.keys('192.0.2.1 '+' '.join(fields[:2])))
  self.fp=list(self.candidates[0])[0]
 def commit(self,mode='enroll',revision=None,fp=None):
  return self.store.commit('192.0.2.1',revision or self.store.snapshot('192.0.2.1')['revision'],fp or self.fp,mode,'fixture-user','fixture-ap')
 def test_enroll_rotate_preserves_other_alias_and_audits(self):
  key=next(iter(self.candidates[0].values()))
  m.publish(self.store.path,('192.0.2.1,192.0.2.2 '+key['type']+' '+key['key']+'\n').encode())
  with patch.object(self.store,'scan',return_value=self.candidates[1]):
   result=self.commit('rotate',fp=next(iter(self.candidates[1])))
  self.assertEqual(result['state'],'enrolled');self.assertEqual(result['events'][-1]['state'],'completed')
  self.assertEqual(self.store.snapshot('192.0.2.2')['trusted'][0]['fingerprint'],self.fp)
  self.assertEqual(self.store.path.stat().st_mode & 0o777,0o600)
 def test_discovery_never_writes_trust(self):
  with patch.object(self.store,'scan',return_value=self.candidates[0]):
   self.assertEqual(self.store.inspect('192.0.2.1',True)['comparison'],'unenrolled')
  self.assertFalse(self.store.path.exists())
 def test_enrollment_requires_matching_independent_fingerprint(self):
  with patch.object(self.store,'scan',return_value=self.candidates[1]):
   with self.assertRaises(m.TrustError):self.commit()
  self.assertFalse(self.store.path.exists())
 def test_stale_revision_rejected_before_scan(self):
  with patch.object(self.store,'scan') as scan:
   with self.assertRaises(m.TrustError):self.commit(revision='bad')
   scan.assert_not_called()
 def test_enroll_then_rotate_and_replay(self):
  with patch.object(self.store,'scan',return_value=self.candidates[0]):
   result=self.commit();self.assertEqual(result['trusted'][0]['fingerprint'],self.fp)
   with self.assertRaises(m.TrustError):self.commit()
   with self.assertRaises(m.TrustError):self.commit('rotate')
 def test_unsafe_file_refused(self):
  self.store.path.write_text('');self.store.path.chmod(0o644)
  with self.assertRaises(m.TrustError):self.store.snapshot('192.0.2.1')
  self.store.path.unlink();self.store.path.symlink_to(self.root/'missing')
  with self.assertRaises(OSError):self.store.snapshot('192.0.2.1')
 def test_address_and_key_gates(self):
  for host in ('-bad','host:22','a,b','a\nfoo','*.example.org','user@host','bad..host'):
   with self.assertRaises(m.TrustError):m.address(host)
  self.assertEqual(m.address('2001:db8::1'),'2001:db8::1')
  with self.assertRaises(m.TrustError):m.keys('192.0.2.1 ssh-ed25519 YWJj')
 def test_hashed_entry_rotation(self):
  with patch.object(self.store,'scan',return_value=self.candidates[0]):self.commit()
  subprocess.run([m.binary('ssh-keygen'),'-H','-f',str(self.store.path)],capture_output=True,check=True)
  with patch.object(self.store,'scan',return_value=self.candidates[1]):self.commit('rotate',fp=next(iter(self.candidates[1])))
  self.assertEqual(len(self.store.snapshot('192.0.2.1')['trusted']),1)

class PolicyTrustTests(unittest.TestCase):
 def setUp(self):
  from test_policy_engine import Remote, Clock
  import ap_policy
  self.m=ap_policy
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.store=ap_policy.Store(Path(self.tmp.name)/'policy',clock=Clock())
  self.manager=ap_policy.Manager(self.store,Remote(),Clock(),lambda x:None,lambda x:None)
  from test_policy_model import AP
  self.ap=AP
 def test_inventory_scope_and_no_implicit_scan(self):
  with patch.object(m.TrustStore,'scan') as scan:
   self.assertEqual(self.manager.dispatch('trust_status',{'router_uuid':self.ap})['trust']['state'],'unenrolled')
   scan.assert_not_called()
  with self.assertRaises(self.m.PolicyError):self.manager.dispatch('trust_status',{'router_uuid':self.ap,'address':'192.0.2.99'})
 def test_confirmation_and_inventory_revision_guards(self):
  data=dict(router_uuid=self.ap,expected_address='192.0.2.99',revision='a'*64,verified_fingerprint='SHA256:'+'a'*43,operation='enroll',confirmed=True,actor='operator')
  with patch.object(m.TrustStore,'commit') as commit:
   with self.assertRaises(self.m.PolicyError):self.manager.dispatch('trust_commit',data)
   commit.assert_not_called()
 def test_nonterminal_fleet_work_blocks_rotation(self):
  from ap_jobs import JobStore
  import uuid
  journal=JobStore(self.store.root/'fleet-jobs'/'journal.sqlite')
  # Use the journal's native API/schema; no worker or AP access.
  import sqlite3
  with sqlite3.connect(journal.path) as db:
   db.execute('INSERT INTO jobs VALUES(?,?,?,?)',('x','x','diagnostic',1))
   db.execute('INSERT INTO targets VALUES(?,?,?,?,?,?)',('x',self.ap,0,'queued',None,None))
  host=self.manager.remote.inventory()[0]['address']
  data=dict(router_uuid=self.ap,expected_address=host,revision='a'*64,verified_fingerprint='SHA256:'+'a'*43,operation='enroll',confirmed=True,actor='operator')
  with patch.object(m.TrustStore,'commit') as commit:
   with self.assertRaisesRegex(self.m.PolicyError,'fleet work'):self.manager.dispatch('trust_commit',data)
   commit.assert_not_called()
