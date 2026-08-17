import { useEffect, useState } from "react";
import {
  ArrowDown,
  ArrowRight,
  ArrowUp,
  ArrowsClockwise,
  Brain,
  Check,
  Clock,
  ClosedCaptioning,
  Folder,
  FolderOpen,
  FloppyDisk,
  Gear,
  ImageSquare,
  ListChecks,
  MagnifyingGlass,
  MagicWand,
  Pause,
  PlugsConnected,
  Play,
  Plus,
  ShieldCheck,
  Sparkle,
  SpeakerHigh,
  Trash,
  User,
  VideoCamera,
  WarningCircle,
  X,
} from "@phosphor-icons/react";
import { applyRequirementDescription, buildRequirementDescription, buildRevisionClipContext, durationToMilliseconds, getLiveAgentEventElapsedMs, millisecondsToDurationInput, normalizeCreativeConstraints } from "./creation-options.js";
import { postHostMessage } from "./host-bridge.js";

const initialPrompt = "";
const stages = ["扫描素材", "分析素材", "创作方案", "预览", "导入剪映"];
const narrativeRoleNames = { hook: "开场钩子", background: "背景", point: "核心观点", explanation: "解释", example: "案例", conclusion: "总结", call_to_action: "行动引导" };
const defaultModelSettings = { mode: "offline", provider: "none", base_url: "", model: "", api_key_configured: false, whisper_model: "", require_ai_narrative: false, model_ready: false };
const providerPresets = {
  bailian: { mode: "cloud_model", base_url: "https://dashscope.aliyuncs.com/compatible-mode/v1", model: "qwen-plus" },
  mimo: { mode: "cloud_model", base_url: "https://api.xiaomimimo.com/v1", model: "mimo-v2.5-pro" },
  custom: {},
  none: { mode: "offline", base_url: "", model: "" },
};
const emptyMaterialLibrary = { folders: [], summary: { folders: 0, videos: 0, missing: 0 } };

/**
 * 返回普通浏览器预览使用的素材库示例，桌面版启动后会立即替换为真实持久化数据。
 * @returns {Record<string, unknown>} 可展示文件夹、素材和异常状态的示例素材库。
 */
function createBrowserDemoLibrary() {
  if (globalThis.window?.chrome?.webview) return emptyMaterialLibrary;
  return {
    summary: { folders: 3, videos: 8, missing: 2 },
    folders: [
      { project_id: "demo-recruit", name: "招聘口播", path: "C:\\素材\\招聘口播", availability: "available", summary: { total: 4, available: 3, changed: 1, missing: 0, analyzed: 3 }, videos: [
        { material_id: "demo-1", relative_path: "员工成长故事.mp4", duration_ms: 68400, status: "completed", availability: "available", sentence_or_span_count: 18 },
        { material_id: "demo-2", relative_path: "为什么加入我们.mp4", duration_ms: 52100, status: "completed", availability: "available", sentence_or_span_count: 14 },
        { material_id: "demo-3", relative_path: "岗位介绍.mp4", duration_ms: 46300, status: "completed", availability: "available", sentence_or_span_count: 12 },
        { material_id: "demo-4", relative_path: "办公环境.mp4", duration_ms: 38900, status: "needs_analysis", availability: "changed", sentence_or_span_count: 0 },
      ] },
      { project_id: "demo-cases", name: "客户案例", path: "D:\\项目素材\\客户案例", availability: "available", summary: { total: 2, available: 2, changed: 0, missing: 0, analyzed: 2 }, videos: [
        { material_id: "demo-5", relative_path: "客户反馈01.mp4", duration_ms: 73000, status: "completed", availability: "available", sentence_or_span_count: 21 },
        { material_id: "demo-6", relative_path: "交付现场.mp4", duration_ms: 44800, status: "completed", availability: "available", sentence_or_span_count: 10 },
      ] },
      { project_id: "demo-missing", name: "七月外拍", path: "E:\\七月外拍", availability: "missing", summary: { total: 2, available: 0, changed: 0, missing: 2, analyzed: 2 }, videos: [
        { material_id: "demo-7", relative_path: "街景口播.mp4", duration_ms: 61200, status: "missing", availability: "missing", sentence_or_span_count: 16 },
        { material_id: "demo-8", relative_path: "产品展示.mp4", duration_ms: 35400, status: "missing", availability: "missing", sentence_or_span_count: 9 },
      ] },
    ],
  };
}
const browserDemoLibrary = createBrowserDemoLibrary();

/**
 * 把毫秒格式化为用户可读的秒数。
 * @param {number} milliseconds 待格式化的毫秒数。
 * @returns {string} 保留一位小数的秒数文本。
 */
function formatSeconds(milliseconds) {
  return `${(milliseconds / 1000).toFixed(1)}秒`;
}

/**
 * 从Windows或POSIX路径中提取展示用文件名。
 * @param {string | null | undefined} path 素材源路径。
 * @returns {string} 不含目录的文件名。
 */
function fileName(path) {
  return path?.split(/[\\/]/).pop() || "未知素材";
}

/**
 * 把可信素材相对路径转换为WPF虚拟域名播放地址。
 * @param {string} relativePath 当前素材目录下的相对路径。
 * @returns {string} WebView2可读取的转义媒体地址。
 */
function materialMediaUrl(relativePath) {
  const segments = String(relativePath ?? "").split(/[\\/]/).filter(Boolean);
  return `https://materials.superagent.local/${segments.map(encodeURIComponent).join("/")}`;
}

/**
 * 取得剪辑中的主视频片段。
 * @param {Record<string, unknown> | null} edit 后端返回的剪辑记录。
 * @returns {Array<Record<string, unknown>>} 按时间顺序排列的视频片段。
 */
function getVideoClips(edit) {
  const track = edit?.timeline?.tracks?.find((item) => item.type === "video");
  return [...(track?.clips ?? [])].sort((a, b) => a.timeline_start_ms - b.timeline_start_ms);
}

/**
 * 取得剪辑中的字幕片段。
 * @param {Record<string, unknown> | null} edit 后端返回的剪辑记录。
 * @returns {Array<Record<string, unknown>>} 按时间顺序排列的字幕片段。
 */
function getSubtitleClips(edit) {
  const track = edit?.timeline?.tracks?.find((item) => item.type === "subtitle");
  return [...(track?.clips ?? [])].sort((a, b) => a.timeline_start_ms - b.timeline_start_ms);
}

/**
 * 渲染左侧桌面导航。
 * @param {{active: string, onNavigate: (id: string) => void}} props 导航选中项和切换回调。
 * @returns {JSX.Element} 左侧导航组件。
 */
function Sidebar({ active, onNavigate }) {
  const items = [
    { id: "create", label: "AI 创作", icon: Sparkle },
    { id: "materials", label: "素材库", icon: FolderOpen },
    { id: "projects", label: "项目", icon: Folder },
    { id: "history", label: "历史记录", icon: Clock },
  ];
  return (
    <aside className="sidebar">
      <div className="brand"><img src="/assets/superagent-logo.png" alt="SuperAgent" /><div><strong>SuperAgent</strong><span>视频创作</span></div></div>
      <nav aria-label="主导航">
        {items.map(({ id, label, icon: Icon }) => (
          <button className={active === id ? "nav-item active" : "nav-item"} key={id} onClick={() => onNavigate(id)} aria-current={active === id ? "page" : undefined}>
            <Icon size={23} />{label}
          </button>
        ))}
      </nav>
      <div className="sidebar-bottom">
        <button className="nav-item" onClick={() => onNavigate("settings")}><Gear size={22} />设置</button>
        <button className="profile" onClick={() => onNavigate("profile")}><span className="profile-avatar"><User size={19} /></span><span>创作者</span><span className="profile-more">⌄</span></button>
        <div className="build-info">版本 1.0.0&nbsp;&nbsp;|&nbsp;&nbsp;P0 Demo</div>
      </div>
    </aside>
  );
}

/**
 * 渲染可选择的短标签组。
 * @param {{label: string, values: string[], value: string, onChange: (value: string) => void, customPlaceholder?: string}} props 标签名称、选项、当前值、选择回调和可选自定义输入提示。
 * @returns {JSX.Element} 标签选择组件。
 */
function ChoiceGroup({ label, values, value, onChange, customPlaceholder }) {
  const customValue = values.includes(value) ? "" : value;
  return (
    <div className="choice-group">
      <span className="choice-label">{label}</span>
      <div className="choice-list">
        {values.map((item) => <button key={item} className={item === value ? "choice selected" : "choice"} aria-pressed={item === value} onClick={() => onChange(item)}>{item}</button>)}
        {customPlaceholder && <input className={customValue ? "choice-custom selected" : "choice-custom"} value={customValue} maxLength={80} onChange={(event) => onChange(event.target.value)} placeholder={customPlaceholder} aria-label={`${label}自定义输入`} />}
      </div>
    </div>
  );
}

/**
 * 渲染目标时长快捷项和自定义秒数输入。
 * @param {{value: string, onChange: (value: string) => void}} props 当前秒数和修改回调。
 * @returns {JSX.Element} 可输入任意支持秒数的时长组件。
 */
function DurationChoiceGroup({ value, onChange }) {
  const presets = ["15", "20", "30", "45"];
  return <div className="choice-group"><span className="choice-label">目标时长</span><div className="choice-list">{presets.map((item) => <button key={item} className={item === value ? "choice selected" : "choice"} aria-pressed={item === value} onClick={() => onChange(item)}>{item}秒</button>)}<label className="duration-custom"><input type="number" min="5" max="600" step="1" value={value} onChange={(event) => onChange(event.target.value)} aria-label="自定义目标时长" /><span>秒</span></label></div></div>;
}

/**
 * 渲染已授权的素材文件夹。
 * @param {{name: string, countText: string}} props 素材分组名称和分析状态说明。
 * @returns {JSX.Element} 素材分组按钮。
 */
function MaterialPill({ name, countText }) {
  return (
    <button className="material-pill" onClick={() => postHostMessage("open-material", { name })}>
      <span className="folder-icon"><FolderOpen size={26} weight="fill" /></span>
      <span><strong>{name}</strong><small>{countText}</small></span>
      <span className="material-check"><Check size={13} weight="bold" /></span>
    </button>
  );
}

/**
 * 渲染三项核心创作保障。
 * @returns {JSX.Element} 创作保障区域。
 */
function Safeguards() {
  const items = [
    { icon: ShieldCheck, title: "完整句优先", copy: "完整句保护优先于目标时长" },
    { icon: SpeakerHigh, title: "保留原声", copy: "视频片段继续保留来源音频" },
    { icon: ClosedCaptioning, title: "自动字幕", copy: "逐句转录与视频时间线同步" },
  ];
  return <section className="safeguards" aria-label="创作保障">{items.map(({ icon: Icon, title, copy }) => <div className="safeguard" key={title}><span className="safeguard-icon"><Icon size={24} /></span><div><strong>{title}</strong><span>{copy}</span></div></div>)}</section>;
}

/**
 * 渲染当前真实任务处理阶段。
 * @param {{current: number}} props 当前阶段的零基索引。
 * @returns {JSX.Element} Agent处理进度组件。
 */
function ProgressSteps({ current }) {
  return <div className="progress-steps" aria-label="创作进度">{stages.map((stage, index) => <div className={index <= current ? "step active" : "step"} key={stage}><span>{index < current ? <Check size={15} weight="bold" /> : index + 1}</span><strong>{stage}</strong>{index < stages.length - 1 && <i />}</div>)}</div>;
}

/**
 * 渲染首次扫描和分析的逐素材进度。
 * @param {{progress: number | null, current: number | null, total: number | null, phase: string | null, message: string}} props 后端任务进度字段。
 * @returns {JSX.Element | null} 有素材总数时显示的进度条。
 */
function MaterialProgress({ progress, current, total, phase, message }) {
  if (!total) return null;
  const phaseName = phase === "scan" ? "扫描素材" : phase === "analysis" ? "分析素材" : "处理素材";
  return <div className="material-progress" role="status" aria-live="polite"><div><strong>{phaseName}</strong><span>{current ?? 0}/{total} · {progress ?? 0}%</span></div><div className="material-progress-track"><span style={{ width: `${Math.min(100, Math.max(0, progress ?? 0))}%` }} /></div><small>{message}</small></div>;
}

