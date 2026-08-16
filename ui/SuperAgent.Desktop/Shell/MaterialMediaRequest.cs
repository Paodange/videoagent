using System.Globalization;
using System.IO;

namespace SuperAgent.Desktop;

/// <summary>
/// 解析素材预览请求，并将浏览器的字节范围转换为安全的本地文件读取范围。
/// </summary>
internal static class MaterialMediaRequest
{
    /// <summary>
    /// 解析素材虚拟地址和可选的HTTP Range请求。
    /// </summary>
    /// <param name="materialsRoot">用户已授权的素材根目录。</param>
    /// <param name="requestUri">WebView2请求的素材虚拟地址。</param>
    /// <param name="rangeHeader">浏览器发送的Range请求头；未发送时为空。</param>
    /// <returns>可安全读取的本地文件路径、字节范围和HTTP响应信息。</returns>
    /// <exception cref="InvalidOperationException">请求越过素材根目录、文件不存在或Range格式不合法时抛出。</exception>
    internal static MaterialMediaRange Resolve(
        string materialsRoot,
        string requestUri,
        string? rangeHeader)
    {
        var root = Path.GetFullPath(materialsRoot)
            .TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
        var uri = new Uri(requestUri, UriKind.Absolute);
        var relativePath = Uri.UnescapeDataString(uri.AbsolutePath)
            .TrimStart('/')
            .Replace('/', Path.DirectorySeparatorChar);
        var filePath = Path.GetFullPath(Path.Combine(root, relativePath));
        var rootPrefix = root + Path.DirectorySeparatorChar;
        if (!filePath.StartsWith(rootPrefix, StringComparison.OrdinalIgnoreCase)
            || !File.Exists(filePath))
        {
            throw new InvalidOperationException("素材预览文件不存在或超出已授权目录");
        }

        var totalLength = new FileInfo(filePath).Length;
        if (string.IsNullOrWhiteSpace(rangeHeader))
        {
            return new MaterialMediaRange(filePath, 0, totalLength, totalLength, 200, "OK");
        }

        if (!rangeHeader.StartsWith("bytes=", StringComparison.OrdinalIgnoreCase)
            || rangeHeader.Contains(','))
        {
            throw new InvalidOperationException("素材预览仅支持单个字节范围");
        }

        var parts = rangeHeader[6..].Split('-', 2);
        if (parts.Length != 2)
        {
            throw new InvalidOperationException("素材预览Range格式不合法");
        }

        long start;
        long end;
        if (string.IsNullOrWhiteSpace(parts[0]))
        {
            if (!long.TryParse(parts[1], NumberStyles.None, CultureInfo.InvariantCulture, out var suffixLength)
                || suffixLength <= 0)
            {
                throw new InvalidOperationException("素材预览Range后缀长度不合法");
            }
            suffixLength = Math.Min(suffixLength, totalLength);
            start = totalLength - suffixLength;
            end = totalLength - 1;
        }
        else
        {
            if (!long.TryParse(parts[0], NumberStyles.None, CultureInfo.InvariantCulture, out start)
                || start < 0
                || start >= totalLength)
            {
                throw new InvalidOperationException("素材预览Range起点超出文件范围");
            }
            if (string.IsNullOrWhiteSpace(parts[1]))
            {
                end = totalLength - 1;
            }
            else if (!long.TryParse(parts[1], NumberStyles.None, CultureInfo.InvariantCulture, out end)
                || end < start)
            {
                throw new InvalidOperationException("素材预览Range终点不合法");
            }
            end = Math.Min(end, totalLength - 1);
        }

        return new MaterialMediaRange(
            filePath,
            start,
            end - start + 1,
            totalLength,
            206,
            "Partial Content");
    }
}

/// <summary>
/// 表示一次素材媒体请求最终允许读取的文件字节范围。
/// </summary>
/// <param name="FilePath">已通过根目录校验的本地文件路径。</param>
/// <param name="Offset">从文件起点计算的读取偏移。</param>
/// <param name="Length">本次响应允许读取的字节数。</param>
/// <param name="TotalLength">素材文件的总字节数。</param>
/// <param name="StatusCode">应返回给浏览器的HTTP状态码。</param>
/// <param name="ReasonPhrase">应返回给浏览器的HTTP状态说明。</param>
internal sealed record MaterialMediaRange(
    string FilePath,
    long Offset,
    long Length,
    long TotalLength,
    int StatusCode,
    string ReasonPhrase)
{
    /// <summary>
    /// 生成WebView2媒体响应所需的HTTP头，确保浏览器可以分段加载和拖动进度条。
    /// </summary>
    /// <param name="contentType">根据素材扩展名确定的媒体类型。</param>
    /// <returns>包含长度、Range能力和媒体类型的响应头文本。</returns>
    internal string BuildHeaders(string contentType)
    {
        var headers = $"Content-Type: {contentType}\r\n"
            + $"Content-Length: {Length}\r\n"
            + "Accept-Ranges: bytes\r\n"
            + "Cache-Control: no-store\r\n";
        if (StatusCode == 206)
        {
            headers += $"Content-Range: bytes {Offset}-{Offset + Length - 1}/{TotalLength}\r\n";
        }
        return headers;
    }
}
