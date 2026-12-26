# SnapCapture · Windows DeepSeek 语音转文字

按住热键说话，松开后自动调用 **DeepSeek 语音识别 API**（`POST /v1/tools/asr`），把转写文本输入到当前焦点窗口的光标处。

> 默认热键：**右 Ctrl**。按住开始录音，松开立即识别并上屏。

---

## 功能特性

- **全局按住说话**：底层键盘钩子监听热键，松开即结束录音；自动重复按键会被忽略。
- **按下即录**：麦克风音频流常驻，并保留最近 0.25 秒预录，避免 Windows 约 300ms 的设备启动延迟吞掉第一个字。
- **DeepSeek 云端识别**：松开热键后把音频封装为 **16000 Hz / 16 bit / 单声道 PCM WAV**，整段上传至 DeepSeek `v1/tools/asr` 接口，单次最长 120 秒。
- **自动上屏**：识别完成后把文字注入当前窗口，支持两种方式：
  - 剪贴板粘贴（默认，兼容中文输入法，并会尽量恢复原剪贴板）；
  - 模拟 Unicode 键入（不占用剪贴板，个别程序可能不接收）。
- **文本清理（可关闭）**：本地保守地清理句首语气词、行内「嗯 / 呃」和多余空格。
- **托盘常驻**：显示就绪 / 录音中 / 识别中 / 出错 / 暂停状态；菜单可打开设置、暂停热键、查看日志、退出。
- **设置窗口**：简洁的卡片式界面，配置 DeepSeek API Key、按住说话按键（支持单键或组合键，直接按键录入）、麦克风、输入方式，并可一键验证 API Key。
- **凭证保护**：DeepSeek API Key 使用 Windows DPAPI 按当前用户加密后保存。
- **单实例运行、滚动日志、环境自检**。

---

## 工作流程

```
键盘钩子(按住/松开)
      │
      ▼
sounddevice 录音  ──►  16 kHz / 16 bit / 单声道 PCM
      │
      ▼
PCM 封装为 WAV  ──►  POST https://api.deepseek.com/v1/tools/asr
      │               Authorization: Bearer <DeepSeek API Key>
      ▼
{"text": "..."}  ──►  文本清理  ──►  SendInput（Ctrl+V 或 Unicode）  ──►  当前焦点窗口
```

---

## 环境要求

- Windows 10 / 11（本项目仅支持 Windows）
- Python 3.10 及以上（开发与测试使用 Python 3.13）
- 可用的麦克风
- 可用的 DeepSeek API Key

---

## 快速开始

```bat
cd D:\project\snapCampture
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

:: 自检：依赖、配置、热键、麦克风
python main.py --check

:: 启动托盘程序
python main.py

:: 打开设置窗口（若程序已在运行，会唤醒已有实例打开设置）
python main.py --settings
```

PowerShell 中激活虚拟环境请使用：

```powershell
.venv\Scripts\Activate.ps1
```

也可以直接使用虚拟环境里的解释器，不必激活：

```bat
.venv\Scripts\python.exe main.py
```

**首次启动**会自动弹出设置窗口；托盘图标可能位于任务栏右下角的「^」隐藏区域中。

如果托盘图标被 Windows 隐藏或不方便点击，可以再次运行程序并加上 `--settings`：若已有实例在运行，它会直接唤醒那个实例并弹出设置窗口，不会重复启动。

```bat
dist\SnapCapture.exe --settings
:: 或者
.venv\Scripts\python.exe main.py --settings
```

---

## DeepSeek 准备

