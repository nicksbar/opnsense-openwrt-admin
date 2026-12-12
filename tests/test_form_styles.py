import unittest
from pathlib import Path

VIEWS = Path(__file__).resolve().parents[1] / 'src/opnsense/mvc/app/views/OPNsense/OpenWrtAdmin'

class FormStyles(unittest.TestCase):
    def test_select_caret_is_not_tiled_or_over_text(self):
        for name in ('packages', 'configuration'):
            with self.subTest(page=name):
                css = (VIEWS / (name + '.volt')).read_text().split('</style>')[0]
                self.assertIn('background-repeat:no-repeat', css)
                self.assertIn('background-position:right 10px center', css)
                self.assertIn('padding-right:32px', css)
                self.assertNotIn('background:#fff', css)

    def test_package_profile_lifecycle_controls(self):
        page = (VIEWS / 'packages.volt').read_text()
        self.assertIn('id="packagesDelete"', page)
        self.assertIn("call('delete',{id:editing.id,revision:editing.revision})", page)
        self.assertIn('window.confirm', page)
        self.assertIn('— Unsaved draft —', page)
        self.assertIn('i.id!==undefined?i.id:i.router_uuid', page)

    def test_package_groups_show_members_and_link_editor(self):
        page = (VIEWS / 'packages.volt').read_text()
        self.assertIn('/ui/openwrtadmin/configuration#groups', page)
        self.assertIn('g.members.map', page)
        self.assertIn('!editing.group_id', page)

    def test_import_exclusions_are_explicit_policy(self):
        page = (VIEWS / 'packages.volt').read_text()
        self.assertIn("['wpad-basic-mbedtls','wpad-basic-openssl','wpad-basic-wolfssl']", page)
        self.assertIn('not discovered installed packages', page)
        self.assertIn('not yet an apply workflow', page)
