# Install and start the optional PocketDeskHelper secure-desktop service (Admin required).
# Zero network sockets; LocalSystem supervisor + console-session worker over a
# restricted named pipe (\\.\pipe\PocketDeskHelper).
[CmdletBinding()]
param(
    [string]$Python = "",
    [ValidateSet("auto", "demand")][string]$StartMode = "auto"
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

function Assert-TrustedPath([string]$PathToCheck) {
    $resolved = (Resolve-Path -LiteralPath $PathToCheck).Path
    $current = Get-Item -LiteralPath $resolved -Force
    while ($null -ne $current) {
        if ($current.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw "Refusing symlink/junction at $($current.FullName)"
        }
        if ($current -is [IO.FileInfo]) {
            $current = $current.Directory
        } else {
            $current = $current.Parent
        }
    }
    $ownerSid = (Get-Acl -LiteralPath $resolved).GetOwner([Security.Principal.SecurityIdentifier]).Value
    if ($ownerSid -notin @("S-1-5-18", "S-1-5-32-544")) {
        throw "Refusing untrusted path $resolved (owner SID $ownerSid). Install into a SYSTEM/Admin-owned directory."
    }
}

$scriptsDir = Split-Path -Parent $Python
$venvRoot = Split-Path -Parent $scriptsDir
Assert-TrustedPath $Python
Assert-TrustedPath $scriptsDir
Assert-TrustedPath $venvRoot

& $Python -c "import pocketdesk.helper_service, pocketdesk.helper_worker, win32serviceutil, mss" 2>$null
if ($LASTEXITCODE -ne 0) {
    throw "Install server editable first inside $Python (needs pocketdesk, pywin32, mss)."
}

$LogDir = Join-Path $env:ProgramData "PocketDesk-Helper"
if (Test-Path $LogDir) {
    $item = Get-Item -LiteralPath $LogDir -Force
    if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw "Refusing symlink/junction at $LogDir"
    }
    $ownerSid = (Get-Acl -LiteralPath $LogDir).GetOwner([Security.Principal.SecurityIdentifier]).Value
    if ($ownerSid -notin @("S-1-5-18", "S-1-5-32-544")) {
        throw "Refusing $LogDir because owner SID is $ownerSid"
    }
} else {
    New-Item -ItemType Directory -Path $LogDir | Out-Null
}
$icacls = Join-Path $env:SystemRoot "System32\icacls.exe"
& $icacls $LogDir /inheritance:r /grant:r "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-544:(OI)(CI)F" | Out-Null
if ($LASTEXITCODE -ne 0) { throw "Could not secure $LogDir" }

# Place pythonservice.exe plus base Python and pywin32 DLLs in Scripts\ so SCM
# loads python3*.dll under LocalSystem with no PATH changes and the right sys.prefix.
$pyvenvCfg = Join-Path $venvRoot "pyvenv.cfg"
$serviceExe = ""
if (Test-Path $pyvenvCfg) {
    $homeLine = Get-Content -LiteralPath $pyvenvCfg | Where-Object { $_ -match "^home\s*=\s*" } | Select-Object -First 1
    if ($homeLine) {
        $baseHome = ($homeLine -replace "^home\s*=\s*", "").Trim()
        Assert-TrustedPath $baseHome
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

& sc.exe stop PocketDeskHelper 2>$null | Out-Null
$stopDeadline = (Get-Date).AddSeconds(10)
while ((Get-Date) -lt $stopDeadline) {
    $state = (& sc.exe query PocketDeskHelper 2>$null) -join "`n"
    if (-not $state -or $state -match "STOPPED") { break }
    Start-Sleep -Milliseconds 300
}
& $Python -m pocketdesk.helper_service install
if ($LASTEXITCODE -ne 0) { throw "Could not install PocketDeskHelper" }
if ($serviceExe) {
    & sc.exe config PocketDeskHelper binPath= "`"$serviceExe`"" obj= LocalSystem start= $StartMode | Out-Null
} else {
    & sc.exe config PocketDeskHelper obj= LocalSystem start= $StartMode | Out-Null
}
if ($LASTEXITCODE -ne 0) { throw "Could not configure PocketDeskHelper" }
& sc.exe failure PocketDeskHelper reset= 86400 actions= restart/5000/restart/15000/none/0 | Out-Null
& sc.exe start PocketDeskHelper
if ($LASTEXITCODE -ne 0) { throw "Could not start PocketDeskHelper" }

$started = $false
for ($i = 0; $i -lt 10; $i++) {
    $state = (& sc.exe query PocketDeskHelper 2>$null) -join "`n"
    if ($state -match "RUNNING") { $started = $true; break }
    Start-Sleep -Milliseconds 500
}
if (-not $started) { throw "PocketDeskHelper did not reach RUNNING state" }

Write-Host "PocketDeskHelper installed (start=$StartMode) and RUNNING."
Write-Host "Zero network listener; IPC pipe \\.\pipe\PocketDeskHelper (SYSTEM/Admin/console user only)."
Write-Host "Logs: $LogDir\helper_service.log"
