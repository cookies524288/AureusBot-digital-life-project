using System;
using System.Collections.Concurrent;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Windows.Forms;

internal sealed class TrayMenu : ContextMenuStrip
{
    public TrayMenu()
    {
        ShowImageMargin = false;
        DropShadowEnabled = true;
        if (SystemInformation.HighContrast)
            return;
        BackColor = Color.FromArgb(253, 250, 241);
        ForeColor = Color.FromArgb(71, 88, 94);
        Renderer = new PaperRenderer();
        Padding = new Padding(2, 6, 2, 6);
        SizeChanged += delegate { UpdateCorners(); };
        UpdateCorners();
    }

    private void UpdateCorners()
    {
        if (Width < 1 || Height < 1)
            return;
        using (var shape = RoundedBox(ClientRectangle, Font.Height * 2 / 3))
            Region = new Region(shape);
    }

    private static GraphicsPath RoundedBox(Rectangle box, int radius)
    {
        int diameter = Math.Min(radius * 2, Math.Min(box.Width, box.Height));
        var path = new GraphicsPath();
        path.AddArc(box.Left, box.Top, diameter, diameter, 180, 90);
        path.AddArc(box.Right - diameter, box.Top, diameter, diameter, 270, 90);
        path.AddArc(box.Right - diameter, box.Bottom - diameter, diameter, diameter, 0, 90);
        path.AddArc(box.Left, box.Bottom - diameter, diameter, diameter, 90, 90);
        path.CloseFigure();
        return path;
    }

    private sealed class PaperRenderer : ToolStripRenderer
    {
        protected override void OnRenderToolStripBackground(ToolStripRenderEventArgs e)
        {
            e.Graphics.Clear(e.ToolStrip.BackColor);
        }

        protected override void OnRenderMenuItemBackground(ToolStripItemRenderEventArgs e)
        {
            if (!e.Item.Selected || !e.Item.Enabled)
                return;
            var box = new Rectangle(Point.Empty, e.Item.Size);
            box.Inflate(-3, -1);
            if (box.Width <= 0 || box.Height <= 0)
                return;
            using (var shape = RoundedBox(box, e.Item.Font.Height / 2))
            using (var brush = new SolidBrush(Color.FromArgb(245, 235, 204)))
            {
                var mode = e.Graphics.SmoothingMode;
                e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
                e.Graphics.FillPath(brush, shape);
                e.Graphics.SmoothingMode = mode;
            }
        }

        protected override void OnRenderItemText(ToolStripItemTextRenderEventArgs e)
        {
            e.TextColor = !e.Item.Enabled ? SystemColors.GrayText :
                e.Item.Selected ? Color.FromArgb(125, 94, 0) : e.ToolStrip.ForeColor;
            base.OnRenderItemText(e);
        }
    }
}

