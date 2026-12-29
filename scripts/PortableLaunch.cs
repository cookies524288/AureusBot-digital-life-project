// Only the standalone build supplies an interpreter and initializes an empty home.
using System;
using System.IO;
using System.Windows.Forms;

internal static class PortableLaunch
{
    internal static bool Prepare(string root, ref string[] args)
    {
        if (args.Length > 1 || (args.Length == 1 && args[0] != "--fake"))
            throw new ArgumentException("启动器支持的参数为 --fake。");
        string home = DesktopWindow.DataDirectory(root);
        string config = Path.Combine(home, "config");
        if (args.Length == 0 && !File.Exists(Path.Combine(config, "models.toml")))
        {
            DialogResult result = MessageBox.Show(
                "还没有配置模型。是否先试运行？试运行不会调用真实模型。\n"
                + "空数据目录会使用示例身份。配置好模型后，请从托盘退出再打开 Aureus。\n\n" + home,
                "Aureus 试运行", MessageBoxButtons.YesNo, MessageBoxIcon.Question);
            if (result != DialogResult.Yes)
                return false;
            args = new string[] { "--fake" };
        }
        // WebView2 creates a profile in the home as soon as the window opens.
        // Check for an empty directory first and never replace an existing identity.
        if (!Directory.Exists(home) || Directory.GetFileSystemEntries(home).Length == 0)
        {
            Directory.CreateDirectory(config);
            File.Copy(Path.Combine(root, "config", "identity.example.toml"),
                Path.Combine(config, "identity.toml"), false);
        }
        Environment.SetEnvironmentVariable("AUREUS_HOME", home);
        if (String.IsNullOrWhiteSpace(Environment.GetEnvironmentVariable("AUREUS_SNOWLUMA_DIR")))
            Environment.SetEnvironmentVariable("AUREUS_SNOWLUMA_DIR", Path.Combine(root, "SnowLuma"));
        return true;
    }
}
