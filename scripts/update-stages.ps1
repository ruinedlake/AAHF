param(
    [string]$Source = '',
    [string]$Out = ''
)

$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
$outPath = if ($Out) { $Out } else { Join-Path $project 'data\stages.json' }
$sources = @(
    'https://gcore.jsdelivr.net/gh/Kengxxiao/ArknightsGameData@master/zh_CN/gamedata/excel/stage_table.json',
    'https://cdn.jsdelivr.net/gh/Kengxxiao/ArknightsGameData@master/zh_CN/gamedata/excel/stage_table.json'
)
if ($Source) { $sources = @($Source) }

$python = if (Test-Path -LiteralPath (Join-Path $project '.venv\Scripts\python.exe')) {
    Join-Path $project '.venv\Scripts\python.exe'
} else {
    'python'
}

$temp = Join-Path ([System.IO.Path]::GetTempPath()) ("stage_table-{0}.json" -f $PID)
try {
    $downloaded = $false
    foreach ($url in $sources) {
        Write-Host "下载关卡表：$url"
        try {
            Invoke-WebRequest -Uri $url -OutFile $temp -Headers @{ 'User-Agent' = 'Mozilla/5.0' } -TimeoutSec 180
            if ((Get-Item -LiteralPath $temp).Length -gt 1MB) {
                $downloaded = $true
                break
            }
        } catch {
            Write-Host "下载失败：$($_.Exception.Message)" -ForegroundColor Yellow
        }
    }
    if (-not $downloaded) { throw '所有镜像都下载失败，请检查网络或手动指定 -Source。' }

    & $python -X utf8 -B (Join-Path $project 'scripts\trim_stages.py') $temp $outPath
    if ($LASTEXITCODE -ne 0) { throw '裁剪关卡表失败。' }
    Write-Host "关卡索引已更新：$outPath"
}
finally {
    Remove-Item -LiteralPath $temp -Force -ErrorAction SilentlyContinue
}
