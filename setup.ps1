param(
    [switch]$Uninstall,
    [switch]$NoShortcut
)

$ErrorActionPreference = "Stop"
$RepoOwner  = "AbhirupRudra"
$RepoName   = "MultiWAN"
$ReleaseUrl = "https://github.com/$RepoOwner/$RepoName/releases/latest/download"
$InstallDir = Join-Path $env:LOCALAPPDATA "MultiWAN"
$BinDir     = Join-Path $InstallDir "bin"
$ExtDir     = Join-Path $InstallDir "browser_extension"
$ExePath    = Join-Path $BinDir "multiwan.exe"

Write-Host ""
Write-Host "  === MultiWAN — Windows Installer (No Python Required) ===" -ForegroundColor Cyan
Write-Host ""

if ($Uninstall) {
    Write-Host "Removing MultiWAN..." -ForegroundColor Yellow
    if (Test-Path $InstallDir) { Remove-Item -Recurse -Force $InstallDir }
    $desktopLnk = Join-Path ([Environment]::GetFolderPath("Desktop")) "MultiWAN Downloader.lnk"
    $startLnk   = Join-Path ([Environment]::GetFolderPath("Programs")) "MultiWAN Downloader.lnk"
    foreach ($lnk in @($desktopLnk, $startLnk)) {
        if (Test-Path $lnk) { Remove-Item -Force $lnk }
    }
    $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
    if ($userPath) {
        $cleaned = ($userPath.Split(";") | Where-Object { $_ -and ($_ -ne $BinDir) }) -join ";"
        [Environment]::SetEnvironmentVariable("Path", $cleaned, "User")
    }
    Write-Host "MultiWAN has been uninstalled cleanly." -ForegroundColor Green
    exit 0
}

New-Item -ItemType Directory -Force -Path $BinDir | Out-Null

$downloadedBinary = $false
try {
    Write-Host "[1/4] Downloading standalone MultiWAN executable from GitHub Releases..." -ForegroundColor White
    $tmpExe  = Join-Path $env:TEMP "multiwan-windows.exe"
    $tmpSums = Join-Path $env:TEMP "multiwan-SHA256SUMS.txt"

    Invoke-WebRequest -Uri "$ReleaseUrl/multiwan-windows.exe" -OutFile $tmpExe -UseBasicParsing

    # Verify SHA-256 checksum if SHA256SUMS.txt is published
    try {
        Invoke-WebRequest -Uri "$ReleaseUrl/SHA256SUMS.txt" -OutFile $tmpSums -UseBasicParsing
        $expectedLine = Get-Content $tmpSums | Where-Object { $_ -match "multiwan-windows\.exe" } | Select-Object -First 1
        if ($expectedLine) {
            $expectedHash = ($expectedLine -split "\s+")[0].Trim().ToLower()
            $actualHash   = (Get-FileHash -Path $tmpExe -Algorithm SHA256).Hash.ToLower()
            if ($actualHash -ne $expectedHash) {
                throw "SHA-256 verification failed! Expected $expectedHash, got $actualHash"
            }
            Write-Host "      SHA-256 checksum verified." -ForegroundColor Green
        }
        Remove-Item -Force $tmpSums -ErrorAction SilentlyContinue
    } catch {
        Write-Host "      Checksum file skipped ($($_.Exception.Message))." -ForegroundColor DarkYellow
    }

    Move-Item -Force $tmpExe $ExePath
    $downloadedBinary = $true
} catch {
    Write-Host "      No published GitHub Release binary found yet — checking local folder..." -ForegroundColor Yellow
}

