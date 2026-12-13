"""Managed AP logging: native syslog-ng transport, capped SQLite, reversible UCI.

Fixed configd CLI only. No arbitrary commands/paths from HTTP. UDP source IP is
not cryptographic identity; use trusted management LAN. No raw log spool.
"""
import argparse
import base64
from contextlib import closing
import datetime
import fcntl
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import select
import shlex
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid
import xml.etree.ElementTree as ET
from runtime_config import SNAPSHOT, read_root

from ap_logs import APLogStore, CATEGORIES, normalize_ip
from ap_log_adapter import import_batch, MAX_RECORD_BYTES
from ap_syslog_config import inventory_sources, ipv4

DATA = Path('/var/db/openwrt-admin/ap-logging')
SNIPPET = Path('/usr/local/etc/syslog-ng.conf.d/openwrtadmin-ap.conf')
SYSLOG_CONFIG = Path('/usr/local/etc/syslog-ng.conf')
CONFIG = SNAPSHOT
SCRIPT = '/usr/local/opnsense/scripts/OPNsense/OpenWrtAdmin/ap_logging.py'
PYTHON = '/usr/local/bin/python3'
FIELDS = ('log_ip', 'log_port', 'log_proto', 'log_remote')


def write_json(path, value):
    atomic(path, json.dumps(value).encode(), 0o600)


def atomic(path, data, mode=0o600):
    if path.is_symlink():
        raise ValueError('symlink refused')
    fd, name = tempfile.mkstemp(dir=path.parent, prefix='.ap-logging-')
    try:
        with os.fdopen(fd, 'wb') as out:
            out.write(data); out.flush(); os.fsync(out.fileno()); os.fchmod(out.fileno(), mode)
        os.replace(name, path)
    finally:
        if os.path.exists(name): os.unlink(name)


def provision():
    # Reject all symlink components, not only leaf paths.
    for path in [DATA, SNIPPET.parent]:
        for part in [path, *path.parents]:
            if part.is_symlink(): raise ValueError('symlink refused')
    DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
    if DATA.stat().st_uid != os.geteuid(): raise ValueError('wrong storage owner')
    DATA.chmod(0o700)


def policy(port=5514, days=7, mib=32):
    for value, lo, hi in [(port,1024,65535),(days,1,31),(mib,8,128)]:
        if type(value) is not int or not lo <= value <= hi: raise ValueError('invalid collector policy')
    return dict(port=port, days=days, mib=mib)


def trim_backups(prefix, limit):
    for path in sorted(DATA.glob(prefix+'*.json'),reverse=True)[limit:]:
        if path.is_symlink(): raise ValueError('symlink refused')
        path.unlink()


def state():
    p = DATA/'state.json'
    if p.is_symlink(): raise ValueError('symlink refused')
    return json.loads(p.read_text()) if p.exists() else {'enabled':False,'port':5514,'days':7,'mib':32,'forwarded':{}}


def current_plan(settings):
    root = read_root(CONFIG)
    address = ipv4(root.findtext('./interfaces/lan/ipaddr', ''))
    mapping = inventory_sources(root)
    if address in {ip for peers in mapping.values() for ip in peers}: raise ValueError('receiver collision')
    labels = {r.get('uuid'):(r.findtext('hostname') or r.findtext('address') or r.get('uuid'))
              for r in root.findall('./OPNsense/OpenWrtAdmin/routers/router')}
    return address, mapping, labels


