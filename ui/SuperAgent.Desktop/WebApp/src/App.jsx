import { useEffect, useMemo, useState } from "react";
import {
  ArrowRight,
  Check,
  Clock,
  ClosedCaptioning,
  Folder,
  FolderOpen,
  Gear,
  ImageSquare,
  ListChecks,
  MagicWand,
  Pause,
  Play,
  Plus,
  ShieldCheck,
  Sparkle,
  SpeakerHigh,
  User,
  VideoCamera,
  X,
} from "@phosphor-icons/react";

const initialPrompt =
  "用「招聘口播」和「帮工人提行李」的素材，制作一个20秒的招聘短视频，\n主题是“靠谱团队，值得加入”，风格真诚有活力，结尾有联系方式和口号。";

const stages = ["解析素材", "生成叙事方案", "预览", "导入剪映"];

/**
 * 向WPF宿主发送原生能力请求，并兼容浏览器预览环境。
 * @param {string} type 原生能力的消息类型。
 * @param {Record<string, unknown>} payload 传给桌面宿主的业务上下文。
 * @returns {void}
 */
function postHostMessage(type, payload = {}) {
  window.chrome?.webview?.postMessage({ type, ...payload });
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
      <div className="brand">
        <img src="/assets/superagent-logo.png" alt="SuperAgent" />
        <div>
          <strong>SuperAgent</strong>
          <span>视频创作</span>
        </div>
      </div>
      <nav aria-label="主导航">
        {items.map(({ id, label, icon: Icon }) => (
          <button
            className={active === id ? "nav-item active" : "nav-item"}
            key={id}
            onClick={() => onNavigate(id)}
          >
            <Icon size={23} weight="regular" />
            {label}
          </button>
        ))}
      </nav>
      <div className="sidebar-bottom">
        <button className="nav-item" onClick={() => onNavigate("settings")}>
          <Gear size={22} />设置
        </button>
        <button className="profile" onClick={() => onNavigate("profile")}>
          <span className="profile-avatar"><User size={19} /></span>
          <span>创作者</span>
          <span className="profile-more">⌄</span>
        </button>
        <div className="build-info">版本 1.0.0&nbsp;&nbsp;|&nbsp;&nbsp;2026-08-14</div>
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
        {values.map((item) => (
          <button
            key={item}
            className={item === value ? "choice selected" : "choice"}
            onClick={() => onChange(item)}
          >
            {item}
          </button>
        ))}
      </div>
    </div>
  );
}

/**
 * 渲染已选择的素材文件夹。
 * @param {{name: string, countText: string}} props 素材分组名称和数量说明。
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
    { icon: ShieldCheck, title: "完整句优先", copy: "尊重你的表达，尽量按完整句理解与呈现" },
    { icon: SpeakerHigh, title: "保留原声", copy: "优先使用原声，保留真实质感与情绪" },
    { icon: ClosedCaptioning, title: "自动字幕", copy: "AI 自动识别生成字幕，准确又省心" },
  ];
  return (
    <section className="safeguards" aria-label="创作保障">
      {items.map(({ icon: Icon, title, copy }) => (
        <div className="safeguard" key={title}>
          <span className="safeguard-icon"><Icon size={24} /></span>
          <div><strong>{title}</strong><span>{copy}</span></div>
        </div>
      ))}
    </section>
  );
}

/**
 * 渲染当前Agent处理阶段。
 * @param {{current: number}} props 当前阶段的零基索引。
 * @returns {JSX.Element} Agent处理进度组件。
 */
function ProgressSteps({ current }) {
  return (
    <div className="progress-steps" aria-label="创作进度">
      {stages.map((stage, index) => (
        <div className={index <= current ? "step active" : "step"} key={stage}>
          <span>{index < current ? <Check size={15} weight="bold" /> : index + 1}</span>
          <strong>{stage}</strong>
          {index < stages.length - 1 && <i />}
        </div>
      ))}
    </div>
  );
}

/**
 * 渲染素材分析摘要。
 * @param {{onEvidence: () => void}} props 打开选段依据的回调。
 * @returns {JSX.Element} 素材分析摘要组件。
 */
