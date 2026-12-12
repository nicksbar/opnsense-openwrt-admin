from pathlib import Path
import subprocess, shutil, unittest
ROOT=Path(__file__).resolve().parents[1]
VIEW=ROOT/'src/opnsense/mvc/app/views/OPNsense/OpenWrtAdmin/diagnostics.volt'

class DiagnosticUI(unittest.TestCase):
    def test_download_only_uses_redacted_report_not_alias_map(self):
        page=VIEW.read_text()
        self.assertIn('report=r.report',page)
        self.assertIn('new Blob([JSON.stringify(report,null,2)]',page)
        self.assertNotIn('JSON.stringify(r,null,2)',page)
        self.assertIn(".text(JSON.stringify(report,null,2))",page)
        self.assertNotIn('.html(',page)
        self.assertIn('gaps are unobserved',page)
        self.assertIn('report=null;lock(true)',page)

    def test_fleet_scripts_syntax(self):
        if not shutil.which('node'):self.skipTest('Node not installed')
        subprocess.run(['python3',str(ROOT/'scripts/check_ui_scripts.py')],check=True,capture_output=True)
