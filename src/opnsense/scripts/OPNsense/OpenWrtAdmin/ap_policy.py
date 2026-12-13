"""Root-owned configuration library and durable sequential native UCI applies.

HTTP interface is the existing loopback broker behind authenticated/CSRF-protected
OPNsense APIs. Secrets never appear in public profiles, diffs, jobs or argv.
AP mutations use strict inventory SSH trust and rpcd session apply/confirm with an
AP-local rollback timer, independent of this process and browser connection.
"""
from contextlib import closing
import copy
import datetime
import fcntl
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import shlex
import sqlite3
import subprocess
import sys
import time
import uuid

import ap_logging as transport
from ap_operation import ap_lease
from ap_policy_model import (PolicyError,FIELDS,SCOPES,SECRET_OPTIONS,KEEP,ident,bounded,token,
 validate_profile,redact_profile,import_entries,plan_target,redact_plan,compare_profiles,merge_profiles,band_of,addresses)

DATA=Path('/var/db/openwrt-admin/policy')
PACKAGES=('network','wireless','firewall','system')
WINDOW=180
ACTIVE={'queued','running'}


def canonical(value):return json.dumps(value,sort_keys=True,separators=(',',':'))
def hash_json(value):return hashlib.sha256(canonical(value).encode()).hexdigest()


class Store:
 def __init__(self,root=None,clock=time.time):
  self.root=Path(root) if root is not None else DATA;self.clock=clock
  for p in [self.root,*self.root.parents]:
   if p.is_symlink():raise PolicyError('Policy storage symlink refused.')
  self.root.mkdir(mode=0o700,parents=True,exist_ok=True)
  if self.root.stat().st_uid!=os.geteuid():raise PolicyError('Policy storage owner mismatch.')
  self.root.chmod(0o700);self.path=self.root/'policy.sqlite'
  if self.path.is_symlink():raise PolicyError('Policy database symlink refused.')
  with closing(self.connect()) as db,db:
   db.executescript('''CREATE TABLE IF NOT EXISTS objects(id TEXT PRIMARY KEY,kind TEXT NOT NULL,revision INTEGER NOT NULL,payload TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS plans(id TEXT PRIMARY KEY,created REAL NOT NULL,payload TEXT NOT NULL,job_id TEXT);
    CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,request_id TEXT UNIQUE NOT NULL,plan_id TEXT UNIQUE NOT NULL,created REAL NOT NULL,updated REAL NOT NULL,status TEXT NOT NULL,payload TEXT NOT NULL);''')
  self.path.chmod(0o600)

 def connect(self):
  db=sqlite3.connect(self.path,timeout=5);db.row_factory=sqlite3.Row
  db.execute('PRAGMA journal_mode=DELETE');db.execute('PRAGMA max_page_count=16384')
  return db

 def objects(self,kind=None):
  with closing(self.connect()) as db:
   rows=db.execute('SELECT * FROM objects'+(' WHERE kind=?' if kind else '')+' ORDER BY rowid', (kind,) if kind else ())
   return [dict(json.loads(r['payload']),revision=r['revision']) for r in rows]

 def get(self,object_id,kind=None):
  ident(object_id)
  with closing(self.connect()) as db:r=db.execute('SELECT * FROM objects WHERE id=?',(object_id,)).fetchone()
  if not r or kind and r['kind']!=kind:raise PolicyError('Object not found.')
  return dict(json.loads(r['payload']),revision=r['revision'])

 def active(self,db):
  return db.execute("SELECT id FROM jobs WHERE status IN ('queued','running') LIMIT 1").fetchone()

 def save(self,kind,obj,revision=0):
  if type(revision) is not int or revision<0:raise PolicyError('Invalid revision.')
  with closing(self.connect()) as db,db:
   db.execute('BEGIN IMMEDIATE')
   if self.active(db):raise PolicyError('An apply is in progress; wait before editing configuration.')
   old=db.execute('SELECT * FROM objects WHERE id=?',(obj['id'],)).fetchone()
   if (old['revision'] if old else 0)!=revision:raise PolicyError('Object changed; reload before saving.')
   if old and old['kind']!=kind:raise PolicyError('Object type mismatch.')
   total=db.execute('SELECT count(*) FROM objects WHERE kind=?',(kind,)).fetchone()[0]
   if not old and total>=(128 if kind=='profile' else 32):raise PolicyError('Configuration library limit reached.')
   if kind=='package_profile' and obj.get('group_id'):
    if not db.execute("SELECT id FROM objects WHERE id=? AND kind='group'",(obj['group_id'],)).fetchone():raise PolicyError('Configuration group no longer exists.')
    for other in db.execute("SELECT id,payload FROM objects WHERE kind='package_profile' AND id!=?",(obj['id'],)):
     if json.loads(other['payload']).get('group_id')==obj['group_id']:raise PolicyError('A group can have only one package profile; edit its existing profile.')
   if kind=='group':
    for other in db.execute("SELECT id,payload FROM objects WHERE kind='group' AND id!=?",(obj['id'],)):
     members={m['router_uuid'] for m in json.loads(other['payload'])['members']}
     if members & {m['router_uuid'] for m in obj['members']}:raise PolicyError('An AP can belong to only one configuration group.')
   if len(canonical(obj).encode())>131072:raise PolicyError('Configuration object is too large.')
   db.execute('INSERT OR REPLACE INTO objects VALUES(?,?,?,?)',(obj['id'],kind,revision+1,canonical(obj)))
  self.backup_library()
  return dict(obj,revision=revision+1)

 def delete(self,object_id,revision):
  ident(object_id)
  with closing(self.connect()) as db,db:
   db.execute('BEGIN IMMEDIATE')
   if self.active(db):raise PolicyError('An apply is in progress.')
   r=db.execute('SELECT * FROM objects WHERE id=?',(object_id,)).fetchone()
   if not r or r['revision']!=revision:raise PolicyError('Object changed; reload before deleting.')
   for row in db.execute("SELECT payload FROM objects WHERE kind='group'"):
    if object_id in json.loads(row['payload'])['profiles']:raise PolicyError('Remove this profile from its groups before deleting it.')
   for row in db.execute("SELECT payload FROM objects WHERE kind='package_profile'"):
    if json.loads(row['payload']).get('group_id')==object_id:raise PolicyError('Detach the package profile before deleting its group.')
   db.execute('DELETE FROM objects WHERE id=?',(object_id,))
  self.backup_library()

 def backup_library(self):
  # Root-only bounded configuration snapshots, separate from job/config backups.
  payload=dict(schema=1,profiles=self.objects('profile'),groups=self.objects('group'),package_profiles=self.objects('package_profile'))
  path=self.root/('library-'+str(time.time_ns())+'.json')
  transport.atomic(path,canonical(payload).encode())
  for p in sorted(self.root.glob('library-*.json'),reverse=True)[8:]:
   if p.is_symlink():raise PolicyError('Backup symlink refused.')
   p.unlink()

 def put_plan(self,payload):
  pid=str(uuid.uuid4())
  with closing(self.connect()) as db,db:
   db.execute('DELETE FROM plans WHERE job_id IS NULL AND created < ?',(self.clock()-600,))
   # Preserve plans owned by retained jobs. Bound transient full-config snapshots.
   count=db.execute('SELECT count(*) FROM plans WHERE job_id IS NULL').fetchone()[0]
   if count>=10:
    db.execute('DELETE FROM plans WHERE id IN (SELECT id FROM plans WHERE job_id IS NULL ORDER BY created LIMIT ?)',(count-9,))
   db.execute('INSERT INTO plans VALUES(?,?,?,NULL)',(pid,self.clock(),canonical(payload)))
  return pid

 def plan(self,pid):
  ident(pid)
  with closing(self.connect()) as db:r=db.execute('SELECT * FROM plans WHERE id=?',(pid,)).fetchone()
  if not r:raise PolicyError('Plan not found or expired.')
  return dict(json.loads(r['payload']),created=r['created'],id=r['id'],job_id=r['job_id'])

 def job(self,jid):
  ident(jid)
  with closing(self.connect()) as db:r=db.execute('SELECT * FROM jobs WHERE id=?',(jid,)).fetchone()
  if not r:raise PolicyError('Job not found.')
  return dict(json.loads(r['payload']),id=r['id'],status=r['status'],created=r['created'],updated=r['updated'],plan_id=r['plan_id'])

 def update_job(self,jid,job,status=None):
  with closing(self.connect()) as db,db:
   db.execute('UPDATE jobs SET status=?,payload=?,updated=? WHERE id=?',(status or job['status'],canonical(job),self.clock(),jid))

 def jobs(self):
  with closing(self.connect()) as db:ids=[r[0] for r in db.execute('SELECT id FROM jobs ORDER BY created DESC LIMIT 30')]
  return [self.job(i) for i in ids]


