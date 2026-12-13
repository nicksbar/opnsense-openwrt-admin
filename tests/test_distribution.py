import contextlib
import importlib.util
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import distribution as d
import install as installer


@unittest.skipUnless(shutil.which('git'), 'Git required on the build host for distribution fixtures')
class DistributionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.repo = self.root / 'repo'; self.repo.mkdir()
        for name in ['VERSION', 'LICENSE', 'README.md', 'docs/RELEASING.md', 'docs/DEPLOYMENT.md']:
            p = self.repo / name; p.parent.mkdir(exist_ok=True)
            p.write_text('0.1.0\n' if name == 'VERSION' else 'Synthetic release\n')
        for helper in d.HELPERS:
            p = self.repo / 'scripts' / helper; p.parent.mkdir(exist_ok=True)
            shutil.copyfile(SCRIPTS / helper, p)
        p = self.repo / 'src/opnsense/scripts/OPNsense/OpenWrtAdmin/broker.py'
        p.parent.mkdir(parents=True); p.write_text('# synthetic\n')
        self.git('init', '-q'); self.git('add', '.')
        self.git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'fixture')
        self.git('update-ref', 'refs/remotes/origin/main', 'HEAD')
        self.git('tag', 'v0.1.0')

    def git(self, *args):
        return subprocess.check_output(['git', *args], cwd=self.repo, stderr=subprocess.DEVNULL)

    def test_versions_and_main_ancestry(self):
        self.assertEqual(d.verify_tag(self.repo, 'v0.1.0'), '0.1.0')
        for tag in ['v1.0.0', '../tag', '0.1.0', 'v0.01.0']:
            with self.assertRaises(ValueError): d.verify_tag(self.repo, tag)
        self.git('update-ref', '-d', 'refs/remotes/origin/main')
        with self.assertRaises(subprocess.CalledProcessError): d.verify_tag(self.repo, 'v0.1.0')

    def test_dirty_and_wrong_checkout_refused(self):
        (self.repo / 'README.md').write_text('edit')
        with self.assertRaises(ValueError): d.verify_tag(self.repo, 'v0.1.0')
        self.git('add', '.'); self.git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'later')
        with self.assertRaises(ValueError): d.verify_tag(self.repo, 'v0.1.0')

    def test_semver(self):
        for version in ['0.1.0', '1.0.0', '0.2.0-rc.1']:
            self.assertIsNotNone(d.VERSION.fullmatch(version))
        for version in ['01.1.0', '0.1', '0.1.0-rc.0', '0.1.0+foo', 'v0.1.0']:
            self.assertIsNone(d.VERSION.fullmatch(version))

    def test_deterministic_archive_extract_verify_and_git_free_preview(self):
        a = d.build(self.repo, self.root / 'a', 'v0.1.0')
        b = d.build(self.repo, self.root / 'b', 'v0.1.0')
        self.assertEqual(a.read_bytes(), b.read_bytes())
        with self.assertRaises(ValueError): d.build(self.repo, self.root / 'a', 'v0.1.0')
        extracted = self.root / 'extracted'; extracted.mkdir()
        with tarfile.open(a) as tar:
            names = tar.getnames()
            self.assertFalse(any('/.git' in n or '/tests/' in n for n in names))
            self.assertTrue(all(not m.issym() and not m.islnk() and m.uid == 0 for m in tar))
            tar.extractall(extracted)
        bundle = extracted / 'openwrt-admin-0.1.0/bundle'
        manifest = d.release.verify(bundle)
        self.assertEqual(manifest['version'], '0.1.0')
        self.assertIn(d.release.SCRIPTS + 'release-info.json', [r['path'] for r in manifest['files']])
        real_exists = Path.exists
        def exists(p):
            return True if str(p) == '/usr/local/opnsense/version/core' else real_exists(p)
        with mock.patch.object(installer.platform, 'system', return_value='FreeBSD'), \
             mock.patch.object(installer.os, 'geteuid', return_value=0), \
             mock.patch.object(Path, 'exists', exists), \
             mock.patch.object(installer.shutil, 'which', return_value=None), \
             mock.patch.object(installer.subprocess, 'check_output', side_effect=AssertionError('Git executed on target')), \
             mock.patch.dict(sys.modules, {'jinja2': mock.MagicMock()}), \
             mock.patch.object(sys, 'argv', ['install.py', '--bundle', str(bundle)]), \
             contextlib.redirect_stdout(io.StringIO()) as out:
            installer.main()
        self.assertIn('Preview only', out.getvalue())
        p = bundle / 'payload' / manifest['files'][0]['path']; p.write_text('corrupt')
        with self.assertRaises(ValueError): d.release.verify(bundle)
