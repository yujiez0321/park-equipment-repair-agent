param([string]$Java='')
$ErrorActionPreference = 'Stop'
if (-not $Java) {
    $candidates = @(
        $(if ($env:JAVA_HOME) { Join-Path $env:JAVA_HOME 'bin/java.exe' }),
        'D:/idea/IntelliJ IDEA 2025.3/jbr/bin/java.exe',
        'java'
    ) | Where-Object { $_ }
    foreach ($candidate in $candidates) {
        try {
            $info = (& $candidate -version 2>&1 | Out-String)
            if ($info -match 'version "(\d+)' -and [int]$Matches[1] -ge 21) {
                $Java = $candidate
                break
            }
        } catch { }
    }
    if (-not $Java) { throw 'Java 21 or newer is required. Run start-local.ps1 -Java <path-to-java.exe>.' }
}
Push-Location -LiteralPath $PSScriptRoot
try {
    $jar = 'release/repair-server.jar'
    if (-not (Test-Path -LiteralPath $jar)) { throw 'Missing release/repair-server.jar. See README.md.' }
    Write-Host 'Admin: http://127.0.0.1:8080/admin/'
    Write-Host "Java: $Java"
    & $Java '-Xmx256m' '-jar' $jar '--spring.profiles.active=demo' '--spring.web.resources.static-locations=file:./release/web/'
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}
