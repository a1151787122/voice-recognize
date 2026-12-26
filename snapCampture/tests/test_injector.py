import unittest
from unittest import mock

from app import injector


class InjectorLogicTests(unittest.TestCase):
    def test_paste_uses_clipboard_and_ctrl_v(self):
        with mock.patch.object(injector, "copy_to_clipboard") as copy, \
                mock.patch.object(injector, "_send_events") as send, \
                mock.patch.object(injector.time, "sleep"), \
                mock.patch.object(injector.pyperclip, "paste", return_value="old"), \
                mock.patch.object(injector.threading, "Timer") as timer_cls:
            injector.inject_text("你好", method="paste")

        copy.assert_called_once_with("你好")
        self.assertEqual(send.call_count, 3)

        ctrl_down = send.call_args_list[0].args[0][0]
        v_down, v_up = send.call_args_list[1].args[0]
        ctrl_up = send.call_args_list[2].args[0][0]

        self.assertEqual(ctrl_down.ki.wVk, injector.VK_CONTROL)
        self.assertEqual(ctrl_down.ki.dwFlags, 0)
        self.assertEqual(v_down.ki.wVk, injector.VK_V)
        self.assertEqual(v_up.ki.dwFlags, injector.KEYEVENTF_KEYUP)
        self.assertEqual(ctrl_up.ki.wVk, injector.VK_CONTROL)
        self.assertEqual(ctrl_up.ki.dwFlags, injector.KEYEVENTF_KEYUP)

        timer_cls.assert_called_once()
        timer_cls.return_value.start.assert_called_once()

    def test_type_sends_unicode_events(self):
        with mock.patch.object(injector, "_send_events") as send, \
                mock.patch.object(injector.time, "sleep"):
            injector.inject_text("中A\n", method="type")

        self.assertEqual(send.call_count, 1)
        events = send.call_args.args[0]
        # 中：Unicode 按下 + 抬起；A 同理；换行：VK_RETURN
        self.assertEqual(events[0].ki.wScan, ord("中"))
        self.assertEqual(events[0].ki.dwFlags, injector.KEYEVENTF_UNICODE)
        self.assertEqual(
            events[1].ki.dwFlags,
            injector.KEYEVENTF_UNICODE | injector.KEYEVENTF_KEYUP,
        )
        self.assertEqual(events[2].ki.wScan, ord("A"))
        self.assertEqual(events[4].ki.wVk, injector.VK_RETURN)

    def test_auto_enter(self):
        with mock.patch.object(injector, "copy_to_clipboard"), \
                mock.patch.object(injector, "_send_events") as send, \
                mock.patch.object(injector.time, "sleep"), \
                mock.patch.object(injector.pyperclip, "paste", return_value="old"), \
                mock.patch.object(injector.threading, "Timer"):
            injector.inject_text("hi", method="paste", auto_enter=True)

        last_events = send.call_args_list[-1].args[0]
        self.assertEqual(last_events[0].ki.wVk, injector.VK_RETURN)

    def test_empty_text_is_noop(self):
        with mock.patch.object(injector, "_send_events") as send:
            injector.inject_text("", method="paste")
        send.assert_not_called()

    def test_restore_clipboard_only_when_unchanged(self):
        with mock.patch.object(injector.pyperclip, "paste", return_value="sent"), \
                mock.patch.object(injector.pyperclip, "copy") as copy:
            injector._restore_clipboard("old", "sent")
        copy.assert_called_once_with("old")

        with mock.patch.object(injector.pyperclip, "paste", return_value="new"), \
                mock.patch.object(injector.pyperclip, "copy") as copy:
            injector._restore_clipboard("old", "sent")
        copy.assert_not_called()


if __name__ == "__main__":
    unittest.main()
