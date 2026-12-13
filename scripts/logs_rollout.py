#!/usr/bin/env python3
"""Narrow live-collector upgrade: additive metadata, Logs UI, no AP reconfiguration.

Library entry point used by the authorized, pinned-SSH rollout. Full release
installer still refuses an active collector. Never restore an old DB over new
logs: rollback retains compatible nullable columns and all newer receipts.
"""
from contextlib import closing
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile

import release

MVC=release.MVC+'{kind}/OPNsense/OpenWrtAdmin/'
SCRIPTS=release.SCRIPTS
PATHS={
    MVC.format(kind='controllers')+name for name in ['IndexController.php','LogsController.php','Api/LoggingController.php']
} | {MVC.format(kind='views')+name for name in ['logs.volt','_logging_plan.volt','general.volt','index.volt']
} | {MVC.format(kind='models')+'Menu/Menu.xml',
     'usr/local/opnsense/service/conf/actions.d/actions_openwrtadmin.conf'
} | {SCRIPTS+name for name in ['ap_logs.py','ap_logging.py','ap_log_adapter.py','ap_log_importer.py']}
DATA='var/db/openwrt-admin/ap-logging/'
SNIPPET='usr/local/etc/syslog-ng.conf.d/openwrtadmin-ap.conf'


def digest(data): return hashlib.sha256(data).hexdigest()


def replace(path,data,mode=0o644,uid=0,gid=0):
    fd,tmp=tempfile.mkstemp(dir=path.parent,prefix='.logs-release-')
    try:
        with os.fdopen(fd,'wb') as out:
            out.write(data);out.flush();os.fsync(out.fileno());os.fchmod(out.fileno(),mode);os.fchown(out.fileno(),uid,gid)
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)


def expire_views(root,backup,views=None):
    for name in (views or ['index','general','_logging_plan','logs']):
        rel='var/lib/php/cache/_usr_local_opnsense_mvc_app_views_opnsense_openwrtadmin_'+name+'.volt.php'
        p=release.checked_path(root,rel)
        if p.exists():
            dest=backup/'compiled-views';dest.mkdir(mode=0o700,exist_ok=True)
            shutil.move(p,dest/p.name)


def expire_menu(root,backup):
    # MenuSystem's native cache TTL is one hour. Expire only its generated XML;
    # next request rebuilds it from all installed menu definitions.
    path=release.checked_path(root,'var/lib/php/tmp/opnsense_menu_cache.xml')
    if path.exists():
        saved=backup/'menu-cache.xml'
        if not saved.exists():saved.write_bytes(path.read_bytes());saved.chmod(0o600)
        os.utime(path,(path.stat().st_atime,0))


