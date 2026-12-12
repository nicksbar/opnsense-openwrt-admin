import importlib.util
import pathlib
import unittest
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('ap_syslog_config', ROOT / 'src/opnsense/scripts/OPNsense/OpenWrtAdmin/ap_syslog_config.py')
m = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(m)
A, B = '00000000-0000-0000-0000-000000000001', '00000000-0000-0000-0000-000000000002'


def config():
    return ET.fromstring(f'''<opnsense><interfaces><lan><ipaddr>10.12.0.1</ipaddr></lan></interfaces>
    <OPNsense><OpenWrtAdmin><settings><managed_private_key>DO_NOT_RENDER_SECRET</managed_private_key></settings>
    <routers><router uuid="{A}"><address>10.12.0.20</address><hostname>example-a</hostname><status>Offline</status></router>
    <router uuid="{B}"><address>10.12.0.21</address><hostname>example-b</hostname></router></routers>
    </OpenWrtAdmin></OPNsense></opnsense>''')


class InventoryReceiverTests(unittest.TestCase):
    def test_infers_custom_network_and_keeps_offline_routers(self):
        text, mapping = m.render(config())
        self.assertIn('ip("10.12.0.1")', text)
        self.assertIn('10.12.0.20/32', text)
        self.assertIn('10.12.0.21/32', text)
        self.assertEqual(set(mapping), {A, B})
        self.assertNotIn('192.0.2.', text)
        self.assertNotIn('DO_NOT_RENDER_SECRET', text)

    def test_uuid_paths_survive_rename_and_address_change(self):
        root = config()
        _, old = m.render(root)
        root.find('.//router/address').text = '10.12.0.22'
        root.find('.//router/hostname').text = '../../spoof'
        text, new = m.render(root)
        self.assertEqual(old[A]['subject'], new[A]['subject'])
        self.assertNotIn('10.12.0.20', text)
        self.assertNotIn('spoof', text)

    def test_removal_disables_unused_source(self):
        root = config()
        routers = root.find('.//routers')
        for r in list(routers):
            routers.remove(r)
        text, mapping = m.render(root)
        self.assertNotIn('network(', text)
        self.assertEqual(mapping, {})

    def test_subset_and_explicit_receiver(self):
        text, mapping = m.render(config(), receiver_ip='10.99.0.1', port=5515, selected=[B])
        self.assertEqual(set(mapping), {B})
        self.assertIn('port(5515)', text)
        self.assertNotIn('10.12.0.20', text)

    def test_dynamic_or_invalid_lan_fails_closed(self):
        for address in ['', 'dhcp', '0.0.0.0', '127.0.0.1', '::1', '224.0.0.1']:
            root = config()
            root.find('./interfaces/lan/ipaddr').text = address
            with self.assertRaises(ValueError):
                m.render(root)

    def test_duplicate_sources_and_ids_fail_closed(self):
        for field in ['address', 'uuid']:
            root = config()
            routers = root.findall('.//router')
            if field == 'address':
                routers[1].find('address').text = routers[0].findtext('address')
            else:
                routers[1].set('uuid', A)
            with self.assertRaises(ValueError):
                m.render(root)

    def test_bad_uuids_ports_and_unknown_selection(self):
        root = config()
        for port in [True, 0, 514, 65536, '5514']:
            with self.assertRaises(ValueError):
                m.render(root, port=port)
        with self.assertRaises(ValueError):
            m.render(root, selected=['00000000-0000-0000-0000-000000000003'])
        root.find('.//router').set('uuid', '"; invalid')
        with self.assertRaises(ValueError):
            m.render(root)

    def test_hostname_resolution_is_explicit_bounded_and_pinned(self):
        root = config()
        root.find('.//router/address').text = 'ap.example.test'
        with self.assertRaises(ValueError):
            m.render(root)
        text, mapping = m.render(root, resolver=lambda _: ['10.12.0.22', '10.12.0.23'])
        self.assertEqual(mapping[A]['peers'], ['10.12.0.22', '10.12.0.23'])
        self.assertNotIn('ap.example.test', text)
        for peers in [[], ['0.0.0.0'], ['10.12.0.21']]:
            with self.assertRaises(ValueError):
                m.render(root, resolver=lambda _: peers)

    def test_receiver_collision(self):
        with self.assertRaises(ValueError):
            m.render(config(), receiver_ip='10.12.0.20')
