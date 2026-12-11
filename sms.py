"""Optional Tencent Cloud SendSms adapter; no network call unless explicitly enabled."""
import hashlib,hmac,json,os,re,time
from datetime import datetime,timezone
from urllib.request import Request,urlopen
from wechat import WeChatError


def configured():
    return all(os.environ.get(key) for key in ('TENCENT_SECRET_ID','TENCENT_SECRET_KEY','SMS_APP_ID','SMS_TEMPLATE_ID','SMS_SIGN_NAME'))


def signed_request(body,timestamp):
    host='sms.tencentcloudapi.com';date=datetime.fromtimestamp(timestamp,timezone.utc).strftime('%Y-%m-%d')
    raw=json.dumps(body,ensure_ascii=False,separators=(',',':')).encode()
    signed='content-type;host;x-tc-action'
    canonical='POST\n/\n\ncontent-type:application/json; charset=utf-8\nhost:'+host+'\nx-tc-action:sendsms\n\n'+signed+'\n'+hashlib.sha256(raw).hexdigest()
    scope=date+'/sms/tc3_request'
    message='TC3-HMAC-SHA256\n'+str(timestamp)+'\n'+scope+'\n'+hashlib.sha256(canonical.encode()).hexdigest()
    key=('TC3'+os.environ['TENCENT_SECRET_KEY']).encode()
    for value in (date,'sms','tc3_request'):key=hmac.new(key,value.encode(),hashlib.sha256).digest()
    signature=hmac.new(key,message.encode(),hashlib.sha256).hexdigest()
    headers={'Content-Type':'application/json; charset=utf-8','Host':host,'X-TC-Action':'SendSms','X-TC-Version':'2021-01-11',
      'X-TC-Timestamp':str(timestamp),'X-TC-Region':os.environ.get('SMS_REGION','ap-guangzhou'),
      'Authorization':'TC3-HMAC-SHA256 Credential='+os.environ['TENCENT_SECRET_ID']+'/'+scope+', SignedHeaders='+signed+', Signature='+signature}
    if os.environ.get('TENCENT_SESSION_TOKEN'):headers['X-TC-Token']=os.environ['TENCENT_SESSION_TOKEN']
    return Request('https://'+host+'/',data=raw,headers=headers)


def send(phone,parameters,job):
    if os.environ.get('SMS_SEND_ENABLED')!='1' or not configured():raise WeChatError('短信发送未启用或账号未配置')
    if re.fullmatch(r'1\d{10}',phone):phone='+86'+phone
    if not re.fullmatch(r'\+[1-9]\d{6,14}',phone):raise WeChatError('绑定手机号格式无效',400)
    request=signed_request({'PhoneNumberSet':[phone],'SmsSdkAppId':os.environ['SMS_APP_ID'],'TemplateId':os.environ['SMS_TEMPLATE_ID'],
      'SignName':os.environ['SMS_SIGN_NAME'],'TemplateParamSet':parameters,'SessionContext':'shiji-reminder-'+str(job)},int(time.time()))
    try:
        with urlopen(request,timeout=5) as response:result=json.loads(response.read(1024*1024))['Response']
    except Exception:raise WeChatError('短信提交结果不确定，请核对平台记录') from None
    if not isinstance(result,dict):raise WeChatError('短信提交结果不确定，请核对平台记录')
    if result.get('Error'):raise WeChatError('短信平台拒绝请求：'+str(result['Error'].get('Code','未知错误')),400)
    rows=result.get('SendStatusSet',[])
    if len(rows)!=1:raise WeChatError('短信提交结果不确定，请核对平台记录')
    if not isinstance(rows[0],dict) or not rows[0].get('Code'):raise WeChatError('短信提交结果不确定，请核对平台记录')
    if rows[0].get('Code')!='Ok':raise WeChatError('短信平台拒绝请求：'+str(rows[0].get('Code','未知错误')),400)
    return result.get('RequestId')
