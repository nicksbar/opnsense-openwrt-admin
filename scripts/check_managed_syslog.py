#!/usr/bin/env python3
"""Isolated native OPNsense receiver + worker acceptance. No production reload."""
from contextlib import closing
import argparse
import json
from pathlib import Path
import socket
import shlex
import subprocess
import sys
import tempfile
import time

SOURCE=Path(__file__).resolve().parents[1]/'src/opnsense/scripts/OPNsense/OpenWrtAdmin'
# Installed/staged harness can set path through its single fixed argument.
parser=argparse.ArgumentParser()
parser.add_argument('source',nargs='?')
parser.add_argument('--secure',action='store_true',help='Validate isolated SSH-ingress TCP receiver; does not establish an SSH tunnel')
parser.add_argument('--tunnel-ap',help='Test a pinned SSH reverse tunnel to this inventory AP; no UCI changes')
args=parser.parse_args()
if args.tunnel_ap and not args.secure:parser.error('--tunnel-ap requires --secure')
if args.source: SOURCE=Path(args.source)
sys.path.insert(0,str(SOURCE))
import ap_logging as m

UP=args.tunnel_ap or '00000000-0000-0000-0000-000000000001'

def wait_for(test,seconds=12):
    until=time.monotonic()+seconds
    while time.monotonic()<until:
        if test(): return
        time.sleep(.1)
    raise AssertionError('isolated condition timed out')

with tempfile.TemporaryDirectory(prefix='owa-managed-syslog-') as tmp:
    root=Path(tmp);data=root/'data';data.mkdir(mode=0o700)
    m.DATA=data
    settings=dict(enabled=True,port=5514,days=7,mib=8,address='127.0.0.1',
                  mapping={UP:['192.0.2.4' if args.secure else '127.0.0.1']},forwarded={UP:dict(secure=True)} if args.tunnel_ap else {})
    m.write_json(data/'state.json',settings)
    worker=root/'worker.py'
    worker.write_text('import sys\nfrom pathlib import Path\nsys.path.insert(0,'+repr(str(SOURCE))+')\nimport ap_logging as m\nm.DATA=Path('+repr(str(data))+')\nm.main()\n')
    m.SCRIPT=str(worker)
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
        sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    text=m.render('192.0.2.1',port,{UP:['192.0.2.4']},secure=args.secure,allow_udp=not args.secure)
    if args.secure:
        from ap_log_tunnel import source_port
        port=source_port(UP)
    text=text.replace('192.0.2.1','127.0.0.1').replace('192.0.2.4/32','127.0.0.1/32')
    conf=root/'syslog.conf';conf.write_text('@version: 4.2\n@include "scl.conf"\n'+text)
    subprocess.run(['/usr/local/sbin/syslog-ng','--syntax-only','-f',str(conf)],check=True)
    cmd=['/usr/local/sbin/syslog-ng','-F','-e','-f',str(conf),'-p',str(root/'pid'),
         '--control',str(root/'control'),'--persist-file',str(root/'persist')]
    with (root/'stderr').open('w+') as errors:
        proc=subprocess.Popen(cmd,stdout=subprocess.DEVNULL,stderr=errors)
        tunnel=None
        try:
            wait_for(lambda:(data/'worker.json').exists())
            assert proc.poll() is None
            store=m.open_store(settings)
            if args.tunnel_ap:
                from ap_log_tunnel import wait_port
                m.ssh(UP,'command -v nc >/dev/null\n')
                tunnel_worker=root/'tunnel.py'
                tunnel_worker.write_text('import signal,sys\nfrom pathlib import Path\nsys.path.insert(0,'+repr(str(SOURCE))+')\nimport ap_logging as m\nm.DATA=Path('+repr(str(data))+')\ndef stop(*args):raise SystemExit(0)\nsignal.signal(signal.SIGTERM,stop)\nfrom ap_log_tunnel import run\nrun('+repr(UP)+')\n')
                tunnel=subprocess.Popen([m.PYTHON,str(tunnel_worker)],stdout=subprocess.DEVNULL,stderr=errors)
                wait_port(UP)
            def send(message):
                payload=('<30>Jan  1 00:00:00 forged-host hostapd: '+message+'\n').encode()
                if args.tunnel_ap:
                    m.ssh(UP,"printf '%s' "+shlex.quote(payload.decode())+' | nc 127.0.0.1 15514\n')
                elif args.secure:
                    with socket.create_connection(('127.0.0.1',port),timeout=5) as sock:sock.sendall(payload)
                else:
                    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:sock.sendto(payload,('127.0.0.1',port))
            send('owa-native-test password=do-not-store')
            wait_for(lambda:len(store.query(router_uuid=UP))>0)
            row=store.query(router_uuid=UP)[0]
            assert row['router_uuid']==UP and row['peer_ip']==('192.0.2.4' if args.secure else '127.0.0.1')
            if args.secure:assert row['transport']=='ssh'
            assert row['severity']==6 and row['hostname']=='forged-host'
            assert store.search(severity='6',search_phrase='owa-native-test')['total']==1
            assert 'do-not-store' not in row['message'] and '[redacted]' in row['message']
            assert (data/'logs.sqlite').stat().st_mode&0o777==0o600
            with closing(store.connect()) as db:
                assert db.execute('PRAGMA max_page_count').fetchone()[0]==2048
            # Wrong native transport source is filtered before the worker.
            with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
                # FreeBSD loopback aliases are deliberately not added. Use an actual local IPv4.
                local=socket.gethostbyname(socket.gethostname())
                if local!='127.0.0.1':
                    sock.bind((local,0));sock.sendto(b'<30>Jan  1 00:00:00 evil test: REJECT-ME',('127.0.0.1',port))
            time.sleep(.3)
            assert not any('REJECT-ME' in r['message'] for r in store.query())
            # Independent worker survives receiver restart; history is retained.
            previous_pid=json.loads((data/'worker.json').read_text())['pid']
            proc.terminate();proc.wait(timeout=10)
            proc=subprocess.Popen(cmd,stdout=subprocess.DEVNULL,stderr=errors)
            def restarted():
                record=json.loads((data/'worker.json').read_text())
                return record.get('pid')!=previous_pid and record.get('running') and record.get('heartbeat',0)>time.time()-3
            wait_for(restarted)
            assert len(store.query())>=1
            send('owa-after-restart')
            wait_for(lambda:any('owa-after-restart' in r['message'] for r in store.query()))
            print('PASS: native JSON transport, peer identity, redaction, permissions, SQLite cap, source rejection and receiver restart')
        except BaseException:
            errors.flush();errors.seek(0)
            print(errors.read()[-5000:])
            raise
        finally:
            if tunnel is not None and tunnel.poll() is None:tunnel.terminate();tunnel.wait(timeout=15)
            if proc.poll() is None:proc.terminate();proc.wait(timeout=10)