class Remote:
 def inventory(self):
  root=transport.read_root(transport.CONFIG)
  return [dict(router_uuid=r.get('uuid'),label=r.findtext('hostname') or r.findtext('address'),address=r.findtext('address')) for r in root.findall('./OPNsense/OpenWrtAdmin/routers/router')]

 def ssh(self,router_uuid,script):return transport.ssh(router_uuid,script,response_limit=1048576)

 def snapshot(self,router_uuid,caps=True):
  router=next((r for r in self.inventory() if r['router_uuid']==router_uuid),None)
  if not router:raise PolicyError('AP is not in inventory.')
  script=['set -eu',"printf '{\"configs\":{'" ]
  for i,pkg in enumerate(PACKAGES):
   script+=["printf "+shlex.quote((',' if i else '')+json.dumps(pkg)+':'), "ubus -S call uci get "+shlex.quote(json.dumps({'config':pkg}))+" || printf '{}'" ]
  script += ["printf '},\"runtime\":'", "ubus -S call network.wireless status || printf '{}'", "printf ',\"interfaces\":'", "ubus -S call network.interface dump || printf '{}'", "printf ',\"pending\":'", "ubus -S call uci changes || printf '{}'", "printf ',\"tools\":{'", "printf '\"fw4\":'; if command -v fw4 >/dev/null; then printf true; else printf false; fi", "printf ',\"uci_apply\":'; if ubus -v list uci | grep -q '\"confirm\"'; then printf true; else printf false; fi", "printf '},\"raw_files\":{'" ]
  for i,pkg in enumerate(PACKAGES):
   script += ["printf "+shlex.quote((',' if i else '')+json.dumps(pkg)+':"'), "if [ -f /etc/config/"+pkg+" ]; then base64 /etc/config/"+pkg+" | tr -d '\\n'; fi", "printf '\"'"]
  script += ["printf '}}\\n'", "printf '__OWA_PORTS__\\n'", 'ls -1 /sys/class/net']
  raw=self.ssh(router_uuid,'\n'.join(script)+'\n')
  if len(raw)>1048576:raise PolicyError('AP configuration response exceeds the safety bound.')
  body,ports=raw.split('__OWA_PORTS__\n',1);result=json.loads(body)
  result['configs']={p:result['configs'][p].get('values',{}) for p in PACKAGES}
  if any(len(canonical(v))>131072 for v in result['configs'].values()):raise PolicyError('AP package exceeds the supported size.')
  result.update(address=router['address'],router_uuid=router_uuid,ports=[x for x in ports.splitlines() if re.fullmatch('[a-zA-Z0-9_.-]{1,63}',x)])
  result['fingerprint']=hash_json(result['raw_files']);result['radio_caps']={}
  if caps:
   radios=[n for n,v in result['configs']['wireless'].items() if v.get('.type')=='wifi-device']
   pieces=['set -eu',"printf '{'"]
   for i,name in enumerate(radios):
    token(name);args=shlex.quote(json.dumps(dict(device=name)))
    pieces += ["printf "+shlex.quote((',' if i else '')+json.dumps(name)+':{"info":'), 'ubus -S call iwinfo info '+args+" 2>/dev/null || printf '{}'", "printf ',\"freqlist\":'", 'ubus -S call iwinfo freqlist '+args+" 2>/dev/null || printf '{}'", "printf '}'"]
   pieces += ["printf '}\\n'"]
   data=json.loads(self.ssh(router_uuid,'\n'.join(pieces)+'\n')) if radios else {}
   for name,row in data.items():
    info=row.get('info',{});freq=row.get('freqlist',{}).get('results',[])
    result['radio_caps'][name]=dict(htmodes=info.get('htmodes',[]),channels=[r['channel'] for r in freq if not r.get('restricted') and 'channel' in r])
  return result

 def prepare(self,router_uuid,operations):
  """Native session-local staging. No commits, reloads or live UCI-file writes."""
  packages=sorted({o['package'] for o in operations})
  calls=[]
  for op in operations:
   payload=dict(config=op['package'],section=op['section'])
   if op.get('create'):
    payload=dict(config=op['package'],type=op['create'],name=op['section'],values=op['values']);method='add'
   elif op['value'] is None:payload['option']=op['option'];method='delete'
   else:payload['values']={op['option']:op['value']};method='set'
   # Session token is inserted by JSON construction on the AP, never by eval.
   encoded=json.dumps(payload,separators=(',',':'))
   calls.append("ubus -S call uci "+method+" "+shlex.quote(encoded[:-1])+"',\"ubus_rpc_session\":\"'\"$sid\"'\"}' >/dev/null")
  access=[[p,action] for p in packages for action in ('read','write')]
  grant=json.dumps(dict(scope='uci',objects=access),separators=(',',':'))
  script="""set -eu
sid=$(ubus -S call session create '{"timeout":600}' | jsonfilter -e '@.ubus_rpc_session')
[ ${#sid} -eq 32 ] || exit 1
case "$sid" in *[!0-9a-f]*) exit 1;; esac
trap 'ubus call session destroy "{\\"ubus_rpc_session\\":\\"$sid\\"}" >/dev/null 2>&1 || true' EXIT
"""
  script+="ubus -S call session grant "+shlex.quote(grant[:-1])+"',\"ubus_rpc_session\":\"'\"$sid\"'\"}' >/dev/null\n"
  script+='\n'.join(calls)+'\n'
  script+="printf '{\"session\":\"%s\"}\\n' \"$sid\"\ntrap - EXIT\n"
  result=json.loads(self.ssh(router_uuid,script))
  if not re.fullmatch('[a-f0-9]{32}',result.get('session','')):raise PolicyError('Invalid native session response.')
  return result['session']

 def native(self,router_uuid,method,session,**args):
  if method not in ('apply','confirm','rollback'):raise PolicyError('Unsupported native action.')
  if not re.fullmatch('[a-f0-9]{32}',session):raise PolicyError('Invalid session token.')
  args.update(ubus_rpc_session=session)
  return self.ssh(router_uuid,'set -eu\nubus -S call uci '+method+' '+shlex.quote(json.dumps(args))+' >/dev/null\n')

 def discard(self,router_uuid,session):
  if re.fullmatch('[a-f0-9]{32}',session):
   self.ssh(router_uuid,'ubus -S call session destroy '+shlex.quote(json.dumps(dict(ubus_rpc_session=session)))+' >/dev/null\n')

 def health(self,router_uuid,plan):
  snap=self.snapshot(router_uuid,caps=False);effective=plan['effective']
  for op in plan['operations']:
   row=snap['configs'][op['package']].get(op['section'],{})
   expected=op['values'] if op.get('create') else {op['option']:op['value']}
   for key,val in expected.items():
    actual=row.get(key)
    if isinstance(val,list):actual=actual if isinstance(actual,list) else str(actual or '').split()
    elif actual is not None:actual=str(actual)
    if actual!=val:raise PolicyError('Effective AP configuration has not matched the reviewed plan.')
  wifi=effective['wireless'];runtime=snap['runtime'];active={}
  for radio,info in runtime.items():
   if not info.get('up'):continue
   for interface in info.get('interfaces',[]):active[interface.get('section')]=radio
  for name,row in wifi.items():
   if row.get('.type')!='wifi-iface' or row.get('mode')!='ap' or str(row.get('disabled','0'))=='1':continue
   radio=row.get('device');device=wifi.get(radio,{})
   if str(device.get('disabled','0'))=='1':continue
   if active.get(name)!=radio:raise PolicyError('An expected BSS is not up yet (including possible DFS CAC).')
  owners=[n for n,r in effective['network'].items() if r.get('.type')=='interface' and snap['address'] in addresses(r)]
  ready={r.get('interface'):r for r in snap.get('interfaces',{}).get('interface',[]) if r.get('up')}
  if not owners or not all(n in ready for n in owners):raise PolicyError('Management interface is not operational.')
  firewall=transport.read_root(transport.CONFIG).findtext('./interfaces/lan/ipaddr','')
  address=str(ipaddress.IPv4Address(firewall))
  checks=['set -eu','ping -c 1 -W 2 '+shlex.quote(address)+' >/dev/null']
  if any(o['package']=='firewall' for o in plan['operations']):checks.append('fw4 check >/dev/null 2>&1')
  self.ssh(router_uuid,'\n'.join(checks)+'\n')
  return snap


