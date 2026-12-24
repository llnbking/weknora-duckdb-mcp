# 把 tables\ 目录下的 xlsx / csv 各自导入为 match.duckdb 里的一张表（任意列结构）
# 用法：双击 import_tables.bat；或：powershell -ExecutionPolicy Bypass -File import_tables.ps1
$ErrorActionPreference = 'Continue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root
$dir = Join-Path $root 'tables'
$db  = Join-Path $root 'match.duckdb'

if (-not (Get-Command duckdb -ErrorAction SilentlyContinue)) {
    Write-Host '[错误] 未找到 duckdb 命令，请先安装 DuckDB CLI 并加入 PATH。'
    exit 1
}
if (-not (Test-Path -LiteralPath $dir)) {
    Write-Host "[错误] 缺少 tables 目录：$dir"
    exit 1
}

function Get-TableName([string]$stem) {
    $n = $stem.Trim().ToLower()
    $n = [regex]::Replace($n, '[^\p{L}\p{N}_]+', '_').Trim('_')
    if (-not $n) { $n = 't' }
    if ($n -match '^[0-9]') { $n = 't_' + $n }
    return $n
}

# 元数据表：记录每张业务表来自哪个文件
& duckdb $db -c "CREATE TABLE IF NOT EXISTS table_meta (table_name VARCHAR, source_file VARCHAR, rows BIGINT, imported_at VARCHAR);" | Out-Null

# 读取已导入记录
$meta = @()
$lines = & duckdb $db -noheader -list -c "SELECT table_name || '|' || source_file FROM table_meta;"
if ($LASTEXITCODE -eq 0 -and $lines) {
    foreach ($ln in @($lines)) {
        if ($ln -match '\|') {
            $p = $ln.Split('|', 2)
            $meta += [pscustomobject]@{ Table = $p[0]; File = $p[1] }
        }
    }
}

$files = @(Get-ChildItem -LiteralPath $dir -File |
    Where-Object { ($_.Extension -in '.xlsx', '.csv') -and (-not $_.Name.StartsWith('~$')) } |
    Sort-Object Name)

Write-Host '=================================================='
Write-Host '  导入业务表：tables\*.xlsx / *.csv  ->  match.duckdb'
Write-Host '=================================================='
Write-Host ''

$seenNames = @{}
$used = @{}
$ok = 0
$fail = 0

foreach ($f in $files) {
    $base = Get-TableName $f.BaseName
    $name = $base
    $i = 2
    while ($used.ContainsKey($name.ToLower()) -or $name -eq 'big' -or $name -eq 'table_meta') {
        $name = "${base}_$i"
        $i++
    }
    $used[$name.ToLower()] = $true
    $seenNames[$f.Name] = $true

    $path = $f.FullName.Replace('\', '/').Replace("'", "''")
    $reader = if ($f.Extension -eq '.csv') {
        "read_csv('$path', header = true)"
    } else {
        "read_xlsx('$path', header = true)"
    }

    Write-Host "[导入] $($f.Name)  ->  表 $name"
    & duckdb $db -c "CREATE OR REPLACE TABLE `"$name`" AS SELECT * FROM $reader;"
    if ($LASTEXITCODE -ne 0) {
        Write-Host '        [失败] 看上面的报错；跳过这个文件'
        $fail++
        continue
    }

    $cnt = ((& duckdb $db -noheader -list -c "SELECT count(*) FROM `"$name`";") -join '').Trim()
    $sf = $f.Name.Replace("'", "''")
    $now = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
    & duckdb $db -c "DELETE FROM table_meta WHERE table_name = '$name'; INSERT INTO table_meta VALUES ('$name', '$sf', $cnt, '$now');" | Out-Null
    Write-Host "        行数: $cnt"
    $ok++
}

# 清理来源文件已不在 tables\ 的旧表
foreach ($m in $meta) {
    if (-not $seenNames.ContainsKey($m.File)) {
        & duckdb $db -c "DROP TABLE IF EXISTS `"$($m.Table)`"; DELETE FROM table_meta WHERE table_name = '$($m.Table)';" | Out-Null
        Write-Host "[移除] 表 $($m.Table)（来源文件 $($m.File) 已不在 tables\）"
    }
}

Write-Host ''
Write-Host '---------------- 当前已导入的业务表 ----------------'
& duckdb $db -c "SELECT table_name AS 表名, rows AS 行数, source_file AS 来源文件 FROM table_meta ORDER BY table_name;"
Write-Host ''
Write-Host "[完成] 成功 $ok 个，失败 $fail 个。MCP 服务不用重启，下次查询即生效。"
if ($fail -gt 0) { exit 1 }
exit 0
