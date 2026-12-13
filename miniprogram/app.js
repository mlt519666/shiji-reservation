App({
 globalData:{baseUrl:'http://127.0.0.1:8000',adminWebUrl:'',staffSession:null},
 authHeader(){const saved=wx.getStorageSync('customerAuth');return saved&&saved.expires>Date.now()?{Authorization:'Bearer '+saved.token}:{};},
 async loginCustomer(privacyVersion,nickname=''){
  const login=await new Promise((resolve,reject)=>wx.login({success:resolve,fail:()=>reject(Error('微信登录失败，请重试'))}));
  const session=await this.request('auth/login',{code:login.code,privacyAccepted:true,privacyVersion,nickname});
  wx.setStorageSync('customerAuth',session);
  return session;
 },
 staffRequest(path,data,token=this.globalData.staffSession?.token){
  return new Promise((resolve,reject)=>wx.request({
   url:this.globalData.baseUrl+'/api/'+path, method:data?'POST':'GET', data,
   header:token?{Authorization:'Bearer '+token}:{}, timeout:8000,
   success:response=>{
    if(response.statusCode>=200&&response.statusCode<300)return resolve(response.data);
    const error=Error(response.data.error||'操作失败');error.status=response.statusCode;reject(error);
   },
   fail:()=>reject(Error('网络异常，请连接网络后重试')),
  }));
 },
 request(path,data){return new Promise((resolve,reject)=>wx.request({url:this.globalData.baseUrl+'/api/'+path,method:data?'POST':'GET',data,header:this.authHeader(),timeout:8000,success:r=>{if(r.statusCode>=200&&r.statusCode<300)return resolve(r.data);const error=Error(r.data.error||'请求失败');error.status=r.statusCode;if(r.statusCode===401)wx.removeStorageSync('customerAuth');reject(error);},fail:()=>reject(Error('网络异常，请稍后重试'))}));}
})
