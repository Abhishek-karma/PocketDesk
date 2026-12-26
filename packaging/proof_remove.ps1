# Fully remove the temporary Step 2 proof service and data (Admin required).
[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]$identity
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw "Run this script from an elevated PowerShell window."
}

& sc.exe stop PocketDeskHelperProof 2>$null | Out-Null
$deadline = (Get-Date).AddSeconds(10)
while ((Get-Date) -lt $deadline) {
    $state = (& sc.exe query PocketDeskHelperProof 2>$null) -join "`n"
    if (-not $state -or $state -match "STOPPED") { break }
    Start-Sleep -Milliseconds 300
}
& sc.exe delete PocketDeskHelperProof 2>$null | Out-Null

$ProofDir = Join-Path $env:ProgramData "PocketDesk-Proof"
if (Test-Path $ProofDir) {
    $item = Get-Item -LiteralPath $ProofDir -Force
    if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw "Refusing to recursively remove reparse point at $ProofDir"
    }
    Remove-Item -LiteralPath $ProofDir -Recurse -Force
}

Write-Host "PocketDeskHelperProof service and $ProofDir removed."
