"""应用配置的加载、保存与默认值。"""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .hotkey import normalize_hotkey
from .secure import protect_text, unprotect_text

log = logging.getLogger(__name__)

APP_DIR_NAME = "SnapCapture"
CONFIG_FILENAME = "config.json"

# 常用按键的中文显示名；未列出的按键原样展示
HOTKEY_LABELS = {
    "right ctrl": "右 Ctrl",
    "left ctrl": "左 Ctrl",
    "ctrl": "Ctrl",
    "right shift": "右 Shift",
    "left shift": "左 Shift",
    "shift": "Shift",
    "right alt": "右 Alt",
    "left alt": "左 Alt",
    "alt": "Alt",
    "space": "空格",
    "enter": "回车",
    "esc": "Esc",
    "tab": "Tab",
    "caps lock": "Caps Lock",
    "num lock": "Num Lock",
    "scroll lock": "Scroll Lock",
    "left windows": "左 Win",
    "right windows": "右 Win",
    "windows": "Win",
    "backspace": "退格",
    "delete": "Delete",
    "insert": "Insert",
    "home": "Home",
    "end": "End",
    "page up": "Page Up",
    "page down": "Page Down",
    "up": "↑",
    "down": "↓",
    "left": "←",
    "right": "→",
    "print screen": "Print Screen",
    "pause": "Pause",
    "menu": "菜单键",
}

INJECTION_CHOICES = {
    "paste": "剪贴板粘贴（推荐）",
    "type": "模拟键盘键入",
}

_FUNCTION_KEY = re.compile(r"f(?:[1-9]|1[0-9]|2[0-4])")


def get_app_home() -> Path:
    """配置与日志目录，可用 SNAPCAPTURE_HOME 环境变量覆盖。"""
    override = os.environ.get("SNAPCAPTURE_HOME", "").strip()
    if override:
        return Path(override).expanduser()
    appdata = os.environ.get("APPDATA", "").strip()
    if appdata:
        return Path(appdata) / APP_DIR_NAME
    return Path.home() / ".snapcapture"


def get_config_path() -> Path:
    return get_app_home() / CONFIG_FILENAME


def _hotkey_token_label(value: str) -> str:
    value = value.strip().lower()
    if not value:
        return ""
    if value in HOTKEY_LABELS:
        return HOTKEY_LABELS[value]
    if _FUNCTION_KEY.fullmatch(value):
        return value.upper()
    if len(value) == 1:
        return value.upper()
    return " ".join(part.capitalize() for part in value.split())


def hotkey_label(code: str) -> str:
    parts = [part.strip() for part in str(code or "").split("+") if part.strip()]
    if not parts:
        return ""
    return " + ".join(_hotkey_token_label(part) for part in parts)


@dataclass
class Config:
    deepseek_api_key: str = ""
    hotkey: str = "right ctrl"
    injection_method: str = "paste"
    input_device: str = ""
    cleanup: bool = True
    append_space: bool = False
    auto_enter: bool = False

    def is_configured(self) -> bool:
        return bool(self.deepseek_api_key.strip())

    def to_dict(self) -> dict:
        return {
            "deepseek_api_key": protect_text(self.deepseek_api_key),
            "hotkey": self.hotkey,
            "injection_method": self.injection_method,
            "input_device": self.input_device,
            "cleanup": self.cleanup,
            "append_space": self.append_space,
            "auto_enter": self.auto_enter,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Config":
        def text(key: str, default: str = "") -> str:
            value = data.get(key, default)
            return value.strip() if isinstance(value, str) else default

        def flag(key: str, default: bool) -> bool:
            value = data.get(key, default)
            return value if isinstance(value, bool) else default

        cfg = cls()
        cfg.deepseek_api_key = unprotect_text(
            text("deepseek_api_key")
        ).strip()

        cfg.hotkey = (
            normalize_hotkey(text("hotkey", "right ctrl")) or "right ctrl"
        )

        method = text("injection_method", "paste").lower()
        cfg.injection_method = method if method in INJECTION_CHOICES else "paste"

        cfg.input_device = text("input_device")
        cfg.cleanup = flag("cleanup", True)
        cfg.append_space = flag("append_space", False)
        cfg.auto_enter = flag("auto_enter", False)
        return cfg

    @classmethod
    def load(cls, path: Path | None = None) -> "Config":
        path = path or get_config_path()
        try:
            if not path.exists():
                return cls()
            raw = path.read_text(encoding="utf-8")
            data = json.loads(raw)
        except Exception as exc:
            log.warning("读取配置文件失败，使用默认配置：%s（%s）", path, exc)
            return cls()
        if not isinstance(data, dict):
            log.warning("配置文件格式不正确，已使用默认配置：%s", path)
            return cls()
        return cls.from_dict(data)

    def save(self, path: Path | None = None) -> Path:
        path = path or get_config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self.to_dict(), ensure_ascii=False, indent=2)

        fd, tmp_name = tempfile.mkstemp(
            dir=str(path.parent), prefix=".config-", suffix=".tmp"
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

        # 在类 Unix 系统上收紧权限；Windows 下敏感字段已由 DPAPI 加密。
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        return path
