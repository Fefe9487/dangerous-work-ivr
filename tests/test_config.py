import copy
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from ivr_config import ConfigError, ROOT, audio_names, check_audio, load, parse_yaml, read_yaml, runtime, schedule


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.ivr = read_yaml(ROOT / "config/ivr.yaml")
        self.hours = read_yaml(ROOT / "config/business-hours.yaml")
        self.holidays = read_yaml(ROOT / "config/holidays.yaml")

    def test_bundled_configuration(self):
        load("demo")

    def test_duplicate_yaml_keys(self):
        with self.assertRaisesRegex(ConfigError, "duplicate key"):
            parse_yaml("mode: demo\nmode: production\n", "config")

    def test_no_policy_bypass(self):
        for source in ("L0", "P4", "M0"):
            with self.subTest(source=source):
                data = copy.deepcopy(self.ivr)
                data["nodes"][source]["keys"]["2"] = "H0"
                with self.assertRaisesRegex(ConfigError, "key mapping"):
                    audio_names(data)

    def test_bad_hours(self):
        self.hours["demo"]["monday"] = ["09:00-12:00", "11:59-18:00"]
        with self.assertRaisesRegex(ConfigError, "overlapping"):
            schedule(self.hours, self.holidays)

    def test_bad_holidays(self):
        self.holidays["closed"] = ["2026-02-30"]
        with self.assertRaisesRegex(ConfigError, "valid YYYY-MM-DD"):
            schedule(self.hours, self.holidays)

    def test_bad_or_missing_wave(self):
        with TemporaryDirectory() as path:
            root = Path(path)
            (root / "test").mkdir()
            with self.assertRaisesRegex(ConfigError, "missing"):
                check_audio({"test-prompt"}, root, "demo")
            with wave.open(str(root / "test/test-prompt.wav"), "wb") as wav:
                wav.setparams((1, 2, 16000, 1, "NONE", "not compressed"))
                wav.writeframes(b"\0\0")
            with self.assertRaisesRegex(ConfigError, "8000 Hz"):
                check_audio({"test-prompt"}, root, "demo")

    def test_production_refuses_bundled_recording(self):
        with TemporaryDirectory() as path:
            root = Path(path)
            (root / "test").mkdir()
            (root / "zh-TW").mkdir()
            demo = root / "test/demo.wav"
            with wave.open(str(demo), "wb") as wav:
                wav.setparams((1, 2, 8000, 1, "NONE", "not compressed"))
                wav.writeframes(b"\0\0")
            (root / "zh-TW/approved.wav").write_bytes(demo.read_bytes())
            with self.assertRaisesRegex(ConfigError, "demo recording"):
                check_audio({"approved"}, root, "production")

    def test_bad_runtime_settings(self):
        pairs = (
            ({"IVR_BIND_IP": "0.0.0.0"}, "private IPv4"),
            ({"IVR_TEST_TRACE": "yes", "IVR_MODE": "production"}, "loopback demo"),
            ({"IVR_ENABLE_FXO": "yes", "IVR_MODE": "production"}, "SOURCE_IP"),
            ({"IVR_ENABLE_TEST_CALLER": "yes", "IVR_MODE": "production"}, "test caller"),
        )
        for env, message in pairs:
            with self.subTest(env=env):
                with self.assertRaisesRegex(ConfigError, message):
                    runtime(env)


if __name__ == "__main__":
    unittest.main()
