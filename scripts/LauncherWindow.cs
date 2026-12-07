using System;
using System.Collections.Concurrent;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading.Tasks;
using System.Windows.Forms;

internal sealed class LauncherWindow : IDisposable
{
    private const int ToolTipMaximumLength = 63;
    private readonly string iconUrl;
    private readonly LauncherBrowserServer browser = new LauncherBrowserServer();
    private readonly ConcurrentQueue<string> supervisorActions = new ConcurrentQueue<string>();
    private readonly Icon supervisorIcon;
    private NotifyIcon supervisorTray;
    private ContextMenuStrip supervisorMenu;
    private ToolStripMenuItem supervisorReplace;
    private string supervisorReplaceAction = "restart";
    private bool waiting;
    private string waitingDetails = "";
    private bool ready;

    public LauncherWindow()
    {
        using (var resource = typeof(LauncherWindow).Assembly.GetManifestResourceStream("Aureus.Tray.ico"))
        using (var bytes = new MemoryStream())
        {
            resource.CopyTo(bytes);
            iconUrl = "data:image/x-icon;base64," + Convert.ToBase64String(bytes.ToArray());
            bytes.Position = 0;
            supervisorIcon = new Icon(bytes);
        }
        browser.ActionReceived = delegate(string action) { supervisorActions.Enqueue(action); };
        Status("Aureus 正在启动", "正在等待网页服务就绪。", "1");
        OpenTab(browser.StartPageUrl);
    }

    /// <summary>等待期间网页或托盘发来的操作：restart、retry 或 stop。</summary>
    public bool TryTakeAction(out string action)
    {
        return supervisorActions.TryDequeue(out action);
    }

    /// <summary>异常退出后显示倒计时和崩溃摘要；按钮交给本地控制通道。</summary>
    public void ShowWaiting(string details, int seconds, bool announce)
    {
        waiting = true;
        waitingDetails = details;
        EnsureSupervisorTray();
        supervisorReplace.Text = "立即重启";
        supervisorReplaceAction = "restart";
        UpdateWaiting(seconds);
        if (announce)
            Balloon("Aureus 异常退出", "Aureus 异常退出，正在等待自动重启。");
    }

    public void UpdateWaiting(int seconds)
    {
        if (!waiting)
            return;
        SetSupervisorText("Aureus 异常退出，" + seconds + " 秒后自动重启");
        Status(
            "Aureus 异常退出",
            waitingDetails + "\n" + seconds + " 秒后自动重启。",
            "1",
            "waiting",
            Actions("立即重启", "restart", "停止", "stop")
        );
    }

    /// <summary>10 分钟内连续崩溃 5 次后停下，等维护者处理或重试。</summary>
    public void ShowCrashLoop(string details, bool announce)
    {
        waiting = false;
        EnsureSupervisorTray();
        supervisorReplace.Text = "重试";
        supervisorReplaceAction = "retry";
        SetSupervisorText("Aureus 连续崩溃，已停止自动重启");
        Status(
            "Aureus 连续崩溃",
            details + "\n连续崩溃，已停止自动重启。",
            null,
            "crashloop",
            Actions("重试", "retry", "停止", "stop"),
            "处理完以后可以在托盘点“重试”。"
        );
        if (announce)
            Balloon("Aureus 连续崩溃", "10 分钟内连续崩溃 5 次，已停止自动重启。");
    }

    public void OpenStatusPage()
    {
        OpenTab(browser.StartPageUrl);
    }

    public void Starting()
    {
        waiting = false;
        string ignored;
        while (supervisorActions.TryDequeue(out ignored)) { }
        CloseSupervisorTray();
        Status("Aureus 正在启动", "正在等待网页服务就绪。", "1");
    }

    public void CloseSupervisorTray()
    {
        waiting = false;
        if (supervisorTray == null)
            return;
        supervisorTray.Visible = false;
        supervisorTray.Dispose();
        supervisorTray = null;
        if (supervisorMenu != null)
        {
            supervisorMenu.Dispose();
            supervisorMenu = null;
        }
    }

