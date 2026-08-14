import assert from "node:assert/strict";
import test from "node:test";

import {
  durationToMilliseconds,
  millisecondsToDurationInput,
} from "../src/creation-options.js";

test("converts custom duration seconds to milliseconds", () => {
  assert.equal(durationToMilliseconds("37.5"), 37500);
  assert.equal(millisecondsToDurationInput(45000), "45");
});

test("rejects duration outside the supported editing range", () => {
  assert.throws(() => durationToMilliseconds("4"), /5到600秒/);
  assert.throws(() => durationToMilliseconds("unknown"), /5到600秒/);
});
