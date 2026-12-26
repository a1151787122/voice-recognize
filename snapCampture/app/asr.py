"""DeepSeek 语音识别客户端。

接口：``POST https://api.deepseek.com/v1/tools/asr``

* 认证：``Authorization: Bearer <API Key>``
* 请求：``multipart/form-data``，``file`` 字段为 16 位 PCM WAV
* 响应：``{"request_id": ..., "text": ..., "duration_ms": ...}``
* 限制：音频最长 120 秒、文件最大 8 MiB；一次请求返回完整文本，不支持流式。
"""

from __future__ import annotations

import io
import logging
import wave

import requests

log = logging.getLogger(__name__)

ASR_ENDPOINT = "https://api.deepseek.com/v1/tools/asr"
BALANCE_ENDPOINT = "https://api.deepseek.com/user/balance"

SAMPLE_RATE = 16000
SAMPLE_WIDTH = 2  # 16 bit
CHANNELS = 1
BYTES_PER_SECOND = SAMPLE_RATE * SAMPLE_WIDTH * CHANNELS

MAX_AUDIO_SECONDS = 120.0
MAX_AUDIO_BYTES = 8 * 1024 * 1024

_REQUEST_TIMEOUT = 120.0
_VERIFY_TIMEOUT = 10.0

_STATUS_HINTS = {
    400: "音频格式无效或缺少音频文件",
    401: "API Key 无效或已过期",
    402: "DeepSeek 账户余额不足或配额已用尽",
    403: "无权访问 DeepSeek 语音识别服务",
    408: "上传超时，请检查网络连接",
    413: "音频文件过大（最大 8 MiB）",
    429: "请求过于频繁或并发超限，请稍后重试",
    500: "DeepSeek 服务异常，请稍后重试",
    503: "DeepSeek 服务繁忙，请稍后重试",
    504: "识别超时，请稍后重试",
}


class AsrError(RuntimeError):
    """语音识别失败。status 为 HTTP 状态码（若有）。"""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


def pcm_to_wav(
    pcm: bytes,
    sample_rate: int = SAMPLE_RATE,
    channels: int = CHANNELS,
    sample_width: int = SAMPLE_WIDTH,
) -> bytes:
    """把 16 位 PCM 数据封装成标准 WAV 文件字节。"""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(sample_width)
        wav.setframerate(sample_rate)
        wav.writeframes(pcm)
    return buffer.getvalue()


def _extract_error_detail(response) -> str:
    try:
        data = response.json()
    except Exception:
        data = None

    if isinstance(data, dict):
        error = data.get("error")
        candidates: list[object] = []
        if isinstance(error, dict):
            candidates.extend(
                (error.get("message"), error.get("msg"), error.get("detail"))
            )
        elif isinstance(error, str):
            candidates.append(error)
        candidates.extend(
            (data.get("message"), data.get("msg"), data.get("detail"))
        )
        for item in candidates:
            if isinstance(item, str) and item.strip():
                return item.strip()[:200]

    text = getattr(response, "text", "") or ""
    if isinstance(text, bytes):
        text = text.decode("utf-8", "replace")
    return str(text).strip()[:200]


def _friendly_error(status: int | None, status_text: str = "") -> str:
    hint = _STATUS_HINTS.get(status) if status is not None else None
    detail = (status_text or "").strip()
    if hint and detail:
        return f"{hint}（{status}: {detail}）"
    if hint:
        return f"{hint}（{status}）"
    if detail:
        return f"识别失败（{status}: {detail}）"
    return f"识别失败（状态码 {status}）"


class DeepSeekASR:
    """把一段完整 PCM 音频上传到 DeepSeek 并取回文字。"""

    def __init__(self, http_post=None) -> None:
        self._post = http_post or requests.post

    def transcribe(
        self,
        pcm: bytes,
        api_key: str,
        *,
        timeout: float = _REQUEST_TIMEOUT,
    ) -> str:
        if not pcm:
            raise AsrError("没有录音数据")
        api_key = (api_key or "").strip()
        if not api_key:
            raise AsrError("未配置 DeepSeek API Key")

        duration = len(pcm) / BYTES_PER_SECOND
        if duration > MAX_AUDIO_SECONDS:
            raise AsrError(
                f"录音时长 {duration:.1f} 秒超过上限"
                f"（{MAX_AUDIO_SECONDS:.0f} 秒），请缩短后重试"
            )

        wav_data = pcm_to_wav(pcm)
        if len(wav_data) > MAX_AUDIO_BYTES:
            raise AsrError("音频文件超过 8 MiB 上限")

        try:
            response = self._post(
                ASR_ENDPOINT,
                headers={"Authorization": f"Bearer {api_key}"},
                files={"file": ("audio.wav", wav_data, "audio/wav")},
                timeout=timeout,
            )
        except requests.RequestException as exc:
            raise AsrError(f"无法连接 DeepSeek 语音识别服务：{exc}") from exc

        try:
            status = int(getattr(response, "status_code", 0) or 0)
        except (TypeError, ValueError):
            status = 0

        if status != 200:
            detail = _extract_error_detail(response)
            raise AsrError(
                _friendly_error(status or None, detail), status=status or None
            )

        try:
            data = response.json()
        except ValueError as exc:
            raise AsrError(
                f"DeepSeek 返回了无法解析的响应（HTTP {status}）", status=status
            ) from exc

        if not isinstance(data, dict) or not isinstance(data.get("text"), str):
            raise AsrError("DeepSeek 返回结果格式不正确", status=status)

        text = data["text"]
        log.info("识别成功：%d 个字符（音频 %.2f 秒）", len(text), duration)
        return text


def verify_api_key(
    api_key: str,
    *,
    timeout: float = _VERIFY_TIMEOUT,
    http_get=None,
) -> str:
    """通过查询余额接口验证 API Key 是否有效，返回可展示的提示文本。"""
    api_key = (api_key or "").strip()
    if not api_key:
        raise AsrError("请先填写 DeepSeek API Key")

    get = http_get or requests.get
    try:
        response = get(
            BALANCE_ENDPOINT,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout,
        )
    except requests.RequestException as exc:
        raise AsrError(f"无法连接 DeepSeek 服务：{exc}") from exc

    try:
        status = int(getattr(response, "status_code", 0) or 0)
    except (TypeError, ValueError):
        status = 0

    if status != 200:
        detail = _extract_error_detail(response)
        raise AsrError(
            _friendly_error(status or None, detail), status=status or None
        )

    try:
        data = response.json()
    except ValueError as exc:
        raise AsrError(
            f"DeepSeek 返回了无法解析的响应（HTTP {status}）", status=status
        ) from exc

    if not isinstance(data, dict):
        raise AsrError("DeepSeek 返回结果格式不正确", status=status)

    if data.get("is_available") is False:
        return "API Key 有效，但账户余额不足或暂不可用。"
    return "验证成功，API Key 可用。"
