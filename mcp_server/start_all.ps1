# 启动 DuckDB MCP 服务 + 公网隧道，并打印 WeKnora 需要填的配置
# 隧道顺序：先试 pinggy（60 分钟过期），不通则自动换 cloudflared 快速隧道（重试直到拿到地址）
$ErrorActionPreference = 'Stop'
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $dir

$py = Join-Path $dir '.venv\Scripts\python.exe'
$cf = Join-Path $dir 'bin\cloudflared.exe'

# 用 Git 自带的 ssh：Windows 自带 OpenSSH 重定向输出时拿不到 pinggy 的地址横幅
$sshCands = @('C:\Program Files\Git\usr\bin\ssh.exe')
$sshCands += (Join-Path $env:LOCALAPPDATA 'Programs\Git\usr\bin\ssh.exe')
$pgBase = Join-Path $env:USERPROFILE '.workbuddy\binaries\PortableGit\versions'
if (Test-Path $pgBase) {
    Get-ChildItem $pgBase -Directory | ForEach-Object { $sshCands += (Join-Path $_.FullName 'usr\bin\ssh.exe') }
}
$ssh = $sshCands | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $ssh) { $ssh = 'ssh' }

function Clear-TunnelLog {
    param([string]$Out, [string]$Err)
    # 直接清空内容（不删除文件，避免某些环境对 Remove-Item 的拦截/文件被占用）
    foreach ($f in @($Out, $Err)) {
        try { [IO.File]::WriteAllText($f, '') } catch { }
    }
}

function Test-Port {
    param([int]$Port)
    try {
        $c = New-Object Net.Sockets.TcpClient
        $c.Connect('127.0.0.1', $Port)
        $c.Close()
        return $true
    } catch { return $false }
}

function Find-Url {
    param([string[]]$Files, [string]$Pattern)
    foreach ($f in $Files) {
        if (Test-Path $f) {
            $m = Select-String -Path $f -Pattern $Pattern -AllMatches | Select-Object -First 1
            if ($m) { return $m.Matches[0].Value }
        }
    }
    return $null
}

# ---------- 1) MCP 服务 ----------
if (-not (Test-Port 8765)) {
    Write-Host '[1/2] 启动 DuckDB MCP 服务 ...'
    Start-Process -FilePath $py -ArgumentList 'server.py' -WorkingDirectory $dir -WindowStyle Minimized
    $ok = $false
    for ($i = 0; $i -lt 30; $i++) {
        Start-Sleep -Milliseconds 500
        if (Test-Port 8765) { $ok = $true; break }
    }
    if (-not $ok) {
        Write-Host '[错误] MCP 服务没有起来，请查看 server.log'
        if (-not $env:MCP_NO_PAUSE) { Read-Host '按回车退出' }
        exit 1
    }
} else {
    Write-Host '[1/2] MCP 服务已在运行（127.0.0.1:8765）'
}

# ---------- 2) 公网隧道 ----------
$log = Join-Path $dir 'tunnel.log'
$err = Join-Path $dir 'tunnel.err.log'
Clear-TunnelLog $log $err

# 先清掉旧的隧道进程，避免多个隧道并存
Get-Process cloudflared -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Get-Process ngrok -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue

$url = $null

# 2a) ngrok 固定域名（推荐）：有 bin\ngrok.exe 且 ngrok_domain.txt 里写了域名时优先用
$ng = Join-Path $dir 'bin\ngrok.exe'
$ngDomainFile = Join-Path $dir 'ngrok_domain.txt'
if ((Test-Path $ng) -and (Test-Path $ngDomainFile)) {
    $dom = (Get-Content $ngDomainFile -Raw).Trim()
    if ($dom) {
        Write-Host "[2/2] 建立公网隧道（ngrok 固定域名 $dom）..."
        # ngrok 免费版不允许走 http/s 代理（会报 ERR_NGROK_9009），启动前清掉代理环境变量
        $env:HTTP_PROXY = $null; $env:HTTPS_PROXY = $null; $env:ALL_PROXY = $null
        $env:http_proxy = $null; $env:https_proxy = $null; $env:all_proxy = $null
        for ($attempt = 1; $attempt -le 3 -and -not $url; $attempt++) {
            if ($attempt -gt 1) { Write-Host "[信息] ngrok 重试 $attempt/3 ..."; Start-Sleep -Seconds 3 }
            $ngp = Start-Process -FilePath $ng -ArgumentList @('http', "--url=https://$dom", '8765', '--log', 'stdout', '--log-format', 'logfmt') -WindowStyle Hidden -RedirectStandardOutput $log -RedirectStandardError $err -PassThru
            for ($i = 0; $i -lt 40; $i++) {
                Start-Sleep -Milliseconds 500
                $url = Find-Url @($log, $err) 'https://[a-z0-9.-]+\.ngrok-free\.(app|dev)'
                if ($url) { break }
                if ($ngp.HasExited) { break }
            }
            if (-not $url) {
                if (-not $ngp.HasExited) { try { $ngp.Kill() } catch {} }
            }
        }
        if (-not $url) {
            Write-Host '[信息] ngrok 没起来（authtoken 没配 / 域名不对 / 网络未就绪），改用备用隧道 ...'
        }
    }
}

