// Collect distinct HTTP requests before crossing the Python boundary. No result
// or identity cache: Python validates every account in the atomic DB batch.
const http=require('node:http');
const crypto=require('node:crypto');
function createReservationIngress({port,key,agent,reply,invalidate}){
  const secret=crypto.createHmac('sha256',key).update('reservation-batch').digest('hex');
  const batchLimit=64;
  let queue=[],timer=null,active=false,closed=false;
  function flush(){
    timer=null;if(active||closed||!queue.length)return;
    active=true;
    const batch=queue.splice(0,batchLimit);
    const started=performance.now();
    let finished=false;
    function complete(results,uncertain=false){
      if(finished)return;finished=true;
      if(uncertain||results.some(([status,body])=>status===200&&!body.alreadyReserved))invalidate();
      results.forEach(([status,body],index)=>{
        const item=batch[index];if(item.response.destroyed)return;
        reply(item.response,status,body,{'Server-Timing':`ingress;desc="${batch.length}";dur=${(performance.now()-item.enqueued).toFixed(1)}, backend;dur=${(performance.now()-started).toFixed(1)}`});
      });
      active=false;
      if(queue.length&&!closed&&!timer)timer=setTimeout(flush,0);
    }
    const failed=()=>complete(batch.map(()=>[503,{error:'预约服务暂时不可用，请重试'}]),true);
    const payload=JSON.stringify({requests:batch.map(item=>({token:item.token,sid:item.sid,ip:item.ip}))});
    const upstream=http.request({hostname:'127.0.0.1',port,path:'/internal/reservations',method:'POST',agent,
      headers:{'X-Reservation-Batch-Key':secret,'X-Gateway-Key':key,'Content-Type':'application/json','Content-Length':Buffer.byteLength(payload)}},response=>{
      const chunks=[];response.on('data',chunk=>chunks.push(chunk));
      response.on('end',()=>{
        let results;
        try{const data=JSON.parse(Buffer.concat(chunks));results=data.results;if(!Array.isArray(results)||results.length!==batch.length)throw Error();}
        catch{return failed();}
        complete(results);
      });
      response.on('error',failed);
    });
    upstream.setTimeout(10000,()=>upstream.destroy(new Error('Batch timeout')));
    upstream.on('error',failed);
    upstream.end(payload);
  }
  function accept(request,response,ip){
    if(queue.length>=2048)return reply(response,503,{error:'预约请求较多，请稍后重试'});
    let size=0;const chunks=[];
    request.on('data',chunk=>{size+=chunk.length;if(size<=10000)chunks.push(chunk);});
    request.on('end',()=>{
      if(size>10000)return reply(response,413,{error:'请求过大'});
      let data;try{data=JSON.parse(Buffer.concat(chunks));}catch{return reply(response,400,{error:'参数无效'});}
      if(!data||typeof data!=='object'||Array.isArray(data))return reply(response,400,{error:'参数无效'});
      const sid=data.session===undefined?1:data.session;
      if(!Number.isSafeInteger(sid))return reply(response,400,{error:'参数无效'});
      const auth=request.headers.authorization||'';
      if(!auth.startsWith('Bearer ')||auth.length<=7||auth.length>263)return reply(response,401,{error:'请先登录'});
      if(queue.length>=2048)return reply(response,503,{error:'预约请求较多，请稍后重试'});
      queue.push({token:auth.slice(7),sid,ip,response,enqueued:performance.now()});
      if(!active&&queue.length>=batchLimit){
        if(timer)clearTimeout(timer);
        flush();
      }else if(!active&&!timer){
        timer=setTimeout(flush,60);
      }
    });
  }
  return {accept,close(){closed=true;if(timer)clearTimeout(timer);for(const item of queue)if(!item.response.destroyed)reply(item.response,503,{error:'服务正在重启，请重试'});queue=[];}};
}
module.exports={createReservationIngress};

