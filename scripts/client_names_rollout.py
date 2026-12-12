#!/usr/bin/env python3
"""Narrow PHP/template rollout for client names. No DB or service mutation.
Run only against an explicitly authorized host; SSH key is never printed.
"""
import argparse
import base64
import json
import hashlib
import http.client
import os
from pathlib import Path
import ssl
import subprocess
import tempfile
import urllib.request

REPO = Path(__file__).resolve().parents[1]
FILES = {
    'src/opnsense/mvc/app/library/OPNsense/OpenWrtAdmin/DhcpHelper.php':
    '/usr/local/opnsense/mvc/app/library/OPNsense/OpenWrtAdmin/DhcpHelper.php',
    'src/opnsense/mvc/app/controllers/OPNsense/OpenWrtAdmin/Api/ServiceController.php':
    '/usr/local/opnsense/mvc/app/controllers/OPNsense/OpenWrtAdmin/Api/ServiceController.php',
    'src/opnsense/mvc/app/views/OPNsense/OpenWrtAdmin/clientstats.volt':
    '/usr/local/opnsense/mvc/app/views/OPNsense/OpenWrtAdmin/clientstats.volt',
}

EXPECTED = dict(zip(FILES.values(), [
    '314f610119b3d8ceaa0dfc53d2726bec41ec4a3ada6dc3073ee725e1f4cd5143',
    'b7d4f36ac2b99dc441c680f280bccdbad2f0cf129acf22fda296bcd797a40276',
    '0dd8b2e741cef3b8df5e041b7f24f6783b327828b4e696e1fc38294e40f536f4',
]))
# Verified upstream 61a4535 and installed target hashes; refuse local drift.

