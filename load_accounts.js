// HTTP load generator. Input credentials and raw responses stay in ignored files.
const fs = require('node:fs');
const https = require('node:https');
const http = require('node:http');
const http2 = require('node:http2');
const {performance,monitorEventLoopDelay} = require('node:perf_hooks');
const eventLoop=monitorEventLoopDelay({resolution:20});eventLoop.enable();
const fixture = JSON.parse(fs.readFileSync(process.argv[2], 'utf8').replace(/^\uFEFF/, ''));
const endpoint = new URL(fixture.base);
const transport = endpoint.protocol === 'https:' ? https : http;
const agent = new transport.Agent({keepAlive:true,maxSockets:1100});
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const percentile = (items, fraction) => {
  const sorted = [...items].sort((a,b)=>a-b);
  return sorted.length ? Math.round(sorted[Math.ceil(sorted.length*fraction)-1]*100)/100 : null;
};
const samples = {polls:[],reservations:[],duplicates:[],replenishment:[]};
const h2 = fixture.http2 ? Array.from({length:fixture.accounts.length===1000?8:4},()=>http2.connect(endpoint.origin)) : [];
for (const session of h2) session.on('error',()=>{});
let streamIndex=0;
function request(path, body, token, timeout=35000) {
  if (h2.length) return new Promise(finish=>{
    const start=performance.now();
    let settled=false;
    const deadline=setTimeout(()=>{resolve({status:0,ms:performance.now()-start,error:'Absolute timeout'});stream?.destroy();},timeout);
    function resolve(value){if(!settled){settled=true;clearTimeout(deadline);finish(value);}}
    const headers={':path':'/api/'+path,':method':body===undefined?'GET':'POST'};
    if(token)headers.authorization='Bearer '+token;
    if(body!==undefined)headers['content-type']='application/json';
    let stream;
    try {stream=h2[streamIndex++%h2.length].request(headers);} catch(error) {
      return resolve({status:0,ms:performance.now()-start,error:error.code});
    }
    let status=0,timing;const chunks=[];
    stream.on('response',headers=>{status=headers[':status'];timing=headers['server-timing'];});
    stream.on('data',chunk=>chunks.push(chunk));
    stream.on('end',()=>{
      let data;try{data=JSON.parse(Buffer.concat(chunks));}catch{data={error:'Non-JSON response'};}
      resolve({status,ms:performance.now()-start,data,received:Date.now(),timing});
    });
    stream.on('error',error=>resolve({status:0,ms:performance.now()-start,error:error.code}));
    stream.on('close',()=>resolve({status:0,ms:performance.now()-start,error:'Stream closed without response'}));
    stream.setTimeout(timeout,()=>stream.destroy(new Error('Request timeout')));
    stream.end(body===undefined?undefined:JSON.stringify(body));
  });
  return new Promise(resolve => {
    const start = performance.now();
    const payload = body === undefined ? null : JSON.stringify(body);
    const headers = {};
    if (token) headers.Authorization = 'Bearer '+token;
    if (payload) {
      headers['Content-Type'] = 'application/json';
      headers['Content-Length'] = Buffer.byteLength(payload);
    }
    const req = transport.request(new URL('/api/'+path,endpoint),{
      agent,method:payload?'POST':'GET',headers,
    },response=>{
      const chunks=[];
      response.on('data',chunk=>chunks.push(chunk));
      response.on('end',()=>{
        let data;
        try { data=JSON.parse(Buffer.concat(chunks)); } catch { data={error:'Non-JSON response'}; }
        resolve({status:response.statusCode,ms:performance.now()-start,data,received:Date.now()});
      });
      response.on('error',error=>resolve({status:0,ms:performance.now()-start,error:error.code}));
    });
    req.setTimeout(timeout,()=>req.destroy(new Error('Request timeout')));
    req.on('error',error=>resolve({status:0,ms:performance.now()-start,error:error.code||error.message}));
    req.end(payload);
  });
}
async function main() {
  const count=fixture.accounts.length;
  if (![500,1000].includes(count)) throw Error('This acceptance run requires 500 or 1000 distinct accounts');
  if (new Set(fixture.accounts.map(account=>account.user)).size!==count) throw Error('Accounts must be distinct');
  const build=await request('client-config');
  if(build.status!==200 || (fixture.expectedBuild && build.data.build!==fixture.expectedBuild)) throw Error('Expected deployment is not live');
  const warm=await request('sessions',undefined,fixture.staffToken);
  if (warm.status!==200) throw Error('Origin did not warm successfully');
  const session=warm.data.find(item=>item.id===fixture.session);
  if (!session) throw Error('Load-test session missing');
  const publicSessions=await request('sessions');
  const clockSent=Date.now();
  const clock=await request('status?session='+publicSessions.data[0]?.id);
  if(clock.status!==200)throw Error('Could not calibrate release clock');
  const initialOffset=clock.data.serverTime-(clockSent+clock.received)/2;
  const start=clock.data.serverTime+15000;
  const localStart=start-initialOffset;
  const pollMs=fixture.pollMs||300;
  const configured=await request('session',{...session,session:session.id,starts:start,
    ends:0,capacity:100,held:0,paused:false,draft:false,reason:'Isolated account acceptance'},fixture.staffToken);
  if (configured.status!==200) throw Error('Could not configure isolated release');
  console.error('Configured scheduled release; starting observers.');
  let polling=true;
  const firstAvailable=Array(count).fill(null);
  const offsets=Array(count).fill(0);
  const feeds=[],states=Array(count).fill(null);
  let replenishing=false;
  const replenish=Array(count).fill(null);
  function openFeed(index){
    const stream=h2[streamIndex++%h2.length].request({':path':'/api/status-stream?session='+session.id,':method':'GET'});
    feeds.push(stream);let buffer='';
    stream.on('data',chunk=>{
      buffer+=chunk.toString();let end;
      while((end=buffer.indexOf('\n\n'))>=0){
        const frame=buffer.slice(0,end);buffer=buffer.slice(end+2);
        if(!frame.startsWith('data: '))continue;
        try{
          const data=JSON.parse(frame.slice(6));states[index]=data;
          samples.polls.push({account:index,status:200,received:Date.now(),ms:Math.max(0,Date.now()+initialOffset-data.serverTime)});
          if(replenishing&&data.remaining>0)replenish[index]??=Date.now();
        }catch{}
      }
    });
    stream.on('error',()=>samples.polls.push({account:index,status:0,ms:0}));
    stream.end();
  }
  if(fixture.sse){
    if(!h2.length)throw Error('SSE acceptance requires HTTP/2 transport');
    fixture.accounts.forEach((_,index)=>openFeed(index));
  }
  const renderTimer=fixture.sse?setInterval(()=>{
    states.forEach((data,index)=>{
      const serverNow=Date.now()+initialOffset;
      if(data&&!data.paused&&data.remaining>0&&serverNow>=data.starts)firstAvailable[index]??=serverNow-data.starts;
    });
  },100):null;
  const pollers=(fixture.sse?[]:fixture.accounts).map(async(_,index)=>{
    while (polling) {
      const sent=Date.now();
      const result=await request('status?session='+session.id);
      samples.polls.push({account:index,status:result.status,ms:result.ms,received:result.received});
      if (result.status===200) {
        offsets[index]=result.data.serverTime-(sent+result.received)/2;
        // Both clients render every 100 ms against the calibrated server clock.
        if (!result.data.paused && result.data.remaining>0 && Date.now()+offsets[index]>=result.data.starts) {
          firstAvailable[index] ??= Date.now()+offsets[index]-result.data.starts;
        }
      }
      await sleep(Math.max(0,pollMs-(Date.now()-sent)));
    }
  });
  await sleep(Math.max(0,localStart-Date.now()+1000));
  const readySubscribers=states.filter(Boolean).length;
  const gate=Date.now();
  const reservations=await Promise.all(fixture.accounts.map(async(account,index)=>{
    const result=await request('reserve',{session:session.id},account.token,fixture.reservationTimeoutMs||12000);
    samples.reservations.push({account:index,status:result.status,ms:result.ms,timing:result.timing,error:result.data?.error||result.error});
    return {index,...result};
  }));
  const reservationDuration=Date.now()-gate;
  console.error('Reservation gate finished:',reservationDuration,'ms');
  polling=false;
  await Promise.all(pollers);
  const winners=reservations.filter(item=>item.status===200);
  const duplicates=await Promise.all(winners.slice(0,10).map(async(item)=>{
    const result=await request('reserve',{session:session.id},fixture.accounts[item.index].token);
    const same=result.status===200&&result.data.code===item.data.code;
    samples.duplicates.push({account:item.index,status:result.status,same});
    return same;
  }));
  const full=await request('status?session='+session.id);
  if(fixture.sse){
    const deadline=Date.now()+5000;
    while(states.some(data=>!data||data.remaining!==0)&&Date.now()<deadline)await sleep(50);
  }
  const subscribersSawFull=!fixture.sse||states.every(data=>data&&data.remaining===0);
  let watch=true;
  const watchers=(fixture.sse?[]:fixture.accounts).map(async(_,index)=>{
    while(watch) {
      const result=await request('status?session='+session.id);
      if (result.status===200&&result.data.remaining>0) replenish[index]??=Date.now();
      samples.replenishment.push({account:index,status:result.status,ms:result.ms});
      await sleep(pollMs);
    }
  });
  await sleep(1200);
  replenishing=true;
  const updateStarted=Date.now();
  const update=await request('session',{...session,session:session.id,starts:start,
    ends:0,capacity:150,held:0,paused:false,draft:false,reason:'Acceptance replenishment'},fixture.staffToken);
  const updateFinished=Date.now();
  await sleep(2500);
  watch=false;
  await Promise.all(watchers);
  if(renderTimer)clearInterval(renderTimer);
  feeds.forEach(stream=>stream.close());
  const statusCounts={};
  for (const item of reservations) statusCounts[item.status]=(statusCounts[item.status]||0)+1;
  const report={
    when:new Date().toISOString(),base:fixture.base,session:session.id,accounts:count,
    build:build.data.build,
    reservationTimeoutMs:fixture.reservationTimeoutMs||12000,
    ...(fixture.sse?{readySubscribers,subscribersSawFull}:{}),
    method:`${count} pre-created authenticated accounts; ${h2.length?`HTTP/2 over ${h2.length} connections`:'HTTP/1.1'}; one simultaneous reservation gate; ${fixture.sse?`${count} independent SSE subscriptions and 100ms client rendering`:`public status polling every ${pollMs} ms`}; no reservation retry`,
    loadGenerator:{eventLoopMaxMs:Math.round(eventLoop.max/1e6),eventLoopP99Ms:Math.round(eventLoop.percentile(99)/1e6)},
    reservations:{statuses:statusCounts,success:winners.length,uniqueCodes:new Set(winners.map(item=>item.data.code)).size,
      p50Ms:percentile(reservations.map(item=>item.ms),.5),p95Ms:percentile(reservations.map(item=>item.ms),.95),
      p99Ms:percentile(reservations.map(item=>item.ms),.99),maxMs:Math.round(Math.max(...reservations.map(item=>item.ms))),durationMs:reservationDuration},
    scheduledTransition:{observed:firstAvailable.filter(value=>value!==null).length,
      withinOneSecond:firstAvailable.filter(value=>value!==null&&value<=1000).length,
      p99Ms:percentile(firstAvailable.filter(value=>value!==null),.99)},
    polls:{requests:samples.polls.length,errors:samples.polls.filter(item=>item.status!==200).length,
      p99Ms:percentile(samples.polls.map(item=>item.ms),.99)},
    stock:{status:full.status,remaining:full.data?.remaining},
    duplicateReplay:{checked:duplicates.length,passed:duplicates.filter(Boolean).length},
    replenishment:{validBaseline:full.status===200&&full.data.remaining===0&&subscribersSawFull,status:update.status,updateRequestMs:updateFinished-updateStarted,
      observed:replenish.filter(Boolean).length,
      withinOneSecondOfUpdateResponse:replenish.filter(value=>value&&value-updateFinished<=1000).length,
      p99FromResponseMs:percentile(replenish.filter(Boolean).map(value=>Math.max(0,value-updateFinished)),.99)},
  };
  const closed=await request('session',{...session,session:session.id,starts:start,
    ends:0,capacity:150,held:0,paused:true,draft:true,reason:'Acceptance complete'},fixture.staffToken);
  report.isolatedSessionHidden=closed.status===200;
  const finalBuild=await request('client-config');
  report.sameDeployment=finalBuild.status===200&&finalBuild.data.build===build.data.build;
  report.acceptance={
    repliesPassed:statusCounts[200]===100&&statusCounts[409]===count-100&&report.reservations.maxMs<report.reservationTimeoutMs,
    stockPassed:winners.length===100&&report.reservations.uniqueCodes===100&&full.status===200&&full.data.remaining===0,
    replayPassed:duplicates.length===10&&duplicates.every(Boolean),
    automaticStatePassed:report.scheduledTransition.withinOneSecond===count&&report.replenishment.validBaseline&&report.replenishment.withinOneSecondOfUpdateResponse===count,
    measurementValid:report.sameDeployment&&report.loadGenerator.eventLoopMaxMs<2000&&(!fixture.sse||(readySubscribers===count&&subscribersSawFull)),
  };
  report.acceptance.passed=Object.values(report.acceptance).every(Boolean)&&report.isolatedSessionHidden;
  fs.writeFileSync(process.argv[3],JSON.stringify({report,samples},null,2));
  console.log(JSON.stringify(report,null,2));
  agent.destroy();
  h2.forEach(session=>session.destroy());
}
main().catch(error=>{console.error(error.message);agent.destroy();h2.forEach(session=>session.destroy());process.exitCode=1;});
