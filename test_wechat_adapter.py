import json,unittest
from unittest.mock import patch
import wechat
import sms,alerts


class Response:
    def __init__(self,value):self.raw=json.dumps(value).encode()
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def read(self,size):return self.raw[:size]


class Adapter(unittest.TestCase):
    def test_missing_configuration_never_calls_network(self):
        with patch.dict('os.environ',{'WECHAT_APP_ID':'','WECHAT_APP_SECRET':''}),patch('wechat.urlopen') as call:
            with self.assertRaises(wechat.WeChatError):wechat.login('code')
            call.assert_not_called()

    def test_login_endpoint_and_error_sanitization(self):
        with patch.dict('os.environ',{'WECHAT_APP_ID':'app','WECHAT_APP_SECRET':'PRIVATE-SECRET'}):
            with patch('wechat.urlopen',return_value=Response({'openid':'verified'})) as call:
                self.assertEqual(wechat.login('one-time')['openid'],'verified')
                self.assertIn('/sns/jscode2session?',call.call_args[0][0].full_url)
                self.assertNotIn('PRIVATE-SECRET',str(wechat.WeChatError('不可用')))
            with patch('wechat.urlopen',side_effect=OSError('https://url/PRIVATE-SECRET')):
                with self.assertRaises(wechat.WeChatError) as error:wechat.login('code')
                self.assertNotIn('PRIVATE-SECRET',str(error.exception))

    def test_token_cache_phone_and_platform_rejection(self):
        wechat._cached=None
        with patch.dict('os.environ',{'WECHAT_APP_ID':'cache-app','WECHAT_APP_SECRET':'cache-secret'}),patch('wechat.urlopen',side_effect=[Response({'access_token':'TOKEN','expires_in':7200}),Response({'phone_info':{'phoneNumber':'13800138000'}}),Response({'errcode':43101,'errmsg':'user refused'})]) as call:
            self.assertEqual(wechat.access_token(),'TOKEN')
            self.assertEqual(wechat.access_token(),'TOKEN')
            self.assertEqual(wechat.phone('phone-code'),'13800138000')
            with self.assertRaises(wechat.WeChatError) as error:wechat.send_subscription('openid','template',{},'trial')
            self.assertEqual(error.exception.status,400)
            self.assertEqual(call.call_count,3)
        wechat._cached=None


    def test_missing_delivery_ack_is_not_success(self):
        with patch('wechat.access_token',return_value='token'),patch('wechat.call',return_value={}):
            with self.assertRaises(wechat.WeChatError):wechat.send_subscription('openid','tpl',{},'trial')
        with patch('wechat.access_token',return_value='token'),patch('wechat.call',return_value={'errcode':0}):
            self.assertEqual(wechat.send_subscription('openid','tpl',{},'trial')['errcode'],0)

    def test_risk_rank_zero_is_valid_missing_is_not(self):
        with patch('wechat.access_token',return_value='token'),patch('wechat.call',return_value={'risk_rank':0}):
            self.assertEqual(wechat.risk_rank('openid','127.0.0.1'),0)
        with patch('wechat.access_token',return_value='token'),patch('wechat.call',return_value={}):
            with self.assertRaises(wechat.WeChatError):wechat.risk_rank('openid','127.0.0.1')

    def test_sms_signing_and_disabled_send(self):
        with patch.dict('os.environ',{'SMS_SEND_ENABLED':'0'}),patch('sms.urlopen') as call:
            with self.assertRaises(wechat.WeChatError):sms.send('13800138000',[],1)
            call.assert_not_called()
        env={'SMS_SEND_ENABLED':'1','TENCENT_SECRET_ID':'id','TENCENT_SECRET_KEY':'PRIVATE-SMS','SMS_APP_ID':'app','SMS_TEMPLATE_ID':'tpl','SMS_SIGN_NAME':'门店'}
        with patch.dict('os.environ',env):
            first=sms.signed_request({'test':1},1700000000);second=sms.signed_request({'test':2},1700000000)
            self.assertNotEqual(first.get_header('Authorization'),second.get_header('Authorization'))
            self.assertNotIn('PRIVATE-SMS',first.get_header('Authorization'))
            with patch('sms.urlopen',return_value=Response({'Response':{'RequestId':'one','SendStatusSet':[{'Code':'Ok'}]}})) as call:
                self.assertEqual(sms.send('13800138000',['活动'],1),'one')
                self.assertEqual(json.loads(call.call_args[0][0].data)['PhoneNumberSet'],['+8613800138000'])
            with patch('sms.urlopen',return_value=Response({'Response':{'SendStatusSet':[{'Code':'Rejected'}]}})):
                with self.assertRaises(wechat.WeChatError) as error:sms.send('13800138000',[],1)
                self.assertEqual(error.exception.status,400)

    def test_alert_receiver_rejects_unsafe_urls(self):
        for url in ['http://example.com','https://user:pass@example.com/']:
            with patch.dict('os.environ',{'ALERT_WEBHOOK_URL':url}),patch('alerts.build_opener') as network:
                with self.assertRaises(ValueError):alerts.send('test')
                network.assert_not_called()


if __name__=='__main__':unittest.main()