# 2b) pinggy（备用）
if (-not $url) {
Write-Host '[2/2] 建立公网隧道（pinggy）...'
$sshArgs = @(
    '-T', '-p', '443',
    '-o', 'StrictHostKeyChecking=no',
    '-o', 'UserKnownHostsFile=/dev/null',
    '-o', 'ServerAliveInterval=30',
    '-o', 'ExitOnForwardFailure=yes',
    '-R0:localhost:8765',
    'a.pinggy.io'
)
$p = Start-Process -FilePath $ssh -ArgumentList $sshArgs -WindowStyle Hidden -RedirectStandardOutput $log -RedirectStandardError $err -PassThru
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Milliseconds 500
    $url = Find-Url @($log, $err) 'https://[a-z0-9-]+\.run\.pinggy-free\.link'
    if ($url) { break }
    if ($p.HasExited) { break }
}
if (-not $url) {
    if (-not $p.HasExited) { try { $p.Kill() } catch {} }
    Write-Host '[信息] pinggy 不通，改用 cloudflared 快速隧道 ...'
    # 2b) cloudflared：429 限流时自动重试
    if (Test-Path $cf) {
        for ($k = 1; $k -le 20 -and -not $url; $k++) {
            Clear-TunnelLog $log $err
            $cp = Start-Process -FilePath $cf -ArgumentList @('tunnel', '--url', 'http://127.0.0.1:8765', '--no-autoupdate') -WindowStyle Hidden -RedirectStandardOutput $log -RedirectStandardError $err -PassThru
            for ($i = 0; $i -lt 25; $i++) {
                Start-Sleep -Milliseconds 700
                $url = Find-Url @($log, $err) 'https://[a-z0-9-]+\.trycloudflare\.com'
                if ($url) { break }
                if ($cp.HasExited) { break }
            }
            if (-not $url) {
                if (-not $cp.HasExited) { try { $cp.Kill() } catch {} }
                Start-Sleep -Seconds 3
            }
        }
    }
}
}

if (-not $url) {
    Write-Host '[错误] 隧道没有拿到公网地址，请查看 tunnel.log / tunnel.err.log'
    if (-not $env:MCP_NO_PAUSE) { Read-Host '按回车退出' }
    exit 1
}

$token = (Get-Content (Join-Path $dir 'token.txt') -Raw).Trim()

Write-Host ''
Write-Host '================ WeKnora MCP 服务配置 ================'
Write-Host "MCP 地址 : $url/mcp"
Write-Host '传输方式 : Streamable HTTP'
Write-Host '认证方式 : API Key / Token，请求头名称 X-API-Key，密钥值填下面 Token'
Write-Host "Token    : $token"
Write-Host '超时     : 建议 120 秒（match_file 处理几十万行要 1 分钟）'
Write-Host '======================================================'
Write-Host ''
Write-Host '说明：'
Write-Host '  - 本窗口可以关，但不要关掉后台的 python 和隧道进程（关掉服务就断）。'
Write-Host '  - pinggy 免费隧道 60 分钟过期；cloudflared 不过期但地址每次重启会变。'
Write-Host '    断了就重新双击 start_all.bat 拿新地址，再回 WeKnora 改 MCP 地址。'
if (-not $env:MCP_NO_PAUSE) { Read-Host '按回车退出本窗口' }
