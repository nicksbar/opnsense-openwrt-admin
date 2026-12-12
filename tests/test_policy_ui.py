from pathlib import Path
import re, shutil, subprocess, tempfile, unittest
VIEW=Path(__file__).resolve().parents[1]/'src/opnsense/mvc/app/views/OPNsense/OpenWrtAdmin/configuration.volt'
class PolicyUITests(unittest.TestCase):
 def test_controls_pair_foreground_background_and_focus(self):
  s=VIEW.read_text()
  self.assertRegex(s,r'\.owa-policy \.form-control\{[^}]*color:#222;[^}]*background-color:#fff;')
  self.assertIn('.owa-policy .form-control:focus{outline:',s)
  self.assertIn('.owa-policy .form-group>label{display:block;',s)
 def test_primary_fields_have_separate_labelled_groups(self):
  s=VIEW.read_text()
  for name in ['ImportName','ImportScope','ImportAP','ProfileName','ProfileDescription','GroupName','GroupDescription','Canary']:
   self.assertRegex(s,r'<div class="form-group"><label for="policy'+name+r'">.*?</label><(?:input|select) id="policy'+name+r'"')
 def test_import_uses_readable_labels_and_resets_secret_opt_in(self):
  s=VIEW.read_text()
  self.assertIn("class:'owa-import-choice'",s)
  self.assertIn("targetLabel(e.selector)",s)
  self.assertNotIn("JSON.stringify(e.selector)",s)
  self.assertIn("$('#policyImportSecrets').prop('checked',false)",s)
 def test_javascript_syntax(self):
  if not shutil.which('node'):self.skipTest('Node not installed')
  script=re.search(r'<script>(.*?)</script>',VIEW.read_text(),re.S)[1]
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'ui.js';p.write_text(script)
   subprocess.run(['node','--check',str(p)],check=True,capture_output=True)
 def test_editor_precedes_list_and_advanced_overrides_are_collapsed(self):
  s=VIEW.read_text()
  self.assertLess(s.index('id="policyProfileImport"'),s.index('id="policyProfileList"'))
  self.assertLess(s.index('id="policyGroupEditor"'),s.index('id="policyGroupList"'))
  self.assertIn("$('<details>',{class:'owa-policy-entry'})",s)
  self.assertIn('Advanced: per-AP overrides',s)
  self.assertIn('Unassigned drafts / source references',s)
