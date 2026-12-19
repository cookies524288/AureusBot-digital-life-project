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

    private static async Task CheckWindow(Form form, object launcher, string url)
    {
        const int style = -16, caption = 0x00C00000, thickFrame = 0x00040000;
        const string firstEntry = "!navigation.canGoBack && !navigation.canGoForward && navigation.entries().length === 1";
        var type = launcher.GetType();
        var view = (WebView2)form.Controls["consoleView"];
        await WaitFor(() => (GetWindowLong(form.Handle, style) & caption) == 0, "ready / custom caption");
        Require((GetWindowLong(form.Handle, style) & thickFrame) != 0, "resize border");
        Point inset = view.PointToScreen(Point.Empty) - new Size(form.Location);
        Require(inset.Y <= inset.X + 1, "unexpected title band: " + inset);
        Require(view.CoreWebView2.Settings.IsNonClientRegionSupportEnabled, "native title drag");
        Require(!view.CoreWebView2.Settings.AreHostObjectsAllowed, "host object boundary");
        Require(await view.ExecuteScriptAsync(firstEntry) == "true", "startup history boundary");
        await view.ExecuteScriptAsync("chrome.webview.postMessage('toggle-maximize')");
        await WaitFor(() => form.WindowState == FormWindowState.Maximized, "maximize");
        await view.ExecuteScriptAsync("chrome.webview.postMessage('minimize')");
        await WaitFor(() => form.WindowState == FormWindowState.Minimized, "minimize");
        type.GetMethod("Open").Invoke(launcher, null);
        Require(form.WindowState == FormWindowState.Maximized, "restore maximized");
        await view.ExecuteScriptAsync("chrome.webview.postMessage('toggle-maximize')");
        await WaitFor(() => form.WindowState == FormWindowState.Normal, "restore normal");
        await view.ExecuteScriptAsync("window.keep = 42; chrome.webview.postMessage('hide')");
        await WaitFor(() => !form.Visible, "close to tray");
        type.GetMethod("Open").Invoke(launcher, null);
        Require(form.Visible && await view.ExecuteScriptAsync("window.keep") == "42", "restore without reload");
        Require(await view.ExecuteScriptAsync("states.includes('maximized') && states.at(-1) === 'restored'")
            == "true", "window state notifications");
        await view.ExecuteScriptAsync("history.pushState({}, '', '/second')");
        Require(await view.ExecuteScriptAsync("navigation.canGoBack") == "true", "console history");
        type.GetMethod("Starting").Invoke(launcher, null);
        await WaitFor(() => (GetWindowLong(form.Handle, style) & caption) != 0, "restart status page");
        type.GetMethod("Ready").Invoke(launcher, new object[] { url });
        await WaitFor(() => (GetWindowLong(form.Handle, style) & caption) == 0, "restart ready");
        Require(await view.ExecuteScriptAsync(firstEntry) == "true", "restart history boundary");
        form.Close();
        Require(!form.Visible && !form.IsDisposed, "Alt+F4 hides without disposing");
    }
}
