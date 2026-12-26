# Trigger ONE capture + ONE mouse click after a delay (Admin required).
[CmdletBinding()]
param(
    [int]$DelaySeconds = 10,
    [double]$ClickX = 0.5,
    [double]$ClickY = 0.5
)

$ErrorActionPreference = "Stop"
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]$identity
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw "Run this script from an elevated PowerShell window."
}

$ProofDir = Join-Path $env:ProgramData "PocketDesk-Proof"
$TriggerPath = Join-Path $ProofDir "run_once.json"
$ResultPath = Join-Path $ProofDir "proof_result.json"
if (Test-Path $ResultPath) { Remove-Item -LiteralPath $ResultPath -Force }

$payload = @{
    action = "capture_and_click"
    delay_s = $DelaySeconds
    click_x = $ClickX
    click_y = $ClickY
} | ConvertTo-Json -Compress
[IO.File]::WriteAllText($TriggerPath, $payload, [Text.UTF8Encoding]::new($false))

Write-Host "Trigger written. Press Win+L NOW to lock the PC (waiting $DelaySeconds s + capture/click)..."
$deadline = (Get-Date).AddSeconds($DelaySeconds + 35)
while ((Get-Date) -lt $deadline) {
    if (Test-Path $ResultPath) {
        Write-Host "`n=== proof_result.json ==="
        Get-Content -LiteralPath $ResultPath
        exit 0
    }
    Start-Sleep -Milliseconds 500
}
Write-Warning "Timed out waiting for proof_result.json. Check $ProofDir\proof.log and proof_service.log."
exit 1
