Page({
  data: {ticketStatus:'正在更新入场凭证',balance: '—', records: [], page: 1, pages: 1, qr: '', message: '', code: '', user: ''},
  onLoad(query) {
    this.setData({code: query.code || '', user: wx.getStorageSync('demoUser') || ''});
    wx.loadFontFace({family: 'Pixel', global: true, source: 'url("' + getApp().globalData.baseUrl + '/fonts/fusion-pixel.woff2")'});
  },
  onShow() {this.hidden=false;if(this.data.qr){wx.getFileSystemManager().unlink({filePath:this.data.qr});this.setData({qr:''});}this.load(); this.ticket(); this.timer = setInterval(() => this.ticket(),15000);},
  onHide() {this.hidden=true;clearInterval(this.timer);this.clearQr();},
  onUnload() {this.closed=true;clearInterval(this.timer);if(this.data.qr)wx.getFileSystemManager().unlink({filePath:this.data.qr});},
  load() {
    if (!this.data.code || this.loading) return;
    this.loading = true;
    wx.request({url: getApp().globalData.baseUrl + '/api/member?code=' + encodeURIComponent(this.data.code) + '&page=' + this.data.page, timeout: 5000,header:getApp().authHeader(),
      success: ({data,statusCode}) => {
        if (statusCode !== 200) return this.setData({message: data.error || '会员信息加载失败'});
        const records = data.records.map(row => {
          const date = new Date(row.created + 8*60*60*1000);
          const pad = value => String(value).padStart(2,'0');
          return {...row, amount: (row.amount_cents/100).toFixed(2), change: (row.delta>0?'+':'') + row.delta,
            time: date.getUTCFullYear()+'-'+pad(date.getUTCMonth()+1)+'-'+pad(date.getUTCDate())+' '+pad(date.getUTCHours())+':'+pad(date.getUTCMinutes())+':'+pad(date.getUTCSeconds())};
        });
        this.pointRules = data.rules;
        this.setData({balance: data.balance, user: data.nickname||data.user, records, page: data.page, pages: Math.max(1,Math.ceil(data.total/data.size)), message: ''});
      },
      fail: () => this.setData({message: '网络异常，请稍后重试'}), complete: () => {this.loading = false;}
    });
  },
  clearQr() {const filePath=this.data.qr;this.setData({qr:''});if(filePath)wx.getFileSystemManager().unlink({filePath});},
  ticket() {
    if (!this.data.code || this.pending) return;
    this.pending = true;
    wx.request({url: getApp().globalData.baseUrl + '/api/ticket?code=' + encodeURIComponent(this.data.code), timeout: 5000,header:getApp().authHeader(),
      success: ({data,statusCode}) => {
        if(this.closed||this.hidden)return;
        if(statusCode!==200){this.clearQr();this.setData({ticketStatus:'凭证暂不可用，请重试',message:data.error||'二维码更新失败，请稍后重试'});return;}
        const filePath = wx.env.USER_DATA_PATH + '/member-ticket-' + Date.now() + '.png';
        wx.getFileSystemManager().writeFile({filePath, data: data.image.split(',')[1], encoding: 'base64', success: () => {if(this.closed||this.hidden){wx.getFileSystemManager().unlink({filePath});return;}const previous=this.data.qr;this.setData({qr:filePath,ticketStatus:data.status==='verified'?'已核销':'二维码每15秒刷新，到店扫码'});if(previous)wx.getFileSystemManager().unlink({filePath:previous});},fail:()=>{this.clearQr();this.setData({ticketStatus:'凭证暂不可用，请重试',message:'二维码保存失败，请检查设备存储'});}});
      },
      fail: () => {this.clearQr();this.setData({ticketStatus:'凭证暂不可用，请重试',message:'二维码更新失败，请检查网络'});}, complete: () => {this.pending = false;}
    });
  },
  previous() {if(this.data.page>1){this.setData({page:this.data.page-1});this.load();}},
  next() {if(this.data.page<this.data.pages){this.setData({page:this.data.page+1});this.load();}},
  openMall() {wx.navigateTo({url:'/pages/mall/index?code='+encodeURIComponent(this.data.code)});},
  rules() {
    wx.showModal({title:'积分使用说明',content:(this.pointRules || ['每满1元实际消费累计1积分，单笔向下取整。','消费记录确认后实时到账。','可用于购买现金券、兑换礼品等，以积分商城公示为准。']).join('\n\n'),showCancel:false});
  }
});
