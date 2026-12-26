import unittest
from unittest import mock

from app.audio import Recorder

CHUNK = b"\x01\x00" * 1600  # 100 ms @ 16 kHz int16 mono
PREROLL_MAX = int(Recorder.PREROLL_SECONDS * 32000)


class RecorderBufferTests(unittest.TestCase):
    def test_preroll_is_included_and_held_time_excludes_it(self):
        recorder = Recorder()
        for _ in range(3):  # 空闲时 0.3 秒音频，超过 0.25 秒预录上限
            recorder._callback(CHUNK, 1600, None, None)
        self.assertLessEqual(len(recorder._preroll), PREROLL_MAX)

        with mock.patch.object(recorder, "open"):
            recorder.start("")
        recorder._callback(b"\x02\x00" * 1600, 1600, None, None)  # 录制 0.1 秒

        data, held = recorder.stop()
        self.assertAlmostEqual(held, 0.1, places=3)
        self.assertEqual(len(data), PREROLL_MAX + 3200)
        self.assertEqual(data[-3200:], b"\x02\x00" * 1600)
        self.assertFalse(recorder.is_recording)

    def test_preroll_only_keeps_recent_audio(self):
        recorder = Recorder()
        for index in range(10):
            byte = bytes([index, 0]) * 1600
            recorder._callback(byte, 1600, None, None)
        self.assertEqual(len(recorder._preroll), PREROLL_MAX)
        self.assertEqual(recorder._preroll[-3200:], bytes([9, 0]) * 1600)

    def test_abort_discards_data(self):
        recorder = Recorder()
        with mock.patch.object(recorder, "open"):
            recorder.start("")
        recorder._callback(CHUNK, 1600, None, None)
        recorder.abort()
        self.assertFalse(recorder.is_recording)
        self.assertEqual(len(recorder._buffer), 0)
        self.assertEqual(len(recorder._preroll), 0)

    def test_tap_without_audio_has_zero_held_time(self):
        recorder = Recorder()
        with mock.patch.object(recorder, "open"):
            recorder.start("")
        data, held = recorder.stop()
        self.assertEqual(data, b"")
        self.assertEqual(held, 0.0)

    def test_stop_without_start_returns_empty(self):
        recorder = Recorder()
        self.assertEqual(recorder.stop(), (b"", 0.0))


if __name__ == "__main__":
    unittest.main()
