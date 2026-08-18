/**
 * 把用户输入的目标秒数转换为后端毫秒值。
 * @param {string | number} value 用户输入的秒数。
 * @returns {number} 四舍五入后的毫秒数。
 * @throws {RangeError} 输入不是5到600秒内的有效数字时抛出。
 */
export function durationToMilliseconds(value) {
  const seconds = Number.parseFloat(String(value));
  if (!Number.isFinite(seconds) || seconds < 5 || seconds > 600) {
    throw new RangeError("目标时长必须在5到600秒之间");
  }
  return Math.round(seconds * 1000);
}

/**
 * 把后端毫秒时长转换为目标秒数输入值。
 * @param {number} milliseconds 后端返回的毫秒时长。
 * @returns {string} 最多保留一位小数的秒数文本。
 * @throws {RangeError} 后端时长不在5到600秒内时抛出。
 */
export function millisecondsToDurationInput(milliseconds) {
  const seconds = durationToMilliseconds(milliseconds / 1000) / 1000;
  return Number.isInteger(seconds) ? String(seconds) : seconds.toFixed(1);
}

/**
 * 规范化用户确认的创作约束，避免向宿主发送空值、重复项或超长列表。
 * @param {unknown} values 模型返回或界面保存的约束值。
 * @returns {string[]} 最多12项、每项最多160字符的去重约束。
 */
export function normalizeCreativeConstraints(values) {
  if (!Array.isArray(values)) return [];
  const constraints = [];
  const seen = new Set();
  for (const value of values) {
    if (typeof value !== "string") continue;
    const normalized = value.trim().slice(0, 160);
    if (!normalized || seen.has(normalized)) continue;
    constraints.push(normalized);
    seen.add(normalized);
    if (constraints.length === 12) break;
  }
  return constraints;
}

/**
 * 从当前可信时间线构建可发送给修改模型的脱敏片段上下文。
 * @param {Record<string, unknown>} edit 后端返回的当前剪辑记录。
 * @returns {Array<{clip_id: string, index: number, duration_ms: number, source_start_ms: number, source: string, text: string}>} 按成片顺序排列且不含完整路径的片段摘要。
 */
export function buildRevisionClipContext(edit) {
  const tracks = edit?.timeline?.tracks ?? [];
  const videos = [...(tracks.find((track) => track.type === "video")?.clips ?? [])]
    .sort((left, right) => left.timeline_start_ms - right.timeline_start_ms);
  const subtitles = tracks.find((track) => track.type === "subtitle")?.clips ?? [];
  return videos.map((clip, index) => {
    const clipEnd = clip.timeline_start_ms + clip.duration_ms;
    const text = subtitles
      .filter((subtitle) => subtitle.timeline_start_ms < clipEnd && subtitle.timeline_start_ms + subtitle.duration_ms > clip.timeline_start_ms)
      .sort((left, right) => left.timeline_start_ms - right.timeline_start_ms)
      .map((subtitle) => String(subtitle.text ?? "").trim())
      .filter(Boolean)
      .join("");
    const source = String(clip.source ?? "").split(/[\\/]/).pop() || "未知素材";
    return {
      clip_id: clip.id,
      index: index + 1,
      duration_ms: clip.duration_ms,
      source_start_ms: clip.source_start_ms,
      source,
      text,
    };
  });
}

/**
 * 根据创作快捷选项生成可继续编辑的自然语言需求描述。
 * @param {{theme: string, duration: string | number, narrative: string}} settings 主题、目标秒数和叙事方式。
 * @returns {string} 包含基础剪辑质量约束的本地需求描述。
 * @throws {RangeError} 目标时长不是5到600秒内的有效数字时抛出。
 * @throws {TypeError} 主题或叙事方式为空时抛出。
 */
