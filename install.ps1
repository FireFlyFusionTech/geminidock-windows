#Requires -Version 7.0
<#
.SYNOPSIS
Install GeminiDock Silent into an existing Python and optionally register a workspace.
.EXAMPLE
.\install.ps1 -Python 'C:\Python311\python.exe' -DryRun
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
$PSNativeCommandUseErrorActionPreference = $false
if (-not $IsWindows) { throw '需要 Windows 和 PowerShell 7。' }
$resolver = Join-Path $PSScriptRoot 'scripts\python.ps1'
try {
    $exe = & $resolver -Python $Python
} catch {
    if (!$Interactive) { throw }
    Write-Host $_.Exception.Message
    $exe = $null
}
if ($Interactive) {
    do {
        if (!$exe) {
            $path = (Read-Host '输入已有 python.exe 的完整路径，留空取消').Trim().Trim('"')
            if (!$path) { throw '已取消，未执行安装。' }
            $exe = & $resolver -Python $path
        }
        Write-Host "使用已有 Python   $exe"
        Write-Host '安装可能改变此 Python 中已有的包版本。'
        Write-Host '1  仅安装并自检    2  接入只读探针    3  接入已授权的 Gemini 文件夹    P  更换 Python'
        $choice = Read-Host '选择模式，回车默认 1'
        if ($choice -eq 'P') { $exe = $null }
    } while (!$exe)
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
} else { Write-Host "使用已有 Python   $exe" }
if ($Probe -and $Mount) { throw '-Probe 和 -Mount 只能选一个。' }
if ($Agent -and !$Mount -and !$Probe) { throw '请指定 -Probe 验证连接，或用 -Mount 指定已授权目录。' }
if ($Mount) { $Mount = (Resolve-Path -LiteralPath $Mount).Path }
foreach ($item in 'pyproject.toml','src\onboarding.py','tools\run_host.py','tools\run_mcp.py','scripts\setup-agent.ps1') {
    if (!(Test-Path -LiteralPath (Join-Path $PSScriptRoot $item) -PathType Leaf)) { throw "缺少 $item" }
}

# Check only this project's requirements. Unrelated packages in a shared
# interpreter must not prevent a working MCP service from being registered.
$check = @'
import importlib.metadata as md, importlib.util, pathlib, sys, tomllib
try:
    from packaging.requirements import Requirement
except ImportError:
    from pip._vendor.packaging.requirements import Requirement

root = pathlib.Path(sys.argv[1])
project = tomllib.loads((root / "pyproject.toml").read_text("utf-8"))["project"]
spec = importlib.util.find_spec("geminidock_silent")
if not (spec and spec.origin and pathlib.Path(spec.origin) == root / "src" / "__init__.py"):
    print("  当前源码尚未在此 Python 中注册为可编辑安装")
requirements = [project["name"] + "==" + project["version"], *project["dependencies"],
                *project["optional-dependencies"]["windows"]]
for req in map(Requirement, requirements):
    if req.marker and not req.marker.evaluate():
        continue
    try:
        version = md.version(req.name)
    except md.PackageNotFoundError:
        version = None
    if not version or version not in req.specifier:
        print(f'  {req.name}  {version or "未安装"} -> {req.specifier}')
'@
$changes = & $exe -I -B -X utf8 -c $check $PSScriptRoot
if ($LASTEXITCODE -ne 0) { throw '无法检查项目依赖。请检查所选 Python 和 pip。' }
$changes | Out-Host
$install = $changes -or $Upgrade
if ($install) { Write-Host '将直接在所选 Python 中可编辑安装本项目及 Windows 依赖，可能改变已有包版本。' }
if ($DryRun) {
    Write-Host '仅预览。未安装、保存路径或注册宿主。'
    if ($Probe -or $Mount) {
        $mode = if ($Probe) { 'probe' } else { 'm6-quick' }
        Write-Host "工作区 $env:LOCALAPPDATA\GeminiDockSilent\workspaces\gd-$mode-$Name\host"
        if (!$Agent) { $Agent = 'Antigravity' }
        Write-Host "宿主 $Agent   挂载 $Mount"
    }
    return
}
if ($install) {
    Push-Location -LiteralPath $PSScriptRoot
    try {
        & $exe -I -B -X utf8 -m pip install --disable-pip-version-check --no-input -q -e '.[windows]' | Out-Host
        if ($LASTEXITCODE -ne 0) { throw '安装失败，请检查所选 Python 的 pip、写权限和依赖源。' }
    } finally { Pop-Location }
    $remaining = & $exe -I -B -X utf8 -c $check $PSScriptRoot
    if ($LASTEXITCODE -ne 0 -or $remaining) { throw "安装后的模块路径或版本不匹配。$remaining" }
}
& $exe -I -B -X utf8 -m geminidock_silent.onboarding verify | Out-Host
if ($LASTEXITCODE -ne 0) { throw 'MCP 自检失败，尚未注册宿主。' }

if ($Probe -or $Mount) {
    $options = @{ Name=$Name; Probe=$Probe; Mount=$Mount; Python=$exe }
    if ($Agent) { $options.Agent = $Agent }
    & "$PSScriptRoot\scripts\setup-agent.ps1" @options
}
$record = & $resolver -SettingsPath
$null = New-Item -ItemType Directory -Force -Path (Split-Path -Parent $record)
Set-Content -LiteralPath $record -Value $exe -Encoding utf8NoBOM
if (!$Probe -and !$Mount) {
    Write-Host '安装完成。先运行 .\scripts\setup-agent.ps1 -Probe，或用 -Mount 指定已授权的文件夹。'
}
