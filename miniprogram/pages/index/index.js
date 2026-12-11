Page({
  data: {sessions: [], selected: 0, title: '拾集快闪预约', remaining: '—', button: '同步中', disabled: true, authMode:'demo',nickname:'',user: '', code: '', qr: '', booking: false, message: ''},
  onShow() {
    if(!this.fontLoaded){this.fontLoaded=true;wx.loadFontFace({family:'Pixel',global:true,source:'url("'+getApp().globalData.baseUrl+'/fonts/fusion-pixel.woff2")'});}
    this.state=null;this.setData({disabled:true,button:'同步中'});
    const auth=wx.getStorageSync('customerAuth');
    this.setData({user:auth&&auth.expires>Date.now()?auth.user:wx.getStorageSync('demoUser')||'',nickname:auth?.nickname||''});
    getApp().request('client-config').then(config=>{this.setData({authMode:config.authMode});this.loadSessions();}).catch(error=>this.setData({message:error.message,disabled:true}));
    this.pollTimer = setInterval(() => this.sync(), 500);
    this.clockTimer = setInterval(() => this.render(), 100);

  },
  onHide() {
    clearInterval(this.pollTimer);
    clearInterval(this.clockTimer);

  },
  onUnload() {this.onHide();},
  session() {return this.data.sessions[this.data.selected];},
  loadSessions() {
    wx.request({url: getApp().globalData.baseUrl + '/api/sessions', timeout: 5000,
      success: ({data, statusCode}) => {
        if (statusCode !== 200 || !Array.isArray(data)) return;
        const saved = wx.getStorageSync('selectedSession');
        const index = data.findIndex(item => item.id === saved);
        this.setData({sessions: data, selected: index < 0 ? 0 : index});
        this.sync();
        this.recover();
      },
      fail: () => this.setData({message: '场次加载失败，请稍后重试'})
    });
  },
  change(event) {
    if (this.data.booking) return;
    this.state = null;
    this.setData({selected: Number(event.detail.value), code: '', qr: '', disabled: true});
    wx.setStorageSync('selectedSession', this.session().id);
    this.sync();
    this.recover();
  },
  sync() {
    const session = this.session();
    if (!session || this.pending) return;
    this.pending = true;
    const started = Date.now();
    wx.request({url: getApp().globalData.baseUrl + '/api/status?session=' + session.id, timeout: 5000,
      success: ({data, statusCode}) => {
        if (this.session()?.id !== session.id) return;
        if(statusCode !== 200){this.state=null;this.setData({disabled:true,message:data.error||'状态同步失败'});return;}
        this.state = data;
        this.offset = data.serverTime - (started + Date.now()) / 2;
        this.setData({title: data.title, location: data.location, notes: data.notes, remaining: data.remaining, visit: data.visit_start ? new Date(data.visit_start).toLocaleString() : '', banner: data.banner ? getApp().globalData.baseUrl + data.banner : ''});
        this.render();
      },
      fail: () => {if(this.session()?.id!==session.id)return;this.state = null; this.setData({disabled: true, message: '网络异常，正在重试'});},
      complete: () => {this.pending = false;}
    });
  },
  render() {
    if (!this.state) return;
    const current = Date.now() + this.offset;
    const seconds = Math.max(0, Math.ceil((this.state.starts - current) / 1000));
    const ended = this.state.ends && current >= this.state.ends;
    const needsLogin=this.data.authMode==='wechat'&&!getApp().authHeader().Authorization;
    const disabled = needsLogin || this.data.booking || ended || this.state.paused || seconds > 0 || this.state.remaining <= 0;
    const button = needsLogin?'请先到会员中心微信登录':this.data.booking ? '正在预约…' : ended ? '本场已结束' : this.state.paused ? '放号暂停' : seconds ? '距离开放 ' + seconds + ' 秒' : this.state.remaining <= 0 ? '已约满' : '立即预约';
    if (button !== this.data.button || !!disabled !== this.data.disabled) this.setData({button, disabled: !!disabled});
  },
  input(event) {if(this.data.booking)return;this.setData({user: event.detail.value}); this.recover();},
  recover() {
    const session = this.session();
    if (!session) return;
    const code = wx.getStorageSync('ticket:' + session.id + ':' + this.data.user.trim()) || '';
    this.setData({code, qr: ''});

  },
  openAccount(){wx.navigateTo({url:'/pages/account/index'});},
  openMember() {
    if(this.data.authMode==='wechat'&&!this.data.code)return this.openAccount();
    wx.navigateTo({url: '/pages/member/index' + (this.data.code ? '?code=' + encodeURIComponent(this.data.code) : '')});
  },
  openMall() {wx.navigateTo({url:'/pages/mall/index?code='+encodeURIComponent(this.data.code||'')});},
  reserve() {
    const session = this.session();
    if (!session || this.data.booking) return;
    if(this.data.authMode==='wechat'&&!getApp().authHeader().Authorization)return this.openAccount();
    this.setData({booking: true}); this.render();
    const user = this.data.user.trim();
    wx.request({url: getApp().globalData.baseUrl + '/api/reserve', method: 'POST', timeout: 5000, header:getApp().authHeader(),data: {user, session: session.id},
      success: ({data, statusCode}) => {
        if (statusCode === 200) {
          if(this.data.authMode==='demo')wx.setStorageSync('demoUser', user);
          wx.setStorageSync('ticket:' + session.id + ':' + user, data.code);
          this.setData({code: data.code, message: '预约成功，点击会员码查看凭证'});
        } else wx.showToast({title: data.error || '预约失败', icon: 'none'});
        this.sync();
      },
      fail: () => wx.showToast({title: '网络异常，可重试找回预约', icon: 'none'}),
      complete: () => {this.setData({booking: false}); this.render();}
    });
  }
});
