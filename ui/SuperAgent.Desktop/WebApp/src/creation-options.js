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
 * 根据独立扫描、分析和创作状态计算固定底部主操作。
 * @param {{importing: boolean, generating: boolean, materialSelected: boolean, stage: number, hasNarrativePlan: boolean, hasEdit: boolean, analysisReady: boolean, creationSettingsConfirmed: boolean}} state 当前桌面工作流状态。
 * @returns {{action: string, label: string}} 主操作标识和用户可见标签。
 */
export function resolvePrimaryWorkflowAction(state) {
  if (state.importing) return { action: "wait", label: "正在导入剪映" };
  if (state.generating) return { action: "cancel", label: "取消当前任务" };
  if (!state.materialSelected) return { action: "choose", label: "选择素材" };
  if (state.stage === 4) return { action: "import", label: "导入剪映" };
  if (state.hasNarrativePlan && !state.hasEdit) return { action: "review-plan", label: "查看叙事方案" };
  if (state.hasEdit) return { action: "regenerate", label: "重新生成" };
  if (!state.analysisReady) return { action: "analyze", label: "分析素材" };
  if (state.creationSettingsConfirmed) return { action: "plan", label: "生成叙事方案" };
  return { action: "suggest", label: "AI 完善创作需求" };
}
