import copy
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import admin
from ivr_config import ConfigError, ROOT, read_yaml


class AdminSettingsTests(unittest.TestCase):
    def setUp(self):
        workspace = self.enterContext(TemporaryDirectory())
        self.hours = Path(workspace) / "business-hours.yaml"
        self.holidays = Path(workspace) / "holidays.yaml"
        shutil.copyfile(ROOT / "config" / self.hours.name, self.hours)
        shutil.copyfile(ROOT / "config" / self.holidays.name, self.holidays)
        self.enterContext(patch.multiple(admin, HOURS=self.hours, HOLIDAYS=self.holidays))
        self.form = {
            "revision": [admin.revision()],
            "monday": ["09:00-12:00, 13:00-17:00"], "suspend_agents": ["on"],
            "closed": ["2026-12-25\n"], "workdays": ["2026-12-26 = 09:00-17:00"],
        }

    def test_save_valid_schedule(self):
        admin.save(self.form, "demo")
        hours = read_yaml(self.hours)
        self.assertEqual(hours["demo"]["monday"], ["09:00-12:00", "13:00-17:00"])
        self.assertTrue(hours["suspend_agents"])
        self.assertFalse(hours["approved"])
        self.assertEqual(read_yaml(self.holidays)["workdays"], {"2026-12-26": ["09:00-17:00"]})

    def test_stale_form_preserves_files(self):
        previous = (self.hours.read_bytes(), self.holidays.read_bytes())
        invalid = copy.deepcopy(self.form)
        invalid["revision"] = ["changed"]
        with self.assertRaises(ConfigError):
            admin.save(invalid, "demo")
        self.assertEqual((self.hours.read_bytes(), self.holidays.read_bytes()), previous)

    def test_rejected_schedule_preserves_files(self):
        previous = (self.hours.read_bytes(), self.holidays.read_bytes())
        self.form["workdays"] = ["2026-12-26 = 19:00-17:00"]
        with self.assertRaises(ConfigError):
            admin.save(self.form, "demo")
        self.assertEqual((self.hours.read_bytes(), self.holidays.read_bytes()), previous)


if __name__ == "__main__":
    unittest.main()