    private void EnsureSupervisorTray()
    {
        if (supervisorTray != null)
            return;
        supervisorMenu = new ContextMenuStrip();
        var open = new ToolStripMenuItem("打开状态页");
        open.Click += delegate { OpenStatusPage(); };
        supervisorReplace = new ToolStripMenuItem("立即重启");
        supervisorReplace.Click += delegate
        {
            supervisorActions.Enqueue(supervisorReplaceAction);
        };
        var stop = new ToolStripMenuItem("停止");
        stop.Click += delegate { supervisorActions.Enqueue("stop"); };
        supervisorMenu.Items.Add(open);
        supervisorMenu.Items.Add(supervisorReplace);
        supervisorMenu.Items.Add(stop);
        supervisorTray = new NotifyIcon
        {
            Icon = supervisorIcon,
            Text = "Aureus",
            ContextMenuStrip = supervisorMenu,
            Visible = true
        };
    }

    private void SetSupervisorText(string text)
    {
        if (supervisorTray == null)
            return;
        supervisorTray.Text = text.Length <= ToolTipMaximumLength
            ? text
            : text.Substring(0, ToolTipMaximumLength);
    }

    private void Balloon(string title, string text)
    {
        if (supervisorTray != null)
            supervisorTray.ShowBalloonTip(5000, title, text, ToolTipIcon.Warning);
    }

    private string Actions(
        string firstLabel,
        string firstAction,
        string secondLabel,
        string secondAction
    )
    {
        return "<a href='" + browser.ActionUrl(firstAction) + "'>" + WebUtility.HtmlEncode(firstLabel) + "</a>"
            + "<a href='" + browser.ActionUrl(secondAction) + "'>" + WebUtility.HtmlEncode(secondLabel) + "</a>";
    }

    private static void OpenTab(string url)
    {
        var info = new ProcessStartInfo(url) { UseShellExecute = true };
        using (Process opened = Process.Start(info)) { }
    }

    public void Ready(string url)
    {
        CloseSupervisorTray();
        string target = browser.TabUrl(url);
        browser.SetPage("ready\n" + target,
            LauncherPage.Build("Aureus 已启动", "", "0;url=" + target, "ready", iconUrl));
        ready = true;
    }

    public void Open(string url)
    {
        OpenTab(browser.TabUrl(url));
    }

    public void Exited()
    {
        CloseSupervisorTray();
        if (!ready) return;
        browser.ConfirmExit();
        Status("Aureus 已退出", "可以关闭这个标签页。", null, "exited");
    }

    public void Failure(string error)
    {
        CloseSupervisorTray();
        Status("Aureus 启动失败", error, null, "failed");
        browser.ShowFailure();
        if (ready) OpenTab(browser.StartPageUrl);
    }

    private void Status(
        string title,
        string text,
        string refresh,
        string mode = "loading",
        string actions = null,
        string hint = null
    )
    {
        browser.SetPage(mode,
            actions == null
                ? LauncherPage.Build(title, text, refresh, mode, iconUrl)
                : LauncherPage.BuildWithActions(title, text, refresh, mode, iconUrl, actions, hint)
        );
    }

    public void Dispose()
    {
        CloseSupervisorTray();
        supervisorIcon.Dispose();
        browser.Dispose();
    }
}

internal sealed class LauncherBrowserServer : IDisposable
{
    private readonly string token = Guid.NewGuid().ToString("N");
    private readonly TcpListener listener = new TcpListener(IPAddress.Loopback, 0);
    private readonly TaskCompletionSource<bool> stopped = new TaskCompletionSource<bool>();
    private readonly ConcurrentDictionary<string, byte> origins = new ConcurrentDictionary<string, byte>();
    private readonly int port;
    private volatile byte[] page;
    private volatile string mode;
    private bool failed;

    /// <summary>状态页上的按钮请求；由窗口转成等待期间的操作。</summary>
    public Action<string> ActionReceived;

    public LauncherBrowserServer()
    {
        listener.Start();
        port = ((IPEndPoint)listener.LocalEndpoint).Port;
        AcceptConnections();
    }

    public string StartPageUrl { get { return "http://127.0.0.1:" + port + "/start/" + token; } }

    public string ActionUrl(string action)
    {
        return "http://127.0.0.1:" + port + "/action/" + action + "/" + token;
    }

    public void SetPage(string status, string markup)
    {
        page = Encoding.UTF8.GetBytes(markup);
        mode = status;
    }

    public void ShowFailure()
    {
        failed = true;
    }

    public string TabUrl(string url)
    {
        origins.TryAdd(new Uri(url).GetLeftPart(UriPartial.Authority), 0);
        return url + "#aureus-launcher=" + port + "/" + token;
    }

    public void ConfirmExit()
    {
        stopped.TrySetResult(true);
    }