function AnalysisSummary({ onEvidence }) {
  const rows = [
    [User, "识别到 3 位口播人物，语速自然，表达清晰"],
    [SpeakerHigh, "口播时长约 18.6 秒，匹配目标时长 20 秒"],
    [ListChecks, "已提取字幕，中文字符准确率 98%"],
    [ImageSquare, "识别到 8 个高光行动场景，可用于叙事串联"],
  ];
  return (
    <div className="analysis-summary">
      <div className="analysis-title"><Check size={15} weight="bold" />素材解析完成</div>
      <p>已解析 20 条素材（口播 12 条，行动 8 条）</p>
      <ul>
        {rows.map(([Icon, text]) => <li key={text}><Icon size={18} />{text}</li>)}
      </ul>
      <button className="secondary-button" onClick={onEvidence}>查看选段依据<ArrowRight size={16} /></button>
    </div>
  );
}

/**
 * 渲染视频预览与播放状态。
 * @param {{playing: boolean, onToggle: () => void}} props 播放状态和播放切换回调。
 * @returns {JSX.Element} 视频预览组件。
 */
function VideoPreview({ playing, onToggle }) {
  return (
    <div className="video-preview">
      <img src="/assets/teamwork-preview.png" alt="两位工人协作搬运行李箱" />
      <div className="subtitle-overlay">靠谱团队，值得加入！</div>
      <div className="video-controls">
        <button aria-label={playing ? "暂停" : "播放"} onClick={onToggle}>
          {playing ? <Pause weight="fill" /> : <Play weight="fill" />}
        </button>
        <span>{playing ? "0:08" : "0:00"} / 0:20</span>
        <div className="video-progress"><span style={{ width: playing ? "40%" : "4%" }} /></div>
        <SpeakerHigh size={18} />
      </div>
    </div>
  );
}

/**
 * 渲染创作概览。
 * @param {{duration: string, narrative: string, materialSummary: string}} props 目标时长、叙事方式和素材摘要。
 * @returns {JSX.Element} 本次创作概览组件。
 */
function CreationOverview({ duration, narrative, materialSummary }) {
  const items = [
    [Sparkle, "主题", "靠谱团队，值得加入"],
    [Clock, "目标时长", duration],
    [Folder, "素材来源", materialSummary],
    [ListChecks, "叙事方式", narrative],
    [ClosedCaptioning, "字幕", "自动字幕（保留原意）"],
  ];
  return (
    <div className="overview">
      <h3>本次创作概览</h3>
      {items.map(([Icon, label, value]) => (
        <div className="overview-row" key={label}>
          <Icon size={15} /><span>{label}</span><strong>{value}</strong>
        </div>
      ))}
      <time>分析完成时间：2026-08-14 11:32</time>
    </div>
  );
}

/**
 * 渲染选段依据弹窗。
 * @param {{onClose: () => void}} props 关闭弹窗的回调。
 * @returns {JSX.Element} 选段依据弹窗。
 */
function EvidenceDialog({ onClose }) {
  return (
    <div className="modal-backdrop" role="presentation" onMouseDown={onClose}>
      <section className="evidence-dialog" role="dialog" aria-modal="true" onMouseDown={(event) => event.stopPropagation()}>
        <div className="dialog-header"><div><h2>选段依据</h2><p>Agent 只从可信的完整句候选中选择和排序。</p></div><button onClick={onClose}><X size={21} /></button></div>
        <div className="evidence-list">
          <article><span>开场钩子 · 0–6秒</span><strong>“我们不只是在招人，更想找到一起把事情做好的人。”</strong><p>主题明确、表达完整，适合作为价值主张。</p></article>
          <article><span>行动证明 · 6–15秒</span><strong>“大哥脚不方便，我来帮你把行李提上去。”</strong><p>画面与语言一致，能够证明团队氛围。</p></article>
          <article><span>结尾号召 · 15–20秒</span><strong>“靠谱的团队，欢迎你加入我们。”</strong><p>保留原意，并承接招聘主题。</p></article>
        </div>
        <button className="primary compact" onClick={onClose}>知道了</button>
      </section>
    </div>
  );
}

/**
 * 渲染SuperAgent一步式创作主界面。
 * @returns {JSX.Element} 视频创作桌面主界面。
 */
