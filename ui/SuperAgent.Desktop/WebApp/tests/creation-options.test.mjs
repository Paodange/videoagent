import assert from "node:assert/strict";
import test from "node:test";

import {
  applyRequirementDescription,
  buildRequirementDescription,
  buildRevisionClipContext,
  durationToMilliseconds,
  getLiveAgentEventElapsedMs,
  millisecondsToDurationInput,
  normalizeCreativeConstraints,
  resolvePrimaryWorkflowAction,
  upsertAgentEvent,
} from "../src/creation-options.js";

test("builds an editable requirement from creation shortcuts", () => {
  const description = buildRequirementDescription({ theme: "招聘", duration: "20", narrative: "问题—解决" });

  assert.match(description, /约20秒/);
  assert.match(description, /招聘主题/);
  assert.match(description, /问题—解决/);
  assert.match(description, /句子完整/);
  assert.match(description, /保留视频原声/);
});

test("applies a generated requirement only with an explicit merge mode", () => {
  assert.equal(applyRequirementDescription("原始要求", "快捷描述", "replace"), "快捷描述");
  assert.equal(applyRequirementDescription("原始要求", "快捷描述", "append"), "原始要求\n\n快捷描述");
  assert.throws(() => applyRequirementDescription("", "快捷描述", "unknown"), /replace或append/);
  assert.throws(() => applyRequirementDescription("已有", "过长描述", "append", 4), /不能超过4/);
});

test("converts custom duration seconds to milliseconds", () => {
  assert.equal(durationToMilliseconds("37.5"), 37500);
  assert.equal(millisecondsToDurationInput(45000), "45");
});

test("keeps one generation action while analysis is handled automatically", () => {
  const base = { importing: false, generating: false, materialSelected: true, stage: 0, hasEdit: false };
  assert.deepEqual(resolvePrimaryWorkflowAction({ ...base, materialSelected: false }), { action: "choose", label: "选择素材" });
  assert.deepEqual(resolvePrimaryWorkflowAction(base), { action: "generate", label: "生成视频" });
  assert.deepEqual(resolvePrimaryWorkflowAction({ ...base, generating: true }), { action: "cancel", label: "停止生成" });
  assert.deepEqual(resolvePrimaryWorkflowAction({ ...base, hasEdit: true }), { action: "revise", label: "修改当前成片" });
  assert.deepEqual(resolvePrimaryWorkflowAction({ ...base, stage: 4 }), { action: "import", label: "导入剪映" });
});

test("builds a redacted clip context for natural-language revision", () => {
  const context = buildRevisionClipContext({
    timeline: { tracks: [
      { type: "video", clips: [{ id: "clip-1", source: "C:\\private\\one.mp4", source_start_ms: 1000, timeline_start_ms: 0, duration_ms: 3000 }] },
      { type: "subtitle", clips: [{ id: "sub-1", text: "完整句。", timeline_start_ms: 200, duration_ms: 2000 }] },
    ] },
  });

  assert.deepEqual(context, [{ clip_id: "clip-1", index: 1, duration_ms: 3000, source_start_ms: 1000, source: "one.mp4", text: "完整句。" }]);
  assert.doesNotMatch(JSON.stringify(context), /private/);
});

test("rejects duration outside the supported editing range", () => {
  assert.throws(() => durationToMilliseconds("4"), /5到600秒/);
  assert.throws(() => durationToMilliseconds("unknown"), /5到600秒/);
});

test("normalizes confirmed creative constraints before sending to host", () => {
  assert.deepEqual(
    normalizeCreativeConstraints([" 完整句优先 ", "完整句优先", "", null, "节奏自然"]),
    ["完整句优先", "节奏自然"],
  );
  assert.equal(normalizeCreativeConstraints(Array.from({ length: 20 }, (_, index) => `约束${index}`)).length, 12);
  assert.deepEqual(normalizeCreativeConstraints("完整句优先"), []);
});

test("keeps a running Agent event timer moving between host events", () => {
  const event = { status: "running", elapsedMs: 4000, createdAt: "2026-08-17T12:00:00.000Z" };

  assert.equal(getLiveAgentEventElapsedMs(event, Date.parse("2026-08-17T12:00:03.000Z"), true), 7000);
  assert.equal(getLiveAgentEventElapsedMs(event, Date.parse("2026-08-17T12:00:03.000Z"), false), 4000);
});

test("updates streamed Agent content without adding duplicate rows", () => {
  const first = { eventId: "run-response", detail: "正在生成", status: "running" };
  const completed = { eventId: "run-response", detail: "完整回复", status: "completed" };

  assert.deepEqual(upsertAgentEvent([first], completed), [completed]);
  assert.deepEqual(upsertAgentEvent([first], { eventId: "run-next" }), [first, { eventId: "run-next" }]);
});
