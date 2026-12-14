// Collect distinct HTTP requests before crossing the Python boundary. No result
// or identity cache: Python validates every account in the atomic DB batch.
const http=require('node:http');
const crypto=require('node:crypto');
function createReservationIngress({port,key,agent,reply,invalidate}){
  const secret=crypto.createHmac('sha256',key).update('reservation-batch').digest('hex');
  let queue=[],timer=null;
  function flush(){
    timer=null;if(!queue.length)return;
    const batch=queue.splice(0,500);
    if(queue.length)timer=setTimeout(flush,20);
    const started=performance.now();
    const payload=JSON.stringify({requests:batch.map(item=>({token:item.token,sid:item.sid,ip:item.ip}))});
    const upstream=http.request({hostname:'127.0.0.1',port,path:'/internal/reservations',method:'POST',agent,
      headers:{'X-Reservation-Batch-Key':secret,'X-Gateway-Key':key,'Content-Type':'application/json','Content-Length':Buffer.byteLength(payload)}},response=>{
      const chunks=[];response.on('data',chunk=>chunks.push(chunk));
      response.on('end',()=>{
        let results;
        try{const data=JSON.parse(Buffer.concat(chunks));results=data.results;if(!Array.isArray(results)||results.length!==batch.length)throw Error();}
        catch{results=batch.map(()=>[503,{error:'预约服务暂时不可用，请重试'}]);}
        invalidate();
        results.forEach(([status,body],index)=>{
          const item=batch[index];if(item.response.destroyed)return;
          reply(item.response,status,body,{'Server-Timing':`ingress;dur=${(performance.now()-item.enqueued).toFixed(1)}, backend;dur=${(performance.now()-started).toFixed(1)}`});
        });
      });
      response.on('error',()=>batch.forEach(item=>{if(!item.response.destroyed)reply(item.response,503,{error:'预约服务连接中断，请重试'});}));
    });
    upstream.setTimeout(10000,()=>upstream.destroy(new Error('Batch timeout')));
    upstream.on('error',()=>batch.forEach(item=>{if(!item.response.destroyed)reply(item.response,503,{error:'预约服务暂时不可用，请重试'});}));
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
      if(!timer)timer=setTimeout(flush,20);
    });
  }
  return {accept,close(){if(timer)clearTimeout(timer);for(const item of queue)if(!item.response.destroyed)reply(item.response,503,{error:'服务正在重启，请重试'});queue=[];}};
}
module.exports={createReservationIngress};
