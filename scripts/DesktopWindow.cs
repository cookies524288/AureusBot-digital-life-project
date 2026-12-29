using System;
using System.ComponentModel;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

/// <summary>Windows adapter for the shared console. Only the launcher can change the trusted origin.</summary>
internal sealed class DesktopWindow : Form
{
    private const int WmNcCalcSize = 0x0083;
    private const int WmNcHitTest = 0x0084;
    private const int HitClient = 1, HitTop = 12;
    private const uint FrameChanged = 0x0020;
    private const uint NoSize = 0x0001, NoMove = 0x0002, NoZOrder = 0x0004, NoActivate = 0x0010;
    private readonly WebView2 view = new WebView2 { Name = "consoleView", Dock = DockStyle.Fill };
    private readonly string statusOrigin;
    private readonly string statusUrl;
    private readonly string profile;
    private string DarkMarker { get { return Path.Combine(profile, "aureus-startup-dark"); } }
    private bool dark;
    private string consoleOrigin;
    private bool showingStatus = true;
    private bool initialized;
    private bool customCaption = true;
    private FormWindowState restoreState = FormWindowState.Normal;

    public DesktopWindow(Icon icon, string statusUrl)
    {
        Icon = icon;
        Text = "AureusBot";
        StartPosition = FormStartPosition.CenterScreen;
        Rectangle area = Screen.FromPoint(Cursor.Position).WorkingArea;
        // The screen reports physical pixels. Scale the initial logical viewport before capping it.
        using (Graphics screen = Graphics.FromHwnd(IntPtr.Zero))
        {
            const float baseDpi = 96;
            float scale = screen.DpiX / baseDpi;
            MinimumSize = new Size(Math.Min((int)(640 * scale), area.Width), Math.Min((int)(480 * scale), area.Height));
            Size = new Size(Math.Min((int)(1440 * scale), area.Width * 9 / 10),
                Math.Min((int)(960 * scale), area.Height * 9 / 10));
        }
        statusOrigin = LocalOrigin(statusUrl);
        this.statusUrl = statusUrl;
        Controls.Add(view);
        try
        {
            profile = ProfileDirectory(AppDomain.CurrentDomain.BaseDirectory);
            ApplyTheme(File.Exists(DarkMarker));
            Shown += InitializeView;
        }
        catch (Exception error)
        {
            ShowInitializationError(error);
        }
    }

    // The separate startup origin cannot access the console's theme preference (D551).
    private void ApplyTheme(bool useDark)
    {
        dark = useDark;
        BackColor = dark ? Color.FromArgb(40, 45, 47) : Color.FromArgb(251, 246, 232);
        ForeColor = dark ? Color.FromArgb(240, 237, 230) : Color.FromArgb(71, 88, 94);
        view.DefaultBackgroundColor = BackColor;
    }

    private void RememberTheme(bool useDark)
    {
        if (dark == useDark) return;
        ApplyTheme(useDark);
        try
        {
            if (dark)
                File.Open(DarkMarker, FileMode.CreateNew).Dispose();
            else
                File.Delete(DarkMarker);
        }
        catch (IOException error) { ReportThemeError(error); }
        catch (UnauthorizedAccessException error) { ReportThemeError(error); }
    }

    private void ReportThemeError(Exception error)
    {
        MessageBox.Show(this, "无法保存启动画面配色。\n" + error.Message, "Aureus", MessageBoxButtons.OK, MessageBoxIcon.Warning);
    }

    // Match resolve_startup_home. Keep the browser profile outside the exported data set.
    internal static string ProfileDirectory(string root)
    {
        return Path.Combine(DataDirectory(root), "cache", "webview2");
    }

