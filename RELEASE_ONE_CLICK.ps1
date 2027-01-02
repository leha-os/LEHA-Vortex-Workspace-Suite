param(
    [string]$Owner = "leha-os",
    [string]$RepoName = "LEHA-Vortex-Workspace-Suite",
    [ValidateSet("private", "public")]
    [string]$Visibility = "private"
)

$ErrorActionPreference = "Stop"
$dir = $PSScriptRoot
Set-Location -LiteralPath $dir

function Invoke-NativeProbe([scriptblock]$Cmd) {
    $prev = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $out = & $Cmd 2>$null
        $code = $LASTEXITCODE
        return @{ Output = ($out | Out-String).Trim(); ExitCode = $code }
    } finally {
        $ErrorActionPreference = $prev
    }
}

function Invoke-NativeChecked([scriptblock]$Cmd, [string]$FailMsg) {
    $prev = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & $Cmd
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prev
    }
    if ($code -ne 0) { throw "$FailMsg (exit code $code)" }
}

function Assert-Command([string]$Name, [string]$Hint) {
    if (-not (Get-Command $Name -ErrorAction SilentlyContinue)) {
        throw "Required tool '$Name' was not found. $Hint"
    }
}

Write-Host "[1/11] Checking prerequisites (git, gh, python)..." -ForegroundColor Cyan
Assert-Command "git" "Install Git for Windows first."
Assert-Command "gh" "Install GitHub CLI (winget install GitHub.cli) and run: gh auth login"

$auth = Invoke-NativeProbe { gh auth status }
if ($auth.ExitCode -ne 0) {
    throw "GitHub CLI is not authenticated. Run 'gh auth login' first, then rerun this script."
}

$corePath = Join-Path $dir "vortex_core.py"
if (-not (Test-Path -LiteralPath $corePath)) {
    throw "vortex_core.py not found in $dir"
}
$coreText = Get-Content -LiteralPath $corePath -Raw -Encoding UTF8
if ($coreText -notmatch 'APP_NAME\s*=\s*"([^"]+)"') { throw "APP_NAME not found in vortex_core.py" }
$appName = $Matches[1]
if ($coreText -notmatch 'APP_VERSION_PLAIN\s*=\s*"([^"]+)"') { throw "APP_VERSION_PLAIN not found in vortex_core.py" }
$version = $Matches[1]
$tag = "v$version"

Write-Host "[2/11] Verifying project ($appName $tag)..." -ForegroundColor Cyan
$pyCmd = if (Get-Command python -ErrorAction SilentlyContinue) { "python" } elseif (Get-Command py -ErrorAction SilentlyContinue) { "py" } else { $null }
if ($pyCmd) {
    Invoke-NativeChecked { & $pyCmd -m py_compile vortex_core.py vortex_suite.py } "Python syntax check failed"
    Invoke-NativeChecked { & $pyCmd -m unittest discover -s tests -p "test_*.py" -v } "Unit tests failed"
} else {
    Write-Host "Python not installed locally; syntax and unit tests will run on GitHub Actions." -ForegroundColor Yellow
}

$fullRepo = ""
if (Test-Path -LiteralPath (Join-Path $dir ".git")) {
    $rem = Invoke-NativeProbe { git remote get-url origin }
    if ($rem.ExitCode -eq 0 -and ($rem.Output -match 'github\.com[:/]([^/]+/[^/.]+?)(?:\.git)?$')) {
        $fullRepo = $Matches[1]
    }
}
if (-not $fullRepo) {
    if ($coreText -match 'GITHUB_REPO\s*=\s*"([^"]+)"') {
        $fullRepo = $Matches[1]
    } else {
        $fullRepo = "$Owner/$RepoName"
    }
}
if (-not $fullRepo) {
    $fullRepo = Read-Host "Enter GitHub repository (owner/repo, default $Owner/$RepoName)"
    if (-not $fullRepo) { $fullRepo = "$Owner/$RepoName" }
}
$repoUrl = "https://github.com/$fullRepo"

