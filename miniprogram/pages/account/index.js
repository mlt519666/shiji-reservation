Page({
 data:{config:{},agreed:false,profile:null,nickname:'',bookings:[],page:1,pages:1,sessions:[],selected:0,reminders:[],reminderPage:1,reminderPages:1,busy:false,message:''},
 onShow(){this.refresh();},
 async refresh(){
  try{
   const [config,sessions]=await Promise.all([getApp().request('client-config'),getApp().request('sessions')]);
   this.setData({config,sessions});
   if(!getApp().authHeader().Authorization)return this.setData({profile:null,bookings:[],reminders:[]});
   const [profile,bookings,reminders]=await Promise.all([getApp().request('auth/me'),getApp().request('my-bookings?page='+this.data.page),getApp().request('reminders?page='+this.data.reminderPage)]);
   this.setData({profile,nickname:profile.nickname,bookings:bookings.items,page:bookings.page,pages:Math.max(1,Math.ceil(bookings.total/bookings.size)),
     reminders:reminders.items.map(item=>({...item,state:({scheduled:'等待提醒',blocked:'微信发送未接通',sent:'已提醒',expired:'已过期',cancelled:'已取消',sending:'发送中',unknown:'结果待核对',failed:'发送失败'})[item.status]})),reminderPage:reminders.page,reminderPages:Math.max(1,Math.ceil(reminders.total/reminders.size))});
  }catch(error){if(error.status===401)this.setData({profile:null,bookings:[],reminders:[]});this.setData({message:error.message});}
 },
 agree(event){this.setData({agreed:event.detail.value.includes('agree')});},
 nickname(event){this.setData({nickname:event.detail.value});},
 select(event){this.setData({selected:Number(event.detail.value)});},
 async privacy(){try{const p=await getApp().request('privacy');wx.showModal({title:'隐私与会员说明',content:p.operator+'\n'+p.contact+'\n\n'+p.purposes.join('\n\n')+'\n\n'+p.rights,showCancel:false});}catch(error){this.setData({message:error.message});}},
 async login(){
  if(this.data.busy)return;if(!this.data.agreed)return this.setData({message:'请先阅读并同意隐私说明'});
  this.setData({busy:true});
  try{const login=await new Promise((resolve,reject)=>wx.login({success:resolve,fail:()=>reject(Error('微信登录失败，请重试'))}));
   const result=await getApp().request('auth/login',{code:login.code,privacyAccepted:true,privacyVersion:this.data.config.privacyVersion,nickname:this.data.nickname});
   wx.setStorageSync('customerAuth',result);this.setData({message:'登录成功',page:1});await this.refresh();
  }catch(error){this.setData({message:error.message});}finally{this.setData({busy:false});}
 },
 async logout(){if(this.data.busy)return;this.setData({busy:true});try{await getApp().request('auth/logout',{});wx.removeStorageSync('customerAuth');this.setData({profile:null,bookings:[],reminders:[],message:'已退出登录'});}catch(error){this.setData({message:error.message});}finally{this.setData({busy:false});}},
 async saveName(){try{await getApp().request('auth/profile',{nickname:this.data.nickname});const saved=wx.getStorageSync('customerAuth');if(saved)wx.setStorageSync('customerAuth',{...saved,nickname:this.data.nickname});await this.refresh();}catch(error){this.setData({message:error.message});}},
 async phone(event){if(!event.detail.code)return this.setData({message:'未授权手机号，不影响免费预约'});try{await getApp().request('auth/phone',{code:event.detail.code});await this.refresh();this.setData({message:'手机号已绑定'});}catch(error){this.setData({message:error.message});}},
 openBooking(event){const b=this.data.bookings.find(item=>item.id===event.currentTarget.dataset.id);if(!b)return;wx.setStorageSync('selectedSession',b.session);wx.setStorageSync('ticket:'+b.session+':'+b.user,b.code);wx.navigateTo({url:'/pages/member/index?code='+encodeURIComponent(b.code)});},
 async remind(event){
  if(this.data.busy)return;const scene=this.data.sessions[this.data.selected];if(!scene)return;
  const channel=event.currentTarget.dataset.channel;this.setData({busy:true});
  try{
   if(channel==='sms'&&!this.data.profile.phone)throw Error('请先主动授权绑定手机号');
   if(channel==='wechat'){
    const template=this.data.config.reminderTemplateId;if(!template)throw Error('经营方尚未配置订阅模板');
    const accepted=await new Promise((resolve,reject)=>wx.requestSubscribeMessage({tmplIds:[template],success:resolve,fail:()=>reject(Error('订阅授权失败'))}));
    if(accepted[template]!=='accept')throw Error('未授权提醒，不影响预约');
   }
   await getApp().request('reminders',{session:scene.id,channel,enabled:true,accepted:channel==='wechat'||channel==='sms'});
   this.setData({message:'提醒已登记；微信送达以平台结果为准'});await this.refresh();
  }catch(error){this.setData({message:error.message});}finally{this.setData({busy:false});}
 },
 async cancel(event){try{const item=this.data.reminders.find(r=>r.id===Number(event.currentTarget.dataset.id));if(!item)return;await getApp().request('reminders',{session:item.session,channel:item.channel,enabled:false});await this.refresh();}catch(error){this.setData({message:error.message});}},
 async read(event){try{await getApp().request('reminders/read',{id:Number(event.currentTarget.dataset.id)});await this.refresh();}catch(error){this.setData({message:error.message});}},
 previous(){if(this.data.page>1){this.setData({page:this.data.page-1});this.refresh();}},
 next(){if(this.data.page<this.data.pages){this.setData({page:this.data.page+1});this.refresh();}},
 reminderPrevious(){if(this.data.reminderPage>1){this.setData({reminderPage:this.data.reminderPage-1});this.refresh();}},
 reminderNext(){if(this.data.reminderPage<this.data.reminderPages){this.setData({reminderPage:this.data.reminderPage+1});this.refresh();}}
});
