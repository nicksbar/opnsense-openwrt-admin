"""Pinned, supervised SSH reverse forwarding for native OpenWrt TCP logread.

No AP packages, internet endpoint, TLS bypass or Python log listener. The native
syslog-ng receiver binds one loopback-only TCP socket per inventory AP. Its
rewrite tags the trusted tunnel endpoint, never a hostname supplied in a log.
"""
import hashlib
from ssh_trust import read_private
import fcntl
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import uuid

import ap_logging as m

REMOTE_PORT=15514


def source_port(ident):return 60000+(uuid.UUID(ident).int%4000)


def alive(ident):
 try:
  state=m.json.loads((m.DATA/('tunnel-'+ident+'.json')).read_text())
  return bool(state.get('running') and state.get('heartbeat',0)>time.time()-5)
 except (OSError,ValueError):return False


def start(ident):
 ident=str(uuid.UUID(ident))
 if alive(ident):return
 subprocess.run(['/usr/sbin/daemon','-f',m.PYTHON,m.SCRIPT,'tunnel',ident],check=True,timeout=10)


def wait_port(ident):
 # Require loopback, not 0.0.0.0: protect the AP-side forwarding socket as well.
 script="awk '$2==\"0100007F:%04X\" && $4==\"0A\" {yes=1} END {exit !yes}' /proc/net/tcp\n"%REMOTE_PORT
 until=time.monotonic()+12
 while time.monotonic()<until:
  try:m.ssh(ident,script);return
  except (RuntimeError,ValueError,subprocess.TimeoutExpired):time.sleep(.5)
 raise RuntimeError('Encrypted forwarding socket did not become ready; AP settings were not accepted.')


def run(ident):
 ident=str(uuid.UUID(ident));m.provision();lock=m.DATA/('tunnel-'+ident+'.lock')
 if lock.is_symlink():raise ValueError('tunnel lock symlink refused')
 with lock.open('a') as handle:
  try:fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except BlockingIOError:return
  child=None
  try:
   while True:
    saved=m.state();intent=saved.get('forwarded',{}).get(ident,{})
    if not saved.get('enabled') or not intent.get('secure'):break
    root,router=m.ap_router(ident);address=m.ipv4(router.findtext('address',''));user=router.findtext('ssh_username') or 'root'
    if not re.fullmatch(r'[a-zA-Z0-9_][a-zA-Z0-9_-]{0,31}',user):raise ValueError('invalid SSH user')
    known=Path('/var/db/openwrt-admin/known_hosts')
    if not known.is_file():raise ValueError('SSH trust enrollment required')
    with tempfile.TemporaryDirectory(prefix='owa-log-tunnel-') as tmp:
     ref=router.findtext('ssh_key_ref','')
     if ref=='managed:openwrt-admin':
      key=Path(tmp)/'identity';key.write_text(root.findtext('./OPNsense/OpenWrtAdmin/settings/managed_private_key','').strip()+'\n');key.chmod(0o600)
     elif ref.startswith('system:'):
      key=Path(ref[7:].removesuffix('.pub'))
      if not key.is_absolute() or not key.is_file():raise ValueError('SSH identity unavailable')
     else:raise ValueError('unsupported SSH identity')
     trust_epoch=hashlib.sha256(read_private(known)).digest()
     command=[m.ssh_binary(),'-N','-T','-F','/dev/null','-i',str(key),'-o','IdentityAgent=none','-o','IdentitiesOnly=yes','-o','BatchMode=yes','-o','GlobalKnownHostsFile=/dev/null','-o','UpdateHostKeys=no','-o','VerifyHostKeyDNS=no','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(known),'-o','ExitOnForwardFailure=yes','-o','ConnectTimeout=5','-o','ServerAliveInterval=10','-o','ServerAliveCountMax=2','-o','LogLevel=ERROR','-R','127.0.0.1:'+str(REMOTE_PORT)+':127.0.0.1:'+str(source_port(ident)),user+'@'+address]
     child=subprocess.Popen(command,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
     while child.poll() is None:
      current=m.state()
      m.write_json(m.DATA/('tunnel-'+ident+'.json'),dict(pid=os.getpid(),ssh_pid=child.pid,running=True,heartbeat=time.time()))
      if hashlib.sha256(read_private(known)).digest()!=trust_epoch:break
      if not current.get('enabled') or not current.get('forwarded',{}).get(ident,{}).get('secure'):break
      time.sleep(1)
     if child.poll() is None:child.terminate()
     try:child.wait(timeout=5)
     except subprocess.TimeoutExpired:child.kill();child.wait(timeout=5)
     child=None
    time.sleep(2)
  finally:
   if child and child.poll() is None:
    child.terminate()
    try:child.wait(timeout=5)
    except subprocess.TimeoutExpired:child.kill()
   m.write_json(m.DATA/('tunnel-'+ident+'.json'),dict(pid=os.getpid(),running=False,heartbeat=time.time()))
