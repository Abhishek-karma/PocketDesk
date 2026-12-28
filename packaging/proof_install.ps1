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

# When running from a venv, copy pythonservice.exe plus base Python and pywin32
# DLLs into Scripts\ so LocalSystem SCM can load python3*.dll with no PATH setup
# and sys.prefix resolves to the venv root instead of its parent directory.
$scriptsDir = Split-Path -Parent $Python
$venvRoot = Split-Path -Parent $scriptsDir
$pyvenvCfg = Join-Path $venvRoot "pyvenv.cfg"
$serviceExe = ""
if (Test-Path $pyvenvCfg) {
    $homeLine = Get-Content -LiteralPath $pyvenvCfg | Where-Object { $_ -match "^home\s*=\s*" } | Select-Object -First 1
    if ($homeLine) {
        $baseHome = ($homeLine -replace "^home\s*=\s*", "").Trim()
        $venvSvc = Join-Path $venvRoot "pythonservice.exe"
        if (Test-Path $venvSvc) {
            Copy-Item -LiteralPath $venvSvc -Destination $scriptsDir -Force
        }
        foreach ($pattern in @("python*.dll", "vcruntime*.dll")) {
            Get-ChildItem -Path $baseHome -Filter $pattern -ErrorAction SilentlyContinue |
                ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination $scriptsDir -Force }
        }
        $pywin32Sys = Join-Path $venvRoot "Lib\site-packages\pywin32_system32"
        if (Test-Path $pywin32Sys) {
            Get-ChildItem -Path $pywin32Sys -Filter "*.dll" -ErrorAction SilentlyContinue |
                ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination $scriptsDir -Force }
        }
        $candidate = Join-Path $scriptsDir "pythonservice.exe"
        if (Test-Path $candidate) { $serviceExe = $candidate }
    }
}

# Make sure the proof service uses the venv Python cleanly.
& sc.exe stop PocketDeskHelperProof 2>$null | Out-Null
Start-Sleep -Milliseconds 500
& $Python -m pocketdesk.proof_service install
if ($LASTEXITCODE -ne 0) { throw "Could not install PocketDeskHelperProof" }
if ($serviceExe) {
    & sc.exe config PocketDeskHelperProof binPath= "`"$serviceExe`"" obj= LocalSystem start= demand | Out-Null
} else {
    & sc.exe config PocketDeskHelperProof obj= LocalSystem start= demand | Out-Null
}
if ($LASTEXITCODE -ne 0) { throw "Could not configure PocketDeskHelperProof" }
& sc.exe start PocketDeskHelperProof
if ($LASTEXITCODE -ne 0) { throw "Could not start PocketDeskHelperProof" }
$started = $false
for ($i = 0; $i -lt 10; $i++) {
    $state = (& sc.exe query PocketDeskHelperProof 2>$null) -join "`n"
    if ($state -match "RUNNING") { $started = $true; break }
    Start-Sleep -Milliseconds 500
}
if (-not $started) { throw "PocketDeskHelperProof did not reach RUNNING state" }

Write-Host "PocketDeskHelperProof installed (manual start) and running."
Write-Host "Protected dir: $ProofDir (SYSTEM and Administrators only, inheritance disabled)."
Write-Host "Next: run .\packaging\proof_trigger.ps1 then lock the PC within 10 seconds."
