import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
VIEW = ROOT / 'src/opnsense/mvc/app/views/OPNsense/OpenWrtAdmin/general.volt'

class RevealTests(unittest.TestCase):
    def test_no_private_key_form_binding(self):
        form = (ROOT / 'src/opnsense/mvc/app/controllers/OPNsense/OpenWrtAdmin/forms/general.xml').read_text()
        self.assertNotIn('settings.managed_private_key', form)
        self.assertNotIn('settings.managed_private_key', VIEW.read_text())

    def test_explicit_reveal_safe_render_and_dismissal(self):
        s = VIEW.read_text()
        self.assertIn('type: \'POST\'', s)
        self.assertIn('.text(data.private_key)', s)
        self.assertNotIn('.html(', s)
        self.assertIn('requestId !== keyRequestId', s)
        self.assertIn('window.setTimeout(hidePrivateKey, 60000)', s)
        self.assertIn('pagehide blur', s)
        self.assertIn('visibilitychange', s)
        self.assertIn('event.key === "Escape"', s)
        self.assertIn('.text("").prop("hidden", true)', s)

    @unittest.skipUnless(shutil.which('node'), 'node unavailable')
    def test_javascript_syntax(self):
        js = '\n'.join(re.findall(r'<script>(.*?)</script>', VIEW.read_text(), re.S))
        js = re.sub(r'{{.*?}}', 'translated', js)
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / 'general.js'
            path.write_text(js)
            subprocess.run(['node', '--check', str(path)], check=True, capture_output=True)
