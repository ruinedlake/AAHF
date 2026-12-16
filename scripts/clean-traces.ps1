param([switch]$Preview, [switch]$IncludeVenv)

$ErrorActionPreference = 'Stop'
$project = Get-Item -LiteralPath (Split-Path -Parent $PSScriptRoot)
$prefix = $project.FullName.TrimEnd('\') + '\'
if (($project.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
    -not (Test-Path -LiteralPath (Join-Path $project.FullName 'copilot\__main__.py') -PathType Leaf)) {
    throw '当前目录无法确认为项目根目录。'
}

$localPaths = @(
    '.runtime', 'config\maa.local.json',
    'copilot\__pycache__', 'tests\__pycache__', 'scripts\__pycache__',
    'tools\MAA\Python\asst\__pycache__', '.pytest_cache', '.ruff_cache', '.mypy_cache',
    'tools\MAA\config', 'tools\MAA\cache', 'tools\MAA\debug', 'tools\MAA\logs',
    'tools\MAA\achievement', 'tools\MAA\data\OperBoxData.json',
    'tools\MAA\data\DepotData.json', 'tools\MAA\data\Achievement.json'
)
if ($IncludeVenv -and (Test-Path -LiteralPath (Join-Path $project.FullName '.venv\pyvenv.cfg') -PathType Leaf)) {
    $localPaths += '.venv'
}
$targets = @(
    foreach ($relative in $localPaths) {
        $candidate = Join-Path $project.FullName $relative
        if (Test-Path -LiteralPath $candidate) { Get-Item -LiteralPath $candidate -Force }
    }
    Get-ChildItem -LiteralPath $project.FullName -File -Force | Where-Object {
        $_.Extension -eq '.log' -or ($_.Name -like '.env*' -and $_.Name -ne '.env.example')
    }
)

foreach ($item in $targets) {
    if (-not $item.FullName.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) {
        throw "清理项目目录外的文件已被阻止。$($item.Name)"
    }
    $current = $item
    while ($current.FullName -ne $project.FullName) {
        if ($current.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw "清理目标经过目录链接。$($item.Name)"
        }
        $current = Get-Item -LiteralPath (Split-Path -Parent $current.FullName) -Force
    }
    if ($item.PSIsContainer -and @(Get-ChildItem -LiteralPath $item.FullName -Force -Recurse -Attributes ReparsePoint).Count) {
        throw "清理目标内存在目录链接。$($item.Name)"
    }
}

if ($Preview) {
    $targets | ForEach-Object { $_.FullName.Substring($prefix.Length) }
    return
}

Add-Type -AssemblyName Microsoft.VisualBasic
$ui = [Microsoft.VisualBasic.FileIO.UIOption]::OnlyErrorDialogs
$recycle = [Microsoft.VisualBasic.FileIO.RecycleOption]::SendToRecycleBin
$cancel = [Microsoft.VisualBasic.FileIO.UICancelOption]::ThrowException
foreach ($item in $targets) {
    if ($item.PSIsContainer) {
        [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory($item.FullName, $ui, $recycle, $cancel)
    }
    else {
        [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile($item.FullName, $ui, $recycle, $cancel)
    }
    Write-Host "已移到回收站。$($item.FullName.Substring($prefix.Length))"
}
Write-Host '项目本地数据清理完成。'
