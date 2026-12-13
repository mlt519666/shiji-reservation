let reminderAdminPage=1;
const reminderStates={scheduled:'等待提醒',blocked:'未接通',sending:'发送中',sent:'已提醒',cancelled:'已取消',expired:'已过期',failed:'失败',unknown:'结果待核对'};
async function loadReminderAdmin(){
 const [config,jobs]=await Promise.all([api('reminder-config'),api('reminders-admin?page='+reminderAdminPage)]);
 $('reminderEnabled').checked=config.enabled;$('reminderLead').value=config.leadMinutes;$('reminderTemplate').value=config.templateId;$('reminderScene').value=config.scene;$('reminderFields').value=JSON.stringify(config.fields,null,2);
 $('reminderConnection').textContent='微信账号：'+(config.wechatConfigured?'已配置，待平台验证':'未配置')+'；实际发送开关：'+(config.sendEnabled?'已启用':'未启用')+'；短信：'+(config.smsConfigured?'已配置':'未配置')+' / '+(config.smsSendEnabled?'已启用':'未启用')+'；平台风险校验：'+(config.riskEnabled?'已启用':'未启用')+'。站内提醒不依赖微信账号。';
 for(const id of ['reminderEnabled','reminderLead','reminderTemplate','reminderScene','reminderFields','saveReminders'])$(id).disabled=actor?.role!=='super';
 reminderAdminPage=jobs.page;$('reminderJobs').replaceChildren();
 for(const item of jobs.items){const p=document.createElement('p');p.textContent=item.title+' / '+item.user+' / '+(item.channel==='inbox'?'站内':item.channel==='sms'?'短信':'微信')+' / '+reminderStates[item.status]+' / 尝试'+item.attempts+'次'+(item.error?' / '+item.error:'');$('reminderJobs').append(p);}
 $('reminderAdminPage').textContent=jobs.page+'页 / 共'+jobs.total+'条';$('reminderAdminPrev').disabled=jobs.page<=1;$('reminderAdminNext').disabled=jobs.page*jobs.size>=jobs.total;
}
$('loadReminders').onclick=()=>run(loadReminderAdmin);
$('saveReminders').onclick=()=>run(async()=>{await api('reminder-config',{enabled:$('reminderEnabled').checked,leadMinutes:Number($('reminderLead').value),templateId:$('reminderTemplate').value.trim(),scene:$('reminderScene').value,fields:JSON.parse($('reminderFields').value)});await loadReminderAdmin();});
$('reminderAdminPrev').onclick=()=>run(async()=>{reminderAdminPage=Math.max(1,reminderAdminPage-1);await loadReminderAdmin();});
$('reminderAdminNext').onclick=()=>run(async()=>{reminderAdminPage++;await loadReminderAdmin();});
let customerPage=1;
async function loadCustomers(){
 const result=await api('customer-admin?'+new URLSearchParams({page:customerPage,search:$('customerSearch').value}));customerPage=result.page;$('customerList').replaceChildren();
 for(const item of result.items){const row=document.createElement('p');row.textContent=item.nickname+' / '+item.user+' / '+(item.phone||'未授权手机号')+' / '+item.balance+'积分';
  if(['super','operator'].includes(actor?.role)){const button=document.createElement('button');button.textContent='填入积分登记';button.onclick=()=>{$('pointsUser').value=item.user;openAdminModule('pointsPanel');$('pointsUser').focus();};row.append(button);}$('customerList').append(row);}
 if(!result.items.length)$('customerList').textContent='暂无符合条件的微信会员。真实登录后自动建立档案。';
 $('customerPage').textContent=result.page+'页 / 共'+result.total+'人';$('customerPrev').disabled=result.page<=1;$('customerNext').disabled=result.page*result.size>=result.total;
}
$('loadCustomers').onclick=()=>run(async()=>{customerPage=1;await loadCustomers();});
$('customerPrev').onclick=()=>run(async()=>{customerPage=Math.max(1,customerPage-1);await loadCustomers();});
$('customerNext').onclick=()=>run(async()=>{customerPage++;await loadCustomers();});

let alertPage=1;
async function loadAlerts(){const result=await api('alert-events?page='+alertPage);alertPage=result.page;$('alertEvents').replaceChildren();const heading=document.createElement('p');heading.textContent='外部接收端：'+(result.webhookConfigured?'已配置':'未配置')+' / '+(result.webhookEnabled?'已启用':'未启用');$('alertEvents').append(heading);for(const item of result.items){const p=document.createElement('p');p.textContent=new Date(item.created).toLocaleString()+' / '+item.message+' / '+item.status+(item.resolved_at?' / 已解除':' / 待处理')+(item.error?' / '+item.error:'');$('alertEvents').append(p);}$('alertPage').textContent=result.page+'页 / 共'+result.total+'条';$('alertPrev').disabled=result.page<=1;$('alertNext').disabled=result.page*result.size>=result.total;}
$('loadAlerts').onclick=()=>run(loadAlerts);$('alertPrev').onclick=()=>run(async()=>{alertPage=Math.max(1,alertPage-1);await loadAlerts();});$('alertNext').onclick=()=>run(async()=>{alertPage++;await loadAlerts();});
