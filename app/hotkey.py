"""全局“按住说话”热键监听（基于 keyboard 低级键盘钩子）。

热键支持单键（如 ``right ctrl``）或组合键（如 ``ctrl+shift+space``），
组合键在全部按键同时按住时触发，松开任意一个组合键即结束。
"""

from __future__ import annotations

import logging
import threading
from typing import Callable, Iterable

import keyboard

log = logging.getLogger(__name__)

_ALIASES = {
    "right control": "right ctrl",
    "left control": "left ctrl",
    "control": "ctrl",
    "left menu": "left alt",
    "right menu": "right alt",
    "return": "enter",
    "escape": "esc",
    "meta": "windows",
    "win": "windows",
    "spacebar": "space",
    "prior": "page up",
    "next": "page down",
    "prtscn": "print screen",
    "applications": "menu",
    "application": "menu",
    "apps": "menu",
    "app": "menu",
    "+": "plus",
}

# Tkinter keysym -> keyboard 库键名（左右修饰键等无法直接对应的情况）。
# keyboard 库对左侧修饰键发出的名称是 "ctrl" / "shift" / "alt"，
# 右侧则为 "right ctrl" 等，因此这里保持与事件名一致。
_TK_KEYSYM_MAP = {
    "control_l": "ctrl",
    "control_r": "right ctrl",
    "shift_l": "shift",
    "shift_r": "right shift",
    "alt_l": "alt",
    "alt_r": "right alt",
    "meta_l": "left windows",
    "meta_r": "right windows",
    "super_l": "left windows",
    "super_r": "right windows",
    "win_l": "left windows",
    "win_r": "right windows",
    "caps_lock": "caps lock",
    "num_lock": "num lock",
    "scroll_lock": "scroll lock",
    "page_up": "page up",
    "page_down": "page down",
    "print": "print screen",
    "kp_enter": "enter",
    "kp_add": "plus",
    "kp_subtract": "-",
    "kp_multiply": "*",
    "kp_divide": "/",
    "kp_decimal": ".",
    "kp_0": "0",
    "kp_1": "1",
    "kp_2": "2",
    "kp_3": "3",
    "kp_4": "4",
    "kp_5": "5",
    "kp_6": "6",
    "kp_7": "7",
    "kp_8": "8",
    "kp_9": "9",
    # 按下 Shift 后 Tk 会给出对应的符号 keysym，这里还原为实际按键
    "exclam": "1",
    "at": "2",
    "numbersign": "3",
    "dollar": "4",
    "percent": "5",
    "asciicircum": "6",
    "ampersand": "7",
    "asterisk": "8",
    "parenleft": "9",
    "parenright": "0",
    "minus": "-",
    "underscore": "-",
    "equal": "=",
    "plus": "=",
    "bracketleft": "[",
    "braceleft": "[",
    "bracketright": "]",
    "braceright": "]",
    "backslash": "\\",
    "bar": "\\",
    "semicolon": ";",
    "colon": ";",
    "apostrophe": "'",
    "quotedbl": "'",
    "comma": ",",
    "less": ",",
    "period": ".",
    "greater": ".",
    "slash": "/",
    "question": "/",
    "grave": "`",
    "asciitilde": "`",
    "tilde": "`",
    "tab": "tab",
    "backspace": "backspace",
    "delete": "delete",
    "insert": "insert",
    "home": "home",
    "end": "end",
    "left": "left",
    "right": "right",
    "up": "up",
    "down": "down",
}


def normalize_key(name: object) -> str:
    value = str(name or "").strip().lower()
    value = " ".join(value.split())
    return _ALIASES.get(value, value)


def key_from_tk_keysym(keysym: str) -> str:
    """把 Tkinter 的 keysym 转换为 keyboard 库使用的键名。"""
    raw = str(keysym or "").strip().lower()
    if not raw:
        return ""
    mapped = _TK_KEYSYM_MAP.get(raw, raw)
    return normalize_key(mapped)


def parse_hotkey(name: object) -> list[str]:
    """把 ``"Ctrl + Shift + Space"`` 解析为规范化键名列表；格式非法返回空列表。"""
    raw = str(name or "").strip()
    if not raw:
        return []
    keys: list[str] = []
    for part in raw.split("+"):
        key = normalize_key(part)
        if not key:
            return []
        if key not in keys:
            keys.append(key)
    return keys


def format_hotkey(keys: Iterable[str] | str) -> str:
    """把键名列表（或字符串）规范化为 ``"ctrl+shift+space"`` 形式。"""
    if isinstance(keys, str):
        parsed = parse_hotkey(keys)
    else:
        parsed = []
        for part in keys:
            key = normalize_key(part)
            if key and key not in parsed:
                parsed.append(key)
    return "+".join(parsed)


def normalize_hotkey(name: object) -> str:
    return format_hotkey(parse_hotkey(name))


def is_valid_hotkey(name: str) -> bool:
    """确认 keyboard 库能识别热键中的每一个按键。"""
    keys = parse_hotkey(name)
    if not keys:
        return False
    try:
        return all(bool(keyboard.key_to_scan_codes(key)) for key in keys)
    except Exception:
        return False


class HoldHotkeyListener:
    """监听按住说话热键；自动重复的按下事件会被忽略。"""

    def __init__(
        self,
        hotkey_provider: Callable[[], str],
        on_press: Callable[[], None],
        on_release: Callable[[], None],
    ) -> None:
        self._hotkey_provider = hotkey_provider
        self._on_press = on_press
        self._on_release = on_release
        self._held = False
        self._pressed: set[str] = set()
        self._lock = threading.Lock()
        self._started = False

    def start(self) -> None:
        if self._started:
            return
        keyboard.hook(self._handle_event, suppress=False)
        self._started = True
        log.info("全局热键监听已启动：%s", self._hotkey_provider())

    def stop(self) -> None:
        if not self._started:
            return
        self._started = False
        try:
            keyboard.unhook(self._handle_event)
        except Exception:
            log.exception("移除键盘钩子失败")
        with self._lock:
            self._held = False
            self._pressed.clear()
        log.info("全局热键监听已停止")

    def _handle_event(self, event) -> None:
        try:
            name = normalize_key(getattr(event, "name", ""))
            if not name:
                return

            signal: str | None = None
            if event.event_type == "down":
                with self._lock:
                    if name in self._pressed:
                        return  # 自动重复的按下事件
                    self._pressed.add(name)
                    target = set(parse_hotkey(self._hotkey_provider()))
                    if (
                        target
                        and not self._held
                        and target.issubset(self._pressed)
                    ):
                        self._held = True
                        signal = "press"
            elif event.event_type == "up":
                with self._lock:
                    self._pressed.discard(name)
                    if self._held:
                        # 每松开一个键都重新判断，避免录音途中修改热键配置后
                        # 松开旧键的事件被忽略、导致状态卡住。
                        target = set(parse_hotkey(self._hotkey_provider()))
                        if not target or not target.issubset(self._pressed):
                            self._held = False
                            signal = "release"

            if signal == "press":
                self._on_press()
            elif signal == "release":
                self._on_release()
        except Exception:
            log.exception("处理热键事件失败")
