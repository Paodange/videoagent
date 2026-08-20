export default {
  /**
   * 提供静态资源，并在前端路由不存在时回退到单页应用入口。
   * @param {Request} request 当前HTTP请求。
   * @param {{ASSETS: {fetch: (request: Request) => Promise<Response>}}} env Sites静态资源绑定。
   * @returns {Promise<Response>} 静态资源或单页应用入口响应。
   */
  async fetch(request, env) {
    const response = await env.ASSETS.fetch(request);
    const acceptsHtml = request.headers.get("accept")?.includes("text/html");

    if (response.status !== 404 || !acceptsHtml || !["GET", "HEAD"].includes(request.method)) {
      return response;
    }

    const indexUrl = new URL(request.url);
    indexUrl.pathname = "/index.html";
    indexUrl.search = "";
    return env.ASSETS.fetch(new Request(indexUrl, request));
  },
};
