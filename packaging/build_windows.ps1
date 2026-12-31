# Build the PocketDesk server EXE (and installer when Inno Setup 6 is present).
[CmdletBinding()]
param(
    [switch]$SkipTests,
    [switch]$SkipInstaller
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Server = Join-Path $Root "server"
$Python = if ($env:POCKETDESK_PYTHON) {
    $env:POCKETDESK_PYTHON
} elseif (Test-Path (Join-Path $Server ".venv\Scripts\python.exe")) {
    Join-Path $Server ".venv\Scripts\python.exe"
} else {
    "python"
}

function Invoke-Native {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [Parameter(ValueFromRemainingArguments = $true)][string[]]$Arguments
    )
    & $FilePath @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Command failed ($LASTEXITCODE): $FilePath $Arguments"
    }
}

if ($Python -eq "python") {
    if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
        throw "Python not found. Create server\.venv and install '.[dev,packaging]' first."
    }
} elseif (-not (Test-Path $Python)) {
    throw "Python not found at $Python. Create server\.venv and install '.[dev,packaging]' first."
}

Push-Location $Server
try {
    $version = (& $Python -c "import tomllib,pathlib; print(tomllib.loads(pathlib.Path('pyproject.toml').read_text(encoding='utf-8'))['project']['version'])").Trim()
    if ($LASTEXITCODE -ne 0) { throw "Could not read the package version." }
    Write-Host "Building PocketDesk $version"

    & $Python -c "import PyInstaller" 2>$null
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller is missing. Run: $Python -m pip install -e '.[dev,packaging]'"
    }

    if (-not $SkipTests) {
        Invoke-Native -FilePath $Python -Arguments @("-m", "ruff", "format", "--check", ".")
        Invoke-Native -FilePath $Python -Arguments @("-m", "ruff", "check", ".")
        Invoke-Native -FilePath $Python -Arguments @("-m", "mypy", "src")
        Invoke-Native -FilePath $Python -Arguments @("-m", "pytest", "-q")
    }
} finally {
    Pop-Location
}

$opusDll = Join-Path $Root "packaging\native\opus.dll"
if (-not (Test-Path $opusDll)) {
    if (Get-Command cmake -ErrorAction SilentlyContinue) {
        & (Join-Path $Root "packaging\build_opus.ps1")
    } else {
        Write-Warning "packaging\native\opus.dll not found and cmake unavailable; building without bundled system audio."
    }
}

$icon = Join-Path $Root "packaging\pocketdesk.ico"
if (-not (Test-Path $icon)) {
    Invoke-Native -FilePath $Python -Arguments @((Join-Path $Root "packaging\make_icon.py"))
}

Push-Location $Root
try {
    Invoke-Native -FilePath $Python -Arguments @(
        "-m", "PyInstaller", "--noconfirm", "--clean", "packaging\pocketdesk.spec"
    )
    $exe = Join-Path $Root "dist\PocketDesk.exe"
    if (-not (Test-Path $exe)) { throw "PyInstaller did not produce $exe" }

    if (-not $SkipInstaller) {
        $isccCandidates = @(
            $env:ISCC,
            (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"),
            (Join-Path ${env:ProgramFiles(x86)} "Inno Setup 6\ISCC.exe"),
            (Join-Path $env:ProgramFiles "Inno Setup 6\ISCC.exe")
        ) | Where-Object { $_ -and (Test-Path $_) }

        $iscc = $isccCandidates | Select-Object -First 1
        if ($iscc) {
            Invoke-Native -FilePath $iscc -Arguments @(
                "/DMyAppVersion=$version", "packaging\pocketdesk.iss"
            )
        } else {
            Write-Warning "Inno Setup 6 not found; built the portable EXE only."
        }
    }

    $artifacts = Get-ChildItem (Join-Path $Root "dist") -Filter "PocketDesk*.exe" |
        Sort-Object Name
    $lines = foreach ($artifact in $artifacts) {
        $hash = (Get-FileHash $artifact.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
        "$hash  $($artifact.Name)"
    }
    $checksumPath = Join-Path $Root "dist\SHA256SUMS.txt"
    [System.IO.File]::WriteAllText(
        $checksumPath,
        (($lines -join "`n") + "`n"),
        [System.Text.Encoding]::ASCII
    )

    Write-Host ""
    Write-Host "Artifacts:"
    $artifacts | ForEach-Object { Write-Host "  $($_.FullName)" }
    Write-Host "  $(Join-Path $Root 'dist\SHA256SUMS.txt')"
} finally {
    Pop-Location
}