internal sealed class LauncherWindow : IDisposable
{
    private const int ToolTipMaximumLength = 63;
    private readonly string iconUrl;
    private readonly LauncherStatusServer server = new LauncherStatusServer();
    private readonly ConcurrentQueue<string> supervisorActions = new ConcurrentQueue<string>();
    private readonly Icon supervisorIcon;
    private NotifyIcon supervisorTray;
    private ContextMenuStrip supervisorMenu;
    private ToolStripMenuItem supervisorReplace;
    private string supervisorReplaceAction = "restart";
    private bool waiting;
    private string waitingDetails = "";
    private readonly DesktopWindow desktop;
    public Icon Icon { get { return supervisorIcon; } }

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
        server.ActionReceived = delegate(string action) { supervisorActions.Enqueue(action); };
        Status("Aureus 正在启动", "正在等待网页服务就绪。", "1");
        desktop = new DesktopWindow(supervisorIcon, server.StartPageUrl);
        desktop.Restore();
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
        desktop.ShowStatus(true);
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
        desktop.ShowStatus(true);
        if (announce)
            Balloon("Aureus 连续崩溃", "10 分钟内连续崩溃 5 次，已停止自动重启。");
    }

    public void Open()
    {
        desktop.Restore();
    }

    public void Starting()
    {
        waiting = false;
        string ignored;
        while (supervisorActions.TryDequeue(out ignored)) { }
        CloseSupervisorTray();
        Status("Aureus 正在启动", "正在等待网页服务就绪。", "1");
        desktop.ShowStatus();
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
        supervisorMenu = new TrayMenu();
        var open = new ToolStripMenuItem("打开状态页");
        open.Click += delegate { Open(); };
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
        supervisorTray.MouseClick += delegate(object sender, MouseEventArgs args)
        {
            if (args.Button == MouseButtons.Left) Open();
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
        return "<a href='" + server.ActionUrl(firstAction) + "'>" + WebUtility.HtmlEncode(firstLabel) + "</a>"
            + "<a href='" + server.ActionUrl(secondAction) + "'>" + WebUtility.HtmlEncode(secondLabel) + "</a>";
    }

    public void Ready(string url)
    {
        CloseSupervisorTray();
        // Authorize the transition before the status page can see the new destination.
        desktop.SetConsoleUrl(url);
        server.SetPage("ready\n" + url,
            LauncherPage.Build("Aureus 已启动", "", "0;url=" + url, "ready", iconUrl));
    }

    public void Failure(string error)
    {
        CloseSupervisorTray();
        // Failure can precede WebView initialization or occur while the desktop is hidden.
        MessageBox.Show(error, "Aureus 启动失败", MessageBoxButtons.OK, MessageBoxIcon.Error);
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
        server.SetPage(mode,
            actions == null
                ? LauncherPage.Build(title, text, refresh, mode, iconUrl)
                : LauncherPage.BuildWithActions(title, text, refresh, mode, iconUrl, actions, hint)
        );
    }

    public void Dispose()
    {
        CloseSupervisorTray();
        desktop.Dispose();
        supervisorIcon.Dispose();
        server.Dispose();
    }
}

internal sealed class LauncherStatusServer : IDisposable
{
    private readonly string token = Guid.NewGuid().ToString("N");
    private readonly TcpListener listener = new TcpListener(IPAddress.Loopback, 0);
    private readonly int port;
    private volatile byte[] page;
    private volatile string mode;

    /// <summary>状态页上的按钮请求；由窗口转成等待期间的操作。</summary>
    public Action<string> ActionReceived;

    public LauncherStatusServer()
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

    private async void AcceptConnections()
    {
        try
        {
            while (true)
                ServeRequest(await listener.AcceptTcpClientAsync().ConfigureAwait(false));
        }
        catch (ObjectDisposedException) { }
        catch (SocketException) { }
    }

    private async void ServeRequest(TcpClient client)
    {
        using (client)
        using (NetworkStream stream = client.GetStream())
        using (var input = new StreamReader(stream, Encoding.ASCII))
        {
            try
            {
                string request = await input.ReadLineAsync().ConfigureAwait(false);
                if (request == null) return;
                bool startup = request == "GET /start/" + token + " HTTP/1.1"
                    || request == "GET /start/" + token + "?dark HTTP/1.1";
                bool status = request == "GET /start/" + token + "?state HTTP/1.1";
                string action = ParseAction(request);
                if (!startup && !status && action == null)
                    return;

                string host = null;
                string line;
                while (!String.IsNullOrEmpty(line = await input.ReadLineAsync().ConfigureAwait(false)))
                {
                    if (line.StartsWith("Host:", StringComparison.OrdinalIgnoreCase))
                        host = line.Substring(5).Trim();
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
                byte[] markup = status ? Encoding.UTF8.GetBytes(mode) : page;
                string media = status ? "text/plain" : "text/html";
                string header = "HTTP/1.1 200 OK\r\nContent-Type: " + media + "; charset=UTF-8\r\n"
                    + "Cache-Control: no-store\r\nReferrer-Policy: no-referrer\r\nConnection: close\r\n"
                    + "Content-Length: " + markup.Length + "\r\n\r\n";
                byte[] headerBytes = Encoding.ASCII.GetBytes(header);
                await stream.WriteAsync(headerBytes, 0, headerBytes.Length).ConfigureAwait(false);
                await stream.WriteAsync(markup, 0, markup.Length).ConfigureAwait(false);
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
        listener.Stop();
    }
}
