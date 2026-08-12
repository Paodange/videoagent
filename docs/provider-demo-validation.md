# 普通话口播识别与口播数字人 DEMO 真实测试指南

本文档用于在 Windows 上真实调用云服务，验证以下两个方案是否适合接入 SuperAgent：

- 普通话单人口播识别：阿里云百炼 Fun-ASR。
- 口播数字人：阿里云百炼 LivePortrait。

首版不验证粤语、客家话或多人说话分离。仓库中已有的讯飞客家话命令仅作为历史技术验证保留，
不属于当前产品接入范围。

DEMO 只验证外部能力，不会修改 SuperAgent 数据库、剪映草稿或原始素材。云服务可能产生费用，请先确认试用额度和计费规则。

## 1. 开始前准备

需要准备：

- Windows 10 或 Windows 11。
- 能正常访问互联网的网络。
- 已安装 Git、Python 3.12、uv。
- 一个阿里云百炼华北 2（北京）地域 API Key。
- 5 到 10 段真实普通话单人口播录音。
- 1 到 3 张已获得本人授权的正脸照片。
- 1 到 3 段普通话口播音频。

打开 PowerShell，进入项目目录：

```powershell
cd C:\Project\SuperAgent
```

安装项目和 DEMO 所需依赖：

```powershell
uv sync
uv pip install websocket-client
```

确认命令可运行：

```powershell
uv run superagent-demo --help
```

如果能看到 `hakka-asr`、`fun-asr-submit`、`fun-asr-query`、`avatar-detect`、`avatar-submit`
和 `avatar-query`，说明本地环境已经准备好。

建议创建专门的测试目录：

```powershell
New-Item -ItemType Directory -Force C:\SuperAgentDemo\speech
New-Item -ItemType Directory -Force C:\SuperAgentDemo\avatar
New-Item -ItemType Directory -Force C:\SuperAgentDemo\results
```

## 2. 暂缓的方言验证

本节记录已经存在的讯飞客家话技术验证方法，仅供以后恢复方言范围时参考。首版开发和验收跳过本节，
也不新增粤语、客家话或说话人分离能力。

### 2.1 开通讯飞服务并取得密钥

