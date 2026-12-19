param(
    [string]$GameDir = 'E:\GTAVEnhanced',
    [string]$SessionLog,
    [int]$WaitSeconds = 300,
    [switch]$Once
)
# Read only. Open for sharing on every poll so the game can replace logs.
$ErrorActionPreference = 'Stop'
if (!(Test-Path -LiteralPath $GameDir -PathType Container)) { throw $GameDir }
$logs = [ordered]@{}
foreach ($name in 'asiloader','OpenRPF','ScriptHookV','StraightToStoryMode','EnhancedModelSwitch','VToonTrace') {
    $logs[$name] = Join-Path $GameDir "$name.log"
}
if ($SessionLog) { $logs['Test'] = $SessionLog }
$offset = @{}
$tail = @{}
$first = @{}
$born = @{}
$start = Get-Date
$process = Get-Process GTA5_Enhanced -ErrorAction SilentlyContinue | Select-Object -First 1
$since = if ($process) { $process.StartTime } else { $start }
$Host.UI.RawUI.WindowTitle = 'GTA V Enhanced | ASI + OpenRPF + VToon DX12'
Write-Host "GTA V Enhanced  |  $GameDir  |  Ctrl+C" -ForegroundColor Cyan
foreach ($file in Get-ChildItem -LiteralPath $GameDir -Filter *.asi -File) { Write-Host "[ASI] $($file.Name)" }
do {
    if (!$process) { $process = Get-Process GTA5_Enhanced -ErrorAction SilentlyContinue | Select-Object -First 1 }
    foreach ($name in $logs.Keys) {
        $info = Get-Item -LiteralPath $logs[$name] -ErrorAction SilentlyContinue
        if (!$info -or (!$Once -and $info.LastWriteTime -lt $since)) { continue }
        $stream = $null
        try {
            $stream = [IO.File]::Open($info.FullName,'Open','Read','ReadWrite,Delete')
            if ($stream.Length -lt $offset[$name] -or $born[$name] -ne $info.CreationTimeUtc) {
                $offset[$name] = 0
                $tail[$name] = ''
                $born[$name] = $info.CreationTimeUtc
            }
            if ($stream.Length -eq $offset[$name]) { continue }
            $bytes = New-Object byte[] ([Math]::Min([long]262144,($stream.Length - $offset[$name])))
            $stream.Position = $offset[$name]
            $n = $stream.Read($bytes,0,$bytes.Length)
            $encoding = [Text.Encoding]::UTF8
            if (!$offset[$name]) { $first[$name] = $n -ge 2 -and $bytes[0] -eq 255 -and $bytes[1] -eq 254 }
            if ($first[$name]) { $encoding = [Text.Encoding]::Unicode }
            $offset[$name] = $stream.Position
            $lines = ($tail[$name] + $encoding.GetString($bytes,0,$n).TrimStart([char]65279)) -split "\r?\n"
            $tail[$name] = $lines[-1]
            for ($i=0; $i -lt $lines.Length-1; ++$i) {
                $line = $lines[$i]
                if ($line -match '^(indices=|tick=|root descriptor)') { continue }
                $color = if ($line -match '(?i)failed|error|exception') { 'Red' } elseif ($line -match 'OpenRPF|vtoon-material') { 'Green' } else { 'Gray' }
                Write-Host "[$name] $line" -ForegroundColor $color
            }
        } catch [IO.IOException] { continue } finally { if ($stream) { $stream.Dispose() } }
    }
    if ($Once -or ($process -and $process.HasExited)) { break }
    if (!$process -and ((Get-Date)-$start).TotalSeconds -gt $WaitSeconds) { break }
    Start-Sleep -Milliseconds 500
} while ($true)
