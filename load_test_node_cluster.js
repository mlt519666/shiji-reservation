// Same total client count, shared parent barriers, pooled raw samples.
const {fork}=require('node:child_process');
const path=require('node:path');
const port=process.argv[2],count=Number(process.argv[3]),mixed=process.argv.includes('--mixed');
const children=[],reports=[],phases={boot:0,ready:0,done:0};let offset=0,failed=false;
function fail(error){if(failed)return;failed=true;for(const child of children)child.kill();console.error(error);process.exitCode=1;}
function statuses(rows){const result={};for(const row of rows)result[row.status]=(result[row.status]||0)+1;return result;}
function percentile(values,p){values=[...values].sort((a,b)=>a-b);return Math.round(values[Math.max(0,Math.floor(values.length*p)-1)]*100)/100;}
function finish(){
  const reservations=reports.flatMap(r=>r._samples.reservations),polls=reports.flatMap(r=>r._samples.status),times=reservations.filter(r=>r.status).map(r=>r.ms),failures={};
  for(const report of reports)for(const [key,value] of Object.entries(report.polling?.failures||{}))failures[key]=(failures[key]||0)+value;
  const result={clients:1000,connectionsReady:reports.reduce((sum,r)=>sum+r.connectionsReady,0),generators:count,release:'all 1000 connected clients released by one shared parent IPC barrier',statuses:statuses(reservations),uniqueCodes:new Set(reservations.filter(r=>r.status===200).map(r=>r.body.code)).size,latencyMs:{p50:percentile(times,.5),p95:percentile(times,.95),p99:percentile(times,.99),max:Math.max(...times)},clientImplementation:'Node.js net, HTTP/1.0, a new TCP connection per status query; '+count+' generator processes',generatorWorkerEventLoopP99Ms:reports.map(r=>r.generatorEventLoopP99Ms),_samples:{status:polls,reservations}};
  if(mixed)result.polling={clients:1000,intervalMs:500,requests:polls.length,statuses:statuses(polls),failures,p99Ms:percentile(polls.map(r=>r.ms),.99),maxMs:Math.max(...polls.map(r=>r.ms)),connectP99Ms:percentile(polls.map(r=>r.connectMs),.99),responseP99Ms:percentile(polls.map(r=>r.responseMs),.99)};
  console.log(JSON.stringify(result));
}
for(let i=0;i<count;i++){
  const clients=Math.floor(1000/count)+(i<1000%count?1:0);
  const child=fork(path.join(__dirname,'load_test_node.js'),[port,...(mixed?['--mixed']:[])],{env:{...process.env,LOAD_CLIENTS:String(clients),LOAD_OFFSET:String(offset),LOAD_COORDINATED:'1'},windowsHide:true,stdio:['ignore','ignore','pipe','ipc']});
  offset+=clients;children.push(child);let errors='';
  child.stderr.on('data',value=>{errors=(errors+value).slice(-8192);});
  child.on('error',fail);
  child.on('exit',code=>{if(code)fail('Load worker failed: '+errors);});
  child.on('message',message=>{
    if(message.phase==='report'){reports.push(message.report);if(reports.length===count)finish();return;}
    if(!(message.phase in phases))return fail('Unknown load barrier');
    if(++phases[message.phase]===count){const next={boot:'start',ready:'release',done:'finish'}[message.phase];for(const worker of children)worker.send({phase:next});}
  });
}
