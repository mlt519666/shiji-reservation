Page({
  data:{balance:null,code:'',rewards:[],orders:[],page:1,pages:1,message:'',busy:false,qr:'',order:''},
  onLoad(query){this.setData({code:query.code||''});this.keys={};},
  onShow(){this.hidden=false;this.load();if(this.data.order){this.ticket();this.timer=setInterval(()=>this.ticket(),15000);}},
  onHide(){this.hidden=true;clearInterval(this.timer);this.clearQr();},
  onUnload(){this.closed=true;clearInterval(this.timer);this.clearQr();},
  clearQr(){if(this.data.qr)wx.getFileSystemManager().unlink({filePath:this.data.qr});this.setData({qr:''});},
  request(path,data){return new Promise((resolve,reject)=>wx.request({url:getApp().globalData.baseUrl+'/api/'+path,method:data?'POST':'GET',data,header:getApp().authHeader(),timeout:5000,success:r=>r.statusCode===200?resolve(r.data):reject(Error(r.data.error||'操作失败')),fail:()=>reject(Error('网络异常，请稍后重试'))}));},
  async load(){
    if(!this.data.code)return this.setData({message:'请先完成预约，再使用会员积分兑换。'});
    try{const result=await this.request('mall?code='+encodeURIComponent(this.data.code)+'&page='+this.data.page);this.setData({balance:result.balance,rewards:result.rewards,orders:result.orders.map(o=>({...o,statusText:({pending:'待到店领取',fulfilled:'已领取',cancelled:'已取消，积分已退回'})[o.status]})),page:result.page,pages:Math.max(1,Math.ceil(result.total/result.size))});}catch(error){this.setData({message:error.message});}
  },
  async redeem(event){
    if(this.data.busy)return;
    const reward=this.data.rewards.find(r=>r.id===Number(event.currentTarget.dataset.id));if(!reward)return;
    wx.showModal({title:'确认兑换',content:'兑换「'+reward.title+'」将扣除'+reward.cost+'积分。请先阅读使用说明。',success:async result=>{if(!result.confirm||this.data.busy)return;this.setData({busy:true});try{const key='redeem:'+this.data.code+':'+reward.id;if(!this.keys[reward.id]){this.keys[reward.id]=wx.getStorageSync(key)||Date.now()+'-'+Math.random().toString(36).slice(2);wx.setStorageSync(key,this.keys[reward.id]);}await this.request('mall/redeem',{code:this.data.code,reward:reward.id,requestId:this.keys[reward.id]});delete this.keys[reward.id];wx.removeStorageSync(key);this.setData({message:'兑换成功，请到指定门店出示兑换码'});await this.load();}catch(error){this.setData({message:error.message});}finally{this.setData({busy:false});}}});
  },
  cancel(event){if(this.data.busy)return;const order=event.currentTarget.dataset.code;wx.showModal({title:'取消兑换',content:'未领取的兑换订单取消后，将退回原扣积分。',success:async result=>{if(!result.confirm||this.data.busy)return;this.setData({busy:true});try{await this.request('mall/cancel',{code:this.data.code,order});this.setData({message:'兑换已取消，积分已退回'});await this.load();}catch(error){this.setData({message:error.message});}finally{this.setData({busy:false});}}});},
  async showCode(event){clearInterval(this.timer);this.clearQr();this.setData({order:event.currentTarget.dataset.code});await this.ticket();this.timer=setInterval(()=>this.ticket(),15000);},
  async ticket(){
    if(this.pending||!this.data.order)return;this.pending=true;const order=this.data.order;
    try{const data=await this.request('mall-ticket?code='+encodeURIComponent(this.data.code)+'&order='+order);if(this.closed||this.hidden||order!==this.data.order)return;if(data.status!=='pending'){this.closeCode();this.setData({message:data.status==='fulfilled'?'兑换已领取':'兑换已取消'});await this.load();return;}
      const filePath=wx.env.USER_DATA_PATH+'/reward-'+Date.now()+'.png';wx.getFileSystemManager().writeFile({filePath,data:data.image.split(',')[1],encoding:'base64',success:()=>{if(this.closed||this.hidden||order!==this.data.order){wx.getFileSystemManager().unlink({filePath});return;}this.clearQr();this.setData({qr:filePath});},fail:()=>{this.clearQr();this.setData({message:'兑换码保存失败，请检查设备存储'});}});
    }catch(error){this.clearQr();this.setData({message:error.message});}finally{this.pending=false;}
  },
  closeCode(){clearInterval(this.timer);this.clearQr();this.setData({order:''});},
  previous(){if(this.data.page>1){this.setData({page:this.data.page-1});this.load();}},
  next(){if(this.data.page<this.data.pages){this.setData({page:this.data.page+1});this.load();}}
});
