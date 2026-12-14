// Local HTTP entry point. Business writes remain in the Python transaction service.
const http = require('node:http');
const net = require('node:net');
const {monitorEventLoopDelay} = require('node:perf_hooks');
const loopDelay = monitorEventLoopDelay({resolution: 10});
loopDelay.enable();
const statusHistogram = new Uint32Array(60001);
let statusCount = 0, statusMax = 0;
const backendPort = Number(process.env.BACKEND_PORT);
const gatewayKey = process.env.GATEWAY_KEY;
const statusPort = Number(process.env.STATUS_PORT);
const edgeBinary=process.env.EDGE_BINARY;
let edge;
const statusAgent = new http.Agent({keepAlive: false, maxSockets: 2});
const agent = new http.Agent({keepAlive: true, maxSockets: 32, maxFreeSockets:32, timeout:10000});
const cache = new Map();
const pending = new Map();
const readers = new Map();
let generation = 0;
let readLimit = 30000;
let readWindow = 10;
const runtime = {total: 0, errors: 0, active: 0, durations: [], cursor: 0, recentErrors: [], statusDurations: [], statusCursor: 0};
function runtimeSnapshot() {
  const now = performance.now();
  runtime.recentErrors = runtime.recentErrors.filter(value => now-value<60000);
  const sorted = [...runtime.durations].sort((a,b)=>a-b);
  const statusSorted = [...runtime.statusDurations].sort((a,b)=>a-b);
  let cumulative=0,lifetimeP99=0;
  for(let index=0;index<statusHistogram.length;index++){cumulative+=statusHistogram[index];if(cumulative>=Math.ceil(statusCount*.99)){lifetimeP99=index;break;}}
  return {requests: runtime.total, errors: runtime.errors, errorsLastMinute: runtime.recentErrors.length,
    active: runtime.active, sampleSize: sorted.length,
    responseP99Ms: sorted.length ? Math.round(sorted[Math.ceil(sorted.length*.99)-1]*100)/100 : 0,
    statusSampleSize: statusSorted.length,
    statusResponseP99Ms: statusSorted.length ? Math.round(statusSorted[Math.ceil(statusSorted.length*.99)-1]*100)/100 : 0,
    statusLifetimeRequests: statusCount, statusLifetimeP99Ms: lifetimeP99, statusLifetimeMaxMs: statusMax,
    eventLoopP99Ms: Math.round(loopDelay.percentile(99)/1e4)/100, eventLoopMaxMs: Math.round(loopDelay.max/1e4)/100,
    edge:edgeBinary?(process.env.EDGE_KIND==='go'?'go':'caddy'):'node'};
}

function updatePolicy(headers) {
  const limit = Number(headers['x-read-limit']);
  const window = Number(headers['x-read-window']);
  if (limit > 0 && window > 0) {readLimit = limit; readWindow = window;}
}

function limited(ip) {
  const now = performance.now();
  let bucket = readers.get(ip);
  if (!bucket) {
    bucket = {times: [], head: 0, last: now};
    readers.set(ip, bucket);
  }
  while (bucket.head < bucket.times.length && now - bucket.times[bucket.head] >= readWindow * 1000) bucket.head++;
  if (bucket.head > 4096) {
    bucket.times = bucket.times.slice(bucket.head);
    bucket.head = 0;
  }
  bucket.last = now;
  if (bucket.times.length - bucket.head >= readLimit) {
    return Math.max(1, Math.ceil(readWindow - (now - bucket.times[bucket.head]) / 1000));
  }
  bucket.times.push(now);
  return 0;
}

function json(response, status, data, extra = {}) {
  const body = Buffer.from(JSON.stringify(data));
  const edgePolicy=process.env.EDGE_KIND==='go'?{'X-Edge-Read-Limit':readLimit,'X-Edge-Read-Window':readWindow}:{};
  response.writeHead(status, {'Content-Type': 'application/json; charset=utf-8',...edgePolicy,
    'Cache-Control': 'no-store', 'Content-Length': body.length, ...extra});
  response.end(body);
}

