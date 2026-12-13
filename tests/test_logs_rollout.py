from contextlib import closing
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import logs_rollout as m

class Service:
    def __init__(self,fail=False):self.fail=fail;self.restored=False
    def lint(self,payload):pass
    def activate(self):
        if self.fail:raise RuntimeError('mock activation failure')
    def health(self):pass
    def rollback(self):self.restored=True

class RolloutTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)/'target';self.root.mkdir()
        self.backup=Path(self.tmp.name)/'backup'
        (self.root/m.DATA).mkdir(parents=True)
        self.rel=m.SCRIPTS+'ap_logs.py';p=self.root/self.rel;p.parent.mkdir(parents=True);p.write_bytes(b'old')
        self.payload={self.rel:b'new'};self.expected={self.rel:m.digest(b'old')}
        ownership=mock.patch.object(m.os,'fchown')
        self.chown=ownership.start();self.addCleanup(ownership.stop)

    def test_scoped_apply_and_restricted_backups(self):
        r=m.deploy(self.payload,self.expected,self.root,self.backup,Service())
        self.assertEqual(r['status'],'verified_backend')
        self.assertEqual((self.root/self.rel).read_bytes(),b'new')
        self.assertEqual((self.backup/'0').read_bytes(),b'old')
        self.assertEqual(self.backup.stat().st_mode&0o777,0o700)

    def test_failure_restores_code_not_database(self):
        import sqlite3
        with closing(sqlite3.connect(self.root/m.DATA/'logs.sqlite')) as db,db:db.execute('CREATE TABLE records(message TEXT)')
        class Fail(Service):
            def activate(inner):
                with closing(sqlite3.connect(self.root/m.DATA/'logs.sqlite')) as db,db:db.execute("INSERT INTO records VALUES('new receipt')")
                raise RuntimeError('mock failure')
        service=Fail()
        with self.assertRaises(RuntimeError):m.deploy(self.payload,self.expected,self.root,self.backup,service)
        self.assertEqual((self.root/self.rel).read_bytes(),b'old');self.assertTrue(service.restored)
        with closing(sqlite3.connect(self.root/m.DATA/'logs.sqlite')) as db,db:self.assertEqual(db.execute('SELECT COUNT(*) FROM records').fetchone()[0],1)

    def test_drift_and_out_of_scope_are_refused(self):
        (self.root/self.rel).write_bytes(b'external')
        with self.assertRaises(ValueError):m.deploy(self.payload,self.expected,self.root,self.backup,Service())
        self.assertFalse(self.backup.exists())
        with self.assertRaises(ValueError):m.deploy({'etc/passwd':b'x'},{'etc/passwd':None},self.root,self.backup,Service())

    def test_new_allowlisted_parent_is_created(self):
        rel='usr/local/opnsense/service/templates/OPNsense/OpenWrtAdmin/+TARGETS'
        result=m.deploy({rel:b'target'},{rel:None},self.root,self.backup,Service(),allowed_paths={rel},allowed_new={rel})
        self.assertEqual(result['status'],'verified_backend')
        self.assertEqual((self.root/rel).read_bytes(),b'target')

    def test_new_view_is_removed_on_rollback(self):
        rel=m.MVC.format(kind='views')+'logs.volt'
        (self.root/rel).parent.mkdir(parents=True)
        with self.assertRaises(RuntimeError):m.deploy({rel:b'view'},{rel:None},self.root,self.backup,Service(fail=True))
        self.assertFalse((self.root/rel).exists())
        self.chown.assert_called_once_with(mock.ANY,0,0)

    def test_ownership_failure_does_not_install_file(self):
        self.chown.side_effect=PermissionError('ownership change refused')
        service=Service()
        with self.assertRaises(PermissionError):
            m.deploy(self.payload,self.expected,self.root,self.backup,service)
        self.assertEqual((self.root/self.rel).read_bytes(),b'old')
        self.assertTrue(service.restored)

    def test_only_native_menu_cache_is_expired_and_backed_up(self):
        p=self.root/'var/lib/php/tmp/opnsense_menu_cache.xml';p.parent.mkdir(parents=True);p.write_text('<menu/>')
        other=p.parent/'other-cache';other.write_text('unrelated')
        self.backup.mkdir()
        m.expire_menu(self.root,self.backup)
        self.assertEqual(p.stat().st_mtime,0)
        self.assertEqual((self.backup/'menu-cache.xml').read_text(),'<menu/>')
        self.assertEqual(other.read_text(),'unrelated')

    def test_symlink_refused(self):
        p=self.root/self.rel;p.unlink();p.symlink_to('/dev/null')
        with self.assertRaises(ValueError):m.deploy(self.payload,self.expected,self.root,self.backup,Service())

class TemplateLintTests(unittest.TestCase):
    def test_native_template_source_is_not_plain_xml(self):
        try:
            import jinja2
        except ImportError:
            self.skipTest('Native OPNsense/CI Jinja dependency unavailable')
        path = 'usr/local/opnsense/service/templates/OPNsense/OpenWrtAdmin/runtime.xml'
        source = (ROOT / 'src/opnsense/service/templates/OPNsense/OpenWrtAdmin/runtime.xml').read_bytes()
        m.LiveService().lint({path: source})
        with self.assertRaises(Exception):
            m.LiveService().lint({path: b'{% if broken %}'})
        with self.assertRaises(Exception):
            m.LiveService().lint({'ordinary.xml': b'{% if broken %}'})
