#Requires -Version 7.0
<#
.SYNOPSIS
Register one isolated GeminiDock workspace, inspect it or reverse its registration.
.EXAMPLE
.\scripts\setup-agent.ps1 -Agent Antigravity -Mount D:\GeminiExchange
.EXAMPLE
.\scripts\setup-agent.ps1 -Action Watch
.EXAMPLE
.\scripts\setup-agent.ps1 -Probe -Action Rollback
#>
[CmdletBinding()]
param(
    [ValidateSet('Antigravity','Codex','Claude','Cursor')][string]$Agent,
    [ValidatePattern('^[a-z0-9][a-z0-9-]{0,31}$')][string]$Name = 'main',
    [ValidateSet('Install','Doctor','Watch','End','Approve','Revoke','Pause','Rollback')]
    [string]$Action = 'Install',
    [string]$Mount,
    [switch]$Probe,
    [switch]$DryRun,
    [ValidateRange(1,860)][int]$Seconds = 820,
    [long]$Token,
    [ValidateSet('dispatch','followup')][string]$Tool,
    [string]$Request
)
$ErrorActionPreference = 'Stop'
if (!$IsWindows) { throw '需要 Windows 和 PowerShell 7。' }
$root = Split-Path -Parent $PSScriptRoot
$exe = Join-Path $root '.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $exe -PathType Leaf)) { throw '请先运行根目录的 install.ps1。' }
& $exe -I -B -c 'import pathlib,sys,geminidock_silent as g; sys.exit(pathlib.Path(g.__file__).parent != pathlib.Path(sys.argv[1]) / "src")' $root
if ($LASTEXITCODE -ne 0) { throw '解释器没有指向当前源码，请先运行 .\install.ps1 -Upgrade。' }
if ($Action -eq 'Install' -and !$Probe -and !$Mount) { throw '请指定 -Probe 或 -Mount 已授权的目录。' }
if ($Probe -and $Mount) { throw '-Probe 和 -Mount 只能选一个。' }
if (($Mount -or $DryRun) -and $Action -ne 'Install') { throw '只有 Install 支持 -DryRun 和 -Mount。' }
if ($Action -eq 'Approve' -and (!$Tool -or !$Request)) { throw '批准需要 -Tool 和 -Request。' }
if ($Action -ne 'Approve' -and ($Tool -or $Request)) { throw '只有 Approve 支持 -Tool 和 -Request。' }
if ($Action -eq 'End' -and $Token -le 0) { throw '请指定观察器启动时输出的 -Token。' }
$argv = @('-I','-B','-X','utf8','-u','-m','geminidock_silent.onboarding',
          $Action.ToLowerInvariant(),'--name',$Name.ToLowerInvariant())
if ($Agent) { $argv += @('--agent',$Agent.ToLowerInvariant()) }
if ($Probe) { $argv += '--probe' }
if ($DryRun) { $argv += '--dry-run' }
if ($Mount) { $argv += @('--mount',(Resolve-Path -LiteralPath $Mount).Path) }
if ($Action -eq 'End') { $argv += @('--token',"$Token") }
if ($Action -eq 'Approve') {
    $argv += @('--tool',$Tool.ToLowerInvariant(),'--request',(Resolve-Path -LiteralPath $Request).Path)
}
if ($Action -eq 'Watch') {
    & $exe @argv --seconds $Seconds
    if ($LASTEXITCODE -ne 0) { throw '观察器已中止，请核对桌面交接和原任务状态。' }
    return
}

$json = & $exe @argv
if ($LASTEXITCODE -ne 0) { throw "操作 $Action 未完成。请查看上方错误并保留原工作区。" }
if ($json) {
    $result = $json | ConvertFrom-Json -Depth 32
    if ($Action -eq 'Install' -and !$DryRun) {
        Write-Host "请在 $($result.agent) 中打开 $($result.workspace)"
        Write-Host "请先调用 geminidock-silent 的 status({})，预期 mode=$($result.mode)。"
    }
    $result
}
