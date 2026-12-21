# Install PocketDesk as a Windows service (admin required).
[CmdletBinding()]
param(
    [string]$Python = ""
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Server = Join-Path $Root "server"
if (-not $Python) {
    $Python = Join-Path $Server ".venv\\Scripts\\python.exe"
}
if (-not (Test-Path $Python)) {
    throw "Python not found at $Python"
}

$binPath = "`"$Python`" -m pocketdesk.windows_service"
sc.exe create PocketDesk binPath= $binPath start= auto
sc.exe description PocketDesk "PocketDesk unattended access service."
sc.exe start PocketDesk
Write-Host "PocketDesk service installed and started."
