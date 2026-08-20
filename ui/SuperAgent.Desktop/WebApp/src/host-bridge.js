/**
 * 向 WPF WebView2 宿主发送原生能力或视频工作流请求。
 * @param {string} type 原生能力的消息类型。
 * @param {Record<string, unknown>} payload 传给桌面宿主的业务上下文。
 * @param {{postMessage: (message: Record<string, unknown>) => void} | undefined} webview WebView2 消息宿主；测试时可注入替身。
 * @returns {boolean} 消息成功交给桌面宿主时返回 true；普通浏览器预览中返回 false。
 */
export function postHostMessage(type, payload = {}, webview = globalThis.window?.chrome?.webview) {
  if (!webview) return false;
  webview.postMessage({ type, ...payload });
  return true;
}
