import assert from "node:assert/strict";
import test from "node:test";

import {
  durationToMilliseconds,
  millisecondsToDurationInput,
  normalizeCreativeConstraints,
} from "../src/creation-options.js";

test("converts custom duration seconds to milliseconds", () => {
  assert.equal(durationToMilliseconds("37.5"), 37500);
  assert.equal(millisecondsToDurationInput(45000), "45");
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
