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

test("keeps one generation action while analysis is handled automatically", () => {
  const base = { importing: false, generating: false, materialSelected: true, stage: 0, hasEdit: false };
  assert.deepEqual(resolvePrimaryWorkflowAction({ ...base, materialSelected: false }), { action: "choose", label: "选择素材" });
  assert.deepEqual(resolvePrimaryWorkflowAction(base), { action: "generate", label: "生成视频" });
  assert.deepEqual(resolvePrimaryWorkflowAction({ ...base, generating: true }), { action: "cancel", label: "停止生成" });
  assert.deepEqual(resolvePrimaryWorkflowAction({ ...base, hasEdit: true }), { action: "regenerate", label: "重新生成视频" });
  assert.deepEqual(resolvePrimaryWorkflowAction({ ...base, stage: 4 }), { action: "import", label: "导入剪映" });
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
