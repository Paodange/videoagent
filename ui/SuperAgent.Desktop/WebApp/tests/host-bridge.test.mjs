import assert from "node:assert/strict";
import test from "node:test";

import { postHostMessage } from "../src/host-bridge.js";

test("普通浏览器中不静默伪装为已发送宿主消息", () => {
  assert.equal(postHostMessage("choose-materials", {}, undefined), false);
});

test("WebView2 宿主存在时发送结构化消息", () => {
  const messages = [];
  const webview = { postMessage: (message) => messages.push(message) };

  assert.equal(postHostMessage("choose-materials", { source: "workspace" }, webview), true);
  assert.deepEqual(messages, [{ type: "choose-materials", source: "workspace" }]);
});
