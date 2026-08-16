using Xunit;

namespace SuperAgent.Desktop.Tests;

/// <summary>
/// 验证原素材预览地址的目录隔离和HTTP字节范围解析。
/// </summary>
public sealed class MaterialMediaRequestTests : IDisposable
{
    private readonly string _root = Path.Combine(Path.GetTempPath(), $"superagent-media-{Guid.NewGuid():N}");

    /// <summary>
    /// 初始化临时素材目录和固定长度的测试视频文件。
    /// </summary>
    public MaterialMediaRequestTests()
    {
        Directory.CreateDirectory(_root);
        File.WriteAllBytes(Path.Combine(_root, "示例.mp4"), new byte[100]);
    }

    /// <summary>
    /// 验证浏览器完整请求会返回文件全部字节并声明Range能力。
    /// </summary>
    [Fact]
    public void ResolveReturnsFullFileWhenRangeIsMissing()
    {
        var result = MaterialMediaRequest.Resolve(
            _root,
            "https://materials.superagent.local/%E7%A4%BA%E4%BE%8B.mp4",
            null);

        Assert.Equal(200, result.StatusCode);
        Assert.Equal(0, result.Offset);
        Assert.Equal(100, result.Length);
        Assert.Contains("Accept-Ranges: bytes", result.BuildHeaders("video/mp4"));
    }

    /// <summary>
    /// 验证播放器分段请求会返回206以及精确的Content-Range。
    /// </summary>
    [Fact]
    public void ResolveReturnsRequestedByteRange()
    {
        var result = MaterialMediaRequest.Resolve(
            _root,
            "https://materials.superagent.local/%E7%A4%BA%E4%BE%8B.mp4",
            "bytes=10-29");

        Assert.Equal(206, result.StatusCode);
        Assert.Equal(10, result.Offset);
        Assert.Equal(20, result.Length);
        Assert.Contains("Content-Range: bytes 10-29/100", result.BuildHeaders("video/mp4"));
    }

    /// <summary>
    /// 验证素材地址不能通过父目录片段读取授权目录之外的文件。
    /// </summary>
    [Fact]
    public void ResolveRejectsPathOutsideAuthorizedRoot()
    {
        Assert.Throws<InvalidOperationException>(() => MaterialMediaRequest.Resolve(
            _root,
            "https://materials.superagent.local/%2E%2E%2Foutside.mp4",
            null));
    }

    /// <summary>
    /// 删除当前测试创建的临时素材目录。
    /// </summary>
    public void Dispose()
    {
        Directory.Delete(_root, recursive: true);
        GC.SuppressFinalize(this);
    }
}
