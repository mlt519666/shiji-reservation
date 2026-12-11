App({
 globalData:{baseUrl:'http://127.0.0.1:8000'},
 authHeader(){const saved=wx.getStorageSync('customerAuth');return saved&&saved.expires>Date.now()?{Authorization:'Bearer '+saved.token}:{};},
 request(path,data){return new Promise((resolve,reject)=>wx.request({url:this.globalData.baseUrl+'/api/'+path,method:data?'POST':'GET',data,header:this.authHeader(),timeout:8000,success:r=>{if(r.statusCode>=200&&r.statusCode<300)return resolve(r.data);const error=Error(r.data.error||'请求失败');error.status=r.statusCode;if(r.statusCode===401)wx.removeStorageSync('customerAuth');reject(error);},fail:()=>reject(Error('网络异常，请稍后重试'))}));}
})
