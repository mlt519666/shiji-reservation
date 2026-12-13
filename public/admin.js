const $=id=>document.getElementById(id);let bookings=[],page=1,total=0,pageSize=20;
async function api(path,data){const r=await fetch('/api/'+path,{method:data?'POST':'GET',headers:{Authorization:'Bearer '+$('token').value,'Content-Type':'application/json'},body:data?JSON.stringify(data):undefined,signal:AbortSignal.timeout(10000)});const result=await r.json();if(!r.ok){const error=Error(result.error);error.status=r.status;throw error;}return result;}
function rows(){$('rows').replaceChildren();for(const b of bookings){const tr=document.createElement('tr');for(const value of [b.nickname||b.user,b.phone||'—',b.openid||b.user,b.id,b.code,b.status==='verified'?'已核销':'待核销',b.verified_at?new Date(b.verified_at).toLocaleString()+' / '+b.verified_by:'—']){const td=document.createElement('td');td.textContent=value;tr.append(td);}$('rows').append(tr);}}
let selected=1,creating=false,actor=null,sessionItems=[],exportTimer,exportVersion=0;
let activeAdminModule=null;
const adminModuleButtons=new Map();

function createModuleButton(panel, heading, activate) {
  const button=document.createElement('button');
  button.type='button';
  button.className='module-tile';
  button.setAttribute('aria-controls',panel.id);
  button.setAttribute('aria-expanded','false');
  const icon=document.createElement('span');
  icon.className='module-tile-icon';
  icon.setAttribute('aria-hidden','true');
  const artwork=getComputedStyle(panel).getPropertyValue('--module-art').trim();
  if (panel.dataset.atlas) icon.dataset.atlas=panel.dataset.atlas;
  else if (artwork) icon.style.backgroundImage=artwork;
  const label=document.createElement('strong');
  label.textContent=heading.textContent;
  button.append(icon,label);
  button.onclick=activate;
  return button;
}

function renderAdminModules() {
  const menu=$('adminModules');
  if (!adminModuleButtons.size) {
    for (const panel of document.querySelectorAll('[data-admin-module]')) {
      const button=createModuleButton(panel,panel.querySelector('h2'),()=>openAdminModule(panel.id));
      adminModuleButtons.set(panel.id,button);
      menu.append(button);
    }
    for (const panel of document.querySelectorAll('[data-ops-module]')) {
      const button=createModuleButton(panel,panel.querySelector('h3'),()=>{
        openOpsModule(panel.classList.contains('module-open')?null:panel);
      });
      $('opsModules').append(button);
    }
  }
  for (const [id,button] of adminModuleButtons) button.hidden=$(id).hidden;
  if (activeAdminModule && $(activeAdminModule).hidden) openAdminModule();
}

function openOpsModule(panel) {
  for (const item of $('opsModules').children) {
    const target=$(item.getAttribute('aria-controls'));
    const opened=target===panel;
    target.classList.toggle('module-open',opened);
    item.setAttribute('aria-expanded',String(opened));
  }
  if (panel) focusModuleHeading(panel,'h3');
}

function focusModuleHeading(panel, selector) {
  const heading=panel.querySelector(selector);
  if (heading) {
    heading.tabIndex=-1;
    heading.focus({preventScroll:true});
    heading.scrollIntoView({block:'nearest'});
  }
}

function openAdminModule(id) {
  if (id && (!actor || !adminModuleButtons.has(id) || $(id).hidden)) return;
  const previous=activeAdminModule;
  if (previous==='adminVerification' && id!==previous) stopScan();
  if (previous==='backupPanel' && id!==previous) openOpsModule(null);
  for (const [moduleId,button] of adminModuleButtons) {
    const opened=moduleId===id;
    $(moduleId).classList.toggle('module-open',opened);
    button.setAttribute('aria-expanded',String(opened));
  }
  activeAdminModule=id || null;
  $('adminModules').hidden=Boolean(id);
  $('adminModuleBack').hidden=!id;
  $('adminWorkspace').classList.toggle('show-session',Boolean(id && $(id).hasAttribute('data-uses-session')));
  if (id) focusModuleHeading($(id),'h2');
  else if (previous && !$('adminWorkspace').hidden) {
    const button=adminModuleButtons.get(previous);
    if (button && !button.hidden) button.focus();
    else Array.from(adminModuleButtons.values()).find(item=>!item.hidden)?.focus();
  }
}

