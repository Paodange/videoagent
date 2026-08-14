import { useEffect, useMemo, useState } from "react";
import {
  ArrowDown,
  ArrowRight,
  ArrowUp,
  Check,
  Clock,
  ClosedCaptioning,
  Folder,
  FolderOpen,
  Gear,
  ImageSquare,
  ListChecks,
  MagicWand,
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

const initialPrompt = "";
const stages = ["解析素材", "生成叙事方案", "预览", "导入剪映"];

/**
 * 向WPF宿主发送原生能力或视频工作流请求。
 * @param {string} type 原生能力的消息类型。
 * @param {Record<string, unknown>} payload 传给桌面宿主的业务上下文。
 * @returns {void}
 */
function postHostMessage(type, payload = {}) {
  window.chrome?.webview?.postMessage({ type, ...payload });
}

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
    { id: "create", label: "新建创作", icon: Plus },
    { id: "projects", label: "我的项目", icon: Folder },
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
 * @param {{label: string, values: string[], value: string, onChange: (value: string) => void}} props 标签名称、选项、当前值和选择回调。
 * @returns {JSX.Element} 标签选择组件。
 */
function ChoiceGroup({ label, values, value, onChange }) {
  return (
    <div className="choice-group">
      <span className="choice-label">{label}</span>
      <div className="choice-list">
        {values.map((item) => <button key={item} className={item === value ? "choice selected" : "choice"} aria-pressed={item === value} onClick={() => onChange(item)}>{item}</button>)}
      </div>
    </div>
  );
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
 * 渲染真实素材分析摘要或尚未开始的空状态。
 * @param {{report: Record<string, unknown> | null, edit: Record<string, unknown> | null, workflowMessage: string, onEvidence: () => void}} props 分析报告、剪辑、任务说明和证据回调。
 * @returns {JSX.Element} 素材分析摘要组件。
 */
function AnalysisSummary({ report, edit, workflowMessage, onEvidence }) {
  if (!report) {
    return <div className="analysis-summary empty-summary"><div className="analysis-title muted"><Clock size={16} />等待素材分析</div><p>选择素材文件夹并开始生成后，这里会显示真实扫描、转录和能力状态。</p>{workflowMessage && <div className="live-message" role="status">{workflowMessage}</div>}</div>;
  }
  const videos = getVideoClips(edit);
  const subtitles = getSubtitleClips(edit);
  const processed = report.analyzed + report.skipped;
  const rows = [
    [ImageSquare, `已处理 ${processed} 个视频，其中复用缓存 ${report.skipped} 个`],
    [ListChecks, `逻辑粗剪选中 ${videos.length} 个完整句片段`],
    [ClosedCaptioning, `已生成 ${subtitles.length} 条同步字幕`],
    [ShieldCheck, report.limitations?.[0] ?? "素材分析未报告额外限制"],
  ];
  return <div className="analysis-summary"><div className="analysis-title"><Check size={15} weight="bold" />素材解析完成</div><p>共发现 {report.total} 个视频素材</p><ul>{rows.map(([Icon, text]) => <li key={text}><Icon size={18} />{text}</li>)}</ul><button className="secondary-button" disabled={!edit} onClick={onEvidence}>查看选段依据<ArrowRight size={16} /></button></div>;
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
  const roleNames = { hook: "开场钩子", background: "背景", point: "核心观点", explanation: "解释", example: "案例", conclusion: "总结", call_to_action: "行动引导" };
  return <div className="modal-backdrop" role="presentation" onMouseDown={onClose}><section className="evidence-dialog" role="dialog" aria-modal="true" aria-labelledby="evidence-title" onMouseDown={(event) => event.stopPropagation()}><div className="dialog-header"><div><h2 id="evidence-title">选段依据</h2><p>以下内容来自本次完整句候选和叙事规划结果。</p></div><button aria-label="关闭选段依据" onClick={onClose}><X size={21} /></button></div><div className="evidence-list">{edit.selection_evidence?.map((item, index) => <article key={item.passage_id}><span>{roleNames[item.role] ?? item.role} · {formatSeconds(item.start_ms)}–{formatSeconds(item.end_ms)}</span><strong>{item.reason}</strong><p>来源片段 {index + 1} · {item.sentence_ids.length} 个完整句单元</p></article>)}</div>{edit.fallback_reason && <div className="evidence-warning"><WarningCircle />{edit.fallback_reason}</div>}<button className="primary compact" onClick={onClose}>知道了</button></section></div>;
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
 * 渲染SuperAgent单项目真实创作主界面。
 * @returns {JSX.Element} 视频创作桌面主界面。
 */
export function App() {
  const [activeNav, setActiveNav] = useState("create");
  const [prompt, setPrompt] = useState(initialPrompt);
  const [theme, setTheme] = useState("招聘");
  const [duration, setDuration] = useState("20秒");
  const [narrative, setNarrative] = useState("故事叙述");
  const [stage, setStage] = useState(0);
  const [generating, setGenerating] = useState(false);
  const [importing, setImporting] = useState(false);
  const [jianyingProjectName, setJianyingProjectName] = useState("SuperAgent演示项目");
  const [workflowMessage, setWorkflowMessage] = useState("");
  const [error, setError] = useState("");
  const [report, setReport] = useState(null);
  const [edit, setEdit] = useState(null);
  const [previewUrl, setPreviewUrl] = useState("");
  const [evidenceOpen, setEvidenceOpen] = useState(false);
  const [materials, setMaterials] = useState([]);
  const materialSummary = materials.length ? `${materials.length} 个素材目录` : "尚未选择";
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
      if (data.type === "materials-selected") {
        setMaterials([{ name: data.name, path: data.path, countText: "等待扫描" }]);
        setReport(null); setEdit(null); setPreviewUrl(""); setStage(0); setError("");
      } else if (data.type === "workflow-status") {
        setGenerating(data.stage < 3); setImporting(data.stage === 3); setStage(data.stage); setWorkflowMessage(data.message); setError("");
      } else if (data.type === "generation-completed") {
        setGenerating(false); setImporting(false); setStage(2); setWorkflowMessage("真实预览已生成"); setReport(data.report); setEdit(data.edit); setPreviewUrl(data.previewUrl); setMaterials((items) => items.map((item) => ({ ...item, countText: `${data.report.total} 个视频` })));
      } else if (data.type === "revision-completed") {
        setGenerating(false); setImporting(false); setStage(2); setWorkflowMessage("片段修订完成，预览已更新"); setEdit(data.edit); setPreviewUrl(data.previewUrl); setError("");
      } else if (data.type === "jianying-import-completed") {
        setGenerating(false); setImporting(false); setStage(3); setWorkflowMessage(`${data.message}：${data.projectName}`); setError("");
      } else if (data.type === "jianying-import-cancelled") {
        setGenerating(false); setImporting(false); setWorkflowMessage(data.message);
      } else if (data.type === "jianying-import-failed") {
        setGenerating(false); setImporting(false); setError(data.message); setWorkflowMessage("");
      } else if (data.type === "workflow-failed" || data.type === "bridge-unavailable") {
        setGenerating(false); setImporting(false); setError(data.message); setWorkflowMessage("");
      } else if (data.type === "workflow-cancelled") {
        setGenerating(false); setImporting(false); setWorkflowMessage(data.message);
      }
    };
    webview.addEventListener("message", handleHostMessage);
    return () => webview.removeEventListener("message", handleHostMessage);
  }, []);

  const buttonLabel = useMemo(() => {
    if (importing) return "正在导入剪映";
    if (generating) return "取消当前任务";
    if (stage === 3) return "导入剪映";
    if (edit) return "重新生成";
    return "开始生成";
  }, [edit, generating, importing, stage]);

  /** 提交真实生成任务或取消正在运行的任务。 */
  const handleGenerate = () => {
    if (importing) return;
    if (generating) { postHostMessage("cancel-generation"); return; }
    if (stage === 3) {
      if (!jianyingProjectName.trim()) { setError("请输入当前已打开的剪映草稿名称"); return; }
      postHostMessage("import-jianying", { projectName: jianyingProjectName.trim(), editId: edit?.id }); return;
    }
    if (!prompt.trim()) { setError("请先描述视频主题、风格和希望表达的内容"); return; }
    if (!materials.length) { setError("请先选择包含视频素材的文件夹"); return; }
    setGenerating(true); setError(""); setReport(null); setEdit(null); setPreviewUrl(""); setStage(0); setWorkflowMessage("正在启动视频处理服务");
    postHostMessage("start-generation", { requirement: prompt.trim(), theme, narrative, targetDurationMs: Number.parseInt(duration, 10) * 1000 });
  };

  /** 请求WPF宿主打开素材选择器。 */
  const handleChooseMaterials = () => postHostMessage("choose-materials");

  /** 根据当前选择补充完整句、原声、去重和字幕约束。 */
  const handleOptimize = () => {
    const base = prompt.trim() || `制作一个${duration}的${theme}主题视频，采用${narrative}。`;
    setPrompt(`${base.replace(/[。；\s]+$/, "")}。优先选择表达完整且前后连贯的句子，删除重复观点，保留视频原声并自动生成同步字幕。`);
  };

  /** 提交单个受控片段修订操作。 */
  const handleRevise = (reason, operation) => {
    if (!edit || generating) return;
    setGenerating(true); setError(""); setWorkflowMessage("正在修订片段并同步字幕");
    postHostMessage("revise-edit", { editId: edit.id, reason, operations: [operation] });
  };

  return <div className="app-shell"><Sidebar active={activeNav} onNavigate={setActiveNav} /><main className="workspace"><header className="hero"><h1>用自然语言，创作专业视频</h1><p>选择本地素材并描述主题，SuperAgent 将真实执行转录、逻辑粗剪、预览和剪映导入。</p></header>{error && <div className="error-banner" role="alert"><WarningCircle size={20} /><span>{error}</span><button aria-label="关闭错误提示" onClick={() => setError("")}><X /></button></div>}<section className="prompt-panel"><textarea value={prompt} maxLength={500} placeholder="例如：用招聘口播素材制作20秒短视频，主题是靠谱团队，风格真诚有活力，结尾邀请观众加入。" onChange={(event) => setPrompt(event.target.value)} aria-label="视频创作需求" /><div className="prompt-actions"><span>{prompt.length}/500</span><button onClick={handleOptimize}><MagicWand size={18} weight="fill" />智能补全约束</button></div><div className="choices-row"><ChoiceGroup label="主题建议" values={["招聘", "团队氛围", "员工故事", "服务专业"]} value={theme} onChange={setTheme} /><ChoiceGroup label="目标时长" values={["15秒", "20秒", "30秒", "45秒"]} value={duration} onChange={setDuration} /><ChoiceGroup label="叙事方式" values={["故事叙述", "场景拼接", "口播旁白"]} value={narrative} onChange={setNarrative} /></div><div className="materials-row"><div><strong>已选素材（{materialSummary}）</strong><button onClick={handleChooseMaterials}>{materials.length ? "更换素材" : "选择素材"}</button></div><div className="material-list">{materials.length ? materials.map((material) => <MaterialPill key={material.path} {...material} />) : <button className="empty-material" onClick={handleChooseMaterials}><FolderOpen size={24} />选择一个包含口播视频的文件夹</button>}</div></div></section><Safeguards /><section className="result-panel"><ProgressSteps current={stage} /><div className="result-content"><AnalysisSummary report={report} edit={edit} workflowMessage={workflowMessage} onEvidence={() => setEvidenceOpen(true)} /><VideoPreview previewUrl={previewUrl} subtitleCount={subtitleCount} /><CreationOverview theme={theme} duration={duration} narrative={narrative} materialSummary={materialSummary} edit={edit} /></div><ClipEditor edit={edit} busy={generating || importing} onRevise={handleRevise} /></section><div className="primary-zone">{stage === 3 && <label className="jianying-target">目标剪映草稿<input value={jianyingProjectName} maxLength={80} disabled={importing} onChange={(event) => setJianyingProjectName(event.target.value)} placeholder="请输入当前已打开的草稿名称" /></label>}<button className={generating ? "primary cancel" : "primary"} disabled={importing} onClick={handleGenerate}>{stage === 3 ? <VideoCamera size={21} /> : <Sparkle size={21} weight="fill" />}{buttonLabel}</button><span role="status" aria-live="polite">{workflowMessage || (materials.length ? "准备就绪" : "请先选择素材")}</span>{edit && stage === 2 && <button className="text-action" onClick={() => setStage(3)}>确认方案，准备导入剪映<ArrowRight /></button>}</div></main>{evidenceOpen && edit && <EvidenceDialog edit={edit} onClose={() => setEvidenceOpen(false)} />}</div>;
}
