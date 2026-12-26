import json
import sys
import tempfile
import unittest
from pathlib import Path

from app.config import Config, hotkey_label


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "config.json"

    def test_missing_file_returns_defaults(self):
        cfg = Config.load(self.path)
        self.assertFalse(cfg.is_configured())
        self.assertEqual(cfg.hotkey, "right ctrl")
        self.assertEqual(cfg.injection_method, "paste")
        self.assertTrue(cfg.cleanup)
        self.assertFalse(cfg.append_space)
        self.assertFalse(cfg.auto_enter)

    def test_roundtrip_and_secret_encrypted(self):
        cfg = Config(
            deepseek_api_key="sk-super-secret",
            hotkey="caps lock",
            injection_method="type",
            input_device="麦克风 (USB)",
            cleanup=False,
            append_space=True,
            auto_enter=True,
        )
        cfg.save(self.path)

        loaded = Config.load(self.path)
        self.assertTrue(loaded.is_configured())
        self.assertEqual(loaded.deepseek_api_key, "sk-super-secret")
        self.assertEqual(loaded.hotkey, "caps lock")
        self.assertEqual(loaded.injection_method, "type")
        self.assertEqual(loaded.input_device, "麦克风 (USB)")
        self.assertFalse(loaded.cleanup)
        self.assertTrue(loaded.append_space)
        self.assertTrue(loaded.auto_enter)

        raw = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertIn("deepseek_api_key", raw)
        if sys.platform == "win32":
            self.assertTrue(raw["deepseek_api_key"].startswith("dpapi:"))
            self.assertNotIn("sk-super-secret", raw["deepseek_api_key"])
        else:
            self.assertEqual(raw["deepseek_api_key"], "sk-super-secret")

    def test_plaintext_secret_is_accepted(self):
        self.path.write_text(
            json.dumps(
                {
                    "deepseek_api_key": "sk-legacy-plain",
                    "hotkey": "f8",
                }
            ),
            encoding="utf-8",
        )
        cfg = Config.load(self.path)
        self.assertEqual(cfg.deepseek_api_key, "sk-legacy-plain")
        self.assertTrue(cfg.is_configured())
        self.assertEqual(cfg.hotkey, "f8")

    def test_invalid_values_fall_back(self):
        self.path.write_text(
            json.dumps(
                {
                    "injection_method": "telepathy",
                    "hotkey": "",
                    "cleanup": "not-a-bool",
                    "append_space": 1,
                }
            ),
            encoding="utf-8",
        )
        cfg = Config.load(self.path)
        self.assertEqual(cfg.injection_method, "paste")
        self.assertEqual(cfg.hotkey, "right ctrl")
        self.assertTrue(cfg.cleanup)
        self.assertFalse(cfg.append_space)

    def test_malformed_json_returns_defaults(self):
        self.path.write_text("{not json", encoding="utf-8")
        with self.assertLogs("app.config", level="WARNING"):
            cfg = Config.load(self.path)
        self.assertFalse(cfg.is_configured())

    def test_combo_hotkey_roundtrip_and_normalization(self):
        self.path.write_text(
            json.dumps(
                {
                    "deepseek_api_key": "sk-test",
                    "hotkey": "Ctrl + Shift + Space",
                }
            ),
            encoding="utf-8",
        )
        cfg = Config.load(self.path)
        self.assertEqual(cfg.hotkey, "ctrl+shift+space")

        cfg.save(self.path)
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(raw["hotkey"], "ctrl+shift+space")

    def test_hotkey_labels(self):
        self.assertEqual(hotkey_label("right ctrl"), "右 Ctrl")
        self.assertEqual(hotkey_label("f8"), "F8")
        self.assertEqual(hotkey_label("caps lock"), "Caps Lock")
        self.assertEqual(hotkey_label("a"), "A")
        self.assertEqual(
            hotkey_label("ctrl+shift+space"), "Ctrl + Shift + 空格"
        )
        self.assertEqual(
            hotkey_label("right ctrl+shift+f8"), "右 Ctrl + Shift + F8"
        )


if __name__ == "__main__":
    unittest.main()