$('adminModuleBack').onclick=()=>openAdminModule();
$('openFulfillmentScanner').onclick=()=>openAdminModule('adminVerification');
$('useScannedReward').onclick=()=>{
  $('fulfillmentCode').value=$('code').value.trim();
  openAdminModule('fulfillmentPanel');
  $('fulfillmentCode').focus();
};

function clearStaffWorkspace() {
  actor=null;loadVersion++;exportVersion++;
  $('adminWorkspace').hidden=true;
  openAdminModule();
  $('adminLogout').hidden=true;
  $('staffToken').textContent='';
  $('roleInfo').textContent='';
  $('code').value='';
  $('fulfillmentCode').value='';
  for(const id of ['pendingList','rows','logs','customerList','reminderJobs','exportJobs']) $(id).replaceChildren();
  clearTimeout(exportTimer);
  stopScan();
}
function leaveStaffWorkspace(path) {
  sessionStorage.removeItem('shiji-staff-entry');
  $('token').value='';
  clearStaffWorkspace();
  location.replace(path);
}
$('adminLogout').onclick=async()=>{
  try { await api('staff/logout',{}); } catch {}
  leaveStaffWorkspace('/');
};
function inputTime(value){return value?new Date(value-new Date().getTimezoneOffset()*60000).toISOString().slice(0,19):'';}
function fill(){const s=sessionItems.find(s=>s.id===selected);if(!s)return;for(const key of ['title','location','capacity','notes','held','banner'])$(key).value=s[key]??'';$('visit_start').value=inputTime(s.visit_start);$('visit_end').value=inputTime(s.visit_end);$('starts').value=inputTime(s.starts);$('ends').value=inputTime(s.ends);$('paused').checked=!!s.paused;$('draft').checked=!!s.draft;$('bannerPreview').hidden=!s.banner;if(s.banner)$('bannerPreview').src=s.banner;}
let loadVersion=0;
const roleLabels={super:'超级管理员',operator:'运营',verifier:'核销员',readonly:'只读'};
function renderStaffList(staff) {
  const list=$('staffList');
  list.replaceChildren();
  for (const person of staff) {
    const row=document.createElement('li');
    const name=document.createElement('strong');
    const role=document.createElement('span');
    const status=document.createElement('span');
    name.textContent=person.name;
    role.textContent=roleLabels[person.role] || person.role;
    status.textContent=person.enabled?'启用':'已停用';
    status.className=person.enabled?'staff-active':'staff-disabled';
    row.append(name,role,status);
    list.append(row);
  }
  if (!staff.length) {
    const empty=document.createElement('li');
    empty.textContent='还没有工作人员账号。';
    list.append(empty);
  }
}
async function load(){const version=++loadVersion;const data=await api('admin?'+listQuery());if(version!==loadVersion)return;page=data.page;total=data.total;$('pageInfo').textContent=page+' / '+Math.max(1,Math.ceil(total/pageSize))+' 页，共 '+total+' 条';$('prevPage').disabled=page<=1;$('nextPage').disabled=page*pageSize>=total;actor=data.actor;bookings=data.bookings.filter(b=>b.session===selected);rows();const roleLabel=roleLabels[actor.role];$('roleInfo').textContent=actor.name===roleLabel?roleLabel:actor.name+' · '+roleLabel;const edit=['super','operator'].includes(actor.role);const verificationOnly=actor.role==='verifier';for(const id of ['adminSessions','adminBookings','adminLogs','adminStock'])$(id).hidden=verificationOnly;$('adminVerification').hidden=actor.role==='readonly';for(const field of $('adminSessions').querySelectorAll('input,select,textarea,button'))field.disabled=!edit;$('sessionActions').hidden=!edit;for(const id of ['save','newSession'])$(id).disabled=!edit;$('undo').disabled=actor.role!=='super';$('undo').hidden=actor.role!=='super';$('pointsPanel').hidden=!edit;$('rewardPanel').hidden=!edit;$('mallAdminPanel').hidden=actor.role==='verifier';$('auditExportPanel').hidden=actor.role==='verifier';$('remindersPanel').hidden=actor.role==='verifier';$('customersPanel').hidden=actor.role==='verifier';$('fulfillmentPanel').hidden=!['super','operator','verifier'].includes(actor.role);$('verify').disabled=!['super','operator','verifier'].includes(actor.role);$('scan').disabled=$('verify').disabled;$('export').disabled=actor.role==='verifier';$('staffPanel').hidden=actor.role!=='super';$('backupPanel').hidden=actor.role!=='super';$('blockPanel').hidden=!edit;renderAdminModules();renderStaffList(data.staff);$('logs').replaceChildren();for(const log of data.logs){const p=document.createElement('p');p.textContent=new Date(log.created).toLocaleString()+' '+log.action+' '+log.detail;$('logs').append(p);}const items=await api('sessions');if(version!==loadVersion)return;sessionItems=items;$('session').replaceChildren();for(const s of sessionItems){const o=document.createElement('option');o.value=s.id;o.textContent=s.title+(s.draft?'（草稿）':'');$('session').append(o);}$('session').value=selected;fill();if(['super','operator','verifier'].includes(actor.role))await showPending();if(version!==loadVersion)return;if(actor.role!=='verifier')await exportJobs();if(version!==loadVersion)return;if(actor.role==='super')await loadPolicy();if(edit&&version===loadVersion){const blocked=await api('blocked');if(version!==loadVersion)return;$('blockedList').textContent=blocked.map(item=>({user:'会员',phone:'手机号',openid:'OpenID'}[item.kind||'user'])+' '+item.user+'（'+item.reason+'）').join('，')||'当前无受限身份';}}
async function run(fn){try{const message=await fn();$('message').textContent=typeof message==='string'?message:'操作完成';}catch(e){$('message').textContent=e.message;}}
$('load').onclick=()=>run(async()=>{
  const credential=$('token').value;
  $('load').hidden=true;
  try {
    await load();
    if (!actor || $('token').value!==credential) return;
    $('adminWorkspace').hidden=false;
    $('adminLogout').hidden=false;
    return '';
  } catch(error) {
    if ($('token').value!==credential) return;
    if (error.status===401 || error.status===403) {
      leaveStaffWorkspace('/?role=staff');
      return;
    }
    clearStaffWorkspace();
    $('load').hidden=false;
    throw error;
  }
});
const entryCredential = sessionStorage.getItem('shiji-staff-entry');
if (entryCredential) {
  $('token').value=entryCredential;
  $('load').click();
} else {
  location.replace('/?role=staff');
}
$('session').onchange=()=>run(async()=>{stopScan();selected=Number($('session').value);page=1;creating=false;$('code').value='';await load();});
$('newSession').onclick=()=>{creating=true;$('bannerPreview').hidden=true;for(const id of ['title','location','starts','ends','notes','banner','visit_start','visit_end'])$(id).value='';$('capacity').value=100;$('held').value=0;$('draft').checked=true;$('paused').checked=false;$('message').textContent='填写新场次后保存';};
$('save').onclick=()=>run(async()=>{const result=await api(creating?'session/create':'session',{session:selected,title:$('title').value,location:$('location').value,starts:new Date($('starts').value).getTime(),ends:$('ends').value?new Date($('ends').value).getTime():0,visit_start:$('visit_start').value?new Date($('visit_start').value).getTime():0,visit_end:$('visit_end').value?new Date($('visit_end').value).getTime():0,notes:$('notes').value,banner:$('banner').value,capacity:Number($('capacity').value),held:Number($('held').value),reason:$('stockReason').value,paused:$('paused').checked,draft:$('draft').checked});selected=result.session;creating=false;await load();});
for(const action of ['verify','undo'])$(action).onclick=()=>run(async()=>{const text=$('code').value.trim();const data={session:selected,device:'浏览器 / '+navigator.userAgent};if(action==='undo'){data.reason=$('undoReason').value.trim();if(!data.reason)throw Error('请先填写撤销核销原因');}if(text.includes('.')&&action==='verify')data.token=text;else data.code=text.split('.')[0];const result=await api(action,data);await load();$('scanHint').textContent=result.message+(!result.changed&&result.verifiedAt?' · '+new Date(result.verifiedAt).toLocaleString()+' / '+result.verifiedBy:'');});let searchTimer;$('search').oninput=()=>{clearTimeout(searchTimer);searchTimer=setTimeout(()=>{page=1;run(load);},350);};
$('createStaff').onclick=()=>run(async()=>{$('staffToken').textContent='';const owner=$('token').value;const r=await api('staff',{name:$('staffName').value,role:$('staffRole').value});if(owner!==$('token').value)return;$('staffToken').textContent='请立即保存，凭证仅显示本次：'+r.token;await load();});
$('disableStaff').onclick=()=>run(async()=>{await api('staff/disable',{name:$('staffName').value});await load();});
for(const [id,remove] of [['block',false],['unblock',true]])$(id).onclick=()=>run(async()=>{await api('block',{kind:$('blockKind').value,user:$('blockedUser').value,reason:$('blockReason').value,remove});await load();});
let stream=null,scanTimer=null,scanGeneration=0;
function stopScan(){scanGeneration++;clearTimeout(scanTimer);if(stream)stream.getTracks().forEach(t=>t.stop());stream=null;$('camera').hidden=true;$('camera').srcObject=null;}
$('stopScan').onclick=stopScan;
$('scan').onclick=()=>run(async()=>{stopScan();if(!navigator.mediaDevices)throw Error('摄像头需要 HTTPS 或本机 localhost');const detector='BarcodeDetector' in window?new BarcodeDetector({formats:['qr_code']}):null;const request=scanGeneration;const capture=await navigator.mediaDevices.getUserMedia({video:{facingMode:'environment'}});if(request!==scanGeneration){capture.getTracks().forEach(track=>track.stop());return;}stream=capture;$('camera').srcObject=stream;$('camera').hidden=false;await $('camera').play();$('scanHint').textContent='请将顾客二维码对准镜头，识别后可确认核销';async function scan(){if(request!==scanGeneration||!stream)return;try{const value=detector?(await detector.detect($('camera')))[0]?.rawValue:decodeImage($('camera'));if(request!==scanGeneration)return;if(value){$('code').value=value;stopScan();$('scanHint').textContent='已识别，请确认当前场次后点击核销';return;}}catch(e){if(request!==scanGeneration)return;stopScan();$('scanHint').textContent=e.message;return;}scanTimer=setTimeout(scan,250);}scan();});window.addEventListener('pagehide',stopScan);
function listQuery(){return new URLSearchParams({session:selected,page,size:pageSize,search:$('search').value,status:$('statusFilter').value}).toString();}
$('prevPage').onclick=()=>run(async()=>{page=Math.max(1,page-1);await load();});
$('nextPage').onclick=()=>run(async()=>{page++;await load();});
$('statusFilter').onchange=()=>{page=1;run(load);};
$('export').onclick=()=>run(async()=>{await api('export-jobs',{session:selected,search:$('search').value,status:$('statusFilter').value});await exportJobs();});
async function exportJobs(){clearTimeout(exportTimer);const version=++exportVersion,token=$('token').value;if(!actor||actor.role==='verifier')return;const jobs=await api('export-jobs');if(version!==exportVersion||token!==$('token').value)return;$('exportJobs').replaceChildren();for(const job of jobs){const line=document.createElement('p');line.textContent=new Date(job.created).toLocaleString()+' · '+({bookings:'预约名单',verification:'核销流水',points:'积分流水',redemptions:'兑换订单'}[job.kind||'bookings'])+' · 场次 '+job.session+' · '+({pending:'生成中',done:'可下载',failed:'失败'}[job.state]);if(job.state==='done'){const button=document.createElement('button');button.textContent='下载 CSV';button.onclick=()=>run(async()=>{const response=await fetch('/api/export-download?id='+job.id,{headers:{Authorization:'Bearer '+$('token').value}});if(!response.ok)throw Error((await response.json()).error);const url=URL.createObjectURL(await response.blob());const a=document.createElement('a');a.href=url;a.download=({bookings:'预约名单',verification:'核销流水',points:'积分流水',redemptions:'兑换订单'}[job.kind||'bookings'])+'.csv';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);});line.append(button);}if(job.error)line.append(document.createTextNode(' · '+job.error));$('exportJobs').append(line);}if(jobs.some(j=>j.state==='pending'))exportTimer=setTimeout(()=>{if(token===$('token').value&&actor)run(exportJobs);},1500);}
async function backups(){const items=await api('backups');$('backupList').replaceChildren();for(const item of items){const o=document.createElement('option');o.value=item.name;o.textContent=item.name+' ('+item.size+' 字节)';$('backupList').append(o);}}
$('reloadBackups').onclick=()=>run(backups);
$('backup').onclick=()=>run(async()=>{await api('backup',{});await backups();});
$('restore').onclick=()=>run(async()=>{const result=await api('restore',{name:$('backupList').value,confirm:$('restoreConfirm').value});$('restoreConfirm').value='';page=1;await load();await backups();$('scanHint').textContent='恢复完成，恢复前备份：'+result.safety;});