    private async void AcceptConnections()
    {
        try
        {
            while (true)
                WatchTab(await listener.AcceptTcpClientAsync().ConfigureAwait(false));
        }
        catch (ObjectDisposedException) { }
        catch (SocketException) { }
    }

    private async void WatchTab(TcpClient client)
    {
        using (client)
        using (NetworkStream stream = client.GetStream())
        using (var input = new StreamReader(stream, Encoding.ASCII))
        {
            try
            {
                string request = await input.ReadLineAsync().ConfigureAwait(false);
                if (request == null) return;
                bool startup = request == "GET /start/" + token + " HTTP/1.1";
                bool status = request == "GET /start/" + token + "?state HTTP/1.1";
                bool preflight = request == "OPTIONS /" + token + " HTTP/1.1";
                string action = ParseAction(request);
                if (!startup && !status && !preflight && action == null && request != "GET /" + token + " HTTP/1.1")
                    return;

                string host = null;
                string origin = null;
                string line;
                while (!String.IsNullOrEmpty(line = await input.ReadLineAsync().ConfigureAwait(false)))
                {
                    if (line.StartsWith("Host:", StringComparison.OrdinalIgnoreCase))
                        host = line.Substring(5).Trim();
                    if (line.StartsWith("Origin:", StringComparison.OrdinalIgnoreCase))
                        origin = line.Substring(7).Trim();
                }
                if (host != "127.0.0.1:" + port) return;
                if (action != null)
                {
                    if (ActionReceived != null)
                        ActionReceived(action);
                    byte[] redirect = Encoding.ASCII.GetBytes(
                        "HTTP/1.1 303 See Other\r\nLocation: /start/" + token
                            + "\r\nCache-Control: no-store\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                    );
                    await stream.WriteAsync(redirect, 0, redirect.Length).ConfigureAwait(false);
                    return;
                }
                if (startup || status)
                {
                    byte[] markup = status ? Encoding.UTF8.GetBytes(mode) : page;
                    string media = status ? "text/plain" : "text/html";
                    string header = "HTTP/1.1 200 OK\r\nContent-Type: " + media + "; charset=UTF-8\r\n"
                        + "Cache-Control: no-store\r\nReferrer-Policy: no-referrer\r\nConnection: close\r\n"
                        + "Content-Length: " + markup.Length + "\r\n\r\n";
                    byte[] headerBytes = Encoding.ASCII.GetBytes(header);
                    await stream.WriteAsync(headerBytes, 0, headerBytes.Length).ConfigureAwait(false);
                    await stream.WriteAsync(markup, 0, markup.Length).ConfigureAwait(false);
                    return;
                }
                if (origin == null || !origins.ContainsKey(origin)) return;

                // Keep the request open across restarts. An interrupted connection alone carries no exit signal.
                if (!preflight)
                {
                    Task ended = await Task.WhenAny(stopped.Task, input.ReadLineAsync()).ConfigureAwait(false);
                    if (ended != stopped.Task || !stopped.Task.Result) return;
                }
                string response = (preflight ? "HTTP/1.1 204 No Content\r\n" : "HTTP/1.1 200 OK\r\n")
                    + "Access-Control-Allow-Origin: " + origin + "\r\n"
                    + "Access-Control-Allow-Private-Network: true\r\n"
                    + "Cache-Control: no-store\r\nConnection: close\r\n"
                    + (preflight ? "\r\n" : "Content-Length: 6\r\n\r\nexited");
                byte[] bytes = Encoding.ASCII.GetBytes(response);
                await stream.WriteAsync(bytes, 0, bytes.Length).ConfigureAwait(false);
            }
            catch (IOException) { }
        }
    }

    private string ParseAction(string request)
    {
        const string prefix = "GET /action/";
        if (!request.StartsWith(prefix, StringComparison.Ordinal))
            return null;
        int end = request.IndexOf(' ', prefix.Length);
        if (end < 0)
            return null;
        string[] fields = request.Substring(prefix.Length, end - prefix.Length).Split('/');
        if (fields.Length != 2 || fields[1] != token)
            return null;
        if (fields[0] != "restart" && fields[0] != "retry" && fields[0] != "stop")
            return null;
        return fields[0];
    }

    public void Dispose()
    {
        // 页面每秒刷新一次，给正在加载或等待的标签时间读取最终状态。
        if (failed || stopped.Task.IsCompleted) System.Threading.Thread.Sleep(2000);
        listener.Stop();
        stopped.TrySetResult(false);
    }
}
