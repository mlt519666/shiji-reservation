const vm=require('node:vm'),fs=require('node:fs'),assert=require('node:assert/strict');
function page(file,wx,app={authHeader:()=>({}),globalData:{baseUrl:'http://localhost'}}){let config;vm.runInNewContext(fs.readFileSync(file,'utf8'),{Page:p=>config=p,wx,getApp:()=>app,Date,Math,Promise,setTimeout,clearInterval,setInterval});config.data={...config.data};config.setData=change=>Object.assign(config.data,change);return config;}
(async()=>{
 let request,deleted=[],store={};const wx={env:{USER_DATA_PATH:'/local-test'},request:r=>request=r,getStorageSync:k=>store[k],setStorageSync:(k,v)=>store[k]=v,getFileSystemManager:()=>({unlink:o=>deleted.push(o.filePath),writeFile:o=>o.fail()})};
 const member=page('miniprogram/pages/member/index.js',wx);member.data.code='ABC';member.data.qr='old.png';member.ticket();request.success({statusCode:403,data:{error:'失效'}});request.complete();assert.equal(member.data.qr,'');assert.ok(deleted.includes('old.png'));
 member.data.qr='storage-old.png';member.ticket();request.success({statusCode:200,data:{image:'data:image/png;base64,AAAA',status:'reserved'}});request.complete();assert.equal(member.data.qr,'');assert.match(member.data.message,/存储/);
 member.data.qr='hidden.png';member.onHide();assert.equal(member.data.qr,'');assert.equal(member.hidden,true);
 member.ticket();request.success({statusCode:200,data:{image:'data:image/png;base64,AAAA'}});request.complete();assert.equal(member.data.qr,'');
 const verify=page('miniprogram/pages/verify/index.js',wx);verify.actor={name:'old'};verify.data.staff='old';verify.request=async()=>{throw Error('凭证无效')};await verify.login();assert.equal(verify.actor,null);assert.equal(verify.data.staff,'');assert.equal(verify.data.busy,false);
 verify.actor={name:'A'};store.pendingVerification=[{id:'x',owner:'A'},{id:'x',owner:'B'}];verify.removePending({currentTarget:{dataset:{id:'x'}}});assert.deepEqual(store.pendingVerification,[{id:'x',owner:'B'}]);assert.match(verify.data.result,/未改变服务端/);
 const routes=[];
 const router={...wx,reLaunch:r=>routes.push(r.url),navigateTo:r=>routes.push(r.url),redirectTo:r=>routes.push(r.url)};
 const app={globalData:{staffSession:null,adminWebUrl:''},authHeader:()=>({}),
   request:async()=>({token:'customer',user:'acct:x'}),
   staffRequest:async(path,data)=>{
     if(path==='staff/logout')return {ok:true};
     if(data?.password==='invalid')throw Error('凭证无效');
     return {token:'issued',actor:{name:'只读值班',role:'readonly'}};
   }};
 const login=page('miniprogram/pages/login/index.js',router,app);
 login.data.config={privacyVersion:'current'};
 login.data.register=true;
 const submit=password=>({detail:{value:{username:'username',password}}});
 await login.authenticate(submit('123456'));
 assert.match(login.data.message,/隐私与会员说明/);
 login.data.mode='staff';
 login.data.register=false;
 await login.authenticate(submit('invalid'));
 assert.equal(app.globalData.staffSession,null);
 assert.equal(routes.length,0);
 await login.authenticate(submit('example-password'));
 assert.equal(routes.at(-1),'/pages/staff/index');
 const staff=page('miniprogram/pages/staff/index.js',router,app);
 await staff.onShow();
 assert.equal(staff.data.role.canVerify,false);
 staff.openVerification();
 assert.equal(routes.length,1);
 const restricted=page('miniprogram/pages/verify/index.js',router,app);
 restricted.onLoad();
 assert.equal(routes.at(-1),'/pages/staff/index');
 await staff.switchIdentity();
 assert.equal(app.globalData.staffSession,null);
 assert.equal(routes.at(-1),'/pages/login/index');
 login.data.mode='customer';
 await login.authenticate(submit('123456'));
 assert.equal(routes.at(-1),'/pages/index/index');
 console.log('PASS: role login and navigation, QR HTTP failure, storage failure, hidden response, and owner-scoped queue removal');
})().catch(error=>{console.error(error);process.exitCode=1});
