const roles = {
  super:{label:'超级管理员',summary:'全店运营、工作人员、系统配置、备份恢复及撤销核销。',canVerify:true},
  operator:{label:'运营',summary:'管理场次、库存、积分与兑换，处理核销和名单导出。',canVerify:true},
  verifier:{label:'核销员',summary:'办理入场核销、兑换领取和本人暂存记录同步。',canVerify:true},
  readonly:{label:'只读',summary:'查看预约名单、流水及兑换记录，并按权限导出。',canVerify:false},
};

Page({
  data:{actor:null,role:null,message:'',hasWebView:false},
  async onShow() {
    const app = getApp();
    const session = app.globalData.staffSession;
    if (!session) return this.switchIdentity();
    this.setData({actor:null,role:null,message:''});
    try {
      const {actor} = await app.staffRequest('staff/me');
      if (app.globalData.staffSession !== session) return;
      const role = roles[actor.role];
      if (!role) throw Error('工作人员角色无效');
      session.actor = actor;
      this.setData({actor,role,hasWebView:/^https:\/\//.test(app.globalData.adminWebUrl)});
    } catch (error) {
      if (app.globalData.staffSession !== session) return;
      if (error.status === 403) app.globalData.staffSession = null;
      this.setData({message:error.message});
    }
  },
  openVerification() {
    if (this.data.role?.canVerify) wx.navigateTo({url:'/pages/verify/index'});
  },
  openAdmin() {
    if (this.data.actor && this.data.hasWebView) wx.navigateTo({url:'/pages/admin/index'});
  },
  copyAdmin() {
    if (!this.data.actor) return;
    const {adminWebUrl,baseUrl} = getApp().globalData;
    wx.setClipboardData({data:adminWebUrl || baseUrl.replace(/\/$/,'')+'/admin.html'});
  },
  async switchIdentity() {
    const app=getApp();
    const session=app.globalData.staffSession;
    app.globalData.staffSession = null;
    if (session) await app.staffRequest('staff/logout',{},session.token).catch(()=>{});
    wx.reLaunch({url:'/pages/login/index'});
  },
});