/**
 * 渲染真实素材分析摘要或尚未开始的空状态。
 * @param {{report: Record<string, unknown> | null, status: Record<string, unknown> | null, edit: Record<string, unknown> | null, workflowMessage: string, onEvidence: () => void}} props 分析报告、逐素材状态、剪辑、任务说明和证据回调。
 * @returns {JSX.Element} 素材分析摘要组件。
 */
function AnalysisSummary({ report, status, edit, workflowMessage, onEvidence }) {
  if (!report) {
    return <div className="analysis-summary empty-summary"><div className="analysis-title muted"><Clock size={16} />{status ? "等待开始分析" : "等待素材扫描"}</div><p>{status ? "扫描已完成，点击底部“分析素材”后执行转录与片段分析。" : "选择素材文件夹后会先扫描文件并计算内容指纹，不会直接生成视频。"}</p>{workflowMessage && <div className="live-message" role="status">{workflowMessage}</div>}</div>;
  }
  const videos = getVideoClips(edit);
  const subtitles = getSubtitleClips(edit);
  const processed = report.analyzed + report.skipped + (report.reused ?? 0);
  const rows = [
    [ImageSquare, `已处理 ${processed} 个视频，其中内容缓存复用 ${report.reused ?? 0} 个`],
    [ListChecks, `逻辑粗剪选中 ${videos.length} 个完整句片段`],
    [ClosedCaptioning, `已生成 ${subtitles.length} 条同步字幕`],
    [ShieldCheck, report.limitations?.[0] ?? "素材分析未报告额外限制"],
  ];
  return <div className="analysis-summary"><div className="analysis-title"><Check size={15} weight="bold" />素材解析完成</div><p>共发现 {report.total} 个视频素材</p><ul>{rows.map(([Icon, text]) => <li key={text}><Icon size={18} />{text}</li>)}</ul><button className="secondary-button" disabled={!edit} onClick={onEvidence}>查看选段依据<ArrowRight size={16} /></button></div>;
}

/**
 * 渲染逐素材扫描、缓存和转录状态列表。
 * @param {{status: Record<string, unknown> | null}} props 项目素材分析状态。
 * @returns {JSX.Element | null} 尚未扫描时返回空值，否则返回独立滚动列表。
 */
function MaterialAnalysisList({ status }) {
  if (!status?.materials?.length) return null;
  const statusNames = { needs_analysis: "待分析", cached: "可复用", completed: "已完成", partial: "部分完成", failed: "失败" };
  const transcriptionNames = { pending: "待执行", disabled: "未启用", available: "已完成", unavailable: "不可用", failed: "失败" };
  return <section className="material-analysis-list" aria-label="逐素材分析状态"><header><div><strong>素材分析明细</strong><span>共 {status.summary.total} 个视频 · {formatSeconds(status.summary.duration_ms)}</span></div><small>内容指纹与模型配置共同决定是否复用</small></header><div className="material-analysis-scroll">{status.materials.map((item) => <article key={item.material_id}><span className={`material-state ${item.status}`}>{statusNames[item.status] ?? item.status}</span><div><strong title={item.relative_path}>{item.relative_path}</strong><small>{formatSeconds(item.duration_ms)} · 转录{transcriptionNames[item.transcription_status] ?? item.transcription_status} · {item.sentence_or_span_count} 条文本{item.cache_hit ? " · 已命中缓存" : ""}</small></div></article>)}</div></section>;
}

/**
 * 渲染真实FFmpeg预览视频或等待预览的空状态。
 * @param {{previewUrl: string, subtitleCount: number}} props 预览媒体URL和字幕数量。
 * @returns {JSX.Element} 视频预览组件。
 */
function VideoPreview({ previewUrl, subtitleCount }) {
  if (!previewUrl) {
    return <div className="video-preview empty-preview"><VideoCamera size={42} /><strong>真实预览将在这里出现</strong><span>预览由FFmpeg根据完整句时间线渲染</span></div>;
  }
  return <div className="video-preview"><video src={previewUrl} controls preload="metadata">当前系统无法播放预览视频。</video><div className="preview-badge">{subtitleCount} 条字幕 · 保留原声</div></div>;
}

/**
 * 渲染本次真实创作参数概览。
 * @param {{theme: string, duration: string, narrative: string, materialSummary: string, edit: Record<string, unknown> | null}} props 主题、时长、叙事、素材和剪辑。
 * @returns {JSX.Element} 创作概览组件。
 */
function CreationOverview({ theme, duration, narrative, materialSummary, edit }) {
  const clips = getVideoClips(edit);
  const actualDuration = clips.reduce((total, clip) => total + clip.duration_ms, 0);
  const items = [[Sparkle, "主题", theme], [Clock, "目标时长", duration], [Folder, "素材来源", materialSummary], [ListChecks, "叙事方式", narrative], [ClosedCaptioning, "实际成片", edit ? formatSeconds(actualDuration) : "等待生成"]];
  return <div className="overview"><h3>本次创作概览</h3>{items.map(([Icon, label, value]) => <div className="overview-row" key={label}><Icon size={15} /><span>{label}</span><strong>{value}</strong></div>)}<time>{edit ? `规划方式：${edit.planning_method}` : "尚未生成剪辑方案"}</time></div>;
}

/**
 * 渲染后端返回的选段依据弹窗。
 * @param {{edit: Record<string, unknown>, onClose: () => void}} props 真实剪辑记录和关闭回调。
 * @returns {JSX.Element} 选段依据弹窗。
 */
function EvidenceDialog({ edit, onClose }) {
  return <div className="modal-backdrop" role="presentation" onMouseDown={onClose}><section className="evidence-dialog" role="dialog" aria-modal="true" aria-labelledby="evidence-title" onMouseDown={(event) => event.stopPropagation()}><div className="dialog-header"><div><h2 id="evidence-title">选段依据</h2><p>以下内容来自本次完整句候选和叙事规划结果。</p></div><button aria-label="关闭选段依据" onClick={onClose}><X size={21} /></button></div><div className="evidence-list">{edit.selection_evidence?.map((item, index) => <article key={item.passage_id}><span>{narrativeRoleNames[item.role] ?? item.role} · {formatSeconds(item.start_ms)}–{formatSeconds(item.end_ms)}</span><strong>{item.reason}</strong><p>来源片段 {index + 1} · {item.sentence_ids.length} 个完整句单元</p></article>)}</div>{edit.fallback_reason && <div className="evidence-warning"><WarningCircle />{edit.fallback_reason}</div>}<button className="primary compact" onClick={onClose}>知道了</button></section></div>;
}

/**
 * 渲染单个可编辑视频片段。
 * @param {{clip: Record<string, unknown>, index: number, count: number, busy: boolean, onMove: (index: number, direction: number) => void, onDelete: (clipId: string) => void, onTrim: (clip: Record<string, unknown>, sourceStartMs: number, durationMs: number) => void}} props 片段、位置、忙碌状态和修订回调。
 * @returns {JSX.Element} 片段编辑行。
 */
function ClipRow({ clip, index, count, busy, onMove, onDelete, onTrim }) {
  const [sourceStart, setSourceStart] = useState((clip.source_start_ms / 1000).toFixed(1));
  const [clipDuration, setClipDuration] = useState((clip.duration_ms / 1000).toFixed(1));
  useEffect(() => {
    setSourceStart((clip.source_start_ms / 1000).toFixed(1));
    setClipDuration((clip.duration_ms / 1000).toFixed(1));
  }, [clip.source_start_ms, clip.duration_ms]);

  /** 提交当前输入的片段入点与时长。 */
  const applyTrim = () => {
    const sourceStartMs = Math.round(Number.parseFloat(sourceStart) * 1000);
    const durationMs = Math.round(Number.parseFloat(clipDuration) * 1000);
    if (Number.isFinite(sourceStartMs) && Number.isFinite(durationMs) && sourceStartMs >= 0 && durationMs > 0) {
      onTrim(clip, sourceStartMs, durationMs);
    }
  };

  return <article className="clip-row"><div className="clip-index">{index + 1}</div><div className="clip-source"><strong>{fileName(clip.source)}</strong><span>成片 {formatSeconds(clip.timeline_start_ms)}–{formatSeconds(clip.timeline_start_ms + clip.duration_ms)}</span></div><label>素材入点<input type="number" min="0" step="0.1" value={sourceStart} disabled={busy} onChange={(event) => setSourceStart(event.target.value)} /><span>秒</span></label><label>片段时长<input type="number" min="0.2" step="0.1" value={clipDuration} disabled={busy} onChange={(event) => setClipDuration(event.target.value)} /><span>秒</span></label><button className="clip-apply" disabled={busy} onClick={applyTrim}>应用裁剪</button><div className="clip-actions"><button title="上移" aria-label={`上移片段${index + 1}`} disabled={busy || index === 0} onClick={() => onMove(index, -1)}><ArrowUp /></button><button title="下移" aria-label={`下移片段${index + 1}`} disabled={busy || index === count - 1} onClick={() => onMove(index, 1)}><ArrowDown /></button><button className="danger" title="删除" aria-label={`删除片段${index + 1}`} disabled={busy || count === 1} onClick={() => onDelete(clip.id)}><Trash /></button></div></article>;
}

/**
 * 渲染真实时间线的片段删除、移动和裁剪面板。
 * @param {{edit: Record<string, unknown> | null, busy: boolean, onRevise: (reason: string, operation: Record<string, unknown>) => void}} props 当前剪辑、忙碌状态和修订回调。
 * @returns {JSX.Element | null} 有剪辑时显示的片段编辑器。
 */
function ClipEditor({ edit, busy, onRevise }) {
  const clips = getVideoClips(edit);
  if (!clips.length) return null;
  /** 调整指定片段的前后顺序。 */
  const moveClip = (index, direction) => {
    const clip = clips[index];
    const beforeClipId = direction < 0 ? clips[index - 1].id : clips[index + 2]?.id ?? null;
    onRevise(`把第${index + 1}段${direction < 0 ? "上移" : "下移"}`, { operation: "move", clip_id: clip.id, before_clip_id: beforeClipId });
  };
  /** 删除指定片段。 */
  const deleteClip = (clipId) => onRevise("删除不需要的片段", { operation: "delete", clip_id: clipId });
  /** 调整指定片段的素材入点和时长。 */
  const trimClip = (clip, sourceStartMs, durationMs) => onRevise("按用户设置裁剪片段", { operation: "trim", clip_id: clip.id, source_start_ms: sourceStartMs, duration_ms: durationMs });
  return <section className="clip-editor"><div className="clip-editor-heading"><div><h3>片段编辑</h3><p>每次修订都会同步字幕并重新生成真实预览。</p></div><span>{clips.length} 个片段</span></div><div className="clip-list">{clips.map((clip, index) => <ClipRow key={clip.id} clip={clip} index={index} count={clips.length} busy={busy} onMove={moveClip} onDelete={deleteClip} onTrim={trimClip} />)}</div></section>;
}

/**
 * 渲染桌面文本模型、语音识别和AI降级策略设置页。
 * @param {{settings: Record<string, unknown>, apiKey: string, busy: boolean, message: string, error: string, onChange: (field: string, value: unknown) => void, onApiKeyChange: (value: string) => void, onProviderChange: (provider: string) => void, onTest: () => void, onSave: () => void, onBack: () => void}} props 设置状态与操作回调。
 * @returns {JSX.Element} 模型设置页面。
 */
