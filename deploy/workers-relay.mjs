const relayPath = '/_shiji_origin_connect';
const hopHeaders = ['connection', 'content-length', 'host', 'keep-alive',
  'proxy-authorization', 'te', 'trailer', 'transfer-encoding', 'upgrade',
  'x-client-ip', 'x-forwarded-for', 'x-gateway-key', 'x-real-ip'];
const limit = 16 * 1024 * 1024;

function failure(status = 503, error = '门店服务暂时不可用，请稍后重试') {
  return Response.json({error}, {status, headers: {'Cache-Control': 'no-store'}});
}

function frame(metadata, body) {
  const header = new TextEncoder().encode(JSON.stringify(metadata));
  const bytes = new Uint8Array(4 + header.length + body.byteLength);
  new DataView(bytes.buffer).setUint32(0, header.length);
  bytes.set(header, 4);
  bytes.set(new Uint8Array(body), 4 + header.length);
  return bytes;
}

function parseFrame(message) {
  const length = new DataView(message).getUint32(0);
  if (length > 65536 || length > message.byteLength - 4) throw Error('Invalid frame');
  const meta = JSON.parse(new TextDecoder().decode(new Uint8Array(message, 4, length)));
  return [meta, new Uint8Array(message, 4 + length)];
}

export class OriginRelay {
  constructor(state, env) {
    this.state = state;
    this.env = env;
    this.pending = new Map();
  }

  async fetch(request) {
    const url = new URL(request.url);
    if (url.pathname === relayPath) {
      const expected = this.env.SHIJI_CONNECTOR_KEY;
      const presented = request.headers.get('authorization');
      if (!expected || !presented || !/^Bearer [A-Za-z0-9_-]+$/.test(presented) ||
          presented.length !== expected.length + 7 ||
          !crypto.subtle.timingSafeEqual(new TextEncoder().encode(presented),
            new TextEncoder().encode('Bearer ' + expected))) return failure(403, '连接未授权');
      if (request.headers.get('upgrade')?.toLowerCase() !== 'websocket') return failure(426);
      for (const socket of this.state.getWebSockets()) socket.close(1012, 'Connector replaced');
      const [client, server] = Object.values(new WebSocketPair());
      this.state.acceptWebSocket(server);
      return new Response(null, {status: 101, webSocket: client});
    }

    const socket = this.state.getWebSockets().find(item => item.readyState === 1);
    if (!socket || this.pending.size >= 32) return failure();
    if (Number(request.headers.get('content-length')) > limit) return failure(413, '请求文件过大');
    const headers = new Headers(request.headers);
    for (const name of hopHeaders) headers.delete(name);
    const body = await request.arrayBuffer();
    if (body.byteLength > limit) return failure(413, '请求文件过大');
    const id = crypto.randomUUID();
    const payload = frame({id, method: request.method, path: url.pathname + url.search,
      headers: [...headers]}, body);
    return new Promise(resolve => {
      const finish = (response) => {
        clearTimeout(timer);
        this.pending.delete(id);
        resolve(response);
      };
      const timer = setTimeout(() => finish(failure(504)), 20_000);
      this.pending.set(id, {socket, finish});
      try { socket.send(payload); } catch { finish(failure()); }
    });
  }

  webSocketMessage(socket, message) {
    try {
      if (!(message instanceof ArrayBuffer) || message.byteLength > limit + 65540) return;
      const [meta, body] = parseFrame(message);
      const request = this.pending.get(meta.id);
      if (!request || request.socket !== socket) return;
      const headers = new Headers(meta.headers);
      for (const name of hopHeaders) headers.delete(name);
      request.finish(new Response(body.length ? body : null, {status: meta.status, headers}));
    } catch {
      socket.close(1011, 'Invalid origin response');
    }
  }

  webSocketClose(socket) {
    for (const request of this.pending.values()) {
      if (request.socket === socket) request.finish(failure());
    }
  }

  webSocketError(socket) {
    this.webSocketClose(socket);
  }
}

export default {
  fetch(request, env) {
    return env.ORIGIN_RELAY.getByName('shiji').fetch(request);
  },
};