def render(address, port, mapping, secure=False, allow_udp=True):
    address = ipv4(address); policy(port)
    peers = sorted({ipv4(ip) for ips in mapping.values() for ip in ips})
    if not peers: raise ValueError('no APs configured')
    filters = ' or '.join('netmask("'+ip+'/32")' for ip in peers)
    if secure:
        from ap_log_tunnel import source_port
        ports=[source_port(ident) for ident in mapping]
        if len(set(ports))!=len(ports):raise ValueError('Encrypted source-port collision; use a different AP inventory UUID.')
        rows=['# Managed native AP syslog; secure TCP sockets are loopback only.',
              'destination d_owa_ap { program("'+PYTHON+' '+SCRIPT+' stream"',
              ' template("$(format-json receipt=${R_ISODATE} peer=${.owa_peer} hostname=${HOST} severity=${LEVEL_NUM} program=${PROGRAM} message=${MESSAGE} transport=${.owa_transport})\\n") log-fifo-size(256)); };']
        if allow_udp:
            rows.extend(['source s_owa_ap { network(ip("'+address+'") port('+str(port)+') transport("udp") ip-protocol(4) keep-hostname(yes) log-msg-size(8192)); };',
                         'filter f_owa_ap { '+filters+'; };',
                         'rewrite r_owa_udp { set("${SOURCEIP}", value(".owa_peer")); set("udp", value(".owa_transport")); };',
                         'log { source(s_owa_ap); filter(f_owa_ap); rewrite(r_owa_udp); destination(d_owa_ap); };'])
        for ident,ips in sorted(mapping.items()):
            name=uuid.UUID(ident).hex
            # One static inventory IP per pinned tunnel; AP-originated hostname
            # and message content cannot select another router identity.
            peer=ipv4(ips[0]);local=source_port(ident)
            rows.extend(['source s_owa_'+name+' { network(ip("127.0.0.1") port('+str(local)+') transport("tcp") ip-protocol(4) keep-hostname(yes) log-msg-size(8192)); };',
                         'rewrite r_owa_'+name+' { set("'+peer+'", value(".owa_peer")); set("ssh", value(".owa_transport")); };',
                         'log { source(s_owa_'+name+'); rewrite(r_owa_'+name+'); destination(d_owa_ap); };'])
        return '\n'.join(rows)+'\n'
    return '\n'.join([
        '# Managed by OpenWrt Admin; other syslog configuration is untouched.',
        'source s_owa_ap { network(ip("'+address+'") port('+str(port)+') transport("udp") ip-protocol(4) keep-hostname(yes) log-msg-size(8192)); };',
        'filter f_owa_ap { '+filters+'; };',
        'destination d_owa_ap { program("'+PYTHON+' '+SCRIPT+' stream"',
        ' template("$(format-json receipt=${R_ISODATE} peer=${SOURCEIP} hostname=${HOST} severity=${LEVEL_NUM} program=${PROGRAM} message=${MESSAGE})\\n")',
        ' log-fifo-size(256)); };',
        'log { source(s_owa_ap); filter(f_owa_ap); destination(d_owa_ap); };', ''])


class CappedStore(APLogStore):
    def __init__(self, settings, sources):
        self.pages = settings['mib'] * 1024 * 1024 // 4096
        path = DATA/'logs.sqlite'
        if path.is_symlink(): raise ValueError('symlink refused')
        super().__init__(str(path), sources, max_rows=5000,
                         retention_seconds=settings['days']*86400)
        path.chmod(0o600)

    def connect(self):
        db = super().connect()
        try:
            db.execute('PRAGMA journal_mode=DELETE')
            db.execute('PRAGMA page_size=4096')
            result = db.execute('PRAGMA max_page_count='+str(self.pages)).fetchone()[0]
            if result > self.pages: raise ValueError('existing DB exceeds requested cap')
            return db
        except BaseException:
            db.close();raise

    def ingest(self, peer_ip, payload, received_at=None, **metadata):
        try:
            return super().ingest(peer_ip,payload,received_at,**metadata)
        except sqlite3.OperationalError as exc:
            if getattr(exc,'sqlite_errorcode',None) != sqlite3.SQLITE_FULL: raise
            with closing(self.connect()) as db, db:
                db.execute('DELETE FROM ap_logs WHERE id IN (SELECT id FROM ap_logs ORDER BY id LIMIT 500)')
            return super().ingest(peer_ip,payload,received_at,**metadata)


def open_store(settings):
    sources = {peer:ident for ident,ips in settings.get('mapping',{}).items() for peer in ips}
    return CappedStore(settings, sources)


