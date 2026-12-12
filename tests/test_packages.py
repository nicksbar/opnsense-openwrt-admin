import copy,json,sys,uuid,unittest
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src/opnsense/scripts/OPNsense/OpenWrtAdmin'))
import ap_packages as p
import test_policy_engine as engine

BOARD=dict(board_name='linksys,mx4200v1',model='MX4200v1',kernel='6.12.112',release=dict(target='qualcommax/ipq807x',version='25.12.6',revision='r33311'))
def raw(packages='wpad-mbedtls\t1-r1\nusteer\t2-r1\n',manager='apk'):
 return json.dumps(BOARD)+'\n__OWA_PACKAGES__\n'+manager+'\n'+packages+'__OWA_SPACE__\nFilesystem 1024-blocks Used Available Capacity Mounted on\n/dev/ubi 100000 1000 99000 1% /overlay\n'
def profile():return dict(name='Home full Wi-Fi',required=['wpad-mbedtls','usteer'],forbidden=['wpad-basic-mbedtls'],board='linksys,mx4200v1',target='qualcommax/ipq807x',manager='apk')
class Packages(unittest.TestCase):
 def test_inventory_apk(self):
  r=p.parse_inventory(raw());self.assertEqual(r['packages']['wpad-mbedtls'],'1-r1');self.assertEqual(r['free_bytes'],99000*1024)
 def test_inventory_opkg(self):self.assertEqual(p.parse_inventory(raw(manager='opkg'))['manager'],'opkg')
 def test_missing_and_duplicate_and_oversize_refused(self):
  for r in ('',raw(''),raw('wpad\t1\nwpad\t2\n'),raw(manager='other'),'x'*1048577,raw('evil;cmd\t2\n')):
   with self.subTest(r=r[:20]),self.assertRaises(p.PolicyError):p.parse_inventory(r)
 def test_matching_not_execution(self):
  r=p.compare(profile(),p.parse_inventory(raw()));self.assertTrue(r['matching']);self.assertFalse(r['execution_supported'])
 def test_basic_variant_conflict(self):
  r=p.compare(profile(),p.parse_inventory(raw('wpad-basic-mbedtls\t1-r1\nusteer\t2-r1\n')))
  self.assertEqual(r['missing'],['wpad-mbedtls']);self.assertEqual(r['forbidden_installed'],['wpad-basic-mbedtls']);self.assertTrue(r['blockers'])
 def test_core_and_low_space_refuse(self):
  pr=profile();pr['required']+=['kernel','kmod-ath11k'];observed=p.parse_inventory(raw());observed['free_bytes']=1
  self.assertEqual(len(p.compare(pr,observed)['blockers']),2)
 def test_board_target_manager_mismatch(self):
  observed=p.parse_inventory(raw());observed.update(board='other',target='other',manager='opkg');self.assertEqual(len(p.compare(profile(),observed)['blockers']),3)
 def test_no_automatic_removal(self):
  self.assertTrue(p.compare(profile(),p.parse_inventory(raw('wpad-mbedtls\t1-r1\nusteer\t2-r1\niperf3\t3-r1\n')))['matching'])
 def test_validation(self):
  for override in ({'required':['wpad-mbedtls','wpad-basic-mbedtls']},{'required':['a;reboot']},{'required':['a','a']},{'required':['a'],'forbidden':['a']},{'source':{'key':'secret'}}):
   with self.subTest(override=override),self.assertRaises(p.PolicyError):p.validate_profile(dict(profile(),**override))
 def test_no_ssh_in_removed_update(self):
  from test_broker import load_broker_module
  BROKER_MODULE=load_broker_module()
  broker=BROKER_MODULE.BrokerState.__new__(BROKER_MODULE.BrokerState);broker.run_ssh=Mock(side_effect=AssertionError('must not run SSH'))
  r=broker.apply_system_update({'router_uuid':str(uuid.uuid4())},{})
  self.assertFalse(r['ok']);broker.run_ssh.assert_not_called()
class PackageEngine(unittest.TestCase):
 setUp=engine.EngineTests.setUp
 def test_package_save_export_backup_revision(self):
  group=self.manager.save_group(dict(name='Home',profiles=[],members=[]))['group']
  pr=dict(profile(),group_id=group['id']);saved=self.manager.package_save(pr)['profile']
  self.assertEqual(len(self.manager.catalog()['package_profiles']),1)
  self.assertEqual(len(self.manager.dispatch('export',{})['library']['package_profiles']),1)
  backups=sorted(self.store.root.glob('library-*.json'));self.assertEqual(len(json.loads(backups[-1].read_text())['package_profiles']),1)
  with self.assertRaises(p.PolicyError):self.manager.package_save(dict(pr,id=saved['id']),0)
  with self.assertRaises(p.PolicyError):self.store.delete(group['id'],group['revision'])
  with self.assertRaises(p.PolicyError):self.manager.package_save(dict(pr,name='Duplicate'))
  self.store.delete(saved['id'],saved['revision']);self.store.delete(group['id'],group['revision'])