# Executed with Python over SSH stdin, avoiding csh quoting and command substitution.
REMOTE = r"""
import os, pathlib, json, hashlib, tempfile, subprocess, time
root = pathlib.Path('/root/openwrt-admin-client-releases')
root.mkdir(mode=0o700, exist_ok=True)
os.chmod(root, 0o700)
release = root / release_id
def digest(data): return hashlib.sha256(data).hexdigest()
def replace(path, data, mode, uid, gid):
    fd, temp = tempfile.mkstemp(prefix='.client-release-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data); f.flush(); os.fsync(f.fileno())
            os.fchmod(f.fileno(), mode); os.fchown(f.fileno(), uid, gid)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp): os.unlink(temp)
if action == 'rollback':
    records = json.loads((release/'manifest.json').read_text())
    for r in records:
        p = pathlib.Path(r['path'])
        if digest(p.read_bytes()) not in (r['old_hash'], r['new_hash']):
            raise RuntimeError('Rollback conflict')
        data = (release/r['backup']).read_bytes()
        if digest(data) != r['old_hash']: raise RuntimeError('Backup corrupt')
    for r in records:
        replace(pathlib.Path(r['path']), (release/r['backup']).read_bytes(),r['mode'],r['uid'],r['gid'])
    print('Client files rolled back')
else:
    if release.exists(): raise RuntimeError('Release already exists')
    release.mkdir(mode=0o700)
    records = []
    # All validation precedes installation.
    for index, (name, encoded) in enumerate(payload.items()):
        p=pathlib.Path(name)
        if p.is_symlink() or not p.is_file(): raise RuntimeError('Expected regular installed file')
        s=p.stat(); old=p.read_bytes(); data=bytes.fromhex(encoded)
        if digest(old) != expected.get(name): raise RuntimeError('Unapproved installed drift')
        backup=release/str(index);backup.write_bytes(old);backup.chmod(0o600)
        staged=release/(str(index)+p.suffix);staged.write_bytes(data);staged.chmod(0o600)
        if p.suffix=='.php':
            subprocess.run(['/usr/local/bin/php','-l',str(staged)],check=True)
        records.append(dict(path=name,backup=str(index),staged=staged.name,
                            old_hash=digest(old),new_hash=digest(data),
                            mode=s.st_mode & 0o777,uid=s.st_uid,gid=s.st_gid))
    m=release/'manifest.json';m.write_text(json.dumps(records));m.chmod(0o600)
    try:
        for r in records:
            p=pathlib.Path(r['path'])
            if digest(p.read_bytes())!=r['old_hash']: raise RuntimeError('Installed drift')
        for r in records:
            replace(pathlib.Path(r['path']),(release/r['staged']).read_bytes(),r['mode'],r['uid'],r['gid'])
        for r in records:
            if digest(pathlib.Path(r['path']).read_bytes())!=r['new_hash']: raise RuntimeError('Verify failed')
    except BaseException:
        for r in records:
            p=pathlib.Path(r['path'])
            if digest(p.read_bytes()) == r['new_hash']:
                replace(p,(release/r['backup']).read_bytes(),r['mode'],r['uid'],r['gid'])
        raise
    print('Client-only files installed and hash verified; backup '+str(release))
"""

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--host', help='Explicit authorized firewall hostname or address')
    parser.add_argument('--user', default='root', help='Authorized SSH user')
    parser.add_argument('--credentials', type=Path, help='Restricted API credential file')
    args = parser.parse_args()
    if not args.execute:
        print('Read code and authorize before running with --execute.')
        return
    if not args.host or not args.credentials:
        parser.error('--execute requires --host and --credentials')
    key = os.environ.get('OPNSENSE_SSH_KEY', '')
    if not key: raise RuntimeError('OPNSENSE_SSH_KEY unavailable')
    with tempfile.TemporaryDirectory(prefix='client-rollout-') as temp:
        k=Path(temp)/'key';k.write_text(key+'\n');k.chmod(0o600)
        ssh=['ssh','-T','-i',str(k),'-o','BatchMode=yes','-o','StrictHostKeyChecking=yes',
             '-o','ConnectTimeout=10',args.user+'@'+args.host]
        def remote(program):
            return subprocess.run(ssh+['python3 -'],input=program,text=True,
                                  capture_output=True,check=True,timeout=90).stdout
        # Certificate is obtained over authenticated, pinned SSH, not TOFU HTTPS.
        cert=remote("import ssl;print(ssl.get_server_certificate(('127.0.0.1',443)))")
        expected_cert = ssl.PEM_cert_to_DER_cert(cert)
        credentials={}
        for line in args.credentials.read_text().splitlines():
            if '=' in line:
                a,b=line.split('=',1);credentials[a]=b.strip().strip('"').strip("'")
        auth=base64.b64encode((credentials['OPNSENSE_KEY']+':'+credentials['OPNSENSE_SECRET']).encode()).decode()
        def api(path):
            # Authenticate the exact cert fetched through pinned SSH, independently
            # of the target's expired self-signed PKI certificate. Never send API
            # credentials before this comparison.
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
            connection = http.client.HTTPSConnection(args.host, context=context, timeout=45)
            try:
                connection.connect()
                if connection.sock.getpeercert(binary_form=True) != expected_cert:
                    raise RuntimeError('HTTPS certificate differs from SSH-verified certificate')
                connection.request('GET', '/api/openwrtadmin/service/'+path,
                                   headers={'Authorization':'Basic '+auth})
                response = connection.getresponse()
                if response.status != 200:
                    raise RuntimeError('API HTTP status '+str(response.status))
                return json.load(response)
            finally:
                connection.close()
        before=api('clients/');routers_before=api('routers/')
        if before.get('status')!='ok': raise RuntimeError('Client API unhealthy before deployment')
        reachable_before={r['router_uuid'] for r in routers_before.get('routers',[]) if r.get('reachable')}
        if not reachable_before: raise RuntimeError('No reachable AP baseline')
        # No raw household records are printed or persisted.
        release_id='dhcp-names-'+str(__import__('time').time_ns())
        payload={dest:(REPO/source).read_bytes().hex() for source,dest in FILES.items()}
        prefix='expected='+repr(EXPECTED)+'\nrelease_id='+repr(release_id)+'\npayload='+repr(payload)+'\n'
        try:
            print(remote(prefix+"action='apply'\n"+REMOTE).strip())
            __import__('time').sleep(3)  # PHP opcache revalidation window on the inspected target
            after=api('clients/');routers_after=api('routers/')
            if after.get('status')!='ok': raise RuntimeError('Updated client API failed')
            rows=after.get('clients',[])
            if rows and not all('identity_source' in r for r in rows):
                raise RuntimeError('PHP still executing old code')
            reachable_after={r['router_uuid'] for r in routers_after.get('routers',[]) if r.get('reachable')}
            if not reachable_before.issubset(reachable_after): raise RuntimeError('AP reachability regressed')
            print(json.dumps({'status':'verified','clients':len(rows),
                'named_before':sum(bool(r.get('hostname')) for r in before.get('clients',[])),
                'named_after':sum(bool(r.get('hostname')) for r in rows),
                'kea_matched':sum(r.get('identity_source')=='kea' for r in rows),
                'reachable_aps':len(reachable_after),'release':release_id}))
        except BaseException:
            print(remote(prefix+"action='rollback'\n"+REMOTE).strip())
            if api('clients/').get('status')!='ok': raise RuntimeError('Rollback API unhealthy')
            raise

if __name__=='__main__': main()
