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
$buildActions = $page.GetMethod('BuildWithActions', [Reflection.BindingFlags]'NonPublic,Static')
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
$actions = "<a href='http://127.0.0.1:9/action/restart/token'>立即重启</a><a href='http://127.0.0.1:9/action/stop/token'>停止</a>"
$results.waiting = $buildActions.Invoke($null, @('Aureus 异常退出', "时间：2026-11-29 11:00:00`n异常：RuntimeError`n位置：main.py:1`n任务：aureus-heartbeat`n日志：C:\logs\aureus.log`n5 秒后自动重启。", '1', 'waiting', $icon, $actions, '可以关闭这个标签页；启动器仍在后台等待。'))
$retryActions = "<a href='http://127.0.0.1:9/action/retry/token'>重试</a><a href='http://127.0.0.1:9/action/stop/token'>停止</a>"
$results.crashloop = $buildActions.Invoke($null, @('Aureus 连续崩溃', "时间：2026-11-29 11:00:00`n异常：RuntimeError`n位置：main.py:1`n任务：aureus-heartbeat`n日志：C:\logs\aureus.log`n连续崩溃，已停止自动重启。", $null, 'crashloop', $icon, $retryActions, '处理完以后可以在托盘点“重试”。'))
$results | ConvertTo-Json -Compress