$('loadLimits').onclick=()=>run(async()=>{$('limits').value=JSON.stringify(await api('limits'),null,2);});
$('saveLimits').onclick=()=>run(async()=>{await api('limits',{limits:JSON.parse($('limits').value)});});

async function loadPolicy(){const r=await api('backup-policy');$('autoEnabled').checked=r.policy.enabled;$('autoInterval').value=r.policy.intervalMinutes;$('autoKeep').value=r.policy.keep;$('backupState').textContent=r.state.lastError?'备份失败：'+r.state.lastError:r.state.lastSuccess?'最近成功：'+new Date(r.state.lastSuccess).toLocaleString():'服务每30秒检查计划，启动时补执行到期备份';}
$('loadPolicy').onclick=()=>run(loadPolicy);
$('savePolicy').onclick=()=>run(async()=>{await api('backup-policy',{enabled:$('autoEnabled').checked,intervalMinutes:Number($('autoInterval').value),keep:Number($('autoKeep').value)});await loadPolicy();});

function decodeImage(source){const canvas=document.createElement('canvas');const width=source.videoWidth||source.naturalWidth,height=source.videoHeight||source.naturalHeight;const scale=Math.min(1,1600/Math.max(width,height));canvas.width=Math.round(width*scale);canvas.height=Math.round(height*scale);if(!canvas.width||!canvas.height)return null;const context=canvas.getContext('2d',{willReadFrequently:true});context.drawImage(source,0,0);const pixels=context.getImageData(0,0,canvas.width,canvas.height);return jsQR(pixels.data,pixels.width,pixels.height)?.data;}
let qrImageRequest=0;
$('qrFile').onchange=()=>run(async()=>{const file=$('qrFile').files[0];if(!file)return;const request=++qrImageRequest,owner=$('token').value,session=selected,version=loadVersion;$('code').value='';$('scanHint').textContent='正在识别图片…';const url=URL.createObjectURL(file);try{const image=new Image();image.src=url;await image.decode();if(request!==qrImageRequest||owner!==$('token').value||session!==selected||version!==loadVersion)return;const value=decodeImage(image);if(!value)throw Error('未识别到二维码，请选择完整清晰的图片');$('code').value=value;$('scanHint').textContent='图片已识别，请确认当前场次后点击核销';}catch(error){if(request===qrImageRequest&&owner===$('token').value&&session===selected&&version===loadVersion){$('code').value='';$('scanHint').textContent=error.message;throw error;}}finally{URL.revokeObjectURL(url);if(request===qrImageRequest)$('qrFile').value='';}});
let logPage=1;
async function queryLogs(){const result=await api('logs?'+new URLSearchParams({page:logPage,search:$('logSearch').value,action:$('logAction').value,archived:$('logArchiveFilter').value}));$('logs').replaceChildren();for(const log of result.items){const p=document.createElement('p');p.textContent=new Date(log.created).toLocaleString()+' '+log.action+' '+log.detail;$('logs').append(p);}$('logPageInfo').textContent=logPage+' 页，共 '+result.total+' 条';$('prevLogs').disabled=logPage<=1;$('nextLogs').disabled=logPage*result.size>=result.total;}
$('queryLogs').onclick=()=>run(async()=>{logPage=1;await queryLogs();});$('prevLogs').onclick=()=>run(async()=>{logPage=Math.max(1,logPage-1);await queryLogs();});$('nextLogs').onclick=()=>run(async()=>{logPage++;await queryLogs();});
$('loadStockLogs').onclick=()=>run(async()=>{const items=await api('stock-logs?session='+selected);$('stockLogs').replaceChildren();for(const row of items){const p=document.createElement('p');p.textContent=new Date(row.created).toLocaleString()+' / '+row.actor+' / 名额变动 '+row.delta+' / 锁定变动 '+row.held_delta+' / '+row.reason;$('stockLogs').append(p);}});

