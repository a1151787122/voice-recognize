@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [1/4] 创建虚拟环境...
    python -m venv .venv
    if errorlevel 1 goto :error
) else (
    echo [1/4] 使用已有虚拟环境 .venv
)

call ".venv\Scripts\activate.bat"

echo [2/4] 安装依赖...
python -m pip install --upgrade pip >nul
python -m pip install -r requirements.txt pyinstaller
if errorlevel 1 goto :error

echo [3/4] 生成程序图标...
python tools\make_icon.py
if errorlevel 1 goto :error

echo [4/4] 打包 exe...
python -m PyInstaller --noconfirm --clean SnapCapture.spec
if errorlevel 1 goto :error

echo.
echo 构建完成：dist\SnapCapture.exe
exit /b 0

:error
echo.
echo 构建失败，请检查上面的错误信息。
exit /b 1
