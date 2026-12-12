import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
CONF = (ROOT / 'examples/ap-logging/openwrt-ap-receiver.conf').read_text()


class NativeSyslogConfigTests(unittest.TestCase):
    def test_lan_only_dedicated_udp_source(self):
        self.assertIn('ip("192.0.2.1") port(5514) transport("udp")', CONF)
        self.assertIn('log-msg-size(8192)', CONF)
        self.assertNotIn('0.0.0.0', CONF)

    def test_separate_transport_peer_filters(self):
        self.assertIn('netmask("192.0.2.4/32")', CONF)
        self.assertIn('netmask("192.0.2.16/32")', CONF)
        paths = re.findall(r'log \{ (.*?) \};', CONF)
        self.assertEqual(len(paths), 2)
        self.assertTrue(all('filter(f_openwrt_ap_' in line for line in paths))
        self.assertTrue(all('source(s_openwrt_ap)' in line for line in paths))
        self.assertNotIn('source(s_all)', CONF)

    def test_native_archive_path_convention(self):
        paths = re.findall(r'file\("([^"]+)"', CONF)
        self.assertEqual(len(paths), 2)
        for path in paths:
            directory, filename = path.rsplit('/', 1)
            subject = directory.rsplit('/', 1)[1]
            self.assertEqual(filename, subject + '_${R_YEAR}${R_MONTH}${R_DAY}.log')
            self.assertNotIn('${HOST}', path)

    def test_private_json_records_with_peer_and_receipt(self):
        self.assertEqual(CONF.count('perm(0600) dir-perm(0700)'), 2)
        self.assertEqual(CONF.count('$(format-json receipt=${R_ISODATE} peer=${SOURCEIP}'), 2)
        self.assertNotIn('flags(flow-control)', CONF)

    def test_example_is_not_an_automatically_installed_listener(self):
        self.assertFalse((ROOT / 'src/usr/local/etc/syslog-ng.conf.d/openwrt-ap-receiver.conf').exists())
        self.assertIn('NOT installed/enabled automatically', CONF)
