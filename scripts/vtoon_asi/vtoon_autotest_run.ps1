<#
vtoon_autotest_run.ps1
======================
Runs the automated in-game screenshot test of GTAVVToon.asi (vtoon_autotest.hpp) end to end:
  1. refuses to run while the game is open;
  2. writes <GameDir>\GTAVVToon_autotest.ini from the shot list and clears the old output;
  3. copies the helper mods in -ModsDir (for example an intro skip) into the game folder, only files
     that are not there yet, and remembers which ones it added;
  4. starts GTA V (Epic legacy) straight into story mode;
  5. waits for done.txt from the ASI (or the timeout), then closes the game;
  6. always removes the test INI and the helper mods it added, and copies the PNGs and status.txt
     to -ResultsDir\<timestamp>.
Exit code: 0 when every shot was saved, 2 on timeout or missing shots, 1 when it could not start.
Keep this file ASCII (Windows PowerShell 5.1 reads it with the ANSI code page).
#>
param(
    [string]$GameDir = 'D:\GTAV',
    [string]$ShotIni = (Join-Path $PSScriptRoot 'vtoon_autotest_default.ini'),
    [string]$ModsDir = 'I:\waifuv4\VRCAvatar2GTAV_Work\tools\autotest_mods',
    [string]$ResultsDir = 'I:\waifuv4\VRCAvatar2GTAV_Work\autotest_results',
    [string]$LaunchUri = 'com.epicgames.launcher://apps/0584d2013f0149a791e7b9bad0eec102%3A6e563a2c0f5f46e3b4e88b5f4ed50cca%3A9d2d0eb64d5c44529cece33fe2a46482?action=launch&silent=true',
    [int]$StartTimeoutSec = 300,
    [int]$RunTimeoutSec = 900
)

$ErrorActionPreference = 'Stop'
$gamePattern = '^(GTA5|PlayGTAV|GTAVLauncher)$'

function Get-GameProcess { Get-Process | Where-Object { $_.ProcessName -match $gamePattern } }

function Write-Step([string]$stepText) { Write-Host ('[{0}] {1}' -f (Get-Date -Format 'HH:mm:ss'), $stepText) }

if (Get-GameProcess) {
    Write-Step 'GTA V is already running; close it first.'
    exit 1
}
if (-not (Test-Path $ShotIni)) {
    Write-Step "Shot list not found: $ShotIni"
    exit 1
}

$testIni = Join-Path $GameDir 'GTAVVToon_autotest.ini'
$outputName = 'vtoon_autotest'
$outputLine = Select-String -Path $ShotIni -Pattern '^\s*output_dir\s*=\s*([^;\s]+)' | Select-Object -First 1
if ($outputLine) { $outputName = $outputLine.Matches[0].Groups[1].Value }
$outputDir = Join-Path $GameDir $outputName
$shotTotal = 0
$countLine = Select-String -Path $ShotIni -Pattern '^\s*shot_count\s*=\s*(\d+)' | Select-Object -First 1
if ($countLine) { $shotTotal = [int]$countLine.Matches[0].Groups[1].Value }

$addedMods = New-Object System.Collections.Generic.List[string]
$exitCode = 2
try {
    if (Test-Path $outputDir) { Get-ChildItem $outputDir -File | Remove-Item -Force }
    Copy-Item $ShotIni $testIni -Force
    Write-Step "Test INI written: $testIni ($shotTotal shots)"

    if (Test-Path $ModsDir) {
        foreach ($modFile in Get-ChildItem $ModsDir -File) {
            $modTarget = Join-Path $GameDir $modFile.Name
            if (Test-Path $modTarget) {
                Write-Step "Helper mod already in the game folder, left as is: $($modFile.Name)"
                continue
            }
            Copy-Item $modFile.FullName $modTarget
            $addedMods.Add($modTarget)
            Write-Step "Helper mod enabled for this run: $($modFile.Name)"
        }
    }

    Write-Step 'Starting GTA V (story mode)...'
    Start-Process $LaunchUri
    $startWatch = [Diagnostics.Stopwatch]::StartNew()
    while (-not (Get-Process -Name GTA5 -ErrorAction SilentlyContinue)) {
        if ($startWatch.Elapsed.TotalSeconds -gt $StartTimeoutSec) { throw 'GTA5.exe did not start in time' }
        Start-Sleep -Seconds 2
    }
    Write-Step 'GTA5.exe is running; waiting for the shots...'

    $doneFile = Join-Path $outputDir 'done.txt'
    $runWatch = [Diagnostics.Stopwatch]::StartNew()
    $lastCount = -1
    while (-not (Test-Path $doneFile)) {
        if ($runWatch.Elapsed.TotalSeconds -gt $RunTimeoutSec) {
            Write-Step 'Timeout waiting for done.txt'
            break
        }
        if (-not (Get-Process -Name GTA5 -ErrorAction SilentlyContinue)) {
            Write-Step 'GTA5.exe closed before the test finished'
            break
        }
        $pngCount = @(Get-ChildItem $outputDir -Filter *.png -ErrorAction SilentlyContinue).Count
        if ($pngCount -ne $lastCount) {
            Write-Step "Shots saved: $pngCount / $shotTotal"
            $lastCount = $pngCount
        }
        Start-Sleep -Seconds 3
    }
    if (Test-Path $doneFile) {
        Start-Sleep -Seconds 2
        $exitCode = 0
    }
}
catch {
    Write-Step "Error: $($_.Exception.Message)"
    $exitCode = 2
}
finally {
    Write-Step 'Closing GTA V...'
    foreach ($gameProc in @(Get-GameProcess)) {
        try { Stop-Process -Id $gameProc.Id -Force -ErrorAction Stop } catch { Write-Step "Could not close $($gameProc.ProcessName): $($_.Exception.Message)" }
    }
    $closeWatch = [Diagnostics.Stopwatch]::StartNew()
    while ((Get-GameProcess) -and $closeWatch.Elapsed.TotalSeconds -lt 60) { Start-Sleep -Seconds 1 }
    Start-Sleep -Seconds 2
    if (Test-Path $testIni) { Remove-Item $testIni -Force }
    foreach ($modTarget in $addedMods) {
        if (Test-Path $modTarget) {
            Remove-Item $modTarget -Force
            Write-Step "Helper mod removed: $(Split-Path $modTarget -Leaf)"
        }
    }
}

$runStamp = Get-Date -Format 'yyyyMMdd_HHmmss'
$resultDir = Join-Path $ResultsDir $runStamp
New-Item -ItemType Directory -Force $resultDir | Out-Null
if (Test-Path $outputDir) { Get-ChildItem $outputDir -File | Copy-Item -Destination $resultDir }
$savedShots = @(Get-ChildItem $resultDir -Filter *.png)
if ($savedShots.Count -lt $shotTotal) { $exitCode = 2 }
Write-Step "Results: $resultDir ($($savedShots.Count) / $shotTotal shots)"
$statusPath = Join-Path $resultDir 'status.txt'
if (Test-Path $statusPath) { Get-Content $statusPath | ForEach-Object { Write-Host "  $_" } }
exit $exitCode
