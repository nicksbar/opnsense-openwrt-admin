import copy
import json
from pathlib import Path
import sys
import unittest
import uuid

BASE=Path(__file__).resolve().parents[1]/'src/opnsense/scripts/OPNsense/OpenWrtAdmin'
sys.path.insert(0,str(BASE))
import ap_policy_model as m

AP='00000000-0000-0000-0000-000000000001'
OTHER='00000000-0000-0000-0000-000000000002'

def snapshot():
 return dict(address='192.0.2.4',router_uuid=AP,configs={
  'network':{'lan':{'.type':'interface','.anonymous':False,'proto':'static','ipaddr':'192.0.2.4','device':'br-lan','gateway':'192.0.2.1'},
   'bridge':{'.type':'device','.anonymous':True,'type':'bridge','name':'br-lan','ports':['lan1','lan2']}},
  'wireless':{'radio0':{'.type':'wifi-device','band':'5g','path':'device-specific0','country':'US','channel':'44','htmode':'HE80'},
   'radio1':{'.type':'wifi-device','band':'2g','path':'device-specific1','channel':'1','country':'US','htmode':'HE20'},
   'radio2':{'.type':'wifi-device','band':'5g','path':'device-specific2','channel':'124','country':'US','htmode':'HE80'},
   'ap0':{'.type':'wifi-iface','mode':'ap','ssid':'test','device':'radio0','network':'lan','encryption':'psk2','key':'DO_NOT_LEAK_PSK','nasid':'AP-UNIQUE','ieee80211k':'1'},
   'ap1':{'.type':'wifi-iface','mode':'ap','ssid':'test','device':'radio1','network':'lan','encryption':'psk2','key':'DO_NOT_LEAK_PSK'}},
  'firewall':{'zone':{'.type':'zone','name':'lan'},'rule':{'.type':'rule','name':'Example','src':'lan','target':'ACCEPT'}},
  'system':{'system':{'.type':'system','hostname':'unique-ap','timezone':'UTC'}}},
  ports=['lan1','lan2','br-lan','lo'],radio_caps={r:{'htmodes':['HE20','HE80'],'channels':[1,44,124]} for r in ['radio0','radio1','radio2']},
  runtime={'radio0':{'up':True,'interfaces':[{'section':'ap0'}]},'radio1':{'up':True,'interfaces':[{'section':'ap1'}]}},
  interfaces={'interface':[{'interface':'lan','up':True}]},tools={'uci_apply':True,'fw4':True},pending={},raw_files={'network':'private-config','wireless':'DO_NOT_LEAK_RAW'},fingerprint='before')

def profile(scope,selector,values,**extra):
 return m.validate_profile(dict(name='test '+scope,scope=scope,entries=[dict(id=str(uuid.uuid4()),selector=selector,values=values,**extra)]))