class Manager:
 def __init__(self,store=None,remote=None,clock=time.time,spawn=None,sleep=time.sleep):
  self.store=store or Store();self.remote=remote or Remote();self.clock=clock;self.spawn=spawn or self.launch;self.sleep=sleep

 def catalog(self):
  groups=self.store.objects('group');membership={m['router_uuid']:dict(id=g['id'],name=g['name']) for g in groups for m in g['members']}
  inventory=[dict(r,group=membership.get(r['router_uuid'])) for r in self.remote.inventory()]
  return dict(status='ok',schema=1,fields=FIELDS,profiles=[redact_profile(p) for p in self.store.objects('profile')],groups=groups,package_profiles=self.store.objects('package_profile'),inventory=inventory,jobs=[self.public_job(j) for j in self.store.jobs()])

 def inspect(self,router_uuid,scope):
  ident(router_uuid);snap=self.remote.snapshot(router_uuid)
  entries=import_entries(snap,scope,router_uuid)
  public=redact_profile(dict(entries=entries))['entries']
  return dict(status='ok',entries=public,radios=[dict(section=n,band=band_of(v),channel=v.get('channel'),htmode=v.get('htmode')) for n,v in snap['configs']['wireless'].items() if v.get('.type')=='wifi-device'],native_apply=snap.get('tools',{}).get('uci_apply',False),targets=[dict(package=p,section=n,type=v.get('.type'),label=v.get('name') or v.get('ssid') or n) for p,rows in snap['configs'].items() for n,v in rows.items() if v.get('.type') in ('wifi-device','wifi-iface','interface','device','bridge-vlan','rule','system')])

 def save_profile(self,profile,revision=0):
  old=self.store.get(profile['id'],'profile') if profile.get('id') else None
  p=validate_profile(profile,old)
  result=self.store.save('profile',p,revision)
  return dict(status='ok',profile=redact_profile(result))

 def import_profile(self,router_uuid,scope,name,selection,include_secrets=False):
  ident(router_uuid);bounded(name,80)
  if type(include_secrets) is not bool:raise PolicyError('Invalid credential import flag.')
  if not isinstance(selection,list) or not selection or len(selection)>32:raise PolicyError('Select source entries to import.')
  snap=self.remote.snapshot(router_uuid);all_entries=import_entries(snap,scope,router_uuid,include_secrets)
  # Compare stable source-section names rather than inspection-generated UUIDs.
  entries=[e for e in all_entries if e['origin']['section'] in selection]
  if len(entries)!=len(set(selection)):raise PolicyError('Source configuration changed; inspect it again before importing.')
  p=validate_profile(dict(name=name,scope=scope,entries=entries))
  result=self.store.save('profile',p)
  return dict(status='ok',profile=redact_profile(result))

 def save_group(self,group,revision=0):
  if not isinstance(group,dict) or set(group)-{'id','name','profiles','members','description','revision'}:raise PolicyError('Invalid group fields.')
  g=copy.deepcopy(group);g['id']=ident(g.get('id') or str(uuid.uuid4()));bounded(g.get('name'),80)
  profiles=g.get('profiles');members=g.get('members')
  if not isinstance(profiles,list) or len(profiles)>32 or len(set(profiles))!=len(profiles):raise PolicyError('Select at most 32 distinct profiles.')
  for pid in profiles:self.store.get(pid,'profile')
  if not isinstance(members,list) or len(members)>8:raise PolicyError('Select at most 8 APs per group for bounded sequential rollout.')
  inventory={r['router_uuid'] for r in self.remote.inventory()};seen=set()
  for member in members:
   if not isinstance(member,dict) or set(member)-{'router_uuid','bindings','overrides'}:raise PolicyError('Invalid group member.')
   mid=ident(member.get('router_uuid'))
   if mid not in inventory or mid in seen:raise PolicyError('Choose distinct inventory APs.')
   seen.add(mid)
   member.setdefault('bindings',{});member.setdefault('overrides',[])
   if not isinstance(member['bindings'],dict) or len(member['bindings'])>128 or not isinstance(member['overrides'],list) or len(member['overrides'])>64:raise PolicyError('Too many or invalid AP overrides.')
   for eid,target in member['bindings'].items():ident(eid);token(target)
   for override in member['overrides']:
    if not isinstance(override,dict) or override.get('option') in SECRET_OPTIONS:raise PolicyError('Secret overrides are not allowed; use a dedicated profile with explicit credential ownership.')
    if set(override)!={'package','section','option','value','scope'}:raise PolicyError('Invalid AP override.')
    if override['scope'] not in SCOPES:raise PolicyError('Invalid override scope.')
    from ap_policy_model import option,package
    if package(override['scope'])!=override['package']:raise PolicyError('Invalid override package.')
    override['value']=option(override['scope'],override['option'],override['value'])
    token(override['section'])
  g['description']=str(g.get('description',''))[:512]
  result=self.store.save('group',g,revision)
  return dict(status='ok',group=result)

 def preview(self,group_id):
  group=self.store.get(ident(group_id),'group')
  if not group['members'] or not group['profiles']:raise PolicyError('Choose group members and profiles before comparing live APs.')
  profiles=[self.store.get(pid,'profile') for pid in group['profiles']]
  targets=[];errors=[]
  for member in group['members']:
   try:
    snapshot=self.remote.snapshot(member['router_uuid'])
    if not snapshot.get('tools',{}).get('uci_apply'):raise PolicyError('Native AP apply/confirm support is required.')
    if snapshot.get('pending',{}).get('changes'):raise PolicyError('AP has pending local UCI changes; resolve them before applying a profile.')
    result=plan_target(profiles,member,snapshot)
    if any(o['package']=='firewall' for o in result['operations']) and not snapshot.get('tools',{}).get('fw4'):raise PolicyError('Native fw4 validation is unavailable.')
    targets.append(dict(router_uuid=member['router_uuid'],before=snapshot,**result))
   except (PolicyError,ValueError,RuntimeError,OSError):
    # Own policy messages are safe; transport/config exceptions are never echoed.
    exc=sys.exc_info()[1]
    errors.append(dict(router_uuid=member['router_uuid'],message=str(exc) if isinstance(exc,PolicyError) else 'Unable to inspect this AP safely; verify SSH trust, connectivity and capabilities.'))
  # Same-name roaming domains must not silently join incompatible security keys.
  fingerprints={}
  for target in targets:
   for row in target['effective']['wireless'].values():
    if row.get('.type')=='wifi-iface' and row.get('mode')=='ap' and str(row.get('disabled','0'))!='1' and str(row.get('ieee80211r','0'))=='1':
     key=(row.get('ssid'),row.get('mobility_domain',''))
     fingerprints.setdefault(key,set()).add(hash_json({k:row.get(k) for k in ['encryption','key','ft_psk_generate_local']}))
  roaming_changes=any(p['scope']=='roaming' for p in profiles)
  if roaming_changes and any(len(v)>1 for v in fingerprints.values()):errors.append(dict(router_uuid='group',message='The same roaming SSID/domain has incompatible authentication settings across APs. Resolve keys/security before applying roaming.'))
  if errors:return dict(status='error',message='Resolve the per-AP validation errors before applying.',errors=errors,targets=[redact_plan(t) for t in targets])
  payload=dict(group_id=group['id'],group_name=group['name'],revision=group['revision'],profile_revisions={p['id']:p['revision'] for p in profiles},targets=targets)
  pid=self.store.put_plan(payload)
  return dict(status='ok',plan_id=pid,expires_at=self.clock()+600,targets=[redact_plan(t) for t in targets],changes=sum(len(t['operations']) for t in targets))

 def check_revisions(self,plan):
  if self.store.get(plan['group_id'],'group')['revision']!=plan['revision']:raise PolicyError('Group changed; compare again.')
  for pid,rev in plan['profile_revisions'].items():
   if self.store.get(pid,'profile')['revision']!=rev:raise PolicyError('A profile changed; compare again.')

 def start(self,plan_id,request_id):
  ident(plan_id);ident(request_id)
  with closing(self.store.connect()) as db:
   existing=db.execute('SELECT id FROM jobs WHERE request_id=? OR plan_id=?',(request_id,plan_id)).fetchone()
  if existing:return dict(status='ok',job=self.public_job(self.store.job(existing['id'])),existing=True)
  plan=self.store.plan(plan_id)
  if self.clock()-plan['created']>600:raise PolicyError('Plan expired; compare live APs again.')
  self.check_revisions(plan);jid=str(uuid.uuid4())
  job=dict(group_name=plan['group_name'],aps=[dict(router_uuid=t['router_uuid'],phase='queued') for t in plan['targets']],message='Queued for sequential canary-first apply.',pid=None)
  with closing(self.store.connect()) as db,db:
   db.execute('BEGIN IMMEDIATE')
   if self.store.active(db):raise PolicyError('Another group apply is already queued or running.')
   existing=db.execute('SELECT id FROM jobs WHERE request_id=? OR plan_id=?',(request_id,plan_id)).fetchone()
   if existing:return dict(status='ok',job=self.public_job(self.store.job(existing['id'])),existing=True)
   now=self.clock();db.execute('INSERT INTO jobs VALUES(?,?,?,?,?,?,?)',(jid,request_id,plan_id,now,now,'queued',canonical(job)))
   db.execute('UPDATE plans SET job_id=? WHERE id=?',(jid,plan_id))
   # Retain ten full job plans/config snapshots, plus non-sensitive job summaries.
   old=[r[0] for r in db.execute("SELECT id FROM jobs WHERE status NOT IN ('queued','running') ORDER BY created DESC LIMIT -1 OFFSET 10")]
   for oid in old:db.execute('DELETE FROM plans WHERE job_id=?',(oid,))
   db.execute("DELETE FROM jobs WHERE id IN (SELECT id FROM jobs WHERE status NOT IN ('queued','running') ORDER BY created DESC LIMIT -1 OFFSET 30)")
  try:self.spawn(jid)
  except Exception:
   job['message']='Worker could not start; no AP changes were attempted.';self.store.update_job(jid,job,'failed');raise PolicyError(job['message'])
  return dict(status='ok',job=self.public_job(self.store.job(jid)))

 def launch(self,jid):
  # Durable AP task, not an in-memory broker thread. No user args except validated ID.
  subprocess.run(['/usr/sbin/daemon','-f','/usr/local/bin/python3',str(Path(__file__).resolve()),'worker',ident(jid)],check=True,timeout=10)

 def public_job(self,job):
  return {k:copy.deepcopy(job.get(k)) for k in ['id','plan_id','group_name','status','created','updated','message']} | {'aps':[{k:a.get(k) for k in ['router_uuid','phase','changes','message','started','finished']} for a in job.get('aps',[])]}

 def worker(self,jid):
  # Global lease is process-owned, automatically released after crash.
  path=self.store.root/'apply.lock'
  if path.is_symlink():raise PolicyError('Apply lock symlink refused.')
  job=self.store.job(jid)
  if job['status']!='queued':return
  # Keep reconciliation from treating a live worker waiting on diagnostics
  # or deployment as interrupted. The job remains queued until exclusive access.
  job.update(pid=os.getpid(),message='Waiting for exclusive apply access.')
  with closing(self.store.connect()) as db,db:
   if db.execute("UPDATE jobs SET payload=?,updated=? WHERE id=? AND status='queued'",
                 (canonical(job),self.clock(),jid)).rowcount!=1:return
  with path.open('a') as lock:
   fcntl.flock(lock,fcntl.LOCK_EX)
   job=self.store.job(jid)
   if job['status']!='queued':return
   job.update(status='running',pid=os.getpid(),message='Applying one AP at a time; later APs wait for canary health.')
   self.store.update_job(jid,job);plan=self.store.plan(job['plan_id'])
   failed=False
   for index,target in enumerate(plan['targets']):
    ap=job['aps'][index];ap.update(started=self.clock(),changes=len(target['operations']))
    session=None;invoked=False;lease=None;leased=False
    try:
     self.check_revisions(plan)
     lease=ap_lease(target['router_uuid'],root=self.store.root/'ap-locks' if self.store.root!=DATA else None);lease.__enter__();leased=True
     before=self.remote.snapshot(target['router_uuid'],caps=False)
     if before['fingerprint']!=target['before']['fingerprint']:raise PolicyError('AP configuration changed since the preview; nothing was reapplied.')
     if not target['operations']:
      self.remote.health(target['router_uuid'],target)
      ap.update(phase='verified',message='Already matches and health verified. No commits or service reloads.');self.store.update_job(jid,job);continue
     ap['phase']='staging';self.store.update_job(jid,job)
     session=self.remote.prepare(target['router_uuid'],target['operations']);ap.update(session=session,phase='staged');self.store.update_job(jid,job)
     ap.update(phase='applying',deadline=self.clock()+WINDOW,invoked=True);self.store.update_job(jid,job);invoked=True
     try:self.remote.native(target['router_uuid'],'apply',session,rollback=True,timeout=WINDOW)
     except (OSError,RuntimeError,ValueError):pass  # Lost SSH after apply is ambiguous: never submit apply twice.
     ap['phase']='validating';self.store.update_job(jid,job)
     deadline=ap['deadline']-25;healthy=False
     while self.clock()<deadline:
      try:self.remote.health(target['router_uuid'],target);healthy=True;break
      except (OSError,RuntimeError,ValueError,KeyError):self.sleep(3)
     if not healthy:raise PolicyError('Connectivity, BSS or effective-config validation did not pass before the rollback deadline.')
     ap['phase']='confirming';self.store.update_job(jid,job)
     self.remote.native(target['router_uuid'],'confirm',session)
     ap.update(phase='verified',message='Native apply confirmed after effective config, management reachability and all expected BSS checks.')
     self.store.update_job(jid,job)
     # Confirmation already committed the plan. Session cleanup must not
     # misreport a successful apply as rolled back or invoke rollback again.
     confirmed_session=session;session=None
     try:self.remote.discard(target['router_uuid'],confirmed_session)
     except Exception:
      ap['message']+=' Session cleanup failed; native session expires automatically.'
      self.store.update_job(jid,job)
    except Exception as exc:
     failed=True
     ap['message']=str(exc) if isinstance(exc,PolicyError) else 'Operation failed; inspect verified AP state and retained private backups.'
     if session and invoked:
      try:self.remote.native(target['router_uuid'],'rollback',session)
      except Exception:pass  # AP-local timer remains authoritative if SSH is lost.
      recovered=False
      until=max(self.clock()+8,ap.get('deadline',self.clock())+15)
      while self.clock()<until:
       try:
        observed=self.remote.snapshot(target['router_uuid'],caps=False)
        if observed['fingerprint']==target['before']['fingerprint']:recovered=True;break
       except Exception:pass
       self.sleep(3)
      ap['phase']='rolled_back' if recovered else 'needs_attention'
      if recovered:ap['message']+=' Original configuration hash verified after rollback.'
      else:ap['message']+=' Rollback is not verified; do not blindly retry.'
     else:ap['phase']='failed'
     if session:
      try:self.remote.discard(target['router_uuid'],session)
      except Exception:pass
     for later in job['aps'][index+1:]:later.update(phase='skipped',message='Stopped after the first failed canary/health gate.')
     self.store.update_job(jid,job);break
    finally:
     if leased:lease.__exit__(None,None,None)
     ap['finished']=self.clock();self.store.update_job(jid,job)
   status='partial' if failed and any(a['phase']=='verified' for a in job['aps']) else 'failed' if failed else 'verified'
   job.update(status=status,message='All APs verified.' if status=='verified' else 'Stopped at a failed health gate. Check each AP result; no optimistic fleet-wide success.')
   self.store.update_job(jid,job,status)

 def reconcile_job(self,jid):
  job=self.store.job(ident(jid))
  if job['status'] not in ACTIVE:return dict(status='ok',job=self.public_job(job))
  pid=job.get('pid')
  if pid:
   try:os.kill(pid,0);return dict(status='ok',job=self.public_job(job))
   except ProcessLookupError:pass
  elif self.clock()-job['created']<30:return dict(status='ok',job=self.public_job(job))
  # Interrupted applies are never blindly replayed or auto-confirmed.
  plan=self.store.plan(job['plan_id'])
  for ap,target in zip(job['aps'],plan['targets']):
   if ap['phase'] in ('verified','skipped','rolled_back','failed'):continue
   if ap.get('invoked') and self.clock()<ap.get('deadline',0)+15:
    ap.update(message='Worker interrupted. Waiting for native AP rollback deadline; do not retry.');continue
   try:
    current=self.remote.snapshot(ap['router_uuid'],caps=False)
    same=current['fingerprint']==target['before']['fingerprint']
    ap.update(phase='rolled_back' if same and ap.get('invoked') else 'failed' if same else 'needs_attention',message='Interrupted worker; original configuration verified.' if same else 'Interrupted worker; configuration differs. Manual inspection required; no replay attempted.')
   except Exception:ap.update(phase='needs_attention',message='Interrupted worker; AP rollback not verified.')
  if all(a['phase'] in ('verified','skipped','rolled_back','failed','needs_attention') for a in job['aps']):job.update(status='failed',message='Interrupted job reconciled; inspect per-AP results before creating a new plan.')
  self.store.update_job(jid,job,job['status']);return dict(status='ok',job=self.public_job(job))

 def diagnostics(self,group_id,hours=24,collect=False):
  from ap_diagnostic_store import History,SCRIPT,parse_observation
  group=self.store.get(ident(group_id),'group')
  inventory={r['router_uuid'] for r in self.remote.inventory()}
  identities={m['router_uuid'] for m in group['members']}
  if not identities or not identities<=inventory:raise PolicyError('Select a group with connected inventory members.')
  if type(hours) is not int or not 1<=hours<=168:raise PolicyError('Choose 1 to 168 hours.')
  history=History(self.store.root/'diagnostics',clock=self.clock);results=[]
  if collect:
   with history.locked():
    batch=[];deadline=time.monotonic()+60
    for mid in sorted(identities):
     if time.monotonic()>=deadline:
      results.append(dict(router_uuid=mid,status='skipped',message='Collection deadline reached.'));continue
     try:
      with ap_lease(mid,root=self.store.root/'ap-locks' if self.store.root!=DATA else None):
       row=parse_observation(self.remote.ssh(mid,SCRIPT),mid,self.clock())
      batch.append(row);results.append(dict(router_uuid=mid,status='ok'))
     except Exception:
      results.append(dict(router_uuid=mid,status='unavailable',message='No observation; AP busy, unreachable or response invalid.'))
    history.append(batch)
  report=history.report(identities,hours)
  return dict(status='ok',results=results,report=report,aliases=[dict(router_uuid=mid,alias=alias) for mid,alias in history.aliases.items()])

 def package_inspect(self,router_uuid):
  from ap_packages import SCRIPT,parse_inventory
  ident(router_uuid)
  if router_uuid not in {r['router_uuid'] for r in self.remote.inventory()}:raise PolicyError('AP is not in inventory.')
  # Reuse the shared mutation lease so inventory never races our own applies.
  with ap_lease(router_uuid,root=self.store.root/'ap-locks' if self.store.root!=DATA else None):
   result=parse_inventory(self.remote.ssh(router_uuid,SCRIPT))
  return dict(status='ok',inventory=result)

 def package_save(self,profile,revision=0):
  from ap_packages import validate_profile
  value=validate_profile(profile)
  if value.get('group_id'):self.store.get(value['group_id'],'group')
  return dict(status='ok',profile=self.store.save('package_profile',value,revision))

 def package_compare(self,profile_id):
  from ap_packages import compare
  profile=self.store.get(ident(profile_id),'package_profile')
  if not profile.get('group_id'):raise PolicyError('Attach this package profile to an AP group before comparing.')
  group=self.store.get(profile['group_id'],'group');results=[]
  for member in group['members']:
   try:
    inventory=self.package_inspect(member['router_uuid'])['inventory']
    results.append(dict(router_uuid=member['router_uuid'],status='ok',comparison=compare(profile,inventory),release=inventory['release'],kernel=inventory['kernel']))
   except Exception:
    results.append(dict(router_uuid=member['router_uuid'],status='error',message='Inventory unavailable or AP busy; no changes attempted.'))
  return dict(status='ok',results=results,execution_supported=False)

 def ssh_trust(self,action,data):
  from ssh_trust import TrustStore,TrustError,address
  allowed={'router_uuid'} if action!='trust_commit' else {'router_uuid','expected_address','revision','verified_fingerprint','operation','confirmed','actor'}
  if set(data)!=allowed:raise PolicyError('Invalid SSH trust request fields.')
  mid=ident(data['router_uuid'])
  router=next((r for r in self.remote.inventory() if r['router_uuid']==mid),None)
  if not router:raise PolicyError('AP is not in inventory.')
  try:
   host=address(router['address'])
   trust=TrustStore() if self.store.root==DATA else TrustStore(self.store.root/'ssh-trust')
   if action!='trust_commit':return dict(status='ok',trust=trust.inspect(host,scan=action=='trust_scan'))
   if data['confirmed'] is not True or address(data['expected_address'])!=host:raise TrustError('Confirm independent verification for the unchanged inventory address.')
   # Share the same AP lease as configuration/logging/diagnostic operations.
   with ap_lease(mid,root=self.store.root/'ap-locks' if self.store.root!=DATA else None):
    if any(j['status'] not in ('verified','failed','rolled_back','cancelled','completed') and any(a['router_uuid']==mid for a in j.get('aps',[])) for j in self.store.jobs()):
     raise TrustError('Resolve the outstanding configuration job before changing SSH trust.')
    journal=self.store.root/'fleet-jobs'/'journal.sqlite'
    if journal.exists():
     with closing(sqlite3.connect('file:'+str(journal)+'?mode=ro',uri=True)) as db:
      if db.execute("SELECT 1 FROM targets WHERE ap=? AND state IN ('queued','running','interrupted') LIMIT 1",(mid,)).fetchone():
       raise TrustError('Resolve queued, running or interrupted fleet work before changing SSH trust.')
    result=trust.commit(host,data['revision'],data['verified_fingerprint'],data['operation'],data['actor'],mid)
   return dict(status='ok',trust=result)
  except TrustError as error:raise PolicyError(str(error)) from None
  except Exception:raise PolicyError('SSH trust operation unavailable; inspect current trust before retrying. No automatic trust fallback.') from None

 def dispatch(self,action,data):
  if not isinstance(data,dict):raise PolicyError('JSON object required.')
  if action in ('trust_status','trust_scan','trust_commit'):return self.ssh_trust(action,data)
  if action=='inventory_guard':
   target=ident(data['router_uuid'])
   if any(j['status'] in ACTIVE and any(a['router_uuid']==target for a in j.get('aps',[])) for j in self.store.jobs()):raise PolicyError('Wait for the configuration job before editing AP identity.')
   if data.get('operation')=='delete' and any(any(m['router_uuid']==target for m in g['members']) for g in self.store.objects('group')):raise PolicyError('Remove this AP from its configuration group before deleting inventory.')
   return dict(status='ok')
  if action in ('fleet_list','fleet_start','fleet_resume','fleet_cancel','fleet_close_interrupted','fleet_archive'):
   from ap_fleet_jobs import FleetJobs
   fleet=FleetJobs(self)
   if action=='fleet_list':
    if set(data)-{'archived','terminal','limit','cursor','export'}:raise PolicyError('Unknown fleet listing field.')
    return fleet.listing(**data)
   if action=='fleet_archive':
    fleet.store.archive(data['job_id'],now=self.clock())
    return fleet.listing()
   if action=='fleet_start':return fleet.start(data['group_id'],data['request_id'])
   if action=='fleet_resume':return fleet.resume(data['job_id'])
   if action=='fleet_close_interrupted':return fleet.close_interrupted(data['job_id'])
   fleet.store.cancel_queued(data['job_id']);return fleet.listing()
  if action=='diagnostic_collect':return self.diagnostics(data['group_id'],data.get('hours',24),True)
  if action=='diagnostic_report':return self.diagnostics(data['group_id'],data.get('hours',24))
  if action=='package_inspect':return self.package_inspect(data['router_uuid'])
  if action=='package_save':return self.package_save(data['profile'],data.get('revision',0))
  if action=='package_compare':return self.package_compare(data['profile_id'])
  if action=='catalog':return self.catalog()
  if action=='inspect':return self.inspect(data['router_uuid'],data['scope'])
  if action=='save_profile':return self.save_profile(data['profile'],data.get('revision',0))
  if action=='import_profile':return self.import_profile(data['router_uuid'],data['scope'],data['name'],data['selection'],data.get('include_secrets',False))
  if action=='save_group':return self.save_group(data['group'],data.get('revision',0))
  if action=='delete':self.store.delete(ident(data['id']),data['revision']);return dict(status='ok')
  if action=='preview':return self.preview(data['group_id'])
  if action=='start':return self.start(data['plan_id'],data['request_id'])
  if action=='job':return self.reconcile_job(data['job_id'])
  if action=='compare':return dict(status='ok',rows=compare_profiles(self.store.get(data['left'],'profile'),self.store.get(data['right'],'profile')))
  if action=='merge':
   profile=merge_profiles(self.store.get(data['left'],'profile'),self.store.get(data['right'],'profile'),data['name'],data.get('choices',{}))
   return dict(status='ok',profile=redact_profile(self.store.save('profile',profile)))
  if action=='export':return dict(status='ok',library=dict(schema=1,profiles=[redact_profile(p) for p in self.store.objects('profile')],groups=self.store.objects('group'),package_profiles=self.store.objects('package_profile')),warning='Secret values are omitted. Root-only backups contain the complete library; standard OPNsense config.xml export does not include this database.')
  raise PolicyError('Unsupported configuration action.')


def main():
 if os.geteuid()!=0:raise PermissionError('root required')
 if len(sys.argv)==3 and sys.argv[1]=='fleet-worker':
  from ap_fleet_jobs import FleetJobs
  FleetJobs(Manager()).worker(ident(sys.argv[2]))
 elif len(sys.argv)==3 and sys.argv[1]=='worker':Manager().worker(ident(sys.argv[2]))
 else:raise PolicyError('Unsupported CLI.')

if __name__=='__main__':main()
