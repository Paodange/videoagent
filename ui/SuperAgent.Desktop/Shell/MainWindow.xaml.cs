using System.IO;
using System.Text.Json;
using System.Windows;
using Microsoft.Web.WebView2.Core;
using Microsoft.Win32;

namespace SuperAgent.Desktop;

/// <summary>
/// 承载SuperAgent创作界面的桌面主窗口，并编排真实素材分析、逻辑粗剪和预览任务。
/// </summary>
public partial class MainWindow : Window
{
    private static readonly object DesktopLogLock = new();
    private readonly string _mediaRoot = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
        "SuperAgent",
        "desktop-output");
    private readonly string _desktopLogPath = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
        "SuperAgent",
        "desktop.log");
    private DesktopBridgeClient? _bridge;
    private CancellationTokenSource? _workflowCancellation;
    private string? _materialsPath;
    private string? _currentTaskId;
    private string? _currentProjectId;
    private string? _currentEditId;
    private string? _currentNarrativePlanId;
    private string? _preparedJianyingEditId;
    private string? _preparedJianyingPackage;
    private string? _preparedJianyingProjectName;
    private IReadOnlyList<string> _selectedMaterialIds = [];
    private string? _agentRunId;
    private long _agentRunStartedAt;
    private int _agentEventSequence;

    /// <summary>
    /// 初始化桌面主窗口。
    /// </summary>
    public MainWindow()
    {
        InitializeComponent();
    }

    /// <summary>
    /// 初始化WebView2静态资源、媒体映射和Python桌面桥接进程。
    /// </summary>
    /// <param name="sender">触发加载事件的窗口对象。</param>
    /// <param name="e">窗口加载事件参数。</param>
    /// <exception cref="DirectoryNotFoundException">发布目录中不存在Web前端资源时抛出。</exception>
    private async void OnWindowLoaded(object sender, RoutedEventArgs e)
    {
        WriteDesktopLog("window.loaded", "开始初始化桌面窗口");
        var webRoot = Path.Combine(AppContext.BaseDirectory, "web");
        if (!Directory.Exists(webRoot))
        {
            throw new DirectoryNotFoundException($"未找到Web前端资源目录：{webRoot}");
        }

        Directory.CreateDirectory(_mediaRoot);
        await Browser.EnsureCoreWebView2Async();
        Browser.CoreWebView2.SetVirtualHostNameToFolderMapping(
            "app.superagent.local",
            webRoot,
            CoreWebView2HostResourceAccessKind.DenyCors);
        Browser.CoreWebView2.SetVirtualHostNameToFolderMapping(
            "media.superagent.local",
            _mediaRoot,
            CoreWebView2HostResourceAccessKind.Allow);
        Browser.CoreWebView2.AddWebResourceRequestedFilter(
            "https://materials.superagent.local/*",
            CoreWebView2WebResourceContext.All);
        Browser.CoreWebView2.WebResourceRequested += OnMaterialWebResourceRequested;
        Browser.CoreWebView2.WebMessageReceived += OnWebMessageReceived;
        Browser.Source = new Uri("https://app.superagent.local/index.html");

        try
        {
            _bridge = DesktopBridgeClient.CreateDefault();
            await _bridge.StartAsync();
            WriteDesktopLog("bridge.ready", "桌面桥接健康检查通过");
            await LoadModelSettingsAsync();
            await LoadMaterialLibraryAsync();
        }
        catch (Exception error)
        {
            WriteDesktopLog("bridge.failed", error.GetType().Name);
            PostWebMessage(new
            {
                type = "bridge-unavailable",
                message = $"视频处理服务启动失败：{error.Message}",
            });
        }
    }

    /// <summary>
    /// 在窗口关闭时取消当前工作流并释放桌面桥接进程。
    /// </summary>
    /// <param name="sender">触发关闭事件的窗口对象。</param>
    /// <param name="e">窗口关闭事件参数。</param>
    private async void OnWindowClosed(object? sender, EventArgs e)
    {
        _workflowCancellation?.Cancel();
        if (_bridge is not null)
        {
            await _bridge.DisposeAsync();
        }
    }

    /// <summary>
    /// 处理前端发来的素材选择、真实生成、取消和剪映导入请求。
    /// </summary>
    /// <param name="sender">发送消息的WebView2核心对象。</param>
    /// <param name="e">包含JSON消息内容的WebView2事件参数。</param>
    private async void OnWebMessageReceived(
        object? sender,
        CoreWebView2WebMessageReceivedEventArgs e)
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
                await ChooseMaterialFolderAsync();
                break;
            case "load-material-workspace":
                await LoadMaterialWorkspaceAsync();
                break;
            case "load-material-library":
                await LoadMaterialLibraryAsync();
                break;
            case "activate-material-folder":
                await ActivateMaterialFolderAsync(message.RootElement);
                break;
            case "relink-material-folder":
                await RelinkMaterialFolderAsync(message.RootElement);
                break;
            case "update-transcript-span":
                await UpdateTranscriptSpanAsync(message.RootElement);
                break;
            case "start-generation":
                await StartGenerationAsync(message.RootElement);
                break;
            case "parse-generation-requirement":
                await ParseGenerationRequirementAsync(message.RootElement);
                break;
            case "analyze-materials":
                await AnalyzeMaterialsAsync();
                break;
            case "complete-requirements":
                await CompleteRequirementsAsync(message.RootElement);
                break;
            case "continue-with-creation-settings":
            case "regenerate-narrative":
                await RegenerateNarrativeAsync(message.RootElement);
                break;
            case "confirm-narrative-plan":
                await ConfirmNarrativePlanAsync(message.RootElement);
                break;
            case "cancel-generation":
                await CancelGenerationAsync();
                break;
            case "revise-edit":
                await ReviseEditAsync(message.RootElement);
                break;
            case "revise-edit-natural":
                await ParseNaturalEditRevisionAsync(message.RootElement);
                break;
            case "import-jianying":
                await RunJianyingImportAsync(message.RootElement);
                break;
            case "load-model-settings":
                await LoadModelSettingsAsync();
                break;
            case "save-model-settings":
                await SaveModelSettingsAsync(message.RootElement);
                break;
            case "test-model-settings":
                await TestModelSettingsAsync(message.RootElement);
                break;
        }
    }

    /// <summary>
    /// 应用前端提交的单次受控剪辑修订，并重新渲染真实预览。
    /// </summary>
    /// <param name="message">包含剪辑ID、修订原因和结构化操作列表的前端消息。</param>
    /// <returns>修订与预览完成、取消或失败时结束的任务。</returns>
    private async Task ReviseEditAsync(JsonElement message)
    {
        if (_workflowCancellation is not null)
        {
            return;
        }
        if (_bridge is null)
        {
            PostWorkflowFailure("视频处理服务尚未就绪，请重新启动应用");
            return;
        }

        try
        {
            var editId = GetRequiredString(message, "editId", "缺少待修订的剪辑ID");
            var reason = GetRequiredString(message, "reason", "请说明本次片段修订原因");
            if (!message.TryGetProperty("operations", out var operations)
                || operations.ValueKind != JsonValueKind.Array
                || operations.GetArrayLength() == 0)
            {
                throw new InvalidOperationException("片段修订操作不能为空");
            }

            _workflowCancellation = new CancellationTokenSource();
            var cancellationToken = _workflowCancellation.Token;
            PostWorkflowStatus(3, "running", "正在应用片段修订并同步字幕");
            using var revised = await _bridge.InvokeAsync(
                "edit.revise",
                new
                {
                    edit_id = editId,
                    reason,
                    operations = JsonSerializer.Deserialize<object>(operations.GetRawText()),
                },
                cancellationToken);
            _currentEditId = revised.RootElement.GetProperty("id").GetString()
                ?? throw new InvalidOperationException("修订任务未返回剪辑ID");
            _preparedJianyingEditId = null;
            _preparedJianyingPackage = null;
            _preparedJianyingProjectName = null;

            PostWorkflowStatus(3, "running", "正在重新渲染修订后的真实预览");
            using var render = await _bridge.InvokeAsync(
                "edit.render_preview",
                new { edit_id = _currentEditId },
                cancellationToken);
            var renderStatus = await WaitForTaskAsync(
                render.RootElement.GetProperty("id").GetString()!,
                3,
                cancellationToken);
            var previewPath = renderStatus.GetProperty("result").GetProperty("output").GetString()
                ?? throw new InvalidOperationException("预览任务未返回输出文件");
            var previewUrl = PrepareMediaUrl(previewPath, _currentEditId);

            PostWebMessage(new
            {
                type = "revision-completed",
                stage = 3,
                editId = _currentEditId,
                previewUrl,
                edit = JsonSerializer.Deserialize<object>(revised.RootElement.GetRawText()),
            });
        }
        catch (OperationCanceledException)
        {
            PostWebMessage(new { type = "workflow-cancelled", message = "已取消片段修订" });
        }
        catch (Exception error)
        {
            PostWorkflowFailure(error.Message);
        }
        finally
        {
            _currentTaskId = null;
            _workflowCancellation?.Dispose();
            _workflowCancellation = null;
        }
    }

    /// <summary>
    /// 使用文本模型把用户对当前成片的自然语言修改解析为局部操作或重规划意图。
    /// </summary>
    /// <param name="message">包含修改指令、脱敏片段摘要和当前创作设置的前端消息。</param>
    /// <returns>解析结果、取消或失败消息发送完成时结束的任务。</returns>
    private async Task ParseNaturalEditRevisionAsync(JsonElement message)
    {
        if (_workflowCancellation is not null)
        {
            return;
        }
        if (_bridge is null || _currentEditId is null)
        {
            PostWorkflowFailure("请先生成视频，再用自然语言修改当前成片");
            return;
        }
        try
        {
            var instruction = GetRequiredString(message, "instruction", "请输入视频修改要求");
            if (!message.TryGetProperty("clips", out var clips)
                || clips.ValueKind != JsonValueKind.Array
                || clips.GetArrayLength() == 0)
            {
                throw new InvalidOperationException("当前成片没有可供AI理解的片段上下文");
            }
            if (!message.TryGetProperty("current", out var current)
                || current.ValueKind != JsonValueKind.Object)
            {
                throw new InvalidOperationException("当前成片创作设置不完整");
            }
            StartAgentRun();
            _workflowCancellation = new CancellationTokenSource();
            var cancellationToken = _workflowCancellation.Token;
            PostWorkflowStatus(
                3,
                "running",
                "正在理解你对当前成片的修改",
                phase: "revision");
            using var parsed = await _bridge.InvokeAsync(
                "ai.parse_edit_revision",
                new
                {
                    instruction,
                    clips = JsonSerializer.Deserialize<object>(clips.GetRawText()),
                    current = JsonSerializer.Deserialize<object>(current.GetRawText()),
                },
                cancellationToken);
            var parsedRoot = parsed.RootElement;
            var summary = parsedRoot.GetProperty("summary").GetString()
                ?? "修改意图已解析";
            PostAgentEvent(
                "revision",
                "completed",
                "修改意图已解析",
                summary);
            PostWebMessage(new
            {
                type = "edit-revision-intent-ready",
                editId = _currentEditId,
                instruction,
                intent = JsonSerializer.Deserialize<object>(parsedRoot.GetRawText()),
            });
        }
        catch (OperationCanceledException)
        {
            PostAgentEvent("revision", "cancelled", "修改任务已停止", "用户取消了修改解析");
            PostWebMessage(new { type = "workflow-cancelled", message = "已取消视频修改" });
        }
        catch (Exception error)
        {
            PostWorkflowFailure(error.Message);
        }
        finally
        {
            _workflowCancellation?.Dispose();
            _workflowCancellation = null;
        }
    }

    /// <summary>
    /// 打开Windows文件夹选择器，授权目录并通知前端等待统一生成。
    /// </summary>
    /// <returns>文件夹选择取消，或目录授权完成时结束的任务。</returns>
    private async Task ChooseMaterialFolderAsync()
    {
        if (_workflowCancellation is not null)
        {
            return;
        }
        var dialog = new OpenFolderDialog
        {
            Title = "选择视频素材文件夹",
            Multiselect = false,
        };
        if (dialog.ShowDialog(this) != true)
        {
            WriteDesktopLog("materials.cancelled", "用户取消选择素材目录");
            return;
        }
        if (_bridge is null)
        {
            PostWorkflowFailure("视频处理服务尚未就绪，请重新启动应用");
            return;
        }
        try
        {
            WriteDesktopLog("materials.authorizing", "开始授权用户选择的素材目录");
            PostWebMessage(new
            {
                type = "materials-selection-started",
                name = Path.GetFileName(dialog.FolderName),
            });
            // 原生文件夹选择只代表用户意图，还必须同步TrialConfig后才能创建项目。
            using var _ = await _bridge.InvokeAsync(
                "config.authorize_workspace",
                new { materials_dir = dialog.FolderName, output_dir = _mediaRoot });
            _materialsPath = dialog.FolderName;
            _currentProjectId = null;
            _currentEditId = null;
            _currentNarrativePlanId = null;
            _selectedMaterialIds = [];
            await EnsureCurrentProjectAsync(
                CancellationToken.None,
                "library-registration");
            // 素材通过带Range支持的请求处理器读取，避免虚拟目录映射加载大媒体过慢。
            PostWebMessage(new
            {
                type = "materials-selected",
                projectId = _currentProjectId,
                path = dialog.FolderName,
                name = Path.GetFileName(dialog.FolderName),
            });
            WriteDesktopLog("materials.authorized", "素材目录授权完成并已回传前端");
            WriteDesktopLog("materials.mapping.ready", "素材媒体Range请求处理器已就绪");
            await LoadMaterialLibraryAsync();
        }
        catch (Exception error)
        {
            WriteDesktopLog("materials.failed", error.GetType().Name);
            PostWorkflowFailure($"素材目录授权失败：{error.Message}");
        }
    }

    /// <summary>
    /// 响应WebView2的原素材读取请求，并支持播放器按字节范围加载和拖动。
    /// </summary>
    /// <param name="sender">发起资源请求的WebView2核心对象。</param>
    /// <param name="e">包含素材地址、请求头和待写入响应的资源事件参数。</param>
    private void OnMaterialWebResourceRequested(
        object? sender,
        CoreWebView2WebResourceRequestedEventArgs e)
    {
        if (_materialsPath is null)
        {
            e.Response = Browser.CoreWebView2.Environment.CreateWebResourceResponse(
                null,
                404,
                "Not Found",
                "Content-Length: 0\r\n");
            return;
        }

        try
        {
            string? rangeHeader = null;
            try
            {
                rangeHeader = e.Request.Headers.GetHeader("Range");
            }
            catch (ArgumentException)
            {
                // WebView2在请求头不存在时会抛出参数异常，按完整文件请求处理。
            }

            var mediaRange = MaterialMediaRequest.Resolve(
                _materialsPath,
                e.Request.Uri,
                rangeHeader);
            var stream = new FileStream(
                mediaRange.FilePath,
                FileMode.Open,
                FileAccess.Read,
                FileShare.ReadWrite | FileShare.Delete);
            stream.Seek(mediaRange.Offset, SeekOrigin.Begin);
            e.Response = Browser.CoreWebView2.Environment.CreateWebResourceResponse(
                stream,
                mediaRange.StatusCode,
                mediaRange.ReasonPhrase,
                mediaRange.BuildHeaders(GetMediaContentType(mediaRange.FilePath)));
        }
        catch (Exception error) when (error is InvalidOperationException or IOException or UnauthorizedAccessException)
        {
            WriteDesktopLog("materials.media.failed", error.Message);
            e.Response = Browser.CoreWebView2.Environment.CreateWebResourceResponse(
                null,
                416,
                "Range Not Satisfiable",
                "Content-Length: 0\r\n");
        }
    }

    /// <summary>
    /// 根据素材文件扩展名确定浏览器媒体响应类型。
    /// </summary>
    /// <param name="filePath">待预览素材的本地文件路径。</param>
    /// <returns>可供HTML媒体元素识别的MIME类型。</returns>
    private static string GetMediaContentType(string filePath) =>
        Path.GetExtension(filePath).ToLowerInvariant() switch
        {
            ".mp4" => "video/mp4",
            ".mov" => "video/quicktime",
            ".m4v" => "video/x-m4v",
            ".webm" => "video/webm",
            ".mp3" => "audio/mpeg",
            ".wav" => "audio/wav",
            ".m4a" => "audio/mp4",
            _ => "application/octet-stream",
        };

    /// <summary>
    /// 加载当前项目逐素材状态和可人工校正的逐句转录。
    /// </summary>
    /// <returns>工作区数据或空状态发送给前端时结束的任务。</returns>
    private async Task LoadMaterialWorkspaceAsync()
    {
        await LoadMaterialLibraryAsync();
        if (_bridge is null || _currentProjectId is null)
        {
            PostWebMessage(new
            {
                type = "material-workspace-loaded",
                status = (object?)null,
                transcripts = new { materials = Array.Empty<object>() },
            });
            return;
        }
        try
        {
            using var status = await _bridge.InvokeAsync(
                "project.analysis_status",
                new
                {
                    project_id = _currentProjectId,
                    enable_transcription = true,
                    enable_vision = false,
                });
            using var transcripts = await _bridge.InvokeAsync(
                "project.transcripts",
                new { project_id = _currentProjectId });
            PostWebMessage(new
            {
                type = "material-workspace-loaded",
                status = JsonSerializer.Deserialize<object>(status.RootElement.GetRawText()),
                transcripts = JsonSerializer.Deserialize<object>(
                    transcripts.RootElement.GetRawText()),
            });
        }
        catch (Exception error)
        {
            PostWorkflowFailure(error.Message);
        }
    }

    /// <summary>
    /// 加载全部历史素材目录及文件可用状态并发送给Web界面。
    /// </summary>
    /// <returns>素材库加载成功或错误消息发送完成时结束的任务。</returns>
    private async Task LoadMaterialLibraryAsync()
    {
        if (_bridge is null)
        {
            return;
        }
        try
        {
            using var library = await _bridge.InvokeAsync("material_library.list", new { });
            PostWebMessage(new
            {
                type = "material-library-loaded",
                library = JsonSerializer.Deserialize<object>(library.RootElement.GetRawText()),
                activeProjectId = _currentProjectId,
            });
        }
        catch (Exception error)
        {
            PostWorkflowFailure($"素材库加载失败：{error.Message}");
        }
    }

    /// <summary>
    /// 激活素材库中的一个可用目录，供预览、分析和本次创作使用。
    /// </summary>
    /// <param name="message">包含历史项目ID的前端消息。</param>
    /// <returns>目录激活成功或失败消息发送完成时结束的任务。</returns>
    private async Task ActivateMaterialFolderAsync(JsonElement message)
    {
        if (_bridge is null || _workflowCancellation is not null)
        {
            return;
        }
        try
        {
            var projectId = GetRequiredString(message, "projectId", "缺少素材目录项目ID");
            using var activated = await _bridge.InvokeAsync(
                "material_library.activate",
                new { project_id = projectId });
            var project = activated.RootElement.GetProperty("project");
            _currentProjectId = project.GetProperty("id").GetString();
            _materialsPath = project.GetProperty("materials_dir").GetString();
            _currentEditId = null;
            _currentNarrativePlanId = null;
            _selectedMaterialIds = [];
            PostWebMessage(new
            {
                type = "material-folder-activated",
                projectId = _currentProjectId,
                path = _materialsPath,
                name = Path.GetFileName(_materialsPath),
            });
            await LoadMaterialWorkspaceAsync();
        }
        catch (Exception error)
        {
            PostWorkflowFailure($"素材目录不可用：{error.Message}");
        }
    }

    /// <summary>
    /// 让用户为丢失的历史素材目录选择新位置，并保留原项目分析记录。
    /// </summary>
    /// <param name="message">包含待重新定位项目ID的前端消息。</param>
    /// <returns>用户取消或重新绑定完成时结束的任务。</returns>
    private async Task RelinkMaterialFolderAsync(JsonElement message)
    {
        if (_bridge is null || _workflowCancellation is not null)
        {
            return;
        }
        var projectId = GetRequiredString(message, "projectId", "缺少待重新定位项目ID");
        var dialog = new OpenFolderDialog
        {
            Title = "重新定位视频素材文件夹",
            Multiselect = false,
        };
        if (dialog.ShowDialog(this) != true)
        {
            return;
        }
        try
        {
            using var relinked = await _bridge.InvokeAsync(
                "material_library.relink",
                new
                {
                    project_id = projectId,
                    materials_dir = dialog.FolderName,
                    output_dir = _mediaRoot,
                });
            _currentProjectId = relinked.RootElement.GetProperty("id").GetString();
            _materialsPath = relinked.RootElement.GetProperty("materials_dir").GetString();
            _selectedMaterialIds = [];
            PostWebMessage(new
            {
                type = "material-folder-activated",
                projectId = _currentProjectId,
                path = _materialsPath,
                name = Path.GetFileName(_materialsPath),
                message = "素材目录已重新定位",
            });
            await LoadMaterialWorkspaceAsync();
        }
        catch (Exception error)
        {
            PostWorkflowFailure($"重新定位失败：{error.Message}");
        }
    }

    /// <summary>
    /// 保存单句人工校正文案和选段偏好，并把最新句子返回前端。
    /// </summary>
    /// <param name="message">包含素材ID、句子索引、校正文案和选段偏好的前端消息。</param>
    /// <returns>保存成功或失败消息发送给前端时结束的任务。</returns>
    private async Task UpdateTranscriptSpanAsync(JsonElement message)
    {
        if (_bridge is null || _currentProjectId is null)
        {
            PostWorkflowFailure("当前项目尚未生成可靠素材分析");
            return;
        }
        try
        {
            var materialId = GetRequiredString(
                message,
                "materialId",
                "缺少待修改素材ID");
            if (!message.TryGetProperty("spanIndex", out var spanIndexElement)
                || spanIndexElement.ValueKind != JsonValueKind.Number
                || !spanIndexElement.TryGetInt32(out var spanIndex)
                || spanIndex < 0)
            {
                throw new InvalidOperationException("逐句转录索引不合法");
            }
            var correctedText = message.TryGetProperty("correctedText", out var textElement)
                && textElement.ValueKind != JsonValueKind.Null
                    ? textElement.GetString()
                    : null;
            var selectionPreference = GetOptionalString(
                message,
                "selectionPreference",
                "normal");
            using var updated = await _bridge.InvokeAsync(
                "project.update_transcript",
                new
                {
                    project_id = _currentProjectId,
                    material_id = materialId,
                    span_index = spanIndex,
                    corrected_text = correctedText,
                    selection_preference = selectionPreference,
                });
            PostWebMessage(new
            {
                type = "transcript-span-updated",
                span = JsonSerializer.Deserialize<object>(updated.RootElement.GetRawText()),
                message = "人工转录校正已保存",
            });
        }
        catch (Exception error)
        {
            PostWebMessage(new
            {
                type = "transcript-span-update-failed",
                message = error.Message,
            });
        }
    }

    /// <summary>
    /// 为当前已授权素材目录创建或复用项目，并执行独立素材扫描。
    /// </summary>
    /// <returns>扫描完成、取消或失败消息发送完毕时结束的任务。</returns>
    private async Task ScanSelectedMaterialsAsync()
    {
        if (_bridge is null || _materialsPath is null || _workflowCancellation is not null)
        {
            return;
        }
        _workflowCancellation = new CancellationTokenSource();
        var cancellationToken = _workflowCancellation.Token;
        try
        {
            var projectId = await EnsureCurrentProjectAsync(cancellationToken);
            using var scan = await _bridge.InvokeAsync(
                "project.scan",
                new { project_id = projectId },
                cancellationToken);
            await WaitForTaskAsync(
                scan.RootElement.GetProperty("id").GetString()!,
                0,
                cancellationToken);
            using var status = await _bridge.InvokeAsync(
                "project.analysis_status",
                new
                {
                    project_id = projectId,
                    enable_transcription = true,
                    enable_vision = false,
                },
                cancellationToken);
            PostWebMessage(new
            {
                type = "materials-scanned",
                stage = 0,
                projectId,
                status = JsonSerializer.Deserialize<object>(status.RootElement.GetRawText()),
            });
        }
        catch (OperationCanceledException)
        {
            PostWebMessage(new { type = "workflow-cancelled", message = "已取消素材扫描" });
        }
        catch (Exception error)
        {
            PostWorkflowFailure(error.Message);
        }
        finally
        {
            _currentTaskId = null;
            _workflowCancellation.Dispose();
            _workflowCancellation = null;
        }
    }

    /// <summary>
    /// 对已扫描项目执行独立转录分析，并返回逐素材状态和分析报告。
    /// </summary>
    /// <returns>分析完成、取消或失败消息发送完毕时结束的任务。</returns>
    private async Task AnalyzeMaterialsAsync()
    {
        const string workflowContext = "material-workspace";
        if (_bridge is null || _materialsPath is null || _workflowCancellation is not null)
        {
            PostWorkflowFailure("请先选择素材目录");
            return;
        }
        _workflowCancellation = new CancellationTokenSource();
        var cancellationToken = _workflowCancellation.Token;
        try
        {
            var projectId = await EnsureCurrentProjectAsync(
                cancellationToken,
                workflowContext);
            PostWorkflowStatus(
                0,
                "running",
                "正在扫描素材目录并计算内容指纹",
                phase: "scan",
                context: workflowContext);
            using var scan = await _bridge.InvokeAsync(
                "project.scan",
                new { project_id = projectId },
                cancellationToken);
            await WaitForTaskAsync(
                scan.RootElement.GetProperty("id").GetString()!,
                0,
                cancellationToken,
                workflowContext);
            using var initialStatus = await _bridge.InvokeAsync(
                "project.analysis_status",
                new
                {
                    project_id = projectId,
                    enable_transcription = true,
                    enable_vision = false,
                },
                cancellationToken);
            var total = initialStatus.RootElement
                .GetProperty("summary")
                .GetProperty("total")
                .GetInt32();
            if (total == 0)
            {
                throw new InvalidOperationException("素材目录中没有可分析的视频文件");
            }

            PostWorkflowStatus(
                1,
                "running",
                "正在分析待处理素材并提取逐句文案",
                progress: 0,
                current: 0,
                total: total,
                phase: "analysis",
                context: workflowContext);
            using var analyze = await _bridge.InvokeAsync(
                "project.analyze",
                new
                {
                    project_id = projectId,
                    force = false,
                    enable_transcription = true,
                    enable_vision = false,
                },
                cancellationToken);
            await WaitForTaskAsync(
                analyze.RootElement.GetProperty("id").GetString()!,
                1,
                cancellationToken,
                workflowContext);
            using var report = await _bridge.InvokeAsync(
                "project.analysis_report",
                new { project_id = projectId },
                cancellationToken);
            using var status = await _bridge.InvokeAsync(
                "project.analysis_status",
                new
                {
                    project_id = projectId,
                    enable_transcription = true,
                    enable_vision = false,
                },
                cancellationToken);
            PostWebMessage(new
            {
                type = "material-analysis-ready",
                stage = 1,
                context = workflowContext,
                projectId,
                report = JsonSerializer.Deserialize<object>(report.RootElement.GetRawText()),
                status = JsonSerializer.Deserialize<object>(status.RootElement.GetRawText()),
            });
            await LoadMaterialWorkspaceAsync();
        }
        catch (OperationCanceledException)
        {
            PostWebMessage(new { type = "workflow-cancelled", message = "已取消素材分析" });
        }
        catch (Exception error)
        {
            PostWorkflowFailure(error.Message);
        }
        finally
        {
            _currentTaskId = null;
            _workflowCancellation.Dispose();
            _workflowCancellation = null;
        }
    }

    /// <summary>
    /// 查找当前素材目录已有项目，若不存在则创建新的授权项目。
    /// </summary>
    /// <param name="cancellationToken">取消项目查询或创建的令牌。</param>
    /// <param name="workflowContext">可选的前端工作流上下文，用于区分独立素材分析与视频生成。</param>
    /// <returns>可用于后续扫描和分析的项目 ID。</returns>
    /// <exception cref="InvalidOperationException">桥接服务、素材目录或项目 ID 不可用时抛出。</exception>
    private async Task<string> EnsureCurrentProjectAsync(
        CancellationToken cancellationToken,
        string? workflowContext = null)
    {
        if (_bridge is null || _materialsPath is null)
        {
            throw new InvalidOperationException("视频处理服务或素材目录尚未就绪");
        }
        if (!string.Equals(
            workflowContext,
            "library-registration",
            StringComparison.Ordinal))
        {
            PostWorkflowStatus(
                0,
                "running",
                "正在创建项目并校验素材目录",
                context: workflowContext);
        }
        using var existing = await _bridge.InvokeAsync(
            "project.find_by_materials",
            new { materials_dir = _materialsPath },
            cancellationToken);
        var existingProject = existing.RootElement.GetProperty("project");
        if (existingProject.ValueKind != JsonValueKind.Null)
        {
            _currentProjectId = existingProject.GetProperty("id").GetString();
        }
        else
        {
            var outputDirectory = Path.Combine(
                _mediaRoot,
                DateTime.Now.ToString("yyyyMMdd-HHmmss"));
            Directory.CreateDirectory(outputDirectory);
            using var created = await _bridge.InvokeAsync(
                "project.create",
                new
                {
                    name = $"桌面创作 {DateTime.Now:yyyy-MM-dd HH:mm}",
                    materials_dir = _materialsPath,
                    output_dir = outputDirectory,
                    allow_remote_visual_analysis = false,
                },
                cancellationToken);
            _currentProjectId = created.RootElement.GetProperty("id").GetString();
        }
        return _currentProjectId
            ?? throw new InvalidOperationException("后端未返回项目ID");
    }

    /// <summary>
    /// 从素材扫描开始连续执行自动分析、叙事规划、剪辑创建和预览生成。
    /// </summary>
    /// <param name="message">包含自然语言需求、时长、主题和叙事方式的前端消息。</param>
    /// <returns>工作流完成或失败时结束的任务。</returns>
    private async Task StartGenerationAsync(JsonElement message)
    {
        if (_workflowCancellation is not null)
        {
            return;
        }

        string requirement;
        int targetDurationMs;
        try
        {
            requirement = GetRequiredString(message, "requirement", "请先描述视频创作需求");
            targetDurationMs = message.TryGetProperty("targetDurationMs", out var duration)
                ? duration.GetInt32()
                : 20000;
            if (targetDurationMs <= 0)
            {
                throw new InvalidOperationException("目标时长必须大于零");
            }
        }
        catch (Exception error)
        {
            PostWorkflowFailure(error.Message);
            return;
        }
        if (_materialsPath is null)
        {
            PostWorkflowFailure("请先选择包含视频素材的文件夹");
            return;
        }
        if (_bridge is null)
        {
            PostWorkflowFailure("视频处理服务尚未就绪，请重新启动应用");
            return;
        }

        string theme;
        string narrative;
        IReadOnlyList<string> constraints;
        IReadOnlyList<string> selectedMaterialIds;
        try
        {
            theme = GetOptionalString(message, "theme", "未指定");
            narrative = GetOptionalString(message, "narrative", "故事叙述");
            constraints = GetOptionalStringArray(message, "constraints");
            selectedMaterialIds = GetOptionalMaterialIdArray(message, "selectedMaterialIds");
            _selectedMaterialIds = selectedMaterialIds;
        }
        catch (Exception error)
        {
            PostWorkflowFailure(error.Message);
            return;
        }
        _workflowCancellation = new CancellationTokenSource();
        var cancellationToken = _workflowCancellation.Token;

        try
        {
            EnsureAgentRun();
            PostWorkflowStatus(0, "running", "正在理解创作需求", phase: "requirement");
            var (report, analysisStatus) = await PrepareMaterialsForGenerationAsync(
                cancellationToken);
            var projectId = _currentProjectId
                ?? throw new InvalidOperationException("后端未返回项目ID");
            try
            {
                PostWorkflowStatus(
                    2,
                    "running",
                    "正在根据真实素材文案生成创作建议",
                    phase: "narrative");
                using var suggestion = await _bridge.InvokeAsync(
                    "project.suggest_creation",
                    new
                    {
                        project_id = projectId,
                        requirement,
                        theme,
                        target_duration_ms = targetDurationMs,
                        narrative,
                        selected_material_ids = selectedMaterialIds.Count > 0
                            ? selectedMaterialIds
                            : null,
                    },
                    cancellationToken);
                var suggestionRoot = suggestion.RootElement;
                theme = suggestionRoot.GetProperty("themes")[0].GetString() ?? theme;
                narrative = suggestionRoot.GetProperty("narratives")[0].GetString()
                    ?? narrative;
                targetDurationMs = suggestionRoot.GetProperty("target_duration_ms").GetInt32();
            }
            catch (InvalidOperationException error)
            {
                PostWebMessage(new
                {
                    type = "creation-suggestions-unavailable",
                    message = $"素材创作建议暂不可用，将沿用当前设置：{error.Message}",
                    report = JsonSerializer.Deserialize<object>(report.GetRawText()),
                });
            }
            var enrichedRequirement = BuildEnrichedRequirement(
                requirement,
                theme,
                narrative,
                constraints);
            PostWorkflowStatus(
                2,
                "running",
                "正在生成叙事方案",
                phase: "narrative");
            using var plan = await _bridge.InvokeAsync(
                "edit.plan_logical",
                new
                {
                    project_id = projectId,
                    requirement = enrichedRequirement,
                    target_duration_ms = targetDurationMs,
                    max_passage_duration_ms = 15000,
                    selected_material_ids = selectedMaterialIds.Count > 0
                        ? selectedMaterialIds
                        : null,
                },
                cancellationToken,
                HandleBridgeAgentProgress);
            _currentNarrativePlanId = plan.RootElement.GetProperty("id").GetString();
            PostWorkflowStatus(
                2,
                "running",
                "正在选择完整句并去重",
                phase: "selection");
            using var edit = await _bridge.InvokeAsync(
                "edit.create_from_plan",
                new { plan_id = _currentNarrativePlanId },
                cancellationToken);
            _currentEditId = edit.RootElement.GetProperty("id").GetString()
                ?? throw new InvalidOperationException("剪辑创建未返回ID");
            _preparedJianyingEditId = null;
            _preparedJianyingPackage = null;
            _preparedJianyingProjectName = null;

            PostWorkflowStatus(
                3,
                "running",
                "正在生成视频预览",
                phase: "render");
            using var render = await _bridge.InvokeAsync(
                "edit.render_preview",
                new { edit_id = _currentEditId },
                cancellationToken);
            var renderStatus = await WaitForTaskAsync(
                render.RootElement.GetProperty("id").GetString()!,
                3,
                cancellationToken);
            var previewPath = renderStatus.GetProperty("result").GetProperty("output").GetString()
                ?? throw new InvalidOperationException("预览任务未返回输出文件");
            var previewUrl = PrepareMediaUrl(previewPath, _currentEditId);
            PostAgentEvent(
                "render",
                "completed",
                "视频预览已生成",
                "完整句片段、原声和同步字幕已经写入可编辑时间线");
            PostWebMessage(new
            {
                type = "generation-completed",
                stage = 3,
                projectId,
                planId = _currentNarrativePlanId,
                editId = _currentEditId,
                previewUrl,
                report = JsonSerializer.Deserialize<object>(report.GetRawText()),
                status = JsonSerializer.Deserialize<object>(analysisStatus.GetRawText()),
                plan = JsonSerializer.Deserialize<object>(plan.RootElement.GetRawText()),
                edit = JsonSerializer.Deserialize<object>(edit.RootElement.GetRawText()),
            });
        }
        catch (OperationCanceledException)
        {
            PostAgentEvent("workflow", "cancelled", "创作任务已停止", "用户取消了当前任务");
            PostWebMessage(new { type = "workflow-cancelled", message = "已取消当前创作任务" });
        }
        catch (Exception error)
        {
            PostWorkflowFailure(error.Message);
        }
        finally
        {
            _currentTaskId = null;
            _workflowCancellation.Dispose();
            _workflowCancellation = null;
        }
    }

    /// <summary>
    /// 为统一生成流程扫描素材、复用内容缓存并自动分析所有未完成素材。
    /// </summary>
    /// <param name="cancellationToken">取消扫描、分析或状态查询的令牌。</param>
    /// <returns>最新分析报告和逐素材状态的独立JSON元素。</returns>
    /// <exception cref="InvalidOperationException">素材为空或分析未全部可靠完成时抛出。</exception>
    private async Task<(JsonElement Report, JsonElement Status)>
        PrepareMaterialsForGenerationAsync(CancellationToken cancellationToken)
    {
        if (_bridge is null)
        {
            throw new InvalidOperationException("视频处理服务尚未就绪");
        }
        var projectId = await EnsureCurrentProjectAsync(cancellationToken);
        PostWorkflowStatus(0, "running", "正在扫描素材", phase: "scan");
        using var scan = await _bridge.InvokeAsync(
            "project.scan",
            new { project_id = projectId },
            cancellationToken);
        await WaitForTaskAsync(
            scan.RootElement.GetProperty("id").GetString()!,
            0,
            cancellationToken);
        using var initialStatus = await _bridge.InvokeAsync(
            "project.analysis_status",
            new
            {
                project_id = projectId,
                enable_transcription = true,
                enable_vision = false,
            },
            cancellationToken);
        var initialSummary = initialStatus.RootElement.GetProperty("summary");
        var total = initialSummary.GetProperty("total").GetInt32();
        if (total == 0)
        {
            throw new InvalidOperationException("素材目录中没有可用视频");
        }
        if (initialSummary.GetProperty("completed").GetInt32() != total)
        {
            PostWorkflowStatus(
                1,
                "running",
                "正在自动分析新增素材，首次分析可能较慢",
                phase: "analysis");
            using var analyze = await _bridge.InvokeAsync(
                "project.analyze",
                new
                {
                    project_id = projectId,
                    force = false,
                    enable_transcription = true,
                    enable_vision = false,
                },
                cancellationToken);
            await WaitForTaskAsync(
                analyze.RootElement.GetProperty("id").GetString()!,
                1,
                cancellationToken);
        }
        PostWorkflowStatus(
            1,
            "running",
            "正在提取逐句文案与字幕",
            phase: "transcript");
        using var finalStatus = await _bridge.InvokeAsync(
            "project.analysis_status",
            new
            {
                project_id = projectId,
                enable_transcription = true,
                enable_vision = false,
            },
            cancellationToken);
        var finalSummary = finalStatus.RootElement.GetProperty("summary");
        if (finalSummary.GetProperty("completed").GetInt32() != total)
        {
            var failed = finalSummary.GetProperty("failed").GetInt32();
            var partial = finalSummary.GetProperty("partial").GetInt32();
            throw new InvalidOperationException(
                $"仍有素材未可靠完成分析：失败 {failed} 个，部分完成 {partial} 个");
        }
        using var report = await _bridge.InvokeAsync(
            "project.analysis_report",
            new { project_id = projectId },
            cancellationToken);
        return (report.RootElement.Clone(), finalStatus.RootElement.Clone());
    }

    /// <summary>
    /// 先基于真实字幕生成素材建议，再调用文本模型补全创作约束供用户确认。
    /// </summary>
    /// <param name="message">包含需求、主题、目标时长和叙事方式的前端消息。</param>
    /// <returns>模型补全成功或失败消息发送完成时结束的任务。</returns>
    private async Task CompleteRequirementsAsync(JsonElement message)
    {
        if (_bridge is null)
        {
            PostWebMessage(new
            {
                type = "requirements-completion-failed",
                message = "视频处理服务尚未就绪，请重新启动应用",
            });
            return;
        }
        if (_currentProjectId is null)
        {
            PostWebMessage(new
            {
                type = "requirements-completion-failed",
                message = "请先完成素材分析，AI才能依据真实字幕补全需求",
            });
            return;
        }
        try
        {
            var requirement = GetRequiredString(message, "requirement", "请先输入创作需求");
            var theme = GetRequiredString(message, "theme", "请先设置主题");
            var narrative = GetRequiredString(message, "narrative", "请先设置叙事方式");
            var targetDurationMs = message.GetProperty("targetDurationMs").GetInt32();
            if (targetDurationMs <= 0)
            {
                throw new InvalidOperationException("目标时长必须大于零");
            }
            using var materialSuggestion = await _bridge.InvokeAsync(
                "project.suggest_creation",
                new
                {
                    project_id = _currentProjectId,
                    requirement,
                    theme,
                    target_duration_ms = targetDurationMs,
                    narrative,
                    selected_material_ids = _selectedMaterialIds.Count > 0
                        ? _selectedMaterialIds
                        : null,
                });
            var suggestion = materialSuggestion.RootElement;
            var suggestedTheme = suggestion.GetProperty("themes")[0].GetString() ?? theme;
            var suggestedNarrative = suggestion.GetProperty("narratives")[0].GetString()
                ?? narrative;
            var suggestedDuration = suggestion.GetProperty("target_duration_ms").GetInt32();
            var reason = suggestion.GetProperty("reason").GetString() ?? "";
            using var completed = await _bridge.InvokeAsync(
                "ai.complete_requirements",
                new
                {
                    requirement = $"{requirement}\n素材文案分析依据：{reason}",
                    theme = suggestedTheme,
                    target_duration_ms = suggestedDuration,
                    narrative = suggestedNarrative,
                });
            PostWebMessage(new
            {
                type = "requirements-completed",
                original = new { requirement, theme, targetDurationMs, narrative },
                proposed = JsonSerializer.Deserialize<object>(completed.RootElement.GetRawText()),
                materialBasis = new
                {
                    reason,
                    sourceCandidateCount = suggestion.GetProperty("source_candidate_count").GetInt32(),
                },
            });
        }
        catch (Exception error)
        {
            PostWebMessage(new { type = "requirements-completion-failed", message = error.Message });
        }
    }

    /// <summary>
    /// 调用已配置文本模型，把用户原始生成描述解析为待确认的结构化需求。
    /// </summary>
    /// <param name="message">包含原始需求和界面快捷设置默认值的前端消息。</param>
    /// <returns>解析成功或失败消息发送完成时结束的任务。</returns>
    private async Task ParseGenerationRequirementAsync(JsonElement message)
    {
        if (_bridge is null)
        {
            PostWebMessage(new
            {
                type = "generation-requirement-parse-failed",
                message = "视频处理服务尚未就绪，请重新启动应用",
            });
            return;
        }
        try
        {
            var requirement = GetRequiredString(message, "requirement", "请先输入创作需求");
            var theme = GetOptionalString(message, "theme", "未指定");
            var narrative = GetOptionalString(message, "narrative", "故事叙述");
            var targetDurationMs = message.GetProperty("targetDurationMs").GetInt32();
            if (targetDurationMs <= 0)
            {
                throw new InvalidOperationException("目标时长必须大于零");
            }
            StartAgentRun();
            PostWorkflowStatus(
                0,
                "running",
                "正在用AI理解你的创作需求",
                phase: "requirement");
            using var parsed = await _bridge.InvokeAsync(
                "ai.parse_generation_requirement",
                new
                {
                    requirement,
                    theme,
                    target_duration_ms = targetDurationMs,
                    narrative,
                },
                CancellationToken.None,
                HandleBridgeAgentProgress);
            PostAgentEvent(
                "requirement",
                "completed",
                "创作需求已解析",
                "已整理主题、时长、叙事、受众、重点和限制，等待用户确认");
            PostWebMessage(new
            {
                type = "generation-requirement-parsed",
                original = new { requirement, theme, targetDurationMs, narrative },
                parsed = JsonSerializer.Deserialize<object>(parsed.RootElement.GetRawText()),
            });
        }
        catch (Exception error)
        {
            PostWebMessage(new
            {
                type = "generation-requirement-parse-failed",
                message = error.Message,
            });
        }
    }

    /// <summary>
    /// 使用已有转录重新生成叙事方案，不重复扫描或分析素材。
    /// </summary>
    /// <param name="message">包含自然语言需求、主题、叙事方式和目标时长的前端消息。</param>
    /// <returns>新叙事方案生成、取消或失败时结束的任务。</returns>
    private async Task RegenerateNarrativeAsync(JsonElement message)
    {
        if (_workflowCancellation is not null)
        {
            return;
        }
        if (_bridge is null || _currentProjectId is null)
        {
            PostWorkflowFailure("当前项目尚未完成素材分析，请重新开始生成");
            return;
        }
        try
        {
            var requirement = GetRequiredString(message, "requirement", "请先描述视频创作需求");
            var targetDurationMs = message.GetProperty("targetDurationMs").GetInt32();
            if (targetDurationMs <= 0)
            {
                throw new InvalidOperationException("目标时长必须大于零");
            }
            var theme = GetOptionalString(message, "theme", "未指定");
            var narrative = GetOptionalString(message, "narrative", "故事叙述");
            var constraints = GetOptionalStringArray(message, "constraints");
            var enrichedRequirement = BuildEnrichedRequirement(
                requirement,
                theme,
                narrative,
                constraints);
            var requestAlternative = string.Equals(
                GetOptionalString(message, "type", string.Empty),
                "regenerate-narrative",
                StringComparison.Ordinal);
            var previousPlanId = requestAlternative ? _currentNarrativePlanId : null;
            _workflowCancellation = new CancellationTokenSource();
            var cancellationToken = _workflowCancellation.Token;
            PostWorkflowStatus(
                2,
                "running",
                requestAlternative
                    ? "正在请求AI生成不同于上一版的备选叙事"
                    : "正在调用AI生成叙事方案");
            using var plan = await _bridge.InvokeAsync(
                "edit.plan_logical",
                new
                {
                    project_id = _currentProjectId,
                    requirement = enrichedRequirement,
                    target_duration_ms = targetDurationMs,
                    max_passage_duration_ms = 15000,
                    previous_plan_id = previousPlanId,
                    selected_material_ids = _selectedMaterialIds.Count > 0
                        ? _selectedMaterialIds
                        : null,
                },
                cancellationToken,
                HandleBridgeAgentProgress);
            _currentNarrativePlanId = plan.RootElement.GetProperty("id").GetString();
            PostWebMessage(new
            {
                type = "narrative-plan-ready",
                stage = 2,
                projectId = _currentProjectId,
                planId = _currentNarrativePlanId,
                plan = JsonSerializer.Deserialize<object>(plan.RootElement.GetRawText()),
            });
        }
        catch (OperationCanceledException)
        {
            PostWebMessage(new { type = "workflow-cancelled", message = "已取消叙事方案生成" });
        }
        catch (Exception error)
        {
            PostWorkflowFailure(error.Message);
        }
        finally
        {
            _workflowCancellation?.Dispose();
            _workflowCancellation = null;
        }
    }

    /// <summary>
    /// 确认当前叙事方案，创建同步时间线并渲染真实预览。
    /// </summary>
    /// <param name="message">包含用户确认叙事方案ID的前端消息。</param>
    /// <returns>剪辑与预览完成、取消或失败时结束的任务。</returns>
    private async Task ConfirmNarrativePlanAsync(JsonElement message)
    {
        if (_workflowCancellation is not null)
        {
            return;
        }
        if (_bridge is null)
        {
            PostWorkflowFailure("视频处理服务尚未就绪，请重新启动应用");
            return;
        }
        try
        {
            var planId = GetRequiredString(message, "planId", "缺少待确认的叙事方案ID");
            if (_currentNarrativePlanId is not null && planId != _currentNarrativePlanId)
            {
                throw new InvalidOperationException("叙事方案已更新，请确认最新方案");
            }
            _workflowCancellation = new CancellationTokenSource();
            var cancellationToken = _workflowCancellation.Token;
            PostWorkflowStatus(3, "running", "正在按确认的叙事方案创建时间线");
            using var edit = await _bridge.InvokeAsync(
                "edit.create_from_plan",
                new { plan_id = planId },
                cancellationToken);
            _currentEditId = edit.RootElement.GetProperty("id").GetString()
                ?? throw new InvalidOperationException("剪辑创建未返回ID");
            _preparedJianyingEditId = null;
            _preparedJianyingPackage = null;
            _preparedJianyingProjectName = null;

            PostWorkflowStatus(3, "running", "正在用FFmpeg渲染真实预览");
            using var render = await _bridge.InvokeAsync(
                "edit.render_preview",
                new { edit_id = _currentEditId },
                cancellationToken);
            var renderStatus = await WaitForTaskAsync(
                render.RootElement.GetProperty("id").GetString()!,
                2,
                cancellationToken);
            var previewPath = renderStatus.GetProperty("result").GetProperty("output").GetString()
                ?? throw new InvalidOperationException("预览任务未返回输出文件");
            var previewUrl = PrepareMediaUrl(previewPath, _currentEditId);
            PostWebMessage(new
            {
                type = "generation-completed",
                stage = 3,
                projectId = _currentProjectId,
                editId = _currentEditId,
                previewUrl,
                edit = JsonSerializer.Deserialize<object>(edit.RootElement.GetRawText()),
            });
        }
        catch (OperationCanceledException)
        {
            PostWebMessage(new { type = "workflow-cancelled", message = "已取消剪辑创建" });
        }
        catch (Exception error)
        {
            PostWorkflowFailure(error.Message);
        }
        finally
        {
            _currentTaskId = null;
            _workflowCancellation?.Dispose();
            _workflowCancellation = null;
        }
    }

    /// <summary>
    /// 读取脱敏桌面模型设置并发送到Web界面。
    /// </summary>
    /// <returns>设置读取和消息发送完成时结束的任务。</returns>
    private async Task LoadModelSettingsAsync()
    {
        if (_bridge is null)
        {
            return;
        }
        try
        {
            using var settings = await _bridge.InvokeAsync("config.get", new { });
            PostWebMessage(new
            {
                type = "model-settings-loaded",
                settings = JsonSerializer.Deserialize<object>(settings.RootElement.GetRawText()),
            });
        }
        catch (Exception error)
        {
            PostWebMessage(new { type = "model-settings-failed", message = error.Message });
        }
    }

    /// <summary>
    /// 保存前端模型设置并把脱敏后的最新状态返回界面。
    /// </summary>
    /// <param name="message">包含模型设置对象的前端消息。</param>
    /// <returns>配置保存和消息发送完成时结束的任务。</returns>
    private async Task SaveModelSettingsAsync(JsonElement message)
    {
        if (_bridge is null)
        {
            PostWebMessage(new { type = "model-settings-failed", message = "视频处理服务尚未就绪" });
            return;
        }
        try
        {
            var settingsPayload = GetSettingsPayload(message);
            using var settings = await _bridge.InvokeAsync(
                "config.update",
                new { settings = settingsPayload });
            PostWebMessage(new
            {
                type = "model-settings-saved",
                message = "模型设置已保存并立即生效",
                settings = JsonSerializer.Deserialize<object>(settings.RootElement.GetRawText()),
            });
        }
        catch (Exception error)
        {
            PostWebMessage(new { type = "model-settings-failed", message = error.Message });
        }
    }

    /// <summary>
    /// 使用前端尚未保存的参数执行文本模型连接测试。
    /// </summary>
    /// <param name="message">包含模型设置草稿的前端消息。</param>
    /// <returns>连接测试和消息发送完成时结束的任务。</returns>
    private async Task TestModelSettingsAsync(JsonElement message)
    {
        if (_bridge is null)
        {
            PostWebMessage(new { type = "model-settings-failed", message = "视频处理服务尚未就绪" });
            return;
        }
        try
        {
            var settingsPayload = GetSettingsPayload(message);
            using var result = await _bridge.InvokeAsync(
                "config.test_model",
                new { settings = settingsPayload });
            PostWebMessage(new
            {
                type = "model-settings-tested",
                result = JsonSerializer.Deserialize<object>(result.RootElement.GetRawText()),
            });
        }
        catch (Exception error)
        {
            PostWebMessage(new { type = "model-settings-failed", message = error.Message });
        }
    }

    /// <summary>
    /// 从前端消息提取独立可序列化的模型设置对象。
    /// </summary>
    /// <param name="message">包含settings属性的前端JSON消息。</param>
    /// <returns>可安全传给Python桥接的设置对象。</returns>
    /// <exception cref="InvalidOperationException">settings缺失或不是对象时抛出。</exception>
    private static object GetSettingsPayload(JsonElement message)
    {
        if (!message.TryGetProperty("settings", out var settings)
            || settings.ValueKind != JsonValueKind.Object)
        {
            throw new InvalidOperationException("模型设置必须是JSON对象");
        }
        return JsonSerializer.Deserialize<object>(settings.GetRawText())
            ?? throw new InvalidOperationException("模型设置不能为空");
    }

    /// <summary>
    /// 轮询后端异步任务直到完成，并把真实状态同步给Web界面。
    /// </summary>
    /// <param name="taskId">后端异步任务ID。</param>
    /// <param name="stage">当前界面步骤的零基索引。</param>
    /// <param name="cancellationToken">取消轮询的令牌。</param>
    /// <param name="workflowContext">可选的前端工作流上下文。</param>
    /// <returns>最终任务记录的独立JSON元素。</returns>
    /// <exception cref="InvalidOperationException">任务失败、被取消或状态异常时抛出。</exception>
    private async Task<JsonElement> WaitForTaskAsync(
        string taskId,
        int stage,
        CancellationToken cancellationToken,
        string? workflowContext = null)
    {
        if (_bridge is null)
        {
            throw new InvalidOperationException("视频处理服务尚未就绪");
        }

        _currentTaskId = taskId;
        while (true)
        {
            using var task = await _bridge.InvokeAsync(
                "task.status",
                new { task_id = taskId },
                cancellationToken);
            var root = task.RootElement;
            var status = root.GetProperty("status").GetString() ?? "unknown";
            var message = root.TryGetProperty("message", out var messageElement)
                ? messageElement.GetString() ?? "任务处理中"
                : "任务处理中";
            var progress = root.TryGetProperty("progress", out var progressElement)
                ? progressElement.GetInt32()
                : (int?)null;
            var current = root.TryGetProperty("current", out var currentElement)
                ? currentElement.GetInt32()
                : (int?)null;
            var total = root.TryGetProperty("total", out var totalElement)
                ? totalElement.GetInt32()
                : (int?)null;
            var phase = root.TryGetProperty("phase", out var phaseElement)
                ? phaseElement.GetString()
                : null;
            PostWorkflowStatus(
                stage,
                status,
                message,
                taskId,
                progress,
                current,
                total,
                phase,
                workflowContext);
            if (status == "completed")
            {
                return root.Clone();
            }
            if (status is "failed" or "cancelled" or "interrupted")
            {
                throw new InvalidOperationException(message);
            }
            await Task.Delay(500, cancellationToken);
        }
    }

    /// <summary>
    /// 请求取消当前桌面工作流和正在运行的后端任务。
    /// </summary>
    /// <returns>取消请求提交完成时结束的任务。</returns>
    private async Task CancelGenerationAsync()
    {
        _workflowCancellation?.Cancel();
        if (_bridge is not null && _currentTaskId is not null)
        {
            try
            {
                using var _ = await _bridge.InvokeAsync(
                    "task.cancel",
                    new { task_id = _currentTaskId });
            }
            catch (InvalidOperationException)
            {
                // 本地取消已经生效，后端任务可能恰好完成，无需覆盖原始结果。
            }
        }
    }

    /// <summary>
    /// 生成或复用剪映导入包，经用户明确确认后执行UI自动化并回传结果。
    /// </summary>
    /// <param name="message">包含项目名称等导入上下文的前端消息。</param>
    /// <returns>用户取消或导入任务完成、失败时结束的任务。</returns>
    private async Task RunJianyingImportAsync(JsonElement message)
    {
        if (_workflowCancellation is not null)
        {
            return;
        }
        if (_bridge is null)
        {
            PostWorkflowFailure("视频处理服务尚未就绪，请重新启动应用");
            return;
        }

        try
        {
            var editId = GetRequiredString(message, "editId", "缺少待导入的剪辑ID");
            var projectName = GetRequiredString(message, "projectName", "请输入目标剪映草稿名称");
            _workflowCancellation = new CancellationTokenSource();
            var cancellationToken = _workflowCancellation.Token;
            string packagePath;

            if (_preparedJianyingEditId == editId
                && _preparedJianyingProjectName == projectName
                && !string.IsNullOrWhiteSpace(_preparedJianyingPackage))
            {
                packagePath = _preparedJianyingPackage;
                PostWorkflowStatus(4, "running", "正在复用已生成的剪映导入包");
            }
            else
            {
                PostWorkflowStatus(4, "running", "正在生成剪映10.7 UI自动化导入包");
                using var export = await _bridge.InvokeAsync(
                    "edit.export_jianying",
                    new
                    {
                        edit_id = editId,
                        project_name = projectName,
                        force_ui_automation = true,
                    },
                    cancellationToken);
                var exportStatus = export.RootElement.GetProperty("status").GetString();
                if (exportStatus != "completed")
                {
                    throw new InvalidOperationException(
                        export.RootElement.GetProperty("message").GetString()
                        ?? "剪映导入包生成失败");
                }
                var exportResult = export.RootElement.GetProperty("result");
                packagePath = exportResult.GetProperty("package").GetString()
                    ?? throw new InvalidOperationException("剪映导出未返回导入包路径");
                _preparedJianyingEditId = editId;
                _preparedJianyingProjectName = projectName;
                _preparedJianyingPackage = packagePath;
            }

            var confirmed = MessageBox.Show(
                $"即将通过剪映 10.7 UI 自动化导入到草稿“{projectName}”。\n\n"
                + "请确认：\n"
                + $"1. 剪映已打开并停留在草稿“{projectName}”的编辑界面；\n"
                + "2. 该草稿当前时间线允许被清空；\n"
                + "3. 重要内容已经备份。\n\n"
                + "开始后将自动导入视频、原声和字幕并重建时间线，执行中不应操作剪映。是否继续？",
                "确认清空目标草稿并导入",
                MessageBoxButton.YesNo,
                MessageBoxImage.Warning,
                MessageBoxResult.No);
            if (confirmed != MessageBoxResult.Yes)
            {
                PostWebMessage(new
                {
                    type = "jianying-import-cancelled",
                    message = "已取消剪映导入，生成的导入包已保留",
                });
                return;
            }

            PostWorkflowStatus(4, "running", "正在操作剪映，请勿切换窗口或修改时间线");
            using var started = await _bridge.InvokeAsync(
                "jianying.import.start",
                new { package_path = packagePath, project_name = projectName, reset = false },
                cancellationToken);
            var jobId = started.RootElement.GetProperty("id").GetString()
                ?? throw new InvalidOperationException("剪映导入任务未返回ID");
            var finalStatus = await WaitForJianyingImportAsync(jobId, cancellationToken);
            PostWebMessage(new
            {
                type = "jianying-import-completed",
                stage = 4,
                projectName,
                message = finalStatus.GetProperty("message").GetString() ?? "剪映导入完成",
            });
        }
        catch (OperationCanceledException)
        {
            PostWebMessage(new { type = "workflow-cancelled", message = "已停止等待剪映导入状态" });
        }
        catch (Exception error)
        {
            PostWebMessage(new { type = "jianying-import-failed", message = error.Message });
        }
        finally
        {
            _workflowCancellation?.Dispose();
            _workflowCancellation = null;
        }
    }

    /// <summary>
    /// 轮询桌面桥接中的剪映UI自动化后台任务直到结束。
    /// </summary>
    /// <param name="jobId">桌面剪映导入任务ID。</param>
    /// <param name="cancellationToken">窗口关闭时停止等待的令牌。</param>
    /// <returns>完成状态的独立JSON元素。</returns>
    /// <exception cref="InvalidOperationException">剪映导入失败或状态异常时抛出。</exception>
    private async Task<JsonElement> WaitForJianyingImportAsync(
        string jobId,
        CancellationToken cancellationToken)
    {
        if (_bridge is null)
        {
            throw new InvalidOperationException("视频处理服务尚未就绪");
        }
        while (true)
        {
            using var statusDocument = await _bridge.InvokeAsync(
                "jianying.import.status",
                new { job_id = jobId },
                cancellationToken);
            var status = statusDocument.RootElement.GetProperty("status").GetString();
            var message = statusDocument.RootElement.GetProperty("message").GetString()
                ?? "剪映导入处理中";
            PostWorkflowStatus(4, status ?? "unknown", message, jobId);
            if (status == "completed")
            {
                return statusDocument.RootElement.Clone();
            }
            if (status == "failed")
            {
                throw new InvalidOperationException(message);
            }
            await Task.Delay(500, cancellationToken);
        }
    }

    /// <summary>
    /// 将授权输出目录内的媒体文件转换为WebView2可读取的虚拟域名URL。
    /// </summary>
    /// <param name="path">后端返回的本地媒体绝对路径。</param>
    /// <returns>指向media.superagent.local的转义URL。</returns>
    /// <exception cref="InvalidOperationException">媒体文件不在桌面授权输出根目录时抛出。</exception>
    private string CreateMediaUrl(string path)
    {
        var relative = Path.GetRelativePath(_mediaRoot, Path.GetFullPath(path));
        if (relative.StartsWith("..", StringComparison.Ordinal))
        {
            throw new InvalidOperationException("预览文件超出桌面输出目录授权范围");
        }
        var segments = relative.Split(Path.DirectorySeparatorChar)
            .Select(Uri.EscapeDataString);
        return $"https://media.superagent.local/{string.Join('/', segments)}";
    }

    /// <summary>
    /// 将项目输出预览复制到WebView2授权媒体目录并生成播放URL。
    /// </summary>
    /// <param name="path">后端渲染的预览绝对路径。</param>
    /// <param name="editId">用于生成稳定预览文件名的剪辑ID。</param>
    /// <returns>WebView2可直接播放的虚拟域名URL。</returns>
    /// <exception cref="FileNotFoundException">后端预览文件不存在时抛出。</exception>
    private string PrepareMediaUrl(string path, string editId)
    {
        var source = Path.GetFullPath(path);
        if (!File.Exists(source))
        {
            throw new FileNotFoundException("后端没有生成预览文件", source);
        }
        var previewDirectory = Path.Combine(_mediaRoot, "previews");
        Directory.CreateDirectory(previewDirectory);
        var destination = Path.Combine(previewDirectory, $"{editId}.mp4");
        if (!string.Equals(source, destination, StringComparison.OrdinalIgnoreCase))
        {
            File.Copy(source, destination, overwrite: true);
        }
        return CreateMediaUrl(destination);
    }

    /// <summary>
    /// 从前端消息读取必填非空字符串。
    /// </summary>
    /// <param name="message">前端JSON消息。</param>
    /// <param name="property">待读取的属性名称。</param>
    /// <param name="errorMessage">属性缺失或为空时的错误信息。</param>
    /// <returns>去除首尾空白后的字符串。</returns>
    /// <exception cref="InvalidOperationException">属性缺失或为空时抛出。</exception>
    private static string GetRequiredString(
        JsonElement message,
        string property,
        string errorMessage)
    {
        var value = GetOptionalString(message, property, string.Empty).Trim();
        return value.Length > 0 ? value : throw new InvalidOperationException(errorMessage);
    }

    /// <summary>
    /// 从前端消息读取可选字符串。
    /// </summary>
    /// <param name="message">前端JSON消息。</param>
    /// <param name="property">待读取的属性名称。</param>
    /// <param name="fallback">属性缺失时使用的默认值。</param>
    /// <returns>消息中的字符串或默认值。</returns>
    private static string GetOptionalString(
        JsonElement message,
        string property,
        string fallback)
    {
        return message.TryGetProperty(property, out var element)
            ? element.GetString() ?? fallback
            : fallback;
    }

    /// <summary>
    /// 从前端消息读取经过长度与数量限制的可选创作约束数组。
    /// </summary>
    /// <param name="message">前端JSON消息。</param>
    /// <param name="property">待读取的数组属性名称。</param>
    /// <returns>最多12项、每项最多160字符的非空去重约束。</returns>
    /// <exception cref="InvalidOperationException">属性存在但不是字符串数组时抛出。</exception>
    private static IReadOnlyList<string> GetOptionalStringArray(
        JsonElement message,
        string property)
    {
        if (!message.TryGetProperty(property, out var element))
        {
            return [];
        }
        if (element.ValueKind != JsonValueKind.Array)
        {
            throw new InvalidOperationException($"{property}必须是字符串数组");
        }

        var values = new List<string>();
        foreach (var item in element.EnumerateArray())
        {
            if (item.ValueKind != JsonValueKind.String)
            {
                throw new InvalidOperationException($"{property}只能包含字符串");
            }
            var value = (item.GetString() ?? string.Empty).Trim();
            if (value.Length == 0 || values.Contains(value, StringComparer.Ordinal))
            {
                continue;
            }
            if (value.Length > 160)
            {
                throw new InvalidOperationException("单项创作约束不能超过160个字符");
            }
            values.Add(value);
            if (values.Count > 12)
            {
                throw new InvalidOperationException("创作约束不能超过12项");
            }
        }
        return values;
    }

    /// <summary>
    /// 从前端消息读取去重后的可选素材ID数组。
    /// </summary>
    /// <param name="message">前端JSON消息。</param>
    /// <param name="property">待读取的素材ID数组属性名称。</param>
    /// <returns>最多5000项的非空素材ID列表。</returns>
    /// <exception cref="InvalidOperationException">属性不是字符串数组、ID格式非法或数量超限时抛出。</exception>
    private static IReadOnlyList<string> GetOptionalMaterialIdArray(
        JsonElement message,
        string property)
    {
        if (!message.TryGetProperty(property, out var element))
        {
            return [];
        }
        if (element.ValueKind != JsonValueKind.Array)
        {
            throw new InvalidOperationException($"{property}必须是字符串数组");
        }
        var values = new List<string>();
        foreach (var item in element.EnumerateArray())
        {
            if (item.ValueKind != JsonValueKind.String)
            {
                throw new InvalidOperationException($"{property}只能包含字符串");
            }
            var value = (item.GetString() ?? string.Empty).Trim();
            if (!value.StartsWith("material_", StringComparison.Ordinal)
                || value.Length > 96)
            {
                throw new InvalidOperationException("素材ID格式不合法");
            }
            if (!values.Contains(value, StringComparer.Ordinal))
            {
                values.Add(value);
            }
            if (values.Count > 5000)
            {
                throw new InvalidOperationException("单次创作最多选择5000个素材");
            }
        }
        return values;
    }

    /// <summary>
    /// 把主题、叙事方式和用户确认约束合并为模型可理解的创作需求。
    /// </summary>
    /// <param name="requirement">用户输入的原始创作需求。</param>
    /// <param name="theme">用户确认的成片主题。</param>
    /// <param name="narrative">用户确认的叙事方式。</param>
    /// <param name="constraints">用户确认采用的补充创作约束。</param>
    /// <returns>供素材建议和叙事规划共同使用的完整需求文本。</returns>
    private static string BuildEnrichedRequirement(
        string requirement,
        string theme,
        string narrative,
        IReadOnlyList<string> constraints)
    {
        var constraintText = constraints.Count > 0
            ? $"；创作约束：{string.Join("、", constraints)}"
            : string.Empty;
        return $"主题：{theme}；叙事方式：{narrative}{constraintText}；用户需求：{requirement}";
    }

    /// <summary>
    /// 向WebView2前端发送可JSON序列化的业务消息。
    /// </summary>
    /// <param name="payload">待发送的消息对象。</param>
    private void PostWebMessage(object payload)
    {
        if (Browser.CoreWebView2 is not null)
        {
            Browser.CoreWebView2.PostWebMessageAsJson(JsonSerializer.Serialize(payload));
        }
    }

    /// <summary>
    /// 追加不含凭据和完整素材路径的桌面诊断事件，日志失败时不影响主流程。
    /// </summary>
    /// <param name="eventName">稳定的诊断事件名称。</param>
    /// <param name="message">不含敏感信息的简短事件说明。</param>
    private void WriteDesktopLog(string eventName, string message)
    {
        try
        {
            var line = $"{DateTimeOffset.Now:O}\t{eventName}\t{message}{Environment.NewLine}";
            lock (DesktopLogLock)
            {
                Directory.CreateDirectory(Path.GetDirectoryName(_desktopLogPath)!);
                File.AppendAllText(_desktopLogPath, line);
            }
        }
        catch (Exception)
        {
            // 诊断日志不可写时保持桌面主流程可用。
        }
    }

    /// <summary>
    /// 向前端发送真实工作流状态。
    /// </summary>
    /// <param name="stage">当前界面步骤的零基索引。</param>
    /// <param name="status">后端任务状态。</param>
    /// <param name="message">用户可读的状态说明。</param>
    /// <param name="taskId">可选的后端任务ID。</param>
    /// <param name="progress">可选的当前阶段百分比。</param>
    /// <param name="current">可选的当前素材序号。</param>
    /// <param name="total">可选的素材总数。</param>
    /// <param name="phase">可选的后端处理阶段。</param>
    /// <param name="context">可选的前端工作流上下文。</param>
    private void PostWorkflowStatus(
        int stage,
        string status,
        string message,
        string? taskId = null,
        int? progress = null,
        int? current = null,
        int? total = null,
        string? phase = null,
        string? context = null)
    {
        PostWebMessage(new
        {
            type = "workflow-status",
            stage,
            status,
            message,
            taskId,
            progress,
            current,
            total,
            phase,
            context,
        });
        if (!string.Equals(context, "material-workspace", StringComparison.Ordinal))
        {
            PostAgentEvent(
                phase ?? "workflow",
                status,
                message,
                message,
                progress,
                current,
                total);
        }
    }

    /// <summary>
    /// 创建新的对话执行批次并重置事件序号和耗时基准。
    /// </summary>
    private void StartAgentRun()
    {
        _agentRunId = $"run-{Guid.NewGuid():N}";
        _agentRunStartedAt = Environment.TickCount64;
        _agentEventSequence = 0;
    }

    /// <summary>
    /// 确保当前创作或修订流程存在可追加事件的执行批次。
    /// </summary>
    private void EnsureAgentRun()
    {
        if (_agentRunId is null)
        {
            StartAgentRun();
        }
    }

    /// <summary>
    /// 把Python模型网关返回的安全流式进度转发到对话事件流。
    /// </summary>
    /// <param name="progress">包含阶段、标题和安全说明的桥接增量事件。</param>
    private void HandleBridgeAgentProgress(JsonElement progress)
    {
        var phase = progress.TryGetProperty("phase", out var phaseElement)
            ? phaseElement.GetString() ?? "narrative"
            : "narrative";
        var title = progress.TryGetProperty("title", out var titleElement)
            ? titleElement.GetString() ?? "AI正在生成叙事方案"
            : "AI正在生成叙事方案";
        var detail = progress.TryGetProperty("detail", out var detailElement)
            ? detailElement.GetString() ?? title
            : title;
        var status = progress.TryGetProperty("status", out var statusElement)
            ? statusElement.GetString() ?? "running"
            : "running";
        var eventKey = progress.TryGetProperty("event_id", out var eventElement)
            ? eventElement.GetString()
            : null;
        PostAgentEvent(phase, status, title, detail, eventKey: eventKey);
    }

    /// <summary>
    /// 向WebView2追加一条可去重、可计时的Agent会话事件。
    /// </summary>
    /// <param name="phase">扫描、转录、叙事、选段或渲染阶段。</param>
    /// <param name="status">running、completed、failed或cancelled状态。</param>
    /// <param name="title">用户可快速浏览的事件标题。</param>
    /// <param name="detail">不包含模型私密推理的执行依据或结果摘要。</param>
    /// <param name="progress">可选的阶段百分比。</param>
    /// <param name="current">可选的当前素材序号。</param>
    /// <param name="total">可选的素材总数。</param>
    /// <param name="eventKey">可选的稳定事件键，用于把同一条流式回复更新到原位置。</param>
    private void PostAgentEvent(
        string phase,
        string status,
        string title,
        string detail,
        int? progress = null,
        int? current = null,
        int? total = null,
        string? eventKey = null)
    {
        EnsureAgentRun();
        var sequence = Interlocked.Increment(ref _agentEventSequence);
        PostWebMessage(new
        {
            type = "agent-event",
            runId = _agentRunId,
            eventId = string.IsNullOrWhiteSpace(eventKey)
                ? $"{_agentRunId}-{sequence}"
                : $"{_agentRunId}-{eventKey}",
            phase,
            status,
            title,
            detail,
            progress,
            current,
            total,
            elapsedMs = Math.Max(0, Environment.TickCount64 - _agentRunStartedAt),
            createdAt = DateTimeOffset.Now,
        });
    }

    /// <summary>
    /// 向前端发送工作流失败信息。
    /// </summary>
    /// <param name="message">已经安全处理的用户可读错误说明。</param>
    private void PostWorkflowFailure(string message)
    {
        PostAgentEvent("workflow", "failed", "任务未完成", message);
        PostWebMessage(new { type = "workflow-failed", message });
    }
}
