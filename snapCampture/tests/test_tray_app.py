import unittest
from unittest import mock

from app.asr import AsrError
from app.config import Config
from app.tray_app import TrayApp


class FakeRecorder:
    def __init__(self, data=b"\x00\x00" * 16000, duration=1.0):
        self.data = data
        self.duration = duration
        self.recording = False
        self.started = False
        self.aborted = False
        self.opened = 0
        self.closed = 0

    @property
    def is_recording(self):
        return self.recording

    def open(self, device_name=""):
        self.opened += 1

    def start(self, device_name=""):
        self.started = True
        self.recording = True

    def stop(self):
        self.recording = False
        return self.data, self.duration

    def abort(self):
        self.aborted = True
        self.recording = False

    def close(self):
        self.closed += 1
        self.recording = False


class FakeASR:
    def __init__(self, result="你好。", error=None):
        self.result = result
        self.error = error
        self.calls = []

    def transcribe(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        if self.error:
            raise self.error
        return self.result


def configured_config(**overrides):
    values = dict(deepseek_api_key="sk-test-key")
    values.update(overrides)
    return Config(**values)


class TrayPipelineTests(unittest.TestCase):
    def make_app(self, result="你好。", error=None, duration=1.0, **overrides):
        app = TrayApp(configured_config(**overrides))
        app._recorder = FakeRecorder(duration=duration)
        app._asr = FakeASR(result=result, error=error)
        return app

    def test_press_and_release_cleans_and_injects(self):
        app = self.make_app(result="嗯，你好。")
        with mock.patch("app.tray_app.inject_text") as inject:
            app._handle_press()
            self.assertEqual(app._state, "recording")
            app._handle_release()

        inject.assert_called_once_with("你好。", "paste", auto_enter=False)
        self.assertEqual(app._state, "idle")
        self.assertEqual(len(app._asr.calls), 1)
        args = app._asr.calls[0][0]
        self.assertEqual(args[0], app._recorder.data)
        self.assertEqual(args[1], "sk-test-key")

    def test_short_recording_is_ignored(self):
        app = self.make_app(duration=0.1)
        with mock.patch("app.tray_app.inject_text") as inject:
            app._handle_press()
            app._handle_release()

        self.assertEqual(app._asr.calls, [])
        inject.assert_not_called()
        self.assertEqual(app._state, "idle")

    def test_empty_result_is_not_an_error(self):
        app = self.make_app(result="   ")
        with mock.patch.object(app, "notify") as notify, \
                mock.patch("app.tray_app.inject_text") as inject:
            app._handle_press()
            app._handle_release()

        notify.assert_called_once()
        inject.assert_not_called()
        self.assertEqual(app._state, "idle")

    def test_asr_error_sets_error_state(self):
        error = AsrError("API Key 无效或已过期（401）", status=401)
        app = self.make_app(error=error)
        with mock.patch.object(app, "notify") as notify, \
                mock.patch("app.tray_app.inject_text") as inject, \
                self.assertLogs("app.tray_app", level="ERROR"):
            app._handle_press()
            app._handle_release()

        notify.assert_called_once()
        inject.assert_not_called()
        self.assertEqual(app._state, "error")

    def test_injection_failure_copies_to_clipboard(self):
        app = self.make_app(result="你好。")
        with mock.patch("app.tray_app.inject_text", side_effect=RuntimeError("blocked")), \
                mock.patch("app.tray_app.copy_to_clipboard") as copy, \
                mock.patch.object(app, "notify") as notify, \
                self.assertLogs("app.tray_app", level="ERROR") as captured:
            app._handle_press()
            app._handle_release()

        copy.assert_called_once_with("你好。")
        notify.assert_called_once()
        self.assertEqual(app._state, "error")
        self.assertTrue(any("文本注入失败" in line for line in captured.output))

    def test_unconfigured_press_opens_settings(self):
        app = TrayApp(Config())
        app._recorder = FakeRecorder()
        with mock.patch.object(app._settings, "open") as open_settings, \
                mock.patch.object(app, "notify") as notify:
            app._handle_press()

        open_settings.assert_called_once()
        notify.assert_called_once()
        self.assertEqual(app._state, "idle")

    def test_pause_ignores_press(self):
        app = self.make_app()
        app._paused = True
        with mock.patch("app.tray_app.inject_text") as inject:
            app._handle_press()
            app._handle_release()

        self.assertFalse(app._recorder.started)
        inject.assert_not_called()
        self.assertEqual(app._state, "idle")

    def test_append_space_and_auto_enter(self):
        app = self.make_app(result="hello", append_space=True, auto_enter=True)
        with mock.patch("app.tray_app.inject_text") as inject:
            app._handle_press()
            app._handle_release()

        inject.assert_called_once_with("hello ", "paste", auto_enter=True)

    def test_pause_releases_mic_and_resume_reopens(self):
        app = self.make_app()
        app._toggle_pause()
        self.assertTrue(app._paused)
        self.assertEqual(app._recorder.closed, 1)

        app._toggle_pause()
        self.assertFalse(app._paused)
        self.assertEqual(app._recorder.opened, 1)

    def test_setup_shows_tray_icon_and_starts_listener(self):
        app = self.make_app()
        fake_icon = mock.Mock()
        with mock.patch("app.tray_app.threading.Thread"), \
                mock.patch("app.tray_app.HoldHotkeyListener") as listener_cls, \
                mock.patch.object(app, "_warm_microphone") as warm:
            app._setup(fake_icon)

        self.assertIs(fake_icon.visible, True)
        listener_cls.return_value.start.assert_called_once()
        warm.assert_called_once()


if __name__ == "__main__":
    unittest.main()