1. **获取 API Key**
   登录 [DeepSeek 开放平台](https://platform.deepseek.com/)，在 [API Keys 页面](https://platform.deepseek.com/api_keys) 创建一个 API Key 并妥善保存。
2. **确认账户余额**
   语音识别按音频时长计费（精确到秒），请确保账户有可用余额或额度。
3. **在 SnapCapture 中配置**
   打开「设置」，将 API Key 填入输入框，点击 **验证**；显示「验证成功」后点击 **保存**。

> 接口说明：整段音频一次上传、一次返回，支持自动识别语种（中文、英语、粤语、日语、韩语等 20 多种），单次音频最长 **120 秒**、文件最大 **8 MiB**；格式要求为 16 位 PCM WAV 或 Ogg Opus，本工具统一上传 16 kHz 单声道 16 位 PCM WAV。

---

## 使用说明

- **录音**：按住热键（默认 `右 Ctrl`），对着麦克风说话，说完松开。
- **自定义热键**：在「设置 → 按键与输入 → 按住说话按键」中点击热键框，然后直接按下你想使用的按键或组合键（例如 `Ctrl + Shift + Space`、`Alt + F8`，也支持 `右 Shift`、`F8`、`Caps Lock` 等单键）；松开所有按键即完成录入，按 `Esc` 取消。
- **组合键行为**：所有组合键同时按住时开始录音，松开其中任意一个按键即结束录音并开始识别。
- **上屏**：识别完成后，文字直接出现在按下热键前光标所在的程序里。
- **太短的录音会被忽略**：少于 0.35 秒的按键不会触发识别。
- **最长 120 秒**：单次按住录音超过 120 秒时，识别会提示超时过长，请缩短单次说话时长。
- **托盘菜单**（右键图标）：
  - 状态（就绪 / 录音中 / 识别中 / 出错 / 暂停）
  - 设置…
  - 暂停热键（菜单项前会出现勾选标记，暂停时会释放麦克风）
  - 打开配置文件夹 / 查看日志 / 关于 / 退出
- 左键单击托盘图标会打开设置（默认菜单项）。
- 程序运行期间麦克风保持打开以保证「按下即录」；暂停热键或退出程序会释放麦克风。

### 设置项

| 项目 | 说明 |
| --- | --- |
| DeepSeek API Key | 访问密钥，使用 DPAPI 加密保存，可点击「显示」查看 |
| 按住说话按键 | 点击后按下单键或组合键录入（默认右 Ctrl），松开完成、Esc 取消 |
| 麦克风 | 系统默认，或选择指定输入设备 |
| 文本输入方式 | 剪贴板粘贴（推荐）/ 模拟键盘键入 |
| 自动清理语气词 | 本地清理开关 |
| 末尾追加空格 | 适合英文输入场景 |
| 识别后自动回车 | 适合聊天窗口等场景 |

---

## 配置文件与日志

默认位置（`%APPDATA%` 即 `C:\Users\<用户名>\AppData\Roaming`）：

```
%APPDATA%\SnapCapture\config.json
%APPDATA%\SnapCapture\logs\app.log
```

也可以设置环境变量 `SNAPCAPTURE_HOME` 指定独立目录（便于测试或便携使用）：

```bat
set SNAPCAPTURE_HOME=D:\snapcapture-data
.venv\Scripts\python.exe main.py
```

### 配置字段

| 字段 | 默认值 | 说明 |
| --- | --- | --- |
| `deepseek_api_key` | 空 | DeepSeek API Key（保存后以 `dpapi:` 开头） |
| `hotkey` | `right ctrl` | 按住说话键（单键或 `+` 连接的组合键，如 `ctrl+shift+space`） |
| `injection_method` | `paste` | `paste` 或 `type` |
| `input_device` | 空 | 空表示系统默认麦克风，否则为设备名称 |
| `cleanup` | `true` | 是否启用本地文本清理 |
| `append_space` | `false` | 是否在文本末尾追加空格 |
| `auto_enter` | `false` | 是否在输入后发送回车 |

> 你也可以手工把明文 API Key 写入 `deepseek_api_key`；程序能正常读取，下次通过设置保存时会自动加密。

---

## 打包为 exe

```bat
build.bat
```

脚本会创建/复用 `.venv`、安装依赖与 PyInstaller、生成 `assets/icon.ico`，最终输出：

```
dist\SnapCapture.exe
```

双击即可运行（无控制台窗口）。注意：

- 未签名的 exe 可能触发 SmartScreen 提示，属于正常现象；
- exe 首次启动同样需要配置 DeepSeek API Key；
- 若目标程序以管理员身份运行，exe 也需要右键「以管理员身份运行」，否则无法接收模拟按键。

`--check` 诊断需要控制台，建议在开发环境用 Python 运行：

```bat
.venv\Scripts\python.exe main.py --check
```

---

## 目录结构

```
snapCampture/
├─ main.py                 # 入口：单实例、日志、启动托盘
├─ app/
│  ├─ config.py            # 配置模型与读写
│  ├─ secure.py            # Windows DPAPI 加密
│  ├─ hotkey.py            # 全局按住热键、按键名转换
│  ├─ audio.py             # 16k/16bit/单声道录音
│  ├─ asr.py               # DeepSeek ASR 客户端（WAV 封装、上传、验证）
│  ├─ cleanup.py           # 语气词/空格清理
│  ├─ injector.py          # 剪贴板粘贴 / Unicode 键入
│  ├─ icons.py             # 托盘图标绘制
│  ├─ settings_gui.py      # Tkinter 设置窗口
│  ├─ tray_app.py          # 托盘与业务流水线
│  ├─ diagnostics.py       # --check 自检
│  └─ logging_setup.py     # 滚动日志
├─ tests/                  # unittest 单元测试
├─ tools/make_icon.py      # 生成 exe 图标
├─ SnapCapture.spec        # PyInstaller 配置
├─ build.bat               # 一键打包
├─ requirements.txt
└─ 需求.txt
```

---

## 运行测试

```bat
.venv\Scripts\python.exe -m unittest discover -s tests -v
```

测试覆盖：

- 文本清理规则（语气词、空格、标点）；
- DeepSeek ASR：WAV 封装、multipart 上传与鉴权头、错误码映射、超长音频拦截；
- API Key 验证接口；
- 配置读写、DPAPI 密文保存、非法配置回退、热键显示名；
- 热键监听与 Tkinter 按键名映射；
- 托盘业务流水线（录音过短、空结果、识别失败、注入失败等）。

---

## 常见问题

**托盘图标找不到？**
Windows 11 默认隐藏部分托盘图标，点击任务栏右下角的「^」查看，或在「任务栏设置 → 其他系统托盘图标」中把 SnapCapture（用源码运行时可能显示为 Python）设为常驻显示。也可以直接再次运行程序并加 `--settings`，已有实例会弹出设置窗口。重复启动不会产生第二个托盘图标，而是唤醒已运行实例。

**按住热键没反应？**
- 确认托盘菜单里的「暂停热键」没有被勾选；
- 某些安全软件会拦截低级键盘钩子，可尝试以管理员身份运行；
- 在设置中点击热键区域重新按下按键或组合键；运行 `--check` 可确认当前热键是否被 `keyboard` 库识别；
- 组合键需要同时按住所有按键才会开始录音，松开任意一个组合键即结束；按住时再按其他键可能触发系统快捷键。

**识别成功但没有输入到目标窗口？**
- 目标程序以管理员身份运行时，本工具也必须以管理员身份运行；
- 部分全屏游戏 / 远程桌面 / 虚拟机可能拦截 `SendInput`；
- 在设置中切换「文本输入方式」再试；
- 注入失败时文本会自动复制到剪贴板，可手动 `Ctrl+V`。

**报错「API Key 无效或已过期」「余额不足」「并发超限」怎么办？**
- 在设置中重新填写 API Key 并点击「验证」；
- 确认 DeepSeek 账户有可用余额；
- 429 表示同时进行的请求过多或触发限速，稍后重试即可；
- 400 / 413 / 504 分别对应音频格式错误、文件过大（>8 MiB）、识别超时。

**提示「没有识别到有效语音」？**
可能是麦克风静音、音量过低、录音太短，或麦克风被其他程序独占。运行 `--check` 查看设备列表。

**提示录音超过 120 秒？**
DeepSeek 语音识别单次请求最长支持 120 秒音频，请缩短单次按住说话的时长，分多次输入。

**为什么程序运行时麦克风一直显示被占用？**
为了保证按下热键立刻开始录音、不丢第一个字，程序会保持音频流常开。空闲时内存中只保留最近 0.25 秒预录（用于衔接起音），不会上传或写盘；按住热键期间的数据才会发送到 DeepSeek。若在意麦克风占用，可通过托盘菜单「暂停热键」或退出程序释放。

**网络代理/公司网络连不上？**
需要能访问 `api.deepseek.com` 的 443 端口（HTTPS）。

---

## 隐私与安全

- 麦克风音频流在程序运行期间保持打开以便「按下即录」。空闲时仅保留最近 0.25 秒预录在内存中；只有按住热键产生的音频（含这段用于衔接起音的预录）会封装为 WAV 并通过 HTTPS 上传到 DeepSeek 进行识别，不会在本地保存音频文件，也不会在空闲时上传。
- 转写文本只用于注入当前窗口，不写入日志、不做持久化（日志仅记录字符数、耗时等元信息）。
- DeepSeek API Key 使用 Windows DPAPI 加密，只能由同一 Windows 用户在同一台机器上解密；请勿分享 `config.json`。
- 所有网络请求通过 HTTPS 发送，并校验证书。

---

## 参考文档

- [DeepSeek API · 语音识别指南](https://api-docs.deepseek.com/zh-cn/guides/asr/)
- [DeepSeek API · 语音识别接口](https://api-docs.deepseek.com/zh-cn/api/asr/)
- [DeepSeek 开放平台 · API Keys](https://platform.deepseek.com/api_keys)
- [keyboard 库](https://github.com/boppreh/keyboard) · [sounddevice](https://python-sounddevice.readthedocs.io/) · [pystray](https://github.com/moses-palmer/pystray)