function SettingsPage({ settings, apiKey, busy, message, error, onChange, onApiKeyChange, onProviderChange, onTest, onSave, onBack }) {
  const modelEnabled = settings.mode !== "offline";
  return <section className="settings-page"><header className="settings-header"><div><span className="eyebrow"><Brain />P0.1 AI 配置</span><h1>模型与叙事设置</h1><p>配置后，SuperAgent 会先汇总素材文案，再由 AI 生成叙事方案供你确认。</p></div><button className="secondary-button settings-back" onClick={onBack}>返回创作</button></header>{error && <div className="error-banner" role="alert"><WarningCircle />{error}</div>}{message && <div className="settings-success" role="status"><Check />{message}</div>}<div className="settings-grid"><section className="settings-card"><div className="settings-card-title"><PlugsConnected /><div><h2>文本模型</h2><p>支持 OpenAI-compatible Chat Completions 接口</p></div><span className={settings.model_ready ? "status-chip ready" : "status-chip"}>{settings.model_ready ? "已就绪" : "未就绪"}</span></div><label>运行模式<select value={settings.mode} disabled={busy} onChange={(event) => onChange("mode", event.target.value)}><option value="offline">离线规则模式</option><option value="local_model">本地模型</option><option value="cloud_model">云端模型</option></select></label><label>模型供应商<select value={settings.provider} disabled={busy} onChange={(event) => onProviderChange(event.target.value)}><option value="none">不使用模型</option><option value="bailian">阿里云百炼</option><option value="mimo">小米 MiMo</option><option value="custom">自定义 OpenAI-compatible</option></select></label><label>Base URL<input value={settings.base_url} disabled={busy || !modelEnabled} onChange={(event) => onChange("base_url", event.target.value)} placeholder="https://provider.example/v1" /></label><label>模型名称<input value={settings.model} disabled={busy || !modelEnabled} onChange={(event) => onChange("model", event.target.value)} placeholder="例如 qwen-plus" /></label><label>API Key<input type="password" value={apiKey} disabled={busy || !modelEnabled} onChange={(event) => onApiKeyChange(event.target.value)} placeholder={settings.api_key_configured ? "已配置，留空则保留" : "云模型必须填写"} /></label><div className="settings-actions"><button className="secondary-button" disabled={busy || !modelEnabled} onClick={onTest}><PlugsConnected />测试连接</button><button className="primary settings-save" disabled={busy} onClick={onSave}><FloppyDisk />保存设置</button></div></section><section className="settings-card"><div className="settings-card-title"><ClosedCaptioning /><div><h2>语音与叙事策略</h2><p>控制文案提取和模型不可用时的行为</p></div></div><label>本地语音识别模型<select value={settings.whisper_model} disabled={busy} onChange={(event) => onChange("whisper_model", event.target.value)}><option value="">暂不启用（仅复用已有转录）</option><option value="small">标准识别 small</option><option value="large-v3-turbo">高质量 large-v3-turbo</option></select></label><label className="policy-toggle"><input type="checkbox" checked={settings.require_ai_narrative} disabled={busy} onChange={(event) => onChange("require_ai_narrative", event.target.checked)} /><span><strong>必须使用 AI 生成叙事</strong><small>模型未配置或调用失败时停止任务，不使用规则静默降级。</small></span></label><div className="settings-note"><ShieldCheck /><p>完整句边界、候选ID和素材时间范围始终由本地代码校验。模型只能选择真实文案，不能生成素材中不存在的台词。</p></div></section></div></section>;
}

/**
 * 渲染AI补全前后的创作需求对比并等待用户确认。
 * @param {{original: Record<string, unknown>, proposed: Record<string, unknown>, materialBasis?: Record<string, unknown>, onApply: () => void, onClose: () => void}} props 原始需求、模型建议、素材依据和确认回调。
 * @returns {JSX.Element} 需求补全确认弹窗。
 */
function RequirementCompletionDialog({ original, proposed, materialBasis, onApply, onClose }) {
  const rows = [
    ["创作需求", original.requirement, proposed.requirement],
    ["主题", original.theme, proposed.theme],
    ["目标时长", formatSeconds(original.targetDurationMs), formatSeconds(proposed.target_duration_ms)],
    ["叙事方式", original.narrative, proposed.narrative],
  ];
  return <div className="modal-backdrop" role="presentation"><section className="narrative-dialog requirement-dialog" role="dialog" aria-modal="true" aria-labelledby="completion-title"><div className="dialog-header"><div><span className="status-chip ready"><MagicWand />AI 约束补全</span><h2 id="completion-title">确认后再替换当前需求</h2><p>模型先参考 {materialBasis?.sourceCandidateCount ?? 0} 个真实字幕候选，再补全结构化需求；建议不会自动生效。{proposed.model_call?.elapsed_ms != null ? ` 本次模型调用 ${proposed.model_call.elapsed_ms}ms。` : ""}</p></div><button aria-label="关闭需求补全" onClick={onClose}><X /></button></div>{materialBasis?.reason && <div className="suggestion-reason">素材依据：{materialBasis.reason}</div>}<div className="comparison-grid"><strong>字段</strong><strong>修改前</strong><strong>AI建议</strong>{rows.flatMap(([label, before, after]) => [<span key={`${label}-label`}>{label}</span>, <p key={`${label}-before`}>{before}</p>, <p key={`${label}-after`}>{after}</p>])}</div><div className="constraint-list"><strong>补充约束（采用后参与选题与叙事）</strong>{proposed.constraints?.map((item) => <span key={item}><Check />{item}</span>)}</div><div className="dialog-actions"><button className="secondary-button" onClick={onClose}>保留原内容</button><button className="primary" onClick={onApply}><Check />采用AI建议</button></div></section></div>;
}

/**
 * 展示本地生成的需求描述，并在已有文案时要求用户明确选择替换或追加。
 * @param {{current: string, generated: string, onApply: (mode: "replace" | "append") => void, onClose: () => void}} props 当前文案、生成结果和确认回调。
 * @returns {JSX.Element} 需求描述预览确认弹窗。
 */
function RequirementDraftDialog({ current, generated, onApply, onClose }) {
  return <div className="modal-backdrop" role="presentation" onMouseDown={onClose}><section className="narrative-dialog requirement-draft-dialog" role="dialog" aria-modal="true" aria-labelledby="requirement-draft-title" onMouseDown={(event) => event.stopPropagation()}><div className="dialog-header"><div><span className="status-chip ready"><MagicWand />快捷描述</span><h2 id="requirement-draft-title">应用生成的需求描述</h2><p>根据当前主题、时长和叙事方式在本地生成，不会调用AI模型。</p></div><button aria-label="关闭需求描述预览" onClick={onClose}><X /></button></div><div className="requirement-draft-preview"><strong>生成结果</strong><p>{generated}</p></div><div className="requirement-current-preview"><strong>当前文案</strong><p>{current}</p></div><div className="dialog-actions"><button className="secondary-button" onClick={onClose}>取消</button><button className="secondary-button" onClick={() => onApply("replace")}>替换原文</button><button className="primary" onClick={() => onApply("append")}><Plus />追加到原文</button></div></section></div>;
}

/**
 * 渲染基于真实素材字幕生成的主题、时长和叙事方式建议。
 * @param {{suggestion: Record<string, unknown>, current: Record<string, unknown>, onApply: (settings: Record<string, unknown>) => void}} props AI建议、当前设置和继续规划回调。
 * @returns {JSX.Element} 素材创作建议确认弹窗。
 */
function CreationSuggestionDialog({ suggestion, current, onApply }) {
  const [selectedTheme, setSelectedTheme] = useState(suggestion.themes?.[0] ?? current.theme);
  const [selectedNarrative, setSelectedNarrative] = useState(suggestion.narratives?.[0] ?? current.narrative);
  const [selectedDuration, setSelectedDuration] = useState(millisecondsToDurationInput(suggestion.target_duration_ms));
  /** 采用弹窗内当前创作设置并返回主界面等待生成。 */
  const apply = () => onApply({ theme: selectedTheme, narrative: selectedNarrative, targetDurationMs: durationToMilliseconds(selectedDuration) });
  return <div className="modal-backdrop" role="presentation"><section className="narrative-dialog suggestion-dialog" role="dialog" aria-modal="true" aria-labelledby="suggestion-title"><div className="dialog-header"><div><span className="status-chip ready"><Brain />真实素材建议</span><h2 id="suggestion-title">根据素材文案调整创作方向</h2><p>AI参考了 {suggestion.source_candidate_count} 个可信完整句候选；采用后仍需点击“生成叙事方案”。{suggestion.model_call?.elapsed_ms != null ? ` 本次模型调用 ${suggestion.model_call.elapsed_ms}ms。` : ""}</p></div></div><div className="suggestion-reason">{suggestion.reason}</div><ChoiceGroup label="主题建议" values={suggestion.themes ?? []} value={selectedTheme} onChange={setSelectedTheme} customPlaceholder="自定义主题" /><DurationChoiceGroup value={selectedDuration} onChange={setSelectedDuration} /><ChoiceGroup label="叙事方式" values={suggestion.narratives ?? []} value={selectedNarrative} onChange={setSelectedNarrative} customPlaceholder="自定义叙事" /><div className="dialog-actions"><button className="secondary-button" onClick={() => onApply({ theme: current.theme, narrative: current.narrative, targetDurationMs: current.targetDurationMs })}>沿用当前设置</button><button className="primary" onClick={apply}><Check />采用AI建议</button></div></section></div>;
}

/**
 * 渲染AI生成的待确认叙事方案及逐段原文证据。
 * @param {{plan: Record<string, unknown>, busy: boolean, onConfirm: () => void, onRegenerate: () => void, onClose: () => void}} props 叙事方案、忙碌状态和操作回调。
 * @returns {JSX.Element} 叙事确认弹窗。
 */
function NarrativePlanDialog({ plan, busy, onConfirm, onRegenerate, onClose }) {
  const isAi = plan.planning_method === "model_narrative";
  const variationLabel = plan.variation_index > 0 ? ` · 备选方案 ${plan.variation_index}` : "";
  const overlapCopy = plan.variation_index > 0 ? ` 与上一版重合 ${Math.round((plan.overlap_ratio ?? 0) * 100)}%。` : "";
  return <div className="modal-backdrop" role="presentation"><section className="narrative-dialog" role="dialog" aria-modal="true" aria-labelledby="narrative-title"><div className="dialog-header"><div><span className={isAi ? "status-chip ready" : "status-chip warning"}><Brain />{isAi ? "AI 叙事方案" : "规则降级方案"}{variationLabel}</span><h2 id="narrative-title">确认叙事后再开始剪辑</h2><p>{isAi ? "AI" : "规则"} 从 {plan.candidate_count} 个完整句候选中选出 {plan.slots?.length ?? 0} 段，预计 {formatSeconds(plan.actual_duration_ms)}。{overlapCopy}{plan.model_call?.elapsed_ms != null ? ` 本次模型调用 ${plan.model_call.elapsed_ms}ms。` : ""}</p></div><button aria-label="关闭叙事方案" disabled={busy} onClick={onClose}><X /></button></div>{plan.fallback_reason && <div className="evidence-warning"><WarningCircle /><span><strong>AI叙事未生效，当前展示规则方案。</strong><br />{plan.fallback_reason}</span></div>}<div className="narrative-slots">{plan.slots?.map((slot, index) => <article key={slot.passage_id}><div className="narrative-order">{index + 1}</div><div><span>{narrativeRoleNames[slot.role] ?? slot.role} · {formatSeconds(slot.duration_ms)}</span><blockquote>{slot.text}</blockquote><p>{slot.reason}</p></div></article>)}</div>{Boolean(plan.missing_roles?.length || plan.reshoot_suggestions?.length) && <div className="narrative-gaps"><strong>素材提示</strong>{plan.missing_roles?.length > 0 && <span>缺少：{plan.missing_roles.map((role) => narrativeRoleNames[role] ?? role).join("、")}</span>}{plan.reshoot_suggestions?.map((item) => <span key={item}>{item}</span>)}</div>}<div className="dialog-actions"><button className="secondary-button" disabled={busy} onClick={onRegenerate}><ArrowsClockwise />生成不同方案</button><button className="primary" disabled={busy} onClick={onConfirm}><Check />确认方案并剪辑</button></div></section></div>;
}

/**
 * 在对话中展示AI解析后的结构化生成需求，并等待用户确认采用。
 * @param {{parsed: Record<string, unknown>, onConfirm: () => void, onEdit: () => void}} props 解析结果和确认、返回修改回调。
 * @returns {JSX.Element} 非阻断式需求确认卡片。
 */
function RequirementConfirmationCard({ parsed, onConfirm, onEdit }) {
  const chips = [
    ...(parsed.key_points ?? []).map((item) => `重点：${item}`),
    ...(parsed.constraints ?? []),
    ...(parsed.exclusions ?? []).map((item) => `排除：${item}`),
  ];
  return <section className="requirement-confirmation" aria-label="AI解析的创作需求">
    <header><span><Brain />AI 已理解需求</span><small>{parsed.model_call?.elapsed_ms != null ? `${parsed.model_call.elapsed_ms}ms` : "等待确认"}</small></header>
    <h3>{parsed.requirement}</h3>
    <div className="requirement-facts"><span><strong>主题</strong>{parsed.theme}</span><span><strong>时长</strong>{formatSeconds(parsed.target_duration_ms)}</span><span><strong>叙事</strong>{parsed.narrative}</span><span><strong>受众</strong>{parsed.audience}</span></div>
    {chips.length > 0 && <div className="requirement-tags">{chips.map((item) => <span key={item}>{item}</span>)}</div>}
    {parsed.assumptions?.length > 0 && <div className="requirement-assumptions"><WarningCircle />AI假设：{parsed.assumptions.join("；")}</div>}
    <footer><button className="secondary-button" onClick={onEdit}>返回修改</button><button className="primary" onClick={onConfirm}><Check />确认并开始创作</button></footer>
  </section>;
}

