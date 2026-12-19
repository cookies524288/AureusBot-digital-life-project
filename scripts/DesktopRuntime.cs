using System;
using System.IO;
using System.Reflection;
using System.Runtime.CompilerServices;
using Microsoft.Web.WebView2.Core;

internal static class DesktopRuntime
{
    public static void Initialize()
    {
        string folder = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "scripts", "webview2");
        AppDomain.CurrentDomain.AssemblyResolve += delegate(object sender, ResolveEventArgs args)
        {
            string name = new AssemblyName(args.Name).Name;
            if (name != "Microsoft.Web.WebView2.Core" && name != "Microsoft.Web.WebView2.WinForms")
                return null;
            return Assembly.LoadFrom(Path.Combine(folder, name + ".dll"));
        };
        CheckRuntime(folder);
    }

    // Install the resolver before the CLR tries to bind the WebView2 types.
    [MethodImpl(MethodImplOptions.NoInlining)]
    private static void CheckRuntime(string folder)
    {
        CoreWebView2Environment.SetLoaderDllFolderPath(folder);
        try
        {
            CoreWebView2Environment.GetAvailableBrowserVersionString();
        }
        catch (WebView2RuntimeNotFoundException error)
        {
            throw new InvalidOperationException(
                "请先安装 Microsoft Edge WebView2 运行时，再重新打开 Aureus.exe。", error);
        }
    }
}
