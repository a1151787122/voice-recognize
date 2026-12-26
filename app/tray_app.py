"""托盘程序：串起热键、录音、云端识别、文本注入与托盘状态。"""

from __future__ import annotations

import ctypes
import logging
import os
import queue
import threading
from ctypes import wintypes

import pystray

from . import __version__, icons
from .asr import AsrError, DeepSeekASR
from .audio import AudioError, Recorder
from .cleanup import cleanup_text
from .config import Config, get_app_home, hotkey_label
from .hotkey import HoldHotkeyListener, is_valid_hotkey
from .injector import copy_to_clipboard, inject_text
from .settings_gui import SettingsWindow

log = logging.getLogger(__name__)

MIN_RECORDING_SECONDS = 0.35


class TrayApp:
    def __init__(
        self,
        config: Config,
        activation_event: int | None = None,
        open_settings_on_start: bool = False,
    ) -> None:
        self.config = config
        self._icon: pystray.Icon | None = None
        self._worker: threading.Thread | None = None
        self._listener: HoldHotkeyListener | None = None
        self._settings = SettingsWindow(self)
        self._recorder = Recorder()
        self._asr = DeepSeekASR()
        self._commands: queue.Queue[str | None] = queue.Queue()
        self._state = "idle"  # idle / recording / transcribing / error
        self._error_detail = ""
        self._paused = False
        self._stopping = False
        self._activation_event = activation_event
        self._open_settings_on_start = open_settings_on_start

    # ---- 启动 ------------------------------------------------------
    def run(self) -> None:
        icon = pystray.Icon(
            "SnapCapture",
            icons.image_for(self._icon_state()),
            self._tooltip(),
            self._build_menu(),
        )
        self._icon = icon
        icon.run(setup=self._setup)

    def _setup(self, icon: pystray.Icon) -> None:
        # pystray 使用自定义 setup 回调时不会自动显示图标，必须显式设置。
        try:
            icon.visible = True
        except Exception:
            log.exception("显示托盘图标失败")
        log.info("SnapCapture %s 启动", __version__)
        self._worker = threading.Thread(
            target=self._worker_main, name="pipeline", daemon=True
        )
        self._worker.start()
        self._refresh()

        self._listener = HoldHotkeyListener(
            hotkey_provider=lambda: self.config.hotkey,
            on_press=self._on_hotkey_press,
            on_release=self._on_hotkey_release,
        )
        try:
            if not is_valid_hotkey(self.config.hotkey):
                raise RuntimeError(f"keyboard 库无法识别热键：{self.config.hotkey}")
            self._listener.start()
        except Exception:
            log.exception("启动全局热键监听失败")
            self._set_state("error", "全局热键不可用，请查看日志")
            self.notify(
                "全局热键启动失败。可查看日志，或尝试以管理员身份运行本程序。"
            )

        if self.config.is_configured():
            # 提前打开麦克风，消除按下热键时约 0.3 秒的设备启动延迟
            self._warm_microphone()
        else:
            timer = threading.Timer(0.8, self._settings.open)
            timer.daemon = True
            timer.start()
            self.notify("首次使用：请在设置中填写 DeepSeek API Key。")

        if self._open_settings_on_start and self.config.is_configured():
            timer = threading.Timer(0.4, self._settings.open)
            timer.daemon = True
            timer.start()

        if self._activation_event:
            threading.Thread(
                target=self._wait_for_activation,
                name="activation",
                daemon=True,
            ).start()

    def _wait_for_activation(self) -> None:
        """等待“再次启动程序”的信号，打开设置窗口。"""
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.WaitForSingleObject.argtypes = (ctypes.c_void_p, wintypes.DWORD)
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        handle = self._activation_event
        if not handle:
            return
        while not self._stopping:
            result = kernel32.WaitForSingleObject(handle, 500)
            if result == 0:  # WAIT_OBJECT_0
                log.info("收到再次启动请求，打开设置窗口")
                try:
                    self._settings.open()
                except Exception:
                    log.exception("处理激活请求失败")
            elif result != 258:  # 258 = WAIT_TIMEOUT
                # 句柄被关闭（退出流程）或其他错误
                break

    def _warm_microphone(self) -> None:
        if self._paused or self._stopping:
            return
        try:
            self._recorder.open(self.config.input_device)
        except AudioError as exc:
            log.warning("麦克风预打开失败：%s", exc)
        except Exception:
            log.exception("麦克风预打开失败")

    # ---- 托盘菜单 --------------------------------------------------
    def _build_menu(self) -> pystray.Menu:
        return pystray.Menu(
            pystray.MenuItem(
                lambda item: self._status_text(), None, enabled=False
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("设置…", self._open_settings, default=True),
            pystray.MenuItem(
                "暂停热键",
                self._toggle_pause,
                checked=lambda item: self._paused,
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("打开配置文件夹", self._open_config_dir),
            pystray.MenuItem("查看日志", self._open_log),
            pystray.MenuItem("关于", self._about),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("退出", self._quit),
        )

    def _status_text(self) -> str:
        if not self.config.is_configured():
            return "状态：未配置（打开设置填写凭证）"
        if self._paused:
            return "状态：已暂停热键"
        if self._state == "recording":
            return "状态：录音中，松开热键结束"
        if self._state == "transcribing":
            return "状态：正在识别…"
        if self._state == "error":
            detail = self._error_detail or "未知错误"
            return f"状态：出错 — {detail}"
        return f"状态：就绪 · 按住 {hotkey_label(self.config.hotkey)} 说话"

    def _tooltip(self) -> str:
        return f"SnapCapture · {self._status_text()}"[:127]

    def _icon_state(self) -> str:
        if not self.config.is_configured():
            return "unconfigured"
        if self._paused:
            return "paused"
        if self._state in ("recording", "transcribing", "error"):
            return self._state
        return "idle"

    def _refresh(self) -> None:
        icon = self._icon
        if icon is None:
            return
        try:
            icon.icon = icons.image_for(self._icon_state())
            icon.title = self._tooltip()
        except Exception:
            log.debug("更新托盘图标失败", exc_info=True)
        try:
            icon.update_menu()
        except Exception:
            log.debug("更新托盘菜单失败", exc_info=True)

    # ---- 菜单动作 --------------------------------------------------
    def _open_settings(self, icon=None, item=None) -> None:
        try:
            self._settings.open()
        except Exception:
            log.exception("打开设置窗口失败")

    def _toggle_pause(self, icon=None, item=None) -> None:
        self._paused = not self._paused
        if self._paused:
            if self._recorder.is_recording:
                self._recorder.abort()
                if self._state == "recording":
                    self._set_state("idle")
            # 暂停时释放麦克风，避免一直占用
            self._recorder.close()
        elif self.config.is_configured():
            # 同步预热，确保恢复后立刻按下热键也能完整录音
            self._warm_microphone()
        self._refresh()
        log.info("热键已%s", "暂停" if self._paused else "恢复")

    def _open_config_dir(self, icon=None, item=None) -> None:
        path = get_app_home()
        try:
            path.mkdir(parents=True, exist_ok=True)
            os.startfile(str(path))
        except Exception:
            log.exception("打开配置文件夹失败")
            self.notify(f"无法打开配置文件夹：{path}")

    def _open_log(self, icon=None, item=None) -> None:
        log_path = get_app_home() / "logs" / "app.log"
        try:
            target = log_path if log_path.exists() else log_path.parent
            if target == log_path.parent:
                target.mkdir(parents=True, exist_ok=True)
            os.startfile(str(target))
        except Exception:
            log.exception("打开日志失败")
            self.notify(f"无法打开日志：{log_path}")

    def _about(self, icon=None, item=None) -> None:
        text = (
            f"SnapCapture {__version__}\n"
            "Windows DeepSeek 语音转文字工具\n\n"
            f"按住 {hotkey_label(self.config.hotkey)} 说话，松开后自动转写并输入到当前窗口。\n"
            "右键托盘图标可打开设置、暂停热键或退出。\n\n"
            f"配置目录：{get_app_home()}"
        )
        try:
            ctypes.windll.user32.MessageBoxW(
                None, text, "关于 SnapCapture", 0x40
            )
        except Exception:
            log.exception("显示关于窗口失败")
            self.notify(f"SnapCapture {__version__}")

    def _quit(self, icon=None, item=None) -> None:
        if self._stopping:
            return
        self._stopping = True
        log.info("正在退出…")
        if self._listener is not None:
            try:
                self._listener.stop()
            except Exception:
                log.exception("停止热键监听失败")
        if self._recorder.is_recording:
            self._recorder.abort()
        self._recorder.close()
        self._commands.put(None)
        try:
            self._settings.shutdown()
        except Exception:
            log.exception("关闭设置窗口失败")
        if self._icon is not None:
            try:
                self._icon.stop()
            except Exception:
                log.exception("停止托盘图标失败")

    # ---- 配置 ------------------------------------------------------
    def apply_config(self, config: Config) -> None:
        self.config = config
        self._refresh()
        log.info(
            "配置已应用：热键=%s，输入方式=%s，麦克风=%s",
            config.hotkey,
            config.injection_method,
            config.input_device or "系统默认",
        )
        if not config.is_configured():
            self._recorder.close()
        elif not self._paused and not self._recorder.is_recording:
            # 同步应用新设备，避免保存设置后立即按下热键时丢掉开头
            self._warm_microphone()

    def notify(self, message: str, title: str = "SnapCapture", error: bool = False) -> None:
        message = str(message).strip()
        if not message:
            return
        log.log(logging.ERROR if error else logging.INFO, "通知：%s", message)
        icon = self._icon
        if icon is None:
            return
        try:
            icon.notify(message[:240], title)
        except Exception:
            log.debug("发送系统通知失败", exc_info=True)

    # ---- 状态 ------------------------------------------------------
    def _set_state(self, state: str, detail: str = "") -> None:
        self._state = state
        self._error_detail = detail if state == "error" else ""
        self._refresh()

    def _fail(self, message: str) -> None:
        self._set_state("error", message)
        self.notify(message, error=True)

    # ---- 热键事件（键盘钩子线程） ----------------------------------
    def _on_hotkey_press(self) -> None:
        if self._stopping:
            return
        self._commands.put("press")

    def _on_hotkey_release(self) -> None:
        if self._stopping:
            return
        self._commands.put("release")

    # ---- 后台流水线 ------------------------------------------------
    def _worker_main(self) -> None:
        while True:
            command = self._commands.get()
            if command is None:
                break
            try:
                if command == "press":
                    self._handle_press()
                else:
                    self._handle_release()
            except Exception:
                log.exception("处理热键流程失败")
                self._fail("内部错误，请查看日志")

    def _handle_press(self) -> None:
        if self._stopping or self._paused:
            return
        config = self.config
        if not config.is_configured():
            self.notify("尚未配置 DeepSeek API Key，请在设置中填写。")
            self._settings.open()
            return
        if self._state == "recording":
            return

        try:
            self._recorder.start(config.input_device)
        except AudioError as exc:
            self._fail(str(exc))
            return
        except Exception as exc:
            log.exception("启动录音失败")
            self._fail(f"无法开始录音：{exc}")
            return
        self._set_state("recording")

    def _handle_release(self) -> None:
        was_recording = self._state == "recording"
        data, duration = b"", 0.0
        if self._recorder.is_recording:
            data, duration = self._recorder.stop()
        if not was_recording:
            return

        if duration < MIN_RECORDING_SECONDS:
            log.info("录音过短（%.2f 秒），已忽略", duration)
            self._set_state("idle")
            return

        config = self.config
        self._set_state("transcribing")
        try:
            text = self._asr.transcribe(data, config.deepseek_api_key)
        except AsrError as exc:
            log.error("语音识别失败：%s", exc)
            self._fail(str(exc))
            return
        except Exception as exc:
            log.exception("语音识别发生未预期错误")
            self._fail(f"识别失败：{exc}")
            return

        final_text = cleanup_text(text) if config.cleanup else text.strip()
        if not final_text:
            self._set_state("idle")
            self.notify("没有识别到有效语音。")
            return
        if config.append_space:
            final_text += " "

        log.info("识别完成：%d 个字符（录音 %.2f 秒）", len(final_text), duration)
        try:
            inject_text(
                final_text,
                config.injection_method,
                auto_enter=config.auto_enter,
            )
        except Exception:
            log.exception("文本注入失败")
            try:
                copy_to_clipboard(final_text)
            except Exception:
                log.exception("复制文本到剪贴板失败")
            self._fail("自动输入失败，文本已复制到剪贴板。")
            return

        self._set_state("idle")
