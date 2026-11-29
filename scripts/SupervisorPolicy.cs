// 崩溃后的重启策略：纯逻辑，不碰进程和界面，方便表驱动测试（D205）。
// 退避基数、封顶、稳定运行清零和连续崩溃窗口都是具名常量；时间由调用方用 Stopwatch 传入。
using System;
using System.Collections.Generic;

public enum SupervisorAction
{
    Stop,
    Restart
}

/// <summary>一次退出后的结论：停下，或者等待若干秒后重启。</summary>
public sealed class SupervisorDecision
{
    private SupervisorDecision(
        SupervisorAction action,
        int delaySeconds,
        int crashCount,
        bool crashLoop
    )
    {
        Action = action;
        DelaySeconds = delaySeconds;
        CrashCount = crashCount;
        CrashLoop = crashLoop;
    }

    public SupervisorAction Action { get; private set; }
    public int DelaySeconds { get; private set; }
    public int CrashCount { get; private set; }
    public bool CrashLoop { get; private set; }

    public static SupervisorDecision Restart(int delaySeconds, int crashCount)
    {
        return new SupervisorDecision(SupervisorAction.Restart, delaySeconds, crashCount, false);
    }

    public static SupervisorDecision Stop(int crashCount, bool crashLoop)
    {
        return new SupervisorDecision(SupervisorAction.Stop, 0, crashCount, crashLoop);
    }
}

/// <summary>就绪过的子进程异常退出后的退避重启和连续崩溃判定（D205 第 4 条）。</summary>
public sealed class SupervisorPolicy
{
    public const int BackoffBaseSeconds = 1;
    public const int BackoffMaxSeconds = 300;
    public const int StableRunSeconds = 600;
    public const int CrashWindowSeconds = 600;
    public const int CrashLimit = 5;

    private readonly List<double> crashTimes = new List<double>();
    private double startedAt;
    private int consecutiveCrashes;

    /// <summary>子进程启动时调用，用来判断这次运行是否稳定满 10 分钟。</summary>
    public void Started(double nowSeconds)
    {
        startedAt = nowSeconds;
    }

    /// <summary>
    /// 记录一次退出并给出结论。
    /// 请求的退出/重启、未就绪的退出都不计入崩溃；稳定运行满 10 分钟后连续崩溃次数清零。
    /// </summary>
    public SupervisorDecision RecordExit(
        double nowSeconds,
        int exitCode,
        bool wasReady,
        bool requestedExit,
        bool requestedRestart
    )
    {
        if (requestedRestart)
            return SupervisorDecision.Restart(0, consecutiveCrashes);
        if (requestedExit || exitCode == 0)
            return SupervisorDecision.Stop(consecutiveCrashes, false);
        if (!wasReady)
            return SupervisorDecision.Stop(consecutiveCrashes, false);
        if (nowSeconds - startedAt >= StableRunSeconds)
        {
            consecutiveCrashes = 0;
            crashTimes.Clear();
        }
        consecutiveCrashes++;
        crashTimes.Add(nowSeconds);
        PruneCrashWindow(nowSeconds);
        if (crashTimes.Count >= CrashLimit)
            return SupervisorDecision.Stop(consecutiveCrashes, true);
        return SupervisorDecision.Restart(DelaySeconds(consecutiveCrashes), consecutiveCrashes);
    }

    /// <summary>维护者点“重试”：清空退避和连续崩溃窗口，重新开始。</summary>
    public void Retry()
    {
        consecutiveCrashes = 0;
        crashTimes.Clear();
    }

    public int ConsecutiveCrashes
    {
        get { return consecutiveCrashes; }
    }

    public int WindowCrashCount
    {
        get { return crashTimes.Count; }
    }

    private void PruneCrashWindow(double nowSeconds)
    {
        double cutoff = nowSeconds - CrashWindowSeconds;
        crashTimes.RemoveAll(delegate(double moment) { return moment < cutoff; });
    }

    private static int DelaySeconds(int crashCount)
    {
        int delay = BackoffBaseSeconds;
        for (int index = 1; index < crashCount && delay < BackoffMaxSeconds; index++)
        {
            delay *= 2;
            if (delay > BackoffMaxSeconds)
                delay = BackoffMaxSeconds;
        }
        return delay;
    }
}
