using System.Diagnostics;
using System.IO;
using System.Text;
using System.Text.Json;

namespace SuperAgent.Desktop;

/// <summary>
/// 管理SuperAgent Python桌面桥接进程，并通过JSON行协议执行领域工具。
/// </summary>
public sealed class DesktopBridgeClient : IAsyncDisposable
{
    private readonly ProcessStartInfo _startInfo;
    private readonly SemaphoreSlim _requestLock = new(1, 1);
    private Process? _process;

    /// <summary>
    /// 使用指定进程启动信息初始化桌面桥接客户端。
    /// </summary>
    /// <param name="startInfo">已配置标准输入输出重定向的桥接进程启动信息。</param>
    public DesktopBridgeClient(ProcessStartInfo startInfo)
    {
        _startInfo = startInfo;
    }

    /// <summary>
    /// 创建适用于安装包或源码工作区的默认桌面桥接客户端。
    /// </summary>
    /// <returns>尚未启动进程的桌面桥接客户端。</returns>
    /// <exception cref="FileNotFoundException">既找不到安装版桥接程序也找不到源码项目时抛出。</exception>
    public static DesktopBridgeClient CreateDefault()
    {
        return new DesktopBridgeClient(CreateDefaultStartInfo());
    }

    /// <summary>
    /// 启动桥接进程并验证协议健康状态。
    /// </summary>
    /// <param name="cancellationToken">取消启动与健康检查的令牌。</param>
    /// <returns>表示异步启动过程的任务。</returns>
    /// <exception cref="InvalidOperationException">桥接进程无法启动或健康检查失败时抛出。</exception>
    public async Task StartAsync(CancellationToken cancellationToken = default)
    {
        if (_process is { HasExited: false })
        {
            return;
        }

        var process = new Process { StartInfo = _startInfo, EnableRaisingEvents = true };
        if (!process.Start())
        {
            throw new InvalidOperationException("无法启动SuperAgent桌面桥接进程");
        }

        _process = process;
        _ = DrainErrorsAsync(process);
        using var health = await InvokeAsync("health", new { }, cancellationToken);
        if (health.RootElement.GetProperty("protocol_version").GetInt32() != 1)
        {
            throw new InvalidOperationException("桌面桥接协议版本不兼容");
        }
    }

    /// <summary>
    /// 调用一个桌面领域方法并返回独立的JSON结果文档。
    /// </summary>
    /// <param name="method">桌面协议方法名。</param>
    /// <param name="parameters">传给领域工具的业务参数对象。</param>
    /// <param name="cancellationToken">取消等待响应的令牌。</param>
    /// <param name="progressCallback">可选的同请求增量Agent事件接收函数。</param>
    /// <returns>调用成功后的领域结果文档，由调用方释放。</returns>
    /// <exception cref="InvalidOperationException">进程未启动、意外退出或后端返回业务错误时抛出。</exception>
    public async Task<JsonDocument> InvokeAsync(
        string method,
        object parameters,
        CancellationToken cancellationToken = default,
        Action<JsonElement>? progressCallback = null)
    {
        var process = _process;
        if (process is null || process.HasExited)
        {
            throw new InvalidOperationException("桌面桥接进程尚未运行");
        }

        await _requestLock.WaitAsync(cancellationToken);
        try
        {
            var request = JsonSerializer.Serialize(new
            {
                id = Guid.NewGuid().ToString("N"),
                method,
                @params = parameters,
                stream = progressCallback is not null,
            });
            await process.StandardInput.WriteLineAsync(request.AsMemory(), cancellationToken);
            await process.StandardInput.FlushAsync(cancellationToken);
            while (true)
            {
                var line = await process.StandardOutput.ReadLineAsync(cancellationToken);
                if (line is null)
                {
                    throw new InvalidOperationException("桌面桥接进程未返回响应");
                }

                using var response = JsonDocument.Parse(line);
                if (response.RootElement.TryGetProperty("event", out var progress))
                {
                    progressCallback?.Invoke(progress);
                    continue;
                }
                if (!response.RootElement.GetProperty("ok").GetBoolean())
                {
                    var error = response.RootElement.GetProperty("error");
                    var message = error.GetProperty("message").GetString();
                    throw new InvalidOperationException(message ?? "桌面后端调用失败");
                }

                var result = response.RootElement.GetProperty("result").GetRawText();
                return JsonDocument.Parse(result);
            }
        }
        finally
        {
            _requestLock.Release();
        }
    }

