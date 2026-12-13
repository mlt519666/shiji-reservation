Page({
  data:{mode:'customer',register:false,showPassword:false,config:null,agreed:false,busy:false,message:''},
  async onLoad() {
    try {
      this.setData({config:await getApp().request('client-config')});
    } catch (error) {
      this.setData({message:error.message});
    }
  },
  select(event) {
    if (this.data.busy) return;
    this.setData({mode:event.currentTarget.dataset.mode,register:false,showPassword:false,message:''});
  },
  agree(event) {
    this.setData({agreed:event.detail.value.includes('agree')});
  },
  async privacy() {
    try {
      const policy = await getApp().request('privacy');
      wx.showModal({title:'隐私与会员说明',content:[policy.operator,policy.contact,...policy.purposes,policy.rights].join('\n\n'),showCancel:false});
    } catch (error) {
      this.setData({message:error.message});
    }
  },
  registration() {
    this.setData({register:!this.data.register,showPassword:false,message:''});
  },
  showPassword() {
    this.setData({showPassword:!this.data.showPassword});
  },
  async authenticate(event) {
    if (this.data.busy || !this.data.config) return;
    const app=getApp(),staff=this.data.mode==='staff',register=this.data.register;
    const {username='',password='',invite}=event.detail.value;
    if (!username.trim() || password.length<6) return this.setData({message:'请输入用户名和至少 6 位密码'});
    if (!staff && register && !this.data.agreed) return this.setData({message:'请阅读并同意隐私与会员说明'});
    this.setData({busy:true,message:''});
    try {
      const path=(staff?'staff/':'account/')+(register?'register':'login');
      const data={username,password,invite,privacyAccepted:this.data.agreed,privacyVersion:this.data.config.privacyVersion};
      if (staff) {
        const session=await app.staffRequest(path,data);
        app.globalData.staffSession=session;
        wx.reLaunch({url:'/pages/staff/index'});
      } else {
        const session=await app.request(path,data);
        wx.setStorageSync('customerAuth',session);
        app.globalData.staffSession=null;
        wx.reLaunch({url:'/pages/index/index'});
      }
    } catch(error) {
      this.setData({message:error.message});
    } finally {this.setData({busy:false});}
  },
});
