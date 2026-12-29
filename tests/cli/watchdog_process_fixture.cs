using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;

internal sealed class NotifyIcon : IDisposable
{
    private readonly System.Windows.Forms.Timer actions;
    public Icon Icon { get; set; }
    public string Text { get; set; }
    public ContextMenuStrip ContextMenuStrip { get; set; }
    public bool Visible { get; set; }
    public event MouseEventHandler MouseClick { add { } remove { } }

    public NotifyIcon()
    {
        actions = new System.Windows.Forms.Timer { Interval = 50 };
        actions.Tick += delegate
        {
            const string request = "fixture-tray-command.txt";
            const string receipt = "fixture-tray-handled.json";
            if (!Visible || ContextMenuStrip == null || !File.Exists(request) || File.Exists(receipt))
                return;
            string command = File.ReadAllText(request);
            string label = command == "restart" ? "重启" : "退出";
            foreach (ToolStripItem item in ContextMenuStrip.Items)
            {
                if (item.Text != label || !item.Enabled)
                    continue;
                item.PerformClick();
                var record = new JavaScriptSerializer().Serialize(new {
                    command = command,
                    enabled = item.Enabled,
                    thread = Thread.CurrentThread.ManagedThreadId
                });
                File.WriteAllText(receipt + ".tmp", record);
                File.Move(receipt + ".tmp", receipt);
                break;
            }
        };
        actions.Start();
    }

    public void ShowBalloonTip(int milliseconds, string title, string text, ToolTipIcon icon) { }
    public void Dispose() { actions.Dispose(); }
}

internal static class MessageBox
{
    public static void Show(string text, string title, MessageBoxButtons buttons, MessageBoxIcon icon)
    {
        File.WriteAllText("fixture-error.txt", title + ": " + text);
    }
}

internal static class WatchdogChild
{
    private static readonly JavaScriptSerializer Json = new JavaScriptSerializer();

    private static int Main(string[] args)
    {
        try
        {
            if (args.Length == 3 && args[0] == "--descendant")
                return Run(int.Parse(args[1]), int.Parse(args[2]));
            const string counter = "fixture-starts.txt";
            int generation = File.Exists(counter) ? int.Parse(File.ReadAllText(counter)) + 1 : 1;
            File.WriteAllText(counter, generation.ToString());
            return Run(generation, 0);
        }
        catch (Exception error)
        {
            File.WriteAllText("fixture-error.txt", error.ToString());
            return 2;
        }
    }

    private static int Run(int generation, int depth)
    {
        string name = "node-" + generation + "-" + depth;
        string lease = depth == 0 ? "kernel.lock" : name + ".lock";
        using (var held = new FileStream(lease, FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None))
        using (Process descendant = depth < 2 ? Spawn(generation, depth + 1) : null)
        {
            string record = Json.Serialize(new { pid = Process.GetCurrentProcess().Id, lease = lease });
            File.WriteAllText(name + ".tmp", record);
            File.Move(name + ".tmp", name + ".started");
            if (depth == 0)
            {
                Console.WriteLine("AUREUS_WEB_URL=http://127.0.0.1:12345/");
                var input = new Thread(delegate()
                {
                    int value = Console.OpenStandardInput().ReadByte();
                    File.WriteAllText("control-" + generation + ".tmp", value == 'R' ? "restart" : "shutdown");
                    File.Move("control-" + generation + ".tmp", "control-" + generation + ".received");
                });
                input.IsBackground = true;
                input.Start();
            }
            while (generation == 1 || !File.Exists("generation-" + generation + ".exit"))
                Thread.Sleep(20);
            if (descendant != null)
                descendant.WaitForExit();
        }
        return 0;
    }

    private static Process Spawn(int generation, int depth)
    {
        return Process.Start(new ProcessStartInfo(
            Process.GetCurrentProcess().MainModule.FileName,
            "--descendant " + generation + " " + depth
        ) { UseShellExecute = false, CreateNoWindow = true });
    }
}
