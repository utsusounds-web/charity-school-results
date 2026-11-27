# Build CharitySchoolResults_Setup.exe.
# Run on a Windows build machine with Python, PyInstaller, PostgreSQL 18 and Inno Setup 6.
param(
    [string]$Python = "python",
    [string]$PostgresRoot = "C:\Program Files\PostgreSQL\18",
    [switch]$SkipAppBuild,
    [switch]$SkipPostgresCopy
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$payload = Join-Path $root "build\pg"
$isccCandidates = @(
    "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    "C:\Program Files\Inno Setup 6\ISCC.exe",
    (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe")
)
$iscc = $isccCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) {
    throw "Inno Setup 6 is not installed. Install it from https://jrsoftware.org/isdl.php on a build machine with internet access, then run this script again."
}

if (-not $SkipAppBuild) {
    Write-Host "Building the Charity School Results application..."
    & $Python -m PyInstaller (Join-Path $root "build\charityschoolresults.spec") --noconfirm --clean --distpath (Join-Path $root "dist") --workpath (Join-Path $root "build\work") --log-level WARN
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }
}

if (-not $SkipPostgresCopy) {
    Write-Host "Copying the private PostgreSQL runtime..."
    if (-not (Test-Path (Join-Path $PostgresRoot "bin\postgres.exe"))) {
        throw "PostgreSQL was not found at $PostgresRoot. Pass -PostgresRoot to the installed PostgreSQL folder."
    }
    if (Test-Path $payload) { Remove-Item $payload -Recurse -Force }
    New-Item -ItemType Directory -Force -Path $payload | Out-Null
    foreach ($part in @("bin", "lib", "share")) {
        $source = Join-Path $PostgresRoot $part
        if (Test-Path $source) {
            & robocopy $source (Join-Path $payload $part) /E /NFL /NDL /NJH /NJS /NP | Out-Null
            if ($LASTEXITCODE -ge 8) { throw "Could not copy PostgreSQL $part." }
        }
    }
}

# PostgreSQL's Windows build imports the Microsoft Visual C++ runtime, which is
# not part of Windows. Ship the signed redistributable DLLs next to the binaries
# so the server also runs on a computer where the VC++ redistributable was never
# installed. These files are redistributable under the Microsoft license.
Write-Host "Bundling the Microsoft Visual C++ runtime for PostgreSQL..."
if (Test-Path (Join-Path $payload "bin")) {
    foreach ($dll in @("vcruntime140.dll", "vcruntime140_1.dll", "msvcp140.dll")) {
        $target = Join-Path $payload "bin\$dll"
        if (-not (Test-Path $target)) {
            $source = Join-Path $env:SystemRoot "System32\$dll"
            if (-not (Test-Path $source)) {
                throw "$dll was not found in System32. Install the Microsoft Visual C++ 2015-2022 Redistributable (x64) on the build machine and build again."
            }
            Copy-Item $source $target
        }
        $signature = Get-AuthenticodeSignature $target
        if ($signature.Status -ne "Valid") {
            throw "$target is not a validly signed Microsoft binary."
        }
    }
}

Write-Host "Compiling the installer..."
& $iscc (Join-Path $PSScriptRoot "CharitySchoolResults.iss")
if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed." }
Write-Host "Done: $(Join-Path $root 'release\CharitySchoolResults_Setup.exe')"
