using System;
using System.Collections.Concurrent;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using System.Text;
using System.Windows.Forms;

internal sealed class TrayMenu : ContextMenuStrip
{
    private readonly MenuShadow shadow;

    public TrayMenu()
    {
        ShowImageMargin = false;
        if (SystemInformation.HighContrast)
            return;
        // 避免系统的窄投影与自绘柔影叠加。
        DropShadowEnabled = false;
        shadow = new MenuShadow();
        Opened += delegate { shadow.ShowBehind(this); };
        Closed += delegate { shadow.Hide(); };
        Disposed += delegate { shadow.Hide(); };
        BackColor = Color.FromArgb(253, 250, 241);
        ForeColor = Color.FromArgb(71, 88, 94);
        Renderer = new PaperRenderer();
        var menuFont = new Font(Font.FontFamily, Font.SizeInPoints * 1.2f, Font.Style, GraphicsUnit.Point);
        Font = menuFont;
        Disposed += delegate { menuFont.Dispose(); };
        AutoSize = false;
        ItemAdded += delegate { LayoutRows(); };
        SizeChanged += delegate { UpdateCorners(); };
        UpdateCorners();
    }

    private static int RowInset(Font font)
    {
        return Math.Max(6, font.Height / 3);
    }

    private static int RowHeight(Font font)
    {
        return font.Height + 4 * RowInset(font);
    }

    // 默认菜单布局只按系统文字槽分配行宽，扩大窗口不会同步扩大绘制和点击区域。
    private void LayoutRows()
    {
        int inset = RowInset(Font);
        int textWidth = 0;
        foreach (ToolStripItem item in Items)
            textWidth = Math.Max(textWidth, TextRenderer.MeasureText(item.Text, item.Font).Width);
        var row = new Size(textWidth + 2 * (inset + Font.Height), RowHeight(Font));
        SuspendLayout();
        try
        {
            Padding = new Padding(0, inset / 2, 0, inset / 2);
            foreach (ToolStripItem item in Items)
            {
                item.AutoSize = false;
                item.Margin = Padding.Empty;
                item.Padding = Padding.Empty;
                item.Size = row;
            }
            ClientSize = new Size(row.Width + Padding.Horizontal, row.Height * Items.Count + Padding.Vertical);
        }
        finally
        {
            ResumeLayout(true);
        }
    }

    private static Rectangle PillBounds(ToolStripItem item, ToolStrip menu)
    {
        int inset = RowInset(menu.Font);
        var box = new Rectangle(Point.Empty, item.Size);
        box.Inflate(-inset, -inset / 2);
        return box;
    }

    private static int MenuRadius(ToolStrip menu)
    {
        return RowHeight(menu.Font) / 2 - RowInset(menu.Font) / 2;
    }

