import json
import sys
from pathlib import Path
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src/opnsense/scripts/OPNsense/OpenWrtAdmin'))
import broker
class PluginLogSecurityTests(unittest.TestCase):
 def test_structured_credentials_and_free_text_masked_before_syslog(self):
  key='ssh-ed25519 '+'A'*80
  fingerprint='SHA256:'+'B'*43
  with patch.object(broker.syslog,'syslog') as log:
   broker.log_event(6,'safe.event',private_key='raw-private',nested={'public_key':key,'fingerprint':fingerprint,'message':'auth '+fingerprint+' password=do-not-store'},status='ok')
  message=log.call_args.args[1]
  for raw in ['raw-private','A'*80,'B'*43,'do-not-store']:self.assertNotIn(raw,message)
  parsed=json.loads(message);self.assertEqual(parsed['context']['status'],'ok');self.assertEqual(parsed['event'],'safe.event')
 def test_exception_details_and_trace_are_not_collected(self):
  with patch.object(broker.syslog,'syslog') as log:
   try:raise ValueError('UNRECOGNIZABLE_SENSITIVE_CONFIG')
   except Exception as exc:broker.log_exception('failed',exc)
  message=log.call_args.args[1]
  self.assertNotIn('UNRECOGNIZABLE_SENSITIVE_CONFIG',message);self.assertIn('ValueError',message)
