// Public HTTPS entry. The VPC binding only routes to the Shiji origin service.
const origin = 'http://127.0.0.1:8143';

export default {
  async fetch(request, env) {
    const incoming = new URL(request.url);
    const target = new URL(origin);
    target.pathname = incoming.pathname;
    target.search = incoming.search;
    const headers = new Headers(request.headers);
    headers.delete('host');
    headers.delete('x-real-ip');
    headers.delete('x-forwarded-for');
    headers.delete('x-client-ip');
    headers.delete('x-gateway-key');
    const proxyRequest = new Request(target, {
      method: request.method,
      headers,
      body: request.body,
      duplex: 'half',
      redirect: 'manual',
    });
    try {
      return await env.SHIJI_ORIGIN.fetch(proxyRequest);
    } catch {
      return Response.json({error:'服务暂时无法连接，请稍后重试'}, {
        status: 503,
        headers: {'Cache-Control':'no-store'},
      });
    }
  },
};