def stream():
    provision()
    settings = state()
    if not settings.get('enabled'): return
    store = open_store(settings)
    counters = dict(accepted=0,rejected=0,expired=0,rate_dropped=0,storage_errors=0)
    last_write = 0; tick = int(time.monotonic()); count = 0; dropping = False
    buffer = b''
    while True:
        ready,_,_ = select.select([sys.stdin.buffer],[],[],1)
        if ready:
            chunk = os.read(sys.stdin.fileno(),8192)
            if not chunk:
                write_json(DATA/'worker.json',dict(counters,heartbeat=time.time(),pid=os.getpid(),running=False))
                break
            buffer += chunk
            while b'\n' in buffer:
                line,buffer = buffer.split(b'\n',1)
                if dropping:
                    dropping=False; continue
                if len(line)>MAX_RECORD_BYTES:
                    counters['rejected']+=1; continue
                now=int(time.monotonic())
                if now != tick: tick=now;count=0
                count+=1
                if count>50: counters['rate_dropped']+=1;continue
                try:
                    row=json.loads(line)
                    peer=normalize_ip(row.get('peer',''))
                    ident=store.sources.get(peer)
                    if ident is None: counters['rejected']+=1;continue
                    result=import_batch(store,ident,[line],max_records=1)
                    for key,value in result.items(): counters[key]+=value
                except (ValueError,TypeError,AttributeError,UnicodeError,RecursionError):
                    counters['rejected']+=1
                except sqlite3.Error: counters['storage_errors']+=1
            if len(buffer)>MAX_RECORD_BYTES:
                buffer=b'';dropping=True;counters['rejected']+=1
        if time.monotonic()-last_write>=1:
            updated=state()
            if not updated.get('enabled'): return
            if updated!=settings:
                settings=updated;store=open_store(settings)
            write_json(DATA/'worker.json',dict(counters,heartbeat=time.time(),pid=os.getpid(),running=True))
            with closing(store.connect()) as db,db: store.prune(db,time.time())
            last_write=time.monotonic()


def reload_syslog():
    subprocess.run(['/usr/local/etc/rc.d/syslog-ng','reload'],check=True,capture_output=True,timeout=30)


def listener(address, port):
    # Bind failure alone could mean another service; inspect exact syslog process.
    result=subprocess.run(['/usr/bin/sockstat','-4','-l','-P','udp'],capture_output=True,text=True,check=True,timeout=10)
    return any('syslog-ng' in row and address+':'+str(port) in row.split()
               for row in result.stdout.splitlines())


def enable(port,days,mib,allow_udp=None):
    requested=policy(port,days,mib); old=state()
    allow_udp=old.get('allow_udp',True) if allow_udp is None else allow_udp
    if type(allow_udp) is not bool:raise ValueError('invalid legacy UDP policy')
    if not allow_udp and any(not b.get('secure') for b in old.get('forwarded',{}).values()):raise ValueError('Upgrade or restore all plaintext AP forwarding before disabling UDP')
    address,mapping,_=current_plan(requested)
    # Ensure it is actually a local management address, and port is free on new activation.
    if not old.get('enabled'):
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock: sock.bind((address,port))
    if old.get('forwarded') and (old.get('address'),old.get('port'))!=(address,port):
        raise ValueError('restore AP forwarding before changing receiver address/port')
    new=dict(old,**requested,enabled=True,address=address,mapping=mapping,secure_supported=True,allow_udp=allow_udp)
    open_store(new)  # Validate storage/cap before touching logging.
    data=render(address,port,mapping,secure=True,allow_udp=allow_udp).encode()
    # Syntax-check complete native config with this one snippet substituted.
    if SNIPPET.exists() and not old.get('enabled'):
        raise ValueError('unmanaged existing receiver snippet; refusing overwrite')
    previous=SNIPPET.read_bytes() if SNIPPET.exists() else None
    save=DATA/('activation-'+str(time.time_ns())+'.json')
    write_json(save,{'state':old,'snippet':previous.decode() if previous is not None else None})
    trim_backups('activation-',10)
    # Full config expanded into a private temporary validation file; never replace global config.
    with tempfile.TemporaryDirectory(prefix='owa-syslog-') as tmp:
        assembled=Path(tmp)/'syslog.conf'
        include='@include "/usr/local/etc/syslog-ng.conf.d/*.conf"'
        full=SYSLOG_CONFIG.read_text()
        if include not in full: raise ValueError('native extension hook absent')
        others='\n'.join(p.read_text() for p in sorted(SNIPPET.parent.glob('*.conf')) if p!=SNIPPET)
        assembled.write_text(full.replace(include,others+'\n'+data.decode()))
        assembled.chmod(0o600)
        subprocess.run(['/usr/local/sbin/syslog-ng','--syntax-only','-f',str(assembled)],
                       check=True,capture_output=True,timeout=20)
    try:
        write_json(DATA/'state.json',new)
        atomic(SNIPPET,data,0o600)
        reload_syslog()
        deadline=time.monotonic()+8
        while time.monotonic()<deadline:
            if status()['ready']: break
            time.sleep(.25)
        else: raise RuntimeError('listener/worker verification failed')
    except BaseException:
        write_json(DATA/'state.json',old)
        if previous is None: SNIPPET.unlink(missing_ok=True)
        else: atomic(SNIPPET,previous,0o600)
        reload_syslog()
        raise
    from ap_log_tunnel import start
    for ident,intent in new.get("forwarded",{}).items():
        if intent.get("secure"):start(ident)
    return status()


