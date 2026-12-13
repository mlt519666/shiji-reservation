let adminMallPage=1;
async function loadMallAdmin(){
  const data=await api('mall-admin?page='+adminMallPage);adminMallPage=data.page;
  $('rewardList').replaceChildren();$('orderList').replaceChildren();
  for(const reward of data.rewards){const p=document.createElement('p');p.textContent=reward.title+' / '+reward.cost+'积分 / 库存'+reward.stock+' / '+(reward.active?'上架':'下架')+' / '+reward.store;
    if(['super','operator'].includes(actor.role)){const edit=document.createElement('button');edit.textContent='编辑';edit.onclick=()=>{for(const [id,key] of [['rewardId','id'],['rewardName','title'],['rewardKind','kind'],['rewardCost','cost'],['rewardStock','stock'],['rewardStore','store'],['rewardDescription','description']])$(id).value=reward[key];$('rewardActive').checked=!!reward.active;openAdminModule('rewardPanel');$('rewardName').focus();};p.append(edit);}$('rewardList').append(p);}
  for(const order of data.orders){const p=document.createElement('p');p.textContent=order.user+' / '+order.title+' / '+order.cost+'积分 / '+({pending:'待领取',fulfilled:'已领取',cancelled:'已取消'})[order.status]+' / '+order.code+' / '+(order.fulfilled_by||'')+' / '+(order.fulfilled_at?new Date(order.fulfilled_at).toLocaleString():'');$('orderList').append(p);}
  $('adminMallPage').textContent=adminMallPage+'页 / 共'+data.total+'单';$('adminMallPrev').disabled=adminMallPage<=1;$('adminMallNext').disabled=adminMallPage*data.size>=data.total;
}
$('loadMallAdmin').onclick=()=>run(loadMallAdmin);
$('saveReward').onclick=()=>run(async()=>{const saved=await api('mall/reward',{id:Number($('rewardId').value),title:$('rewardName').value,kind:$('rewardKind').value,cost:Number($('rewardCost').value),stock:Number($('rewardStock').value),store:$('rewardStore').value,description:$('rewardDescription').value,active:$('rewardActive').checked});$('rewardId').value=saved.id;$('rewardResult').textContent='兑换项目已保存';await loadMallAdmin();});
$('clearReward').onclick=()=>{for(const id of ['rewardId','rewardName','rewardCost','rewardStock','rewardStore','rewardDescription'])$(id).value='';$('rewardActive').checked=false;};
$('adminMallPrev').onclick=()=>run(async()=>{adminMallPage--;await loadMallAdmin();});$('adminMallNext').onclick=()=>run(async()=>{adminMallPage++;await loadMallAdmin();});
$('fulfillReward').onclick=()=>run(async()=>{const value=$('fulfillmentCode').value.trim();if(!value)throw Error('请先填写兑换凭证');const result=await api('mall/fulfill',{store:$('fulfillmentStore').value,...(value.includes('.')?{token:value}:{order:value})});$('fulfillmentResult').textContent=result.message+' / '+result.order.user+' / '+result.order.title+' / '+result.order.fulfilled_by;if(actor.role!=='verifier')await loadMallAdmin();});
