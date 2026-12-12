"""Template regressions; these do not replace browser acceptance."""
import pathlib
import unittest

TEMPLATE = pathlib.Path(__file__).resolve().parents[1] / 'src/opnsense/mvc/app/views/OPNsense/OpenWrtAdmin/dashboard.volt'

class DashboardTemplateTests(unittest.TestCase):
    def test_badge_is_accessible_popover_trigger(self):
        source = TEMPLATE.read_text()
        for fragment in ('type: "button"', '"aria-label"', '"aria-expanded"',
                         'mouseenter focus', '.on("click"', 'event.key === "Escape"',
                         'container: "body"', 'html: false', 'scheduleHide'):
            self.assertIn(fragment, source)
        self.assertNotIn('$("<details>")', source)

    def test_readable_evidence_survives_refresh(self):
        source = TEMPLATE.read_text()
        self.assertIn('if (activeEvidence) return;', source)
        self.assertIn('Memory available', source)
        self.assertIn('"&lt;": "<"', source)
        self.assertIn('toFixed(reason.code === "load_1m" ? 2 : 0)', source)
        self.assertIn('popover("destroy")', source)
        self.assertNotIn('Values are held while this panel is open', source)
        self.assertNotIn('stale after ', source)
        self.assertIn(' · snapshot', source)
        self.assertIn('No recent data', source)
        self.assertIn('shortLabels', source)
