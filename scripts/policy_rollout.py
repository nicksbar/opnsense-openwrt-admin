#!/usr/bin/env python3
"""Explicit configuration/transport upgrade scope; no AP UCI mutation during install."""
from pathlib import Path
import json
import fcntl
import os
import sqlite3
from contextlib import closing, nullcontext
import subprocess
import time
import logs_rollout as base

MVC=base.MVC
NEW={MVC.format(kind='controllers')+'Api/PolicyController.php',MVC.format(kind='controllers')+'ConfigurationController.php',MVC.format(kind='views')+'configuration.volt',MVC.format(kind='controllers')+'DiagnosticsController.php',MVC.format(kind='views')+'diagnostics.volt',MVC.format(kind='controllers')+'PackagesController.php',MVC.format(kind='views')+'packages.volt',MVC.format(kind='views')+'_ssh_trust.volt'}|{base.SCRIPTS+n for n in ['ap_jobs.py','ap_fleet_jobs.py','ap_diagnostics.py','ap_diagnostic_store.py','ap_packages.py','ap_policy.py','ap_policy_model.py','ap_operation.py','ap_log_tunnel.py','worker_management.py','worker_ipc.py','worker_status.py','runtime_config.py','ssh_trust.py']}
NEW |= {'usr/local/opnsense/service/templates/OPNsense/OpenWrtAdmin/'+n for n in ['+TARGETS','+CHMOD','runtime.xml']}
NEW |= {'usr/local/opnsense/mvc/app/library/OPNsense/OpenWrtAdmin/RuntimeConfig.php'}
PATHS=NEW|{MVC.format(kind='controllers')+n for n in ['Api/GeneralController.php','Api/ServiceController.php','Api/SettingsController.php','Api/LoggingController.php']}|{MVC.format(kind='views')+n for n in ['index.volt','_logging_plan.volt','clientstats.volt']}|{MVC.format(kind='models')+'Menu/Menu.xml','usr/local/opnsense/mvc/app/library/OPNsense/OpenWrtAdmin/DhcpHelper.php','usr/local/opnsense/mvc/app/library/OPNsense/OpenWrtAdmin/BrokerClient.php','usr/local/opnsense/mvc/app/library/OPNsense/OpenWrtAdmin/Logger.php','usr/local/opnsense/mvc/app/controllers/OPNsense/OpenWrtAdmin/forms/dialogRouter.xml','usr/local/etc/rc.d/openwrtadmin','usr/local/opnsense/service/conf/actions.d/actions_openwrtadmin.conf'}|{base.SCRIPTS+n for n in ['broker.py','brokerctl.sh','ap_logging.py','ap_syslog_config.py','ap_logs.py','ap_log_adapter.py']}


POLICY='var/db/openwrt-admin/policy/'
POLICY_COLUMNS={
    'objects':{'id','kind','revision','payload'},
    'plans':{'id','created','payload','job_id'},
    'jobs':{'id','request_id','plan_id','created','updated','status','payload'},
}

def check_library(path):
    with closing(sqlite3.connect('file:'+str(path)+'?mode=ro',uri=True)) as conn:
        if conn.execute('PRAGMA user_version').fetchone()[0] != 0:
            raise ValueError('Unsupported policy schema version')
        for table,columns in POLICY_COLUMNS.items():
            actual={r[1] for r in conn.execute('PRAGMA table_info('+table+')')}
            if actual != columns:raise ValueError('Unsupported policy schema: '+table)
        if conn.execute("SELECT count(*) FROM jobs WHERE status IN ('queued','running')").fetchone()[0]:
            raise ValueError('Configuration apply pending; finish or reconcile before deployment')
        if conn.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
            raise ValueError('Policy library integrity check failed')