def deploy(payload, expected, root, backup, service, *, allowed_paths=None, allowed_new=None, views=None):
    """payload {relative:bytes}, expected {relative:old hash or None}; root tests only.

    Caller pins every prior installed hash and absence of the one new Logs view.
    The control lock excludes GUI mutations; the stream can keep writing logs.
    Activation uses native syslog-ng and configd, never DHCP/radios/AP UCI.
    """
    allowed_paths=PATHS if allowed_paths is None else allowed_paths
    allowed_new={MVC.format(kind='views')+'logs.volt',MVC.format(kind='controllers')+'LogsController.php'} if allowed_new is None else allowed_new
    root=Path(root);backup=Path(backup)
    if not payload or set(payload)-allowed_paths or set(payload)!=set(expected):
        raise ValueError('unapproved rollout scope')
    lockpath=release.checked_path(root,DATA+'control.lock')
    with lockpath.open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if backup.is_symlink() or any(p.is_symlink() for p in backup.parents):
            raise ValueError('symlink backup refused')
        records=[]
        for rel,data in sorted(payload.items()):
            path=release.checked_path(root,rel)
            if path.exists() and not path.is_file(): raise ValueError('not a regular file')
            old=path.read_bytes() if path.exists() else None
            if (digest(old) if old is not None else None)!=expected[rel]: raise ValueError('installed drift')
            if old is None and rel not in allowed_new:
                raise ValueError('unexpected missing installed file')
            stat=path.stat() if old is not None else None
            records.append(dict(path=rel,old_hash=expected[rel],new_hash=digest(data),
                                mode=(stat.st_mode&0o777) if stat else 0o644,
                                uid=stat.st_uid if stat else 0,gid=stat.st_gid if stat else 0))
        dbpath=release.checked_path(root,DATA+'logs.sqlite')
        required=sum(len(data) for data in payload.values())*2 + (dbpath.stat().st_size*2 if dbpath.exists() else 0) + 16*1024*1024
        if shutil.disk_usage(backup.parent).free < required: raise ValueError('insufficient backup space')
        backup.mkdir(mode=0o700,exist_ok=False)
        before={}
        for rel in [DATA+'state.json',SNIPPET]:
            p=release.checked_path(root,rel);before[rel]=p.read_bytes() if p.exists() else None
        for n,rec in enumerate(records):
            p=release.checked_path(root,rec['path'])
            if p.exists(): (backup/str(n)).write_bytes(p.read_bytes());(backup/str(n)).chmod(0o600)
        for n,(rel,data) in enumerate(before.items()):
            if data is not None:(backup/('state-'+str(n))).write_bytes(data);(backup/('state-'+str(n))).chmod(0o600)
        dbpath=release.checked_path(root,DATA+'logs.sqlite')
        if dbpath.exists():
            with closing(sqlite3.connect(dbpath)) as source, closing(sqlite3.connect(backup/'logs.sqlite')) as target:
                source.backup(target)
            (backup/'logs.sqlite').chmod(0o600)
        (backup/'manifest.json').write_text(json.dumps(records,indent=2));(backup/'manifest.json').chmod(0o600)
        service.lint(payload)
        installed=[]
        try:
            if hasattr(service,'prepare'):service.prepare()
            for rec in records:
                p=release.checked_path(root,rec['path'])
                if (digest(p.read_bytes()) if p.exists() else None)!=rec['old_hash']: raise ValueError('installed drift')
            for rec in records:
                target = release.checked_path(root,rec['path'])
                target.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
                # Recheck after creating only allowlisted destination parents.
                target = release.checked_path(root,rec['path'])
                replace(target,payload[rec['path']],rec['mode'],rec['uid'],rec['gid'])
                installed.append(rec)
            expire_views(root,backup,views)
            expire_menu(root,backup)
            service.activate()
            for rec in records:
                if digest(release.checked_path(root,rec['path']).read_bytes())!=rec['new_hash']: raise ValueError('hash check failed')
            service.health()
        except BaseException:
            for rec in reversed(installed):
                p=release.checked_path(root,rec['path'])
                if digest(p.read_bytes())!=rec['new_hash']: raise RuntimeError('rollback conflict; backup retained')
                if rec['old_hash'] is None:p.unlink()
                else:
                    n=records.index(rec);data=(backup/str(n)).read_bytes()
                    if digest(data)!=rec['old_hash']:raise RuntimeError('corrupt rollback backup')
                    replace(p,data,rec['mode'],rec['uid'],rec['gid'])
            for rel,data in before.items():
                p=release.checked_path(root,rel)
                if data is not None:replace(p,data,0o600)
                elif p.exists():p.unlink()
            expire_views(root,backup,views)
            expire_menu(root,backup)
            service.rollback()
            (backup/'result.json').write_text(json.dumps({'status':'rolled_back','database_restored':False}));(backup/'result.json').chmod(0o600)
            raise
        result=dict(status='verified_backend',changed=len(records),backup=str(backup),ui_check_required=True)
        (backup/'result.json').write_text(json.dumps(result));(backup/'result.json').chmod(0o600)
        return result


class LiveService:
    def lint(self,payload):
        with tempfile.TemporaryDirectory(prefix='owa-logs-lint-') as tmp:
            for i,(name,data) in enumerate(payload.items()):
                p=Path(tmp)/(str(i)+Path(name).suffix);p.write_bytes(data)
                if name.endswith('.php'):subprocess.run(['/usr/local/bin/php','-l',str(p)],check=True,capture_output=True)
                elif name.endswith('.py'):compile(data,name,'exec')
                elif name == 'usr/local/opnsense/service/templates/OPNsense/OpenWrtAdmin/runtime.xml':
                    # Native templates are Jinja source, not rendered XML.
                    # Rendering/schema acceptance is enforced by runtime_config.
                    from jinja2 import Environment
                    Environment().parse(data.decode('utf-8'))
                elif name.endswith('.xml'):
                    import xml.etree.ElementTree as ET
                    ET.fromstring(data)

    def module_call(self,code):
        program="import sys;sys.path.insert(0,'/usr/local/opnsense/scripts/OPNsense/OpenWrtAdmin');import ap_logging as m;"+code
        subprocess.run(['/usr/local/bin/python3','-c',program],check=True,capture_output=True,timeout=60)

    def activate(self):
        subprocess.run(['/usr/local/etc/rc.d/configd','restart'],check=True,capture_output=True,timeout=60)
        # Parent owns the control lock; call managed function, not its lock-taking CLI.
        self.module_call("s=m.state();m.open_store(s);m.enable(s['port'],s['days'],s['mib']) if s.get('enabled') else None")

    def health(self):
        self.module_call("s=m.status();assert s['status']=='ok' and (not s['enabled'] or s['ready']);r=m.open_store(m.state()).search();assert isinstance(r['total'],int)")

    def rollback(self):
        subprocess.run(['/usr/local/etc/rc.d/configd','restart'],check=True,capture_output=True,timeout=60)
        subprocess.run(['/usr/local/etc/rc.d/syslog-ng','reload'],check=True,capture_output=True,timeout=30)
        self.module_call("s=m.status();assert s['status']=='ok' and (not s['enabled'] or s['ready'])")
