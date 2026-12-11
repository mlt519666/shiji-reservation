Page({
  data: {token: '', sessions: [], selected: 0, result: '', code: '', staff: '', pending: [], busy: false},
  onLoad() {
    this.request('sessions').then(sessions => this.setData({sessions})).catch(error => this.setData({result: error.message}));
    this.networkListener = state => {if (state.isConnected && this.actor) this.sync();};
    wx.onNetworkStatusChange(this.networkListener);
  },
  onUnload() {wx.offNetworkStatusChange(this.networkListener);},
  request(path, data) {
    return new Promise((resolve, reject) => wx.request({
      url: getApp().globalData.baseUrl + '/api/' + path,
      method: data ? 'POST' : 'GET', timeout: 8000,
      header: this.data.token ? {Authorization: 'Bearer ' + this.data.token} : {}, data,
      success: response => {
        if (response.statusCode >= 200 && response.statusCode < 300) return resolve(response.data);
        const error = Error(response.data.error || '操作失败');
        error.status = response.statusCode;
        reject(error);
      },
      fail: () => reject(Error('网络异常，请连接网络后重试'))
    }));
  },
  token(event) {this.actor = null; this.setData({token: event.detail.value, staff: '', pending: []});},
  store(event) {this.setData({store:event.detail.value});},
  async fulfill() {
    if(!this.actor||this.data.busy)return;this.setData({busy:true});
    try{const value=this.data.code.trim();const result=await this.request('mall/fulfill',{store:this.data.store||'',...(value.includes('.')?{token:value}:{order:value})});this.setData({result:result.message+' / '+result.order.title});}catch(error){this.setData({result:error.message});}finally{this.setData({busy:false});}
  },
  code(event) {this.setData({code: event.detail.value});},
  change(event) {if (!this.data.busy) this.setData({selected: Number(event.detail.value)});},
  async login() {
    if(this.data.busy)return;this.actor=null;this.setData({staff:'',pending:[],busy:true});
    try {
      const data = await this.request('admin');
      if (!['super', 'operator', 'verifier'].includes(data.actor.role)) throw Error('该角色没有核销权限');
      this.actor = data.actor;
      this.setData({staff: data.actor.name, result: '工作人员身份已确认'});
      this.showPending();
    } catch (error) {this.setData({result: error.message});}
    finally{this.setData({busy:false});}
  },
  showPending() {
    const all = wx.getStorageSync('pendingVerification') || [];
    this.setData({pending: this.actor ? all.filter(item => item.owner === this.actor.name) : []});
  },
  removePending(event) {
    if(!this.actor||this.data.busy)return;
    const id=event.currentTarget.dataset.id;const all=wx.getStorageSync('pendingVerification')||[];
    wx.setStorageSync('pendingVerification',all.filter(item=>!(item.owner===this.actor.name&&item.id===id)));
    this.showPending();this.setData({result:'已移除本机暂存，未改变服务端核销状态'});
  },
  savePending() {
    if(this.data.busy)return;
    if (!this.actor) return this.setData({result: '请先联网确认工作人员身份'});
    const session = this.data.sessions[this.data.selected];
    const code = this.data.code.trim().split('.')[0].toUpperCase();
    if (!session || !code) return this.setData({result: '请选择场次并扫码或输入凭证'});
    if(code.startsWith('R'))return this.setData({result:'积分兑换必须联网确认，不支持离线领取'});
    const items = wx.getStorageSync('pendingVerification') || [];
    if (items.length >= 200) return this.setData({result: '待核验记录已满，请先同步'});
    if (!items.some(item => item.owner === this.actor.name && item.session === session.id && item.code === code)) {
      items.push({id: Date.now() + '-' + Math.random().toString(36).slice(2), owner: this.actor.name, session: session.id, code, created: Date.now()});
      wx.setStorageSync('pendingVerification', items);
    }
    this.setData({result: '已暂存待核验，请联网确认后入场'});
    this.showPending();
  },
  async sync() {
    if (!this.actor || this.data.busy) return;
    this.setData({busy: true});
    try {
      this.showPending();
      for (const item of this.data.pending) {
        try {
          const result = await this.request('verify', {session: item.session, code: item.code, operationId: item.id, device: '微信离线待同步记录'});
          const all = wx.getStorageSync('pendingVerification') || [];
          wx.setStorageSync('pendingVerification', all.filter(row => row.id !== item.id));
          this.setData({result: result.message});
        } catch (error) {
          const all = wx.getStorageSync('pendingVerification') || [];
          wx.setStorageSync('pendingVerification', all.map(row => row.id === item.id ? {...row, error: error.message} : row));
          if (!error.status || error.status === 403 || error.status === 429 || error.status >= 500) throw error;
        }
        await new Promise(resolve => setTimeout(resolve,150));
      }
      this.showPending();
    } catch (error) {this.setData({result: error.message});}
    finally {this.showPending(); this.setData({busy: false});}
  },
  scan() {
    if (this.data.busy) return;
    wx.scanCode({onlyFromCamera: true, scanType: ['qrCode'], success: scan => this.setData({code: scan.result, result: '已识别，请核对场次后确认核销'})});
  },
  async verify() {
    if (!this.actor || this.data.busy) return;
    const session = this.data.sessions[this.data.selected];
    if (!session || !this.data.code.trim()) return;
    this.setData({busy: true});
    try {
      const value = this.data.code.trim();
      const payload = value.includes('.') ? {token: value} : {code: value};
      const result = await this.request('verify', {session: session.id, ...payload, device: '微信在线扫码'});
      this.setData({result: result.message});
    } catch (error) {this.setData({result: error.message});}
    finally {this.setData({busy: false});}
  }
});
