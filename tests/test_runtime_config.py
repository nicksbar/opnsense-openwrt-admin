"""Synthetic projection/permissions tests; native renderer tested separately."""
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock
import xml.etree.ElementTree as ET
import sys

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'src/opnsense/scripts/OPNsense/OpenWrtAdmin'
sys.path.insert(0, str(SCRIPTS))
import runtime_config as runtime

EMPTY = b'<opnsense runtime_schema="1"><OPNsense><OpenWrtAdmin><settings/><routers/></OpenWrtAdmin></OPNsense></opnsense>'


class RuntimeConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        self.path = self.directory / 'runtime.xml'

    def test_atomic_private_roundtrip_and_replacement(self):
        runtime.publish(EMPTY, self.directory)
        old = self.path.stat().st_ino
        self.assertEqual(runtime.read_root(self.path).get('runtime_schema'), '1')
        runtime.publish(EMPTY.replace(b'<settings/>', b'<settings><poll_interval_seconds>120</poll_interval_seconds></settings>'), self.directory)
        self.assertNotEqual(old, self.path.stat().st_ino)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(runtime.read_root(self.path).findtext('./OPNsense/OpenWrtAdmin/settings/poll_interval_seconds'), '120')
        self.assertEqual(sorted(p.name for p in self.directory.iterdir()), ['runtime.xml'])

    def test_missing_has_no_firewall_config_fallback(self):
        with self.assertRaises(FileNotFoundError):
            runtime.read_root(self.path)

    def test_invalid_schema_or_partial_data_refused(self):
        for raw in [b'<config/>', EMPTY.replace(b'="1"', b'="2"'), EMPTY[:40],
                    EMPTY.replace(b'<routers/>', b''), b'<!DOCTYPE x []>' + EMPTY,
                    b' ' * (runtime.MAX_BYTES + 1)]:
            with self.subTest(size=len(raw)), self.assertRaises((ValueError, ET.ParseError)):
                runtime.publish(raw, self.directory)
        self.assertFalse(self.path.exists())

    def test_read_rejects_public_file_and_directory(self):
        runtime.publish(EMPTY, self.directory)
        self.path.chmod(0o644)
        with self.assertRaises(ValueError): runtime.read_root(self.path)
        self.path.chmod(0o600)
        self.directory.chmod(0o755)
        with self.assertRaises(ValueError): runtime.read_root(self.path)

    def test_symlink_and_hardlink_refused(self):
        target = self.directory / 'other'
        target.write_bytes(EMPTY); target.chmod(0o600)
        self.path.symlink_to(target)
        with self.assertRaises(OSError): runtime.read_root(self.path)
        with self.assertRaises(ValueError): runtime.publish(EMPTY, self.directory)
        self.path.unlink(); os.link(target, self.path)
        with self.assertRaises(ValueError): runtime.read_root(self.path)

    def test_symlink_parent_refused(self):
        link = self.directory / 'link'; link.symlink_to(self.directory, target_is_directory=True)
        with self.assertRaises(ValueError): runtime.read_root(link / 'runtime.xml')

    def test_bad_inventory_refused(self):
        row = b'<router uuid="11111111-1111-4111-8111-111111111111"><address>192.0.2.5</address></router>'
        for rows in [row * 2, row.replace(b'192.0.2.5', b''), row.replace(b'11111111-1111-4111-8111-111111111111', b'bad'), row * 257]:
            with self.assertRaises(ValueError): runtime.validate(EMPTY.replace(b'<routers/>', b'<routers>'+rows+b'</routers>'))

    def test_render_escaping_and_minimal_projection(self):
        try:
            import jinja2
        except ImportError:
            self.skipTest('Jinja2 unavailable; native template acceptance required')
        template = jinja2.Environment().from_string((ROOT / 'src/opnsense/service/templates/OPNsense/OpenWrtAdmin/runtime.xml').read_text())
        ident = '11111111-1111-4111-8111-111111111111'
        row = {'@uuid': ident, 'address': '192.0.2.5', 'hostname': '<name>&"', 'ssh_key_ref': 'managed:openwrt-admin'}
        for routers in [row, [row], []]:
            value = template.render(OPNsense={'OpenWrtAdmin': {'settings': {'managed_private_key': 'SYNTHETIC<&\nKEY'}, 'routers': {'router': routers}},
                                               'Syslog': {'general': {'maxpreserve': '12'}}, 'Other': {'password': 'NEVER_INCLUDE'}},
                                    interfaces={'lan': {'ipaddr': '192.0.2.1'}, 'wan': {'password': 'NEVER_INCLUDE'}},
                                    system={'password': 'NEVER_INCLUDE'}, dhcpd={'secret': 'NEVER_INCLUDE'})
            root = runtime.validate(value.encode())
            self.assertNotIn('NEVER_INCLUDE', value)
            self.assertEqual(root.findtext('./OPNsense/OpenWrtAdmin/settings/managed_private_key'), 'SYNTHETIC<&\nKEY')
            if routers:
                self.assertEqual(root.findtext('./OPNsense/OpenWrtAdmin/routers/router/hostname'), '<name>&"')
        runtime.validate(template.render().encode())

    def test_consumers_have_no_full_config_reads(self):
        for name in ['broker.py', 'ap_logging.py', 'ap_policy.py', 'ap_syslog_config.py']:
            source = (SCRIPTS / name).read_text()
            self.assertNotIn('/conf/config.xml', source)
            self.assertNotIn('ET.parse(', source)

    def test_generator_failure_invalidates_snapshot_without_leaking(self):
        runtime.publish(EMPTY, self.directory)
        with mock.patch.object(runtime, 'DIRECTORY', self.directory), mock.patch.object(runtime, 'SNAPSHOT', self.path), mock.patch.dict(sys.modules, {'modules': None}):
            with self.assertRaises(ImportError): runtime.generate(directory=self.directory)
        self.assertFalse(self.path.exists())

    def test_startup_requires_generation(self):
        text = (ROOT / 'src/etc/rc.d/openwrtadmin').read_text()
        self.assertIn('runtime_config.py >/dev/null || return 1', text)
        self.assertLess(text.index('runtime_config.py'), text.index('ap_logging.py reconcile'))

    def test_regeneration_is_fixed_no_parameters(self):
        import configparser
        config = configparser.ConfigParser(); config.read(ROOT / 'src/opnsense/service/conf/actions.d/actions_openwrtadmin.conf')
        action = config['generate-config']
        self.assertEqual(action['parameters'], '')
        self.assertEqual(action['allowed_groups'], 'wheel')

    def test_release_contains_exact_template_files_only(self):
        sys.path.insert(0, str(ROOT / 'scripts'))
        import release
        for name in ['+TARGETS', '+CHMOD', 'runtime.xml']:
            source = 'opnsense/service/templates/OPNsense/OpenWrtAdmin/' + name
            self.assertEqual(release.destination(source), 'usr/local/' + source)
        self.assertFalse(release.allowed('usr/local/opnsense/service/templates/OPNsense/OpenWrtAdmin/unknown'))

    def test_generation_lock_wait_is_bounded(self):
        with mock.patch.object(runtime.fcntl, 'flock', side_effect=BlockingIOError), mock.patch.object(runtime.time, 'monotonic', side_effect=[0, 11]):
            with self.assertRaises(TimeoutError):
                runtime.generate(directory=self.directory)

    def test_read_bounds_existing_file(self):
        self.path.write_bytes(b' ' * (runtime.MAX_BYTES + 1)); self.path.chmod(0o600)
        with self.assertRaises(ValueError): runtime.read_root(self.path)
