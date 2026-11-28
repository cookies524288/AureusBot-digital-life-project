param([string]$LauncherAssembly)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object Text.UTF8Encoding($false)
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
if ($LauncherAssembly) {
    $assembly = [Reflection.Assembly]::LoadFile((Resolve-Path -LiteralPath $LauncherAssembly).Path)
    $resource = $assembly.GetManifestResourceStream('Aureus.Tray.ico')
    $buffer = New-Object IO.MemoryStream
    try {
        $resource.CopyTo($buffer)
        $icon = 'data:image/x-icon;base64,' + [Convert]::ToBase64String($buffer.ToArray())
    } finally {
        $resource.Dispose()
        $buffer.Dispose()
    }
    $page = $assembly.GetType('LauncherPage', $true)
} else {
    $page = Add-Type -TypeDefinition (Get-Content (Join-Path $root 'scripts/LauncherPage.cs') -Raw -Encoding UTF8) -PassThru -WarningAction SilentlyContinue
    $icon = 'data:image/x-icon;base64,AA=='
}
$build = $page.GetMethod('Build', [Reflection.BindingFlags]'NonPublic,Static')
$samples = [ordered]@{
    loading = @('Aureus 正在启动', '正在等待网页服务就绪。', '1', 'loading', $icon)
    ready = @('Aureus 已启动', '正在打开主页面。', '0;url=about:blank', 'ready', $icon)
    failed = @('Aureus 启动失败', "合成错误 <script> & 摘要`n请检查网页服务。", $null, 'failed', $icon)
    exited = @('Aureus 已退出', '可以关闭这个标签页。', $null, 'exited', $icon)
}
$results = [ordered]@{}
foreach ($entry in $samples.GetEnumerator()) {
    $results[$entry.Key] = $build.Invoke($null, $entry.Value)
}
$results | ConvertTo-Json -Compress