/**
 * 展示需要改变选段或整体结构的自然语言修改，并等待用户确认重规划。
 * @param {{intent: Record<string, unknown>, onConfirm: () => void, onCancel: () => void}} props AI修改意图和确认、取消回调。
 * @returns {JSX.Element} 对话内重规划确认卡。
 */
function RevisionConfirmationCard({ intent, onConfirm, onCancel }) {
  return <section className="requirement-confirmation revision-confirmation" aria-label="AI解析的视频重规划要求">
    <header><span><ArrowsClockwise />需要重新规划成片</span><small>确认后生成新版叙事</small></header>
    <h3>{intent.summary}</h3>
    <div className="requirement-facts"><span><strong>新版要求</strong>{intent.revised_requirement}</span><span><strong>目标时长</strong>{intent.target_duration_ms ? formatSeconds(intent.target_duration_ms) : "沿用当前"}</span><span><strong>叙事方式</strong>{intent.narrative || "沿用当前"}</span></div>
    <footer><button className="secondary-button" onClick={onCancel}>取消修改</button><button className="primary" onClick={onConfirm}><Check />确认并重新规划</button></footer>
  </section>;
}

/**
 * 渲染SuperAgent单项目真实创作主界面。
 * @returns {JSX.Element} 视频创作桌面主界面。
 */
const executionStages = [
  ["requirement", "理解需求"],
  ["scan", "扫描素材"],
  ["analysis", "自动分析新增素材"],
  ["transcript", "提取文案与字幕"],
  ["narrative", "生成叙事方案"],
  ["selection", "选择完整句并去重"],
  ["render", "生成视频预览"],
];

/**
 * 渲染不会暴露模型私密推理的实时生成执行流。
 * @param {{activePhase: string | null, generating: boolean, completed: boolean, progress: Record<string, unknown>, message: string, startedAt: number | null, onCancel: () => void}} props 当前阶段、任务状态、进度、说明、开始时间和停止回调。
 * @returns {JSX.Element} 对话消息中的任务执行时间线。
 */
function AgentExecution({ activePhase, generating, completed, progress, message, startedAt, onCancel }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (!generating) return undefined;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [generating]);
  const activeIndex = activePhase === "complete"
    ? executionStages.length
    : Math.max(0, executionStages.findIndex(([phase]) => phase === activePhase));
  const elapsedSeconds = startedAt ? Math.max(0, Math.floor((now - startedAt) / 1000)) : 0;
  return <section className="agent-execution" aria-label="视频生成执行进度">
    <header><div><strong>{completed ? "视频生成完成" : generating ? "生成任务执行中" : "等待开始生成"}</strong><span>{generating ? `已耗时 ${Math.floor(elapsedSeconds / 60).toString().padStart(2, "0")}:${(elapsedSeconds % 60).toString().padStart(2, "0")}` : completed ? "所有生成步骤已完成" : "点击下方生成视频后自动分析素材"}</span></div>{generating && <span className="live-dot">实时</span>}</header>
    <div className="execution-list">
      {executionStages.map(([phase, label], index) => {
        const isDone = completed || index < activeIndex;
        const isActive = generating && index === activeIndex;
        return <div className={`execution-item${isDone ? " done" : ""}${isActive ? " active" : ""}`} key={phase}>
          <span className="execution-marker">{isDone ? <Check size={13} weight="bold" /> : isActive ? <span className="pulse-dot" /> : null}</span>
          <div><strong>{label}</strong><small>{isActive ? message : isDone ? "已完成" : "等待中"}</small></div>
          {isActive && progress.total ? <span className="execution-count">{progress.current ?? 0}/{progress.total}</span> : null}
          {isActive && progress.total ? <div className="execution-progress"><span style={{ width: `${Math.min(100, Math.max(0, progress.progress ?? 0))}%` }} /></div> : null}
        </div>;
      })}
    </div>
    {generating && <button className="stop-task" onClick={onCancel}><span />停止生成</button>}
  </section>;
}

/**
 * 渲染宿主持续追加的Agent执行事件，不展示模型私密推理。
 * @param {{events: Array<Record<string, unknown>>, generating: boolean}} props 已去重事件和当前运行状态。
 * @returns {JSX.Element | null} 按到达顺序展示的实时事件流。
 */
function AgentEventStream({ events, generating }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (!generating) return undefined;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [generating]);
  if (!events.length) return null;
  return <section className="agent-event-stream" aria-live="polite" aria-label="Agent实时执行记录">
    <header><strong>Agent 执行记录</strong>{generating && <span className="live-dot">实时</span>}</header>
    <div>{events.map((event) => <article className={`agent-event ${event.status ?? "running"}`} key={event.eventId}>
      <span className="agent-event-marker">{event.status === "completed" ? <Check weight="bold" /> : event.status === "failed" ? <X weight="bold" /> : <span className="pulse-dot" />}</span>
      <div><strong>{event.title}</strong><p>{event.detail}</p><small>{Math.round(getLiveAgentEventElapsedMs(event, now, generating) / 1000)}秒{event.total ? ` · ${event.current ?? 0}/${event.total}` : ""}</small></div>
      {event.progress != null && <span className="agent-event-percent">{Math.round(event.progress)}%</span>}
    </article>)}</div>
  </section>;
}

/**
 * 渲染素材可用性与分析状态标签。
 * @param {{item: Record<string, unknown>}} props 待展示的素材记录。
 * @returns {JSX.Element} 具有明确语义颜色的状态标签。
 */
function MaterialStatusBadge({ item }) {
  if (item.availability === "missing") return <span className="library-status missing">文件丢失</span>;
  if (item.availability === "changed") return <span className="library-status changed">内容已变化</span>;
  if (item.status === "completed" || item.status === "cached") return <span className="library-status ready">已分析</span>;
  if (item.status === "failed") return <span className="library-status failed">分析失败</span>;
  return <span className="library-status pending">待分析</span>;
}

/**
 * 渲染AI创作页的素材库选择抽屉，并维护尚未确认的本次素材篮。
 * @param {{library: Record<string, unknown>, activeProjectId: string | null, selectedMaterialIds: string[], onConfirm: (projectId: string, materialIds: string[]) => void, onAddFolder: () => void, onClose: () => void}} props 素材库、当前目录、已选素材和交互回调。
 * @returns {JSX.Element} 文件夹与视频勾选组成的素材选择抽屉。
 */
function MaterialPickerDrawer({ library, activeProjectId, selectedMaterialIds, onConfirm, onAddFolder, onClose }) {
  const initialFolder = library.folders?.find((item) => item.project_id === activeProjectId && item.availability === "available") ?? library.folders?.find((item) => item.availability === "available") ?? null;
  const [folderId, setFolderId] = useState(initialFolder?.project_id ?? null);
  const [draftIds, setDraftIds] = useState(selectedMaterialIds);
  const [query, setQuery] = useState("");
  const folder = library.folders?.find((item) => item.project_id === folderId) ?? null;
  const selectable = (folder?.videos ?? []).filter((item) => item.availability === "available");
  const visible = (folder?.videos ?? []).filter((item) => item.relative_path.toLowerCase().includes(query.trim().toLowerCase()));
  /** 切换来源文件夹时清空跨目录选择，保证当前项目素材边界清晰。 */
  const chooseFolder = (projectId) => { setFolderId(projectId); setDraftIds([]); setQuery(""); };
  /** 切换单个可用素材是否进入本次创作素材篮。 */
  const toggleMaterial = (materialId) => setDraftIds((current) => current.includes(materialId) ? current.filter((id) => id !== materialId) : [...current, materialId]);
  return <div className="material-picker-backdrop" role="presentation" onMouseDown={onClose}><section className="material-picker" role="dialog" aria-modal="true" aria-labelledby="material-picker-title" onMouseDown={(event) => event.stopPropagation()}>
    <header><div><h2 id="material-picker-title">选择本次创作素材</h2><p>从一个来源文件夹中挑选视频；未分析素材会在生成时自动处理。</p></div><button aria-label="关闭素材选择" onClick={onClose}><X /></button></header>
    <div className="material-picker-body"><aside><div className="picker-folder-title"><strong>来源文件夹</strong><button onClick={onAddFolder}><Plus />添加</button></div>{library.folders?.map((item) => <button className={item.project_id === folderId ? "active" : ""} disabled={item.availability !== "available"} key={item.project_id} onClick={() => chooseFolder(item.project_id)}><FolderOpen weight={item.project_id === folderId ? "fill" : "regular"} /><span><strong>{item.name}</strong><small>{item.summary?.total ?? 0} 个视频{item.availability === "missing" ? " · 路径失效" : ""}</small></span>{item.availability === "missing" && <WarningCircle />}</button>)}</aside>
      <section><div className="picker-tools"><label><MagnifyingGlass /><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="搜索当前文件夹" /></label><button onClick={() => setDraftIds(draftIds.length === selectable.length ? [] : selectable.map((item) => item.material_id))}>{draftIds.length === selectable.length && selectable.length ? "取消全选" : "选择全部可用素材"}</button></div><div className="picker-video-list">{visible.map((item) => { const disabled = item.availability !== "available"; const checked = draftIds.includes(item.material_id); return <button className={checked ? "selected" : ""} disabled={disabled} key={item.material_id} onClick={() => toggleMaterial(item.material_id)}><span className="picker-check">{checked && <Check weight="bold" />}</span><span className="picker-video-icon"><VideoCamera /></span><span><strong>{item.relative_path}</strong><small>{formatSeconds(item.duration_ms)} · {item.sentence_or_span_count ?? 0} 条逐句文本</small></span><MaterialStatusBadge item={item} /></button>; })}{!visible.length && <div className="picker-empty"><VideoCamera /><strong>当前文件夹没有匹配的视频</strong></div>}</div></section>
    </div>
    <footer><span>已选择 <strong>{draftIds.length}</strong> 个素材{folder ? ` · ${folder.name}` : ""}</span><div><button className="secondary-button" onClick={onClose}>取消</button><button className="primary" disabled={!folder || !draftIds.length} onClick={() => onConfirm(folder.project_id, draftIds)}><Check />使用这 {draftIds.length} 个素材</button></div></footer>
  </section></div>;
}

/**
 * 渲染对话优先的AI视频创作页。
 * @param {Record<string, unknown>} props 创作状态、表单值和交互回调。
 * @returns {JSX.Element} 固定输入区与独立消息滚动区组成的创作页面。
 */