def disable():
    saved=state()
    if saved.get('forwarded'): raise ValueError('restore AP forwarding before disabling collector')
    if not saved.get('enabled'): return status()
    old=SNIPPET.read_bytes()
    write_json(DATA/('disable-'+str(time.time_ns())+'.json'),{'state':saved,'snippet':old.decode()})
    trim_backups('disable-',10)
    try:
        SNIPPET.unlink(); reload_syslog()
        write_json(DATA/'state.json',dict(saved,enabled=False))
    except BaseException:
        atomic(SNIPPET,old);write_json(DATA/'state.json',saved);reload_syslog();raise
    return status()


def status():
    saved=state();address,mapping,labels=current_plan(saved)
    ready=(saved.get('enabled') and saved.get('mapping')==mapping and saved.get('address')==address
           and SNIPPET.exists() and SNIPPET.read_text()==render(address,saved['port'],mapping,secure=saved.get('secure_supported',False),allow_udp=saved.get('allow_udp',True))
           and (not saved.get('allow_udp',True) or listener(address,saved['port'])))
    if saved.get('secure_supported'):
        from ap_log_tunnel import source_port
        result=subprocess.run(['/usr/bin/sockstat','-4','-l','-P','tcp'],capture_output=True,text=True,check=True,timeout=10)
        ready=ready and all(any('syslog-ng' in row and '127.0.0.1:'+str(source_port(ident)) in row.split() for row in result.stdout.splitlines()) for ident in mapping)
    worker=json.loads((DATA/'worker.json').read_text()) if (DATA/'worker.json').exists() else {}
    ready=ready and worker.get('running',False) and worker.get('heartbeat',0)>time.time()-5
    rows=[];store=open_store(saved) if saved.get('mapping') else None
    for ident,peers in mapping.items():
        latest=store.query(router_uuid=ident,limit=1) if store else []
        rows.append({'router_uuid':ident,'label':labels[ident],'peers':peers,
                     'forwarded':ident in saved.get('forwarded',{}),
                     'phase':saved.get('forwarded',{}).get(ident,{}).get('phase'),
                     'secure':saved.get('forwarded',{}).get(ident,{}).get('secure',False),
                     'tunnel_running':__import__('ap_log_tunnel').alive(ident) if saved.get('forwarded',{}).get(ident,{}).get('secure') else False,
                     'verified_at':saved.get('forwarded',{}).get(ident,{}).get('verified_at'),
                     'last_received':latest[0]['received_at'] if latest else None})
    return {'status':'ok','enabled':saved.get('enabled',False),'ready':bool(ready),
            'receiver':{'address':address,'port':saved['port'],'transport':'UDP + pinned SSH' if saved.get('allow_udp',True) else 'pinned SSH only'},
            'allow_udp':saved.get('allow_udp',True),'secure_supported':saved.get('secure_supported',False),
            'policy':{k:saved[k] for k in ('days','mib')},'routers':rows,
            'worker':worker,'storage_bytes':(DATA/'logs.sqlite').stat().st_size if (DATA/'logs.sqlite').exists() else 0,
            'inventory_changed':bool(saved.get('enabled') and saved.get('mapping')!=mapping)}


def ap_router(ident):
    ident=str(uuid.UUID(ident))
    root=read_root(CONFIG)
    router=next((r for r in root.findall('./OPNsense/OpenWrtAdmin/routers/router') if r.get('uuid')==ident),None)
    if router is None: raise ValueError('AP not found')
    return root,router


def ssh_binary():
    # Recent OPNsense/FreeBSD builds package OpenSSH in /usr/local, not base.
    for path in ('/usr/local/bin/ssh','/usr/bin/ssh'):
        if os.access(path,os.X_OK): return path
    raise ValueError('OpenSSH client is unavailable')