function loadStatus(path) {
  const current = generation;
  return new Promise((resolve, reject) => {
    const request = http.get({hostname: '127.0.0.1', port: statusPort, path,
      headers: {'X-Gateway-Key': gatewayKey}, agent: statusAgent}, response => {
      updatePolicy(response.headers);
      const chunks = [];
      response.on('data', chunk => chunks.push(chunk));
      response.on('end', () => {
        try {
          const result = {status: response.statusCode, data: JSON.parse(Buffer.concat(chunks).toString())};
          if (result.status === 200 && current === generation) {
            if (cache.size >= 1024) cache.delete(cache.keys().next().value);
            cache.set(path, {result, expires: performance.now() + 100});
          }
          resolve(result);
        } catch (error) {reject(error);}
      });
      response.on('error', reject);
    });
    request.setTimeout(5000, () => request.destroy(new Error('Status timeout')));
    request.on('error', reject);
  });
}

const streams=require('./status_stream').createStatusStreams(id=>loadStatus('/api/status?session='+id));
const reservationIngress=require('./reservation_ingress').createReservationIngress({port:backendPort,key:gatewayKey,agent,reply:json,
  invalidate(){generation++;cache.clear();streams.refreshAll();}});
const server = http.createServer(async (request, response) => {
  const started = performance.now();
  runtime.active++;
  let recorded = false;
  function record() {
    if (recorded) return;
    recorded = true;
    runtime.active--;
    runtime.total++;
    if (response.statusCode>=500) {runtime.errors++; runtime.recentErrors.push(performance.now());}
    runtime.durations[runtime.cursor] = performance.now()-started;
    runtime.cursor = (runtime.cursor+1)%1024;
    if (url?.pathname === '/api/status') {
      const elapsed=performance.now()-started;
      runtime.statusDurations[runtime.statusCursor] = elapsed;
      runtime.statusCursor = (runtime.statusCursor+1)%1024;
      statusHistogram[Math.min(60000,Math.ceil(elapsed))]++;
      statusCount++;statusMax=Math.max(statusMax,elapsed);
    }
  }
  response.once('finish',record);
  response.once('close',record);
  let url;
  try {url = new URL(request.url, 'http://localhost');}
  catch {return json(response, 400, {error: '请求地址不正确'});}
  const headers = {...request.headers};
  delete headers['x-reservation-batch-key'];
  delete headers['x-gateway-key'];
  delete headers['x-client-ip'];
  const remote = request.socket.remoteAddress;
  const isLoopback = ['127.0.0.1','::1','::ffff:127.0.0.1'].includes(remote);
  const cloudflare = process.env.TRUST_CLOUDFLARE === '1';
  const trusted = isLoopback && (cloudflare || edgeBinary || process.env.TRUST_PROXY === '1');
  const forwarded = request.headers[cloudflare ? 'cf-connecting-ip' : 'x-real-ip'];
  const clientIp = trusted && typeof forwarded === 'string' && net.isIP(forwarded) ? forwarded : remote;
  headers['X-Gateway-Key'] = gatewayKey;
  headers['X-Client-IP'] = clientIp;
  if(url.pathname.startsWith('/internal/'))return json(response,404,{error:'接口不存在'});
  if(process.env.TURSO_DATABASE_URL&&request.method==='POST'&&url.pathname==='/api/reserve')return reservationIngress.accept(request,response,clientIp);
  const publicRead = request.method === 'GET' && ['/api/status', '/api/sessions','/api/status-stream'].includes(url.pathname) && !headers.authorization;
  if (publicRead) {
    const retry = limited(clientIp);
    if (retry) return json(response, 429, {error: '操作过于频繁，请稍后重试', retryAfter: retry}, {'Retry-After': retry});
    headers['X-Gateway-Key'] = gatewayKey;
  }
  if(publicRead&&url.pathname==='/api/status-stream')return streams.subscribe(url.searchParams.get('session')||'1',response);
  if (publicRead && url.pathname === '/api/status') {
    try {
      const key = url.pathname + url.search;
      let result = cache.get(key);
      if (!result || result.expires <= performance.now()) {
        let task = pending.get(key);
        if (!task) {
          task = loadStatus(key);
          pending.set(key, task);
          task.finally(() => {if (pending.get(key) === task) pending.delete(key);}).catch(() => {});
        }
        result = {result: await task};
      }
      const value = result.result;
      return json(response, value.status, value.status === 200 ? {...value.data, serverTime: Date.now()} : value.data,
        {'Server-Timing': 'status;dur='+(performance.now()-started).toFixed(2)});
    } catch (error) {
      return json(response, 503, {error: '状态服务暂时不可用，请重试'});
    }
  }
  // Stream existing endpoints and files without buffering whole exports in memory.
  headers.connection = 'keep-alive';
  let socketAssigned=performance.now();
  const upstream = http.request({hostname: '127.0.0.1', port: backendPort,
    path: request.url, method: request.method, headers, agent}, source => {
    updatePolicy(source.headers);
    if (request.method === 'POST' && source.statusCode >= 200 && source.statusCode < 300) {
      generation++;
      cache.clear();
      streams.refreshAll();
    }
    const outputHeaders = {...source.headers};
    outputHeaders['server-timing']=(outputHeaders['server-timing']?outputHeaders['server-timing']+', ':'')+'upstream;dur='+(performance.now()-started).toFixed(1)+', pool;dur='+(socketAssigned-started).toFixed(1);
    if(process.env.EDGE_KIND==='go'){
      outputHeaders['X-Edge-Read-Limit']=readLimit;
      outputHeaders['X-Edge-Read-Window']=readWindow;
    }
    delete outputHeaders['x-read-limit'];
    delete outputHeaders['x-read-window'];
    if (url.pathname==='/api/health' && source.statusCode===200) {
      const chunks=[];
      source.on('data',chunk=>chunks.push(chunk));
      source.on('end',()=>{
        try {
          const health=JSON.parse(Buffer.concat(chunks).toString());
          const http=runtimeSnapshot();
          if (http.errorsLastMinute>50) health.alerts.push('最近1分钟服务错误超过50次');
          json(response,200,{...health,http});
        } catch {json(response,503,{error:'运行状态读取失败'});}
      });
      return;
    }
    response.writeHead(source.statusCode, outputHeaders);
    source.pipe(response);
    source.on('error', () => response.destroy());
  });
  upstream.setTimeout(30000, () => upstream.destroy(new Error('Backend timeout')));
  upstream.on('socket',()=>{socketAssigned=performance.now();});
  upstream.on('error', () => {
    if (!response.headersSent) json(response, 503, {error: '服务暂时不可用，请重试'});
    else response.destroy();
  });
  request.on('aborted', () => upstream.destroy());
  request.pipe(upstream);
});
server.requestTimeout = 15000;
server.headersTimeout = 15000;
server.listen({port: edgeBinary?0:Number(process.env.FRONTEND_PORT || 8000), host: process.env.APP_BIND || '127.0.0.1', backlog: 2147483647}, async () => {
  try{
    if(edgeBinary)edge=await require('./edge')[process.env.EDGE_KIND==='go'?'startNative':'start'](edgeBinary,server.address().port,Number(process.env.FRONTEND_PORT||8000));
    console.log(edge?edge.port:server.address().port);
  }catch(error){console.error(error);server.close();process.exit(1);}
});
setInterval(() => {
  const now = performance.now();
  for (const [key, value] of readers) if (now - value.last > 60000) readers.delete(key);
  for (const [key, value] of cache) if (value.expires < now) cache.delete(key);
}, 30000).unref();
process.stdin.resume();
process.stdin.on('end', () => {reservationIngress.close();streams.close();agent.destroy();statusAgent.destroy();if(edge)edge.close();server.close(); server.closeAllConnections();});
