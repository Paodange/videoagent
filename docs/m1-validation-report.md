# M1 剪映兼容验证报告

> 验证日期：2026-06-10  
> 目标剪映版本：10.7.0.14095  
> 当前状态：M1 核心兼容验证通过；剪映 10.7 原生草稿可由 UI 自动化完成媒体、音频和字幕组装，并可正常保存和重新打开。

## 验证产物

- 统一时间线：`C:\Project\SuperAgent\output\m1-validation\timeline.json`
- FFmpeg 预览：`C:\Project\SuperAgent\output\m1-validation\preview.mp4`
- 剪映原生模板：`C:\Users\liudp\AppData\Local\JianyingPro\User Data\Projects\com.lveditor.draft\M1-Native-Template`
- 剪映验收草稿：`C:\Users\liudp\AppData\Local\JianyingPro\User Data\Projects\com.lveditor.draft\M1-Native-Clone`
- 最终重新打开截图：`C:\Project\SuperAgent\output\m1-final-reopen.png`
- 可恢复任务成功截图：`C:\Project\SuperAgent\output\m1-recoverable-task-success.png`
- 可恢复任务重新打开截图：`C:\Project\SuperAgent\output\m1-recoverable-task-reopen.png`
- 最终草稿写入后置条件截图：`C:\Project\SuperAgent\output\m1-postcondition-success.png`
- 最终关闭并重新打开可视截图：`C:\Project\SuperAgent\output\m1-postcondition-reopen-visible.png`

## 自动验证结果

- FFmpeg 预览时长：3000ms
- FFmpeg 预览画布：720 × 1280
- FFmpeg 预览包含视频流和音频流
- 剪映草稿结构检查：0 个错误，0 个警告
- 剪映草稿总时长：3000ms
- 剪映草稿包含 3 条轨道、5 个片段
- 视频轨包含 2 个连续片段
- 音频轨包含 1 个片段，音量为 0.35
- 文字轨包含 2 条中文字幕
- 第一段视频源裁剪起点：500ms
- 第二段视频源裁剪起点：750ms
- 音频源裁剪起点：250ms
- 视频和音频素材已复制到剪映草稿内部

## 已解决兼容问题

- 使用 Windows 扩展绝对路径 `//?/C:/...` 规避 `capcut-cli` 盘符识别问题。
- 强制使用 UTF-8 读取外部 CLI 输出，支持中文字幕。
- 在导出后执行草稿结构检查。

## 最终人工验收

已在剪映专业版 10.7.0.14095 中完成以下验证：

1. `M1-Native-Clone` 能正常打开，没有损坏或修复提示。
2. 时间线总时长约为 3 秒，前半段为红色视频，后半段为蓝色视频。
3. 独立视频轨和背景音频轨存在，可播放、编辑并保存。
4. 两条字幕“第一段：红色视频”和“第二段：蓝色视频”已自动加入独立字幕轨。
5. 关闭剪映并重新打开草稿后，视频、音频和两条字幕仍完整存在。
6. 剪映已正常重写加密草稿及备份文件。

## M1 完成条件

完成上述人工验收，并记录：

- 草稿是否正常打开
- 时间线内容是否正确
- 是否可以继续编辑
- 是否可以正常导出
- 剪映是否提示升级或修复草稿

## 真实打开结果

剪映专业版 10.7.0.14095 打开测试草稿时提示：

```text
草稿内容已损坏，请联系客服获取修复帮助
```

已确认测试草稿使用的基准模板标记为：

- JianYing 5.9.0
- macOS

而目标环境为：

- JianYing 10.7.0.14095
- Windows 11

结论：`capcut-cli lint` 只能检查其已知 Schema，无法证明草稿能被新版剪映接受。旧版 macOS 模板不适合作为 Windows 剪映 10.7 的生成基础。

下一步必须获取由当前 Windows 剪映 10.7 原生创建的基准草稿，并重新评估模板复制和草稿修改方案。

## Windows 剪映 10.7 原生草稿分析

已分析用户创建的 `M1-Native-Template`：

- 根目录 `draft_content.json` 已加密。
- 根目录 `draft_meta_info.json` 已加密。
- 具体时间线目录中的 `draft_content.json` 已加密。
- 明文 `Timelines/project.json` 仅保存时间线索引。
- 明文 `template.tmp` 是空时间线，不包含真实编辑内容。
- `capcut-cli` 无法读取或修改该原生草稿。

结论：基于草稿 JSON 直接写入的方案无法支持当前 Windows 剪映 10.7。后续需在以下方向中选择：

1. 使用剪映桌面 UI 自动化完成素材导入和时间线操作。
2. 要求使用仍支持明文草稿的旧版剪映。
3. 等待或开发可合法使用的新版草稿写入能力。

已创建原生草稿完整副本 `M1-Native-Clone`，用于验证原样复制是否可被剪映识别。

## UI 自动化验证结果

已在 `M1-Native-Clone` 上完成：

- 生成剪映导入包，包括预裁剪片段、独立底片、背景音频和 SRT。
- 通过标准文件框批量导入底片和背景音频。
- 导入本地 SRT 字幕到剪映字幕库。
- 自动清空原模板时间线。
- 通过素材卡片“添加到轨道”按钮加入底片和背景音频。
- 底片与音频均从 0 秒开始，约 3 秒，并保持独立可编辑。

已完成：

- 自动悬停本地字幕卡片并点击“添加到轨道”。
- 两条 SRT 字幕已按原始时间点加入独立字幕轨。
- 关闭并重新打开 `M1-Native-Clone` 后，字幕、视频和音频轨道仍然存在。

## M1 结论

M1 核心验证通过。当前 Windows 剪映 10.7 无法使用明文草稿 JSON 直接生成方案，但“统一时间线 -> 确定性导入包 -> 原生草稿副本 -> UI 自动化组装 -> 剪映原生保存”路线可行。

以下内容属于产品化加固，不阻塞 M1 核心验证结论：

- 已将导入、组装和字幕添加封装为 `run-jianying-task` 可恢复任务。
- 已增加前台窗口切换、有限重试、失败截图、环境检查和坐标兜底。
- 已验证任务失败后恢复、完成态重入、关闭并重新打开持久化。
- 增加剪映版本、窗口尺寸和显示缩放检查。
- 增加最终导出 MP4 的自动化验收。

## 可恢复任务最终验收

目标草稿：`M1-Native-Clone`

```powershell
uv run video-agent run-jianying-task output/m1-jianying-import-package-v2 M1-Native-Clone --reset
```

最终结果：

- 媒体导入、字幕导入、时间线组装和字幕添加四个步骤均首次执行成功。
- 状态记录绑定目标草稿名称、导入包 SHA-256 指纹和剪映环境报告。
- 再次执行同一命令时所有步骤仍保持 `attempts=1`，未重复操作。
- 关闭并重新打开剪映后，视频、独立音频和两段字幕完整保留。
- 最终草稿写入后置条件真实通过，任务状态记录 `draft_postcondition.status = completed`。
- 关闭并重新打开后的最终可视截图确认视频轨、独立音频轨和两段字幕完整保留。
- 当前已验证环境为剪映 `10.7.0.14095`、窗口 `1920x1080`、Windows 显示缩放 `150%`。
