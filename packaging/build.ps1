# Builds dist\Peephole-Setup-<version>.exe. Run from anywhere: powershell -File packaging\build.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

function Check($what) { if ($LASTEXITCODE -ne 0) { throw "$what failed (exit $LASTEXITCODE)" } }

$version = (Select-String -Path pyproject.toml -Pattern '^version\s*=\s*"([^"]+)"').Matches[0].Groups[1].Value

uv sync; Check "uv sync"
uv run python packaging\make_icon.py; Check "make_icon"
uv run pyinstaller --noconfirm --clean packaging\peephole.spec; Check "pyinstaller"

# cloudflared (Apache-2.0), cached in build\cloudflared
$cf = Join-Path $root "build\cloudflared"
New-Item -ItemType Directory -Force $cf | Out-Null
$base = "https://github.com/cloudflare/cloudflared"
if (-not (Test-Path "$cf\cloudflared.exe")) {
    Invoke-WebRequest "$base/releases/latest/download/cloudflared-windows-amd64.exe" -OutFile "$cf\cloudflared.exe"
}
if (-not (Test-Path "$cf\LICENSE")) {
    Invoke-WebRequest "https://raw.githubusercontent.com/cloudflare/cloudflared/master/LICENSE" -OutFile "$cf\LICENSE"
}

$iscc = @(
    (Get-Command ISCC.exe -ErrorAction SilentlyContinue).Source,
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
) | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
if (-not $iscc) { throw "ISCC.exe not found. Install: winget install --id JRSoftware.InnoSetup -e" }

& $iscc "/DMyAppVersion=$version" packaging\peephole.iss; Check "ISCC"

$out = Get-Item "dist\Peephole-Setup-$version.exe"
"{0}  ({1:N1} MB)" -f $out.FullName, ($out.Length / 1MB)