function AgentCreationPage(props) {
  const {
    modelSettings, prompt, setPrompt, theme, setTheme, duration, setDuration,
    narrative, setNarrative, creativeConstraints, setCreativeConstraints,
    materials, materialSummary, workflowMessage, materialProgress, generating,
    edit, previewUrl, activePhase, workflowStartedAt, error, setError,
    completingRequirements, analysisReady, onNavigate, onChooseMaterials,
    onGenerate, onOptimize, library, activeProjectId, selectedMaterialIds,
    onConfirmMaterials, parsedRequirement, onConfirmParsedRequirement, agentEvents,
    pendingReplan, onConfirmReplan, onCancelReplan,
    onDiscardParsedRequirement,
  } = props;
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [requirementDraft, setRequirementDraft] = useState(null);
  const [materialPickerOpen, setMaterialPickerOpen] = useState(false);
  /** 根据当前快捷选项生成描述；已有文案时等待用户确认应用方式。 */
  const generateRequirementDraft = () => {
    try {
      const generated = buildRequirementDescription({ theme, duration, narrative });
      if (!prompt.trim()) {
        setPrompt(generated);
        return;
      }
      setRequirementDraft(generated);
    } catch (draftError) {
      setError(draftError.message);
    }
  };
  /** 按用户选择替换或追加快捷描述，并关闭确认弹窗。 */
  const applyRequirementDraft = (mode) => {
    try {
      setPrompt(applyRequirementDescription(prompt, requirementDraft, mode));
      setRequirementDraft(null);
    } catch (draftError) {
      setError(draftError.message);
    }
  };
  return <section className="agent-page">
    <header className="agent-header"><div className="agent-title"><h1>AI 视频创作 Agent</h1><button className={modelSettings.model_ready ? "model-badge ready" : "model-badge"} onClick={() => onNavigate("settings")}><span />{modelSettings.model_ready ? "模型已就绪" : "未配置AI模型"}</button></div><button className="outline-action" onClick={() => onNavigate("materials")}><FolderOpen />打开素材库</button></header>
    <div className="conversation-scroll">
      {error && <div className="error-banner" role="alert"><WarningCircle size={20} /><span>{error}</span><button aria-label="关闭错误提示" onClick={() => setError("")}><X /></button></div>}
      {workflowStartedAt && <div className="user-message"><span>{prompt || `制作一个${duration}秒的${theme}主题视频`}</span><User size={22} /></div>}
      <div className="agent-message"><span className="agent-avatar">SA</span><div className="agent-message-body"><div className="agent-name">SuperAgent <time>{workflowStartedAt ? new Date(workflowStartedAt).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" }) : ""}</time></div><p>{workflowStartedAt ? parsedRequirement ? "我已经把你的描述整理成可执行要求，确认后再开始处理素材。" : edit ? "我会理解你的修改要求，只调整需要变化的部分。" : "好的，我会先理解需求，再自动处理素材并生成视频。" : "选择素材并描述你希望生成的视频。开始后，我会在这里实时汇报扫描、分析、叙事和生成进度。"}</p>{agentEvents.length ? <AgentEventStream events={agentEvents} generating={generating} /> : <AgentExecution activePhase={activePhase} generating={generating} completed={Boolean(edit) && !generating} progress={materialProgress} message={workflowMessage} startedAt={workflowStartedAt} onCancel={onGenerate} />}{parsedRequirement && !generating && !edit ? <RequirementConfirmationCard parsed={parsedRequirement} onConfirm={onConfirmParsedRequirement} onEdit={onDiscardParsedRequirement} /> : null}{pendingReplan && !generating ? <RevisionConfirmationCard intent={pendingReplan} onConfirm={onConfirmReplan} onCancel={onCancelReplan} /> : null}{edit && !generating ? <div className="generation-result"><div><Check weight="bold" /><span><strong>视频预览已生成</strong><small>{getVideoClips(edit).length} 个完整句片段 · {getSubtitleClips(edit).length} 条字幕</small></span></div><button onClick={() => onNavigate("materials")}>查看并编辑<ArrowRight /></button>{previewUrl && <video src={previewUrl} controls preload="metadata" />}</div> : null}</div></div>
    </div>
    <footer className="agent-composer"><div className="project-line"><span>当前项目 · {materials[0]?.name ?? "尚未选择素材"} · {analysisReady ? "分析已就绪" : materials.length ? "生成时自动分析" : "0 个素材目录"}</span><div className="project-line-actions"><button disabled={generating} onClick={generateRequirementDraft}><MagicWand />根据设置生成描述</button><button onClick={() => setSettingsOpen((value) => !value)}>{settingsOpen ? "收起创作设置" : "创作设置"}</button></div></div>{settingsOpen && <div className="composer-options"><ChoiceGroup label="主题" values={["招聘", "团队氛围", "员工故事", "服务专业"]} value={theme} onChange={setTheme} customPlaceholder="自定义主题" /><DurationChoiceGroup value={duration} onChange={setDuration} /><ChoiceGroup label="叙事" values={["故事叙述", "观点递进", "问题—解决", "痛点—价值", "案例证明", "前后对比", "清单讲解", "故事弧线"]} value={narrative} onChange={setNarrative} customPlaceholder="自定义叙事" /></div>}
      <textarea value={prompt} maxLength={1000} disabled={generating} placeholder={edit ? "告诉 Agent 想怎么修改当前成片，例如：删掉第二段，把整体压到25秒" : "例如：用招聘素材剪一条20秒、有完整叙事的视频"} onChange={(event) => setPrompt(event.target.value)} aria-label={edit ? "当前成片修改要求" : "视频创作需求"} />
      {creativeConstraints.length > 0 && <div className="composer-constraints"><strong>AI约束</strong>{creativeConstraints.map((item) => <span key={item}>{item}</span>)}<button onClick={() => setCreativeConstraints([])}>清除</button></div>}
      <div className="composer-actions"><button className="attach-material" disabled={generating} onClick={() => setMaterialPickerOpen(true)}><FolderOpen />{selectedMaterialIds.length ? `已选 ${selectedMaterialIds.length} 个素材` : "选择素材"}</button><button className="optimize-action" disabled={completingRequirements || !analysisReady || generating || Boolean(edit)} onClick={onOptimize} title={edit ? "修改当前成片请直接输入自然语言" : analysisReady ? "基于真实字幕补全需求" : "首次生成完成分析后可用"}><MagicWand />{completingRequirements ? "AI补全中" : "智能补全约束"}</button><span>{materialSummary}</span><button className={generating ? "generate-action stopping" : "generate-action"} onClick={onGenerate}>{generating ? <Pause weight="fill" /> : <Play weight="fill" />}{generating ? "停止生成" : edit ? "发送修改" : "生成视频"}</button></div>
    </footer>{requirementDraft && <RequirementDraftDialog current={prompt} generated={requirementDraft} onApply={applyRequirementDraft} onClose={() => setRequirementDraft(null)} />}{materialPickerOpen && <MaterialPickerDrawer library={library} activeProjectId={activeProjectId} selectedMaterialIds={selectedMaterialIds} onAddFolder={onChooseMaterials} onClose={() => setMaterialPickerOpen(false)} onConfirm={(projectId, materialIds) => { onConfirmMaterials(projectId, materialIds); setMaterialPickerOpen(false); }} />}
  </section>;
}

/**
 * 渲染单句人工转录校正控件。
 * @param {{span: Record<string, unknown>, busy: boolean, onSave: (span: Record<string, unknown>, correctedText: string | null, preference: string) => void}} props 句子、保存状态和提交回调。
 * @returns {JSX.Element} 可编辑文案、选用偏好及恢复操作。
 */
function TranscriptSpanRow({ span, busy, onSave }) {
  const [text, setText] = useState(span.text);
  const [preference, setPreference] = useState(span.selection_preference ?? "normal");
  useEffect(() => { setText(span.text); setPreference(span.selection_preference ?? "normal"); }, [span]);
  const changed = text.trim() !== span.text || preference !== (span.selection_preference ?? "normal");
  /** 保存当前句子的校正文案和选段偏好。 */
  const save = () => onSave(span, text.trim() === span.original_text ? null : text.trim(), preference);
  /** 恢复自动识别原文并保留当前选段偏好。 */
  const restore = () => { setText(span.original_text); onSave(span, null, preference); };
  return <article className={`transcript-row${span.manually_corrected ? " corrected" : ""}`}><div className="transcript-time">{formatSeconds(span.start_ms)}–{formatSeconds(span.end_ms)}</div><div className="transcript-edit"><textarea value={text} maxLength={500} disabled={busy} onChange={(event) => setText(event.target.value)} aria-label={`${formatSeconds(span.start_ms)}开始的转录文案`} />{text.trim() !== span.original_text && <small><WarningCircle />当前文案与自动识别原文不同，请确认字幕与原声一致。</small>}<div><span>{span.manually_corrected ? "已人工校正" : "自动识别"}</span><button disabled={busy || !span.manually_corrected} onClick={restore}>恢复原文</button></div></div><label>选用偏好<select value={preference} disabled={busy} onChange={(event) => setPreference(event.target.value)}><option value="normal">允许使用</option><option value="preferred">优先使用</option><option value="excluded">禁止使用</option></select></label><button className="save-transcript" disabled={busy || !changed || !text.trim()} onClick={save}><FloppyDisk />保存</button></article>;
}

/**
 * 渲染素材检查、转录校正和成片片段编辑工作区。
 * @param {{analysisStatus: Record<string, unknown> | null, materials: Array<Record<string, unknown>>, transcripts: Record<string, unknown>, transcriptBusy: boolean, transcriptMessage: string, edit: Record<string, unknown> | null, previewUrl: string, generating: boolean, analyzingMaterials: boolean, materialProgress: Record<string, unknown>, workflowMessage: string, importing: boolean, jianyingProjectName: string, error: string, onDismissError: () => void, onJianyingProjectNameChange: (value: string) => void, onNavigate: (page: string) => void, onChooseMaterials: () => void, onAnalyzeMaterials: () => void, onRevise: (reason: string, operation: Record<string, unknown>) => void, onUpdateTranscript: (materialId: string, spanIndex: number, correctedText: string | null, selectionPreference: string) => void, onImportJianying: () => void}} props 素材目录、分析进度、转录、预览、剪辑状态、错误信息及操作回调。
 * @returns {JSX.Element} 三页签素材工作区。
 */
function MaterialWorkspacePage({ library, activeProjectId, analysisStatus, materials, transcripts, transcriptBusy, transcriptMessage, edit, previewUrl, generating, analyzingMaterials, materialProgress, workflowMessage, importing, jianyingProjectName, error, onDismissError, onJianyingProjectNameChange, onNavigate, onChooseMaterials, onActivateFolder, onRelinkFolder, onAnalyzeMaterials, onRevise, onUpdateTranscript, onImportJianying }) {
  const [tab, setTab] = useState("materials");
  const [filter, setFilter] = useState("all");
  const [query, setQuery] = useState("");
  const [selectedId, setSelectedId] = useState(null);
  const [folderView, setFolderView] = useState(activeProjectId ?? "all");
  const folders = library?.folders ?? [];
  const statusById = new Map((analysisStatus?.materials ?? []).map((item) => [item.material_id, item]));
  const sourceItems = folderView === "all" ? folders.flatMap((folder) => folder.videos.map((item) => ({ ...item, project_id: folder.project_id, folder_name: folder.name, folder_availability: folder.availability }))) : (folders.find((folder) => folder.project_id === folderView)?.videos ?? []).map((item) => ({ ...item, project_id: folderView, folder_name: folders.find((folder) => folder.project_id === folderView)?.name }));
  const items = sourceItems.map((item) => item.project_id === activeProjectId ? { ...item, ...(statusById.get(item.material_id) ?? {}) } : item);
  const selected = items.find((item) => item.material_id === selectedId) ?? items[0] ?? null;
  const selectedTranscript = transcripts?.materials?.find((item) => item.material_id === selected?.material_id) ?? null;
  const visibleItems = items.filter((item) => (filter === "all" || (filter === "missing" ? item.availability === "missing" : item.status === filter)) && item.relative_path.toLowerCase().includes(query.trim().toLowerCase()));
  const progress = Number.isFinite(materialProgress?.progress) ? materialProgress.progress : 0;
  const analysisButtonLabel = analyzingMaterials ? "停止分析" : items.length > 0 && analysisStatus?.summary?.completed === items.length ? "检查新增素材" : "分析素材";
  useEffect(() => { if (activeProjectId && folderView !== "all") setFolderView(activeProjectId); }, [activeProjectId]);
  useEffect(() => { if (!items.some((item) => item.material_id === selectedId)) setSelectedId(items[0]?.material_id ?? null); }, [items, selectedId]);
  /** 选择素材库目录；可用目录同时激活为当前分析和创作目录。 */
  const chooseFolder = (folder) => { setFolderView(folder?.project_id ?? "all"); setSelectedId(null); if (folder?.availability === "available" && folder.project_id !== activeProjectId) onActivateFolder(folder.project_id); };
  return <section className="material-workspace-page"><div className="material-workspace-top"><header className="material-workspace-header"><div><h1>素材库</h1><p>按来源文件夹管理所有分析过的视频和逐句文案</p></div><div><button className="outline-action" disabled={analyzingMaterials} onClick={onChooseMaterials}><Plus />添加素材文件夹</button><button className={analyzingMaterials ? "workspace-analyze-action stopping" : "workspace-analyze-action"} disabled={!materials.length || generating || folderView !== activeProjectId} onClick={onAnalyzeMaterials}>{analyzingMaterials ? <Pause weight="fill" /> : <ArrowsClockwise />}{analysisButtonLabel}</button></div></header>{error && <div className="error-banner" role="alert"><WarningCircle size={20} /><span>{error}</span><button aria-label="关闭错误提示" onClick={onDismissError}><X /></button></div>}{materials.length > 0 && <div className="selected-material-directory" role="status"><FolderOpen size={22} /><span><strong>当前创作目录：{materials[0].name}</strong><small>该目录可预览、分析并加入本次创作素材篮。</small></span><Check weight="bold" /></div>}{analyzingMaterials && <div className="workspace-analysis-progress" role="status" aria-live="polite"><div><strong>{materialProgress?.phase === "scan" ? "正在扫描素材" : "正在分析素材"}</strong><span>{materialProgress?.current ?? 0}/{materialProgress?.total ?? "—"} · {progress}%</span></div><div className="workspace-progress-track"><span style={{ width: `${Math.max(0, Math.min(100, progress))}%` }} /></div><p>{workflowMessage || "正在准备素材分析"}</p></div>}</div><nav className="workspace-tabs" aria-label="素材库页签">{[["materials", `全部素材（${library?.summary?.videos ?? 0}）`], ["transcript", "转录文案"], ["result", "成片与片段"]].map(([id, label]) => <button className={tab === id ? "active" : ""} key={id} onClick={() => setTab(id)}>{label}</button>)}</nav>
    {tab === "materials" && <div className="materials-layout"><aside className="library-folders"><header><strong>来源文件夹</strong><span>{folders.length}</span></header><button className={folderView === "all" ? "active" : ""} onClick={() => chooseFolder(null)}><FolderOpen /><span><strong>全部素材</strong><small>{library?.summary?.videos ?? 0} 个视频</small></span></button>{folders.map((folder) => <button className={folderView === folder.project_id ? "active" : ""} key={folder.project_id} onClick={() => chooseFolder(folder)}><FolderOpen weight={folderView === folder.project_id ? "fill" : "regular"} /><span><strong>{folder.name}</strong><small>{folder.summary?.total ?? 0} 个视频{folder.availability === "missing" ? " · 路径失效" : folder.project_id === activeProjectId ? " · 当前" : ""}</small></span>{folder.availability === "missing" && <WarningCircle />}</button>)}<button className="add-library-folder" onClick={onChooseMaterials}><Plus />添加文件夹</button></aside><section className="material-browser"><div className="material-tools"><label><MagnifyingGlass /><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="搜索素材文件名" /></label><div>{[["all", "全部"], ["completed", "已分析"], ["needs_analysis", "待分析"], ["failed", "失败"], ["missing", "异常"]].map(([id, label]) => <button className={filter === id ? "active" : ""} key={id} onClick={() => setFilter(id)}>{label}</button>)}</div></div><div className="material-table"><div className="material-table-head"><span>文件名</span><span>时长</span><span>状态</span></div>{visibleItems.length ? visibleItems.map((item) => <button className={selected?.material_id === item.material_id ? "material-table-row selected" : "material-table-row"} key={`${item.project_id}-${item.material_id}`} onClick={() => { setSelectedId(item.material_id); if (item.folder_availability === "available" && item.project_id !== activeProjectId) onActivateFolder(item.project_id); }}><span className="material-thumb"><VideoCamera /></span><span><strong>{item.relative_path}</strong><small>{folderView === "all" ? `${item.folder_name} · ` : ""}{item.sentence_or_span_count ?? 0} 条逐句文本{item.cache_hit ? " · 缓存复用" : ""}</small></span><span>{formatSeconds(item.duration_ms)}</span><MaterialStatusBadge item={item} /></button>) : <div className="workspace-empty"><FolderOpen /><strong>没有匹配的素材</strong><span>{folders.length ? "可以切换文件夹或调整筛选条件。" : "点击右上角添加一个素材文件夹。"}</span></div>}</div></section><aside className="material-detail">{selected ? <>{selected.availability === "available" && selected.project_id === activeProjectId && globalThis.window?.chrome?.webview ? <video className="material-video" src={materialMediaUrl(selected.relative_path)} controls preload="metadata">当前系统无法播放原素材。</video> : <div className="detail-placeholder"><WarningCircle /><strong>{selected.availability === "missing" ? "原视频文件已找不到" : selected.project_id !== activeProjectId ? "激活该文件夹后可以预览" : "桌面版中可播放原视频"}</strong><span>{selected.availability === "missing" ? "分析文案仍然保留，可重新定位原目录。" : selected.project_id !== activeProjectId ? "素材库会切换当前创作目录并加载播放器。" : "浏览器预览不读取本机文件；WPF 中会显示真实播放器。"}</span>{selected.availability === "missing" && <button className="relink-action" onClick={() => onRelinkFolder(selected.project_id)}>重新定位文件夹</button>}</div>}<section><h3>素材信息</h3><dl><div><dt>来源</dt><dd>{selected.folder_name ?? materials[0]?.name ?? "当前目录"}</dd></div><div><dt>时长</dt><dd>{formatSeconds(selected.duration_ms)}</dd></div><div><dt>文件状态</dt><dd>{selected.availability === "missing" ? "文件丢失" : selected.availability === "changed" ? "内容已变化" : "可用"}</dd></div><div><dt>逐句文本</dt><dd>{selected.sentence_or_span_count ?? 0} 条</dd></div></dl></section><section className="transcript-preview"><h3>逐句转录</h3><p>{selectedTranscript?.spans?.[0]?.text ?? "当前素材还没有可靠逐句转录。"}</p><button disabled={selected.project_id !== activeProjectId} onClick={() => setTab("transcript")}>打开转录文案<ArrowRight /></button></section></> : <div className="workspace-empty"><VideoCamera /><strong>选择一个素材查看详情</strong></div>}</aside></div>}
    {tab === "transcript" && <div className="transcript-workspace"><aside><h3>选择素材</h3>{items.map((item) => <button className={selected?.material_id === item.material_id ? "active" : ""} key={item.material_id} onClick={() => setSelectedId(item.material_id)}><ClosedCaptioning /><span><strong>{item.relative_path}</strong><small>{item.sentence_or_span_count} 条逐句文本</small></span></button>)}</aside><section>{selectedTranscript ? <><header><div><h2>{selectedTranscript.relative_path}</h2><p>修改文字不会改变原视频声音和该句时间范围。</p></div>{transcriptMessage && <span>{transcriptMessage}</span>}</header><video src={materialMediaUrl(selectedTranscript.relative_path)} controls preload="metadata">当前系统无法播放原素材。</video><div className="transcript-list">{selectedTranscript.spans.map((span) => <TranscriptSpanRow key={span.span_index} span={span} busy={transcriptBusy} onSave={(current, correctedText, preference) => onUpdateTranscript(selectedTranscript.material_id, current.span_index, correctedText, preference)} />)}</div></> : <div className="workspace-placeholder"><ClosedCaptioning /><h2>没有可靠逐句转录</h2><p>返回 AI 创作并生成一次视频，系统会自动分析未处理素材。</p></div>}</section></div>}
    {tab === "result" && <div className="result-workspace"><section><VideoPreview previewUrl={previewUrl} subtitleCount={getSubtitleClips(edit).length} /></section><ClipEditor edit={edit} busy={generating || importing} onRevise={onRevise} />{edit ? <div className="jianying-import-bar"><label>剪映 10.7 目标草稿<input value={jianyingProjectName} maxLength={80} disabled={importing} onChange={(event) => onJianyingProjectNameChange(event.target.value)} placeholder="请输入当前已打开的草稿名称" /></label><button disabled={importing || generating} onClick={onImportJianying}><VideoCamera />{importing ? "正在导入剪映" : "通过 UI 自动化导入剪映"}</button></div> : <div className="workspace-placeholder"><VideoCamera /><h2>尚未生成成片</h2><p>返回 AI 创作并点击“生成视频”，完成后可在这里裁剪、移动或删除片段。</p></div>}</div>}
    <footer className="workspace-status"><span>{items.length} 个素材 · {items.filter((item) => item.status === "completed" || item.status === "cached").length} 已分析 · {items.filter((item) => item.status === "needs_analysis").length} 待分析 · {items.filter((item) => item.availability === "missing" || item.status === "failed").length} 异常</span><button onClick={() => onNavigate("create")}>返回 AI 创作并生成<ArrowRight /></button></footer>
  </section>;
}

export function App() {
  const [activeNav, setActiveNav] = useState("create");
  const [prompt, setPrompt] = useState(initialPrompt);
  const [theme, setTheme] = useState("招聘");
  const [duration, setDuration] = useState("20");
  const [narrative, setNarrative] = useState("故事叙述");
  const [stage, setStage] = useState(0);
  const [generating, setGenerating] = useState(false);
  const [analyzingMaterials, setAnalyzingMaterials] = useState(false);
  const [importing, setImporting] = useState(false);
  const [jianyingProjectName, setJianyingProjectName] = useState("SuperAgent演示项目");
  const [workflowMessage, setWorkflowMessage] = useState("");
  const [activePhase, setActivePhase] = useState(null);
  const [workflowStartedAt, setWorkflowStartedAt] = useState(null);
  const [error, setError] = useState("");
  const [report, setReport] = useState(null);
  const [analysisStatus, setAnalysisStatus] = useState(null);
  const [analysisReady, setAnalysisReady] = useState(false);
  const [transcripts, setTranscripts] = useState({ materials: [] });
  const [transcriptBusy, setTranscriptBusy] = useState(false);
  const [transcriptMessage, setTranscriptMessage] = useState("");
  const [edit, setEdit] = useState(null);
  const [previewUrl, setPreviewUrl] = useState("");
  const [evidenceOpen, setEvidenceOpen] = useState(false);
  const [narrativePlan, setNarrativePlan] = useState(null);
  const [narrativePlanOpen, setNarrativePlanOpen] = useState(false);
  const [completingRequirements, setCompletingRequirements] = useState(false);
  const [requirementCompletion, setRequirementCompletion] = useState(null);
  const [creativeConstraints, setCreativeConstraints] = useState([]);
  const [parsedRequirement, setParsedRequirement] = useState(null);
  const [agentEvents, setAgentEvents] = useState([]);
  const [pendingReplan, setPendingReplan] = useState(null);
  const [creationSuggestion, setCreationSuggestion] = useState(null);
  const [creationSettingsConfirmed, setCreationSettingsConfirmed] = useState(false);
  const [materialProgress, setMaterialProgress] = useState({ progress: null, current: null, total: null, phase: null });
  const [materialLibrary, setMaterialLibrary] = useState(browserDemoLibrary);
  const [activeProjectId, setActiveProjectId] = useState(browserDemoLibrary.folders?.[0]?.project_id ?? null);
  const [selectedMaterialIds, setSelectedMaterialIds] = useState([]);
  const [materials, setMaterials] = useState(browserDemoLibrary.folders?.[0] ? [{ name: browserDemoLibrary.folders[0].name, path: browserDemoLibrary.folders[0].path, countText: `${browserDemoLibrary.folders[0].summary.total} 个视频` }] : []);
  const [modelSettings, setModelSettings] = useState(defaultModelSettings);
  const [modelApiKey, setModelApiKey] = useState("");
  const [settingsBusy, setSettingsBusy] = useState(false);
  const [settingsMessage, setSettingsMessage] = useState("");
  const [settingsError, setSettingsError] = useState("");
  const materialSummary = selectedMaterialIds.length ? `${selectedMaterialIds.length} 个本次创作素材` : materials.length ? "使用当前目录全部可用素材" : "尚未选择";
  const subtitleCount = getSubtitleClips(edit).length;

  useEffect(() => {
    const webview = window.chrome?.webview;
    if (!webview) return undefined;
    /**
     * 接收WPF返回的素材、任务、预览和错误消息。
     * @param {{data?: Record<string, unknown>}} event WebView2宿主消息事件。
     * @returns {void}
     */
    const handleHostMessage = (event) => {
      const data = event.data ?? {};
      if (data.type === "materials-selection-started") {
        setError(""); setWorkflowMessage(`正在授权素材目录：${data.name ?? "已选择目录"}`);
      } else if (data.type === "materials-selected") {
        setMaterials([{ name: data.name, path: data.path, countText: "等待扫描" }]);
        setActiveProjectId(data.projectId ?? null); setSelectedMaterialIds([]); setGenerating(false); setAnalyzingMaterials(false); setAnalysisStatus(null); setAnalysisReady(false); setTranscripts({ materials: [] }); setCreationSettingsConfirmed(false); setReport(null); setEdit(null); setNarrativePlan(null); setCreationSuggestion(null); setPreviewUrl(""); setStage(0); setActivePhase(null); setWorkflowStartedAt(null); setError(""); setWorkflowMessage("素材已加入素材库，可直接分析，也可生成时自动分析"); setMaterialProgress({ progress: null, current: null, total: null, phase: null });
      } else if (data.type === "material-library-loaded") {
        setMaterialLibrary(data.library ?? emptyMaterialLibrary); setActiveProjectId((current) => data.activeProjectId ?? current);
      } else if (data.type === "material-folder-activated") {
        setMaterials([{ name: data.name, path: data.path, countText: "正在读取分析状态" }]); setActiveProjectId(data.projectId); setAnalysisStatus(null); setAnalysisReady(false); setTranscripts({ materials: [] }); setEdit(null); setPreviewUrl(""); setError(""); setWorkflowMessage(data.message ?? `已切换到素材目录：${data.name}`);
      } else if (data.type === "workflow-status") {
        const workspaceAnalysis = data.context === "material-workspace";
        if (workspaceAnalysis) setAnalyzingMaterials(data.status === "running" || data.status === "queued"); else { setGenerating(data.stage < 4); setImporting(data.stage === 4); setStage(data.stage); setActivePhase((value) => data.phase ?? value); setWorkflowStartedAt((value) => value ?? Date.now()); }
        setWorkflowMessage(data.message); setError(""); if (data.stage <= 1) { setMaterialProgress({ progress: data.progress, current: data.current, total: data.total, phase: data.phase }); setMaterials((items) => items.map((item) => ({ ...item, countText: data.total ? `${data.current ?? 0}/${data.total} ${data.phase === "analysis" ? "分析中" : "扫描中"}` : data.message?.includes("分析") ? "正在分析" : "正在扫描" }))); }
      } else if (data.type === "agent-event") {
        setAgentEvents((current) => current.some((item) => item.eventId === data.eventId) ? current : [...current, data]);
      } else if (data.type === "materials-scanned") {
        const ready = data.status?.summary?.total > 0 && data.status.summary.completed === data.status.summary.total;
        setGenerating(false); setStage(ready ? 1 : 0); setAnalysisStatus(data.status); setAnalysisReady(ready); setWorkflowMessage(ready ? "扫描完成，已复用当前项目分析" : `扫描完成：${data.status?.summary?.needs_analysis ?? 0} 个待分析，${data.status?.summary?.cached ?? 0} 个可复用`); setMaterialProgress({ progress: 100, current: data.status?.summary?.total, total: data.status?.summary?.total, phase: "scan" }); setMaterials((items) => items.map((item) => ({ ...item, countText: `${data.status?.summary?.total ?? 0} 个视频` })));
      } else if (data.type === "material-analysis-ready") {
        const ready = data.status?.summary?.total > 0 && data.status.summary.completed === data.status.summary.total;
        setGenerating(false); setAnalyzingMaterials(false); setStage(1); setReport(data.report); setAnalysisStatus(data.status); setAnalysisReady(ready); setCreationSettingsConfirmed(false); setWorkflowMessage(ready ? `素材分析完成：新分析 ${data.report?.analyzed ?? 0} 个，缓存复用 ${data.report?.reused ?? 0} 个` : `素材分析未全部完成：${data.status?.summary?.failed ?? 0} 个失败，${data.status?.summary?.partial ?? 0} 个部分完成`); setMaterialProgress({ progress: 100, current: data.status?.summary?.total, total: data.status?.summary?.total, phase: "analysis" }); setMaterials((items) => items.map((item) => ({ ...item, countText: `${data.status?.summary?.total ?? 0} 个视频` })));
      } else if (data.type === "requirements-completed") {
        setCompletingRequirements(false); setRequirementCompletion({ original: data.original, proposed: data.proposed, materialBasis: data.materialBasis }); setWorkflowMessage(`AI已基于 ${data.materialBasis?.sourceCandidateCount ?? 0} 个真实字幕候选补全需求`); setError("");
      } else if (data.type === "requirements-completion-failed") {
        setCompletingRequirements(false); setError(data.message);
      } else if (data.type === "generation-requirement-parsed") {
        setGenerating(false); setActivePhase("requirement"); setParsedRequirement(data.parsed); setWorkflowMessage("AI已解析创作需求，等待确认"); setError("");
      } else if (data.type === "generation-requirement-parse-failed") {
        setGenerating(false); setParsedRequirement(null); setError(data.message); setWorkflowMessage("需求解析失败");
      } else if (data.type === "creation-suggestions-ready") {
        setGenerating(false); setStage(2); setWorkflowMessage("AI已基于真实字幕生成创作建议，等待确认"); setReport(data.report); setCreationSuggestion(data.suggestion); setCreationSettingsConfirmed(false); if (data.report) setMaterials((items) => items.map((item) => ({ ...item, countText: `${data.report.total} 个视频` })));
      } else if (data.type === "creation-suggestions-unavailable") {
        setWorkflowMessage(data.message); if (data.report) { setReport(data.report); setMaterials((items) => items.map((item) => ({ ...item, countText: `${data.report.total} 个视频` }))); }
      } else if (data.type === "narrative-plan-ready") {
        setGenerating(false); setImporting(false); setCreationSuggestion(null); setStage(2); setWorkflowMessage(data.plan?.planning_method === "model_narrative" ? "AI叙事方案已生成，等待确认" : "AI未生效，当前为规则降级方案"); if (data.report) { setReport(data.report); setMaterials((items) => items.map((item) => ({ ...item, countText: `${data.report.total} 个视频` }))); } setNarrativePlan(data.plan); setNarrativePlanOpen(true); setError("");
      } else if (data.type === "generation-completed") {
        setGenerating(false); setImporting(false); setStage(3); setActivePhase("complete"); setWorkflowMessage("真实预览已生成"); setPrompt(""); setPendingReplan(null); if (data.report) setReport(data.report); if (data.status) { setAnalysisStatus(data.status); setAnalysisReady(data.status.summary?.total > 0 && data.status.summary.completed === data.status.summary.total); } setEdit(data.edit); setNarrativePlan(data.plan ?? null); setNarrativePlanOpen(false); setPreviewUrl(data.previewUrl); if (data.report) setMaterials((items) => items.map((item) => ({ ...item, countText: `${data.report.total} 个视频` })));
      } else if (data.type === "revision-completed") {
        setGenerating(false); setImporting(false); setStage(3); setPrompt(""); setWorkflowMessage("片段修订完成，预览已更新"); setEdit(data.edit); setPreviewUrl(data.previewUrl); setError("");
      } else if (data.type === "edit-revision-intent-ready") {
        if (data.intent?.action === "revise") { setWorkflowMessage(data.intent.summary); postHostMessage("revise-edit", { editId: data.editId, reason: data.instruction, operations: data.intent.operations }); }
        else { setGenerating(false); setPendingReplan(data.intent); setWorkflowMessage("AI已整理整体修改方案，等待确认"); }
      } else if (data.type === "jianying-import-completed") {
        setGenerating(false); setImporting(false); setStage(4); setWorkflowMessage(`${data.message}：${data.projectName}`); setError("");
      } else if (data.type === "jianying-import-cancelled") {
        setGenerating(false); setImporting(false); setWorkflowMessage(data.message);
      } else if (data.type === "jianying-import-failed") {
        setGenerating(false); setImporting(false); setError(data.message); setWorkflowMessage("");
      } else if (data.type === "workflow-failed" || data.type === "bridge-unavailable") {
        setGenerating(false); setAnalyzingMaterials(false); setImporting(false); setCompletingRequirements(false); setCreationSuggestion(null); setError(data.message); setWorkflowMessage(data.message);
      } else if (data.type === "workflow-cancelled") {
        setGenerating(false); setAnalyzingMaterials(false); setImporting(false); setWorkflowMessage(data.message);
      } else if (data.type === "material-workspace-loaded") {
        if (data.status) { setAnalysisStatus(data.status); setAnalysisReady(data.status.summary?.total > 0 && data.status.summary.completed === data.status.summary.total); } setTranscripts(data.transcripts ?? { materials: [] }); setTranscriptBusy(false); setTranscriptMessage("");
      } else if (data.type === "transcript-span-updated") {
        setTranscriptBusy(false); setTranscriptMessage(data.message ?? "人工校正已保存"); setTranscripts((current) => ({ ...current, materials: current.materials.map((material) => material.material_id !== data.span.material_id ? material : { ...material, spans: material.spans.map((span) => span.span_index === data.span.span_index ? data.span : span) }) }));
      } else if (data.type === "transcript-span-update-failed") {
        setTranscriptBusy(false); setTranscriptMessage(""); setError(data.message);
      } else if (data.type === "model-settings-loaded" || data.type === "model-settings-saved") {
        setModelSettings({ ...defaultModelSettings, ...data.settings }); setModelApiKey(""); setSettingsBusy(false); setSettingsError(""); setSettingsMessage(data.message ?? "");
      } else if (data.type === "model-settings-tested") {
        setSettingsBusy(false); setSettingsError(""); setSettingsMessage(data.result.message);
      } else if (data.type === "model-settings-failed") {
        setSettingsBusy(false); setSettingsMessage(""); setSettingsError(data.message);
      }
    };
    webview.addEventListener("message", handleHostMessage);
    return () => webview.removeEventListener("message", handleHostMessage);
  }, []);

  /** 选择素材、停止任务或启动统一视频生成流程。 */
  const handleGenerate = () => {
    if (importing) return;
    if (generating) { postHostMessage("cancel-generation"); return; }
    if (!materials.length) { handleChooseMaterials(); return; }
    if (!prompt.trim()) { setError("请先描述视频主题、风格和希望表达的内容"); return; }
    let targetDurationMs;
    try { targetDurationMs = durationToMilliseconds(duration); } catch (durationError) { setError(durationError.message); return; }
    if (!modelSettings.model_ready) { setError("请先配置可用的文本模型，SuperAgent需要先解析并确认创作需求"); return; }
    if (edit) {
      setGenerating(true); setError(""); setPendingReplan(null); setAgentEvents([]); setActivePhase("revision"); setWorkflowStartedAt(Date.now()); setWorkflowMessage("正在理解你对当前成片的修改");
      postHostMessage("revise-edit-natural", { instruction: prompt.trim(), clips: buildRevisionClipContext(edit), current: { requirement: edit.requirement ?? "", target_duration_ms: targetDurationMs, narrative } });
      return;
    }
    setGenerating(true); setError(""); setAgentEvents([]); setParsedRequirement(null); setEdit(null); setNarrativePlan(null); setPreviewUrl(""); setActivePhase("requirement"); setWorkflowStartedAt(Date.now()); setMaterialProgress({ progress: null, current: null, total: null, phase: null });
    setWorkflowMessage("正在用AI理解创作需求");
    postHostMessage("parse-generation-requirement", { requirement: prompt.trim(), theme, narrative, targetDurationMs });
  };

  /** 采用对话中的AI需求解析结果并启动素材与视频生成流程。 */
  const handleConfirmParsedRequirement = () => {
    if (!parsedRequirement || generating) return;
    const mergedConstraints = normalizeCreativeConstraints([
      ...(parsedRequirement.constraints ?? []),
      ...(parsedRequirement.key_points ?? []).map((item) => `重点表达：${item}`),
      ...(parsedRequirement.exclusions ?? []).map((item) => `不要包含：${item}`),
      parsedRequirement.audience ? `目标受众：${parsedRequirement.audience}` : "",
    ]);
    setPrompt(parsedRequirement.requirement); setTheme(parsedRequirement.theme); setDuration(millisecondsToDurationInput(parsedRequirement.target_duration_ms)); setNarrative(parsedRequirement.narrative); setCreativeConstraints(mergedConstraints); setGenerating(true); setWorkflowMessage("需求已确认，正在准备素材");
    postHostMessage("start-generation", { requirement: parsedRequirement.requirement, theme: parsedRequirement.theme, narrative: parsedRequirement.narrative, targetDurationMs: parsedRequirement.target_duration_ms, constraints: mergedConstraints, selectedMaterialIds });
  };

  /** 放弃当前AI解析结果并返回输入框继续修改。 */
  const handleDiscardParsedRequirement = () => {
    setParsedRequirement(null); setWorkflowStartedAt(null); setActivePhase(null); setWorkflowMessage("");
  };

  /** 确认AI解析的整体修改并使用上一版方案作为差异参考重新规划。 */
  const handleConfirmReplan = () => {
    if (!pendingReplan || generating) return;
    const requirement = pendingReplan.revised_requirement;
    const targetDurationMs = pendingReplan.target_duration_ms ?? durationToMilliseconds(duration);
    const nextNarrative = pendingReplan.narrative ?? narrative;
    setGenerating(true); setPendingReplan(null); setPrompt(""); setDuration(millisecondsToDurationInput(targetDurationMs)); setNarrative(nextNarrative); setWorkflowMessage("正在根据修改要求生成新版叙事方案");
    postHostMessage("regenerate-narrative", { requirement, theme, narrative: nextNarrative, targetDurationMs, constraints: creativeConstraints });
  };

  /** 取消尚未执行的整体重规划并保留当前成片。 */
  const handleCancelReplan = () => {
    setPendingReplan(null); setPrompt(""); setWorkflowMessage("已保留当前成片");
  };

  /** 通过剪映10.7 UI自动化导入当前已确认的可编辑成片。 */
  const handleImportJianying = () => {
    if (!edit) { setError("请先生成视频预览"); return; }
    if (!jianyingProjectName.trim()) { setError("请输入当前已打开的剪映草稿名称"); return; }
    setImporting(true); setError(""); setWorkflowMessage("正在准备剪映导入包");
    postHostMessage("import-jianying", { projectName: jianyingProjectName.trim(), editId: edit.id });
  };

  /**
   * 请求 WPF 宿主打开素材选择器，并在普通浏览器预览中给出明确说明。
   * @returns {void}
   */
  const handleChooseMaterials = () => {
    if (!postHostMessage("choose-materials")) {
      setError("当前是浏览器预览，无法访问本机文件夹。请启动 WPF 桌面版后再选择素材。");
    }
  };

  /**
   * 激活素材库中的来源文件夹，并在普通浏览器预览中同步模拟状态。
   * @param {string} projectId 素材目录关联的历史项目ID。
   */
  const handleActivateFolder = (projectId) => {
    const folder = materialLibrary.folders?.find((item) => item.project_id === projectId);
    if (!folder || folder.availability !== "available") return;
    if (!postHostMessage("activate-material-folder", { projectId })) {
      setActiveProjectId(projectId); setMaterials([{ name: folder.name, path: folder.path, countText: `${folder.summary?.total ?? 0} 个视频` }]); setAnalysisStatus({ materials: folder.videos, summary: { total: folder.videos.length, completed: folder.videos.filter((item) => item.status === "completed").length, needs_analysis: folder.videos.filter((item) => item.status === "needs_analysis").length, failed: folder.videos.filter((item) => item.status === "failed").length } }); setAnalysisReady(folder.videos.length > 0 && folder.videos.every((item) => item.status === "completed"));
    }
  };

  /**
   * 确认本次创作素材篮；跨目录切换时先激活对应来源文件夹。
   * @param {string} projectId 素材篮所属项目ID。
   * @param {string[]} materialIds 用户确认使用的素材ID。
   */
  const handleConfirmMaterials = (projectId, materialIds) => {
    setSelectedMaterialIds(materialIds);
    if (projectId !== activeProjectId) handleActivateFolder(projectId);
    setWorkflowMessage(`本次创作已选择 ${materialIds.length} 个素材`);
  };

  /**
   * 请求桌面宿主重新定位丢失的历史素材文件夹。
   * @param {string} projectId 待重新定位的历史项目ID。
   */
  const handleRelinkFolder = (projectId) => {
    if (!postHostMessage("relink-material-folder", { projectId })) setError("重新定位需要在 WPF 桌面版中使用。");
  };

  /**
   * 在素材工作区启动扫描与分析，运行中再次点击则取消当前任务。
   * @returns {void}
   */
  const handleAnalyzeMaterials = () => {
    if (analyzingMaterials) {
      postHostMessage("cancel-generation");
      return;
    }
    if (!materials.length) {
      handleChooseMaterials();
      return;
    }
    setAnalyzingMaterials(true); setError(""); setWorkflowMessage("正在准备扫描素材目录"); setMaterialProgress({ progress: 0, current: 0, total: null, phase: "scan" });
    if (!postHostMessage("analyze-materials")) {
      setAnalyzingMaterials(false);
      setError("当前是浏览器预览，无法分析本机素材。请启动 WPF 桌面版。");
    }
  };

  /** 调用已配置文本模型生成待确认的结构化创作约束。 */
  const handleOptimize = () => {
    if (!modelSettings.model_ready) { setError("请先在设置中配置并保存可用的文本模型"); return; }
    if (!analysisReady) { setError("请先完成素材分析，AI才能依据真实字幕补全需求"); return; }
    const requirement = prompt.trim() || `制作一个${duration}秒的${theme}主题视频，采用${narrative}。`;
    let targetDurationMs;
    try { targetDurationMs = durationToMilliseconds(duration); } catch (durationError) { setError(durationError.message); return; }
    setCompletingRequirements(true); setError("");
    postHostMessage("complete-requirements", { requirement, theme, narrative, targetDurationMs });
  };

  /** 采用用户确认的AI需求补全结果。 */
  const applyRequirementCompletion = () => {
    const proposed = requirementCompletion?.proposed;
    if (!proposed) return;
    setPrompt(proposed.requirement); setTheme(proposed.theme); setDuration(millisecondsToDurationInput(proposed.target_duration_ms)); setNarrative(proposed.narrative); setCreativeConstraints(normalizeCreativeConstraints(proposed.constraints)); setRequirementCompletion(null); setWorkflowMessage("已采用AI补全约束，后续选题和叙事将遵循这些约束");
  };

  /** 采用素材建议或原设置，并等待用户明确生成叙事方案。 */
  const applyCreationSuggestion = (settings) => {
    setTheme(settings.theme); setNarrative(settings.narrative); setDuration(millisecondsToDurationInput(settings.targetDurationMs)); setCreationSuggestion(null); setCreationSettingsConfirmed(true); setGenerating(false); setWorkflowMessage("创作设置已确认，可以生成叙事方案");
  };

  /** 提交单个受控片段修订操作。 */
  const handleRevise = (reason, operation) => {
    if (!edit || generating) return;
    setGenerating(true); setError(""); setWorkflowMessage("正在修订片段并同步字幕");
    postHostMessage("revise-edit", { editId: edit.id, reason, operations: [operation] });
  };

  /**
   * 保存素材工作区单句人工校正文案和选段偏好。
   * @param {string} materialId 待修改素材 ID。
   * @param {number} spanIndex 待修改逐句跨度索引。
   * @param {string | null} correctedText 人工校正文案；为空表示恢复原文。
   * @param {string} selectionPreference 允许、优先或禁止使用偏好。
   */
  const handleUpdateTranscript = (materialId, spanIndex, correctedText, selectionPreference) => {
    setTranscriptBusy(true); setTranscriptMessage("正在保存人工校正..."); setError("");
    postHostMessage("update-transcript-span", { materialId, spanIndex, correctedText, selectionPreference });
  };

  /** 确认AI叙事方案并请求宿主创建时间线与预览。 */
  const handleConfirmNarrative = () => {
    if (!narrativePlan || generating) return;
    setGenerating(true); setNarrativePlanOpen(false); setWorkflowMessage("正在按确认方案创建时间线");
    postHostMessage("confirm-narrative-plan", { planId: narrativePlan.id });
  };

  /** 使用当前需求和已分析转录重新调用叙事规划。 */
  const handleRegenerateNarrative = () => {
    if (generating) return;
    let targetDurationMs;
    try { targetDurationMs = durationToMilliseconds(duration); } catch (durationError) { setError(durationError.message); return; }
    setGenerating(true); setNarrativePlanOpen(false); setWorkflowMessage("正在请求AI生成不同于上一版的备选叙事");
    postHostMessage("regenerate-narrative", { requirement: prompt.trim(), theme, narrative, targetDurationMs, constraints: creativeConstraints });
  };

  /**
   * 更新设置页中的单个模型字段。
   * @param {string} field 待更新字段名。
   * @param {unknown} value 新字段值。
   */
  const handleModelSettingChange = (field, value) => setModelSettings((current) => ({ ...current, [field]: value }));

  /**
   * 应用供应商预设并保留可继续修改的模型字段。
   * @param {string} provider 供应商标识。
   */
  const handleProviderChange = (provider) => setModelSettings((current) => ({ ...current, provider, ...(providerPresets[provider] ?? {}) }));

  /**
   * 组装不会回传既有密钥原文的模型设置草稿。
   * @returns {Record<string, unknown>} 待测试或保存的模型设置。
   */
  const modelSettingsPayload = () => ({ mode: modelSettings.mode, provider: modelSettings.provider, base_url: modelSettings.base_url, model: modelSettings.model, api_key: modelApiKey, whisper_model: modelSettings.whisper_model, require_ai_narrative: modelSettings.require_ai_narrative });

  /** 测试尚未保存的模型连接参数。 */
  const handleTestModel = () => { setSettingsBusy(true); setSettingsError(""); setSettingsMessage("正在测试模型连接..."); postHostMessage("test-model-settings", { settings: modelSettingsPayload() }); };

  /** 保存模型、语音识别和AI降级策略。 */
  const handleSaveModel = () => { setSettingsBusy(true); setSettingsError(""); setSettingsMessage("正在保存模型设置..."); postHostMessage("save-model-settings", { settings: modelSettingsPayload() }); };

  /**
   * 切换桌面导航，并在进入设置页时刷新真实配置。
   * @param {string} target 目标导航ID。
   */
  const handleNavigate = (target) => { setActiveNav(target); if (target === "settings") postHostMessage("load-model-settings"); if (target === "materials") postHostMessage("load-material-workspace"); };

  return <div className="app-shell"><Sidebar active={activeNav} onNavigate={handleNavigate} /><main className="workspace workspace-new">{activeNav === "settings" ? <SettingsPage settings={modelSettings} apiKey={modelApiKey} busy={settingsBusy} message={settingsMessage} error={settingsError} onChange={handleModelSettingChange} onApiKeyChange={setModelApiKey} onProviderChange={handleProviderChange} onTest={handleTestModel} onSave={handleSaveModel} onBack={() => handleNavigate("create")} /> : activeNav === "materials" ? <MaterialWorkspacePage library={materialLibrary} activeProjectId={activeProjectId} analysisStatus={analysisStatus} materials={materials} transcripts={transcripts} transcriptBusy={transcriptBusy} transcriptMessage={transcriptMessage} edit={edit} previewUrl={previewUrl} generating={generating} analyzingMaterials={analyzingMaterials} materialProgress={materialProgress} workflowMessage={workflowMessage} importing={importing} jianyingProjectName={jianyingProjectName} error={error} onDismissError={() => setError("")} onJianyingProjectNameChange={setJianyingProjectName} onNavigate={handleNavigate} onChooseMaterials={handleChooseMaterials} onActivateFolder={handleActivateFolder} onRelinkFolder={handleRelinkFolder} onAnalyzeMaterials={handleAnalyzeMaterials} onRevise={handleRevise} onUpdateTranscript={handleUpdateTranscript} onImportJianying={handleImportJianying} /> : <AgentCreationPage modelSettings={modelSettings} prompt={prompt} setPrompt={setPrompt} theme={theme} setTheme={setTheme} duration={duration} setDuration={setDuration} narrative={narrative} setNarrative={setNarrative} creativeConstraints={creativeConstraints} setCreativeConstraints={setCreativeConstraints} materials={materials} materialSummary={materialSummary} workflowMessage={workflowMessage} materialProgress={materialProgress} generating={generating} edit={edit} previewUrl={previewUrl} activePhase={activePhase} workflowStartedAt={workflowStartedAt} error={error} setError={setError} completingRequirements={completingRequirements} analysisReady={analysisReady} library={materialLibrary} activeProjectId={activeProjectId} selectedMaterialIds={selectedMaterialIds} onConfirmMaterials={handleConfirmMaterials} onNavigate={handleNavigate} onChooseMaterials={handleChooseMaterials} onGenerate={handleGenerate} onOptimize={handleOptimize} parsedRequirement={parsedRequirement} onConfirmParsedRequirement={handleConfirmParsedRequirement} onDiscardParsedRequirement={handleDiscardParsedRequirement} agentEvents={agentEvents} pendingReplan={pendingReplan} onConfirmReplan={handleConfirmReplan} onCancelReplan={handleCancelReplan} />}</main>{requirementCompletion && <RequirementCompletionDialog {...requirementCompletion} onApply={applyRequirementCompletion} onClose={() => setRequirementCompletion(null)} />}</div>;
}