Write-Host "[3/11] Connecting or creating GitHub repository: $fullRepo ..." -ForegroundColor Cyan
$repoCheck = Invoke-NativeProbe { gh repo view $fullRepo }
if ($repoCheck.ExitCode -ne 0) {
    $visFlag = if ($Visibility -eq "public") { "--public" } else { "--private" }
    Invoke-NativeChecked {
        gh repo create $fullRepo $visFlag --description "Enterprise Windows 10/11 workspace engine: 120FPS Virtual Desktop AppBar, Magnetic FancyZones, Rounded WindowTop Pro & Bilingual Studio UI."
    } "Failed to create repository $fullRepo"
}

if (-not (Test-Path -LiteralPath (Join-Path $dir ".git"))) {
    Invoke-NativeChecked { git init } "git init failed"
}
Invoke-NativeChecked { git branch -M main } "git branch -M main failed"

$existingRem = Invoke-NativeProbe { git remote get-url origin }
if ($existingRem.ExitCode -ne 0 -or -not $existingRem.Output) {
    Invoke-NativeChecked { git remote add origin "$repoUrl.git" } "git remote add origin failed"
} elseif ($existingRem.Output -ne "$repoUrl.git" -and $existingRem.Output -ne $repoUrl) {
    Invoke-NativeChecked { git remote set-url origin "$repoUrl.git" } "git remote set-url origin failed"
}

Write-Host "[4/11] Syncing main branch and committing clean source files..." -ForegroundColor Cyan
$null = Invoke-NativeProbe { git fetch origin --tags }
Invoke-NativeChecked { git add -A } "git add failed"
$st = Invoke-NativeProbe { git status --porcelain }
if ($st.Output) {
    Invoke-NativeChecked { git commit -m "Release $tag - Fix bar right-click menu, tray toggle, layout auto-arrange toggle, rounded pin border & compact Studio UI" } "git commit failed"
}

$pushRes = Invoke-NativeProbe { git push -u origin main }
if ($pushRes.ExitCode -ne 0) {
    Write-Host "Reconciling local folder with remote main branch cleanly..." -ForegroundColor Yellow
    Invoke-NativeChecked { git fetch origin main } "git fetch origin main failed"
    Invoke-NativeChecked { git reset --soft origin/main } "git reset --soft origin/main failed"
    Invoke-NativeChecked { git add -A } "git add failed"
    $st2 = Invoke-NativeProbe { git status --porcelain }
    if ($st2.Output) {
        Invoke-NativeChecked { git commit -m "Release $tag - Fix bar right-click menu, tray toggle, layout auto-arrange toggle, rounded pin border & compact Studio UI" } "git commit failed"
    }
    Invoke-NativeChecked { git push -u origin main } "git push origin main failed"
}

Write-Host "[5/11] Validating and pushing tag $tag ..." -ForegroundColor Cyan
$headSha = (Invoke-NativeProbe { git rev-parse HEAD }).Output
$localTag = Invoke-NativeProbe { git rev-list -n 1 $tag }
$remoteTag = Invoke-NativeProbe { git ls-remote --tags origin "refs/tags/$tag" }
if ($localTag.ExitCode -eq 0 -and $localTag.Output -and ($localTag.Output -ne $headSha)) {
    throw "Tag $tag already exists locally for a different commit ($($localTag.Output)). Increase APP_VERSION_PLAIN before releasing."
}
if ($remoteTag.ExitCode -eq 0 -and $remoteTag.Output) {
    $remoteSha = ($remoteTag.Output -split "\s+")[0].Trim()
    if ($remoteSha -ne $headSha) {
        throw "Tag $tag already exists on GitHub for a different commit ($remoteSha). Increase APP_VERSION_PLAIN before releasing."
    }
} else {
    if ($localTag.ExitCode -ne 0 -or -not $localTag.Output) {
        Invoke-NativeChecked { git tag $tag } "Failed to create tag $tag"
    }
    Invoke-NativeChecked { git push origin $tag } "Failed to push tag $tag"
}

Write-Host "[6/11] Updating repository description and topics..." -ForegroundColor Cyan
$null = Invoke-NativeProbe {
    gh repo edit $fullRepo --description "Enterprise Windows 10/11 workspace engine: 120FPS Virtual Desktop AppBar, Magnetic FancyZones, Rounded WindowTop Pro & Bilingual Studio UI." --add-topic "windows" --add-topic "windows-11" --add-topic "virtual-desktops" --add-topic "window-manager" --add-topic "fancyzones" --add-topic "always-on-top" --add-topic "productivity" --add-topic "python"
}