# Fallback for local repo usage before first GitHub Release is tagged
if (-not $downloadedBinary) {
    $ScriptDir = if ($PSScriptRoot) { $PSScriptRoot } else { (Get-Location).Path }
    $localExe  = Join-Path $ScriptDir "dist\multiwan-windows.exe"
    $localPy   = Join-Path $ScriptDir "multiwan_downloader.py"
    if (Test-Path $localExe) {
        Copy-Item -Force $localExe $ExePath
        $downloadedBinary = $true
    } elseif (Test-Path $localPy) {
        $pyCmd = Get-Command python -ErrorAction SilentlyContinue
        if (-not $pyCmd) { $pyCmd = Get-Command py -ErrorAction SilentlyContinue }
        if (-not $pyCmd) {
            Write-Error "No GitHub Release binary is published yet and Python 3 is not installed. Publish a release tag (v1.0.0) on GitHub first."
            exit 1
        }
        Copy-Item -Force $localPy (Join-Path $InstallDir "multiwan_downloader.py")
        $shim = "@echo off`r`npython `"$InstallDir\multiwan_downloader.py`" %*`r`n"
        Set-Content -Path (Join-Path $BinDir "multiwan.cmd") -Value $shim -Encoding ASCII
        $ExePath = Join-Path $BinDir "multiwan.cmd"
    } else {
        Write-Error "Could not download MultiWAN from $ReleaseUrl. Make sure a GitHub Release (e.g., v1.0.0) has been published."
        exit 1
    }
}

# Download or copy Browser Extension
Write-Host "[2/4] Setting up Chrome / Edge / Brave browser extension..." -ForegroundColor White
$extInstalled = $false
try {
    $tmpExtZip = Join-Path $env:TEMP "multiwan-browser-extension.zip"
    Invoke-WebRequest -Uri "$ReleaseUrl/multiwan-browser-extension.zip" -OutFile $tmpExtZip -UseBasicParsing
    if (Test-Path $ExtDir) { Remove-Item -Recurse -Force $ExtDir }
    Expand-Archive -Path $tmpExtZip -DestinationPath $ExtDir -Force
    Remove-Item -Force $tmpExtZip -ErrorAction SilentlyContinue
    $extInstalled = $true
} catch {
    $ScriptDir = if ($PSScriptRoot) { $PSScriptRoot } else { (Get-Location).Path }
    $localExt  = Join-Path $ScriptDir "browser_extension"
    if (Test-Path $localExt) {
        if (Test-Path $ExtDir) { Remove-Item -Recurse -Force $ExtDir }
        Copy-Item -Recurse -Force $localExt $ExtDir
        $extInstalled = $true
    }
}

# Add to User PATH
Write-Host "[3/4] Adding 'multiwan' command to your PATH..." -ForegroundColor White
$userPath = [Environment]::GetEnvironmentVariable("Path", "User")
if (-not $userPath) { $userPath = "" }
if ($userPath -notlike "*$BinDir*") {
    [Environment]::SetEnvironmentVariable("Path", ($userPath.TrimEnd(";") + ";" + $BinDir).TrimStart(";"), "User")
}

# Create Desktop & Start Menu shortcuts so non-coders can double-click
if (-not $NoShortcut) {
    Write-Host "[4/4] Creating Desktop & Start Menu shortcuts..." -ForegroundColor White
    try {
        $ws = New-Object -ComObject WScript.Shell
        foreach ($folder in @([Environment]::GetFolderPath("Desktop"), [Environment]::GetFolderPath("Programs"))) {
            $sc = $ws.CreateShortcut((Join-Path $folder "MultiWAN Downloader.lnk"))
            $sc.TargetPath = $ExePath
            $sc.WorkingDirectory = $env:USERPROFILE
            $sc.Description = "MultiWAN — Multi-Adapter Parallel Downloader"
            $sc.Save()
        }
    } catch {
        Write-Host "      Shortcut creation skipped." -ForegroundColor DarkYellow
    }
}

Write-Host ""
Write-Host "  MultiWAN is installed and ready!" -ForegroundColor Green
Write-Host "  • Double-click 'MultiWAN Downloader' on your Desktop, or" -ForegroundColor White
Write-Host "  • Open a new terminal and type:  multiwan" -ForegroundColor Cyan
if ($extInstalled) {
    Write-Host ""
    Write-Host "  Browser Extension folder (Load unpacked in chrome://extensions):" -ForegroundColor Yellow
    Write-Host "  $ExtDir" -ForegroundColor White
}
Write-Host ""
