// Exercise the compiled desktop adapter without starting the launcher, host, or worker.
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Reflection;
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.WinForms;

internal static class DesktopWindowFixture
{
    [DllImport("user32.dll")]
    private static extern int GetWindowLong(IntPtr window, int index);

    [StructLayout(LayoutKind.Sequential)]
    private struct Rect
    {
        public int Left, Top, Right, Bottom;
    }

    [DllImport("dwmapi.dll")]
    private static extern int DwmGetWindowAttribute(IntPtr window, int attribute, out Rect value, int size);

    [DllImport("user32.dll")]
    private static extern IntPtr SendMessage(IntPtr window, int msg, IntPtr wParam, IntPtr lParam);

    private static int Hit(Form form, int x, int y)
    {
        const int wmNcHitTest = 0x0084;
        return SendMessage(form.Handle, wmNcHitTest, IntPtr.Zero, (IntPtr)((y << 16) | (x & 0xffff))).ToInt32();
    }

    private static Rectangle VisibleFrame(Form form)
    {
        const int extendedFrameBounds = 9;
        Rect frame;
        Marshal.ThrowExceptionForHR(DwmGetWindowAttribute(
            form.Handle, extendedFrameBounds, out frame, Marshal.SizeOf(typeof(Rect))));
        return Rectangle.FromLTRB(frame.Left, frame.Top, frame.Right, frame.Bottom);
    }

    private static void CheckGeometry(Form form, WebView2 view)
    {
        const int client = 1, left = 10, right = 11, top = 12, topLeft = 13, topRight = 14, bottom = 15;
        Rectangle visible = VisibleFrame(form);
        Rectangle web = view.RectangleToScreen(view.ClientRectangle);
        int middle = web.Left + web.Width / 2;
        if (form.WindowState == FormWindowState.Maximized)
        {
            Rectangle area = Screen.FromHandle(form.Handle).WorkingArea;
            Require(web == area && visible == area,
                "maximize: work area " + area + ", window " + visible + ", web " + web);
            Require(Hit(form, middle, web.Top) == client, "maximize disables top resize");
            return;
        }
        // DWM hides part of the side frame but none of the top frame. Comparing their
        // insets relative to the outer HWND would miss the white strip above the title bar.
        Require(web.Top == visible.Top, "normal: visible frame " + visible + ", web " + web);
        Require(Hit(form, middle, web.Top) == top, "top resize over the WebView");
        Require(Hit(form, form.Left + 1, web.Top) == topLeft, "top left resize");
        Require(Hit(form, form.Right - 2, web.Top) == topRight, "top right resize");
        Require(Hit(form, form.Left + 1, web.Top + web.Height / 2) == left, "left resize");
        Require(Hit(form, form.Right - 2, web.Top + web.Height / 2) == right, "right resize");
        Require(Hit(form, middle, form.Bottom - 2) == bottom, "bottom resize");
        Require(Hit(form, middle, web.Top + web.Left - form.Left) == client, "title bar is interactive");
    }

    private static void Require(bool condition, string description)
    {
        if (!condition) throw new InvalidOperationException(description);
    }

    [STAThread]
    private static int Main(string[] args)
    {
        try
        {
            var assembly = Assembly.LoadFrom(args[0]);
            // JIT the entry point before installing the SDK resolver, just as a double-click does.
            RuntimeHelpers.PrepareMethod(assembly.EntryPoint.MethodHandle);
            assembly.GetType("DesktopRuntime", true).GetMethod("Initialize").Invoke(null, null);
            Application.EnableVisualStyles();
            var desktop = assembly.GetType("DesktopWindow", true);
            CheckUrls(desktop);
            CheckProfileDirectory(desktop);
            var type = assembly.GetType("LauncherWindow", true);
            using (var launcher = (IDisposable)Activator.CreateInstance(type))
            {
                var form = (Form)type.GetField("desktop", BindingFlags.NonPublic | BindingFlags.Instance)
                    .GetValue(launcher);
                form.Opacity = 0;
                // A fast host may be ready before WebView2 has initialized the startup page.
                type.GetMethod("Ready").Invoke(launcher, new object[] { args[1] });
                Task check = CheckWindow(form, launcher, args[1]);
                while (!check.IsCompleted)
                {
                    Application.DoEvents();
                    System.Threading.Thread.Sleep(10);
                }
                check.GetAwaiter().GetResult();
            }
            return 0;
        }
        catch (Exception error)
        {
            Console.Error.WriteLine(error);
            return 1;
        }
    }