export function buildRequirementDescription({ theme, duration, narrative }) {
  const normalizedTheme = String(theme ?? "").trim();
  const normalizedNarrative = String(narrative ?? "").trim();
  if (!normalizedTheme || !normalizedNarrative) {
    throw new TypeError("主题和叙事方式不能为空");
  }
  const durationMs = durationToMilliseconds(duration);
  const seconds = millisecondsToDurationInput(durationMs);
  return `请使用当前素材制作一条约${seconds}秒的${normalizedTheme}主题视频，采用“${normalizedNarrative}”的叙事结构。在保证句子完整的前提下，确保内容前后连贯、逻辑清晰，避免重复，并保留视频原声。`;
}

/**
 * 按用户确认方式把快捷设置描述应用到当前自然语言需求。
 * @param {string} current 当前需求输入框内容。
 * @param {string} generated 根据创作设置生成的描述。
 * @param {"replace" | "append"} mode 替换或追加方式。
 * @param {number} maxLength 输入框允许的最大字符数。
 * @returns {string} 可直接写回输入框的需求文本。
 * @throws {RangeError} 合并结果超过输入框最大长度时抛出。
 * @throws {TypeError} 应用方式不受支持时抛出。
 */
export function applyRequirementDescription(current, generated, mode, maxLength = 1000) {
  const description = String(generated ?? "").trim();
  const existing = String(current ?? "").trim();
  let result;
  if (mode === "replace") {
    result = description;
  } else if (mode === "append") {
    result = existing ? `${existing}\n\n${description}` : description;
  } else {
    throw new TypeError("需求描述应用方式必须是replace或append");
  }
  if (result.length > maxLength) {
    throw new RangeError(`需求描述不能超过${maxLength}个字符`);
  }
  return result;
}

/**
 * 根据统一生成与导入状态计算固定底部主操作。
 * @param {{importing: boolean, generating: boolean, materialSelected: boolean, stage: number, hasEdit: boolean}} state 当前桌面工作流状态。
 * @returns {{action: string, label: string}} 主操作标识和用户可见标签。
 */
export function resolvePrimaryWorkflowAction(state) {
  if (state.importing) return { action: "wait", label: "正在导入剪映" };
  if (state.generating) return { action: "cancel", label: "停止生成" };
  if (!state.materialSelected) return { action: "choose", label: "选择素材" };
  if (state.stage === 4) return { action: "import", label: "导入剪映" };
  if (state.hasEdit) return { action: "revise", label: "修改当前成片" };
  return { action: "generate", label: "生成视频" };
}

/**
 * 计算Agent事件在当前时刻应显示的连续耗时。
 * @param {{status?: string, elapsedMs?: number, createdAt?: string | number}} event 宿主事件状态、到达时累计耗时和创建时间。
 * @param {number} now 当前浏览器毫秒时间戳。
 * @param {boolean} generating 当前工作流是否仍在生成。
 * @returns {number} 不小于零并在运行事件期间持续增长的毫秒数。
 */
export function getLiveAgentEventElapsedMs(event, now, generating) {
  const base = Math.max(0, Number(event?.elapsedMs) || 0);
  if (!generating || event?.status !== "running") return base;
  const createdAt = new Date(event?.createdAt ?? Number.NaN).getTime();
  if (!Number.isFinite(createdAt)) return base;
  return base + Math.max(0, now - createdAt);
}

/**
 * 追加新Agent事件，或用同一事件ID的最新流式内容替换旧内容。
 * @param {Array<Record<string, unknown>>} events 当前按时间排列的Agent事件。
 * @param {Record<string, unknown>} incoming 宿主新到达的完整或增量事件。
 * @returns {Array<Record<string, unknown>>} 保持原位置且包含最新内容的事件列表。
 */
export function upsertAgentEvent(events, incoming) {
  const index = events.findIndex((item) => item.eventId === incoming.eventId);
  if (index < 0) return [...events, incoming];
  return events.map((item, itemIndex) => itemIndex === index ? incoming : item);
}
