param(
    [string]$Owner = "leha-os",
    [string]$RepoName = "LEHA-Vortex-Workspace-Suite",
    [ValidateSet("private", "public")]
    [string]$Visibility = "private"
)

$ErrorActionPreference = "Continue"
$dir = $PSScriptRoot
Set-Location -LiteralPath $dir

function Assert-Command([string]$Name, [string]$Hint) {
    if (-not (Get-Command $Name -ErrorAction SilentlyContinue)) {
        throw "Required tool '$Name' was not found. $Hint"
    }
}

Write-Host "[1/11] Checking prerequisites (git, gh, python)..." -ForegroundColor Cyan
Assert-Command "git" "Install Git for Windows first."
Assert-Command "gh" "Install GitHub CLI (winget install GitHub.cli) and run: gh auth login"

gh auth status 1>$null 2>$null
if ($LASTEXITCODE -ne 0) {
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
    & $pyCmd -m py_compile vortex_core.py vortex_suite.py
    if ($LASTEXITCODE -ne 0) { throw "Python syntax check failed." }
    & $pyCmd -m unittest discover -s tests -p "test_*.py" -v
    if ($LASTEXITCODE -ne 0) { throw "Unit tests failed." }
} else {
    Write-Host "Python not installed locally; syntax and unit tests will run on GitHub Actions." -ForegroundColor Yellow
}

$fullRepo = ""
if (Test-Path -LiteralPath (Join-Path $dir ".git")) {
    $remoteUrl = (git remote get-url origin 2>$null)
    if ($remoteUrl -and ($remoteUrl -match 'github\.com[:/]([^/]+/[^/.]+?)(?:\.git)?$')) {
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
gh repo view $fullRepo 1>$null 2>$null
if ($LASTEXITCODE -ne 0) {
    $visFlag = if ($Visibility -eq "public") { "--public" } else { "--private" }
    gh repo create $fullRepo $visFlag --description "Enterprise Windows 10/11 workspace engine: 120FPS Virtual Desktop AppBar, Magnetic FancyZones, WindowTop Pro & Bilingual Studio UI."
    if ($LASTEXITCODE -ne 0) { throw "Failed to create repository $fullRepo" }
}

if (-not (Test-Path -LiteralPath (Join-Path $dir ".git"))) {
    git init
    if ($LASTEXITCODE -ne 0) { throw "git init failed." }
}
git branch -M main
$existingRemote = (git remote get-url origin 2>$null)
if (-not $existingRemote) {
    git remote add origin "$repoUrl.git"
} elseif ($existingRemote -ne "$repoUrl.git" -and $existingRemote -ne $repoUrl) {
    git remote set-url origin "$repoUrl.git"
}

Write-Host "[4/11] Syncing main branch and committing clean source files..." -ForegroundColor Cyan
git fetch origin --tags 2>$null
git add -A
$status = git status --porcelain
if ($status) {
    git commit -m "Release $tag - Remove Quick Shell (F9/F10) and clean up codebase"
    if ($LASTEXITCODE -ne 0) { throw "git commit failed." }
}
git push -u origin main
if ($LASTEXITCODE -ne 0) {
    Write-Host "Local branch diverged from remote main; reconciling cleanly with current project files..." -ForegroundColor Yellow
    git fetch origin main
    git reset --soft origin/main
    git add -A
    if (git status --porcelain) {
        git commit -m "Release $tag - Remove Quick Shell (F9/F10) and clean up codebase"
    }
    git push -u origin main
    if ($LASTEXITCODE -ne 0) { throw "git push origin main failed." }
}

Write-Host "[5/11] Validating and pushing tag $tag ..." -ForegroundColor Cyan
$headSha = (git rev-parse HEAD).Trim()
$localTagSha = (git rev-list -n 1 $tag 2>$null)
$remoteTagLine = (git ls-remote --tags origin "refs/tags/$tag" 2>$null)
if ($localTagSha -and ($localTagSha.Trim() -ne $headSha)) {
    throw "Tag $tag already exists locally for a different commit ($localTagSha). Increase APP_VERSION_PLAIN before releasing."
}
if ($remoteTagLine) {
    $remoteSha = ($remoteTagLine -split "\s+")[0].Trim()
    if ($remoteSha -ne $headSha) {
        throw "Tag $tag already exists on GitHub for a different commit ($remoteSha). Increase APP_VERSION_PLAIN before releasing."
    }
} else {
    if (-not $localTagSha) {
        git tag $tag
        if ($LASTEXITCODE -ne 0) { throw "Failed to create tag $tag" }
    }
    git push origin $tag
    if ($LASTEXITCODE -ne 0) { throw "Failed to push tag $tag" }
}

Write-Host "[6/11] Updating repository description and topics..." -ForegroundColor Cyan
gh repo edit $fullRepo --description "Enterprise Windows 10/11 workspace engine: 120FPS Virtual Desktop AppBar, Magnetic FancyZones, WindowTop Pro & Bilingual Studio UI." --add-topic "windows" --add-topic "windows-11" --add-topic "virtual-desktops" --add-topic "window-manager" --add-topic "fancyzones" --add-topic "always-on-top" --add-topic "productivity" --add-topic "python" 2>$null

Write-Host "[7/11] Waiting for GitHub Actions workflow run for $tag ..." -ForegroundColor Cyan
$runId = $null
for ($attempt = 0; $attempt -lt 30; $attempt++) {
    Start-Sleep -Seconds 5
    $runsJson = gh run list -R $fullRepo --limit 10 --json databaseId,headBranch,headSha,status,conclusion,url 2>$null
    if ($runsJson) {
        $runs = $runsJson | ConvertFrom-Json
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
gh run watch $runId -R $fullRepo --exit-status
if ($LASTEXITCODE -ne 0) {
    Write-Host "Workflow FAILED: $runUrl" -ForegroundColor Red
    gh run view $runId -R $fullRepo --log-failed
    throw "GitHub Actions build failed. See $runUrl (no EXE was downloaded)."
}

Write-Host "[9/11] Downloading Setup EXE and SHA256SUMS.txt beside the project..." -ForegroundColor Cyan
$downloadDir = Split-Path -Parent $dir
if (-not $downloadDir) { $downloadDir = $dir }
$setupName = "LEHA_Vortex_Workspace_Suite_v${version}_Setup.exe"
$setupDest = Join-Path $downloadDir $setupName
$sumsDest = Join-Path $downloadDir "SHA256SUMS.txt"

gh release download $tag -R $fullRepo -p $setupName -p "SHA256SUMS.txt" -D $downloadDir --clobber
if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $setupDest)) {
    throw "Failed to download $setupName from Release $tag."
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

