param([string]$Python = 'python')

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$venv = Join-Path $projectRoot '.venv'
$venvPython = Join-Path $venv 'Scripts\python.exe'

if (-not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
    & $Python -c "import sys; assert sys.version_info >= (3, 11), 'Python 3.11+ required'; assert sys.maxsize > 2**32, '64-bit Python required'"
    if ($LASTEXITCODE -ne 0) { throw '请先安装 64 位 Python 3.11 或更高版本。' }
    & $Python -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw '创建项目虚拟环境失败。' }
}

& $venvPython -m pip install --disable-pip-version-check -r (Join-Path $projectRoot 'requirements.txt')
if ($LASTEXITCODE -ne 0) { throw '安装依赖失败，请检查网络和上面的 pip 输出。' }
& $venvPython -X utf8 -B -c "import tkinter, qrcode; from PIL import Image, ImageTk; t = tkinter.Tcl(); print('Tkinter', t.eval('info patchlevel')); print('Pillow', Image.__version__); print('二维码', qrcode.make('demo').size)"
if ($LASTEXITCODE -ne 0) { throw 'Tkinter、Pillow 或 qrcode 加载失败，请检查 Python 安装。' }

Push-Location -LiteralPath $projectRoot
try {
    & $venvPython -X utf8 -B -m copilot validate 'samples/job_demo_1-7.json'
    if ($LASTEXITCODE -ne 0) { throw '样例校验失败。' }
}
finally {
    Pop-Location
}

# 数据文件与 MAA 检查（缺失只提示，不阻塞离线功能）
foreach ($relative in @('data\operators.json', 'data\stages.json', 'data\module_branches.json')) {
    if (-not (Test-Path -LiteralPath (Join-Path $projectRoot $relative) -PathType Leaf)) {
        throw "缺少数据文件：$relative。请重新解压完整项目，或运行 scripts 下的裁剪脚本。"
    }
}

$maaDir = $null
if (Test-Path -LiteralPath (Join-Path $projectRoot 'tools\MAA\MAA.exe') -PathType Leaf) {
    $maaDir = 'tools\MAA'
}
elseif (Test-Path -LiteralPath (Join-Path $projectRoot 'config\maa.local.json') -PathType Leaf) {
    $maaDir = 'config\maa.local.json 指定的目录'
}

if ($maaDir) {
    Write-Host "MAA：已找到（$maaDir）。首次使用前在 MAA 里配置一次 ADB 连接。"
}
else {
    Write-Host 'MAA：未找到。只查看 BOX / 找作业可以继续；执行作业前请把 MAA 放到 tools\MAA 或配置 config\maa.local.json。' -ForegroundColor Yellow
}

Write-Host '环境检查完成。双击项目根目录的 launch-gui.cmd 启动。'
Write-Host '下载地址与版本见 docs\下载清单.md。'
