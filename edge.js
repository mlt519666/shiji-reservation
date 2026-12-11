// Windows development ingress: bounded, separate upstream pools prevent bursts
// of short client connections from becoming equally large Node accept bursts.
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const net=require('node:net'),{spawn}=require('node:child_process');
function freePort(){return new Promise((resolve,reject)=>{const server=net.createServer();server.on('error',reject);server.listen({host:'127.0.0.1',port:0},()=>{const port=server.address().port;server.close(()=>resolve(port));});});}
function ready(port){return new Promise((resolve,reject)=>{let attempts=0;function probe(){const socket=net.connect({host:'127.0.0.1',port});socket.once('connect',()=>{socket.destroy();resolve();});socket.once('error',error=>{socket.destroy();if(++attempts>=100)reject(error);else setTimeout(probe,50);});}probe();});}
async function start(binary,upstream,requestedPort){
  const port=requestedPort||await freePort();
  const directory=fs.mkdtempSync(path.join(os.tmpdir(),'shiji-edge-'));
  const configPath=path.join(directory,'caddy.json');
  function proxy(connections){return {handler:'reverse_proxy',upstreams:[{dial:'127.0.0.1:'+upstream}],transport:{protocol:'http',max_conns_per_host:connections,keep_alive:{enabled:true,max_idle_conns_per_host:connections}},headers:{request:{set:{'X-Real-IP':['{http.request.remote.host}']}}}};}
  const config={admin:{disabled:true},logging:{logs:{default:{level:'ERROR'}}},apps:{http:{servers:{local:{listen:['127.0.0.1:'+port],automatic_https:{disable:true},routes:[
    {match:[{path:['/api/status']}],handle:[proxy(64)],terminal:true},
    {handle:[proxy(32)],terminal:true}
  ]}}}}};
  fs.writeFileSync(configPath,JSON.stringify(config));
  const child=spawn(binary,['run','--config',configPath],{windowsHide:true,stdio:['ignore','ignore','pipe']});
  let errors='',closing=false;
  child.stderr.on('data',value=>{errors=(errors+value).slice(-8192);});
  child.once('error',error=>{errors+=error.message;});
  child.once('close',()=>{
    try{fs.unlinkSync(configPath);fs.rmdirSync(directory);}catch{}
    if(!closing){console.error('Local edge stopped unexpectedly: '+errors);process.exit(1);}
  });
  function close(){closing=true;child.kill();}
  process.once('exit',close);
  try{await ready(port);}catch(error){close();throw Error('Local edge startup failed: '+errors+' '+error.message);}
  return {port,close};
}
function startNative(binary,upstream,requestedPort){
  return new Promise((resolve,reject)=>{
    const child=spawn(binary,['--listen','127.0.0.1:'+(requestedPort||0),'--upstream','127.0.0.1:'+upstream],{windowsHide:true,stdio:['pipe','pipe','pipe']});
    let errors='',output='',closing=false,started=false;
    function close(){if(closing)return;closing=true;child.stdin.end();}
    const timeout=setTimeout(()=>{close();reject(Error('Native local ingress startup timed out: '+errors));},10000);
    child.stderr.on('data',value=>{errors=(errors+value).slice(-8192);});
    child.stdout.on('data',value=>{output+=value;if(!started&&output.includes('\n')){const port=Number(output.split('\n')[0].trim());if(!Number.isInteger(port)||port<1||port>65535){close();clearTimeout(timeout);reject(Error('Invalid local ingress port'));return;}started=true;clearTimeout(timeout);resolve({port,close});}});
    child.once('error',error=>{closing=true;clearTimeout(timeout);reject(error);});
    child.once('close',()=>{clearTimeout(timeout);if(!closing){console.error('Native local ingress stopped: '+errors);process.exit(1);}});
    process.once('exit',()=>child.kill());
  });
}
module.exports={start,startNative};
