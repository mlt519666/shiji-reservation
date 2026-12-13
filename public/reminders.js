let reminderPage=1,reminderBusy=false,reminderRequest=0;
const reminderLabels={scheduled:'等待提醒',blocked:'微信发送未接通',sending:'发送中',sent:'已提醒',cancelled:'已取消',expired:'已过期',failed:'发送失败',unknown:'结果待核对'};
async function reminderApi(path,data){
 const response=await fetch('/api/'+path,{method:data?'POST':'GET',headers:{'Content-Type':'application/json'},body:data?JSON.stringify(data):undefined,signal:AbortSignal.timeout(12000)})
   .catch(()=>{throw Error('连接超时或已断开，请稍后重试。');});
 const result=await response.json().catch(()=>null);
 if(!response.ok||!result)throw Error(result?.error||'服务暂时无法响应，请稍后重试。');
 return result;
}
async function reminderAction(fn){if(reminderBusy)return;reminderBusy=true;reminderRequest++;try{await fn();await loadReminders();}catch(error){$('reminderMessage').textContent=error.message;}finally{reminderBusy=false;}}
async function loadReminders(){
 const request=++reminderRequest,user=$('user').value.trim();if(!user){$('myReminders').replaceChildren();$('reminderPage').textContent='1 / 1';$('reminderPrev').disabled=true;$('reminderNext').disabled=true;return $('reminderMessage').textContent='请先在预约页填写昵称。';}
 try{const result=await reminderApi('reminders?'+new URLSearchParams({user,page:reminderPage}));if(request!==reminderRequest||user!==$('user').value.trim())return;
 $('reminderMessage').textContent='';$('myReminders').replaceChildren();reminderPage=result.page;
 for(const item of result.items){const row=document.createElement('section');row.className='reward-card';const title=document.createElement('h3');title.textContent=publicActivityTitle(item.title);row.append(title);const status=document.createElement('p');status.textContent=(item.channel==='inbox'?'站内':'微信')+' · '+reminderLabels[item.status]+(item.read_at?' · 已读':'')+(item.error?' / '+item.error:'');row.append(status);
 const button=(label,fn)=>{const b=document.createElement('button');b.className='soft-button';b.textContent=label;b.onclick=()=>reminderAction(fn);row.append(b);};
 if(['scheduled','blocked','failed'].includes(item.status))button('取消提醒',()=>reminderApi('reminders',{user,session:item.session,channel:item.channel,enabled:false}));
 if(item.channel==='inbox'&&item.status==='sent'&&!item.read_at)button('标为已读',()=>reminderApi('reminders/read',{user,id:item.id}));
 $('myReminders').append(row);}
 if(!result.items.length)$('reminderMessage').textContent='还没有提醒，选个未来场次，提前收好期待。';
 $('reminderPage').textContent=result.page+' / '+Math.max(1,Math.ceil(result.total/result.size));$('reminderPrev').disabled=result.page<=1;$('reminderNext').disabled=result.page*result.size>=result.total;
 }catch(error){if(request!==reminderRequest||user!==$('user').value.trim())return;$('myReminders').replaceChildren();$('reminderMessage').textContent=error.message;}
}
$('openReminders').onclick=()=>{reminderPage=1;$('myReminders').replaceChildren();$('reminderDialog').showModal();loadReminders();};
$('closeReminders').onclick=()=>$('reminderDialog').close();
$('addReminder').onclick=()=>reminderAction(()=>reminderApi('reminders',{user:$('user').value.trim(),session:selected,channel:'inbox',enabled:true}));
$('refreshReminders').onclick=loadReminders;
$('reminderPrev').onclick=()=>{reminderPage--;loadReminders();};$('reminderNext').onclick=()=>{reminderPage++;loadReminders();};
setInterval(()=>{if($('reminderDialog').open&&!document.hidden&&!reminderBusy)loadReminders();},10000);
$('openPrivacy').onclick = async () => {
  const content = $('privacyContent');
  content.textContent = '正在加载隐私说明…';
  $('privacyDialog').showModal();
  try {
    const p = await reminderApi('privacy');
    content.replaceChildren(...[p.operator,p.contact,...p.purposes,p.rights,'版本：'+p.version].map(text => {
      const paragraph = document.createElement('p');
      paragraph.textContent = text;
      return paragraph;
    }));
  } catch {
    content.textContent = '隐私说明加载失败，请关闭后重新打开。';
  }
};
$('closePrivacy').onclick=()=>$('privacyDialog').close();
reminderApi('client-config').then(config=>{if(config.authMode==='wechat'){$('user').disabled=true;$('reserve').hidden=true;$('addReminder').disabled=true;$('message').textContent='请通过微信小程序登录后预约；网页仅展示活动。';}}).catch(()=>{});
