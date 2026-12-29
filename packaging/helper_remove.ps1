# Remove the optional PocketDeskHelper secure-desktop service (Admin required).
[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]$identity
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw "Run this script from an elevated PowerShell window."
}

& sc.exe stop PocketDeskHelper 2>$null | Out-Null
$deadline = (Get-Date).AddSeconds(10)
while ((Get-Date) -lt $deadline) {
    $state = (& sc.exe query PocketDeskHelper 2>$null) -join "`n"
    if (-not $state -or $state -match "STOPPED") { break }
    Start-Sleep -Milliseconds 300
}
& sc.exe delete PocketDeskHelper 2>$null | Out-Null

$LogDir = Join-Path $env:ProgramData "PocketDesk-Helper"
if (Test-Path $LogDir) {
    $item = Get-Item -LiteralPath $LogDir -Force
    if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw "Refusing to recursively remove reparse point at $LogDir"
    }
    $nestedLinks = Get-ChildItem -LiteralPath $LogDir -Recurse -Force -ErrorAction SilentlyContinue |
        Where-Object { $_.Attributes -band [IO.FileAttributes]::ReparsePoint }
    if ($nestedLinks) {
        throw "Refusing to recursively remove $LogDir because it contains a reparse point"
    }
    Remove-Item -LiteralPath $LogDir -Recurse -Force
}

Write-Host "PocketDeskHelper service and $LogDir removed."
