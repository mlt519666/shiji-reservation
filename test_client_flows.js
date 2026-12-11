const vm=require('node:vm'),fs=require('node:fs'),assert=require('node:assert/strict');
function page(file,wx){let config;vm.runInNewContext(fs.readFileSync(file,'utf8'),{Page:p=>config=p,wx,getApp:()=>({authHeader:()=>({}),globalData:{baseUrl:'http://localhost'}}),Date,Math,Promise,setTimeout,clearInterval,setInterval});config.data={...config.data};config.setData=change=>Object.assign(config.data,change);return config;}
(async()=>{
 let request,deleted=[],store={};const wx={env:{USER_DATA_PATH:'/local-test'},request:r=>request=r,getStorageSync:k=>store[k],setStorageSync:(k,v)=>store[k]=v,getFileSystemManager:()=>({unlink:o=>deleted.push(o.filePath),writeFile:o=>o.fail()})};
 const member=page('miniprogram/pages/member/index.js',wx);member.data.code='ABC';member.data.qr='old.png';member.ticket();request.success({statusCode:403,data:{error:'失效'}});request.complete();assert.equal(member.data.qr,'');assert.ok(deleted.includes('old.png'));
 member.data.qr='storage-old.png';member.ticket();request.success({statusCode:200,data:{image:'data:image/png;base64,AAAA',status:'reserved'}});request.complete();assert.equal(member.data.qr,'');assert.match(member.data.message,/存储/);
 member.data.qr='hidden.png';member.onHide();assert.equal(member.data.qr,'');assert.equal(member.hidden,true);
 member.ticket();request.success({statusCode:200,data:{image:'data:image/png;base64,AAAA'}});request.complete();assert.equal(member.data.qr,'');
 const verify=page('miniprogram/pages/verify/index.js',wx);verify.actor={name:'old'};verify.data.staff='old';verify.request=async()=>{throw Error('凭证无效')};await verify.login();assert.equal(verify.actor,null);assert.equal(verify.data.staff,'');assert.equal(verify.data.busy,false);
 verify.actor={name:'A'};store.pendingVerification=[{id:'x',owner:'A'},{id:'x',owner:'B'}];verify.removePending({currentTarget:{dataset:{id:'x'}}});assert.deepEqual(store.pendingVerification,[{id:'x',owner:'B'}]);assert.match(verify.data.result,/未改变服务端/);
 console.log('PASS: QR HTTP failure, storage failure, hidden response, failed login and owner-scoped queue removal (5 checks)');
})().catch(error=>{console.error(error);process.exitCode=1});
