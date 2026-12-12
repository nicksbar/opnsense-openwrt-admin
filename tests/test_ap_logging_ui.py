import importlib.util
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

from test_ap_syslog_inventory import config

ROOT = pathlib.Path(__file__).resolve().parents[1]
VIEW = ROOT / 'src/opnsense/mvc/app/views/OPNsense/OpenWrtAdmin'
API = ROOT / 'src/opnsense/mvc/app/controllers/OPNsense/OpenWrtAdmin/Api/LoggingController.php'
SPEC = importlib.util.spec_from_file_location('logging_renderer_ui', ROOT / 'src/opnsense/scripts/OPNsense/OpenWrtAdmin/ap_syslog_config.py')
m = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(m)


class LoggingPreviewTests(unittest.TestCase):
    def test_default_plan_is_honest_and_non_secret(self):
        plan = m.preview(config())
        self.assertTrue(plan['preview_only'])
        self.assertFalse(plan['activation_available'])
        self.assertFalse(plan['forwarding_available'])
        self.assertFalse(plan['delivery_test_available'])
        self.assertEqual(len(plan['routers']), 2)
        self.assertEqual(plan['retention'], {'source': 'system', 'files_per_ap': 31, 'max_file_mib': None})
        self.assertNotIn('DO_NOT_RENDER_SECRET', str(plan))

    def test_system_retention_is_inherited_without_changes(self):
        import xml.etree.ElementTree as ET
        root = config()
        syslog = ET.SubElement(root.find('./OPNsense'), 'Syslog')
        general = ET.SubElement(syslog, 'general')
        ET.SubElement(general, 'maxpreserve').text = '12'
        ET.SubElement(general, 'maxfilesize').text = '10'
        before = ET.tostring(root)
        self.assertEqual(m.preview(root)['retention'], {'source': 'system', 'files_per_ap': 12, 'max_file_mib': 10})
        self.assertEqual(before, ET.tostring(root))
        general.find('maxpreserve').text = 'bad'
        with self.assertRaises(ValueError):
            m.preview(root)

    def test_settings_and_routers_expose_managed_logging(self):
        for name in ['general.volt', 'index.volt']:
            self.assertIn('partial("OPNsense/OpenWrtAdmin/_logging_plan",', (VIEW / name).read_text())
        partial = (VIEW / '_logging_plan.volt').read_text()
        self.assertIn('id="centralized-ap-logging"', partial)
        self.assertNotIn('apLoggingRows', partial)
        self.assertIn('View logs', partial)
        self.assertNotIn('.html(', partial)
        for action in ['enable', 'disable', 'forward', 'restore', 'test', 'status']:
            self.assertIn("'" + action + "'", partial)
        self.assertIn('window.confirm', partial)

    def test_backend_never_advertises_activation(self):
        source = API.read_text().split('    private function runLogging', 1)[0]
        self.assertIn("$this->request->isPost()", source)
        self.assertIn("configdRun('openwrtadmin logging-preview')", source)
        self.assertNotIn('getPost(', source)
        for name in ['activation_available', 'forwarding_available', 'delivery_test_available']:
            self.assertIn("$plan['" + name + "'] = false", source)
        self.assertNotIn('getMessage()', source)

    def test_read_only_configd_action_has_no_parameters(self):
        actions = (ROOT / 'src/opnsense/service/conf/actions.d/actions_openwrtadmin.conf').read_text()
        preview = actions.split('[logging-preview]', 1)[1].split('\n[', 1)[0]
        self.assertIn('--preview-json', preview)
        self.assertIn('parameters:\n', preview)
        self.assertNotIn('%s', preview)

    @unittest.skipUnless(shutil.which('node'), 'node unavailable')
    def test_preview_javascript_syntax(self):
        source = (VIEW / '_logging_plan.volt').read_text()
        js = '\n'.join(re.findall(r'<script>(.*?)</script>', source, re.S))
        js = re.sub(r'{{.*?}}', 'translated', js)
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / 'preview.js'
            path.write_text(js)
            result = subprocess.run(['node', '--check', str(path)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
