// Windows GUI entry point. The Python environment lives next to the launcher.
using System;
using System.Collections.Concurrent;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Text;
using System.Threading;
using System.Windows.Forms;

internal static class WindowsLauncher
{
    private const int RestartExitCode = 75;
    // 托盘点了重启/退出后，子进程超过宽限还没退出就结束它（D144）。
    private const int RestartGraceSeconds = 180;
    // 退出宽限要覆盖默认的 shutdown_grace_seconds=60，不能再是 30 秒（D186）。
    private const int ExitGraceSeconds = 180;

    [STAThread]
    private static int Main(string[] args)
    {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        string python = Path.Combine(root, @".venv\Scripts\pythonw.exe");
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
                using (var window = new LauncherWindow())
                    return Launch(args, root, python, window);
            }
        }
        catch (Exception error)
        {
            MessageBox.Show(error.Message, "Aureus 启动失败", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }

    private static int Launch(string[] args, string root, string python, LauncherWindow window)
    {
        try
        {
            if (!File.Exists(python))
                throw new FileNotFoundException("请先在项目目录运行 uv sync。");
            if (args.Length > 1 || (args.Length == 1 && args[0] != "--fake"))
                throw new ArgumentException("启动器支持的参数为 --fake。");

            var info = new ProcessStartInfo(python, "-m aureus.cli.windows_launcher --tray --owner-pid " + Process.GetCurrentProcess().Id)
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
                while (true)
                {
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
                        RunTray(started, window, status, requests);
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
                                owner.WaitForExit();
                                window.Exited();
                            }
                            return 0;
                        }
                        if (status.KilledForExit)
                        {
                            window.Exited();
                            return 0;
                        }
                        if (started.ExitCode != 0 && started.ExitCode != RestartExitCode && status.Url == null
                            && !status.KilledForRestart)
                            window.Failure(status.Error ?? ("网页服务启动失败，退出码 " + started.ExitCode + "。"));
                        if (started.ExitCode != RestartExitCode && !status.KilledForRestart)
                        {
                            if (started.ExitCode == 0 || status.Url != null)
                                window.Exited();
                            return started.ExitCode;
                        }
                    }
                    info.Arguments = arguments + " --restarted";
                }
            }
        }
        catch (Exception error)
        {
            window.Failure(error.Message);
            return 1;
        }
    }

    private sealed class ChildStatus
    {
        public string Url;
        public string Error;
        public int Owner;
        public bool Attached;
        public bool KilledForRestart;
        public bool KilledForExit;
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

    private static void RunTray(
        Process process,
        LauncherWindow window,
        ChildStatus status,
        LauncherRequestQueue requests
    )
    {
        const string urlPrefix = "AUREUS_WEB_URL=";
        const string attachPrefix = "AUREUS_WEB_ATTACH=";
        const string errorPrefix = "AUREUS_WEB_ERROR=";
        using (var context = new ApplicationContext())
        using (var stream = System.Reflection.Assembly.GetExecutingAssembly().GetManifestResourceStream("Aureus.Tray.ico"))
        using (var icon = new Icon(stream))
        using (var smallIcon = new Icon(icon, SystemInformation.SmallIconSize))
        using (var menuIcon = smallIcon.ToBitmap())
        using (var tray = new NotifyIcon())
        using (var menu = new ContextMenuStrip())
        using (var timer = new System.Windows.Forms.Timer { Interval = 200 })
        {
            Stopwatch restartRequestedAt = null;
            Stopwatch exitRequestedAt = null;
            Action openPage = delegate
            {
                string url = Volatile.Read(ref status.Url);
                if (url != null && !process.HasExited)
                    window.Open(url);
            };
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
            var open = menu.Items.Add("打开主页面", menuIcon);
            open.Click += delegate { openPage(); };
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
            tray.MouseClick += delegate(object sender, MouseEventArgs args)
            {
                if (args.Button == MouseButtons.Left && open.Enabled)
                    openPage();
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
            };
            process.BeginOutputReadLine();
            timer.Tick += delegate
            {
                if (process.HasExited)
                {
                    context.ExitThread();
                    return;
                }
                LauncherCommand command;
                while (requests.TryTake(out command))
                {
                    if (command == LauncherCommand.Open)
                        openPage();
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
                if (!tray.Visible && Volatile.Read(ref status.Url) != null && !status.Attached)
                {
                    window.Ready(status.Url);
                    tray.Visible = true;
                }
            };
            timer.Start();
            Application.Run(context);
        }
    }
}
