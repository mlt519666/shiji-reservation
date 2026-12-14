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
  let clock=Date.now();
  const timers=new Map();
  const streams=[];
  class Feed {constructor(url){this.url=url;streams.push(this);}close(){this.closed=true;}}
  class Clock extends Date { static now(){return clock;} }
  const context = vm.createContext({
    document:{getElementById:get,createElement:node,addEventListener() {}},
    window:{addEventListener() {}}, setInterval(fn,ms){timers.set(ms,fn);}, Date:Clock, EventSource:Feed, URLSearchParams, AbortSignal,
    localStorage:{getItem:key=>storage.get(key),setItem:(key,value)=>storage.set(key,String(value))},
    webAccount:null,customerKey:key=>key,
    customerFetch:async (url,options) => {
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
  const activeFeed=streams.at(-1);
  activeFeed.onmessage({data:JSON.stringify({...sessions[2],remaining:0,serverTime:clock})});
  assert.equal(get('reserve').disabled,true,'SSE sold-out update disables booking');
  streams[0].onmessage({data:JSON.stringify({...sessions[0],remaining:999,serverTime:clock})});
  assert.equal(get('remaining').textContent,0,'Old scene stream cannot replace the selected scene');
  activeFeed.onerror();get('activityDialog').open=true;timers.get(500)();
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(get('reserve').disabled,false,'Disconnected SSE automatically falls back to polling');
  vm.runInContext('state.starts=Date.now()+1000;render()',context);
  assert.equal(get('reserve').disabled,true);
  clock+=1000;
  timers.get(100)();
  assert.equal(get('reserve').disabled,false,'Scheduled release enables without another HTTP response or user action');
  vm.runInContext('state.remaining=0;render()',context);
  assert.equal(get('reserve').disabled,true);
  sessions[2].remaining=2;
  await vm.runInContext('sync()',context);
  assert.equal(get('reserve').disabled,false,'Stock replenishment enables on next automatic status response');
  get('user').value = '预约流程';
  await get('reserve').onclick();
  assert.equal(request.session,3);
  assert.equal(vm.runInContext('accountBookings.get(3).code',context),'booking-code');
  assert.equal(get('activityTicket').hidden,false);
  assert.equal(get('reserve').hidden,true);
}
function harness(file,extra={}){const nodes=new Map();function node(){return {value:'',textContent:'',disabled:false,open:false,children:[],append(...items){this.children.push(...items)},replaceChildren(...items){this.children=[...items]},addEventListener(){},setAttribute(){},showModal(){this.open=true},close(){this.open=false},removeAttribute(){},getBoundingClientRect(){return {}},style:{}};}const $=id=>{if(!nodes.has(id))nodes.set(id,node());return nodes.get(id)};let timers=0;const context=vm.createContext({$,document:{getElementById:$,createElement:node,createTextNode:t=>t},window:{addEventListener(){}},navigator:{},fetch:async()=>({ok:true,json:async()=>({authMode:'demo'})}),setTimeout:()=>++timers,clearTimeout(){},setInterval:()=>++timers,clearInterval(){},AbortSignal,URLSearchParams,Date,Error,console,localStorage:{getItem:()=>null},memberDialog:{open:false},loadMember:async()=>{},sessionStorage:{getItem:()=>null},...extra});vm.runInContext(fs.readFileSync(file,'utf8'),context);return {context,$,timers:()=>timers};}
(async()=>{
 await testReservation();
 const calls=[];
 const customer=harness('public/shop-entry.js',{
   sessionStorage:{getItem:()=>JSON.stringify({token:'customer-session',expires:Date.now()+60000})},
   fetch:async(url,options)=>{calls.push({url,...options});return {status:200};},
 });
 for(const path of ['/api/status?session=1','/api/sessions','/api/my-bookings','/api/reserve']) {
   await customer.context.customerFetch(path);
 }
 assert.equal(calls[0].headers.Authorization,undefined);
 assert.equal(calls[1].headers.Authorization,undefined);
 assert.equal(calls[2].headers.Authorization,'Bearer customer-session');
 assert.equal(calls[3].headers.Authorization,'Bearer customer-session');
 const redirects=[],entries=new Map();
 const login=harness('public/entry.js',{
   location:{search:'',replace:path=>redirects.push(path)},
   sessionStorage:{setItem:(key,val)=>entries.set(key,val),removeItem:key=>entries.delete(key)},
   fetch:async(path,options)=>{
     if(path.endsWith('/client-config'))return {ok:true,json:async()=>({staffWeb:true})};
     const {password}=JSON.parse(options.body);
     return password==='sample-operator'?{ok:true,json:async()=>({token:'returned-session',user:'acct:x'})}:
       {ok:false,json:async()=>({error:'凭证无效'})};
   },
 });
 const submit={preventDefault(){}};
 await vm.runInContext('loadEntry()',login.context);
 login.$('pickStaff').onclick();
 login.$('entryUsername').value='clerk';
 login.$('entryPassword').value='wrong';
 await login.$('accountEntry').onsubmit(submit);
 assert.equal(redirects.length,0);
 login.$('showEntryPassword').onclick();
 assert.equal(login.$('entryPassword').type,'text');
 login.$('entryPassword').value='sample-operator';
 await login.$('accountEntry').onsubmit(submit);
 assert.equal(redirects.at(-1),'/admin.html');
 assert.equal(entries.get('shiji-staff-entry'),'returned-session');
 login.$('pickCustomer').onclick();
 login.$('entryPassword').value='sample-operator';
 await login.$('accountEntry').onsubmit(submit);
 assert.equal(redirects.at(-1),'/shop.html');
 assert.equal(JSON.parse(entries.get('shiji-account')).user,'acct:x');
 assert.equal(entries.has('shiji-staff-entry'),false);
 const reminders=harness('public/reminders.js');reminders.$('myReminders').append('old-user-record');await reminders.context.loadReminders();assert.equal(reminders.$('myReminders').children.length,0);
 reminders.$('user').value='member';const first=deferred(),second=deferred();let count=0;reminders.context.reminderApi=()=>++count===1?first.promise:second.promise;const p1=reminders.context.loadReminders();vm.runInContext('reminderPage=2',reminders.context);const p2=reminders.context.loadReminders();second.resolve({items:[],page:2,total:21,size:20});await p2;first.resolve({items:[],page:1,total:21,size:20});await p1;assert.equal(reminders.$('reminderPage').textContent,'2 / 2');
 const stale=deferred();reminders.context.reminderApi=()=>stale.promise;const initial=reminders.context.loadReminders();await reminders.context.reminderAction(async()=>{throw Error('本场已开放');});stale.resolve({items:[],page:1,total:0,size:20});await initial;assert.equal(reminders.$('reminderMessage').textContent,'本场已开放');
 const mall=harness('public/mall.js'),pending=deferred();mall.context.mallApi=()=>pending.promise;const opening=mall.context.showRewardTicket('RORDER');mall.$('rewardDialog').open=false;pending.resolve({status:'pending',image:'image'});await opening;assert.equal(mall.timers(),0);
 mall.context.ticketCode='member-code';mall.$('mallRewards').append('previous-member-reward');mall.$('mallBalance').textContent='999';mall.context.mallApi=async()=>{throw Error('network down')};await mall.context.loadMall();assert.equal(mall.$('mallRewards').children.length,0);assert.equal(mall.$('mallBalance').textContent,'—');
 const adminRedirects=[];const admin=harness('public/admin.js',{location:{replace:path=>adminRedirects.push(path)}});assert.deepEqual(adminRedirects,['/?role=staff']);vm.runInContext("actor={role:'super'}",admin.context);admin.$('token').value='one';admin.context.api=async()=>[{id:'job',created:1,session:1,kind:'points',state:'done'}];await admin.context.exportJobs();assert.equal(admin.$('exportJobs').children.length,1);assert.equal(admin.$('exportJobs').children[0].children.length,1);
 const slow=deferred();admin.context.api=()=>slow.promise;const loading=admin.context.exportJobs();admin.$('token').value='two';slow.resolve([]);await loading;assert.equal(admin.$('exportJobs').children.length,1);
 const rotation=deferred();admin.context.api=()=>rotation.promise;admin.context.load=async()=>{};admin.context.run=async fn=>fn();admin.$('staffName').value='worker';admin.$('staffRotateReason').value='交接';const rotating=admin.$('rotateStaff').onclick();admin.$('token').value='changed-again';rotation.resolve({token:'new-secret'});await rotating;assert.equal(admin.$('staffToken').textContent,'');
 admin.context.api=async()=>({token:'current-secret'});await admin.$('rotateStaff').onclick();assert.ok(admin.$('staffToken').textContent.includes('current-secret'));admin.$('hideStaffToken').onclick();assert.equal(admin.$('staffToken').textContent,'');
 admin.context.URL={createObjectURL:()=> 'blob:test',revokeObjectURL(){}};admin.context.Image=class {decode(){return Promise.resolve()}};admin.context.decodeImage=()=>null;admin.$('qrFile').files=[{}];admin.$('code').value='old-valid-code';await assert.rejects(admin.$('qrFile').onchange(),/未识别到二维码/);assert.equal(admin.$('code').value,'');
 const decoding=deferred();admin.context.Image=class {decode(){return decoding.promise}};admin.context.decodeImage=()=> 'old-session-token';const scanning=admin.$('qrFile').onchange();admin.$('token').value='another-owner';decoding.resolve();await scanning;assert.equal(admin.$('code').value,'');
 admin.context.Image=class {decode(){return Promise.resolve()}};await admin.$('qrFile').onchange();assert.equal(admin.$('code').value,'old-session-token');
 console.log('PASS: empty identity clears reminders; stale pagination ignored; closed QR timer stopped; persisted export jobs restored; changed credentials discard stale response; action error survives stale list response (12 checks incl. stale mall cleared, invalid image clearing, stale owner discard and image success)');
})().catch(e=>{console.error(e);process.exitCode=1});
