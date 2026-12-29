// 启动器本地控制：命名互斥量、命名管道和 Job Object（D186、D204）。
// 单独成文件；build-launcher.ps1 必须把它和启动入口一起编译。
using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.IO.Pipes;
using System.Management;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;

internal enum LauncherCommand
{
    Open,
    Restart,
    Shutdown
}

/// <summary>启动器的本地控制通道：一个启动器同时只能处理一个生命周期请求（D204）。</summary>
internal sealed class LauncherControl : IDisposable
{
    // 管道客户端连上后迟迟不发请求时不一直占着控制通道；只影响控制，不影响启动本身。
    private const int ControlReadTimeoutMilliseconds = 5000;
    // 第二次双击时，第一个启动器可能还在创建管道，短暂等待再判定旧版（D186 第 2 条）。
    private const int ActivationTimeoutMilliseconds = 5000;
    private const int ControlBufferBytes = 4096;
    private const int MaxControlLineLength = 1024;

    private readonly string projectRoot;
    private readonly string pipeName;
    private readonly Func<LauncherCommand, string> handler;
    private readonly CancellationTokenSource stopping = new CancellationTokenSource();
    private Task serverTask;
    private bool disposed;

    public LauncherControl(string projectRoot, Func<LauncherCommand, string> handler)
    {
        this.projectRoot = NormalizeRoot(projectRoot);
        this.handler = handler;
        pipeName = PipeNameFor(this.projectRoot);
    }

    private static string NormalizeRoot(string projectRoot)
    {
        // AppDomain.BaseDirectory 带结尾分隔符；去掉它，路径比较和哈希才和 Python 的
        // Path.resolve() 一致。盘符根目录本身保留分隔符。
        string full = Path.GetFullPath(projectRoot);
        string root = Path.GetPathRoot(full);
        if (root != null && full.Length > root.Length)
            full = full.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
        return full;
    }

    /// <summary>由项目根目录生成互斥量名；数据根不同但安装目录相同的实例也只有一个启动器。</summary>
    public static string MutexNameFor(string projectRoot)
    {
        return "Local\\AureusLauncher-" + RootHash(projectRoot);
    }

    /// <summary>由项目根目录生成管道名；C# 和 Python 必须使用同一套规范化算法。</summary>
    public static string PipeNameFor(string projectRoot)
    {
        return "AureusControl-" + RootHash(projectRoot);
    }

    private static string RootHash(string projectRoot)
    {
        // 统一成反斜杠、去掉结尾分隔符、全部小写，再对 UTF-8 字节做 SHA-256；
        // Python 的 os.path.normcase 做同样的规范化（3.101 设计第 2.6 条）。
        string canonical = NormalizeRoot(projectRoot)
            .Replace('/', '\\')
            .ToLowerInvariant();
        using (SHA256 sha = SHA256.Create())
        {
            byte[] digest = sha.ComputeHash(Encoding.UTF8.GetBytes(canonical));
            var text = new StringBuilder(16);
            for (int index = 0; index < 8; index++)
                text.Append(digest[index].ToString("x2"));
            return text.ToString();
        }
    }

    /// <summary>在后台开始处理控制请求，不阻塞 WinForms 消息循环。</summary>
    public void Start()
    {
        serverTask = Task.Run(new Func<Task>(RunServerAsync));
    }

    private async Task RunServerAsync()
    {
        try
        {
            while (!stopping.IsCancellationRequested)
            {
                // 创建失败是服务启动失败，不能静默退出；交给外层提示维护者。
                NamedPipeServerStream server = CreateServer();
                try
                {
                    try
                    {
                        await server.WaitForConnectionAsync(stopping.Token).ConfigureAwait(false);
                    }
                    catch (OperationCanceledException)
                    {
                        return;
                    }
                    catch (ObjectDisposedException)
                    {
                        if (stopping.IsCancellationRequested)
                            return;
                        throw;
                    }
                    try
                    {
                        await HandleClientAsync(server).ConfigureAwait(false);
                    }
                    catch (IOException)
                    {
                        // 单个客户端中途断开或写响应失败：只结束这一次处理，继续接受下一个连接。
                    }
                    catch (ObjectDisposedException)
                    {
                        // 单个连接的管道已关闭，同样不影响下一次连接。
                    }
                }
                finally
                {
                    server.Dispose();
                }
            }
        }
        catch (Exception error)
        {
            // 控制通道不是启动器的生命线：托盘和看门狗仍然工作；但失败必须让维护者看见。
            MessageBox.Show(
                "本地控制通道已停止：" + error.Message + "\n请从托盘菜单重启或退出。",
                "Aureus 本地控制",
                MessageBoxButtons.OK,
                MessageBoxIcon.Warning);
        }
    }

