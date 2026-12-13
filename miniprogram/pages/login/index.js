Page({
  data:{mode:'customer',config:null,agreed:false,busy:false,message:''},
  async onLoad() {
    try {
      this.setData({config:await getApp().request('client-config')});
    } catch (error) {
      this.setData({message:error.message});
    }
  },
  select(event) {
    if (this.data.busy) return;
    this.token = '';
    this.setData({mode:event.currentTarget.dataset.mode,message:''});
  },
  agree(event) {
    this.setData({agreed:event.detail.value.includes('agree')});
  },
  credential(event) {
    this.token = event.detail.value;
  },
  async privacy() {
    try {
      const policy = await getApp().request('privacy');
      wx.showModal({title:'隐私与会员说明',content:[policy.operator,policy.contact,...policy.purposes,policy.rights].join('\n\n'),showCancel:false});
    } catch (error) {
      this.setData({message:error.message});
    }
  },
  async enterCustomer() {
    if (this.data.busy || !this.data.config) return;
    const app = getApp();
    const {authMode,privacyVersion,wechatConfigured} = this.data.config;
    this.setData({busy:true,message:''});
    try {
      if (app.authHeader().Authorization) {
        try {
          await app.request('auth/me');
        } catch (error) {
          if (error.status !== 401) throw error;
        }
      }
      if (authMode === 'wechat' && !app.authHeader().Authorization) {
        if (!wechatConfigured) throw Error('当前服务尚未配置微信登录');
        if (!this.data.agreed) throw Error('请先阅读并同意隐私说明');
        await app.loginCustomer(privacyVersion);
      }
      app.globalData.staffSession = null;
      wx.reLaunch({url:'/pages/index/index'});
    } catch (error) {
      this.setData({message:error.message});
    } finally {
      this.setData({busy:false});
    }
  },
  async enterStaff() {
    if (this.data.busy) return;
    const token = (this.token || '').trim();
    if (!token) {
      this.setData({message:'请输入工作人员凭证'});
      return;
    }
    const app = getApp();
    app.globalData.staffSession = null;
    this.setData({busy:true,message:''});
    try {
      const {actor} = await app.staffRequest('staff/me',undefined,token);
      app.globalData.staffSession = {token,actor};
      this.token = '';
      wx.reLaunch({url:'/pages/staff/index'});
    } catch (error) {
      this.setData({message:error.message});
    } finally {
      this.setData({busy:false});
    }
  },
});
