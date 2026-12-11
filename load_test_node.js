// Independent client implementation of the original HTTP/1.0 short-connection
// workload. No connection reuse, retries, response sampling or warm-up exclusion.
const net=require('node:net');
const {performance,monitorEventLoopDelay}=require('node:perf_hooks');
const port=Number(process.argv[2]),mixed=process.argv.includes('--mixed'),clients=Number(process.env.LOAD_CLIENTS||1000),userOffset=Number(process.env.LOAD_OFFSET||0),coordinated=process.env.LOAD_COORDINATED==='1';
const signals=new Set(),waiters=new Map();
if(coordinated)process.on('message',message=>{const resolve=waiters.get(message.phase);if(resolve){waiters.delete(message.phase);resolve();}else signals.add(message.phase);});
function signal(phase){if(signals.delete(phase))return Promise.resolve();return new Promise(resolve=>waiters.set(phase,resolve));}
const sleep=ms=>new Promise(resolve=>setTimeout(resolve,Math.max(0,ms)));
const histogram=monitorEventLoopDelay({resolution:10});histogram.enable();
function connection(){return new Promise((resolve,reject)=>{const socket=net.connect({host:'127.0.0.1',port});socket.setTimeout(60000,()=>socket.destroy(Error('timeout')));socket.once('error',reject);socket.once('connect',()=>resolve(socket));});}
function exchange(socket,text){return new Promise((resolve,reject)=>{const chunks=[];socket.on('data',chunk=>chunks.push(chunk));socket.once('error',reject);socket.once('end',()=>{const response=Buffer.concat(chunks).toString();const cut=response.indexOf('\r\n\r\n');socket.destroy();resolve({status:Number(response.split(' ')[1]),body:response.slice(cut+4)});});socket.write(text);});}
function percentile(values,ratio){const sorted=[...values].sort((a,b)=>a-b);return Math.round(sorted[Math.max(0,Math.floor(sorted.length*ratio)-1)]*100)/100;}
function statuses(items){const result={};for(const item of items)result[item.status]=(result[item.status]||0)+1;return result;}
async function run(){
  if(coordinated){process.send({phase:'boot'});await signal('start');}
  let stop=false,release;const gate=new Promise(resolve=>release=resolve);const polls=[],failures={};
  async function poller(){while(!stop){const started=performance.now();let connected=started,status=0;try{const socket=await connection();connected=performance.now();const response=await exchange(socket,'GET /api/status?session=1 HTTP/1.0\r\nHost: localhost\r\n\r\n');status=response.status;if(status===200){const data=JSON.parse(response.body);if(!Number.isFinite(data.serverTime)||!Number.isInteger(data.remaining)||data.remaining<0||data.remaining>100)throw Error('Invalid status payload');}}catch(error){status=0;const key=error.code||error.message;failures[key]=(failures[key]||0)+1;}const end=performance.now();polls.push({status,ms:end-started,connectMs:connected-started,responseMs:end-connected});await sleep(500-(end-started));}}
  const polling=mixed?Array.from({length:clients},()=>poller()):[];
  if(mixed)await sleep(1000);
  let ready=0;const sockets=await Promise.all(Array.from({length:clients},async()=>{try{const socket=await connection();ready++;return socket;}catch{return null;}}));
  const requests=sockets.map((socket,i)=>(async()=>{if(!socket)return {status:0,ms:0};await gate;const start=performance.now();const body=JSON.stringify({session:1,user:'load-'+(userOffset+i)});try{const result=await exchange(socket,'POST /api/reserve HTTP/1.0\r\nHost: localhost\r\nContent-Type: application/json\r\nContent-Length: '+Buffer.byteLength(body)+'\r\n\r\n'+body);return {status:result.status,body:JSON.parse(result.body),ms:performance.now()-start};}catch(error){return {status:0,ms:performance.now()-start,error:error.code||error.message};}})());
  if(coordinated){process.send({phase:'ready'});await signal('release');}
  release();const results=await Promise.all(requests);
  if(coordinated){process.send({phase:'done'});await signal('finish');}
  if(mixed)await sleep(1000);stop=true;await Promise.all(polling);histogram.disable();
  const times=results.filter(r=>r.status).map(r=>r.ms);
  const report={clients,connectionsReady:ready,release:'all connected clients released by one event',statuses:statuses(results),uniqueCodes:new Set(results.filter(r=>r.status===200).map(r=>r.body.code)).size,latencyMs:{p50:percentile(times,.5),p95:percentile(times,.95),p99:percentile(times,.99),max:Math.max(...times)},clientImplementation:'Node.js net, HTTP/1.0, a new TCP connection per status query',generatorEventLoopP99Ms:Math.round(histogram.percentile(99)/1e4)/100};
  if(mixed){const times=polls.map(r=>r.ms);report.polling={clients,intervalMs:500,requests:polls.length,statuses:statuses(polls),failures,p99Ms:percentile(times,.99),maxMs:Math.max(...times),connectP99Ms:percentile(polls.map(r=>r.connectMs),.99),responseP99Ms:percentile(polls.map(r=>r.responseMs),.99)};}
  report._samples={status:polls,reservations:results};
  if(coordinated)process.send({phase:'report',report},()=>process.disconnect());
  else console.log(JSON.stringify(report));
}
run().catch(error=>{console.error(error);process.exitCode=1;});