    private NamedPipeServerStream CreateServer()
    {
        var security = new PipeSecurity();
        using (WindowsIdentity identity = WindowsIdentity.GetCurrent())
        {
            if (identity.User == null)
                throw new InvalidOperationException("无法确认当前用户，不能启动本地控制通道。");
            // 只允许当前用户连接；不继承其他访问规则（D186 第 4 条）。
            security.SetAccessRuleProtection(true, false);
            security.AddAccessRule(
                new PipeAccessRule(identity.User, PipeAccessRights.FullControl, AccessControlType.Allow)
            );
        }
        return new NamedPipeServerStream(
            pipeName,
            PipeDirection.InOut,
            1,
            PipeTransmissionMode.Byte,
            PipeOptions.Asynchronous,
            ControlBufferBytes,
            ControlBufferBytes,
            security
        );
    }

    private async Task HandleClientAsync(NamedPipeServerStream server)
    {
        using (var reader = new StreamReader(server, new UTF8Encoding(false), false, ControlBufferBytes, true))
        using (var writer = new StreamWriter(server, new UTF8Encoding(false)) { NewLine = "\n" })
        {
            Task<string> read = reader.ReadLineAsync();
            Task finished = await Task.WhenAny(read, Task.Delay(ControlReadTimeoutMilliseconds))
                .ConfigureAwait(false);
            if (finished != read)
                return;
            string line = await read.ConfigureAwait(false);
            if (line == null)
                return;
            string error = ProcessRequest(line, server);
            await WriteResponseAsync(writer, error).ConfigureAwait(false);
        }
    }

    private string ProcessRequest(string line, NamedPipeServerStream server)
    {
        LauncherCommand command;
        string error = ParseCommand(line, out command);
        if (error != null)
            return error;
        int clientPid = ClientProcessId(server);
        error = ValidateClient(clientPid, command);
        if (error != null)
            return error;
        return handler(command);
    }

    private static string ParseCommand(string line, out LauncherCommand command)
    {
        command = LauncherCommand.Open;
        if (line.Length == 0 || line.Length > MaxControlLineLength)
            return "控制请求格式不正确。";
        try
        {
            Dictionary<string, object> request =
                new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(line);
            object value;
            if (request == null || !request.TryGetValue("command", out value))
                return "控制请求格式不正确。";
            string name = value as string;
            if (name == "open")
            {
                command = LauncherCommand.Open;
                return null;
            }
            if (name == "restart")
            {
                command = LauncherCommand.Restart;
                return null;
            }
            if (name == "shutdown")
            {
                command = LauncherCommand.Shutdown;
                return null;
            }
            return "不支持的控制命令。";
        }
        catch (ArgumentException)
        {
            return "控制请求格式不正确。";
        }
        catch (InvalidOperationException)
        {
            return "控制请求格式不正确。";
        }
    }

    private static async Task WriteResponseAsync(StreamWriter writer, string error)
    {
        var payload = new Dictionary<string, object>();
        if (error == null)
        {
            payload["ok"] = true;
            payload["state"] = "accepted";
        }
        else
        {
            payload["ok"] = false;
            payload["error"] = error;
        }
        await writer.WriteLineAsync(new JavaScriptSerializer().Serialize(payload))
            .ConfigureAwait(false);
        await writer.FlushAsync().ConfigureAwait(false);
    }

    private static int ClientProcessId(NamedPipeServerStream server)
    {
        uint pid;
        if (!GetNamedPipeClientProcessId(server.SafePipeHandle.DangerousGetHandle(), out pid))
            return 0;
        return pid > int.MaxValue ? 0 : (int)pid;
    }

