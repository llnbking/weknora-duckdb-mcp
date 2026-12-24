@echo off
setlocal
cd /d "%~dp0"

echo ==================================================
echo   重建大表 big：读取 data 目录下所有 CSV
echo ==================================================
echo.

where duckdb >nul 2>nul
if errorlevel 1 goto :no_duckdb

if not exist "data" goto :no_data
dir /b "data\*.csv" >nul 2>nul
if errorlevel 1 goto :no_csv

if exist "match.duckdb" (
    echo [提示] 将重建 match.duckdb 里的 big 表，约需 1 分钟...
) else (
    echo [提示] 首次导入，约需 1 分钟...
)
echo.

duckdb "match.duckdb" -c ".mode line" -c ".read import_big.sql"
if errorlevel 1 goto :failed

echo.
echo [完成] big 表已按 data 目录下的 CSV 重建。
echo        如果 MCP 服务正在运行，不用重启，下次查询即生效。
echo.
pause
exit /b 0

:no_duckdb
echo [错误] 未找到 duckdb 命令，请先安装 DuckDB CLI 并加入 PATH。
pause
exit /b 1

:no_data
echo [错误] 当前目录缺少 data 文件夹。
pause
exit /b 1

:no_csv
echo [错误] data 文件夹里没有 .csv 文件。
pause
exit /b 1

:failed
echo.
echo [失败] 导入出错，旧的 big 表已回滚保留。请向上翻看错误信息。
echo        常见原因：CSV 不是 UTF-8 编码，或列数与 dongwang/qianhe 不一致。
echo        编码问题：把 import_big.sql 里的 encoding 改成 'gbk' 后重试。
echo.
pause
exit /b 1
