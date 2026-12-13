const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const deferred=()=>{let resolve;const promise=new Promise(r=>resolve=r);return {promise,resolve};};
async function testReservation() {
  const nodes = new Map();
  const storage = new Map();
  const node = () => ({
    value:'', hidden:false, dataset:{}, children:[], attrs:{},
    setAttribute(key,value) {this.attrs[key]=value;},
    getAttribute(key) {return this.attrs[key];},
    removeAttribute(key) {delete this.attrs[key];},
    replaceChildren(...children) {this.children=children;},
    addEventListener() {}, focus() {},
  });
  const get = id => {
    if (!nodes.has(id)) nodes.set(id,node());
    return nodes.get(id);
  };
  const sessions = [
    {id:1,title:'云兔场',location:'北门店',starts:0,remaining:3},
    {id:2,title:'夜间场',location:'北门店',starts:0,remaining:2},
    {id:3,title:'海豹场',location:'南门店',starts:0,remaining:1},
  ];
  let request;
  const context = vm.createContext({
    document:{getElementById:get,createElement:node,addEventListener() {}},
    window:{addEventListener() {}}, setInterval() {}, URLSearchParams, AbortSignal,
    localStorage:{getItem:key=>storage.get(key),setItem:(key,value)=>storage.set(key,String(value))},
    fetch:async (url,options) => {
      if (url === '/api/reserve') request = JSON.parse(options.body);
      const current = sessions.find(item=>url.endsWith('=' + item.id));
      return {ok:true,json:async()=>current ? {...current,serverTime:Date.now()} :
        url === '/api/sessions' ? sessions : {code:'booking-code'}};
    },
  });
  vm.runInContext(fs.readFileSync('public/app.js','utf8'),context);
  await vm.runInContext('sessionsReady',context);
  assert.equal(get('eventVenues').children.length,2);
  assert.equal(get('session').children.length,2);
  get('session').value = '2';
  get('session').onchange();
  assert.equal(get('title').textContent,'夜间场');
  get('eventVenues').children[1].onclick();
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(get('title').textContent,'海豹场');
  assert.equal(get('eventSessionPicker').hidden,true);
  assert.equal(get('remaining').textContent,1);
  get('user').value = '预约流程';
  await get('reserve').onclick();
  assert.equal(request.session,3);
  assert.equal(storage.get('ticket:3:预约流程'),'booking-code');
  assert.equal(get('activityTicket').hidden,false);
  assert.equal(get('reserve').hidden,true);
}
function harness(file,extra={}){const nodes=new Map();function node(){return {value:'',textContent:'',disabled:false,open:false,children:[],append(...items){this.children.push(...items)},replaceChildren(...items){this.children=[...items]},addEventListener(){},setAttribute(){},showModal(){this.open=true},close(){this.open=false},removeAttribute(){},getBoundingClientRect(){return {}},style:{}};}const $=id=>{if(!nodes.has(id))nodes.set(id,node());return nodes.get(id)};let timers=0;const context=vm.createContext({$,document:{getElementById:$,createElement:node,createTextNode:t=>t},window:{addEventListener(){}},navigator:{},fetch:async()=>({ok:true,json:async()=>({authMode:'demo'})}),setTimeout:()=>++timers,clearTimeout(){},setInterval:()=>++timers,clearInterval(){},AbortSignal,URLSearchParams,Date,Error,console,localStorage:{getItem:()=>null},memberDialog:{open:false},loadMember:async()=>{},sessionStorage:{getItem:()=>null},...extra});vm.runInContext(fs.readFileSync(file,'utf8'),context);return {context,$,timers:()=>timers};}
(async()=>{
 await testReservation();
 const redirects=[],names=new Map(),entries=new Map();
 const login=harness('public/entry.js',{
   location:{replace:path=>redirects.push(path)},
   localStorage:{getItem:key=>names.get(key),setItem:(key,val)=>names.set(key,val)},
   sessionStorage:{setItem:(key,val)=>entries.set(key,val),removeItem:key=>entries.delete(key)},
   fetch:async(path,options)=>path.endsWith('/client-config')?
     {ok:true,json:async()=>({authMode:'demo',staffWeb:true})}:
     options.headers.Authorization==='Bearer sample-operator'?
       {ok:true,json:async()=>({actor:{role:'operator'}})}:
       {ok:false,json:async()=>({error:'凭证无效'})},
 });
 const submit={preventDefault(){}};
 await vm.runInContext('loadEntry()',login.context);
 login.$('entryCredential').value='wrong';
 await login.$('staffEntry').onsubmit(submit);
 assert.equal(redirects.length,0);
 login.$('entryCredential').value='sample-operator';
 await login.$('staffEntry').onsubmit(submit);
 assert.equal(redirects.at(-1),'/admin.html');
 assert.equal(entries.get('shiji-staff-entry'),'sample-operator');
 login.$('entryNickname').value='  旧会员  ';
 login.$('customerEntry').onsubmit(submit);
 assert.equal(redirects.at(-1),'/shop.html');
 assert.equal(names.get('demoUser'),'旧会员');
 assert.equal(entries.has('shiji-staff-entry'),false);
 const reminders=harness('public/reminders.js');reminders.$('myReminders').append('old-user-record');await reminders.context.loadReminders();assert.equal(reminders.$('myReminders').children.length,0);
 reminders.$('user').value='member';const first=deferred(),second=deferred();let count=0;reminders.context.reminderApi=()=>++count===1?first.promise:second.promise;const p1=reminders.context.loadReminders();vm.runInContext('reminderPage=2',reminders.context);const p2=reminders.context.loadReminders();second.resolve({items:[],page:2,total:21,size:20});await p2;first.resolve({items:[],page:1,total:21,size:20});await p1;assert.equal(reminders.$('reminderPage').textContent,'2 / 2');
 const stale=deferred();reminders.context.reminderApi=()=>stale.promise;const initial=reminders.context.loadReminders();await reminders.context.reminderAction(async()=>{throw Error('本场已开放');});stale.resolve({items:[],page:1,total:0,size:20});await initial;assert.equal(reminders.$('reminderMessage').textContent,'本场已开放');
 const mall=harness('public/mall.js'),pending=deferred();mall.context.mallApi=()=>pending.promise;const opening=mall.context.showRewardTicket('RORDER');mall.$('rewardDialog').open=false;pending.resolve({status:'pending',image:'image'});await opening;assert.equal(mall.timers(),0);
 mall.context.ticketCode='member-code';mall.$('mallRewards').append('previous-member-reward');mall.$('mallBalance').textContent='999';mall.context.mallApi=async()=>{throw Error('network down')};await mall.context.loadMall();assert.equal(mall.$('mallRewards').children.length,0);assert.equal(mall.$('mallBalance').textContent,'—');
 const admin=harness('public/admin.js');vm.runInContext("actor={role:'super'}",admin.context);admin.$('token').value='one';admin.context.api=async()=>[{id:'job',created:1,session:1,kind:'points',state:'done'}];await admin.context.exportJobs();assert.equal(admin.$('exportJobs').children.length,1);assert.equal(admin.$('exportJobs').children[0].children.length,1);
 const slow=deferred();admin.context.api=()=>slow.promise;const loading=admin.context.exportJobs();admin.$('token').value='two';slow.resolve([]);await loading;assert.equal(admin.$('exportJobs').children.length,1);
 const rotation=deferred();admin.context.api=()=>rotation.promise;admin.context.load=async()=>{};admin.context.run=async fn=>fn();admin.$('staffName').value='worker';admin.$('staffRotateReason').value='交接';const rotating=admin.$('rotateStaff').onclick();admin.$('token').value='changed-again';rotation.resolve({token:'new-secret'});await rotating;assert.equal(admin.$('staffToken').textContent,'');
 admin.context.api=async()=>({token:'current-secret'});await admin.$('rotateStaff').onclick();assert.ok(admin.$('staffToken').textContent.includes('current-secret'));admin.$('hideStaffToken').onclick();assert.equal(admin.$('staffToken').textContent,'');
 admin.context.URL={createObjectURL:()=> 'blob:test',revokeObjectURL(){}};admin.context.Image=class {decode(){return Promise.resolve()}};admin.context.decodeImage=()=>null;admin.$('qrFile').files=[{}];admin.$('code').value='old-valid-code';await assert.rejects(admin.$('qrFile').onchange(),/未识别到二维码/);assert.equal(admin.$('code').value,'');
 const decoding=deferred();admin.context.Image=class {decode(){return decoding.promise}};admin.context.decodeImage=()=> 'old-session-token';const scanning=admin.$('qrFile').onchange();admin.$('token').value='another-owner';decoding.resolve();await scanning;assert.equal(admin.$('code').value,'');
 admin.context.Image=class {decode(){return Promise.resolve()}};await admin.$('qrFile').onchange();assert.equal(admin.$('code').value,'old-session-token');
 console.log('PASS: empty identity clears reminders; stale pagination ignored; closed QR timer stopped; persisted export jobs restored; changed credentials discard stale response; action error survives stale list response (12 checks incl. stale mall cleared, invalid image clearing, stale owner discard and image success)');
})().catch(e=>{console.error(e);process.exitCode=1});