    private string ValidateClient(int clientPid, LauncherCommand command)
    {
        if (clientPid <= 0)
            return "无法确认控制客户端。";
        Process client;
        try
        {
            client = Process.GetProcessById(clientPid);
        }
        catch (ArgumentException)
        {
            return "控制客户端已经退出。";
        }
        using (client)
        {
            string executable;
            try
            {
                executable = client.MainModule.FileName;
            }
            catch (Win32Exception)
            {
                return "无法读取控制客户端路径。";
            }
            catch (InvalidOperationException)
            {
                return "无法读取控制客户端路径。";
            }
            if (command == LauncherCommand.Open)
            {
                // 二次双击只允许打开已有页面：同项目根、同一用户的启动器 exe（D204 第 1 条）。
                return IsLauncherExecutable(executable) ? null : "控制客户端不是本项目的启动器。";
            }
            string expected = Path.Combine(projectRoot, @".venv\Scripts\python.exe");
            string commandLine = ClientCommandLine(clientPid);
            if (commandLine == null || !HasModuleArgument(commandLine, "aureus.cli.debug_restart"))
                return "控制客户端不是本项目的调试脚本。";
            if (SamePath(executable, expected))
                return null;
            // 有些虚拟环境的 python.exe 是重定向层：实际执行脚本的是它的基础 python.exe。
            // 这时要求客户端的父进程正是项目 venv 的 python.exe，且同样带着调试模块命令行。
            int? parentPid = ClientParentProcessId(clientPid);
            if (parentPid == null)
                return "控制客户端不是本项目的调试脚本。";
            string parentExecutable = ClientExecutablePath(parentPid.Value);
            string parentCommandLine = ClientCommandLine(parentPid.Value);
            if (!SamePath(parentExecutable, expected)
                || parentCommandLine == null
                || !HasModuleArgument(parentCommandLine, "aureus.cli.debug_restart"))
                return "控制客户端不是本项目的调试脚本。";
            return null;
        }
    }

    private static string ClientExecutablePath(int pid)
    {
        try
        {
            using (Process process = Process.GetProcessById(pid))
                return process.MainModule.FileName;
        }
        catch (ArgumentException)
        {
            return null;
        }
        catch (Win32Exception)
        {
            return null;
        }
        catch (InvalidOperationException)
        {
            return null;
        }
    }

    private static int? ClientParentProcessId(int pid)
    {
        try
        {
            using (var searcher = new ManagementObjectSearcher(
                "SELECT ParentProcessId FROM Win32_Process WHERE ProcessId = " + pid.ToString()
            ))
            using (ManagementObjectCollection results = searcher.Get())
            {
                foreach (ManagementObject item in results)
                {
                    object value = item["ParentProcessId"];
                    if (value is uint)
                        return (int)(uint)value;
                    if (value is int)
                        return (int)value;
                }
            }
        }
        catch (ManagementException)
        {
            return null;
        }
        catch (COMException)
        {
            return null;
        }
        catch (UnauthorizedAccessException)
        {
            return null;
        }
        return null;
    }

    private bool IsLauncherExecutable(string executable)
    {
        string full = Path.GetFullPath(executable);
        string directory = Path.GetDirectoryName(full);
        if (directory == null || !string.Equals(directory, projectRoot, StringComparison.OrdinalIgnoreCase))
            return false;
        string name = Path.GetFileName(full);
        return name.StartsWith("Aureus", StringComparison.OrdinalIgnoreCase)
            && name.EndsWith(".exe", StringComparison.OrdinalIgnoreCase);
    }

    private bool SamePath(string value, string expected)
    {
        return string.Equals(
            Path.GetFullPath(value),
            Path.GetFullPath(expected),
            StringComparison.OrdinalIgnoreCase
        );
    }

    private static string ClientCommandLine(int pid)
    {
        try
        {
            using (var searcher = new ManagementObjectSearcher(
                "SELECT CommandLine FROM Win32_Process WHERE ProcessId = " + pid.ToString()
            ))
            using (ManagementObjectCollection results = searcher.Get())
            {
                foreach (ManagementObject item in results)
                    return item["CommandLine"] as string;
            }
        }
        catch (ManagementException)
        {
            return null;
        }
        catch (COMException)
        {
            return null;
        }
        catch (UnauthorizedAccessException)
        {
            return null;
        }
        return null;
    }

    private static bool HasModuleArgument(string commandLine, string module)
    {
        string[] parts = commandLine.Split(
            new[] { ' ', '\t' },
            StringSplitOptions.RemoveEmptyEntries
        );
        for (int index = 0; index + 1 < parts.Length; index++)
        {
            if (parts[index] == "-m"
                && string.Equals(parts[index + 1].Trim('"', '\''), module, StringComparison.OrdinalIgnoreCase))
                return true;
        }
        return false;
    }

    /// <summary>互斥量已被占用时，连接管道只发送 open；失败时返回 false，不启动第二套内核。</summary>
    public static bool TryActivateExisting(string projectRoot)
    {
        string pipeName = PipeNameFor(projectRoot);
        try
        {
            using (var client = new NamedPipeClientStream(".", pipeName, PipeDirection.InOut))
            {
                client.Connect(ActivationTimeoutMilliseconds);
                using (var writer = new StreamWriter(client, new UTF8Encoding(false), ControlBufferBytes, leaveOpen: true) { AutoFlush = true, NewLine = "\n" })
                using (var reader = new StreamReader(client, new UTF8Encoding(false), true, ControlBufferBytes, leaveOpen: true))
                {
                    writer.WriteLine("{\"command\":\"open\"}");
                    Task<string> read = reader.ReadLineAsync();
                    if (!read.Wait(ControlReadTimeoutMilliseconds))
                        return false;
                    string line = read.Result;
                    if (line == null)
                        return false;
                    Dictionary<string, object> response =
                        new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(line);
                    object ok;
                    return response != null
                        && response.TryGetValue("ok", out ok)
                        && ok is bool
                        && (bool)ok;
                }
            }
        }
        catch (TimeoutException)
        {
            return false;
        }
        catch (IOException)
        {
            return false;
        }
        catch (AggregateException)
        {
            return false;
        }
        catch (ArgumentException)
        {
            return false;
        }
        catch (InvalidOperationException)
        {
            return false;
        }
    }

