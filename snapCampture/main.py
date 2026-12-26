"""SnapCapture 入口。

用法：
    python main.py           启动托盘程序
    python main.py --check   检查依赖 / 配置 / 热键 / 麦克风
    python main.py --verbose 输出调试日志
"""

from __future__ import annotations

import argparse
import ctypes
import logging
import sys

from app import APP_NAME, __version__
from app.config import Config, get_app_home
from app.logging_setup import setup_logging

log = logging.getLogger(__name__)

_ERROR_ALREADY_EXISTS = 183
_ACTIVATION_EVENT_NAME = "SnapCapture_OpenSettings_Event"


def create_activation_event() -> int | None:
    """创建一个自动重置的命名事件，用于唤醒已运行实例打开设置。"""
    if sys.platform != "win32":
        return None
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateEventW.restype = ctypes.c_void_p
        kernel32.CreateEventW.argtypes = (
            ctypes.c_void_p,
            ctypes.c_bool,
            ctypes.c_bool,
            ctypes.c_wchar_p,
        )
        kernel32.SetEvent.argtypes = (ctypes.c_void_p,)
        kernel32.SetEvent.restype = ctypes.c_bool
        return kernel32.CreateEventW(
            None, False, False, _ACTIVATION_EVENT_NAME
        )
    except Exception:
        log.warning("创建激活事件失败", exc_info=True)
        return None


def signal_activation_event(handle: int | None) -> bool:
    if not handle:
        return False
    try:
        return bool(ctypes.windll.kernel32.SetEvent(handle))
    except Exception:
        log.warning("唤醒已运行实例失败", exc_info=True)
        return False


def configure_console() -> None:
    """避免管道/非 UTF-8 控制台因个别字符（如 ®）导致输出崩溃。"""
    for stream in (sys.stdout, sys.stderr):
        if stream is None or not hasattr(stream, "reconfigure"):
            continue
        try:
            if not stream.isatty():
                stream.reconfigure(encoding="utf-8", errors="replace")
            else:
                stream.reconfigure(errors="replace")
        except Exception:
            pass


def enable_dpi_awareness() -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def show_message(text: str, title: str = APP_NAME, flags: int = 0x40) -> None:
    try:
        ctypes.windll.user32.MessageBoxW(None, text, title, flags)
    except Exception:
        print(text, file=sys.stderr)


def acquire_single_instance() -> tuple[bool, int | None]:
    """创建命名互斥量，防止同时运行多个实例。"""
    if sys.platform != "win32":
        return True, None
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        kernel32.CreateMutexW.argtypes = (
            ctypes.c_void_p,
            ctypes.c_bool,
            ctypes.c_wchar_p,
        )
        kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)
        kernel32.CloseHandle.restype = ctypes.c_bool

        handle = kernel32.CreateMutexW(None, False, "SnapCapture_SingleInstance")
        if not handle:
            return True, None
        if ctypes.get_last_error() == _ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle(handle)
            return False, None
        return True, handle
    except Exception:
        log.warning("创建单实例互斥量失败，继续启动", exc_info=True)
        return True, None


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="SnapCapture",
        description="Windows DeepSeek 语音转文字工具",
    )
    parser.add_argument("--check", action="store_true", help="检查运行环境后退出")
    parser.add_argument(
        "--settings",
        action="store_true",
        help="启动后打开设置窗口（若已有实例在运行，则唤醒它打开设置）",
    )
    parser.add_argument("--verbose", action="store_true", help="输出调试日志")
    parser.add_argument(
        "--version", action="version", version=f"SnapCapture {__version__}"
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    configure_console()
    enable_dpi_awareness()

    home = get_app_home()
    setup_logging(home / "logs" / "app.log", verbose=args.verbose)

    if args.check:
        from app.diagnostics import run_checks

        return run_checks()

    if sys.platform != "win32":
        show_message("SnapCapture 仅支持 Windows 10/11。")
        return 1

    activation_event = create_activation_event()

    allowed, mutex = acquire_single_instance()
    if not allowed:
        # 已有实例在运行：唤醒它打开设置窗口，然后退出
        if signal_activation_event(activation_event):
            log.info("已通知运行中的实例打开设置窗口")
        else:
            show_message("SnapCapture 已经在运行。\n请查看系统托盘（可能隐藏在“^”中）。")
        if activation_event:
            ctypes.windll.kernel32.CloseHandle(activation_event)
        return 0

    try:
        from app.tray_app import TrayApp
    except Exception:
        log.exception("加载程序组件失败")
        show_message(
            "程序组件加载失败，请先安装依赖：\n\n"
            "  pip install -r requirements.txt\n\n"
            f"详情请查看日志：\n{home / 'logs' / 'app.log'}",
            flags=0x10,
        )
        if mutex:
            ctypes.windll.kernel32.CloseHandle(mutex)
        if activation_event:
            ctypes.windll.kernel32.CloseHandle(activation_event)
        return 1

    config = Config.load()
    app = TrayApp(
        config,
        activation_event=activation_event,
        open_settings_on_start=args.settings,
    )
    exit_code = 0
    try:
        app.run()
    except KeyboardInterrupt:
        log.info("收到中断信号，退出")
    except Exception:
        log.exception("程序异常退出")
        show_message(
            f"程序遇到错误，详情请查看日志：\n{home / 'logs' / 'app.log'}",
            flags=0x10,
        )
        exit_code = 1
    finally:
        if mutex:
            try:
                ctypes.windll.kernel32.CloseHandle(mutex)
            except Exception:
                pass
        if activation_event:
            try:
                ctypes.windll.kernel32.CloseHandle(activation_event)
            except Exception:
                pass
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