1. 登录[讯飞开放平台](https://www.xfyun.cn/)。
2. 创建应用。
3. 在应用中开通“方言大模型”或文档所指向的中文加方言大模型服务。
4. 确认该服务已有免费额度或已购买可用量。
5. 进入“控制台 -> 我的应用 -> 对应应用 -> 方言识别大模型服务”。
6. 记录 `AppID`、`APIKey` 和 `APISecret`。

这三个值属于敏感凭证，不要发到聊天、截图、Git 仓库或测试结果文件中。

### 2.2 设置本次测试使用的密钥

在准备运行 DEMO 的同一个 PowerShell 窗口中执行：

```powershell
$env:SUPERAGENT_XFYUN_APP_ID = "你的 AppID"
$env:SUPERAGENT_XFYUN_API_KEY = "你的 APIKey"
$env:SUPERAGENT_XFYUN_API_SECRET = "你的 APISecret"
```

这些设置只对当前 PowerShell 窗口生效。关闭窗口后密钥会消失，这是测试阶段更安全的做法。

只检查变量是否存在，不要打印完整密钥：

```powershell
if ($env:SUPERAGENT_XFYUN_APP_ID -and $env:SUPERAGENT_XFYUN_API_KEY -and $env:SUPERAGENT_XFYUN_API_SECRET) {
    "讯飞密钥已配置"
}
```

### 2.3 准备客家话样本

每段音频或视频应满足：

- 时长不超过 60 秒，首次测试建议 10 到 30 秒。
- 有一名主要说话人。
- 尽量没有背景音乐、回声和多人重叠说话。
- 保留一份人工听写的正确文本，方便比较。
- 可以直接使用 MP3、WAV、MP4 等常见音视频文件，DEMO 会调用 FFmpeg 转换格式。

建议覆盖真实使用场景：

- 安静环境下的清晰客家话。
- 手机录制、有轻微环境噪音的客家话。
- 夹杂普通话、地名、人名和数字的客家话。
- 语速较快或口音较重的客家话。

不要只用一段录音判断方案是否可用。

### 2.4 运行识别

把第一段素材放到 `C:\SuperAgentDemo\hakka\01.mp4`，执行：

```powershell
uv run superagent-demo hakka-asr `
  C:\SuperAgentDemo\hakka\01.mp4 `
  --output C:\SuperAgentDemo\results\hakka-01.json
```

成功时，PowerShell 会显示识别文本，并生成：

```text
C:\SuperAgentDemo\results\hakka-01.json
```

结果示意：

```json
{
  "provider": "xfyun-dialect",
  "text": "识别出来的文字"
}
```

对其余样本重复执行，只需修改输入文件名和输出文件名。

### 2.5 判断客家话识别是否通过

逐条记录以下信息：

| 样本 | 场景 | 人工听写 | 识别结果 | 主要意思正确 | 字幕可直接使用 |
| --- | --- | --- | --- | --- | --- |
| 01 | 安静室内 | 填写原文 | 填写结果 | 是/否 | 是/需少量修改/否 |

建议进入第一版产品的最低标准：

- 5 到 10 条真实样本中，至少 80% 能正确表达主要意思。
- 人名、地名、金额等关键信息的错误可以被人工快速改正。
- 大多数句子只需少量修改即可作为字幕。

这个阶段不必过度依赖严格字错率。对剪辑产品来说，“用户能否快速得到可用字幕”比单个字是否完全一致更重要。

### 2.6 常见错误

- 提示缺少环境变量：确认密钥设置和 DEMO 命令在同一个 PowerShell 窗口执行。
- 提示没有授权或许可不足：回到讯飞控制台确认服务已开通且有剩余额度。
- 提示音频超过限制或会话超时：把素材裁剪到 60 秒以内。
- 提示找不到 FFmpeg：先运行 `uv run video-agent doctor` 检查项目 FFmpeg；开发环境也可安装 FFmpeg 并加入 `PATH`。
- 提示缺少 `websocket-client`：重新执行 `uv pip install websocket-client`。
- 能调用但识别内容很差：先确认录音中确实是清晰客家话，再用更多真实说话人和不同场景样本复测。

## 3. 真实测试普通话单人口播 Fun-ASR

Fun-ASR 与 LivePortrait 共用华北 2（北京）的百炼通用按量付费 API Key：

```powershell
$env:DASHSCOPE_API_KEY = "你的百炼通用按量付费 API Key"
```

Coding Plan 的 `sk-sp-...` 专属 Key 不能用于 Fun-ASR、LivePortrait 或 SuperAgent 后端。
需要在百炼北京地域的 API Key 页面另行创建通用按量付费 Key。

Fun-ASR 文件转写要求公网可访问的音视频 URL。按照本文 4.3 节的方法，把普通话口播样本上传
到私有 OSS，并生成至少 1 小时有效的临时签名 URL。

### 3.1 提交 Fun-ASR 转写

```powershell
uv run superagent-demo fun-asr-submit `
  "https://你的临时音视频地址/speech-01.mp3?签名参数" `
  --output C:\SuperAgentDemo\results\fun-asr-submit-01.json
```

成功后记录 PowerShell 显示的 `task_id`。

### 3.2 查询并保存完整字幕

等待约 10 到 30 秒，然后执行：

```powershell
uv run superagent-demo fun-asr-query `
  "实际的 task_id" `
  --output C:\SuperAgentDemo\results\fun-asr-query-01.json `
  --transcription-output C:\SuperAgentDemo\results\fun-asr-transcription-01.json
```

如果状态是 `PENDING` 或 `RUNNING`，稍后重复执行。任务成功后，DEMO 会自动下载并保存完整转写，
其中包含全文、分句和时间戳。

将同一条样本的 Fun-ASR `transcripts[].text` 和人工听写放在一起比较。重点比较：

- 主要意思是否正确。
- 口头语、停顿和断句是否自然。
- 人名、地名、金额和数字是否准确。
- 字幕需要修改多少。
- 处理时间和实际费用。

不要用单条样本判断可用性，至少测试 5 到 10 条真实单人口播素材。

## 4. 真实测试口播数字人

### 4.1 创建阿里云百炼 API Key

1. 登录[阿里云百炼控制台](https://bailian.console.aliyun.com/)。
2. 在控制台右上角把地域切换到“华北 2（北京）”。
3. 进入 API Key 页面，创建按量付费 API Key。
4. 测试阶段可选择默认业务空间。
5. 创建后立即保存完整 API Key；新版密钥关闭弹窗后不能再次查看明文。
6. 确认账号已开通百炼，并有可用额度或余额。

LivePortrait 当前只适用于华北 2（北京）地域，不要使用新加坡或其他地域创建的 Key。

在 PowerShell 中设置：

```powershell
$env:DASHSCOPE_API_KEY = "你的 DashScope API Key"
```

该设置同样只对当前 PowerShell 窗口生效。

### 4.2 准备头像和音频

头像图片要求：

- JPG、JPEG、PNG、BMP 或 WebP。
- 文件小于 10 MB。
- 宽高比不超过 2。
- 最大边长不超过 4096 像素。
- 单人正脸清晰，五官无遮挡。
- 首次测试优先使用胸部以上、背景简单、光线均匀的照片。

音频要求：

- WAV 或 MP3。
- 文件小于 15 MB。
- 时长大于 1 秒且小于 3 分钟，首次测试建议 10 到 20 秒。
- 只有清晰人声，尽量没有背景音乐、噪音和混响。

只能使用本人照片，或已经取得肖像与生成视频授权的照片。不要用公众人物或未授权第三方照片测试。

### 4.3 将本地文件变成临时公网 URL

当前 DEMO 按 LivePortrait API 要求，只接受公网可访问的 HTTP/HTTPS URL，不能直接传 `C:\...` 本地路径。

推荐把图片和音频上传到阿里云 OSS，并生成短期有效的签名 URL：

1. 在阿里云 OSS 创建测试 Bucket。
2. Bucket 保持私有，上传头像和音频。
3. 分别为两个对象生成带签名的临时访问 URL。
4. 有效期建议设置为 1 小时以上，确保生成任务完成前不会失效。
5. 在浏览器无登录状态下打开两个 URL，确认文件可以直接访问。

不建议为了测试把 Bucket 永久改成公共读。任务完成后删除测试对象，避免头像和语音长期暴露。

假设得到：

```text
https://你的临时头像地址/avatar.png?签名参数
https://你的临时音频地址/speech.mp3?签名参数
```

### 4.4 先检测头像

执行：

```powershell
uv run superagent-demo avatar-detect `
  "https://你的临时头像地址/avatar.png?签名参数" `
  --output C:\SuperAgentDemo\results\avatar-detect.json
```

打开结果文件：

```powershell
notepad C:\SuperAgentDemo\results\avatar-detect.json
```

只有当响应中的人像检测结果表示通过时，才继续提交视频。若未通过，优先更换更清晰、角度更正、无遮挡的照片。

### 4.5 提交生成任务

首次测试建议使用动作较稳的 `calm`：

```powershell
uv run superagent-demo avatar-submit `
  --image-url "https://你的临时头像地址/avatar.png?签名参数" `
  --audio-url "https://你的临时音频地址/speech.mp3?签名参数" `
  --template-id calm `
  --output C:\SuperAgentDemo\results\avatar-submit.json
```

提交成功后，PowerShell 会显示类似：

```text
task_id=xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
```

同时 `avatar-submit.json` 也会保存这个 `task_id`。生成是异步任务，提交成功不代表视频已经生成完成。

动作模板含义：

- `calm`：动作小，适合新闻、知识口播和首次测试。
- `normal`：默认动作幅度。
- `active`：动作较明显，适合更活泼的内容。

### 4.6 查询并下载结果

等待约 30 秒后，用实际的 `task_id` 查询：

```powershell
uv run superagent-demo avatar-query `
  "xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx" `
  --output C:\SuperAgentDemo\results\avatar-query.json
```

查看状态：

```powershell
notepad C:\SuperAgentDemo\results\avatar-query.json
```

常见状态：

- `PENDING` 或 `RUNNING`：任务还未完成，稍后用同一条命令再次查询。
- `SUCCEEDED`：生成成功，从响应中复制视频 URL，在浏览器打开并下载。
- `FAILED`：生成失败，查看响应中的错误码和错误信息。

任务完成后尽快下载视频。云端返回的视频 URL 可能有有效期，不适合作为永久存储地址。

### 4.7 判断数字人方案是否通过

至少用 3 张不同头像和 3 段不同音频测试，并记录：

| 测试 | 头像类型 | 音频时长 | 检测结果 | 生成结果 | 口型同步 | 脸部稳定 | 可发布 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 01 | 正面半身 | 15 秒 | 通过/失败 | 成功/失败 | 好/一般/差 | 好/一般/差 | 是/否 |

建议进入第一版产品的最低标准：

- 人像检测和视频生成总体成功率达到 80% 以上。
- 口型与语音没有明显错位。
- 眼睛、牙齿、脸部边缘没有持续性明显变形。
- 普通用户用推荐照片即可生成，不需要反复调整复杂参数。

### 4.8 常见错误

- `401` 或鉴权失败：确认使用华北 2（北京）的百炼 API Key，且变量设置在当前 PowerShell 窗口。
- URL 不合法：必须是 `http://` 或 `https://` 地址，不能是本地路径。
- 云端无法读取文件：用无痕浏览器打开签名 URL，并检查 URL 是否已过期。
- 人像检测失败：换正脸、单人、清晰、无遮挡的图片。
- 音频校验失败：转为 MP3 或 WAV，去除背景音乐，并检查时长和文件大小。
- 一直处于运行状态：稍后继续查询；如果明显超时，保留 `task_id` 和完整 JSON 响应用于排查。

## 5. 推荐测试顺序

按照下面顺序执行，可以减少无效消费：

1. 先用 1 条 10 到 20 秒普通话单人口播素材验证 Fun-ASR 调用链路。
2. 再用 5 到 10 条不同场景的普通话单人口播评估识别质量。
3. 记录人工听写、识别文本、耗时和费用。
4. 用 1 张最佳正脸照片运行人像检测。
5. 用 10 秒音频生成第一个数字人视频。
6. 第一条成功后，再扩展到 3 张头像和 3 条音频。
7. 填写验收表，决定供应商和是否进入正式 WPF 产品开发。

测试结束后，把以下内容留作评审材料：

- 普通话口播原始样本、人工听写和识别 JSON。
- 数字人使用的头像、音频和生成视频。
- 每次调用的结果 JSON。
- 两张验收表。
- 失败任务的错误码、错误信息和 `task_id`。

不要提交 API Key、带长期访问权限的 URL 或未授权的个人素材到 Git。

## 6. 当前 DEMO 的边界

- 不提供图形界面，需要在 PowerShell 中运行。
- 不会自动上传本地头像和音频到 OSS。
- 不会自动轮询数字人任务，也不会自动下载视频。
- 不会把识别文字或数字人视频送入剪辑流程。
- 不会统计字错率、成功率和费用。
- 不支持粤语、客家话专项识别或多人说话分离。

这些能力将在方案验证通过后，再接入 Python 后端和 WPF UI。

## 7. 官方参考

- [讯飞方言大模型协议](https://www.xfyun.cn/doc/spark/spark_slm_iat.html)
- [阿里云百炼获取 API Key](https://help.aliyun.com/zh/model-studio/get-api-key)
- [阿里云 Fun-ASR 模型说明](https://help.aliyun.com/zh/model-studio/asr-model/)
- [阿里云 Fun-ASR 文件转写 API](https://help.aliyun.com/zh/model-studio/fun-asr-recorded-speech-recognition-http-api)
- [阿里云 Coding Plan 使用范围](https://help.aliyun.com/zh/model-studio/coding-plan)
- [阿里云 LivePortrait 图像检测 API](https://help.aliyun.com/zh/model-studio/liveportrait-detect-api)
- [阿里云 LivePortrait 视频生成 API](https://help.aliyun.com/zh/model-studio/liveportrait-api)