Write-Host "[7/11] Waiting for GitHub Actions workflow run for $tag ..." -ForegroundColor Cyan
$runId = $null
$runUrl = ""
for ($attempt = 0; $attempt -lt 30; $attempt++) {
    Start-Sleep -Seconds 5
    $runsProbe = Invoke-NativeProbe { gh run list -R $fullRepo --limit 10 --json databaseId,headBranch,headSha,status,conclusion,url }
    if ($runsProbe.ExitCode -eq 0 -and $runsProbe.Output) {
        $runs = $runsProbe.Output | ConvertFrom-Json
        $match = $runs | Where-Object { $_.headBranch -eq $tag -or $_.headSha -eq $headSha } | Select-Object -First 1
        if ($match) {
            $runId = $match.databaseId
            $runUrl = $match.url
            Write-Host "Workflow run detected: $runUrl" -ForegroundColor Yellow
            break
        }
    }
}
if (-not $runId) {
    throw "No GitHub Actions run appeared for $tag. Check $repoUrl/actions"
}

Write-Host "[8/11] Watching workflow execution until completion..." -ForegroundColor Cyan
$prev = $ErrorActionPreference
$ErrorActionPreference = "Continue"
gh run watch $runId -R $fullRepo --exit-status
$watchCode = $LASTEXITCODE
$ErrorActionPreference = $prev
if ($watchCode -ne 0) {
    Write-Host "Workflow FAILED: $runUrl" -ForegroundColor Red
    $ErrorActionPreference = "Continue"
    gh run view $runId -R $fullRepo --log-failed
    throw "GitHub Actions build failed. See $runUrl (no EXE was downloaded)."
}

Write-Host "[9/11] Downloading Setup EXE and SHA256SUMS.txt beside the project..." -ForegroundColor Cyan
$downloadDir = Split-Path -Parent $dir
if (-not $downloadDir) { $downloadDir = $dir }
$setupName = "LEHA_Vortex_Workspace_Suite_v${version}_Setup.exe"
$setupDest = Join-Path $downloadDir $setupName
$sumsDest = Join-Path $downloadDir "SHA256SUMS.txt"

Invoke-NativeChecked { gh release download $tag -R $fullRepo -p $setupName -p "SHA256SUMS.txt" -D $downloadDir --clobber } "Failed to download $setupName from Release $tag"
if (-not (Test-Path -LiteralPath $setupDest)) {
    throw "Downloaded Setup EXE missing at $setupDest"
}

Write-Host "[10/11] Verifying Setup EXE SHA256 checksum..." -ForegroundColor Cyan
$actualHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $setupDest).Hash.ToLower()
$sumsLines = Get-Content -LiteralPath $sumsDest -Encoding UTF8
$expectedLine = $sumsLines | Where-Object { $_ -match [regex]::Escape($setupName) } | Select-Object -First 1
if (-not $expectedLine) {
    throw "Checksum entry for $setupName missing in SHA256SUMS.txt."
}
$expectedHash = ($expectedLine.Trim() -split "\s+")[0].ToLower()
if ($actualHash -ne $expectedHash) {
    throw "SHA256 mismatch for $setupName! Expected $expectedHash, got $actualHash."
}

$releaseUrl = "$repoUrl/releases/tag/$tag"
Write-Host "[11/11] RELEASE COMPLETE!" -ForegroundColor Green
Write-Host "=================================================================" -ForegroundColor Green
Write-Host "App/Version   : $appName $tag" -ForegroundColor White
Write-Host "Setup EXE     : $setupDest" -ForegroundColor Cyan
Write-Host "SHA256        : $actualHash (VERIFIED)" -ForegroundColor Green
Write-Host "Release URL   : $releaseUrl" -ForegroundColor Cyan
Write-Host "Social Preview: Upload docs\assets\social-preview.png manually in GitHub Repo Settings -> Social preview." -ForegroundColor Yellow
Write-Host "=================================================================" -ForegroundColor Green
