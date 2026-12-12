from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src/opnsense/scripts/OPNsense/OpenWrtAdmin'))
import ap_logging as m
import ap_log_tunnel as t

AP='00000000-0000-0000-0000-000000000001'
class TunnelTests(unittest.TestCase):
 def test_source_ports_are_stable_bounded_and_collisions_refused(self):
  self.assertEqual(t.source_port(AP),60001)
  collision='00000000-0000-0000-0000-000000000fa1'
  with self.assertRaises(ValueError):m.render('192.0.2.1',5514,{AP:['192.0.2.2'],collision:['192.0.2.3']},secure=True)
 def test_secure_only_receiver_has_no_network_facing_listener(self):
  text=m.render('192.0.2.1',5514,{AP:['192.0.2.2']},secure=True,allow_udp=False)
  self.assertNotIn('transport("udp")',text)
  self.assertNotIn('ip("192.0.2.1")',text)
  self.assertIn('ip("127.0.0.1")',text)
  self.assertIn('set("192.0.2.2", value(".owa_peer"))',text)
  self.assertIn('set("ssh", value(".owa_transport"))',text)
 def test_liveness_requires_recent_running_heartbeat(self):
  with tempfile.TemporaryDirectory() as d,patch.object(m,'DATA',Path(d)):
   self.assertFalse(t.alive(AP))
   for heartbeat,running,expected in [(time.time()-30,True,False),(time.time(),False,False),(time.time(),True,True)]:
    m.write_json(Path(d)/('tunnel-'+AP+'.json'),dict(heartbeat=heartbeat,running=running))
    self.assertEqual(t.alive(AP),expected)
 def test_wait_port_checks_exact_ipv4_loopback_socket(self):
  with patch.object(m,'ssh') as ssh:t.wait_port(AP)
  self.assertIn('0100007F:3C9A',ssh.call_args.args[1])
  self.assertIn('/proc/net/tcp',ssh.call_args.args[1])
