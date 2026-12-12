import importlib.util
import json
import subprocess
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PATH = Path(__file__).resolve().parents[1] / 'scripts/release.py'
spec = importlib.util.spec_from_file_location('release', PATH)
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.root = self.base / 'target'; self.root.mkdir()
        self.bundle = self.base / 'bundle'; self.bundle.mkdir()
        self.name = release.SCRIPTS + 'broker.py'
        self.file = self.bundle / 'payload' / self.name
        self.file.parent.mkdir(parents=True)
        self.file.write_bytes(b'print("fixture")\n'); self.file.chmod(0o644)
        self.manifest = {'schema': 1, 'commit': 'fixture', 'files': [{
            'path': self.name, 'sha256': release.digest(self.file.read_bytes()),
            'size': self.file.stat().st_size, 'mode': 0o644}]}
        self.save()

    def save(self):
        (self.bundle / 'manifest.json').write_text(json.dumps(self.manifest))

    def test_build_from_tracked_allowlisted_files_only(self):
        repo = self.base / 'repo'; repo.mkdir()
        source = repo / 'src/opnsense/scripts/OPNsense/OpenWrtAdmin/brokerctl.sh'
        source.parent.mkdir(parents=True); source.write_text('#!/bin/sh\nexit 0\n')
        (source.parent / 'private.env').write_text('untracked credential fixture')
        with mock.patch.object(release.subprocess, 'check_output', side_effect=[
                b'src/opnsense/scripts/OPNsense/OpenWrtAdmin/brokerctl.sh\0', 'abc123\n']):
            m = release.build(repo, self.base / 'output')
        self.assertEqual(len(m['files']), 1)
        self.assertEqual(m['files'][0]['mode'], 0o755)
        self.assertEqual(release.verify(self.base / 'output'), m)

    def test_plan_create_replace_unchanged_and_no_writes(self):
        self.assertEqual(release.preflight(self.bundle, self.root)['files'][0]['action'], 'create')
        self.assertEqual(list(self.root.iterdir()), [])
        target = self.root / self.name; target.parent.mkdir(parents=True)
        target.write_text('older version'); target.chmod(0o644)
        self.assertEqual(release.preflight(self.bundle, self.root)['files'][0]['action'], 'replace')
        self.assertEqual(target.read_text(), 'older version')
        target.write_bytes(self.file.read_bytes())
        plan = release.preflight(self.bundle, self.root)
        self.assertEqual(plan['files'][0]['action'], 'unchanged')
        self.assertFalse(plan['install_supported'])
        self.assertEqual(plan['deletions'], [])

    def test_changed_permissions_require_replacement(self):
        target = self.root / self.name; target.parent.mkdir(parents=True)
        target.write_bytes(self.file.read_bytes()); target.chmod(0o600)
        self.assertEqual(release.preflight(self.bundle, self.root)['files'][0]['action'], 'replace')

    def test_path_traversal_and_unmanaged_destinations(self):
        for value in ('../conf/config.xml', '/etc/passwd', 'a/../b', 'a//b', './a', ''):
            with self.subTest(value=value), self.assertRaises(ValueError):
                release.safe_relative(value)
        for value in ('etc/passwd', 'conf/config.xml', 'usr/local/opnsense/mvc/app/OtherPlugin/a'):
            self.assertFalse(release.allowed(value))

    def test_source_mapping_rejects_unmanaged_files(self):
        for value in ('etc/passwd', 'opnsense/mvc/app/OtherPlugin/config.xml'):
            with self.assertRaises(ValueError): release.destination(value)

    def test_checksum_tamper(self):
        self.file.write_bytes(b'tampered')
        with self.assertRaises(ValueError): release.verify(self.bundle)

    def test_mode_tamper(self):
        self.file.chmod(0o777)
        with self.assertRaises(ValueError): release.verify(self.bundle)

    def test_duplicate_manifest_destination(self):
        self.manifest['files'].append(self.manifest['files'][0].copy()); self.save()
        with self.assertRaises(ValueError): release.verify(self.bundle)

    def test_unlisted_file_rejected(self):
        (self.file.parent / 'extra').write_text('unexpected')
        with self.assertRaises(ValueError): release.verify(self.bundle)

    def test_payload_symlink_rejected(self):
        self.file.unlink(); self.file.symlink_to(self.base / 'elsewhere')
        with self.assertRaises(ValueError): release.verify(self.bundle)

    def test_target_parent_symlink_rejected(self):
        other = self.base / 'outside'; other.mkdir()
        (self.root / 'usr').symlink_to(other, target_is_directory=True)
        with self.assertRaises(ValueError): release.preflight(self.bundle, self.root)
        self.assertEqual(list(other.iterdir()), [])

    def test_existing_output_and_in_repo_output_rejected(self):
        repo = self.base / 'repo'; repo.mkdir()
        with self.assertRaises(ValueError): release.build(repo, repo / 'release')
        with mock.patch.object(release.subprocess, 'check_output', return_value=b''):
            with self.assertRaises(ValueError): release.build(repo, self.bundle)

    @unittest.skipUnless(shutil.which("bash"), "Bash-only retired installer; exercised by offline suite")
    def test_legacy_installer_refuses_before_connecting(self):
        r = subprocess.run(['bash', str(PATH.with_name('deploy-dev.sh')), 'invalid.example'],
                           capture_output=True, text=True, timeout=3)
        self.assertEqual(r.returncode, 2)
        self.assertIn('No connection', r.stderr)
