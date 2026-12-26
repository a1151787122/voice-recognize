"""使用 Windows DPAPI 加密保存敏感配置（DeepSeek API Key 等）。

DPAPI（Data Protection API）使用当前 Windows 用户的密钥加密数据，
密文只有同一用户在同一台机器上才能解密，适合保存本地凭证。

如果 DPAPI 不可用（非 Windows 环境或调用失败），会退回明文存储，
并在日志中给出警告。
"""

from __future__ import annotations

import base64
import ctypes
import logging
import sys
from ctypes import wintypes

log = logging.getLogger(__name__)

PREFIX = "dpapi:"
_CRYPTPROTECT_UI_FORBIDDEN = 0x01

_IS_WINDOWS = sys.platform == "win32"
_crypt32 = None
_kernel32 = None
_available = False


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


if _IS_WINDOWS:
    try:
        _crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
        _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        _crypt32.CryptProtectData.restype = wintypes.BOOL
        _crypt32.CryptProtectData.argtypes = [
            ctypes.POINTER(_DATA_BLOB),        # pDataIn
            wintypes.LPCWSTR,                  # szDataDescr
            ctypes.POINTER(_DATA_BLOB),        # pOptionalEntropy
            ctypes.c_void_p,                   # pvReserved
            ctypes.c_void_p,                   # pPromptStruct
            wintypes.DWORD,                    # dwFlags
            ctypes.POINTER(_DATA_BLOB),        # pDataOut
        ]

        _crypt32.CryptUnprotectData.restype = wintypes.BOOL
        _crypt32.CryptUnprotectData.argtypes = [
            ctypes.POINTER(_DATA_BLOB),        # pDataIn
            ctypes.POINTER(wintypes.LPWSTR),   # ppszDataDescr
            ctypes.POINTER(_DATA_BLOB),        # pOptionalEntropy
            ctypes.c_void_p,                   # pvReserved
            ctypes.c_void_p,                   # pPromptStruct
            wintypes.DWORD,                    # dwFlags
            ctypes.POINTER(_DATA_BLOB),        # pDataOut
        ]

        _kernel32.LocalFree.restype = ctypes.c_void_p
        _kernel32.LocalFree.argtypes = [ctypes.c_void_p]

        _available = True
    except Exception:  # pragma: no cover - 仅极端环境
        log.exception("初始化 Windows DPAPI 失败，凭证将无法加密保存")


def _make_blob(data: bytes) -> tuple[_DATA_BLOB, ctypes.Array]:
    """创建 DATA_BLOB，同时返回底层缓冲区以保持其生命周期。"""
    buf = ctypes.create_string_buffer(data, len(data))
    blob = _DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    return blob, buf


def protect_text(value: str) -> str:
    """加密字符串。失败时返回原始明文（由调用方/日志提示风险）。"""
    if not value or value.startswith(PREFIX):
        return value
    if not _available:
        return value
    try:
        raw = value.encode("utf-8")
        blob_in, _buf = _make_blob(raw)
        blob_out = _DATA_BLOB()
        ok = _crypt32.CryptProtectData(
            ctypes.byref(blob_in),
            "SnapCapture",
            None,
            None,
            None,
            _CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(blob_out),
        )
        if not ok:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            encrypted = ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            _kernel32.LocalFree(blob_out.pbData)
        return PREFIX + base64.b64encode(encrypted).decode("ascii")
    except Exception:
        log.warning("DPAPI 加密失败，敏感信息将以明文写入配置文件", exc_info=True)
        return value


def unprotect_text(value: str) -> str:
    """解密字符串。非密文原样返回；解密失败返回空字符串。"""
    if not value or not value.startswith(PREFIX):
        return value
    if not _available:
        log.error("当前环境不支持 DPAPI，无法解密已保存的 API Key")
        return ""
    try:
        encrypted = base64.b64decode(value[len(PREFIX):], validate=True)
        blob_in, _buf = _make_blob(encrypted)
        blob_out = _DATA_BLOB()
        ok = _crypt32.CryptUnprotectData(
            ctypes.byref(blob_in),
            None,
            None,
            None,
            None,
            _CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(blob_out),
        )
        if not ok:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            raw = ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            _kernel32.LocalFree(blob_out.pbData)
        return raw.decode("utf-8")
    except Exception:
        log.error("DPAPI 解密失败，请在设置中重新填写 DeepSeek API Key", exc_info=True)
        return ""
