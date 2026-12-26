# Install the temporary Step 2 secure-desktop proof service (Admin required).
# Manual start only (start=demand), zero network listener, SYSTEM/Admin ACL only.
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
& $Python -c "import pocketdesk.proof_service, win32serviceutil, mss" 2>$null
if ($LASTEXITCODE -ne 0) {
    throw "Run 'pip install -e server' inside that Python environment first (needs pocketdesk, pywin32, mss)."
}

$ProofDir = Join-Path $env:ProgramData "PocketDesk-Proof"
if (Test-Path $ProofDir) {
    $item = Get-Item -LiteralPath $ProofDir -Force
    if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw "Refusing symlink/junction at $ProofDir"
    }
    $ownerSid = (Get-Acl -LiteralPath $ProofDir).GetOwner([Security.Principal.SecurityIdentifier]).Value
    if ($ownerSid -notin @("S-1-5-18", "S-1-5-32-544")) {
        throw "Refusing $ProofDir because owner SID is $ownerSid"
    }
} else {
    New-Item -ItemType Directory -Path $ProofDir | Out-Null
}

& icacls $ProofDir /inheritance:r /grant:r "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-544:(OI)(CI)F" | Out-Null
if ($LASTEXITCODE -ne 0) { throw "Could not secure $ProofDir" }

# Make sure the proof service uses the venv Python cleanly.
& sc.exe stop PocketDeskHelperProof 2>$null | Out-Null
Start-Sleep -Milliseconds 500
& $Python -m pocketdesk.proof_service install
if ($LASTEXITCODE -ne 0) { throw "Could not install PocketDeskHelperProof" }
& sc.exe config PocketDeskHelperProof obj= LocalSystem start= demand | Out-Null
if ($LASTEXITCODE -ne 0) { throw "Could not configure PocketDeskHelperProof" }
& sc.exe start PocketDeskHelperProof
if ($LASTEXITCODE -ne 0) { throw "Could not start PocketDeskHelperProof" }

Write-Host "PocketDeskHelperProof installed (manual start) and running."
Write-Host "Protected dir: $ProofDir (SYSTEM and Administrators only, inheritance disabled)."
Write-Host "Next: run .\packaging\proof_trigger.ps1 then lock the PC within 10 seconds."