    /// <summary>
    /// 停止桥接进程并释放进程与同步资源。
    /// </summary>
    /// <returns>表示异步释放过程的任务。</returns>
    public async ValueTask DisposeAsync()
    {
        var process = _process;
        _process = null;
        if (process is not null)
        {
            process.StandardInput.Close();
            if (!process.HasExited)
            {
                using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(2));
                try
                {
                    await process.WaitForExitAsync(timeout.Token);
                }
                catch (OperationCanceledException)
                {
                    process.Kill(entireProcessTree: true);
                }
            }
            process.Dispose();
        }
        _requestLock.Dispose();
    }

    /// <summary>
    /// 解析安装版或源码工作区中的桌面桥接启动方式。
    /// </summary>
    /// <returns>配置完成的进程启动信息。</returns>
    /// <exception cref="FileNotFoundException">找不到可用桥接入口时抛出。</exception>
    private static ProcessStartInfo CreateDefaultStartInfo()
    {
        var configured = Environment.GetEnvironmentVariable("SUPERAGENT_BRIDGE_EXE");
        if (!string.IsNullOrWhiteSpace(configured))
        {
            return ConfigureStartInfo(configured, AppContext.BaseDirectory);
        }

        var packaged = Path.Combine(AppContext.BaseDirectory, "SuperAgent-Bridge.exe");
        if (File.Exists(packaged))
        {
            return ConfigureStartInfo(packaged, AppContext.BaseDirectory);
        }

        var directory = new DirectoryInfo(AppContext.BaseDirectory);
        while (directory is not null && !File.Exists(Path.Combine(directory.FullName, "pyproject.toml")))
        {
            directory = directory.Parent;
        }
        if (directory is null)
        {
            throw new FileNotFoundException("未找到SuperAgent-Bridge.exe或源码项目目录");
        }

        // 源码工作区优先使用已经同步好的虚拟环境入口，避免 uv 启动时因用户缓存
        // 权限异常而在健康检查前直接退出。
        var virtualEnvironmentBridge = Path.Combine(
            directory.FullName,
            ".venv",
            "Scripts",
            "video-agent-desktop-bridge.exe");
        if (File.Exists(virtualEnvironmentBridge))
        {
            return ConfigureStartInfo(virtualEnvironmentBridge, directory.FullName);
        }

        var info = ConfigureStartInfo("uv", directory.FullName);
        info.ArgumentList.Add("run");
        info.ArgumentList.Add("video-agent-desktop-bridge");
        return info;
    }

    /// <summary>
    /// 创建启用UTF-8标准输入输出重定向的进程启动信息。
    /// </summary>
    /// <param name="executable">桥接可执行文件或命令名称。</param>
    /// <param name="workingDirectory">桥接进程工作目录。</param>
    /// <returns>基础进程启动信息。</returns>
    private static ProcessStartInfo ConfigureStartInfo(string executable, string workingDirectory)
    {
        var info = new ProcessStartInfo
        {
            FileName = executable,
            WorkingDirectory = workingDirectory,
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            // JSON行协议禁止首行携带UTF-8 BOM，否则Python会把BOM视为非法JSON字符。
            StandardInputEncoding = new UTF8Encoding(encoderShouldEmitUTF8Identifier: false),
            StandardOutputEncoding = new UTF8Encoding(encoderShouldEmitUTF8Identifier: false),
            StandardErrorEncoding = new UTF8Encoding(encoderShouldEmitUTF8Identifier: false),
        };
        info.Environment["PYTHONUTF8"] = "1";
        info.Environment["PYTHONIOENCODING"] = "utf-8";
        return info;
    }

    /// <summary>
    /// 持续排空桥接进程标准错误，避免长时间运行时阻塞子进程。
    /// </summary>
    /// <param name="process">已经启动并重定向标准错误的桥接进程。</param>
    /// <returns>标准错误流结束时完成的任务。</returns>
    private static async Task DrainErrorsAsync(Process process)
    {
        while (await process.StandardError.ReadLineAsync() is not null)
        {
            // 后端错误会通过结构化响应返回，标准错误仅用于防止管道阻塞。
        }
    }
}