def ssh(ident,script,response_limit=8192):
    if type(response_limit) is not int or not 8192 <= response_limit <= 1048576: raise ValueError('invalid SSH response bound')
    root,router=ap_router(ident)
    address=ipv4(router.findtext('address',''))
    username=router.findtext('ssh_username') or 'root'
    if not re.fullmatch(r'[a-zA-Z0-9_][a-zA-Z0-9_-]{0,31}',username): raise ValueError('invalid SSH user')
    ref=router.findtext('ssh_key_ref','')
    known=Path('/var/db/openwrt-admin/known_hosts')
    if not known.exists(): raise ValueError('Enroll and independently verify the AP SSH host key first')
    with tempfile.TemporaryDirectory(prefix='owa-log-ssh-') as tmp:
        if ref=='managed:openwrt-admin':
            key=Path(tmp)/'key'
            key.write_text(root.findtext('./OPNsense/OpenWrtAdmin/settings/managed_private_key','').strip()+'\n')
            key.chmod(0o600)
        elif ref.startswith('system:'):
            key=Path(ref[7:].removesuffix('.pub'))
            if not key.is_absolute() or not key.is_file(): raise ValueError('missing SSH identity')
        else: raise ValueError('unsupported SSH identity')
        cmd=[ssh_binary(),'-F','/dev/null','-i',str(key),'-o','IdentityAgent=none','-o','IdentitiesOnly=yes',
             '-o','BatchMode=yes','-o','GlobalKnownHostsFile=/dev/null','-o','UpdateHostKeys=no','-o','VerifyHostKeyDNS=no','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(known),
             '-o','ConnectTimeout=5',username+'@'+address,'sh -s']
        result=subprocess.run(cmd,input=script,text=True,capture_output=True,timeout=20)
        if result.returncode: raise RuntimeError('AP SSH command failed; inspect reachability and key trust')
        if len(result.stdout.encode())>response_limit: raise ValueError('unexpected AP response')
        return result.stdout


def read_fields(ident):
    code='''set -eu
[ -z "$(uci changes system)" ] || exit 22
for name in log_ip log_port log_proto log_remote; do
 if value=$(uci -q get "system.@system[0].$name"); then
  printf '%s\\t1\\t%s\\n' "$name" "$value"
 else printf '%s\\t0\\t\\n' "$name"; fi
done
'''
    fields={}
    for line in ssh(ident,code).splitlines():
        name,present,value=line.split('\t',2)
        if name not in FIELDS or present not in ('0','1') or len(value)>256: raise ValueError('invalid AP response')
        fields[name]=value if present=='1' else None
    if set(fields)!=set(FIELDS): raise ValueError('incomplete AP response')
    return fields


def write_fields(ident,fields):
    if set(fields)!=set(FIELDS): raise ValueError('invalid forwarding fields')
    commands=['set -eu','[ -z "$(uci changes system)" ] || exit 22']
    for name,value in fields.items():
        if value is None: commands.append('uci -q delete '+shlex.quote('system.@system[0].'+name)+' || true')
        else: commands.append('uci set '+shlex.quote('system.@system[0].'+name+'='+value))
    commands+=['uci commit system','/etc/init.d/log restart']
    ssh(ident,'\n'.join(commands)+'\n')
    if read_fields(ident)!=fields: raise RuntimeError('AP forwarding verification failed')


def test_delivery(ident):
    saved=state()
    if not status()['ready'] or ident not in saved.get('forwarded',{}): raise ValueError('collector/forwarding not ready')
    marker='owa-delivery-'+uuid.uuid4().hex
    deadline=time.monotonic()+12
    store=open_store(saved)
    # procd/logread startup is asynchronous; a UDP probe sent immediately after
    # service restart can be lost. Retry the SAME unique marker, never claim
    # success from SSH/UCI alone, and retain a strict bounded verification window.
    for attempt in range(1,5):
        if time.monotonic()>=deadline: break
        ssh(ident,'logger -t openwrt-admin-test '+shlex.quote(marker)+'\n')
        check_until=min(deadline,time.monotonic()+2)
        while time.monotonic()<check_until:
            if any(marker in r['message'] and (not saved.get('forwarded',{}).get(ident,{}).get('secure') or r.get('transport')=='ssh') for r in store.query(router_uuid=ident,limit=100)):
                saved=state()
                saved['forwarded'][ident]['verified_at']=time.time()
                write_json(DATA/'state.json',saved)
                return {'status':'ok','delivered':True,'router_uuid':ident,'marker':marker,'attempts':attempt}
            time.sleep(.25)
    raise RuntimeError('test marker not received; forwarding is not proof of delivery')


