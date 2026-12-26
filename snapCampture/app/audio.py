"""麦克风录音模块，输出语音识别所需的 PCM 音频。

格式固定为：16000 Hz、16 bit、单声道（小端有符号整数）。
"""

from __future__ import annotations

import logging
import threading

import sounddevice as sd

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000
CHANNELS = 1
DTYPE = "int16"
BLOCKSIZE = 1600  # 100 ms
BYTES_PER_SECOND = SAMPLE_RATE * 2  # int16 * 单声道


class AudioError(RuntimeError):
    """麦克风不可用或录音失败。"""


def list_input_devices() -> list[str]:
    """返回可用的输入设备名称（去重、保持顺序）。"""
    try:
        devices = sd.query_devices()
    except Exception:
        log.exception("枚举音频设备失败")
        return []

    names: list[str] = []
    for index, device in enumerate(devices):
        try:
            if int(device.get("max_input_channels", 0)) <= 0:
                continue
            name = str(device.get("name", f"设备 {index}")).strip()
        except Exception:
            continue
        if name and name not in names:
            names.append(name)
    return names


def _resolve_device(name: str) -> int | None:
    if not name:
        return None
    try:
        for index, device in enumerate(sd.query_devices()):
            if (
                int(device.get("max_input_channels", 0)) > 0
                and str(device.get("name", "")).strip() == name
            ):
                return index
    except Exception:
        log.exception("查询指定麦克风失败：%s", name)
    log.warning("找不到麦克风“%s”，将使用系统默认设备", name)
    return None


class Recorder:
    """常驻麦克风音频流 + 录音缓冲区。

    Windows 打开麦克风通常需要约 0.3 秒。如果每次按下热键才打开设备，
    开头的话音会被吞掉。因此这里保持音频流常开：

    * 空闲时只保留最近 ``PREROLL_SECONDS`` 秒的音频（预录）；
    * 按下热键后，把预录拼到录音缓冲区开头，再持续追加新音频；
    * 松开时取出数据，音频流继续运行，供下一次即时录音。

    只有按住热键期间（以及最多 0.25 秒预录）的音频会进入内存缓冲区，
    不会被写入磁盘；暂停热键或退出程序会释放麦克风。
    """

    PREROLL_SECONDS = 0.25

    def __init__(self) -> None:
        self._buffer = bytearray()
        self._preroll = bytearray()
        self._buffer_lock = threading.Lock()
        self._lifecycle_lock = threading.RLock()
        self._stream = None
        self._device_name = ""
        self._recording = False
        self._preroll_len = 0
        self._preroll_max = int(self.PREROLL_SECONDS * BYTES_PER_SECOND)

    @property
    def is_recording(self) -> bool:
        with self._buffer_lock:
            return self._recording

    @property
    def is_open(self) -> bool:
        with self._lifecycle_lock:
            return self._stream is not None

    def open(self, device_name: str = "") -> None:
        """打开（或复用）常驻音频流；设备变化时会重新打开。"""
        device_name = device_name or ""
        with self._lifecycle_lock:
            if self._stream is not None and self._device_name == device_name:
                try:
                    if self._stream.active:
                        return
                except Exception:
                    pass
                log.info("音频流已停止，重新打开…")

            self._close_locked()

            device = _resolve_device(device_name)
            stream = None
            try:
                stream = sd.RawInputStream(
                    samplerate=SAMPLE_RATE,
                    channels=CHANNELS,
                    dtype=DTYPE,
                    blocksize=BLOCKSIZE,
                    device=device,
                    callback=self._callback,
                )
                stream.start()
            except Exception as exc:
                try:
                    if stream is not None:
                        stream.close()
                except Exception:
                    pass
                raise AudioError(f"无法打开麦克风：{exc}") from exc

            with self._buffer_lock:
                self._buffer.clear()
                self._preroll.clear()
                self._recording = False
            self._stream = stream
            self._device_name = device_name
            log.info("麦克风已就绪（设备：%s）", device_name or "系统默认")

    def start(self, device_name: str = "") -> None:
        self.open(device_name)
        with self._buffer_lock:
            if self._recording:
                return
            # 把按下热键前的少量音频拼到开头，避免吞掉第一个字
            pre_roll = bytes(self._preroll)
            self._buffer = bytearray(pre_roll)
            self._preroll.clear()
            self._preroll_len = len(pre_roll)
            self._recording = True
        log.info("开始录音（设备：%s）", device_name or "系统默认")

    def _callback(self, indata, frames, time_info, status) -> None:
        if status:
            log.debug("音频回调状态：%s", status)
        try:
            data = bytes(indata)
            with self._buffer_lock:
                if self._recording:
                    self._buffer.extend(data)
                else:
                    self._preroll.extend(data)
                    overflow = len(self._preroll) - self._preroll_max
                    if overflow > 0:
                        del self._preroll[:overflow]
        except Exception:
            log.exception("写入录音缓冲区失败")

    def stop(self) -> tuple[bytes, float]:
        """停止录音，返回 (PCM 数据, 实际按住时长秒)。"""
        with self._buffer_lock:
            if not self._recording:
                return b"", 0.0
            self._recording = False
            data = bytes(self._buffer)
            self._buffer.clear()
            self._preroll.clear()
            preroll_len = self._preroll_len
            self._preroll_len = 0

        held = max(0.0, (len(data) - preroll_len) / BYTES_PER_SECOND)
        log.info(
            "结束录音：按住 %.2f 秒，音频 %.2f 秒，%d 字节",
            held,
            len(data) / BYTES_PER_SECOND,
            len(data),
        )
        return data, held

    def abort(self) -> None:
        """停止录音并丢弃数据（音频流保持打开）。"""
        with self._buffer_lock:
            self._recording = False
            self._buffer.clear()
            self._preroll.clear()
            self._preroll_len = 0
        log.info("已中止录音")

    def close(self) -> None:
        """释放麦克风。暂停或退出时调用。"""
        with self._lifecycle_lock:
            self._close_locked()

    def _close_locked(self) -> None:
        stream, self._stream = self._stream, None
        self._device_name = ""
        with self._buffer_lock:
            self._recording = False
            self._buffer.clear()
            self._preroll.clear()
            self._preroll_len = 0
        if stream is None:
            return
        try:
            stream.stop()
        except Exception:
            log.debug("停止音频流失败", exc_info=True)
        try:
            stream.close()
        except Exception:
            log.debug("关闭音频流失败", exc_info=True)
        log.info("麦克风已释放")
