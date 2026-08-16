import assert from "node:assert/strict";
import test from "node:test";

import {
  durationToMilliseconds,
  millisecondsToDurationInput,
  normalizeCreativeConstraints,
  resolvePrimaryWorkflowAction,
} from "../src/creation-options.js";

test("converts custom duration seconds to milliseconds", () => {
  assert.equal(durationToMilliseconds("37.5"), 37500);
  assert.equal(millisecondsToDurationInput(45000), "45");
});

test("advances the fixed primary action through scan analysis and planning", () => {
  const base = { importing: false, generating: false, materialSelected: true, stage: 0, hasNarrativePlan: false, hasEdit: false, analysisReady: false, creationSettingsConfirmed: false };
  assert.deepEqual(resolvePrimaryWorkflowAction({ ...base, materialSelected: false }), { action: "choose", label: "选择素材" });
  assert.deepEqual(resolvePrimaryWorkflowAction(base), { action: "analyze", label: "分析素材" });
  assert.deepEqual(resolvePrimaryWorkflowAction({ ...base, analysisReady: true }), { action: "suggest", label: "AI 完善创作需求" });
  assert.deepEqual(resolvePrimaryWorkflowAction({ ...base, analysisReady: true, creationSettingsConfirmed: true }), { action: "plan", label: "生成叙事方案" });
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
