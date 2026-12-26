# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

SnapCapture is a **Windows-only** desktop tool: hold a global hotkey (default right Ctrl) to record microphone audio, release to upload the utterance to the **DeepSeek speech recognition API** (`POST https://api.deepseek.com/v1/tools/asr`, 16-bit PCM WAV, one-shot, max 120 s / 8 MiB), then inject the transcript into the focused window. UI text, comments, logs, and docs are in Chinese; keep new user-facing strings in Chinese. Only Windows 10/11 is supported (`ctypes` Win32 calls, DPAPI, `SendInput`); tests mock the Windows/audio/network boundaries so they run without credentials or a mic.

## Commands

Use the repo-local virtualenv (`.venv\Scripts\python.exe`); no need to activate it.

```bat
:: Setup
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt

:: Run the tray app / environment self-check / open settings in running instance
.venv\Scripts\python.exe main.py
.venv\Scripts\python.exe main.py --check
.venv\Scripts\python.exe main.py --settings
.venv\Scripts\python.exe main.py --verbose

:: Tests are stdlib unittest (no pytest installed); run from repo root
.venv\Scripts\python.exe -m unittest discover -s tests -v

:: Single module / single test
.venv\Scripts\python.exe -m unittest tests.test_cleanup -v
.venv\Scripts\python.exe -m unittest tests.test_config.ConfigTests.test_missing_file_returns_defaults -v

:: Package dist\SnapCapture.exe (venv, deps, icon, PyInstaller)
build.bat
```

Set `SNAPCAPTURE_HOME=<dir>` to redirect config/logs away from `%APPDATA%\SnapCapture` for isolated manual testing.

## Architecture

Pipeline: global keyboard hook → command queue → background worker → recorder → DeepSeek ASR upload → cleanup → clipboard-paste or Unicode `SendInput` injection.