$('bannerFile').onchange=()=>run(async()=>{const file=$('bannerFile').files[0];if(!file)return;if(file.size>2*1024*1024)throw Error('图片不能超过2MB');const data=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result.split(',')[1]);reader.onerror=()=>reject(Error('图片读取失败'));reader.readAsDataURL(file);});const result=await api('banner',{data});$('banner').value=result.path;$('bannerPreview').src=result.path;$('bannerPreview').hidden=false;$('bannerFile').value='';return '海报已上传，请保存场次';});
$('removeBanner').onclick=()=>{$('banner').value='';$('bannerPreview').hidden=true;};
$('archiveLogs').onclick=()=>run(async()=>{const before=new Date($('archiveBefore').value).getTime();const result=await api('logs/archive',{before});$('scanHint').textContent='已归档 '+result.archived+' 条日志';await queryLogs();});
async function loadHealth(){const result=await api('health');$('healthStatus').replaceChildren();const summary=document.createElement('p');summary.textContent='数据库正常 / 已运行 '+result.uptimeSeconds+' 秒 / 预约 '+result.bookings+' 笔 / 磁盘剩余 '+(result.diskFreeBytes/1024**3).toFixed(2)+' GB';$('healthStatus').append(summary);if(result.http){const requests=document.createElement('p');requests.textContent=(result.http.edge==='go'?'应用回源请求 ':'累计请求 ')+result.http.requests+' 次 / 服务错误 '+result.http.errors+' 次 / 正在处理 '+result.http.active+' 个 / 最近样本服务端P99 '+result.http.responseP99Ms+' ms / 状态查询最近样本P99 '+result.http.statusResponseP99Ms+' ms（不含客户端建连）';$('healthStatus').append(requests);}for(const alert of result.alerts){const p=document.createElement('p');p.textContent='告警 · '+alert;p.style.color='#a53928';$('healthStatus').append(p);}}
$('loadHealth').onclick=()=>run(loadHealth);
function pendingItems(){try{const items=JSON.parse(localStorage.getItem('pendingVerification')||'[]');return Array.isArray(items)?items:[];}catch{return [];}}
async function queueOwner(){if(!actor||!['super','operator','verifier'].includes(actor.role))throw Error('请先加载核销权限');const digest=await crypto.subtle.digest('SHA-256',new TextEncoder().encode($('token').value));return [...new Uint8Array(digest)].map(v=>v.toString(16).padStart(2,'0')).join('');}
async function showPending(){const owner=await queueOwner();const items=pendingItems().filter(item=>item.owner===owner);$('pendingList').replaceChildren();for(const item of items){const p=document.createElement('p');p.textContent='待联网确认 · 场次 '+item.session+' / '+item.code+' / '+new Date(item.created).toLocaleString()+(item.error?' / '+item.error:'');const button=document.createElement('button');button.textContent='移除本机暂存';button.disabled=syncing;button.onclick=()=>run(async()=>{if(syncing)throw Error('同步中，请稍后重试');localStorage.setItem('pendingVerification',JSON.stringify(pendingItems().filter(row=>!(row.owner===owner&&row.id===item.id))));await showPending();return '已移除本机暂存，未改变服务端核销状态';});p.append(button);$('pendingList').append(p);}if(!items.length)$('pendingList').textContent='当前无待核验记录';}
$('queueVerify').onclick=()=>run(async()=>{const owner=await queueOwner();const code=$('code').value.trim().split('.')[0].toUpperCase();if(!code)throw Error('请先扫码或输入凭证');if(code.startsWith('R'))throw Error('积分兑换必须联网确认，不支持离线领取');const items=pendingItems();if(items.length>=200)throw Error('本机待核验记录已满，请先同步');if(!items.some(item=>item.owner===owner&&item.session===selected&&item.code===code)){items.push({id:crypto.randomUUID(),owner,session:selected,code,created:Date.now()});localStorage.setItem('pendingVerification',JSON.stringify(items));}await showPending();$('scanHint').textContent='已暂存，联网核验前请等待确认';});
let syncing=false;
async function syncPending(){
  if(syncing)return;
  syncing=true;
  try{
    const owner=await queueOwner();
    const items=pendingItems().filter(item=>item.owner===owner);
    for(const item of items){
      try{
        const result=await api('verify',{session:item.session,code:item.code,operationId:item.id,device:'离线待同步记录'});
        localStorage.setItem('pendingVerification',JSON.stringify(pendingItems().filter(row=>row.id!==item.id)));
        $('scanHint').textContent=result.message;
      }catch(error){
        const remaining=pendingItems().map(row=>row.id===item.id?{...row,error:error.message}:row);
        localStorage.setItem('pendingVerification',JSON.stringify(remaining));
        if(!error.status||[403,429,503].includes(error.status))throw error;
      }
      await new Promise(resolve=>setTimeout(resolve,150));
    }
    await load();
  }finally{syncing=false;await showPending();}
}
$('syncPending').onclick=()=>run(syncPending);
window.addEventListener('online',()=>{if(actor&&['super','operator','verifier'].includes(actor.role))run(syncPending);});