    private static void CheckProfileDirectory(Type type)
    {
        var profile = (Func<string, string>)type
            .GetMethod("ProfileDirectory", BindingFlags.Static | BindingFlags.NonPublic)
            .CreateDelegate(typeof(Func<string, string>));
        string home = Environment.GetEnvironmentVariable("AUREUS_HOME");
        string root = AppDomain.CurrentDomain.BaseDirectory;
        string pointer = Directory.CreateDirectory(Path.Combine(root, "relocated")).FullName;
        try
        {
            Environment.SetEnvironmentVariable("AUREUS_HOME", null);
            Require(profile(root) == Path.Combine(root, "aureus_home", "cache", "webview2"), "default profile");
            File.WriteAllText(Path.Combine(root, "aureus-home.txt"), pointer);
            Require(profile(root) == Path.Combine(pointer, "cache", "webview2"), "relocated profile");
            Environment.SetEnvironmentVariable("AUREUS_HOME", "relative-path");
            using (var form = (Form)Activator.CreateInstance(type, new object[] { null, "http://127.0.0.1:12345/" }))
            {
                Require(form.Controls[1] is Label && form.Controls[1].Text.Contains("绝对路径"),
                    "invalid profile still shows the configuration error");
            }
        }
        finally
        {
            Environment.SetEnvironmentVariable("AUREUS_HOME", home);
        }
        Require(profile(root) == Path.Combine(home, "cache", "webview2"), "explicit profile");
    }

    private static void CheckUrls(Type type)
    {
        const BindingFlags flags = BindingFlags.Static | BindingFlags.NonPublic;
        var local = (Func<string, string, bool>)type.GetMethod("IsConsoleUrl", flags)
            .CreateDelegate(typeof(Func<string, string, bool>));
        var external = (Func<string, bool, bool>)type.GetMethod("IsExternalLink", flags)
            .CreateDelegate(typeof(Func<string, bool, bool>));
        const string origin = "http://127.0.0.1:12345";
        Require(local(origin, origin + "/auth?next=/"), "local navigation");
        Require(!local(origin, "http://127.0.0.1:12346/"), "wrong port");
        Require(!local(origin, "http://name@127.0.0.1:12345/"), "credentials");
        Require(!local(origin, "http://127.0.0.1.example.org:12345/"), "wrong host");
        Require(external("https://example.org/", true), "user link");
        Require(!external("https://example.org/", false), "scripted popup");
        Require(!external("file:///folder", true), "file URL");
        Require(!external("javascript:alert(1)", true), "script URL");
    }

    private static async Task WaitFor(Func<bool> condition, string description)
    {
        var clock = Stopwatch.StartNew();
        while (!condition())
        {
            Require(clock.Elapsed.TotalSeconds < 15, description);
            await Task.Delay(20);
        }
    }

    private static async Task WaitForAsync(Func<Task<bool>> condition, string description)
    {
        var clock = Stopwatch.StartNew();
        while (!await condition())
        {
            Require(clock.Elapsed.TotalSeconds < 15, description);
            await Task.Delay(20);
        }
    }

    private static void CheckBrowserControls(WebView2 view)
    {
        var settings = view.CoreWebView2.Settings;
        Require(!settings.AreDefaultContextMenusEnabled, "no browser menu");
        Require(!settings.AreBrowserAcceleratorKeysEnabled, "no browser shortcuts");
        Require(!settings.AreDevToolsEnabled, "no developer tools");
        Require(!settings.IsZoomControlEnabled, "no browser zoom controls");
        Require(!settings.IsPinchZoomEnabled, "no pinch zoom");
        Require(!settings.IsSwipeNavigationEnabled, "no swipe navigation");
        Require(!settings.IsStatusBarEnabled, "no browser status bar");
    }

