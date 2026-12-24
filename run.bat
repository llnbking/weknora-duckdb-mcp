@echo off
setlocal
cd /d "%~dp0"

echo ==================================================
echo   序列号匹配  search.xlsx  与  dongwang / qianhe
echo ==================================================
echo.

rem ===== 0. 环境与文件检查 =====
where duckdb >nul 2>nul
if errorlevel 1 goto :no_duckdb

set "MISSING="
if not exist "data\dongwang.csv" set "MISSING=dongwang.csv"
if not exist "data\qianhe.csv"   set "MISSING=qianhe.csv"
if not exist "search.xlsx"    set "MISSING=search.xlsx"
if defined MISSING goto :no_file

rem ===== 1. 自动探测 CSV 编码（UTF-8 / GBK） =====
call :detect_enc "data\dongwang.csv" CSV_ENC_DW
call :detect_enc "data\qianhe.csv"   CSV_ENC_QH
echo [信息] data\dongwang.csv 编码: %CSV_ENC_DW%
echo [信息] data\qianhe.csv   编码: %CSV_ENC_QH%
echo.

rem ===== 2. 执行匹配 =====
if exist "match.duckdb" (
    echo [信息] 已存在 match.duckdb，本次跳过导入，直接匹配...
) else (
    echo [信息] 首次运行，正在导入两个大表并建索引，约需 1 分钟，请等待...
)
echo.

duckdb "match.duckdb" -c ".mode line" -c ".read match.sql"
if errorlevel 1 goto :run_failed

rem ===== 3. 收尾 =====
echo.
if exist "结果.xlsx" (
    echo [完成] 结果文件: %~dp0结果.xlsx
) else (
    echo [警告] 未生成 结果.xlsx，请检查上面的输出。
)
echo.
pause
exit /b 0

:no_duckdb
echo [错误] 未找到 duckdb 命令。
echo        请先安装 DuckDB CLI，并把 duckdb.exe 所在目录加入 PATH。
echo.
pause
exit /b 1

:no_file
echo [错误] 当前目录缺少文件: %MISSING%
echo        目录: %~dp0
echo.
pause
exit /b 1

:run_failed
echo.
echo [失败] 执行出错，请向上翻看错误信息。
echo        若是首次导入中途中断，删掉 match.duckdb 后重跑即可。
echo.
pause
exit /b 1

rem ===== 子程序: 探测文件编码，结果写入 %2 =====
rem 读文件前 256KB，用严格 UTF-8 解码；成功为 utf-8，抛异常按 gbk 处理
:detect_enc
set "%~2=utf-8"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$p='%~dp0%~1'; try { $fs=[System.IO.File]::OpenRead($p); $buf=New-Object byte[] 262144; $n=$fs.Read($buf,0,$buf.Length); $fs.Close(); while ($n -gt 0 -and $buf[$n-1] -ge 128 -and $buf[$n-1] -le 191) { $n-- }; $null=(New-Object System.Text.UTF8Encoding($false,$true)).GetString($buf,0,$n); 'utf-8' } catch { 'gbk' }" > "%~dp0_enc.tmp" 2>nul
set /p "%~2=" < "%~dp0_enc.tmp"
if not defined %~2 set "%~2=utf-8"
del "%~dp0_enc.tmp" >nul 2>nul
goto :eof
