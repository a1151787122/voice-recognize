"""把识别文本输入到当前焦点窗口。

两种方式：
* paste：写入剪贴板后模拟 Ctrl+V，兼容中文/IME，推荐；
* type ：用 SendInput 逐字符发送 Unicode，不占用剪贴板，但个别程序不接收。
"""

from __future__ import annotations

import ctypes
import logging
import sys
import threading
import time
from ctypes import wintypes

import pyperclip

log = logging.getLogger(__name__)

_IS_WINDOWS = sys.platform == "win32"

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
VK_CONTROL = 0x11
VK_RETURN = 0x0D
VK_TAB = 0x09
VK_V = 0x56


class InjectionError(RuntimeError):
    """无法把文本发送到目标窗口。"""


_ULONG_PTR = ctypes.c_size_t


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", _ULONG_PTR),
    ]


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", _ULONG_PTR),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [
        ("ki", _KEYBDINPUT),
        ("mi", _MOUSEINPUT),
        ("hi", _HARDWAREINPUT),
    ]


class _INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [
        ("type", wintypes.DWORD),
        ("u", _INPUTUNION),
    ]


if _IS_WINDOWS:
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _user32.SendInput.argtypes = (
        wintypes.UINT,
        ctypes.POINTER(_INPUT),
        ctypes.c_int,
    )
    _user32.SendInput.restype = wintypes.UINT
else:  # pragma: no cover - 本项目仅面向 Windows
    _user32 = None


def _key_event(vk: int = 0, scan: int = 0, flags: int = 0) -> _INPUT:
    event = _INPUT()
    event.type = INPUT_KEYBOARD
    event.ki.wVk = vk
    event.ki.wScan = scan
    event.ki.dwFlags = flags
    event.ki.time = 0
    event.ki.dwExtraInfo = 0
    return event


def _send_events(events: list[_INPUT]) -> None:
    if not events:
        return
    if _user32 is None:
        raise InjectionError("文本输入功能仅支持 Windows")
    array = (_INPUT * len(events))(*events)
    sent = _user32.SendInput(len(events), array, ctypes.sizeof(_INPUT))
    if sent != len(events):
        error = ctypes.get_last_error()
        raise InjectionError(
            f"SendInput 发送失败（{sent}/{len(events)}），错误码 {error}"
        )


def _press(vk: int) -> None:
    _send_events([_key_event(vk), _key_event(vk, flags=KEYEVENTF_KEYUP)])


def copy_to_clipboard(text: str) -> None:
    try:
        pyperclip.copy(text)
    except Exception as exc:
        log.exception("写入剪贴板失败")
        raise InjectionError(f"无法写入剪贴板：{exc}") from exc


def _restore_clipboard(previous: str, sent_text: str) -> None:
    try:
        if pyperclip.paste() == sent_text:
            pyperclip.copy(previous)
    except Exception:
        log.debug("恢复剪贴板失败", exc_info=True)


def _paste_text(text: str) -> None:
    previous = None
    try:
        current = pyperclip.paste()
        # 只备份非空文本；图片/文件等富格式无法用 pyperclip 恢复
        if isinstance(current, str) and current:
            previous = current
    except Exception:
        previous = None

    copy_to_clipboard(text)
    # 给剪贴板写入和剪贴板监听程序一点时间
    time.sleep(0.12)

    # 分开发送：部分程序在处理 V 键消息时才查询 Ctrl 状态，
    # 一次性压入“Ctrl 按下 / V 按下 / 全部抬起”可能导致粘贴失效。
    _send_events([_key_event(VK_CONTROL)])
    time.sleep(0.03)
    _send_events([_key_event(VK_V), _key_event(VK_V, flags=KEYEVENTF_KEYUP)])
    time.sleep(0.03)
    _send_events([_key_event(VK_CONTROL, flags=KEYEVENTF_KEYUP)])

    if previous is not None:
        timer = threading.Timer(1.0, _restore_clipboard, args=(previous, text))
        timer.daemon = True
        timer.start()


def _type_text(text: str) -> None:
    """逐字符注入 Unicode（支持代理对/中文）。"""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    encoded = text.encode("utf-16-le")
    pending: list[_INPUT] = []

    def flush() -> None:
        nonlocal pending
        _send_events(pending)
        pending = []
        time.sleep(0.005)

    for offset in range(0, len(encoded), 2):
        code_unit = int.from_bytes(encoded[offset:offset + 2], "little")
        if code_unit == 0x0A:
            pending.extend(
                [_key_event(VK_RETURN), _key_event(VK_RETURN, flags=KEYEVENTF_KEYUP)]
            )
        elif code_unit == 0x09:
            pending.extend([_key_event(VK_TAB), _key_event(VK_TAB, flags=KEYEVENTF_KEYUP)])
        else:
            pending.extend(
                [
                    _key_event(0, code_unit, KEYEVENTF_UNICODE),
                    _key_event(
                        0, code_unit, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP
                    ),
                ]
            )
        if len(pending) >= 64:
            flush()

    if pending:
        flush()


def inject_text(text: str, method: str = "paste", auto_enter: bool = False) -> None:
    """把文本输入到当前焦点窗口。"""
    if not text:
        return
    if method == "type":
        _type_text(text)
        time.sleep(0.05)
    else:
        _paste_text(text)
        time.sleep(0.15)
    if auto_enter:
        _press(VK_RETURN)
