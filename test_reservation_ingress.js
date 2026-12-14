const http=require('node:http'),crypto=require('node:crypto'),assert=require('node:assert/strict');
const {EventEmitter}=require('node:events');
const {createReservationIngress}=require('./reservation_ingress');
(async()=>{
  const key='private-test-key';let batches=0,received=0,delay=0,active=0,maxActive=0;
  const backend=http.createServer((request,response)=>{
    assert.equal(request.url,'/internal/reservations');
    assert.equal(request.headers['x-reservation-batch-key'],crypto.createHmac('sha256',key).update('reservation-batch').digest('hex'));
    const chunks=[];request.on('data',chunk=>chunks.push(chunk));
    request.on('end',()=>{
      const items=JSON.parse(Buffer.concat(chunks)).requests;batches++;received+=items.length;
      active++;maxActive=Math.max(maxActive,active);
      assert.equal(new Set(items.map(item=>item.token)).size,items.length);
      assert.ok(items.every(item=>item.sid===1&&item.ip==='127.0.0.1'));
      response.setHeader('Content-Type','application/json');
      setTimeout(()=>{active--;response.end(JSON.stringify({results:items.map((_,index)=>index<100?[200,{code:'unique-'+index}]:[409,{error:'full'}])}));},delay);
    });
  });
  await new Promise(resolve=>backend.listen(0,'127.0.0.1',resolve));
  const agent=new http.Agent({keepAlive:true});const outcomes=[];
  const ingress=createReservationIngress({port:backend.address().port,key,agent,reply:(response,status,body)=>{response.status=status;response.body=body;outcomes.push(response);},invalidate(){}});
  function submit(auth,body){const request=new EventEmitter();request.headers={authorization:auth};const response={destroyed:false};ingress.accept(request,response,'127.0.0.1');request.emit('data',Buffer.from(body));request.emit('end');return response;}
  try{
    assert.equal(submit('Bearer ','{}').status,401);
    assert.equal(submit('Bearer token','bad JSON').status,400);
    outcomes.length=0;
    for(let index=0;index<500;index++)submit('Bearer token-'+index,JSON.stringify({session:1,user:'forged-user',role:'super'}));
    const deadline=Date.now()+3000;
    while(outcomes.length<500&&Date.now()<deadline)await new Promise(resolve=>setTimeout(resolve,10));
    assert.equal(outcomes.length,500);assert.equal(batches,1);assert.equal(received,500);
    assert.equal(outcomes.filter(item=>item.status===200).length,100);
    assert.equal(outcomes.filter(item=>item.status===409).length,400);
    delay=150;outcomes.length=0;
    submit('Bearer delayed-0','{"session":1}');
    await new Promise(resolve=>setTimeout(resolve,50));
    for(let index=1;index<500;index++)submit('Bearer delayed-'+index,'{"session":1}');
    const delayedDeadline=Date.now()+3000;
    while(outcomes.length<500&&Date.now()<delayedDeadline)await new Promise(resolve=>setTimeout(resolve,10));
    assert.equal(outcomes.length,500);
    assert.equal(batches,3,'Arrivals during a slow transaction coalesce into one following batch');
    assert.equal(maxActive,1,'No parallel batches queue behind the same database lock');
    console.log('PASS: 500 ingress requests coalesce into one authenticated internal batch, individual outcomes preserved, malformed/authless requests isolated');
  }finally{ingress.close();agent.destroy();await new Promise(resolve=>backend.close(resolve));}
})().catch(error=>{console.error(error);process.exitCode=1;});