$('savePoints').onclick=()=>run(async()=>{const result=await api('points',{user:$('pointsUser').value,store:$('pointsStore').value,reference:$('pointsReference').value,kind:$('pointsKind').value,amount:$('pointsAmount').value,points:Number($('pointsQuantity').value)});$('pointsResult').textContent=(result.replayed?'已登记过此单':'登记成功')+'，剩余积分 '+result.balance;});

$('auditExport').onclick=()=>run(async()=>{await api('export-jobs',{kind:$('auditKind').value,session:$('auditKind').value==='verification'?selected:0,search:$('auditSearch').value,since:$('auditSince').value?new Date($('auditSince').value).getTime():0,until:$('auditUntil').value?new Date($('auditUntil').value).getTime():undefined});$('auditExportResult').textContent='任务已创建，可在预约名单下方的导出任务列表下载';await exportJobs();});

$('updateStaff').onclick=()=>run(async()=>{await api('staff/update',{name:$('staffName').value,newName:$('staffNewName').value||$('staffName').value,role:$('staffRole').value,enabled:$('staffEnabled').checked});await load();});
$('readUserLimit').onclick=()=>run(async()=>{$('userLimit').value=JSON.stringify((await api('user-limit')).limit);});
$('saveUserLimit').onclick=()=>run(async()=>{await api('user-limit',{limit:JSON.parse($('userLimit').value)});});

for(const action of ['publish','start','end','pause','resume'])$('action-'+action).onclick=()=>run(async()=>{await api('session/action',{session:selected,action,reason:$('sessionActionReason').value});await load();return '场次状态已更新';});

$('rotateStaff').onclick=()=>run(async()=>{ $('staffToken').textContent='';const owner=$('token').value;const r=await api('staff/rotate',{name:$('staffName').value,reason:$('staffRotateReason').value});if(owner!==$('token').value)return;$('staffToken').textContent='旧凭证已失效，请立即保存新凭证（仅显示本次）：'+r.token;await load();});
$('hideStaffToken').onclick=()=>{$('staffToken').textContent='';};
