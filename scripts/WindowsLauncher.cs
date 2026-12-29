// Windows GUI entry point. The Python environment lives next to the launcher.
using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;

internal static class WindowsLauncher
{
    private const int RestartExitCode = 75;
    // 托盘点了重启/退出后，子进程超过宽限还没退出就结束它（D144）。
    private const int RestartGraceSeconds = 180;
    // 退出宽限要覆盖默认的 shutdown_grace_seconds=60，不能再是 30 秒（D186）。
    private const int ExitGraceSeconds = 180;
    // Python 在异常退出时打印的摘要行；后面是 base64 的小段 JSON（D205）。
    private const string CrashSummaryPrefix = "AUREUS_CRASH_SUMMARY=";
    // 等待重启期间界面每秒刷新一次，状态也按这个节奏更新。
    private const int SupervisorPollMilliseconds = 100;

    [STAThread]
    private static int Main(string[] args)
    {
        string root = AppDomain.CurrentDomain.BaseDirectory;
#if PORTABLE
        string python = Path.Combine(root, @"runtime\pythonw.exe");
#else
        string python = Path.Combine(root, @".venv\Scripts\pythonw.exe");
#endif
        try
        {
            bool createdNew;
            using (var mutex = new Mutex(true, LauncherControl.MutexNameFor(root), out createdNew))
            {
                if (!createdNew)
                {
                    // 第二个启动器只请求打开已有页面，不启动第二套 Python（D186 第 2 条）。
                    if (LauncherControl.TryActivateExisting(root))
                        return 0;
                    MessageBox.Show(
                        "另一个 Aureus 启动器正在运行，但未能通过本地控制打开已有页面。\n"
                            + "请稍后再试；如果一直这样，请在任务管理器确认后结束旧的启动器。",
                        "Aureus 启动",
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Warning
                    );
                    return 1;
                }
                DesktopRuntime.Initialize();
                Application.EnableVisualStyles();
#if PORTABLE
                if (!File.Exists(python))
                    throw new FileNotFoundException("缺少独立运行环境，请将发行包完整解压到新目录。");
                if (!PortableLaunch.Prepare(root, ref args))
                    return 0;
#endif
                // One message loop owns the desktop across every host restart and attachment.
                using (var window = new LauncherWindow())
                using (var context = new ApplicationContext())
                {
                    int result = 1;
                    EventHandler start = null;
                    start = async delegate
                    {
                        Application.Idle -= start;
                        result = await Launch(args, root, python, window);
                        context.ExitThread();
                    };
                    Application.Idle += start;
                    Application.Run(context);
                    return result;
                }
            }
        }
        catch (Exception error)
        {
            MessageBox.Show(error.Message, "Aureus 启动失败", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }

    private static async Task<int> Launch(string[] args, string root, string python, LauncherWindow window)
    {
        try
        {
            if (!File.Exists(python))
                throw new FileNotFoundException("请先在项目目录运行 uv sync。");
            if (args.Length > 1 || (args.Length == 1 && args[0] != "--fake"))
                throw new ArgumentException("启动器支持的参数为 --fake。");

            // C# 只监管 host；worker 由 host 启动并仍受同一个 Job Object 约束（D248）。
            var info = new ProcessStartInfo(python, "-m aureus.cli.host --tray --owner-pid " + Process.GetCurrentProcess().Id)
            {
                WorkingDirectory = root,
                UseShellExecute = false,
                RedirectStandardInput = true,
                RedirectStandardOutput = true
            };
            if (args.Length == 1)
                info.Arguments += " --fake";
            string arguments = info.Arguments;
            var requests = new LauncherRequestQueue();
            // Job 和管道在多次内核重启之间保持同一个实例（D204 第 2 条）。
            using (var job = new LauncherJob())
            using (var control = new LauncherControl(root, requests.Post))
            {
                control.Start();
                var policy = new SupervisorPolicy();
                var supervisorClock = Stopwatch.StartNew();
                while (true)
                {
                    policy.Started(supervisorClock.Elapsed.TotalSeconds);
                    Process started = Process.Start(info);
                    if (started == null)
                        throw new InvalidOperationException("无法启动 Python 进程。");
                    try
                    {
                        job.Assign(started);
                    }
                    catch
                    {
                        // 不能留下不受 Job 托管的 Python 进程。
                        KillProcessTree(started);
                        started.Dispose();
                        throw;
                    }
                    using (started)
                    {
                        var status = new ChildStatus();
                        requests.ResetBusy();
                        await RunTray(started, window, status, requests);
                        started.WaitForExit();
                        if (status.Attached)
                        {
                            Process owner;
                            try { owner = Process.GetProcessById(status.Owner); }
                            catch (ArgumentException)
                            {
                                window.Failure("正在运行的 Aureus 实例已退出，请重新打开。");
                                return 1;
                            }
                            using (owner)
                            {
                                window.Ready(status.Url);
                                await WaitForOwner(owner, window, requests);
                            }
                            return 0;
                        }
                        bool ready = Volatile.Read(ref status.Url) != null;
                        bool requestedRestart = status.KilledForRestart
                            || started.ExitCode == RestartExitCode;
                        bool requestedExit = status.KilledForExit
                            || (!requestedRestart && started.ExitCode == 0);
                        SupervisorDecision decision = policy.RecordExit(
                            supervisorClock.Elapsed.TotalSeconds,
                            started.ExitCode,
                            ready,
                            requestedExit,
                            requestedRestart
                        );
                        if (decision.Action == SupervisorAction.Restart)
                        {
                            if (decision.DelaySeconds > 0)
                            {
                                window.ShowWaiting(CrashDetails(status), decision.DelaySeconds, true);
                                string action = await WaitForSupervisorAction(
                                    window,
                                    requests,
                                    supervisorClock,
                                    decision.DelaySeconds
                                );
                                if (action == "stop")
                                {
                                    return 0;
                                }
                            }
                            window.Starting();
                            info.Arguments = arguments + " --restarted";
                            continue;
                        }
                        if (decision.CrashLoop)
                        {
                            window.ShowCrashLoop(CrashDetails(status), true);
                            string action = await WaitForSupervisorAction(window, requests, supervisorClock, null);
                            if (action == "retry" || action == "restart")
                            {
                                policy.Retry();
                                window.Starting();
                                info.Arguments = arguments + " --restarted";
                                continue;
                            }
                            return 0;
                        }
                        if (!ready && !requestedExit)
                        {
                            window.Failure(
                                status.Error
                                    ?? ("网页服务启动失败，退出码 " + started.ExitCode + "。")
                            );
                            return started.ExitCode == 0 ? 1 : started.ExitCode;
                        }
                        return requestedExit ? 0 : started.ExitCode;
                    }
                }
            }
        }
        catch (Exception error)
        {
            window.Failure(error.Message);
            return 1;
        }
    }

    // The independently started owner keeps its own lifecycle. Only close the attached desktop.
    private static async Task WaitForOwner(Process owner, LauncherWindow window, LauncherRequestQueue requests)
    {
        using (var menu = new ContextMenuStrip())
        using (var tray = new NotifyIcon())
        {
            bool exit = false;
            menu.Items.Add("打开桌面端").Click += delegate { window.Open(); };
            menu.Items.Add("退出桌面端").Click += delegate { exit = true; };
            tray.Icon = window.Icon;
            tray.Text = "AureusBot";
            tray.ContextMenuStrip = menu;
            tray.MouseClick += delegate(object sender, MouseEventArgs args)
            {
                if (args.Button == MouseButtons.Left) window.Open();
            };
            tray.Visible = true;
            while (!exit && !owner.HasExited)
            {
                LauncherCommand command;
                while (requests.TryTake(out command))
                {
                    if (command == LauncherCommand.Open) window.Open();
                    else exit = true;
                }
                await Task.Delay(SupervisorPollMilliseconds);
            }
        }
    }

    private static async Task<string> WaitForSupervisorAction(
        LauncherWindow window,
        LauncherRequestQueue requests,
        Stopwatch clock,
        int? seconds
    )
    {
        double deadline = seconds.HasValue
            ? clock.Elapsed.TotalSeconds + seconds.Value
            : double.MaxValue;
        int shown = -1;
        LauncherCommand command;
        while (true)
        {
            while (requests.TryTake(out command))
            {
                string requested = SupervisorRequestAction(window, command);
                if (requested != null)
                    return requested;
            }
            string action;
            if (window.TryTakeAction(out action))
                return action;
            if (seconds.HasValue)
            {
                int remaining = (int)Math.Ceiling(deadline - clock.Elapsed.TotalSeconds);
                if (remaining <= 0)
                {
                    // 倒计时结束前刚到的请求不能留到新进程里再执行。
                    while (requests.TryTake(out command))
                    {
                        string requested = SupervisorRequestAction(window, command);
                        if (requested != null)
                            return requested;
                    }
                    return null;
                }
                if (remaining != shown)
                {
                    window.UpdateWaiting(remaining);
                    shown = remaining;
                }
            }
            await Task.Delay(SupervisorPollMilliseconds);
        }
    }

    /// <summary>把命名管道请求转成等待期间的动作；Open 只打开状态页，不算退出或重启。</summary>
    private static string SupervisorRequestAction(LauncherWindow window, LauncherCommand command)
    {
        if (command == LauncherCommand.Open)
        {
            window.Open();
            return null;
        }
        return command == LauncherCommand.Restart ? "restart" : "stop";
    }

    private static string CrashDetails(ChildStatus status)
    {
        if (status.Crash != null)
            return status.Crash.Describe();
        if (status.CrashError != null)
            return status.CrashError;
        return status.Error ?? "原因没有记录，请查看日志。";
    }

    private sealed class ChildStatus
    {
        public string Url;
        public string Error;
        public int Owner;
        public bool Attached;
        public bool KilledForRestart;
        public bool KilledForExit;
        public CrashSummary Crash;
        public string CrashError;
    }

    /// <summary>Python 写的崩溃摘要；只有时间、类型、位置、任务名和日志路径。</summary>
    private sealed class CrashSummary
    {
        public string Time;
        public string ExceptionType;
        public string Location;
        public string TaskName;
        public string LogFile;

        public static CrashSummary Parse(string encoded)
        {
            string json = Encoding.UTF8.GetString(Convert.FromBase64String(encoded));
            Dictionary<string, object> data =
                new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(json);
            return new CrashSummary
            {
                Time = Text(data, "time"),
                ExceptionType = Text(data, "exception_type"),
                Location = Text(data, "location"),
                TaskName = Text(data, "task_name"),
                LogFile = Text(data, "log_file")
            };
        }

        public string Describe()
        {
            return "时间：" + FormatTime(Time)
                + "\n异常：" + ExceptionType
                + "\n位置：" + Location
                + "\n任务：" + TaskName
                + "\n日志：" + LogFile;
        }

        private static string Text(Dictionary<string, object> data, string key)
        {
            object value;
            return data != null && data.TryGetValue(key, out value) && value is string
                ? (string)value
                : "";
        }

        private static string FormatTime(string value)
        {
            DateTimeOffset parsed;
            return DateTimeOffset.TryParse(value, out parsed)
                ? parsed.LocalDateTime.ToString("yyyy-MM-dd HH:mm:ss")
                : (value ?? "");
        }
    }

    /// <summary>把托盘菜单和命名管道的请求汇到同一条路径，并保证同一时间只有一个生命周期请求。</summary>
    private sealed class LauncherRequestQueue
    {
        private readonly object gate = new object();
        private readonly ConcurrentQueue<LauncherCommand> pending = new ConcurrentQueue<LauncherCommand>();
        private bool busy;

        /// <summary>管道服务调用；返回 null 表示已接受，否则是给客户端的固定错误。</summary>
        public string Post(LauncherCommand command)
        {
            if (command == LauncherCommand.Open)
            {
                pending.Enqueue(command);
                return null;
            }
            lock (gate)
            {
                if (busy)
                    return "正在处理另一个控制请求。";
                busy = true;
            }
            pending.Enqueue(command);
            return null;
        }

        /// <summary>托盘菜单点击时占用生命周期通道；已被管道占用则返回 false。</summary>
        public bool TryBeginLifecycle()
        {
            lock (gate)
            {
                if (busy)
                    return false;
                busy = true;
                return true;
            }
        }

        public bool TryTake(out LauncherCommand command)
        {
            return pending.TryDequeue(out command);
        }

        /// <summary>新内核已经启动，允许接受下一个生命周期请求。</summary>
        public void ResetBusy()
        {
            lock (gate)
            {
                busy = false;
            }
        }
    }

    private static string LocalUrl(string value)
    {
        Uri url;
        return Uri.TryCreate(value, UriKind.Absolute, out url)
            && url.Scheme == Uri.UriSchemeHttp && url.Host == "127.0.0.1" ? url.AbsoluteUri : null;
    }

    private static void KillProcessTree(Process process)
    {
        try
        {
            var info = new ProcessStartInfo("taskkill", "/T /F /PID " + process.Id)
            {
                UseShellExecute = false,
                CreateNoWindow = true
            };
            using (Process.Start(info)) { }
        }
        catch (InvalidOperationException) { }
        catch (System.ComponentModel.Win32Exception) { }
    }

    private static async Task RunTray(
        Process process,
        LauncherWindow window,
        ChildStatus status,
        LauncherRequestQueue requests
    )
    {
        const string urlPrefix = "AUREUS_WEB_URL=";
        const string attachPrefix = "AUREUS_WEB_ATTACH=";
        const string errorPrefix = "AUREUS_WEB_ERROR=";
        using (var smallIcon = new Icon(window.Icon, SystemInformation.SmallIconSize))
        using (var menuIcon = smallIcon.ToBitmap())
        using (var tray = new NotifyIcon())
        using (var menu = new ContextMenuStrip())
        {
            Stopwatch restartRequestedAt = null;
            Stopwatch exitRequestedAt = null;
            bool ready = false;
            Action beginRestart = delegate
            {
                restartRequestedAt = Stopwatch.StartNew();
                if (!process.HasExited)
                {
                    process.StandardInput.BaseStream.WriteByte((byte)'R');
                    process.StandardInput.BaseStream.Flush();
                }
            };
            Action beginShutdown = delegate
            {
                exitRequestedAt = Stopwatch.StartNew();
                process.StandardInput.Close();
            };
            var open = menu.Items.Add("打开桌面端", menuIcon);
            open.Click += delegate { window.Open(); };
            var restart = menu.Items.Add("重启");
            var exit = menu.Items.Add("退出");
            restart.Click += delegate
            {
                if (!requests.TryBeginLifecycle())
                    return;
                restart.Enabled = false;
                exit.Enabled = false;
                open.Enabled = false;
                beginRestart();
            };
            exit.Click += delegate
            {
                if (!requests.TryBeginLifecycle())
                    return;
                exit.Enabled = false;
                restart.Enabled = false;
                open.Enabled = false;
                beginShutdown();
            };
            tray.Icon = smallIcon;
            tray.Text = "AureusBot";
            tray.ContextMenuStrip = menu;
            tray.Visible = true;
            tray.MouseClick += delegate(object sender, MouseEventArgs args)
            {
                if (args.Button == MouseButtons.Left && open.Enabled)
                    window.Open();
            };
            process.OutputDataReceived += delegate(object sender, DataReceivedEventArgs args)
            {
                string value = args.Data;
                if (value == null) return;
                if (value.StartsWith(urlPrefix, StringComparison.Ordinal))
                    Volatile.Write(ref status.Url, LocalUrl(value.Substring(urlPrefix.Length)));
                else if (value.StartsWith(attachPrefix, StringComparison.Ordinal))
                {
                    string[] fields = value.Substring(attachPrefix.Length).Split(new[] { ' ' }, 2);
                    int owner;
                    if (fields.Length == 2 && int.TryParse(fields[0], out owner) && owner > 0 && LocalUrl(fields[1]) != null)
                    {
                        status.Owner = owner;
                        status.Attached = true;
                        Volatile.Write(ref status.Url, LocalUrl(fields[1]));
                    }
                }
                else if (value.StartsWith(errorPrefix, StringComparison.Ordinal))
                    status.Error = Encoding.UTF8.GetString(Convert.FromBase64String(value.Substring(errorPrefix.Length)));
                else if (value.StartsWith(CrashSummaryPrefix, StringComparison.Ordinal))
                {
                    try
                    {
                        status.Crash = CrashSummary.Parse(value.Substring(CrashSummaryPrefix.Length));
                    }
                    catch (Exception)
                    {
                        // 摘要只是显示用；读不懂时仍显示固定的异常文案和日志提示。
                        status.CrashError = "崩溃摘要读取失败，请查看日志。";
                    }
                }
            };
            process.BeginOutputReadLine();
            while (!process.HasExited)
            {
                LauncherCommand command;
                while (requests.TryTake(out command))
                {
                    if (command == LauncherCommand.Open)
                        window.Open();
                    else if (command == LauncherCommand.Restart)
                    {
                        restart.Enabled = false;
                        exit.Enabled = false;
                        open.Enabled = false;
                        beginRestart();
                    }
                    else if (command == LauncherCommand.Shutdown)
                    {
                        exit.Enabled = false;
                        restart.Enabled = false;
                        open.Enabled = false;
                        beginShutdown();
                    }
                }
                if (restartRequestedAt != null
                    && restartRequestedAt.Elapsed.TotalSeconds >= RestartGraceSeconds)
                {
                    restartRequestedAt = null;
                    status.KilledForRestart = true;
                    KillProcessTree(process);
                }
                else if (exitRequestedAt != null
                    && exitRequestedAt.Elapsed.TotalSeconds >= ExitGraceSeconds)
                {
                    exitRequestedAt = null;
                    status.KilledForExit = true;
                    KillProcessTree(process);
                }
                if (!ready && Volatile.Read(ref status.Url) != null && !status.Attached)
                {
                    window.Ready(status.Url);
                    ready = true;
                }
                await Task.Delay(SupervisorPollMilliseconds);
            }
        }
    }
}
