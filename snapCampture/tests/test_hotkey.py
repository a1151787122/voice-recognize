import unittest

from app.hotkey import (
    HoldHotkeyListener,
    format_hotkey,
    is_valid_hotkey,
    key_from_tk_keysym,
    normalize_hotkey,
    normalize_key,
    parse_hotkey,
)


class FakeEvent:
    def __init__(self, name, event_type):
        self.name = name
        self.event_type = event_type


class HoldHotkeyTests(unittest.TestCase):
    def setUp(self):
        self.current = {"key": "right ctrl"}
        self.presses = 0
        self.releases = 0
        self.listener = HoldHotkeyListener(
            hotkey_provider=lambda: self.current["key"],
            on_press=self._on_press,
            on_release=self._on_release,
        )

    def _on_press(self):
        self.presses += 1

    def _on_release(self):
        self.releases += 1

    def test_press_and_release(self):
        self.listener._handle_event(FakeEvent("right ctrl", "down"))
        self.listener._handle_event(FakeEvent("right ctrl", "up"))
        self.assertEqual(self.presses, 1)
        self.assertEqual(self.releases, 1)

    def test_auto_repeat_ignored(self):
        self.listener._handle_event(FakeEvent("right ctrl", "down"))
        self.listener._handle_event(FakeEvent("right ctrl", "down"))
        self.listener._handle_event(FakeEvent("right ctrl", "down"))
        self.assertEqual(self.presses, 1)
        self.listener._handle_event(FakeEvent("right ctrl", "up"))
        self.assertEqual(self.releases, 1)

    def test_other_keys_ignored(self):
        self.listener._handle_event(FakeEvent("a", "down"))
        self.listener._handle_event(FakeEvent("a", "up"))
        self.listener._handle_event(FakeEvent("right ctrl", "up"))
        self.assertEqual(self.presses, 0)
        self.assertEqual(self.releases, 0)

    def test_release_still_works_after_hotkey_change(self):
        self.listener._handle_event(FakeEvent("right ctrl", "down"))
        self.current["key"] = "f8"
        self.listener._handle_event(FakeEvent("right ctrl", "up"))
        self.assertEqual(self.releases, 1)

        self.listener._handle_event(FakeEvent("f8", "down"))
        self.listener._handle_event(FakeEvent("f8", "up"))
        self.assertEqual(self.presses, 2)
        self.assertEqual(self.releases, 2)

    def test_combo_presses_when_all_held_releases_when_any_released(self):
        self.current["key"] = "ctrl+shift+space"
        self.listener._handle_event(FakeEvent("ctrl", "down"))
        self.listener._handle_event(FakeEvent("shift", "down"))
        self.assertEqual(self.presses, 0)
        self.listener._handle_event(FakeEvent("space", "down"))
        self.assertEqual(self.presses, 1)

        self.listener._handle_event(FakeEvent("space", "up"))
        self.assertEqual(self.releases, 1)

        # 其余组合键仍按着，再按一次 space 可再次触发
        self.listener._handle_event(FakeEvent("space", "down"))
        self.assertEqual(self.presses, 2)
        self.listener._handle_event(FakeEvent("ctrl", "up"))
        self.assertEqual(self.releases, 2)

        self.listener._handle_event(FakeEvent("shift", "up"))
        self.listener._handle_event(FakeEvent("space", "up"))
        self.assertEqual(self.releases, 2)

    def test_combo_order_independent_and_extra_keys_ignored(self):
        self.current["key"] = "ctrl+shift+a"
        self.listener._handle_event(FakeEvent("a", "down"))
        self.listener._handle_event(FakeEvent("x", "down"))
        self.listener._handle_event(FakeEvent("ctrl", "down"))
        self.assertEqual(self.presses, 0)
        self.listener._handle_event(FakeEvent("shift", "down"))
        self.assertEqual(self.presses, 1)

        self.listener._handle_event(FakeEvent("x", "up"))
        self.assertEqual(self.releases, 0)
        self.listener._handle_event(FakeEvent("a", "up"))
        self.assertEqual(self.releases, 1)

    def test_combo_auto_repeat_ignored(self):
        self.current["key"] = "ctrl+space"
        self.listener._handle_event(FakeEvent("ctrl", "down"))
        self.listener._handle_event(FakeEvent("space", "down"))
        self.listener._handle_event(FakeEvent("space", "down"))
        self.listener._handle_event(FakeEvent("ctrl", "down"))
        self.assertEqual(self.presses, 1)
        self.listener._handle_event(FakeEvent("ctrl", "up"))
        self.assertEqual(self.releases, 1)

    def test_normalize_aliases(self):
        self.assertEqual(normalize_key("Right Control"), "right ctrl")
        self.assertEqual(normalize_key("  RIGHT   CTRL "), "right ctrl")

    def test_parse_format_and_normalize_hotkey(self):
        self.assertEqual(
            parse_hotkey("Ctrl + Shift + Space"), ["ctrl", "shift", "space"]
        )
        self.assertEqual(
            format_hotkey(["Ctrl", "Shift", "Space"]), "ctrl+shift+space"
        )
        self.assertEqual(
            normalize_hotkey("Right Control + Shift + Space"),
            "right ctrl+shift+space",
        )
        self.assertEqual(normalize_hotkey("ctrl + ctrl + a"), "ctrl+a")
        self.assertEqual(parse_hotkey("ctrl+"), [])
        self.assertEqual(parse_hotkey("+a"), [])
        self.assertEqual(parse_hotkey(""), [])
        self.assertEqual(format_hotkey(""), "")

    def test_valid_hotkey_names(self):
        for name in (
            "right ctrl",
            "right shift",
            "right alt",
            "f8",
            "f9",
            "f10",
            "caps lock",
        ):
            self.assertTrue(is_valid_hotkey(name), name)

    def test_valid_hotkey_combos(self):
        for name in (
            "ctrl+shift+space",
            "right ctrl+shift+space",
            "alt+f8",
            "ctrl+shift+a",
            "ctrl+alt+plus",
        ):
            self.assertTrue(is_valid_hotkey(name), name)
        for name in ("", "ctrl+", "+a", "ctrl++a", "ctrl+notakey"):
            self.assertFalse(is_valid_hotkey(name), name)

    def test_key_from_tk_keysym_maps_to_keyboard_names(self):
        cases = {
            "Control_R": "right ctrl",
            "Control_L": "ctrl",
            "Shift_L": "shift",
            "Shift_R": "right shift",
            "Alt_L": "alt",
            "Alt_R": "right alt",
            "Super_L": "left windows",
            "Win_R": "right windows",
            "Caps_Lock": "caps lock",
            "Return": "enter",
            "Escape": "esc",
            "Prior": "page up",
            "Next": "page down",
            "Print": "print screen",
            "F8": "f8",
            "a": "a",
            "space": "space",
            "Menu": "menu",
            "exclam": "1",
            "at": "2",
            "underscore": "-",
            "equal": "=",
            "plus": "=",
            "KP_Add": "plus",
            "braceleft": "[",
            "question": "/",
        }
        for keysym, expected in cases.items():
            with self.subTest(keysym=keysym):
                name = key_from_tk_keysym(keysym)
                self.assertEqual(name, expected)
                self.assertTrue(is_valid_hotkey(name), name)

    def test_key_from_empty_keysym(self):
        self.assertEqual(key_from_tk_keysym(""), "")


if __name__ == "__main__":
    unittest.main()
