"""`--check` 环境自检：依赖、配置、热键、麦克风。"""

from __future__ import annotations

import sys

from . import __version__
from .config import Config, get_app_home, get_config_path


def _mask(value: str) -> str:
    if not value:
        return "（空）"
    if len(value) <= 6:
        return value[:1] + "***"
    return f"{value[:4]}***{value[-2:]}"


def run_checks() -> int:
    print(f"SnapCapture {__version__} 环境检查")
    print(f"Python: {sys.version.split()[0]}  ({sys.executable})")
    print(f"配置目录: {get_app_home()}")
    print()

    ok = True
    packages = [
        ("requests", "requests"),
        ("sounddevice", "sounddevice"),
        ("keyboard", "keyboard"),
        ("pystray", "pystray"),
        ("PIL", "Pillow"),
        ("pyperclip", "pyperclip"),
        ("tkinter", "tkinter（Python 自带）"),
    ]
    print("依赖检查:")
    for module, package in packages:
        try:
            __import__(module)
            print(f"  [OK]   {package}")
        except Exception as exc:
            ok = False
            print(f"  [缺失] {package}: {exc}")

    print()
    print("配置检查:")
    config_path = get_config_path()
    config = Config.load()
    print(f"  配置文件: {config_path}")
    if config.is_configured():
        print("  状态: 已配置")
        print(f"  DeepSeek API Key: {_mask(config.deepseek_api_key)}")
    else:
        # 首次使用尚未配置 API Key 属于正常状态，不视为环境错误
        print("  状态: 未配置（启动后在设置中填写即可）")
        print("  提示: 托盘菜单 → 设置，填写 DeepSeek API Key 后点击“验证”。")

    print()
    print("热键检查:")
    try:
        from .hotkey import is_valid_hotkey

        if is_valid_hotkey(config.hotkey):
            print(f"  [OK]   {config.hotkey}")
        else:
            ok = False
            print(f"  [无效] keyboard 库无法识别热键：{config.hotkey}")
    except Exception as exc:
        ok = False
        print(f"  [失败] {exc}")

    print()
    print("麦克风检查:")
    try:
        from .audio import list_input_devices

        devices = list_input_devices()
        if devices:
            for name in devices:
                print(f"  - {name}")
        else:
            ok = False
            print("  [警告] 未检测到录音设备")
    except Exception as exc:
        ok = False
        print(f"  [失败] {exc}")

    print()
    if ok:
        print("检查完成：一切就绪。运行 `python main.py` 启动。")
        return 0
    print("检查完成：存在需要处理的问题，请根据上面的提示修复。")
    return 1
