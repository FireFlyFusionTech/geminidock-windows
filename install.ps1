#Requires -Version 7.0
<#
.SYNOPSIS
Install GeminiDock Silent in this checkout and optionally register a workspace.
.EXAMPLE
.\install.ps1 -Probe -Agent Codex
.EXAMPLE
.\install.ps1 -Mount D:\GeminiExchange -Agent Antigravity
#>
[CmdletBinding()]
param(
    [string]$Python,
    [ValidateSet('Antigravity','Codex','Claude','Cursor')][string]$Agent,
    [ValidatePattern('^[a-z0-9][a-z0-9-]{0,31}$')][string]$Name = 'main',
    [string]$Mount,
    [switch]$Probe,
    [switch]$Interactive,
    [switch]$DryRun,
    [switch]$Upgrade
)
$ErrorActionPreference = 'Stop'
# The environment check uses exit code 1 to request an editable install.
$PSNativeCommandUseErrorActionPreference = $false
if (-not $IsWindows) { throw '需要 Windows 和 PowerShell 7。' }
if ($Interactive) {
    Write-Host '1  仅安装并自检    2  接入只读探针    3  接入已授权的 Gemini 文件夹'
    $choice = Read-Host '选择模式，回车默认 1'
    if ($choice -notin '','1','2','3') { throw '已取消，未执行安装。' }
    if ($choice -in '2','3') {
        $hosts = @('Antigravity','Codex','Claude','Cursor')
        $pick = Read-Host '1 Antigravity   2 Codex   3 Claude Code   4 Cursor，回车默认 1'
        if (!$pick) { $pick = '1' }
        if ($pick -notin '1','2','3','4') { throw '无效宿主。' }
        $Agent = $hosts[[int]$pick - 1]
        if ($choice -eq '2') { $Probe = $true }
        else {
            Write-Host '请先在 Gemini 授权专用目录，打开未选目录的空白对话，保持后台且未最小化。'
            $Mount = (Read-Host '输入已授权目录的完整路径').Trim('"')
        }
    }
}
if ($Probe -and $Mount) { throw '-Probe 和 -Mount 只能选一个。' }
if ($Agent -and !$Mount -and !$Probe) { throw '请指定 -Probe 验证连接，或用 -Mount 指定已授权目录。' }
if ($Mount) { $Mount = (Resolve-Path -LiteralPath $Mount).Path }
foreach ($item in 'pyproject.toml','src\onboarding.py','tools\run_host.py','tools\run_mcp.py','scripts\setup-agent.ps1') {
    if (!(Test-Path -LiteralPath (Join-Path $PSScriptRoot $item) -PathType Leaf)) { throw "缺少 $item" }
}

$envDir = Join-Path $PSScriptRoot '.venv'
$exe = Join-Path $envDir 'Scripts\python.exe'
$new = !(Test-Path -LiteralPath $envDir)
if (!$new) {
    if (((Get-Item -LiteralPath $envDir -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        !(Test-Path -LiteralPath "$envDir\pyvenv.cfg" -PathType Leaf) -or
        !(Test-Path -LiteralPath $exe -PathType Leaf)) {
        throw '现有 .venv 不是可用的独立虚拟环境，已保留原目录。'
    }
}
$base = $exe
$launcherArgs = @()
if ($new) {
    if ($Python) { $base = (Resolve-Path -LiteralPath $Python).Path }
    elseif (Get-Command py.exe -CommandType Application -ErrorAction SilentlyContinue) {
        $base = (Get-Command py.exe -CommandType Application).Source
        $launcherArgs = @('-3')
    } else {
        $base = (Get-Command python.exe -CommandType Application -ErrorAction SilentlyContinue |
            Where-Object Source -NotLike '*\Microsoft\WindowsApps\*' | Select-Object -First 1).Source
    }
}
if (!$base) { throw '未找到 Python 3.11+。请使用 -Python 指定 python.exe 的绝对路径。' }
$version = & $base @launcherArgs -I -B -c 'import sys; print(sys.version.split()[0]); sys.exit(sys.version_info < (3,11))'
if ($LASTEXITCODE -ne 0) { throw '需要 Python 3.11+。已有 .venv 时请先检查其解释器。' }
Write-Host "Python $version   $base"
Write-Host "虚拟环境 $envDir"
if ($DryRun) {
    Write-Host '预览模式。将检查或安装当前项目和 Windows 依赖，执行只读 MCP 自检。'
    if ($Probe -or $Mount) {
        $mode = if ($Probe) { 'probe' } else { 'm6-quick' }
        Write-Host "工作区 $env:LOCALAPPDATA\GeminiDockSilent\workspaces\gd-$mode-$Name\host"
        if (!$Agent) { $Agent = 'Antigravity' }
        Write-Host "宿主 $Agent   挂载 $Mount"
    }
    return
}

if ($new) {
    & $base @launcherArgs -I -B -m venv $envDir
    if ($LASTEXITCODE -ne 0) { throw '创建 .venv 失败，请检查 Python venv 和 ensurepip。' }
}
$check = @'
import importlib.metadata as md, importlib.util, pathlib, sys, tomllib
root = pathlib.Path(sys.argv[1])
if pathlib.Path(sys.prefix) != root / ".venv" or sys.prefix == sys.base_prefix:
    sys.exit(2)
spec = importlib.util.find_spec("geminidock_silent")
if spec is None or not spec.origin or pathlib.Path(spec.origin) != root / "src" / "__init__.py":
    sys.exit(1)
try:
    project = tomllib.loads((root / "pyproject.toml").read_text("utf-8"))["project"]
    sys.exit(int(not (md.version("geminidock-silent") == project["version"]
        and md.version("mcp") == "2.3.0" and md.version("comtypes") == "1.5.1"
        and md.version("psutil").startswith("7."))))
except md.PackageNotFoundError:
    sys.exit(1)
'@
& $exe -I -B -X utf8 -c $check $PSScriptRoot
if ($LASTEXITCODE -eq 2) { throw '虚拟环境身份不符，未安装依赖。' }
if ($LASTEXITCODE -ne 0 -or $Upgrade) {
    Push-Location -LiteralPath $PSScriptRoot
    try {
        & $exe -I -B -m pip install --disable-pip-version-check --no-input -e '.[windows]' | Out-Host
        if ($LASTEXITCODE -ne 0) { throw '安装失败，请检查依赖源和网络后重试。' }
    } finally { Pop-Location }
    & $exe -I -B -X utf8 -c $check $PSScriptRoot
    if ($LASTEXITCODE -ne 0) { throw '安装后的模块路径或版本不匹配。' }
}
& $exe -I -B -m pip check | Out-Host
if ($LASTEXITCODE -ne 0) { throw '依赖不完整，请检查 .venv 后用 -Upgrade 重装。' }
& $exe -I -B -X utf8 -m geminidock_silent.onboarding verify | Out-Host
if ($LASTEXITCODE -ne 0) { throw 'MCP 自检失败，尚未注册宿主。' }

if ($Probe -or $Mount) {
    $options = @{ Name=$Name; Probe=$Probe; Mount=$Mount }
    if ($Agent) { $options.Agent = $Agent }
    & "$PSScriptRoot\scripts\setup-agent.ps1" @options
} else {
    Write-Host '安装完成。先运行 .\scripts\setup-agent.ps1 -Probe，或用 -Mount 指定已授权的文件夹。'
}
