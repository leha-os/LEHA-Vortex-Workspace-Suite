param(
    [string]$CertPfxPath = $env:LEHA_SIGN_PFX_PATH,
    [string]$CertPassword = $env:LEHA_SIGN_PFX_PASSWORD,
    [string]$TimestampUrl = "http://timestamp.digicert.com"
)

$ErrorActionPreference = "Stop"
$dir = $PSScriptRoot
Set-Location -LiteralPath $dir

$coreText = Get-Content -LiteralPath (Join-Path $dir "vortex_core.py") -Raw -Encoding UTF8
if ($coreText -notmatch 'APP_VERSION_PLAIN\s*=\s*"([^"]+)"') {
    throw "Could not read APP_VERSION_PLAIN from vortex_core.py"
}
$ver = $Matches[1]

Get-Process | Where-Object { $_.ProcessName -match "LEHA_Vortex_Workspace_Suite|LEHA Vortex" } | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Milliseconds 300

python -m py_compile vortex_core.py vortex_suite.py
python -m unittest discover -s tests -p "test_*.py" -v

python -c "import PIL, comtypes, PyInstaller" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Installing build dependencies (pillow, comtypes, pyinstaller)..." -ForegroundColor Yellow
    python -m pip install --upgrade pip pillow comtypes pyinstaller
}

python -m PyInstaller --noconfirm --clean --onefile --windowed `
    --name "LEHA_Vortex_Workspace_Suite" `
    --icon "app_icon.ico" `
    --version-file "version_info.txt" `
    --manifest "vortex.manifest" `
    --add-data "studio_ui.html;." `
    --add-data "app_icon.ico;." `
    --hidden-import "PIL" `
    --hidden-import "PIL.Image" `
    --hidden-import "PIL.ImageDraw" `
    --hidden-import "PIL.ImageFont" `
    --hidden-import "comtypes" `
    --collect-all "comtypes" `
    "vortex_suite.py"

$exePath = Join-Path $dir "dist\LEHA_Vortex_Workspace_Suite.exe"
if (-not (Test-Path -LiteralPath $exePath)) {
    throw "Build failed: executable not found at $exePath"
}

$signed = $false
if ($CertPfxPath -and (Test-Path -LiteralPath $CertPfxPath)) {
    $signtool = Get-ChildItem "C:\Program Files (x86)\Windows Kits\10\bin\*\x64\signtool.exe" -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | Select-Object -First 1
    if (-not $signtool) {
        throw "signtool.exe not found. Install Windows SDK to sign with $CertPfxPath."
    }
    $argsList = @("sign", "/fd", "SHA256", "/f", $CertPfxPath, "/tr", $TimestampUrl, "/td", "SHA256")
    if ($CertPassword) { $argsList += @("/p", $CertPassword) }
    $argsList += $exePath
    & $signtool.FullName @argsList
    if ($LASTEXITCODE -ne 0) { throw "Authenticode signing failed for $exePath" }
    & $signtool.FullName verify /pa /v $exePath
    if ($LASTEXITCODE -ne 0) { throw "Authenticode verification failed for $exePath" }
    $signed = $true
}

$iscc = "C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
$setupPath = Join-Path $dir ("dist\LEHA_Vortex_Workspace_Suite_v" + $ver + "_Setup.exe")
if (Test-Path -LiteralPath $iscc) {
    & $iscc (Join-Path $dir "installer.iss")
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup build failed." }
    if ($signed -and (Test-Path -LiteralPath $setupPath)) {
        $argsList = @("sign", "/fd", "SHA256", "/f", $CertPfxPath, "/tr", $TimestampUrl, "/td", "SHA256")
        if ($CertPassword) { $argsList += @("/p", $CertPassword) }
        $argsList += $setupPath
        & $signtool.FullName @argsList
        if ($LASTEXITCODE -ne 0) { throw "Authenticode signing failed for $setupPath" }
    }
}

Write-Host "==========================================================" -ForegroundColor Green
Write-Host "BUILD COMPLETE: LEHA Vortex Workspace Suite v$ver" -ForegroundColor Green
Write-Host "Portable EXE : $exePath" -ForegroundColor Cyan
if (Test-Path -LiteralPath $setupPath) { Write-Host "Setup EXE    : $setupPath" -ForegroundColor Cyan }
if ($signed) {
    Write-Host "Signing      : Authenticode SIGNED & VERIFIED" -ForegroundColor Green
} else {
    Write-Host "Signing      : UNSIGNED (no external Authenticode certificate provided)" -ForegroundColor Yellow
}
Write-Host "==========================================================" -ForegroundColor Green
