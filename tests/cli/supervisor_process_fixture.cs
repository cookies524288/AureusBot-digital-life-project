using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;

internal sealed class NotifyIcon : IDisposable
{
    public Icon Icon { get; set; }
    public string Text { get; set; }
    public ContextMenuStrip ContextMenuStrip { get; set; }
    public bool Visible { get; set; }
    public event MouseEventHandler MouseClick { add { } remove { } }

    public void ShowBalloonTip(int milliseconds, string title, string text, ToolTipIcon icon) { }
    public void Dispose() { }
}

internal static class MessageBox
{
    public static void Show(string text, string title, MessageBoxButtons buttons, MessageBoxIcon icon)
    {
        File.WriteAllText("fixture-error.txt", title + ": " + text);
    }
}

internal static class SupervisorChild
{
    private static int Main(string[] args)
    {
        if (File.Exists("fixture-owner.txt"))
        {
            Console.WriteLine("AUREUS_WEB_ATTACH=" + File.ReadAllText("fixture-owner.txt")
                + " http://127.0.0.1:38415/");
            return 0;
        }
        const string counter = "fixture-starts.txt";
        int generation = File.Exists(counter) ? int.Parse(File.ReadAllText(counter)) + 1 : 1;
        File.WriteAllText(counter, generation.ToString());
        string name = "child-" + generation;
        File.WriteAllText(name + ".tmp", String.Join(" ", args));
        File.Move(name + ".tmp", name + ".started");
        Console.WriteLine("AUREUS_WEB_URL=http://127.0.0.1:12345/");
        var clock = Stopwatch.StartNew();
        while (!File.Exists(name + ".exit"))
        {
            if (clock.Elapsed.TotalSeconds >= 45)
                return 2;
            Thread.Sleep(20);
        }
        if (generation == 7)
            return 0;
        string summary = new JavaScriptSerializer().Serialize(new {
            time = "2026-11-29T00:00:00Z",
            exception_type = "SyntheticFault" + generation,
            location = "fixture.py:42",
            task_name = "supervisor-test",
            log_file = "synthetic.log"
        });
        Console.WriteLine("AUREUS_CRASH_SUMMARY=" + Convert.ToBase64String(Encoding.UTF8.GetBytes(summary)));
        return 70;
    }
}