    public void Dispose()
    {
        if (disposed)
            return;
        disposed = true;
        stopping.Cancel();
        try
        {
            if (serverTask != null)
                serverTask.Wait(TimeSpan.FromSeconds(1));
        }
        catch (AggregateException) { }
        stopping.Dispose();
    }

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool GetNamedPipeClientProcessId(IntPtr pipe, out uint clientProcessId);
}

/// <summary>启动器持有的 Job Object：最后一个句柄关闭时系统结束整棵 Python 进程树（D186）。</summary>
internal sealed class LauncherJob : IDisposable
{
    private const int JobObjectExtendedLimitInformation = 9;
    private const uint JobObjectLimitKillOnJobClose = 0x2000;

    private IntPtr handle;

    public LauncherJob()
    {
        handle = CreateJobObject(IntPtr.Zero, null);
        if (handle == IntPtr.Zero)
            throw new Win32Exception(
                Marshal.GetLastWin32Error(),
                "无法创建 Job Object，不能安全托管 Python 进程树。"
            );
        var information = new JobExtendedLimitInformation();
        information.BasicLimitInformation.LimitFlags = JobObjectLimitKillOnJobClose;
        int length = Marshal.SizeOf(typeof(JobExtendedLimitInformation));
        IntPtr buffer = Marshal.AllocHGlobal(length);
        try
        {
            Marshal.StructureToPtr(information, buffer, false);
            if (!SetInformationJobObject(
                handle,
                JobObjectExtendedLimitInformation,
                buffer,
                (uint)length
            ))
                throw new Win32Exception(
                    Marshal.GetLastWin32Error(),
                    "无法设置 Job Object 的结束策略。"
                );
        }
        finally
        {
            Marshal.FreeHGlobal(buffer);
        }
    }

    /// <summary>把子进程加入 Job；失败时抛出异常，不退回未托管的启动方式。</summary>
    public void Assign(Process process)
    {
        IntPtr processHandle;
        try
        {
            processHandle = process.Handle;
        }
        catch (InvalidOperationException)
        {
            throw new InvalidOperationException(
                "Python 进程启动后立即退出，无法加入 Job Object。"
            );
        }
        if (!AssignProcessToJobObject(handle, processHandle))
            throw new Win32Exception(
                Marshal.GetLastWin32Error(),
                "无法把 Python 进程加入 Job Object，启动器不会在不受托管的情况下继续。"
            );
    }

    public void Dispose()
    {
        if (handle == IntPtr.Zero)
            return;
        CloseHandle(handle);
        handle = IntPtr.Zero;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct JobBasicLimitInformation
    {
        public long PerProcessUserTimeLimit;
        public long PerJobUserTimeLimit;
        public uint LimitFlags;
        public UIntPtr MinimumWorkingSetSize;
        public UIntPtr MaximumWorkingSetSize;
        public uint ActiveProcessLimit;
        public UIntPtr Affinity;
        public uint PriorityClass;
        public uint SchedulingClass;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct IoCounters
    {
        public ulong ReadOperationCount;
        public ulong WriteOperationCount;
        public ulong OtherOperationCount;
        public ulong ReadTransferCount;
        public ulong WriteTransferCount;
        public ulong OtherTransferCount;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct JobExtendedLimitInformation
    {
        public JobBasicLimitInformation BasicLimitInformation;
        public IoCounters IoInfo;
        public UIntPtr ProcessMemoryLimit;
        public UIntPtr JobMemoryLimit;
        public UIntPtr PeakProcessMemoryUsed;
        public UIntPtr PeakJobMemoryUsed;
    }

    [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    private static extern IntPtr CreateJobObject(IntPtr attributes, string name);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool SetInformationJobObject(
        IntPtr job,
        int informationClass,
        IntPtr information,
        uint informationLength
    );

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool AssignProcessToJobObject(IntPtr job, IntPtr process);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool CloseHandle(IntPtr handle);
}
