import io
import unittest
import wave

import requests

from app.asr import (
    ASR_ENDPOINT,
    BALANCE_ENDPOINT,
    MAX_AUDIO_SECONDS,
    AsrError,
    DeepSeekASR,
    pcm_to_wav,
    verify_api_key,
)

SAMPLE_PCM = b"\x01\x00" * 1600  # 0.1 秒 @ 16 kHz / 16 bit / 单声道


class FakeResponse:
    def __init__(
        self,
        status_code=200,
        data=None,
        text="",
        json_error=None,
    ):
        self.status_code = status_code
        self._data = data
        self._json_error = json_error
        self.text = text

    def json(self):
        if self._json_error is not None:
            raise self._json_error
        return self._data


def ok_response(text="你好。"):
    return FakeResponse(
        200,
        {"request_id": "req-1", "text": text, "duration_ms": 100},
    )


class PcmToWavTests(unittest.TestCase):
    def test_wav_header_and_frames(self):
        wav_bytes = pcm_to_wav(SAMPLE_PCM)
        self.assertEqual(wav_bytes[:4], b"RIFF")
        with wave.open(io.BytesIO(wav_bytes), "rb") as wav:
            self.assertEqual(wav.getnchannels(), 1)
            self.assertEqual(wav.getsampwidth(), 2)
            self.assertEqual(wav.getframerate(), 16000)
            self.assertEqual(wav.getnframes(), 1600)
            self.assertEqual(wav.readframes(1600), SAMPLE_PCM)


class DeepSeekAsrTests(unittest.TestCase):
    def test_success_uploads_wav_with_bearer_token(self):
        captured = {}

        def fake_post(url, **kwargs):
            captured["url"] = url
            captured.update(kwargs)
            return ok_response(" 你好 ")

        asr = DeepSeekASR(http_post=fake_post)
        text = asr.transcribe(SAMPLE_PCM, "sk-test")

        self.assertEqual(text, " 你好 ")
        self.assertEqual(captured["url"], ASR_ENDPOINT)
        self.assertEqual(
            captured["headers"], {"Authorization": "Bearer sk-test"}
        )
        filename, content, mime = captured["files"]["file"]
        self.assertEqual(filename, "audio.wav")
        self.assertEqual(mime, "audio/wav")
        with wave.open(io.BytesIO(content), "rb") as wav:
            self.assertEqual(wav.getframerate(), 16000)
            self.assertEqual(wav.readframes(1600), SAMPLE_PCM)

    def test_empty_text_is_returned_as_empty_string(self):
        asr = DeepSeekASR(http_post=lambda url, **kwargs: ok_response(""))
        self.assertEqual(asr.transcribe(SAMPLE_PCM, "sk-test"), "")

    def test_rejects_empty_audio(self):
        asr = DeepSeekASR(
            http_post=lambda *a, **k: self.fail("不应发起请求")
        )
        with self.assertRaisesRegex(AsrError, "没有录音数据"):
            asr.transcribe(b"", "sk-test")

    def test_rejects_missing_api_key(self):
        asr = DeepSeekASR(
            http_post=lambda *a, **k: self.fail("不应发起请求")
        )
        with self.assertRaisesRegex(AsrError, "未配置"):
            asr.transcribe(SAMPLE_PCM, "   ")

    def test_rejects_audio_longer_than_limit(self):
        asr = DeepSeekASR(
            http_post=lambda *a, **k: self.fail("不应发起请求")
        )
        max_pcm = b"\x00\x00" * int(MAX_AUDIO_SECONDS * 16000)
        with self.assertRaisesRegex(AsrError, "120"):
            asr.transcribe(max_pcm + b"\x00\x00", "sk-test")

    def test_network_error_is_wrapped(self):
        def fake_post(*args, **kwargs):
            raise requests.ConnectionError("boom")

        asr = DeepSeekASR(http_post=fake_post)
        with self.assertRaisesRegex(AsrError, "无法连接 DeepSeek"):
            asr.transcribe(SAMPLE_PCM, "sk-test")

    def test_http_errors_map_to_friendly_messages(self):
        cases = [
            (400, "音频格式"),
            (401, "API Key"),
            (402, "余额不足"),
            (413, "8 MiB"),
            (429, "并发超限"),
            (503, "服务繁忙"),
            (504, "识别超时"),
        ]
        for status, expected in cases:
            with self.subTest(status=status):
                response = FakeResponse(
                    status, {"error": {"message": "detail-msg"}}
                )
                asr = DeepSeekASR(http_post=lambda u, **k: response)
                with self.assertRaises(AsrError) as ctx:
                    asr.transcribe(SAMPLE_PCM, "sk-test")
                self.assertEqual(ctx.exception.status, status)
                self.assertIn(expected, str(ctx.exception))
                self.assertIn("detail-msg", str(ctx.exception))

    def test_error_detail_falls_back_to_response_text(self):
        response = FakeResponse(500, None, text="server exploded", json_error=ValueError("x"))
        asr = DeepSeekASR(http_post=lambda u, **k: response)
        with self.assertRaises(AsrError) as ctx:
            asr.transcribe(SAMPLE_PCM, "sk-test")
        self.assertIn("server exploded", str(ctx.exception))

    def test_invalid_200_json_raises(self):
        response = FakeResponse(200, json_error=ValueError("bad json"))
        asr = DeepSeekASR(http_post=lambda u, **k: response)
        with self.assertRaisesRegex(AsrError, "无法解析"):
            asr.transcribe(SAMPLE_PCM, "sk-test")

    def test_missing_text_field_raises(self):
        response = FakeResponse(200, {"request_id": "x"})
        asr = DeepSeekASR(http_post=lambda u, **k: response)
        with self.assertRaisesRegex(AsrError, "格式不正确"):
            asr.transcribe(SAMPLE_PCM, "sk-test")


class VerifyApiKeyTests(unittest.TestCase):
    def test_success(self):
        captured = {}

        def fake_get(url, **kwargs):
            captured["url"] = url
            captured.update(kwargs)
            return FakeResponse(200, {"is_available": True, "balance_infos": []})

        message = verify_api_key(" sk-test ", http_get=fake_get)
        self.assertIn("验证成功", message)
        self.assertEqual(captured["url"], BALANCE_ENDPOINT)
        self.assertEqual(
            captured["headers"], {"Authorization": "Bearer sk-test"}
        )

    def test_no_balance_still_valid(self):
        response = FakeResponse(200, {"is_available": False, "balance_infos": []})
        message = verify_api_key("sk-test", http_get=lambda u, **k: response)
        self.assertIn("余额不足", message)

    def test_invalid_key_reports_status(self):
        response = FakeResponse(
            401, {"error": {"message": "Authentication Fails"}}
        )
        with self.assertRaises(AsrError) as ctx:
            verify_api_key("sk-bad", http_get=lambda u, **k: response)
        self.assertEqual(ctx.exception.status, 401)
        self.assertIn("API Key", str(ctx.exception))

    def test_empty_key_rejected(self):
        with self.assertRaisesRegex(AsrError, "请先填写"):
            verify_api_key("   ")

    def test_network_error_wrapped(self):
        def fake_get(*args, **kwargs):
            raise requests.Timeout("slow")

        with self.assertRaisesRegex(AsrError, "无法连接 DeepSeek"):
            verify_api_key("sk-test", http_get=fake_get)


if __name__ == "__main__":
    unittest.main()
