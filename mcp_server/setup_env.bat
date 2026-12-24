@echo off
setlocal
cd /d "%~dp0"

echo ==================================================
echo   安装 MCP 服务依赖（只需运行一次）
echo ==================================================
echo.

where python >nul 2>nul
if errorlevel 1 goto :nopython

if exist ".venv\Scripts\python.exe" (
    echo [信息] .venv 已存在，跳过创建
) else (
    echo [1/2] 创建虚拟环境 .venv ...
    python -m venv .venv
    if errorlevel 1 goto :fail
)

echo [2/2] 安装依赖 mcp / duckdb / uvicorn ...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto :fail

echo.
echo [完成] 环境已就绪。下一步：双击 start_all.bat
echo.
pause
exit /b 0

:nopython
echo [错误] 未找到 python 命令。
echo        请先安装 Python 3.10+（https://www.python.org/downloads/），安装时勾选 Add to PATH。
echo.
pause
exit /b 1

:fail
echo.
echo [失败] 安装出错，请检查网络或上面的报错。
echo.
pause
exit /b 1