- **`main.py`** — CLI entry. Ensures single instance via named Win32 mutex `SnapCapture_SingleInstance`; a second launch signals named event `SnapCapture_OpenSettings_Event` so the running instance opens settings, then exits. `--check` dispatches to `app/diagnostics.py` before loading the tray/GUI stack. Windows-only check and global DPI awareness happen here.
- **`app/tray_app.py`** — `TrayApp` orchestrates everything. The `keyboard` hook callback thread must not do blocking work, so press/release handlers only enqueue `"press"` / `"release"` onto `_commands`; a single daemon `pipeline` thread (`_worker_main` → `_handle_press` / `_handle_release`) owns the recorder and ASR call. Holds shorter than `MIN_RECORDING_SECONDS` (0.35s) are ignored. Empty/whitespace transcripts notify "没有识别到有效语音" and reset to `idle`; `AsrError` sets error state + notification. On injection failure the text is copied to the clipboard as a fallback. pystray's custom `setup` callback requires explicitly setting `icon.visible = True`. The microphone stream is pre-opened/warmed (and released while paused) to avoid Windows ~0.3s device startup latency.
- **`app/hotkey.py`** — `HoldHotkeyListener` wraps `keyboard.hook`, normalizes key aliases, ignores auto-repeat `down` events, and remembers the pressed key name so changing config mid-hold still releases cleanly. Hotkeys support **single keys or combinations** (`+`-joined canonical form, e.g. `ctrl+shift+space`), captured by the user pressing keys in settings: `key_from_tk_keysym` maps Tkinter keysyms (e.g. `Control_R`, `Alt_L`, `Prior`, `Win_R`, shifted symbols like `exclam`/`at`) to `keyboard` library names; `parse_hotkey`/`format_hotkey`/`normalize_hotkey` canonicalize the string. `HoldHotkeyListener` tracks the set of currently pressed key names: the combo activates once all combo keys are held (order-independent, extra keys and auto-repeat ignored) and releases when any combo key is released. There is no fixed hotkey option list.
- **`app/audio.py`** — `Recorder` keeps a persistent `sounddevice.RawInputStream` (16000 Hz, int16, mono, 100 ms blocks). While idle it stores only the latest `PREROLL_SECONDS` (0.25s); `start()` prepends that preroll so the first syllable isn't lost, and `stop()` returns `(pcm_bytes, held_seconds)` where held time excludes preroll.
- **`app/asr.py`** — DeepSeek client. `DeepSeekASR.transcribe(pcm, api_key)` converts PCM to WAV via `pcm_to_wav` (stdlib `wave`), validates 120s and 8 MiB limits, and POSTs `multipart/form-data` with `file=("audio.wav", wav_bytes, "audio/wav")` and `Authorization: Bearer <api_key>`; parses `{"text": ...}`. HTTP/network failures raise `AsrError(message, status)` with Chinese hints via `_STATUS_HINTS` (400/401/402/403/408/413/429/5xx) and error detail extracted from JSON `error.message` etc. `verify_api_key` checks the key with `GET https://api.deepseek.com/user/balance` (no ASR call); `is_available: false` still means the key is valid. Test seam: `DeepSeekASR(http_post=...)` and `verify_api_key(..., http_get=...)`.
- **`app/cleanup.py`** — conservative regex cleanup (leading fillers after sentence boundaries, inline 嗯/呃, English fillers, CJK spacing). Gated by `Config.cleanup`.
- **`app/injector.py`** — Win32 `SendInput` via ctypes structs. `paste` writes to clipboard, sends Ctrl+V in separate events (some apps check Ctrl state when handling V), and restores the previous plain-text clipboard after 1s; `type` sends UTF-16 code units as `KEYEVENTF_UNICODE`, mapping `\n`/`\t` to Enter/Tab. `auto_enter` appends Enter.
- **`app/config.py`** — `Config` dataclass loaded from/saved to `%APPDATA%\SnapCapture\config.json` (or `SNAPCAPTURE_HOME`). Fields: `deepseek_api_key`, `hotkey` (canonicalized single key or `+`-joined combo via `normalize_hotkey`), `injection_method`, `input_device`, `cleanup`, `append_space`, `auto_enter`. `is_configured()` only requires the API key. `from_dict` clamps invalid injection values to defaults and lowercases hotkey; `save` is atomic (temp file + `os.replace`). `deepseek_api_key` is encrypted with DPAPI (`app/secure.py`, `dpapi:` prefix) on save and decrypted on load; plaintext configs remain accepted. Windows DPAPI failure falls back to plaintext with a warning. `hotkey_label` splits combos on `+`, renders known keys in Chinese, and joins with ` + ` (e.g. `Ctrl + Shift + 空格`).
- **`app/settings_gui.py`** — `SettingsWindow` runs a persistent Tk mainloop in its own daemon thread. Callers use `open()` / `shutdown()`; work is marshalled to the UI thread via `_queue` + `_request`, polled every 100ms by `_poll`. UI is a styled card layout (`clam` ttk theme, white cards on light `#F3F5F9` background, DeepSeek-blue `#4D6BFE` accent): DeepSeek API Key card with show/hide, verify button (calls `verify_api_key` on a worker thread and posts result back via `_queue`), link to the DeepSeek API keys page; hotkey capture button (click, then press a single key or hold a combination while all keys are released to finish — uses an 80ms debounce so auto-repeat is not mistaken for release; `Esc` cancels; `FocusOut` cancels; invalid keys shown as status error); mic + injection method combos; cleanup/append-space/auto-enter checkboxes; save/cancel. On Tk teardown, Tk variables/widgets/images must be cleared **on the UI thread** (`_clear_tk_references`) to avoid `Tcl_AsyncDelete` errors. Saving calls `TrayApp.apply_config`, which updates the hotkey provider (read live) and rewarms the microphone.
- **`app/icons.py`** — tray icons are drawn at runtime with Pillow and cached per state (`idle/recording/transcribing/error/paused/unconfigured`); `tools/make_icon.py` exports `assets/icon.ico` for packaging.
- **`app/diagnostics.py`** — `--check` dependency/config/hotkey/microphone report; unconfigured API key is not treated as an error.
- **`app/logging_setup.py`** — rotating UTF-8 log at `<home>/logs/app.log` (1 MB × 3) plus stderr; quiet third-party loggers.

### Cross-cutting conventions

- Privacy invariant: transcript text and audio are never written to logs or disk — only character counts, durations, and metadata. Don't add logging of raw text or save audio files.
- `TrayApp`/`Config`/`Recorder`/`ASR` are designed for test injection: `tests/test_tray_app.py` replaces `TrayApp._recorder` and `_asr` with fakes and patches `app.tray_app.inject_text`; `tests/test_asr.py` injects fake HTTP responses via `http_post` / `http_get`. Preserve these seams when editing.
- Packaging: `SnapCapture.spec` collects all of `sounddevice`, includes hidden imports `pystray._win32` / `pystray._util.win32`, and builds a single windowed exe (`dist\SnapCapture.exe`). Packaging requires the generated `assets/icon.ico` (checked in, but regenerated by `build.bat`).
- README.md (Chinese) is the authoritative user-facing documentation for DeepSeek setup, config fields, FAQ, and privacy behavior; keep it in sync with behavioral changes.