    private void UpdateCorners()
    {
        if (Width < 1 || Height < 1)
            return;
        using (var shape = RoundedBox(ClientRectangle, MenuRadius(this)))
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

    // 独立的逐像素透明窗口让投影越过菜单圆角，不激活、不参与鼠标命中。
    private sealed class MenuShadow : NativeWindow
    {
        private const int Layered = 0x80000, Transparent = 0x20, ToolWindow = 0x80;
        private const int NoActivate = 0x08000000, Topmost = 0x8, Popup = unchecked((int)0x80000000);
        private const uint ShowWithoutActivation = 0x0040 | 0x0010;
        private const uint AlphaBlend = 2;

        [StructLayout(LayoutKind.Sequential)]
        private struct Blend
        {
            public byte Operation, Flags, Opacity, AlphaFormat;
        }

        [DllImport("user32.dll", SetLastError = true)]
        private static extern bool UpdateLayeredWindow(IntPtr window, IntPtr screen, ref Point position,
            ref Size size, IntPtr source, ref Point origin, uint key, ref Blend blend, uint flags);
        [DllImport("user32.dll", SetLastError = true)]
        private static extern bool SetWindowPos(IntPtr window, IntPtr after, int x, int y, int w, int h, uint flags);
        [DllImport("gdi32.dll", SetLastError = true)]
        private static extern IntPtr CreateCompatibleDC(IntPtr device);
        [DllImport("gdi32.dll")]
        private static extern IntPtr SelectObject(IntPtr device, IntPtr bitmap);
        [DllImport("gdi32.dll")]
        private static extern bool DeleteObject(IntPtr bitmap);
        [DllImport("gdi32.dll")]
        private static extern bool DeleteDC(IntPtr device);

        public void Hide()
        {
            if (Handle != IntPtr.Zero)
                DestroyHandle();
        }

        public void ShowBehind(TrayMenu menu)
        {
            Hide();
            const int spread = 12;
            var bounds = menu.Bounds;
            bounds.Inflate(spread, spread);
            bounds.Offset(0, spread / 6);
            using (var image = new Bitmap(bounds.Width, bounds.Height, System.Drawing.Imaging.PixelFormat.Format32bppPArgb))
            {
                using (var graphics = Graphics.FromImage(image))
                {
                    graphics.SmoothingMode = SmoothingMode.AntiAlias;
                    var box = new Rectangle(spread, spread, menu.Width, menu.Height);
                    // 由内向外递减每层不透明度，让外缘平滑消失。
                    for (int i = 0; i < spread; i++)
                    {
                        int alpha = (int)Math.Ceiling(4.0 * (spread - i) / spread);
                        using (var shape = RoundedBox(box, MenuRadius(menu) + i))
                        using (var brush = new SolidBrush(Color.FromArgb(alpha, 93, 79, 55)))
                            graphics.FillPath(brush, shape);
                        box.Inflate(1, 1);
                    }
                }
                CreateHandle(new CreateParams { Style = Popup, ExStyle = Layered | Transparent | ToolWindow | NoActivate | Topmost });
                var position = bounds.Location;
                var size = bounds.Size;
                var origin = Point.Empty;
                var blend = new Blend { Opacity = 255, AlphaFormat = 1 };
                IntPtr bitmap = image.GetHbitmap(Color.FromArgb(0));
                IntPtr dc = CreateCompatibleDC(IntPtr.Zero);
                IntPtr previous = IntPtr.Zero;
                try
                {
                    if (dc == IntPtr.Zero || (previous = SelectObject(dc, bitmap)) == IntPtr.Zero ||
                        !UpdateLayeredWindow(Handle, IntPtr.Zero, ref position, ref size, dc, ref origin, 0, ref blend, AlphaBlend) ||
                        !SetWindowPos(Handle, menu.Handle, bounds.X, bounds.Y, size.Width, size.Height, ShowWithoutActivation))
                    {
                        System.Diagnostics.Trace.TraceWarning("托盘菜单投影绘制失败，系统错误码 {0}", Marshal.GetLastWin32Error());
                        Hide();
                    }
                }
                finally
                {
                    if (previous != IntPtr.Zero) SelectObject(dc, previous);
                    if (dc != IntPtr.Zero) DeleteDC(dc);
                    DeleteObject(bitmap);
                }
            }
        }
    }

    private sealed class PaperRenderer : ToolStripRenderer
    {
        protected override void OnRenderToolStripBackground(ToolStripRenderEventArgs e)
        {
            e.Graphics.Clear(e.ToolStrip.BackColor);
        }

        protected override void OnRenderToolStripBorder(ToolStripRenderEventArgs e)
        {
            // 外投影由 MenuShadow 绘制，圆角内的阴影逐层减淡，上沿叠一条柔光。
            var box = e.ToolStrip.ClientRectangle;
            box.Width--;
            box.Height--;
            int radius = MenuRadius(e.ToolStrip);
            int depth = Math.Max(3, e.ToolStrip.Font.Height / 5);
            var mode = e.Graphics.SmoothingMode;
            e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
            for (int i = 0; i < depth && box.Width > 1 && box.Height > 1; i++)
            {
                int alpha = 30 * (depth - i) * (depth - i) / (depth * depth);
                using (var shape = RoundedBox(box, Math.Max(1, radius - i)))
                using (var shade = new Pen(Color.FromArgb(alpha, 103, 78, 38)))
                {
                    e.Graphics.DrawPath(shade, shape);
                    if (i == 1)
                    {
                        using (var light = new LinearGradientBrush(box, Color.FromArgb(210, Color.White),
                            Color.FromArgb(0, Color.White), LinearGradientMode.Vertical))
                        using (var highlight = new Pen(light))
                            e.Graphics.DrawPath(highlight, shape);
                    }
                }
                box.Inflate(-1, -1);
            }
            e.Graphics.SmoothingMode = mode;
        }

        protected override void OnRenderMenuItemBackground(ToolStripItemRenderEventArgs e)
        {
            if (!e.Item.Selected || !e.Item.Enabled)
                return;
            var box = PillBounds(e.Item, e.ToolStrip);
            if (box.Width <= 0 || box.Height <= 0)
                return;
            using (var shape = RoundedBox(box, MenuRadius(e.ToolStrip)))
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
            var text = PillBounds(e.Item, e.ToolStrip);
            text.Inflate(-e.ToolStrip.Font.Height, 0);
            e.TextRectangle = text;
            e.TextFormat = TextFormatFlags.VerticalCenter | TextFormatFlags.SingleLine | TextFormatFlags.Left;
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
