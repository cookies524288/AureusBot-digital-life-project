using System;
using System.Drawing;
using System.IO;

// Keep the real supervisor, named pipe and status server. Record desktop actions without a GUI.
internal static class DesktopRuntime
{
    public static void Initialize() { }
}

internal sealed class DesktopWindow : IDisposable
{
    private readonly string statusUrl;

    public DesktopWindow(Icon icon, string url)
    {
        statusUrl = url;
        File.WriteAllText("fixture-status-url.txt", url);
    }

    public void Restore()
    {
        File.AppendAllText("fixture-openings.txt", statusUrl + Environment.NewLine);
    }

    public void ShowStatus(bool nativeCaption = false)
    {
        File.AppendAllText("fixture-navigations.txt", "status" + Environment.NewLine);
    }

    public void SetConsoleUrl(string url)
    {
        File.AppendAllText("fixture-navigations.txt", url + Environment.NewLine);
    }

    public void Dispose() { }
}