class ModelTests(unittest.TestCase):
 def test_import_is_scoped_and_does_not_copy_identity_or_channels(self):
  snap=snapshot()
  for scope in m.SCOPES:
   entries=m.import_entries(snap,scope,AP)
   self.assertTrue(entries)
   text=json.dumps(entries)
   for secret in ['DO_NOT_LEAK_PSK','DO_NOT_LEAK_RAW','192.0.2.4','device-specific','AP-UNIQUE']:
    self.assertNotIn(secret,text)
   if scope=='radio':self.assertTrue(all('channel' not in e['values'] for e in entries))
   if scope=='system':self.assertTrue(all('hostname' not in e['values'] for e in entries))

 def test_secret_import_is_explicit_and_readback_masked(self):
  entries=m.import_entries(snapshot(),'wifi',AP,True)
  p=m.validate_profile(dict(name='import',scope='wifi',entries=entries))
  self.assertIn('DO_NOT_LEAK_PSK',json.dumps(p))
  public=m.redact_profile(p);self.assertNotIn('DO_NOT_LEAK_PSK',json.dumps(public))
  self.assertEqual(m.validate_profile(public,p)['entries'][0]['values']['key'],'DO_NOT_LEAK_PSK')

 def test_ambiguous_band_requires_binding_not_radio0_guess(self):
  p=profile('radio',dict(kind='radio',band='5g',role='primary'),{'htmode':'HE20'})
  member=dict(router_uuid=OTHER,bindings={},overrides=[])
  with self.assertRaises(m.PolicyError):m.plan_target([p],member,snapshot())
  member['bindings'][p['entries'][0]['id']]='radio2'
  plan=m.plan_target([p],member,snapshot())
  self.assertEqual(plan['operations'],[dict(package='wireless',section='radio2',option='htmode',value='HE20')])
  self.assertEqual(plan['effective']['wireless']['radio0']['channel'],'44')
  self.assertEqual(plan['effective']['wireless']['radio2']['channel'],'124')

 def test_source_mapping_only_applies_to_original_ap(self):
  entries=m.import_entries(snapshot(),'radio',AP);p=m.validate_profile(dict(name='radios',scope='radio',entries=entries))
  self.assertEqual(m.plan_target([p],dict(router_uuid=AP),snapshot())['operations'],[])
  with self.assertRaises(m.PolicyError):m.plan_target([p],dict(router_uuid=OTHER),snapshot())

 def test_conflicts_require_explicit_override(self):
  a=profile('wifi',dict(kind='ssid',ssid='test',band='all'),{'hidden':'0'})
  b=profile('wifi',dict(kind='ssid',ssid='test',band='all'),{'hidden':'1'})
  with self.assertRaises(m.PolicyError):m.plan_target([a,b],dict(router_uuid=AP),snapshot())
  member=dict(router_uuid=AP,overrides=[dict(package='wireless',section=n,scope='wifi',option='hidden',value='0') for n in ['ap0','ap1']])
  plan=m.plan_target([a,b],member,snapshot())
  self.assertTrue(all(x['owners']==['AP override'] for x in plan['evidence']))

 def test_network_and_vlan_can_be_created_without_cloning_ip(self):
  p=m.validate_profile(dict(name='guest VLAN',scope='network',entries=[
   dict(selector=dict(kind='bridge-vlan',device='br-lan',vlan='100'),values=dict(device='br-lan',vlan='100',ports=['lan1:t','lan2:t']),create=True),
   dict(selector=dict(kind='interface',name='guest'),values=dict(device='br-lan.100',proto='none'),create=True)]))
  plan=m.plan_target([p],dict(router_uuid=AP),snapshot())
  self.assertEqual(len(plan['operations']),2)
  self.assertEqual(plan['effective']['network']['lan']['ipaddr'],'192.0.2.4')
  self.assertEqual(plan['effective']['network']['guest']['device'],'br-lan.100')
  self.assertTrue(plan['warnings'])

 def test_missing_ports_and_unsafe_management_changes_are_rejected(self):
  for selector,values in [(dict(kind='interface',name='lan'),{'proto':'dhcp'}),
     (dict(kind='device',name='br-lan'),{'ports':['missingport']}),
     (dict(kind='device',name='br-lan'),{'name':'br-other'})]:
   p=profile('network',selector,values)
   with self.assertRaises(m.PolicyError):m.plan_target([p],dict(router_uuid=AP),snapshot())
  with self.assertRaises(m.PolicyError):profile('network',dict(kind='interface',name='lan'),{'ipaddr':'192.0.2.10'})

 def test_capabilities_validate_fixed_channel_and_width(self):
  for values in [{'channel':'165'},{'htmode':'EHT320'}]:
   p=profile('radio',dict(kind='radio',band='2g'),values)
   with self.assertRaises(m.PolicyError):m.plan_target([p],dict(router_uuid=AP),snapshot())

 def test_key_diff_and_private_snapshots_never_appear_in_public_plan(self):
  p=profile('wifi',dict(kind='ssid',ssid='test',band='all'),{'key':'NEW_PRIVATE_PSK'})
  plan=m.plan_target([p],dict(router_uuid=AP),snapshot());plan['before']=snapshot()
  text=json.dumps(m.redact_plan(plan))
  for private in ['DO_NOT_LEAK_PSK','NEW_PRIVATE_PSK','DO_NOT_LEAK_RAW','raw_files','effective']:
   self.assertNotIn(private,text)
  self.assertIn('[set]',text)

 def test_merge_conflicts_are_explicit_and_secret_safe(self):
  a=profile('wifi',dict(kind='ssid',ssid='test',band='all'),{'hidden':'0','key':'DO_NOT_LEAK_PSK'})
  b=profile('wifi',dict(kind='ssid',ssid='test',band='all'),{'hidden':'1','key':'ANOTHER_PRIVATE_PSK'})
  rows=m.compare_profiles(a,b);self.assertNotIn('PRIVATE_PSK',json.dumps(rows));self.assertNotIn('DO_NOT_LEAK',json.dumps(rows))
  with self.assertRaises(m.PolicyError):m.merge_profiles(a,b,'merged',{})
  choices={x['key']:'left' for x in rows if x['conflict']}
  c=m.merge_profiles(a,b,'merged',choices)
  self.assertEqual(c['entries'][0]['values']['hidden'],'0')

 def test_unsupported_or_injection_fields_are_not_commands(self):
  for values in [{'path':'/some/device'},{'nasid':'same-identity'},{'random_option':'$(reboot)'}]:
   with self.assertRaises(m.PolicyError):profile('wifi',dict(kind='ssid',ssid='test'),values)
  p=profile('wifi',dict(kind='ssid',ssid='test'),{'ssid':"legit' $(text)"})
  self.assertEqual(p['entries'][0]['values']['ssid'],"legit' $(text)")