class LibraryBackupService:
    """Stop the broker before snapshot; keep newer library state on rollback."""
    def __init__(self,service,db,backup):self.service=service;self.db=db;self.backup=Path(backup)
    def __getattr__(self,name):return getattr(self.service,name)
    def prepare(self):
        self.service.prepare()
        # Recheck after the broker stops: an in-flight request may have queued a job.
        check_library(self.db)
        dest=self.backup/'policy.sqlite'
        with closing(sqlite3.connect('file:'+str(self.db)+'?mode=ro',uri=True)) as src,closing(sqlite3.connect(dest)) as dst:
            src.backup(dst)
            if dst.execute('PRAGMA quick_check').fetchone()[0] != 'ok':raise ValueError('Policy snapshot integrity check failed')
        dest.chmod(0o600)
        # New diagnostic job journal is separate from the configuration library.
        # The rollout holds apply.lock exclusively; read-only workers hold it shared.
        fleet=self.db.parent/'fleet-jobs'/'journal.sqlite'
        if fleet.exists():
            if fleet.is_symlink() or fleet.stat().st_uid!=os.geteuid() or fleet.stat().st_mode&0o077:
                raise ValueError('Unsafe fleet journal')
            with closing(sqlite3.connect('file:'+str(fleet)+'?mode=ro',uri=True)) as src,closing(sqlite3.connect(self.backup/'fleet-jobs.sqlite')) as dst:
                src.backup(dst)
                if dst.execute('PRAGMA quick_check').fetchone()[0]!='ok':raise ValueError('Fleet journal snapshot failed')
            (self.backup/'fleet-jobs.sqlite').chmod(0o600)



def deploy(payload,expected,root,backup,service,*,upgrade_existing=False):
    if type(upgrade_existing) is not bool:raise ValueError('Explicit boolean upgrade consent required')
    root=Path(root);db=base.release.checked_path(root,POLICY+'policy.sqlite')
    if db.exists():
        check_library(db)
        if not upgrade_existing:raise ValueError('Existing configuration library requires upgrade_existing=True')
        if not callable(getattr(service,'prepare',None)):raise ValueError('Upgrade requires stopped-broker backup preparation')
        lockpath=base.release.checked_path(root,POLICY+'apply.lock')
        if lockpath.exists() and (lockpath.stat().st_mode&0o022 or lockpath.stat().st_uid!=os.geteuid()):raise ValueError('Unsafe policy lock ownership or write permissions')
        fd=os.open(lockpath,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
        lock=os.fdopen(fd,'r+')
    else:lock=nullcontext()
    service.backup=Path(backup)
    with lock as held:
        if held is not None:
            fcntl.flock(held,fcntl.LOCK_EX|fcntl.LOCK_NB)
            check_library(db)
            service=LibraryBackupService(service,db,backup)
        return base.deploy(payload,expected,root,backup,service,allowed_paths=PATHS,allowed_new=NEW,views=['index','general','_logging_plan','logs','configuration','packages','diagnostics','clientstats'])


class LiveService(base.LiveService):
    def prepare(self):
        subprocess.run(['/usr/local/etc/rc.d/openwrtadmin','onestop'],check=True,capture_output=True,timeout=45)
        path=Path('/var/db/openwrt-admin/state.sqlite')
        if path.exists():
            with closing(sqlite3.connect(path)) as source,closing(sqlite3.connect(self.backup/'state.sqlite')) as target:source.backup(target)
            (self.backup/'state.sqlite').chmod(0o600)
    def activate(self):
        super().activate()
        subprocess.run(['/usr/local/etc/rc.d/openwrtadmin','onestart'],check=True,capture_output=True,timeout=45)
    def rollback(self):
        super().rollback()
        subprocess.run(['/usr/local/etc/rc.d/openwrtadmin','onestart'],check=True,capture_output=True,timeout=45)
    def health(self):
        super().health()
        for attempt in range(30):
            result=subprocess.run(['/usr/local/bin/python3','/usr/local/opnsense/scripts/OPNsense/OpenWrtAdmin/worker_management.py','--status'],capture_output=True,text=True,timeout=10)
            if result.returncode == 0 and json.loads(result.stdout).get('ok'):
                return
            time.sleep(0.2)
        raise RuntimeError('Private worker health check failed')
