param(
    [switch]$SkipBackend,
    [switch]$NoBrowser,
    [string]$Java = '',
    [string]$Python = 'python',
    [int]$Port = 8090
)

$ErrorActionPreference = 'Stop'
$AgentRoot = $PSScriptRoot
$ProjectRoot = Split-Path -Parent $AgentRoot

function Test-PortReady([int]$CheckPort) {
    try {
        $client = New-Object System.Net.Sockets.TcpClient
        $iar = $client.BeginConnect('127.0.0.1', $CheckPort, $null, $null)
        $connected = $iar.AsyncWaitHandle.WaitOne(800, $false)
        if ($connected -and $client.Connected) {
            $client.EndConnect($iar)
            $client.Close()
            return $true
        }
        $client.Close()
        return $false
    } catch {
        return $false
    }
}

function Find-Java21([string]$ExplicitJava) {
    if ($ExplicitJava) { return $ExplicitJava }
    $candidates = @(
        $(if ($env:JAVA_HOME) { Join-Path $env:JAVA_HOME 'bin\java.exe' }),
        'D:\idea\IntelliJ IDEA 2025.3\jbr\bin\java.exe',
        'C:\Program Files\JetBrains\PyCharm Community Edition 2025.2.6.1\jbr\bin\java.exe',
        'java'
    ) | Where-Object { $_ }
    $prevPref = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        foreach ($c in $candidates) {
            if ($c -ne 'java' -and -not (Test-Path -LiteralPath $c)) { continue }
            try {
                $ver = (& $c -version 2>&1 | Out-String)
                if ($ver -match 'version "(\d+)' -and [int]$Matches[1] -ge 21) {
                    return $c
                }
            } catch { }
        }
    } finally {
        $ErrorActionPreference = $prevPref
    }
    return $null
}

$backendProc = $null
try {
    if (-not $SkipBackend) {
        if (Test-PortReady 8080) {
            Write-Host '[OK] 8080 Java backend is already running.'
        } else {
            $jarPath = Join-Path $ProjectRoot 'release\repair-server.jar'
            if (-not (Test-Path -LiteralPath $jarPath)) {
                throw "Missing $jarPath. Start 8080 backend manually or pass -SkipBackend."
            }
            $javaBin = Find-Java21 $Java
            if (-not $javaBin) {
                throw 'Java 21+ not found. Pass -Java <path-to-java.exe> or start 8080 backend first and use -SkipBackend.'
            }
            Write-Host "[Start] Launching 8080 Java backend using: $javaBin"
            $backendProc = Start-Process -FilePath $javaBin `
                -ArgumentList '-Xmx256m', '-jar', 'release/repair-server.jar', '--spring.profiles.active=demo', '--spring.web.resources.static-locations=file:./release/web/' `
                -WorkingDirectory $ProjectRoot -PassThru -WindowStyle Minimized

            $ready = $false
            for ($i = 0; $i -lt 40; $i++) {
                Start-Sleep -Milliseconds 500
                if (Test-PortReady 8080) { $ready = $true; break }
            }
            if (-not $ready) {
                throw '8080 backend failed to become ready within 20s.'
            }
            Write-Host '[OK] 8080 Java backend ready (Admin: http://127.0.0.1:8080/admin/)'
        }
    }

    Push-Location -LiteralPath $AgentRoot
    try {
        $env:PYTHONPATH = $AgentRoot
        Write-Host "[Start] Launching AI Agent Web UI at http://127.0.0.1:$Port/"
        Write-Host '[Tip] Keep this window open while using the AI Agent. Press Ctrl+C to stop.'
        if (-not $NoBrowser) {
            Start-Process "http://127.0.0.1:$Port/" | Out-Null
        }
        & $Python -m uvicorn app.main:app --host 127.0.0.1 --port $Port
    } finally {
        Pop-Location
    }
} catch {
    Write-Host ''
    Write-Host "[ERROR] $($_.Exception.Message)" -ForegroundColor Red
    if ($Host.Name -eq 'ConsoleHost') {
        Read-Host 'Press Enter to close'
    }
    exit 1
} finally {
    if ($backendProc) {
        Write-Host "[Stop] Stopping managed 8080 Java backend (PID: $($backendProc.Id))..."
        Stop-Process -Id $backendProc.Id -Force -ErrorAction SilentlyContinue
    }
}