def _forward_locked(ident,replace=False):
    ident=str(uuid.UUID(ident)); saved=state()
    if not status()['ready']: raise ValueError('collector is not ready')
    if not saved.get('allow_udp',True):raise ValueError('Plaintext UDP collection is disabled; use encrypted forwarding')
    old=read_fields(ident)
    new=dict(log_ip=saved['address'],log_port=str(saved['port']),log_proto='udp',log_remote='1')
    if ident in saved.get('forwarded',{}):
        if old!=new: raise ValueError('AP forwarding drift; restore/review first')
        return test_delivery(ident)
    if old.get('log_ip') and old!=new and not replace:
        raise ValueError('AP already has a destination; explicitly confirm replacement')
    backup={'original':old,'managed':new,'phase':'prepared','time':time.time()}
    write_json(DATA/('forward-'+ident+'-'+str(time.time_ns())+'.json'),backup)
    trim_backups('forward-'+ident+'-',10)
    saved.setdefault('forwarded',{})[ident]=backup
    write_json(DATA/'state.json',saved)  # Durable before changing AP.
    try:
        write_fields(ident,new)
        backup['phase']='applied';write_json(DATA/'state.json',saved)
        return test_delivery(ident)
    except BaseException:
        try:
            current=read_fields(ident)
            if current not in (old,new): raise RuntimeError('AP settings changed externally; rollback refused')
            if current!=old: write_fields(ident,old)
            del saved['forwarded'][ident];write_json(DATA/'state.json',saved)
        except BaseException:
            backup['phase']='rollback_failed';write_json(DATA/'state.json',saved)
            raise RuntimeError('forwarding failed and rollback needs attention')
        raise


def secure_forward(ident,replace=False):
    from ap_operation import ap_lease
    from ap_log_tunnel import start,wait_port,REMOTE_PORT
    ident=str(uuid.UUID(ident))
    with ap_lease(ident):
        saved=state()
        if not saved.get('secure_supported') or not status()['ready']:raise ValueError('Enable/reconcile the native collector before encrypted forwarding')
        old=read_fields(ident);prior=saved.get('forwarded',{}).get(ident)
        if prior and old!=prior['managed']:raise ValueError('AP forwarding drift; restore/review first')
        if prior and prior.get('secure'):return test_delivery(ident)
        if not prior and old.get('log_ip') and not replace:raise ValueError('Confirm replacement of the existing AP destination')
        managed=dict(log_ip='127.0.0.1',log_port=str(REMOTE_PORT),log_proto='tcp',log_remote='1')
        backup=dict(original=prior['original'] if prior else old,managed=managed,phase='secure_preparing',secure=True,time=time.time())
        write_json(DATA/('forward-'+ident+'-'+str(time.time_ns())+'.json'),backup);trim_backups('forward-'+ident+'-',10)
        saved.setdefault('forwarded',{})[ident]=backup;write_json(DATA/'state.json',saved)
        try:
            start(ident);wait_port(ident)
            write_fields(ident,managed)
            backup['phase']='applied';write_json(DATA/'state.json',saved)
            return test_delivery(ident)
        except BaseException:
            try:
                current=read_fields(ident)
                if current not in (old,managed):raise RuntimeError('AP settings changed externally; rollback refused')
                if current!=old:write_fields(ident,old)
                if prior:saved['forwarded'][ident]=prior
                else:del saved['forwarded'][ident]
                write_json(DATA/'state.json',saved)
            except BaseException:
                backup['phase']='rollback_failed';write_json(DATA/'state.json',saved)
                raise RuntimeError('Encrypted forwarding failed and rollback needs attention')
            raise


def forward(ident,replace=False):
    from ap_operation import ap_lease
    with ap_lease(ident):return _forward_locked(ident,replace)

def restore(ident):
    from ap_operation import ap_lease
    with ap_lease(ident):return _restore_locked(ident)


def _restore_locked(ident):
    ident=str(uuid.UUID(ident));saved=state()
    backup=saved.get('forwarded',{}).get(ident)
    if not backup: raise ValueError('no saved forwarding backup')
    current=read_fields(ident)
    if current not in (backup['managed'],backup['original']): raise ValueError('AP forwarding changed externally')
    if current!=backup['original']: write_fields(ident,backup['original'])
    del saved['forwarded'][ident];write_json(DATA/'state.json',saved)
    return {'status':'ok','restored':True,'router_uuid':ident}


