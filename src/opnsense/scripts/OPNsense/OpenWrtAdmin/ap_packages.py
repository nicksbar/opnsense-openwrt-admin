"""Bounded read-only package inventory and intent comparison. Never installs."""
import hashlib
import json
import re
import uuid
from ap_policy_model import PolicyError, ident, bounded

NAME=re.compile(r'[a-zA-Z0-9][a-zA-Z0-9+_.-]{0,127}\Z')
# Separate fragments allow exercising the real BusyBox/POSIX awk program in CI.
OPKG_INVENTORY=r'''awk '
BEGIN { RS=""; FS="\n" }
{
 p=""; v=""; installed=0
 for (i=1; i<=NF; i++) {
  if ($i ~ /^Package: /) p=substr($i,10)
  if ($i ~ /^Version: /) v=substr($i,10)
  if ($i ~ /^Status: /) { n=split($i,status," "); installed=(status[n]=="installed") }
 }
 if (installed && p!="" && v!="") print p "\t" v
}' /usr/lib/opkg/status'''
SCRIPT=r'''set -eu
ubus -S call system board
printf '\n__OWA_PACKAGES__\n'
if command -v apk >/dev/null 2>&1; then
 printf 'apk\n'
 awk '/^P:/{p=substr($0,3)} /^V:/{print p "\t" substr($0,3)}' /lib/apk/db/installed
elif command -v opkg >/dev/null 2>&1; then
 printf 'opkg\n'
 __OPKG_INVENTORY__
else
 printf 'unsupported\n'
fi
printf '__OWA_SPACE__\n'
df -Pk /overlay
'''.replace('__OPKG_INVENTORY__',OPKG_INVENTORY)

def parse_inventory(raw):
 if not isinstance(raw,str) or len(raw.encode())>1048576:raise PolicyError('Package inventory exceeds the safety bound.')
 try:
  board,rest=raw.split('\n__OWA_PACKAGES__\n',1);rows,space=rest.split('__OWA_SPACE__\n',1)
  board=json.loads(board);lines=rows.strip().splitlines();manager=lines.pop(0);packages={}
  if manager not in ('apk','opkg'):raise ValueError()
  for row in lines:
   name,version=row.split('\t');
   if not NAME.fullmatch(name) or len(version)>256 or name in packages:raise ValueError()
   packages[name]=version
  if len(packages)>4096:raise ValueError()
  free=int(space.strip().splitlines()[-1].split()[3])*1024
  if free<0 or not packages or not isinstance(board,dict):raise ValueError()
 except (ValueError,KeyError,IndexError,TypeError):raise PolicyError('Incomplete or unsupported AP package inventory.')
 release=board.get('release',{})
 if not isinstance(release,dict):raise PolicyError('Incomplete firmware identity.')
 result=dict(board=board.get('board_name',''),model=board.get('model',''),kernel=board.get('kernel',''),target=release.get('target',''),release=release.get('version',''),revision=release.get('revision',''),manager=manager,packages=packages,free_bytes=free)
 if not all(isinstance(result[k],str) and 0<len(result[k])<=256 for k in ('board','model','kernel','target','release','revision')):raise PolicyError('Incomplete firmware identity.')
 result['fingerprint']=hashlib.sha256(json.dumps(result,sort_keys=True).encode()).hexdigest()
 return result

def package_names(values):
 if not isinstance(values,list) or len(values)>256 or any(not isinstance(v,str) or not NAME.fullmatch(v) for v in values) or len(set(values))!=len(values):raise PolicyError('Choose up to 256 distinct package names; no commands or version expressions.')
 return sorted(values)

def validate_profile(value):
 if not isinstance(value,dict) or set(value)-{'id','name','required','forbidden','board','target','manager','group_id','source','revision'}:raise PolicyError('Invalid package profile fields.')
 p=dict(value);p['id']=ident(p.get('id') or str(uuid.uuid4()));bounded(p.get('name'),80)
 p['required']=package_names(p.get('required',[]));p['forbidden']=package_names(p.get('forbidden',[]))
 if set(p['required']) & set(p['forbidden']):raise PolicyError('A package cannot be both required and forbidden.')
 variants=[n for n in p['required'] if n=='wpad' or n.startswith('wpad-')]
 if len(variants)>1:raise PolicyError('Select exactly one wpad variant, not conflicting implementations.')
 for k in ('board','target'):
  bounded(p.get(k),128)
 if p.get('manager') not in ('apk','opkg'):raise PolicyError('Unsupported package manager.')
 if p.get('group_id'):ident(p['group_id'])
 p['group_id']=p.get('group_id') or None
 # Source is provenance only; no arbitrary inventory/config blobs retained.
 source=p.get('source')
 if source is not None:
  if not isinstance(source,dict) or set(source)!={'router_uuid','release','revision','fingerprint'}:raise PolicyError('Invalid package source provenance.')
  ident(source['router_uuid'])
  for k in ('release','revision','fingerprint'):bounded(source[k],128)
 return p

def compare(profile,observed):
 p=validate_profile(profile);installed=observed['packages'];blockers=[]
 for k in ('board','target','manager'):
  if observed[k]!=p[k]:blockers.append('Incompatible '+k+'; this profile cannot target this AP.')
 missing=sorted(set(p['required'])-set(installed));unwanted=sorted(set(p['forbidden']) & set(installed))
 core=[n for n in missing+unwanted if n=='kernel' or n.startswith('kmod-') or n in ('libc','musl','base-files','busybox','netifd','procd','apk','opkg')]
 if core:blockers.append('Core/kernel packages require a compatible firmware image, not a package transaction.')
 variants=[n for n in p['required'] if n=='wpad' or n.startswith('wpad-')]
 conflicts=sorted(n for n in installed if (n=='wpad' or n.startswith('wpad-')) and variants and n not in variants)
 if conflicts:blockers.append('Installed wpad variant conflicts with the required variant; replacement interrupts Wi-Fi.')
 if observed['free_bytes']<16*1024*1024:blockers.append('Less than 16 MiB free overlay; manual storage review required.')
 return dict(missing=missing,forbidden_installed=unwanted,wpad_conflicts=conflicts,blockers=blockers,matching=not(missing or unwanted or blockers),fingerprint=observed['fingerprint'],free_bytes=observed['free_bytes'],execution_supported=False,
  note='Intent comparison only. Repository availability, dependency solver, download sizes and running binary versions are not validated. No install, removal, upgrade or reboot is performed.')