export function App() {
  const [activeNav, setActiveNav] = useState("create");
  const [prompt, setPrompt] = useState(initialPrompt);
  const [duration, setDuration] = useState("20秒");
  const [narrative, setNarrative] = useState("故事叙述");
  const [stage, setStage] = useState(0);
  const [generating, setGenerating] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [evidenceOpen, setEvidenceOpen] = useState(false);
  const [materials, setMaterials] = useState([
    { name: "招聘口播", countText: "12 条视频" },
    { name: "帮工人提行李", countText: "8 条视频" },
  ]);
  const materialSummary = materials.length === 2 && materials[0].name === "招聘口播"
    ? "2 个分组，共 20 条"
    : `${materials.length} 个分组，等待解析`;

  useEffect(() => {
    const webview = window.chrome?.webview;
    if (!webview) return undefined;

    /**
     * 接收WPF返回的素材目录，并同步更新当前素材分组。
     * @param {{data?: {type?: string, name?: string}}} event WebView2宿主消息事件。
     * @returns {void}
     */
    const handleHostMessage = (event) => {
      if (event.data?.type === "materials-selected" && event.data.name) {
        setMaterials([{ name: event.data.name, countText: "等待解析" }]);
      }
    };
    webview.addEventListener("message", handleHostMessage);
    return () => webview.removeEventListener("message", handleHostMessage);
  }, []);
  const buttonLabel = useMemo(() => {
    if (generating) return "正在生成方案…";
    if (stage === 3) return "导入剪映";
    if (stage === 2) return "重新生成";
    return "开始生成";
  }, [generating, stage]);

  /** 执行演示版Agent生成流程。 */
  const handleGenerate = () => {
    if (stage === 3) {
      postHostMessage("import-jianying", { projectName: "SuperAgent 演示项目" });
      return;
    }
    setGenerating(true);
    setStage(1);
    window.setTimeout(() => setStage(2), 650);
    window.setTimeout(() => {
      setGenerating(false);
      setStage(2);
    }, 1300);
  };

  /** 请求WPF宿主打开素材选择器。 */
  const handleChooseMaterials = () => postHostMessage("choose-materials");

  /** 使用Agent建议优化当前自然语言需求。 */
  const handleOptimize = () => {
    setPrompt("只使用「招聘口播」与「帮工人提行李」中表达完整、画面清晰的素材，制作20秒招聘短视频。按“团队价值—真实行动—加入邀请”组织，保留原声，删除重复表达并自动生成字幕。");
  };

  return (
    <div className="app-shell">
      <Sidebar active={activeNav} onNavigate={setActiveNav} />
      <main className="workspace">
        <header className="hero">
          <h1>用自然语言，创作专业视频</h1>
          <p>告诉 SuperAgent 你想要什么主题、风格和时长，AI 帮你完成从策划到剪映导入。</p>
        </header>

        <section className="prompt-panel">
          <textarea value={prompt} maxLength={500} onChange={(event) => setPrompt(event.target.value)} aria-label="视频创作需求" />
          <div className="prompt-actions"><span>{prompt.length}/500</span><button onClick={handleOptimize}><MagicWand size={18} weight="fill" />智能优化</button></div>
          <div className="choices-row">
            <ChoiceGroup label="主题建议" values={["招聘", "团队氛围", "员工故事", "服务专业"]} value="招聘" onChange={() => {}} />
            <ChoiceGroup label="目标时长" values={["15秒", "20秒", "30秒", "45秒"]} value={duration} onChange={setDuration} />
            <ChoiceGroup label="叙事方式" values={["故事叙述", "场景拼接", "口播旁白"]} value={narrative} onChange={setNarrative} />
          </div>
          <div className="materials-row">
            <div><strong>已选素材（{materialSummary}）</strong><button onClick={handleChooseMaterials}>更换素材</button></div>
            <div className="material-list">{materials.map((material) => <MaterialPill key={material.name} {...material} />)}</div>
          </div>
        </section>

        <Safeguards />

        <section className="result-panel">
          <ProgressSteps current={stage} />
          <div className="result-content">
            <AnalysisSummary onEvidence={() => setEvidenceOpen(true)} />
            <VideoPreview playing={playing} onToggle={() => setPlaying((value) => !value)} />
            <CreationOverview duration={duration} narrative={narrative} materialSummary={materialSummary} />
          </div>
        </section>

        <div className="primary-zone">
          <button className="primary" disabled={generating} onClick={handleGenerate}>
            {stage === 3 ? <VideoCamera size={21} /> : <Sparkle size={21} weight="fill" />}{buttonLabel}
          </button>
          <span>{generating ? "Agent 正在分析完整句、主题与画面…" : "预计耗时 2–4 分钟"}</span>
          {stage === 2 && <button className="text-action" onClick={() => setStage(3)}>确认方案，准备导入剪映<ArrowRight /></button>}
        </div>
      </main>
      {evidenceOpen && <EvidenceDialog onClose={() => setEvidenceOpen(false)} />}
    </div>
  );
}
