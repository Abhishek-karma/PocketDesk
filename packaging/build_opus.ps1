# Build a standalone x64 opus.dll (static CRT) from official xiph/opus v1.5.2.
[CmdletBinding()]
param(
    [string]$OutDir = ""
)

$ErrorActionPreference = "Stop"

$Version = "1.5.2"
$TarballUrl = "https://github.com/xiph/opus/releases/download/v$Version/opus-$Version.tar.gz"
$ExpectedSha256 = "65c1d2f78b9f2fb20082c38cbe47c951ad5839345876e46941612ee87f9a7ce1"

if (-not $OutDir) {
    $OutDir = Join-Path $PSScriptRoot "native"
}
if (-not (Get-Command cmake -ErrorAction SilentlyContinue)) {
    throw "cmake not found on PATH. Install CMake + Visual Studio Build Tools to build opus.dll."
}
if (-not (Get-Command tar -ErrorAction SilentlyContinue)) {
    throw "tar not found on PATH."
}

$Work = Join-Path ([IO.Path]::GetTempPath()) ("pocketdesk-opus-" + [Guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $Work -Force | Out-Null
try {
    $Archive = Join-Path $Work "opus-$Version.tar.gz"
    Write-Host "Downloading xiph/opus v$Version..."
    Invoke-WebRequest -Uri $TarballUrl -OutFile $Archive -UseBasicParsing

    $Actual = (Get-FileHash -Path $Archive -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($Actual -ne $ExpectedSha256) {
        throw "SHA-256 mismatch for opus-$Version.tar.gz (got $Actual, expected $ExpectedSha256)"
    }
    Write-Host "SHA-256 verified: $Actual"

    & tar -xf $Archive -C $Work
    if ($LASTEXITCODE -ne 0) { throw "tar extraction failed ($LASTEXITCODE)" }

    $SrcDir = Join-Path $Work "opus-$Version"
    $BuildDir = Join-Path $Work "build"
    & cmake -S $SrcDir -B $BuildDir -A x64 `
        -DCMAKE_POLICY_DEFAULT_CMP0091=NEW `
        -DCMAKE_MSVC_RUNTIME_LIBRARY=MultiThreaded `
        -DBUILD_SHARED_LIBS=ON `
        -DOPUS_BUILD_TESTING=OFF `
        -DOPUS_BUILD_PROGRAMS=OFF
    if ($LASTEXITCODE -ne 0) { throw "cmake configure failed ($LASTEXITCODE)" }

    & cmake --build $BuildDir --config Release --parallel
    if ($LASTEXITCODE -ne 0) { throw "cmake build failed ($LASTEXITCODE)" }

    $Dll = Get-ChildItem -Path $BuildDir -Recurse -Filter "opus.dll" | Select-Object -First 1
    if (-not $Dll) {
        throw "opus.dll was not produced under $BuildDir"
    }

    New-Item -ItemType Directory -Path $OutDir -Force | Out-Null
    $Target = Join-Path $OutDir "opus.dll"
    Copy-Item -LiteralPath $Dll.FullName -Destination $Target -Force
    Write-Host "Built standalone opus.dll: $Target ($((Get-Item $Target).Length) bytes)"
} finally {
    Remove-Item -Path $Work -Recurse -Force -ErrorAction SilentlyContinue
}
