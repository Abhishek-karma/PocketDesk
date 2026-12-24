# Install PocketDesk as a Windows service (admin required).
# The service runs as LocalSystem, creates the ACL-restricted agent IPC pipe,
# and launches the interactive agent in the active console session itself.
[CmdletBinding()]
param(
    [string]$Python = ""
)

$ErrorActionPreference = "Stop"
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]$identity
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw "Run this script from an elevated PowerShell window."
}
$Root = Split-Path -Parent $PSScriptRoot
$Server = Join-Path $Root "server"
if (-not $Python) {
    $Python = Join-Path $Server ".venv\Scripts\python.exe"
}
if (-not (Test-Path $Python)) {
    throw "Python not found at $Python"
}

# Shared IPC state: only LocalSystem and Administrators can read the token or
# change the folder. The named pipe has the same DACL.
$ProgramDataDir = Join-Path $env:ProgramData "PocketDesk"
New-Item -ItemType Directory -Path $ProgramDataDir -Force | Out-Null
& icacls $ProgramDataDir /inheritance:r /grant:r "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-544:(OI)(CI)F" | Out-Null
if ($LASTEXITCODE -ne 0) { throw "Could not secure $ProgramDataDir" }

& sc.exe stop PocketDesk 2>$null | Out-Null
Start-Sleep -Milliseconds 500
& $Python -m pocketdesk.windows_service install
if ($LASTEXITCODE -ne 0) { throw "Could not install the PocketDesk service" }
& sc.exe config PocketDesk obj= LocalSystem start= auto | Out-Null
if ($LASTEXITCODE -ne 0) { throw "Could not configure the PocketDesk service account" }
& sc.exe description PocketDesk "PocketDesk unattended access service." | Out-Null
& sc.exe failure PocketDesk reset= 86400 actions= restart/5000/restart/10000/restart/30000 | Out-Null
& sc.exe start PocketDesk
if ($LASTEXITCODE -ne 0) { throw "Could not start the PocketDesk service" }
Write-Host "PocketDesk service installed and started."
Write-Host "The service launches the interactive agent in the active console session."
