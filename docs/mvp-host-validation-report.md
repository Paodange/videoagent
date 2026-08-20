# MVP Cherry Studio 真实宿主验收报告

> 验收日期：2026-06-15  
> Cherry Studio 版本：1.9.11  
> 结果：完整粗剪闭环通过

## 验收范围

本次通过 Cherry Studio 本地 MCP 代理调用 `video-agent`，未直接调用 Python 业务函数。宿主成功加载 18 个 MCP 工具，并完成：

```text
创建项目
  -> 扫描真实 MP4/WAV 素材
  -> 分析视频素材
  -> 搜索素材片段
  -> 创建粗剪
  -> 修订粗剪
  -> 渲染修订预览
  -> 渲染原始预览验证旧版本仍可用
  -> 导出剪映导入包
```

实际清空并组装剪映草稿属于高风险操作，本次验收到生成导入包和待确认 CLI 参数为止。

## 验收结果

- Cherry Studio MCP 代理成功完成 `initialize`、`tools/list` 和 `tools/call`。
- 宿主加载工具数量：18。
- 素材扫描：索引 4 个媒体文件，失败 0 个。
- 视频分析：处理 3 个视频，失败 0 个。
- 原始粗剪 ID：`edit_3eff0c34e7a348679fd213e99f36d5a1`。
- 修订粗剪 ID：`edit_25e12513c5144e2e8ce8431750031e61`。
- 修订操作：将首个片段从 1500ms 裁剪为 800ms。
- 修订记录正确保存 `parent_edit_id`，原始粗剪仍可通过宿主成功渲染。
- 修订预览实际时长：3.8 秒。
- 剪映导入包基础视频实际时长：3.8 秒。
- 剪映导入包片段连续起点：0ms、800ms、2300ms。
- `edit_export_jianying` 返回 `import_package` 策略和高风险确认信息。

## 产物

- 修订预览：`output/mvp-host-acceptance/edit_25e12513c5144e2e8ce8431750031e61-preview.mp4`
- 原始预览：`output/mvp-host-acceptance/edit_3eff0c34e7a348679fd213e99f36d5a1-preview.mp4`
- 剪映导入包：`output/mvp-host-acceptance/edit_25e12513c5144e2e8ce8431750031e61-jianying`

## 明确限制

- 本次未启用视觉模型和语音转录。
- 当前环境未安装 PySceneDetect，因此镜头分析诚实回退为整视频片段。
- 未执行需要清空真实剪映草稿的 UI 自动化步骤。
