param()

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object Text.UTF8Encoding($false)
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Add-Type -TypeDefinition (Get-Content (Join-Path $root 'scripts/SupervisorPolicy.cs') -Raw -Encoding UTF8) -WarningAction SilentlyContinue | Out-Null

function New-Decision($policy, [double]$now, [int]$code, [bool]$ready, [bool]$requestedExit, [bool]$requestedRestart) {
    $decision = $policy.RecordExit($now, $code, $ready, $requestedExit, $requestedRestart)
    return [ordered]@{
        action = $decision.Action.ToString()
        delay = $decision.DelaySeconds
        crashes = $decision.CrashCount
        loop = $decision.CrashLoop
    }
}

$results = [ordered]@{}

# 1、2、4、8 秒翻倍；10 分钟内第 5 次停止。
$policy = New-Object SupervisorPolicy
$rows = @()
foreach ($now in @(10.0, 20.0, 30.0, 40.0, 50.0)) {
    $policy.Started($now - 1.0)
    $rows += New-Decision $policy $now 70 $true $false $false
}
$results.backoff = @($rows)

# 每次运行不到 10 分钟、间隔也不到 10 分钟：窗口里只有最近两次，退避继续翻倍并封顶 300 秒。
$policy = New-Object SupervisorPolicy
$rows = @()
foreach ($now in @(0.0, 500.0, 1000.0, 1500.0, 2000.0, 2500.0, 3000.0, 3500.0, 4000.0, 4500.0)) {
    $policy.Started($now - 500.0)
    $rows += New-Decision $policy $now 70 $true $false $false
}
$results.cap = @($rows)

# 稳定运行满 10 分钟后退避清零。
$policy = New-Object SupervisorPolicy
$rows = @()
$policy.Started(0.0)
$rows += New-Decision $policy 10.0 70 $true $false $false
$policy.Started(11.0)
$rows += New-Decision $policy 611.0 70 $true $false $false
$results.stable = @($rows)

# 请求的退出/重启不计数；之后的真正崩溃仍从 1 秒开始。
$policy = New-Object SupervisorPolicy
$rows = @()
$policy.Started(0.0)
$rows += New-Decision $policy 10.0 0 $true $true $false
$policy.Started(11.0)
$rows += New-Decision $policy 20.0 75 $true $false $true
$policy.Started(21.0)
$rows += New-Decision $policy 30.0 70 $true $false $false
$results.requested = @($rows)

# 未就绪就退出不重启，也不计入崩溃次数。
$policy = New-Object SupervisorPolicy
$rows = @()
$policy.Started(0.0)
$rows += New-Decision $policy 10.0 1 $false $false $false
$policy.Started(11.0)
$rows += New-Decision $policy 20.0 70 $true $false $false
$results.not_ready = @($rows)

# 连续崩溃后“重试”清空计数和退避。
$policy = New-Object SupervisorPolicy
$rows = @()
foreach ($now in @(10.0, 20.0, 30.0, 40.0, 50.0)) {
    $policy.Started($now - 1.0)
    $rows += New-Decision $policy $now 70 $true $false $false
}
$policy.Retry()
$policy.Started(60.0)
$rows += New-Decision $policy 70.0 70 $true $false $false
$results.retry = @($rows)

$results | ConvertTo-Json -Depth 6 -Compress
