#Requires -Version 7.0
<#
.SYNOPSIS
Return the absolute path of the existing Python used by this checkout.
#>
[CmdletBinding()]
param([string]$Python, [switch]$SettingsPath)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
# Scope the selection to this checkout and Windows user, outside the source tree.
$checkout = (Split-Path -Parent $PSScriptRoot).ToUpperInvariant()
$hash = [Security.Cryptography.SHA256]::Create()
try {
    $key = [BitConverter]::ToString($hash.ComputeHash([Text.Encoding]::UTF8.GetBytes($checkout))).Replace('-', '')
} finally { $hash.Dispose() }
$record = Join-Path $env:LOCALAPPDATA "GeminiDockSilent\interpreters\$key.txt"
if ($SettingsPath) { return $record }
if (!$Python -and !(Test-Path -LiteralPath $record)) {
    # Read older selections until the next successful installation.
    $record = Join-Path $PSScriptRoot '..\.lab\python.txt'
}
if (!$Python -and (Test-Path -LiteralPath $record -PathType Leaf)) {
    $Python = ([IO.File]::ReadAllText($record)).Trim()
    if (![IO.Path]::IsPathFullyQualified($Python)) {
        throw '保存的 Python 路径无效。请用 .\install.ps1 -Python <python.exe 完整路径> 重新选择。'
    }
}

function Get-GeminiDockInterpreter([string]$Path) {
    if (!(Test-Path -LiteralPath $Path -PathType Leaf)) { return }
    $file = (Get-Item -LiteralPath $Path).FullName
    if ([IO.Path]::GetFileName($file) -notmatch '^python(?:3(?:\.\d+)?t?)?\.exe$') { return }
    # JSON escapes non-ASCII paths even with a legacy Windows console code page.
    $result = & $file -I -B -c 'import json,sys; print(json.dumps(sys.executable)); sys.exit(sys.version_info < (3,11))'
    if ($LASTEXITCODE -eq 0) { return ($result | ConvertFrom-Json) }
}

if ($Python) {
    $exe = Get-GeminiDockInterpreter $Python
    if (!$exe) { throw "需要可用的 Python 3.11+，请用 -Python 指定已有的 python.exe。当前路径 $Python" }
    return $exe
}

# Prefer the caller's PATH (including activated Conda). Skip the Store alias.
foreach ($cmd in Get-Command python.exe -CommandType Application -All -ErrorAction SilentlyContinue) {
    if ($cmd.Source -like '*\Microsoft\WindowsApps\*') { continue }
    $exe = Get-GeminiDockInterpreter $cmd.Source
    if ($exe) { return $exe }
}
# Only enumerate installed runtimes. Never ask the launcher to fetch Python.
$launcher = Get-Command py.exe -CommandType Application -ErrorAction SilentlyContinue
if ($launcher) {
    foreach ($line in (& $launcher.Source -0p)) {
        if ($line -match '([A-Z]:\\.+\\python(?:3(?:\.\d+)?t?)?\.exe)\s*$') {
            $exe = Get-GeminiDockInterpreter $Matches[1]
            if ($exe) { return $exe }
        }
    }
}
throw '未找到已有的 Python 3.11+。请用 .\install.ps1 -Python <python.exe 完整路径> 指定。'
