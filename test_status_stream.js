const assert=require('node:assert/strict');
const {EventEmitter}=require('node:events');
const {createStatusStreams}=require('./status_stream');
const sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
class Response extends EventEmitter{
  constructor(){super();this.frames=[];this.writableLength=0;this.destroyed=false;}
  writeHead(status,headers){this.status=status;this.headers=headers;}
  flushHeaders(){}
  write(frame){this.frames.push(frame);return true;}
  end(){this.destroyed=true;this.emit('close');}
  destroy(){this.end();}
  values(){return this.frames.filter(frame=>frame.startsWith('data: ')).map(frame=>JSON.parse(frame.slice(6)));}
}
(async()=>{
  let reads=0,remaining=100;
  const starts=Date.now()+500;
  const service=createStatusStreams(async()=>{reads++;return {status:200,data:{id:1,starts,remaining,paused:0}};});
  const subscribers=Array.from({length:500},()=>new Response());
  for(const response of subscribers)service.subscribe('1',response);
  await sleep(20);
  assert.equal(reads,1,'500 simultaneous subscriptions share one DB read');
  assert.ok(subscribers.every(response=>response.values().at(-1).remaining===100));
  await sleep(550);
  assert.ok(subscribers.every(response=>response.values().some(value=>value.serverTime>=starts)),'Scheduled release pushes to every subscriber');
  remaining=0;service.refreshAll();await sleep(10);
  assert.ok(subscribers.every(response=>response.values().at(-1).remaining===0));
  remaining=50;service.refreshAll();await sleep(10);
  assert.ok(subscribers.every(response=>response.values().at(-1).remaining===50),'Replenishment reaches every subscriber');
  const slow=subscribers[0];slow.writableLength=70000;
  remaining=51;service.refreshAll();await sleep(10);assert.equal(slow.destroyed,true);
  const invalid=new Response();service.subscribe('-1',invalid);assert.equal(invalid.status,400);
  service.close();assert.ok(subscribers.every(response=>response.destroyed));
  console.log('PASS: 500 SSE subscribers share reads, timed release, sold-out and replenishment broadcasts, slow-client protection and cleanup');
})().catch(error=>{console.error(error);process.exitCode=1;});
