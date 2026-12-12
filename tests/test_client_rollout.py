import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('client_rollout',Path(__file__).resolve().parents[1]/'scripts/client_names_rollout.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


class ClientRolloutTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.file=self.root/'installed.php';self.file.write_bytes(b'old')
        self.file.chmod(0o640)
        self.code=module.REMOTE.replace("pathlib.Path('/root/openwrt-admin-client-releases')",
                                      "pathlib.Path("+repr(str(self.root/'backups'))+")")
    def tearDown(self): self.temp.cleanup()
    def run_action(self, action):
        with patch('subprocess.run') as lint:
            exec(self.code,dict(release_id='test',action=action,expected={str(self.file):__import__('hashlib').sha256(b'old').hexdigest()},payload={str(self.file):b'new'.hex()}))
            return lint
    def test_apply_and_rollback_preserve_mode(self):
        self.run_action('apply')
        self.assertEqual(self.file.read_bytes(),b'new')
        self.assertEqual(self.file.stat().st_mode & 0o777,0o640)
        self.run_action('rollback')
        self.assertEqual(self.file.read_bytes(),b'old')
        self.assertEqual((self.root/'backups/test/0').stat().st_mode & 0o777,0o600)
    def test_lint_failure_leaves_installed_file_untouched(self):
        with patch('subprocess.run',side_effect=RuntimeError('lint')):
            with self.assertRaises(RuntimeError): exec(self.code,dict(release_id='test',action='apply',expected={str(self.file):__import__('hashlib').sha256(b'old').hexdigest()},payload={str(self.file):b'new'.hex()}))
        self.assertEqual(self.file.read_bytes(),b'old')
    def test_rollback_refuses_external_edit(self):
        self.run_action('apply');self.file.write_bytes(b'external')
        with self.assertRaisesRegex(RuntimeError,'Rollback conflict'): self.run_action('rollback')
        self.assertEqual(self.file.read_bytes(),b'external')
    def test_no_overwriting_existing_backup(self):
        self.run_action('apply')
        with self.assertRaisesRegex(RuntimeError,'Release already exists'): self.run_action('apply')
    def test_no_symlink_destination(self):
        self.file.unlink();self.file.symlink_to(self.root/'other')
        with self.assertRaisesRegex(RuntimeError,'Expected regular'): self.run_action('apply')

    def test_execute_requires_explicit_host_and_credentials_before_connecting(self):
        for args in (['--execute'], ['--execute','--host','firewall.example'],
                     ['--execute','--credentials','fixture.credentials']):
            with self.subTest(args=args), patch('sys.argv',['client_names_rollout.py']+args), \
                    patch('subprocess.run') as ssh, patch('sys.stderr'):
                with self.assertRaises(SystemExit) as error:
                    module.main()
                self.assertEqual(error.exception.code,2)
                ssh.assert_not_called()
