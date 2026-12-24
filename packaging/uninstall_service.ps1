# Remove the PocketDesk Windows service (admin required).
[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]$identity
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw "Run this script from an elevated PowerShell window."
}

# Stopping the service stops the LocalSystem agent that it launched.
& sc.exe stop PocketDesk 2>$null | Out-Null
Start-Sleep -Milliseconds 500
& sc.exe delete PocketDesk 2>$null | Out-Null
$tokenPath = Join-Path $env:ProgramData "PocketDesk\agent_ipc.token"
if (Test-Path $tokenPath) {
    Remove-Item -Path $tokenPath -Force
}
Write-Host "PocketDesk service removed."
