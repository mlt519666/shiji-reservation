// One database observation per active scene, regardless of subscriber count.
function createStatusStreams(read) {
  const scenes=new Map();
  let clients=0;
  function send(response,frame) {
    if(response.destroyed||response.writableLength>65536){response.destroy();return;}
    response.write(frame);
  }
  function frame(data) {
    return 'data: '+JSON.stringify({...data,serverTime:Date.now()})+'\n\n';
  }
  function broadcast(scene,data) {
    const message=frame(data);
    for(const response of scene.clients)send(response,message);
  }
  async function refresh(scene) {
    if(scene.pending||!scene.clients.size)return;
    scene.pending=true;
    try{
      const result=await read(scene.id);
      if(result.status!==200){for(const response of scene.clients)response.end();return;}
      const data=result.data;
      const {serverTime,...stable}=data;
      const signature=JSON.stringify([stable,data.starts<=Date.now()]);
      scene.value=data;
      if(scene.signature!==signature){
        scene.signature=signature;
        broadcast(scene,data);
      }
      clearTimeout(scene.release);
      if(data.starts>Date.now()&&!data.paused&&data.remaining>0){
        scene.release=setTimeout(()=>{
          if(scene.value&&!scene.value.paused)broadcast(scene,scene.value);
        },Math.min(2147483647,data.starts-Date.now()));
        scene.release.unref();
      }
    }catch{
      // Keep stream alive; next shared observation retries. Never publish a
      // fabricated stock value when the database cannot be reached.
    }finally{scene.pending=false;}
  }
  function subscribe(id,response){
    if(!/^\d{1,10}$/.test(id)||Number(id)<1){response.writeHead(400);response.end();return;}
    if(clients>=4096||(!scenes.has(id)&&scenes.size>=128)){response.writeHead(503);response.end();return;}
    response.writeHead(200,{'Content-Type':'text/event-stream; charset=utf-8','Cache-Control':'no-cache, no-transform','X-Accel-Buffering':'no'});
    response.flushHeaders();
    response.write('retry: 1000\n\n');
    let scene=scenes.get(id);
    if(!scene){scene={id,clients:new Set(),pending:false};scenes.set(id,scene);}
    scene.clients.add(response);clients++;
    if(scene.value)send(response,frame(scene.value));
    response.on('close',()=>{
      if(!scene.clients.delete(response))return;
      clients--;
      if(!scene.clients.size){clearTimeout(scene.release);scenes.delete(id);}
    });
    refresh(scene);
  }
  const poll=setInterval(()=>{for(const scene of scenes.values())refresh(scene);},200);poll.unref();
  const heartbeat=setInterval(()=>{for(const scene of scenes.values())for(const response of scene.clients)response.write(': keepalive\n\n');},15000);heartbeat.unref();
  return {subscribe,refreshAll(){for(const scene of scenes.values())refresh(scene);},close(){clearInterval(poll);clearInterval(heartbeat);for(const scene of scenes.values()){clearTimeout(scene.release);for(const response of scene.clients)response.end();}}};
}
module.exports={createStatusStreams};
