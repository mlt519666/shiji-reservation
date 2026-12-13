let mallPage=1,mallBusy=false,mallRequest=0,mallCode='',mallTimer;
const redeemKeys=new Map();
function element(tag,text,className){const node=document.createElement(tag);if(text!==undefined)node.textContent=text;if(className)node.className=className;return node;}
async function mallApi(path,data){
  try {
    const response=await customerFetch('/api/'+path,{method:data?'POST':'GET',headers:{'Content-Type':'application/json'},body:data?JSON.stringify(data):undefined,signal:AbortSignal.timeout(15000)});
    const result=await response.json();
    if(!response.ok)throw Error(result.error);
    return result;
  } catch(error) {
    if(error.name==='TimeoutError')throw Error('积分小铺连接超时，请稍后重试。');
    throw error;
  }
}
function mallButton(label,action,parent){const button=element('button',label,'soft-button');button.onclick=()=>mallRun(action);parent.append(button);return button;}
async function mallRun(action){if(mallBusy)return;mallBusy=true;$('mallMessage').textContent='处理中…';try{await action();$('mallMessage').textContent='操作成功';await loadMall();if(memberDialog.open)await loadMember();}catch(error){$('mallMessage').textContent=error.message;}finally{mallBusy=false;}}
async function loadMall(){
  const request=++mallRequest,code=ticketCode;mallCode=code;
  $('mallBalance').textContent='—';$('mallRewards').replaceChildren();$('mallOrders').replaceChildren();$('mallPrev').disabled=true;$('mallNext').disabled=true;$('mallPage').textContent='—';
  if(!code){
    $('mallMessage').textContent='请先预约，再使用会员积分兑换。';
    $('mallOrders').append(element('p','完成预约后，可在这里查看兑换记录。','empty'));
    return;
  }
  try{
    const result=await mallApi('mall?'+new URLSearchParams({code,page:mallPage}));
    if(request!==mallRequest||code!==ticketCode)return;
    $('mallBalance').textContent=result.balance;mallPage=result.page;$('mallRewards').replaceChildren();$('mallOrders').replaceChildren();
    for(const reward of result.rewards){
      const card=element('section',undefined,'reward-card redeem-card');
      const illustration=element('img',undefined,'reward-illustration');
      illustration.alt='';
      illustration.loading='lazy';
      illustration.src=/^\/shop-art\/[a-z0-9-]+\.webp$/.test(reward.image||'')
        ?reward.image:reward.kind==='voucher'?'/ui-art/voucher.webp':'/ui-art/gift.webp';
      const info=element('div',undefined,'reward-info');
      info.append(element('span',reward.kind==='gift'?'礼品':'现金券','reward-type'),
        element('h3',customerLabel(reward.title,'积分礼品')),element('p',reward.description),
        element('p',publicActivityLocation(reward.store)),element('strong',reward.cost+' 积分','pixel reward-cost'));
      card.append(illustration,info);
      card.append(element('p','剩余 '+reward.stock+' 份','reward-stock'));
      const button=mallButton(!reward.stock?'已兑完':reward.cost>result.balance?'积分不足':'确认兑换',async()=>{const key='redeem:'+code+':'+reward.id;if(!redeemKeys.has(key)){const requestId=localStorage.getItem(key)||crypto.randomUUID();redeemKeys.set(key,requestId);localStorage.setItem(key,requestId);}await mallApi('mall/redeem',{code,reward:reward.id,requestId:redeemKeys.get(key),expectedCost:reward.cost});redeemKeys.delete(key);localStorage.removeItem(key);},card);
      button.setAttribute('aria-label',button.textContent+' · '+reward.title+' · '+reward.cost+' 积分');
      button.disabled=!reward.stock||reward.cost>result.balance;
      $('mallRewards').append(card);
    }
    if(!result.rewards.length)$('mallRewards').append(element('p','小礼物还在准备中，请稍后再来。','empty'));
    for(const order of result.orders){
      const card=element('article',undefined,'reward-card reward-order');
      const heading=element('div',undefined,'reward-order-heading');
      const illustration=element('span',undefined,'reward-illustration '+order.kind);
      illustration.setAttribute('aria-hidden','true');
      const info=element('div',undefined,'reward-info');
      const state=element('span',({pending:'待到店领取',fulfilled:'已领取',cancelled:'已取消，积分已退回'})[order.status],
        'reward-order-state '+order.status);
      info.append(element('h3',customerLabel(order.title,'积分兑换')),state);
      heading.append(illustration,info);
      const details=element('div',undefined,'reward-order-details');
      details.append(element('p',publicActivityLocation(order.store)),
        element('strong',order.cost+' 积分','pixel reward-cost'));
      card.append(heading,details,element('p',order.description),element('p',timestamp(order.created)));
      if(order.status==='pending'){
        const actions=element('div',undefined,'reward-order-actions');
        mallButton('出示兑换码',async()=>showRewardTicket(order.code),actions);
        mallButton('取消兑换并退回积分',async()=>mallApi('mall/cancel',{code,order:order.code}),actions);
        card.append(actions);
      }
      $('mallOrders').append(card);
    }
    if(!result.orders.length)$('mallOrders').append(element('p','还没有兑换记录哦。','empty'));
    $('mallPage').textContent=mallPage+' / '+Math.max(1,Math.ceil(result.total/result.size));$('mallPrev').disabled=mallPage<=1;$('mallNext').disabled=mallPage*result.size>=result.total;
  }catch(error){if(request===mallRequest)$('mallMessage').textContent=error.message;}
}
async function showRewardTicket(order){
  clearInterval(mallTimer);$('rewardQr').removeAttribute('src');$('rewardCode').textContent=order;$('rewardTicketStatus').textContent='正在更新兑换凭证';
  if(!$('rewardDialog').open)$('rewardDialog').showModal();
  async function update(){try{const result=await mallApi('mall-ticket?'+new URLSearchParams({code:mallCode,order}));if(!$('rewardDialog').open||$('rewardCode').textContent!==order)return;if(result.status!=='pending'){$('rewardQr').removeAttribute('src');$('rewardTicketStatus').textContent=result.status==='fulfilled'?'已领取':'已取消';clearInterval(mallTimer);return;}$('rewardQr').src=result.image;$('rewardTicketStatus').textContent='每15秒刷新，请在兑换门店出示';}catch(error){$('rewardQr').removeAttribute('src');$('rewardTicketStatus').textContent=error.message;}}
  await update();if($('rewardDialog').open&&$('rewardCode').textContent===order)mallTimer=setInterval(update,15000);
}
function showMallOrders(show) {
  $('mallHistory').hidden = !show;
  $('toggleMallOrders').setAttribute('aria-expanded',String(show));
}
$('toggleMallOrders').onclick=()=>showMallOrders($('mallHistory').hidden);
$('openMall').onclick=$('tabMall').onclick=async()=>{
  mallPage=1;
  showMallOrders(false);
  $('mallMessage').textContent='正在同步会员积分…';
  $('mallDialog').showModal();
  $('mallDialog').scrollTop=0;
  await sessionsReady;
  if (!$('mallDialog').open) return;
  $('mallMessage').textContent='';
  loadMall();
};
$('closeMall').onclick=()=>{$('mallDialog').close();if(memberDialog.open)loadMember();};
$('mallPrev').onclick=()=>{mallPage--;loadMall();};$('mallNext').onclick=()=>{mallPage++;loadMall();};
$('closeReward').onclick=()=>$('rewardDialog').close();$('rewardDialog').addEventListener('close',()=>{clearInterval(mallTimer);loadMall();});