def logs(ident,category,before):
    saved=state()
    if not saved.get('mapping'): return {'status':'ok','logs':[],'next_cursor':None}
    if ident!='all': ident=str(uuid.UUID(ident))
    else: ident=None
    category=None if category=='all' else category
    if category is not None and category not in {*CATEGORIES,'other'}: raise ValueError('invalid category')
    rows=open_store(saved).query(router_uuid=ident,category=category,limit=100,before_id=before or None)
    return {'status':'ok','logs':rows,'next_cursor':rows[-1]['id'] if len(rows)==100 else None}


def search_logs(encoded):
    # Only hex travels through configd; never interpolate user search into a shell.
    if not re.fullmatch(r'[0-9a-f]{2,8192}',encoded) or len(encoded)%2:
        raise ValueError('invalid log query')
    filters=json.loads(bytes.fromhex(encoded))
    allowed={'current','row_count','router_uuid','category','severity','valid_from','valid_to','search_phrase','snapshot'}
    if not isinstance(filters,dict) or set(filters)-allowed: raise ValueError('invalid log filters')
    if filters.get('router_uuid') is not None:
        filters['router_uuid']=str(uuid.UUID(filters['router_uuid']))
    saved=state()
    # Validate all filters, including for an empty/disabled collector.
    store=open_store(saved)
    return dict(status='ok',query=filters,**store.search(**filters))


def main():
    p=argparse.ArgumentParser();p.add_argument('action',choices=['stream','tunnel','status','enable','disable','forward','secure-forward','restore','test','logs','search','reconcile','guard'])
    p.add_argument('args',nargs='*');args=p.parse_args()
    if os.geteuid()!=0: raise PermissionError('root required')
    provision()
    if args.action=='stream': stream();return
    if args.action=='tunnel' and len(args.args)==1:
        import signal
        def stop_tunnel(*_):raise SystemExit(0)
        signal.signal(signal.SIGTERM,stop_tunnel)
        signal.signal(signal.SIGINT,stop_tunnel)
        from ap_log_tunnel import run
        run(str(uuid.UUID(args.args[0])));return
    with (DATA/'control.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        a=args.args
        if args.action=='guard' and not a: result={'status':'ok','managed':list(state().get('forwarded',{}))}
        elif args.action=='status' and not a: result=status()
        elif args.action=='enable' and len(a) in (3,4):
            if len(a)==4 and a[3] not in ('0','1'):raise ValueError('invalid legacy UDP policy')
            result=enable(*(int(x) for x in a[:3]),allow_udp=a[3]=='1' if len(a)==4 else None)
        elif args.action=='disable' and not a: result=disable()
        elif args.action=='secure-forward' and len(a)==2 and a[1] in ('0','1'): result=secure_forward(a[0],a[1]=='1')
        elif args.action=='forward' and len(a)==2 and a[1] in ('0','1'): result=forward(a[0],a[1]=='1')
        elif args.action=='restore' and len(a)==1: result=restore(a[0])
        elif args.action=='test' and len(a)==1: result=test_delivery(a[0])
        elif args.action=='search' and len(a)==1: result=search_logs(a[0])
        elif args.action=='logs' and len(a)==3: result=logs(a[0],a[1],int(a[2]))
        elif args.action=='reconcile' and not a:
            s=state();result=enable(s['port'],s['days'],s['mib']) if s.get('enabled') else status()
        else: raise ValueError('invalid logging action arguments')
        print(json.dumps(result))

if __name__=='__main__':
    try: main()
    except Exception as exc:
        if len(sys.argv)>1 and sys.argv[1]=='stream':
            print('AP log worker stopped; inspect storage/readiness',file=sys.stderr);sys.exit(1)
        # Whitelist own safe errors; never echo subprocess stderr or XML/secrets.
        # configd script_output returns structured operation errors, not transport errors.
        message=str(exc) if isinstance(exc,(ValueError,RuntimeError)) and not isinstance(exc,(ET.ParseError,json.JSONDecodeError)) else 'Logging operation failed; no success verified. Check collector/AP readiness and retained backups.'
        print(json.dumps({'status':'error','message':message}));sys.exit(0)
