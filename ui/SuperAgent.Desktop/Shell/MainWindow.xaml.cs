using System.IO;
using System.Text.Json;
using System.Windows;
using Microsoft.Web.WebView2.Core;
using Microsoft.Win32;

namespace SuperAgent.Desktop;

/// <summary>
/// 承载SuperAgent创作界面的桌面主窗口，并提供WebView2与Windows原生能力之间的桥接。
/// </summary>
public partial class MainWindow : Window
{
    /// <summary>
    /// 初始化桌面主窗口。
    /// </summary>
    public MainWindow()
    {
        InitializeComponent();
    }

    /// <summary>
    /// 在窗口加载后初始化WebView2，并打开随应用发布的前端页面。
    /// </summary>
    /// <param name="sender">触发加载事件的窗口对象。</param>
    /// <param name="e">窗口加载事件参数。</param>
    /// <exception cref="DirectoryNotFoundException">发布目录中不存在Web前端资源时抛出。</exception>
    private async void OnWindowLoaded(object sender, RoutedEventArgs e)
    {
        var webRoot = Path.Combine(AppContext.BaseDirectory, "web");
        if (!Directory.Exists(webRoot))
        {
            throw new DirectoryNotFoundException($"未找到Web前端资源目录：{webRoot}");
        }

        await Browser.EnsureCoreWebView2Async();
        Browser.CoreWebView2.SetVirtualHostNameToFolderMapping(
            "app.superagent.local",
            webRoot,
            CoreWebView2HostResourceAccessKind.DenyCors);
        Browser.CoreWebView2.WebMessageReceived += OnWebMessageReceived;
        Browser.Source = new Uri("https://app.superagent.local/index.html");
    }

    /// <summary>
    /// 处理前端发来的原生能力请求，包括素材选择和剪映导入演示反馈。
    /// </summary>
    /// <param name="sender">发送消息的WebView2核心对象。</param>
    /// <param name="e">包含JSON消息内容的WebView2事件参数。</param>
    private void OnWebMessageReceived(object? sender, CoreWebView2WebMessageReceivedEventArgs e)
    {
        using var message = JsonDocument.Parse(e.WebMessageAsJson);
        if (!message.RootElement.TryGetProperty("type", out var typeElement))
        {
            return;
        }

        switch (typeElement.GetString())
        {
            case "choose-materials":
            case "open-material":
                ChooseMaterialFolder();
                break;
            case "import-jianying":
                ShowJianyingImportConfirmation(message.RootElement);
                break;
        }
    }

    /// <summary>
    /// 打开Windows文件夹选择器，并把用户选择的素材目录通知给前端。
    /// </summary>
    private void ChooseMaterialFolder()
    {
        var dialog = new OpenFolderDialog
        {
            Title = "选择视频素材文件夹",
            Multiselect = false,
        };
        if (dialog.ShowDialog(this) != true)
        {
            return;
        }

        var response = JsonSerializer.Serialize(new
        {
            type = "materials-selected",
            path = dialog.FolderName,
            name = Path.GetFileName(dialog.FolderName),
        });
        Browser.CoreWebView2.PostWebMessageAsJson(response);
    }

    /// <summary>
    /// 展示剪映导入确认信息，明确演示版已进入桌面自动化交接节点。
    /// </summary>
    /// <param name="message">包含项目名称等导入上下文的前端消息。</param>
    private void ShowJianyingImportConfirmation(JsonElement message)
    {
        var projectName = message.TryGetProperty("projectName", out var nameElement)
            ? nameElement.GetString()
            : "SuperAgent 演示项目";
        MessageBox.Show(
            $"“{projectName}”已准备完成。\n\n下一步将调用现有剪映 10.7 UI 自动化流程创建草稿并导入片段与字幕。",
            "准备导入剪映",
            MessageBoxButton.OK,
            MessageBoxImage.Information);
    }
}