    private static async Task CheckNextStartup(Type type, string theme, Color paper)
    {
        using (var launcher = (IDisposable)Activator.CreateInstance(type))
        {
            var form = (Form)type.GetField("desktop", BindingFlags.NonPublic | BindingFlags.Instance)
                .GetValue(launcher);
            form.Opacity = 0;
            var view = (WebView2)form.Controls["consoleView"];
            Require(form.BackColor == paper && view.DefaultBackgroundColor == paper, theme + " startup background");
            await WaitFor(() => view.CoreWebView2 != null, "startup WebView");
            await WaitForAsync(async () => await view.ExecuteScriptAsync(
                "!!document.getElementById('startup-shell') && document.documentElement.dataset.theme === '" + theme +
                "' && getComputedStyle(document.documentElement).colorScheme === '" + theme + "'") == "true",
                theme + " isolated startup page");
            CheckBrowserControls(view);
        }
    }

    private static async Task CheckWindow(Form form, object launcher, string url)
    {
        const int style = -16, caption = 0x00C00000, thickFrame = 0x00040000;
        const string firstEntry = "!navigation.canGoBack && !navigation.canGoForward && navigation.entries().length === 1";
        var type = launcher.GetType();
        var view = (WebView2)form.Controls["consoleView"];
        Require(view.PointToScreen(Point.Empty).Y == VisibleFrame(form).Top, "startup custom caption");
        await WaitFor(() => view.CoreWebView2 != null && view.CoreWebView2.Source.StartsWith(url, StringComparison.Ordinal), "startup navigation");
        await WaitForAsync(
            async () => await view.ExecuteScriptAsync("typeof states !== 'undefined' && states.length > 0") == "true",
            "ready");
        CheckGeometry(form, view);
        Require((GetWindowLong(form.Handle, style) & (caption | thickFrame)) == (caption | thickFrame),
            "native caption and resize styles");
        Require(view.CoreWebView2.Settings.IsNonClientRegionSupportEnabled, "native title drag");
        Require(!view.CoreWebView2.Settings.AreHostObjectsAllowed, "host object boundary");
        CheckBrowserControls(view);
        Require(await view.ExecuteScriptAsync(firstEntry) == "true", "startup history boundary");
        var light = Color.FromArgb(251, 246, 232);
        var dark = Color.FromArgb(40, 45, 47);
        Require(form.BackColor == light && view.DefaultBackgroundColor == light, "light without a desktop choice");
        Rectangle normalBounds = form.Bounds;
        Rectangle normalWeb = view.RectangleToScreen(view.ClientRectangle);
        Action checkRestored = delegate
        {
            Rectangle web = view.RectangleToScreen(view.ClientRectangle);
            Require(form.Bounds == normalBounds && web == normalWeb,
                String.Format("Initial {0}/{1} restored {2}/{3}", normalBounds, normalWeb, form.Bounds, web));
        };
        for (int cycle = 0; cycle < 2; cycle++)
        {
            await view.ExecuteScriptAsync("chrome.webview.postMessage('toggle-maximize')");
            await WaitFor(() => form.WindowState == FormWindowState.Maximized, "maximize normal");
            CheckGeometry(form, view);
            await view.ExecuteScriptAsync("chrome.webview.postMessage('toggle-maximize')");
            await WaitFor(() => form.WindowState == FormWindowState.Normal, "restore normal");
            checkRestored();
        }
        // Resizing a normal window must replace the previous restore dimensions.
        form.Size = new Size((form.Width + form.MinimumSize.Width) / 2,
            (form.Height + form.MinimumSize.Height) / 2);
        normalBounds = form.Bounds;
        normalWeb = view.RectangleToScreen(view.ClientRectangle);
        await view.ExecuteScriptAsync("chrome.webview.postMessage('minimize')");
        await WaitFor(() => form.WindowState == FormWindowState.Minimized, "minimize normal");
        type.GetMethod("Open").Invoke(launcher, null);
        checkRestored();
        await view.ExecuteScriptAsync("chrome.webview.postMessage('toggle-maximize')");
        await WaitFor(() => form.WindowState == FormWindowState.Maximized, "maximize");
        CheckGeometry(form, view);
        await view.ExecuteScriptAsync("chrome.webview.postMessage('minimize')");
        await WaitFor(() => form.WindowState == FormWindowState.Minimized, "minimize");
        type.GetMethod("Open").Invoke(launcher, null);
        Require(form.WindowState == FormWindowState.Maximized, "restore maximized");
        CheckGeometry(form, view);
        await view.ExecuteScriptAsync("chrome.webview.postMessage('toggle-maximize')");
        await WaitFor(() => form.WindowState == FormWindowState.Normal, "restore normal");
        checkRestored();
        await view.ExecuteScriptAsync("window.keep = 42; chrome.webview.postMessage('hide')");
        await WaitFor(() => !form.Visible, "close to tray");
        type.GetMethod("Open").Invoke(launcher, null);
        Require(form.Visible && await view.ExecuteScriptAsync("window.keep") == "42", "restore without reload");
        Require(await view.ExecuteScriptAsync("states.includes('maximized') && states.at(-1) === 'restored'")
            == "true", "window state notifications");
        await view.ExecuteScriptAsync("history.pushState({}, '', '/second')");
        Require(await view.ExecuteScriptAsync("navigation.canGoBack") == "true", "console history");
        const int wmSysCommand = 0x0112, maximize = 0xf030, wmNcDoubleClick = 0x00a3, captionHit = 2;
        SendMessage(form.Handle, wmSysCommand, (IntPtr)maximize, IntPtr.Zero);
        Require(form.WindowState == FormWindowState.Maximized, "system maximize");
        CheckGeometry(form, view);
        await view.ExecuteScriptAsync("chrome.webview.postMessage('theme-dark')");
        await WaitFor(() => form.BackColor == dark && view.DefaultBackgroundColor == dark, "dark console");
        type.GetMethod("Starting").Invoke(launcher, null);
        await WaitFor(() => !view.CoreWebView2.Source.StartsWith(url, StringComparison.Ordinal), "restart loading navigation");
        await WaitForAsync(async () => await view.ExecuteScriptAsync(
            "document.documentElement.dataset.theme === 'dark'") == "true", "dark restart");
        await view.ExecuteScriptAsync("chrome.webview.postMessage('theme-light')");
        Require(view.PointToScreen(Point.Empty).Y == VisibleFrame(form).Top, "restart loading preserves custom caption");
        type.GetMethod("ShowWaiting").Invoke(launcher, new object[] { "synthetic crash", 5, false });
        await WaitFor(() => view.PointToScreen(Point.Empty).Y > VisibleFrame(form).Top, "waiting status restores native caption");
        await WaitForAsync(async () => await view.ExecuteScriptAsync("!!document.querySelector('main.waiting')") == "true",
            "waiting replaces the dark loading document");
        type.GetMethod("Ready").Invoke(launcher, new object[] { url });
        await WaitFor(() => view.CoreWebView2.Source.StartsWith(url, StringComparison.Ordinal) && view.PointToScreen(Point.Empty).Y == VisibleFrame(form).Top, "restart ready");
        await WaitForAsync(
            async () => await view.ExecuteScriptAsync("typeof states !== 'undefined' && states.length > 0") == "true",
            "restart ready script");
        Require(form.WindowState == FormWindowState.Maximized, "restart preserves maximize");
        CheckGeometry(form, view);
        Require(await view.ExecuteScriptAsync(firstEntry) == "true", "restart history boundary");
        SendMessage(form.Handle, wmNcDoubleClick, (IntPtr)captionHit, IntPtr.Zero);
        await WaitFor(() => form.WindowState == FormWindowState.Normal, "title double-click restores");
        CheckGeometry(form, view);
        checkRestored();
        form.Close();
        Require(!form.Visible && !form.IsDisposed, "Alt+F4 hides without disposing");
        Require(form.BackColor == dark, "status page cannot update the desktop theme");
        await CheckNextStartup(type, "dark", dark);
        await view.ExecuteScriptAsync("chrome.webview.postMessage('theme-light')");
        await WaitFor(() => form.BackColor == light && view.DefaultBackgroundColor == light, "light console");
        await CheckNextStartup(type, "light", light);
    }
}