    internal static string DataDirectory(string root)
    {
        string home = Environment.GetEnvironmentVariable("AUREUS_HOME");
        if (String.IsNullOrWhiteSpace(home))
        {
            string pointer = Path.Combine(root, "aureus-home.txt");
            if (!File.Exists(pointer))
                home = Path.Combine(root, "aureus_home");
            else
            {
                home = File.ReadAllText(pointer, new UTF8Encoding(false, true)).Trim();
                if (!Directory.Exists(home))
                    throw new DirectoryNotFoundException("请在 aureus-home.txt 中填写现有数据根目录的绝对路径。");
            }
        }
        else
        {
            home = home.Trim();
            if (home == "~" || home.StartsWith(@"~\") || home.StartsWith("~/"))
                home = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile) + home.Substring(1);
        }
        if (Path.GetPathRoot(home).Length < 3)
            throw new ArgumentException("Aureus 数据根目录必须是绝对路径。");
        return home;
    }

    private async void InitializeView(object sender, EventArgs args)
    {
        try
        {
            var environment = await CoreWebView2Environment.CreateAsync(null, profile);
            if (IsDisposed) return;
            await view.EnsureCoreWebView2Async(environment);
            if (IsDisposed) return;
            var core = view.CoreWebView2;
            core.Settings.AreHostObjectsAllowed = false;
            core.Settings.AreDefaultContextMenusEnabled = false;
            core.Settings.AreBrowserAcceleratorKeysEnabled = false;
            core.Settings.AreDevToolsEnabled = false;
            core.Settings.IsZoomControlEnabled = false;
            core.Settings.IsPinchZoomEnabled = false;
            core.Settings.IsSwipeNavigationEnabled = false;
            core.Settings.IsStatusBarEnabled = false;
            core.Settings.IsPasswordAutosaveEnabled = false;
            core.Settings.IsGeneralAutofillEnabled = false;
            core.Settings.IsNonClientRegionSupportEnabled = true;
            core.NavigationStarting += NavigationStarting;
            core.NewWindowRequested += NewWindowRequested;
            core.WebMessageReceived += MessageReceived;
            // NavigationStarting admits only the status server and the host-announced console.
            await core.AddScriptToExecuteOnDocumentCreatedAsync(
                "if (self === top && location.hostname === '127.0.0.1' && location.origin !== '"
                + statusOrigin + "') window.__AUREUS_DESKTOP__ = true;");
            if (IsDisposed) return;
            initialized = true;
            NavigateStatus();
        }
        catch (Exception error)
        {
            if (IsDisposed) return;
            ShowInitializationError(error);
            Restore();
        }
    }

    private void ShowInitializationError(Exception error)
    {
        SetCustomCaption(false);
        view.Visible = false;
        Controls.Add(new Label {
            Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleCenter,
            Text = "桌面控制台初始化失败。请检查 Microsoft Edge WebView2 运行时和数据目录权限，"
                + "从托盘退出后重试。\n" + error.Message
        });
    }

    private static string LocalOrigin(string url)
    {
        Uri uri;
        if (!Uri.TryCreate(url, UriKind.Absolute, out uri) || uri.Scheme != Uri.UriSchemeHttp
            || uri.Host != "127.0.0.1" || uri.UserInfo.Length != 0)
            throw new ArgumentException("控制台地址必须是本机 HTTP 地址。");
        return uri.GetLeftPart(UriPartial.Authority);
    }

    internal static bool IsConsoleUrl(string origin, string url)
    {
        Uri uri;
        return origin != null && Uri.TryCreate(url, UriKind.Absolute, out uri)
            && uri.Scheme == Uri.UriSchemeHttp && uri.Host == "127.0.0.1"
            && uri.UserInfo.Length == 0 && uri.GetLeftPart(UriPartial.Authority) == origin;
    }

    internal static bool IsExternalLink(string url, bool userInitiated)
    {
        Uri uri;
        return userInitiated && Uri.TryCreate(url, UriKind.Absolute, out uri)
            && (uri.Scheme == Uri.UriSchemeHttp || uri.Scheme == Uri.UriSchemeHttps)
            && uri.UserInfo.Length == 0;
    }

    public void SetConsoleUrl(string url)
    {
        consoleOrigin = LocalOrigin(url);
    }

    public void ShowStatus(bool nativeCaption = false)
    {
        consoleOrigin = null;
        showingStatus = true;
        SetCustomCaption(!nativeCaption);
        if (initialized) NavigateStatus();
    }

    private void NavigateStatus()
    {
        // A fragment would turn the supervisor's refresh into a same-document navigation.
        view.CoreWebView2.Navigate(dark ? statusUrl + "?dark" : statusUrl);
    }

    private void NavigationStarting(object sender, CoreWebView2NavigationStartingEventArgs args)
    {
        if (IsConsoleUrl(statusOrigin, args.Uri))
        {
            // A browser shortcut must not reopen an earlier startup or supervisor page.
            args.Cancel = !showingStatus;
            return;
        }
        if (IsConsoleUrl(consoleOrigin, args.Uri))
        {
            showingStatus = false;
            return;
        }
        args.Cancel = true;
        if (IsExternalLink(args.Uri, args.IsUserInitiated && !args.IsRedirected))
            OpenShellTarget(args.Uri);
    }

    private void NewWindowRequested(object sender, CoreWebView2NewWindowRequestedEventArgs args)
    {
        args.Handled = true;
        if (IsExternalLink(args.Uri, args.IsUserInitiated))
            OpenShellTarget(args.Uri);
    }

    private void OpenShellTarget(string target)
    {
        try
        {
            using (Process opened = Process.Start(new ProcessStartInfo(target) { UseShellExecute = true })) { }
        }
        catch (Win32Exception error)
        {
            BeginInvoke(new Action(delegate {
                MessageBox.Show(this, error.Message, "无法打开", MessageBoxButtons.OK, MessageBoxIcon.Error);
            }));
        }
    }

    private void MessageReceived(object sender, CoreWebView2WebMessageReceivedEventArgs args)
    {
        if (!IsConsoleUrl(consoleOrigin, args.Source) || !IsConsoleUrl(consoleOrigin, view.CoreWebView2.Source))
            return;
        // Accept only the fixed string messages from the top-level document.
        switch (args.WebMessageAsJson)
        {
            case "\"ready\"":
                SetCustomCaption(true);
                PublishState();
                break;
            case "\"theme-light\"":
                RememberTheme(false);
                break;
            case "\"theme-dark\"":
                RememberTheme(true);
                break;
            case "\"open-root\"":
                OpenShellTarget(AppDomain.CurrentDomain.BaseDirectory);
                break;
            case "\"minimize\"":
                WindowState = FormWindowState.Minimized;
                break;
            case "\"toggle-maximize\"":
                WindowState = WindowState == FormWindowState.Maximized
                    ? FormWindowState.Normal : FormWindowState.Maximized;
                break;
            case "\"hide\"":
                Hide();
                break;
        }
    }

    [DllImport("user32.dll")]
    private static extern bool IsZoomed(IntPtr window);

    [DllImport("user32.dll", SetLastError = true)]
    private static extern bool SetWindowPos(IntPtr window, IntPtr after, int x, int y, int width, int height, uint flags);

    protected override void WndProc(ref Message message)
    {
        if (customCaption && message.Msg == WmNcCalcSize)
        {
            // The first RECT is the proposed window before default processing, then the client.
            // Keep WS_CAPTION so Windows maximizes to the monitor's work area. Only replace the top.
            int left = Marshal.ReadInt32(message.LParam);
            int top = Marshal.ReadInt32(message.LParam, sizeof(int));
            base.WndProc(ref message);
            int frame = Marshal.ReadInt32(message.LParam) - left;
            Marshal.WriteInt32(message.LParam, sizeof(int), IsZoomed(Handle) ? top + frame : top);
            message.Result = IntPtr.Zero;
            return;
        }
        base.WndProc(ref message);
        if (customCaption && message.Msg == WmNcHitTest && message.Result == (IntPtr)HitClient && !IsZoomed(Handle))
        {
            // The top frame now belongs to the client. Claim just its resize edge before
            // Windows dispatches to the child WebView, leaving the native corners alone.
            int y = (short)(message.LParam.ToInt64() >> 16);
            int frame = PointToScreen(Point.Empty).X - Left;
            if (y < Top + frame)
                message.Result = (IntPtr)HitTop;
        }
    }

    private void SetCustomCaption(bool enabled)
    {
        if (customCaption == enabled) return;
        customCaption = enabled;
        if (!IsHandleCreated) return;
        if (!SetWindowPos(Handle, IntPtr.Zero, 0, 0, 0, 0, FrameChanged | NoSize | NoMove | NoZOrder | NoActivate))
            throw new Win32Exception();
    }

    private void PublishState()
    {
        if (customCaption && initialized && !Disposing && IsConsoleUrl(consoleOrigin, view.CoreWebView2.Source))
            view.CoreWebView2.PostWebMessageAsString(WindowState == FormWindowState.Maximized ? "maximized" : "restored");
    }

    protected override void OnResize(EventArgs args)
    {
        base.OnResize(args);
        // While maximized or minimized, Size sets the outer dimensions to restore.
        // Otherwise WinForms adds a full native caption to the saved client height.
        if (customCaption && WindowState != FormWindowState.Normal)
            Size = RestoreBounds.Size;
        if (WindowState == FormWindowState.Minimized || restoreState == WindowState) return;
        restoreState = WindowState;
        PublishState();
    }

    protected override void OnFormClosing(FormClosingEventArgs args)
    {
        if (args.CloseReason == CloseReason.UserClosing)
        {
            args.Cancel = true;
            Hide();
        }
        base.OnFormClosing(args);
    }

    public void Restore()
    {
        if (!Visible) Show();
        if (WindowState == FormWindowState.Minimized) WindowState = restoreState;
        Activate();
    }
}
