# Compile the project-local Windows GUI launcher.
param([string]$OutputPath = (Join-Path (Split-Path -Parent $PSScriptRoot) 'Aureus.exe'))

$ErrorActionPreference = 'Stop'
$compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$source = Join-Path $PSScriptRoot 'WindowsLauncher.cs'
$control = Join-Path $PSScriptRoot 'LauncherControl.cs'
$window = Join-Path $PSScriptRoot 'LauncherWindow.cs'
$page = Join-Path $PSScriptRoot 'LauncherPage.cs'
$policy = Join-Path $PSScriptRoot 'SupervisorPolicy.cs'
$icon = Join-Path (Split-Path -Parent $PSScriptRoot) 'assets\logo\aureus-rounded.ico'

$startup = Join-Path (Split-Path -Parent $PSScriptRoot) 'aureus/web/static/startup-shell.html'

& $compiler /nologo /target:winexe /codepage:65001 /reference:System.Windows.Forms.dll /reference:System.Drawing.dll /reference:System.Management.dll /reference:System.Web.Extensions.dll "/resource:$icon,Aureus.Tray.ico" "/resource:$startup,Aureus.Startup.html" "/win32icon:$icon" "/out:$OutputPath" $source $control $window $page $policy
if ($LASTEXITCODE -ne 0) {
    throw "Launcher compilation failed (exit $LASTEXITCODE)."
}
