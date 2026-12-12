"""Exercise actual inventory fragment, not just pre-normalized manager labels."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from test_packages import p, raw, BOARD

class PortableInventory(unittest.TestCase):
 def test_opkg_installed_records_only(self):
  records='''Package: absent
Version: 99
Status: deinstall ok not-installed

Package: wpad-mbedtls
Status: hold ok installed
Version: 1-r1

Package: unpacked
Version: 3
Status: install ok unpacked

Package: usteer
Version: 2-r1
Status: install ok installed
'''
  with tempfile.TemporaryDirectory() as directory:
   path=Path(directory)/'status';path.write_text(records)
   script=p.OPKG_INVENTORY.replace('/usr/lib/opkg/status',str(path))
   result=subprocess.run(['sh','-c',script],text=True,capture_output=True,check=True,timeout=3)
  self.assertEqual(result.stdout,'wpad-mbedtls\t1-r1\nusteer\t2-r1\n')
  self.assertEqual(set(p.parse_inventory(raw(result.stdout,manager='opkg'))['packages']),{'usteer','wpad-mbedtls'})
 def test_bad_release_metadata_fails_closed(self):
  for release in (None,[],True,42,'release'):
   value=dict(BOARD,release=release)
   with self.subTest(release=release),self.assertRaises(p.PolicyError):
    p.parse_inventory(raw().replace(json.dumps(BOARD),json.dumps(value)))
 def test_script_uses_tested_fragment(self):
  self.assertIn(p.OPKG_INVENTORY,p.SCRIPT)
  subprocess.run(['sh','-n'],input=p.SCRIPT,text=True,check=True,timeout=3)
