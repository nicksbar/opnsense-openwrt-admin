from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

BASE=Path(__file__).resolve().parents[1]/'src/opnsense/scripts/OPNsense/OpenWrtAdmin'
sys.path.insert(0,str(BASE))
import ap_logs as m

class RedactionTests(unittest.TestCase):
 def test_public_keys_and_fingerprints_are_not_log_data(self):
  tests=[('ssh-ed25519 '+'A'*72,'A'*72),('ecdsa-sha2-nistp256 '+'B'*100,'B'*100),
   ('Pubkey auth succeeded for root with ssh-ed25519 key SHA256:'+'C'*43,'C'*43),
   ('MD5:'+':'.join(['ab']*16),':'.join(['ab']*16)),
   ('Key fingerprint '+':'.join(['ab']*16),':'.join(['ab']*16)),
   ('PUBLIC_KEY="ssh-ed25519 '+'A'*80+'"','A'*80),
   ('-----BEGIN PUBLIC KEY-----','BEGIN PUBLIC KEY'),
   ('-----BEGIN CERTIFICATE-----','BEGIN CERTIFICATE'),
   ('aZ8/+'*30,'aZ8/+'*30)]
  for text,secret in tests:
   with self.subTest(text=text[:40]):self.assertNotIn(secret,m.sanitize(text))

 def test_structured_and_uci_credentials(self):
  for text in ['{"key":"household-secret"}','wireless.ap.key=household-secret',
   'auth_secret=household-secret','Authorization:household-secret','cookie=household-secret',
   'ubus_rpc_session=household-secret','psk="household-secret"']:
   self.assertNotIn('household-secret',m.sanitize(text))

 def test_useful_events_are_not_erased(self):
  text='hostapd: key addition failed for 02:11:22:33:44:55; auth succeeded from 192.0.2.1'
  self.assertEqual(m.sanitize(text),text)

 def test_read_defense_and_history_scrub_preserve_receipts(self):
  with tempfile.TemporaryDirectory() as d:
   store=m.APLogStore(str(Path(d)/'logs.sqlite'),{'192.0.2.1':'ap'},clock=lambda:1000)
   secret='SHA256:'+'B'*43
   with closing(store.connect()) as db,db:
    db.execute('INSERT INTO ap_logs(received_at,router_uuid,peer_ip,category,message,hostname) VALUES(?,?,?,?,?,?)',(990,'ap','192.0.2.1','authentication','key '+secret,secret))
   self.assertNotIn(secret,json.dumps(store.query()))
   self.assertNotIn(secret,json.dumps(store.search()))
   self.assertEqual(store.scrub_history(),1);self.assertEqual(store.scrub_history(),0)
   with closing(store.connect()) as db:
    row=db.execute('SELECT * FROM ap_logs').fetchone()
    self.assertEqual(row['received_at'],990);self.assertNotIn(secret,row['message']);self.assertNotIn(secret,row['hostname'])
