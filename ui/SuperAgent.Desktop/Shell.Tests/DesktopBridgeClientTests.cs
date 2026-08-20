using Xunit;

namespace SuperAgent.Desktop.Tests;

/// <summary>
/// 验证WPF宿主与真实Python桌面桥接进程之间的协议通信。
/// </summary>
public sealed class DesktopBridgeClientTests
{
    /// <summary>
    /// 验证默认源码启动方式能够完成健康检查并返回协议方法。
    /// </summary>
    /// <returns>异步桥接调用完成时结束的任务。</returns>
    [Fact]
    public async Task DefaultClientInvokesRealBridgeHealthCheck()
    {
        await using var client = DesktopBridgeClient.CreateDefault();

        await client.StartAsync();
        using var health = await client.InvokeAsync("health", new { });

        Assert.Equal(1, health.RootElement.GetProperty("protocol_version").GetInt32());
        Assert.Contains(
            health.RootElement.GetProperty("methods").EnumerateArray(),
            item => item.GetString() == "edit.create_logical");
    }

    /// <summary>
    /// 验证后端业务错误会转换为桌面端可处理的异常。
    /// </summary>
    /// <returns>异步错误调用完成时结束的任务。</returns>
    [Fact]
    public async Task InvokeAsyncRaisesStructuredBackendError()
    {
        await using var client = DesktopBridgeClient.CreateDefault();
        await client.StartAsync();

        var error = await Assert.ThrowsAsync<InvalidOperationException>(
            () => client.InvokeAsync("unknown.method", new { }));

        Assert.Contains("不支持的桌面方法", error.Message);
    }
}
