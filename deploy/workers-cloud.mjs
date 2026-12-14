// Keep the original public address while the application runs entirely in Render.
export { OriginRelay } from './workers-relay.mjs';

export default {
  async fetch(request) {
    const incoming = new URL(request.url);
    const target = new URL('https://shiji-reservation.onrender.com');
    target.pathname = incoming.pathname;
    target.search = incoming.search;
    const headers = new Headers(request.headers);
    headers.delete('host');
    return fetch(new Request(target, {
      method: request.method,
      headers,
      body: request.body,
      duplex: 'half',
      redirect: 'manual',
    }));
  },
};
