# Compile the project-local Windows GUI launcher.
param(
    [string]$OutputPath = (Join-Path (Split-Path -Parent $PSScriptRoot) 'Aureus.exe'),
    [switch]$Portable
)

$ErrorActionPreference = 'Stop'
$compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$source = Join-Path $PSScriptRoot 'WindowsLauncher.cs'
$manifest = Join-Path $PSScriptRoot 'WindowsLauncher.manifest'
$runtime = Join-Path $PSScriptRoot 'DesktopRuntime.cs'
$desktop = Join-Path $PSScriptRoot 'DesktopWindow.cs'
$control = Join-Path $PSScriptRoot 'LauncherControl.cs'
$window = Join-Path $PSScriptRoot 'LauncherWindow.cs'
$page = Join-Path $PSScriptRoot 'LauncherPage.cs'
$policy = Join-Path $PSScriptRoot 'SupervisorPolicy.cs'
$icon = Join-Path (Split-Path -Parent $PSScriptRoot) 'assets\logo\aureus-rounded.ico'

$startup = Join-Path (Split-Path -Parent $PSScriptRoot) 'aureus/web/static/startup-shell.html'

# Ship only the .NET Framework and x64 loader subset of Microsoft.Web.WebView2 1.0.3179.45.
$sdk = Join-Path $PSScriptRoot 'webview2'
$dependencies = @{
    'Microsoft.Web.WebView2.Core.dll' = '4A4EFDF712CEEA4050EB2252EC2A9136CDCF32B9BFBB3AD58D79396F36E9665D'
    'Microsoft.Web.WebView2.WinForms.dll' = '5705967F8BD1D711CFD48BDC9970EE491D7E96E4CD618A7BA41A534887CFBF5F'
    'WebView2Loader.dll' = '1970AE5E398666304483203DAE64F8BC3327811114AE38BB3484ECBCE1386B41'
}
$sha256 = [Security.Cryptography.SHA256]::Create()
try {
    foreach ($name in $dependencies.Keys) {
        $hash = $sha256.ComputeHash([IO.File]::ReadAllBytes((Join-Path $sdk $name)))
        if ([BitConverter]::ToString($hash).Replace('-', '') -ne $dependencies[$name]) {
            throw "Unexpected WebView2 SDK binary: $name"
        }
    }
} finally {
    $sha256.Dispose()
}
$OutputPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputPath)
$destination = Join-Path (Split-Path -Parent $OutputPath) 'scripts\webview2'
if ($destination -ne $sdk) {
    New-Item -Type Directory -Force -Path $destination | Out-Null
    foreach ($name in (@($dependencies.Keys) + 'LICENSE.txt' + 'NOTICE.txt')) {
        Copy-Item -LiteralPath (Join-Path $sdk $name) -Destination $destination
    }
}

$extra = @()
if ($Portable) {
    $extra = @('/define:PORTABLE', (Join-Path $PSScriptRoot 'PortableLaunch.cs'))
}
& $compiler /nologo /target:winexe /platform:x64 /codepage:65001 `
    /reference:System.Windows.Forms.dll /reference:System.Drawing.dll `
    /reference:System.Management.dll /reference:System.Web.Extensions.dll `
    "/reference:$sdk\Microsoft.Web.WebView2.Core.dll" "/reference:$sdk\Microsoft.Web.WebView2.WinForms.dll" `
    "/resource:$icon,Aureus.Tray.ico" "/resource:$startup,Aureus.Startup.html" `
    "/win32icon:$icon" "/win32manifest:$manifest" "/out:$OutputPath" `
    @extra $source $runtime $desktop $control $window $page $policy
if ($LASTEXITCODE -ne 0) {
    throw "Launcher compilation failed (exit $LASTEXITCODE)."
}
