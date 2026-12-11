"""WeChat API adapter. Credentials remain in the server environment only."""
import json, os, threading, time
from urllib.parse import urlencode
from urllib.request import Request, urlopen


class WeChatError(ValueError):
    def __init__(self, message, status=503):
        super().__init__(message)
        self.status = status


_lock = threading.Lock()
_network_slots=threading.BoundedSemaphore(4)
_cached = None


def configured():
    return bool(os.environ.get('WECHAT_APP_ID') and os.environ.get('WECHAT_APP_SECRET'))


def call(path, query=None, body=None):
    if not configured():
        raise WeChatError('微信账号尚未配置，请先使用本地体验')
    url = 'https://api.weixin.qq.com' + path
    if query:
        url += '?' + urlencode(query)
    request = Request(url, data=json.dumps(body).encode() if body is not None else None,
                      headers={'Content-Type': 'application/json'})
    if not _network_slots.acquire(blocking=False):raise WeChatError('微信服务请求较多，请稍后重试')
    try:
        try:
            with urlopen(request, timeout=5) as response:
                raw = response.read(1024*1024+1)
            if len(raw) > 1024*1024:
                raise ValueError()
            result = json.loads(raw)
            if not isinstance(result, dict):
                raise ValueError()
        except Exception:
            # Never expose a request URL containing appsecret/access_token in errors.
            raise WeChatError('微信服务暂不可用，请稍后重试') from None
    finally:
        _network_slots.release()
    if result.get('errcode'):
        raise WeChatError('微信接口拒绝请求（代码 %s），请检查授权或平台配置' % result['errcode'], 400)
    return result


def login(code):
    if not isinstance(code, str) or not 1 <= len(code) <= 512:
        raise WeChatError('登录凭证无效', 400)
    return call('/sns/jscode2session', dict(appid=os.environ.get('WECHAT_APP_ID'),
        secret=os.environ.get('WECHAT_APP_SECRET'), js_code=code, grant_type='authorization_code'))


def access_token():
    global _cached
    identity = (os.environ.get('WECHAT_APP_ID'), os.environ.get('WECHAT_APP_SECRET'))
    if not _lock.acquire(timeout=.1):raise WeChatError('微信授权刷新中，请稍后重试')
    try:
        if _cached and _cached[0] == identity and time.monotonic() < _cached[2]:
            return _cached[1]
        result = call('/cgi-bin/stable_token', body=dict(grant_type='client_credential',
            appid=identity[0], secret=identity[1], force_refresh=False))
        if not result.get('access_token'):
            raise WeChatError('微信接口未返回有效授权')
        _cached = (identity, result['access_token'], time.monotonic()+max(1,int(result.get('expires_in',7200))-120))
        return _cached[1]

    finally:
        _lock.release()


def phone(code):
    if not isinstance(code,str) or not 1 <= len(code) <= 512:
        raise WeChatError('手机号授权凭证无效',400)
    result = call('/wxa/business/getuserphonenumber', {'access_token':access_token()}, {'code':code})
    number = result.get('phone_info',{}).get('phoneNumber','')
    if not number or len(number)>24 or not number.lstrip('+').isdigit():
        raise WeChatError('微信接口未返回有效手机号')
    return number


def send_subscription(openid, template, data, scene):
    result=call('/cgi-bin/message/subscribe/send', {'access_token':access_token()},
        dict(touser=openid,template_id=template,data=data,page='pages/index/index',
             miniprogram_state=scene,lang='zh_CN'))
    if type(result.get('errcode')) is not int or result['errcode']!=0:raise WeChatError('微信未返回明确的发送确认，请核对平台记录')
    return result


def risk_rank(openid,ip):
    result=call('/wxa/getuserriskrank',{'access_token':access_token()},
        dict(appid=os.environ.get('WECHAT_APP_ID'),openid=openid,scene=1,client_ip=ip))
    rank=result.get('risk_rank')
    if type(rank) is not int or not 0<=rank<=4:raise WeChatError('平台未返回有效风险等级')
    return rank
