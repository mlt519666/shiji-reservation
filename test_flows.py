import unittest, tempfile, time, os, threading, urllib.request, urllib.error, json, concurrent.futures, base64
from pathlib import Path

import server

class Flows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory()
        server.DB=cls.temp.name+'/test.db'
        server.BACKUP_DIR=__import__('pathlib').Path(cls.temp.name)/'backups'
        server.EXPORT_DIR=__import__('pathlib').Path(cls.temp.name)/'exports'
        server.UPLOAD_DIR=__import__('pathlib').Path(cls.temp.name)/'uploads'
        server.ADMIN='test-super'
        server.initialize()
        cls.http=server.AppServer(('127.0.0.1',0),server.Handler)
        cls.thread=threading.Thread(target=cls.http.serve_forever,daemon=True)
        cls.thread.start()
        cls.base='http://127.0.0.1:'+str(cls.http.server_port)
    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown(); cls.http.server_close(); cls.thread.join(); cls.temp.cleanup()
    def setUp(self):
        # Each test gets a fresh rate window; explicit limiter tests still exercise 429.
        with server.RATE_LOCK:server.RATE_BUCKETS.clear()

    def test_http_keepalive_and_rejected_body(self):
        import http.client
        connection=http.client.HTTPConnection('127.0.0.1',self.http.backend.server_port,timeout=5)
        try:
            for _ in range(2):
                connection.request('GET','/api/status?session=1')
                response=connection.getresponse()
                self.assertEqual(response.status,200);response.read()
                self.assertFalse(response.will_close)
            connection.putrequest('POST','/api/reserve')
            connection.putheader('Content-Length','10001')
            connection.endheaders()
            response=connection.getresponse()
            self.assertEqual(response.status,413)
            self.assertEqual(response.getheader('Connection'),'close')
            response.read()
            connection.request('GET','/api/status?session=1')
            response=connection.getresponse();self.assertEqual(response.status,200);response.read()
        finally:connection.close()

    def request(self,path,data=None,token='test-super'):
        if path=='undo' and data is not None:data={'reason':'测试误核销',**data}
        req=urllib.request.Request(self.base+'/api/'+path,data=json.dumps(data).encode() if data is not None else None,headers={'Content-Type':'application/json',**({'Authorization':'Bearer '+token} if token else {})})
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req,timeout=30) as r:return r.status,json.load(r)
        except urllib.error.HTTPError as e:return e.code,json.load(e)

    def test_password_accounts_and_role_isolation(self):
        data={'username':'账户甲','password':'123456','privacyAccepted':True,'privacyVersion':server.customer_auth.PRIVACY_VERSION}
        self.assertEqual(self.request('account/register',{**data,'password':'12345'},'')[0],400)
        self.assertEqual(self.request('account/register',{**data,'privacyAccepted':False},'')[0],400)
        status,account=self.request('account/register',data,'')
        self.assertEqual(status,200)
        self.assertEqual(self.request('account/register',data,'')[0],409)
        self.assertEqual(self.request('account/login',{**data,'password':'wrong-pass'},'')[0],401)
        self.assertEqual(self.request('account/login',data,'')[1]['user'],account['user'])
        customer=account['token']
        sid=self.request('session/create',{'title':'账户预约','location':'一号店','starts':0,'capacity':4})[1]['session']
        ticket=self.request('reserve',{'session':sid,'user':'ignored-name'},customer)[1]['code']
        self.assertEqual(self.request('ticket?code='+ticket,token='')[0],401)
        other=self.request('account/register',{**data,'username':'账户乙'},'')[1]['token']
        self.assertEqual(self.request('ticket?code='+ticket,token=other)[0],403)
        self.assertEqual(self.request('my-bookings',token=customer)[1]['items'][0]['code'],ticket)
        self.assertEqual(self.request('staff/me',token=customer)[0],403)
        staff={'username':'clerk-account','password':'abc123','role':'super'}
        self.assertEqual(self.request('staff/register',staff,'')[0],403)
        invitation=self.request('staff',{'name':'密码值班员','role':'verifier'})[1]['token']
        status,session=self.request('staff/register',{**staff,'invite':invitation},'')
        self.assertEqual((status,session['actor']['role']),(200,'verifier'))
        self.assertEqual(self.request('staff/register',{**staff,'username':'another-clerk','invite':invitation},'')[0],409)
        self.assertEqual(self.request('staff/me',token=session['token'])[1]['actor']['role'],'verifier')
        self.assertEqual(self.request('mall-admin',token=session['token'])[0],403)
        self.assertEqual(self.request('staff/logout',{},session['token'])[0],200)
        self.assertEqual(self.request('staff/me',token=session['token'])[0],403)
        reentry=self.request('staff/login',staff,'')[1]['token']
        self.request('staff/disable',{'name':'密码值班员'})
        self.assertEqual(self.request('staff/me',token=reentry)[0],403)
        self.assertEqual(self.request('demo-shop/orders',token=customer)[1],[])
        self.assertEqual(self.request('auth/logout',{},customer)[0],200)
        self.assertEqual(self.request('demo-shop/orders',token=customer)[0],401)

    def test_demo_shop_payment_and_single_draw(self):
        from unittest.mock import patch

        def shop(path, data=None, key='a'*64):
            request=urllib.request.Request(
                self.base+'/api/demo-shop/'+path,
                data=json.dumps(data).encode() if data is not None else None,
                headers={'Content-Type':'application/json','X-Demo-Shop-Key':key})
            opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
            try:
                with opener.open(request, timeout=5) as response:
                    return response.status,json.load(response)
            except urllib.error.HTTPError as error:
                return error.code,json.load(error)

        catalog=shop('catalog')[1]
        self.assertEqual(len({item['id'] for item in catalog}),50)
        self.assertEqual(len({item['image'] for item in catalog}),50)
        self.assertEqual(len({item['description'] for item in catalog}),50)
        self.assertEqual(sum(item['featured'] for item in catalog[:8]),4)
        artwork = set()
        for item in catalog:
            regular, alternate, hidden = item['variants']
            self.assertEqual(item['image'], regular['image'])
            self.assertEqual(set(hidden), {'name', 'silhouette'})
            self.assertEqual(hidden['name'], '隐藏款')
            artwork.update((regular['image'], alternate['image'], hidden['silhouette']))
        self.assertEqual(len(artwork), 150)
        for asset in artwork:
            self.assertTrue(Path('public' + asset).is_file(), asset)
        pages=[shop(f'catalog?page={i}')[1] for i in range(1,9)]
        self.assertEqual([len(page['items']) for page in pages],[8,8,8,8,8,8,2,0])
        self.assertEqual([item for page in pages for item in page['items']],catalog)
        self.assertEqual(shop('catalog?product='+catalog[-1]['id'])[1],catalog[-1])
        self.assertEqual(shop('catalog?product=bunny-01')[1]['image'],'/shop-art/bunny.webp')
        args={'product':'bunny','requestId':'2b8c4804-2cb9-4807-b48b-5f295aee58b6','cents':1,'paid':True}
        status,order=shop('create',args)
        self.assertEqual(status,200)
        self.assertEqual(order['cents'],3900)
        self.assertIsNone(order['paid_at'])
        self.assertEqual(shop('create',args)[1]['id'],order['id'])
        request={'order':order['id']}
        shipping={'name':'样例收件人','phone':'13800000000','region':'测试省 测试市 测试区','street':'演示路 1 号'}
        self.assertEqual(shop('draw',request)[0],409)
        self.assertEqual(shop('simulate-payment',request,key='b'*64)[0],404)
        self.assertEqual(shop('orders',key='b'*64)[1],[])
        self.assertEqual(shop('simulate-payment',request)[0],400)
        self.assertEqual(shop('simulate-payment',{**request,'shipping':{**shipping,'phone':'invalid'}})[0],400)
        paid_order=shop('simulate-payment',{**request,'shipping':shipping})[1]
        self.assertTrue(paid_order['paid_at'])
        self.assertEqual(paid_order['shipping'],shipping)
        self.assertEqual(shop('simulate-payment',{**request,'shipping':{**shipping,'street':'修改后的地址'}})[1],paid_order)
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda _:shop('draw',request),range(2)))
        self.assertEqual([r[0] for r in results],[200,200])
        self.assertTrue(results[0][1]['variant'])
        self.assertIn(results[0][1]['variant_index'], (0, 1, 2))
        self.assertEqual(results[0][1],results[1][1])
        self.assertEqual(shop('orders')[1], [results[0][1]])
        batch = [
            {'product':'star','requestId':'5f2a97c1-a62d-43b8-ad5d-acb6c2331d16','cents':1900},
            {'product':'figure','requestId':'2e9d81e7-83ca-4589-91ff-e8e9ae045dfb','cents':5900},
        ]
        self.assertEqual(shop('checkout',{'items':[batch[0],{**batch[1],'cents':1}],'shipping':shipping})[0],409)
        self.assertEqual(shop('checkout',{'items':batch})[0],400)
        self.assertEqual(len(shop('orders')[1]),1)
        status, paid = shop('checkout',{'items':batch,'shipping':shipping})
        self.assertEqual(status,200)
        self.assertTrue(all(order['paid_at'] for order in paid))
        self.assertTrue(all(order['shipping']==shipping for order in paid))
        batch_id=paid[0]['batch_id']
        self.assertEqual({order['batch_id'] for order in paid},{batch_id})
        self.assertEqual(shop('batch?id='+batch_id)[1],paid)
        self.assertEqual(shop('batch?id='+batch_id,key='b'*64)[0],404)
        self.assertEqual(shop('draw-batch',{'batch':batch_id},key='b'*64)[0],404)
        self.assertEqual(shop('checkout',{'items':batch})[1],paid)
        order_id=paid[0]['id']
        self.assertEqual(shop('reveal?order='+order_id)[0],404)
        with patch('shop_demo.secrets.choice',side_effect=lambda variants:variants[2]):
            status, one=shop('draw-batch',{'batch':batch_id,'order':order_id,'share':True})
            self.assertEqual((status,one[0]['variant_index'],one[1]['variant']),(200,2,None))
            status, all_drawn=shop('draw-batch',{'batch':batch_id})
        self.assertEqual(status,200)
        self.assertEqual(all_drawn[0],one[0])
        self.assertTrue(all(order['variant_index']==2 for order in all_drawn))
        self.assertEqual(shop('draw-batch',{'batch':batch_id})[1],all_drawn)
        self.assertEqual(shop('batch?id='+batch_id)[1],all_drawn)
        self.assertTrue(shop('reveal?order='+order_id)[1]['image'].startswith('data:image/webp;base64,'))
        self.assertEqual(shop('reveal?order='+order_id,key='b'*64)[0],404)
        self.assertEqual(shop('draw',{'order':order_id,'share':True})[1]['variant_index'],2)
        feed=shop('feed?product=star')[1]
        self.assertEqual(len(feed),1)
        self.assertEqual(set(feed[0]),{'alias','time','name','hidden'})
        self.assertEqual(feed[0]['name'],'隐藏款')
        self.assertEqual(shop('feed?product=bunny')[1],[])
        with patch.dict(os.environ,{'APP_ENV':'production'}):
            self.assertEqual(shop('catalog')[0],404)
            self.assertEqual(shop('simulate-payment',request)[0],404)

    def test_rewards_atomic_flow(self):
        tokens={role:self.request('staff',{'name':'mall-'+role,'role':role})[1]['token'] for role in ['operator','verifier','readonly']}
        sid=self.request('session/create',{'title':'兑换流程','location':'蓝莓店','starts':0,'capacity':5})[1]['session']
        a=self.request('reserve',{'session':sid,'user':'reward-a'},'')[1]['code']
        b=self.request('reserve',{'session':sid,'user':'reward-b'},'')[1]['code']
        for user in ['reward-a','reward-b']:
            self.assertEqual(self.request('points',{'user':user,'store':'蓝莓店','reference':'earn-'+user,'kind':'earn','amount':'20.99'})[0],200)
        config={'title':'蓝莓小礼物','store':'蓝莓店','kind':'gift','description':'仅本店领取，不涉及现金支付','cost':7,'stock':1,'active':True}
        self.assertEqual(self.request('mall/reward',config,tokens['verifier'])[0],403)
        self.assertEqual(self.request('mall/reward',{**config,'id':[]})[0],400)
        self.assertEqual(self.request('status?session=999999999999999999999',token='')[0],400)
        rid=self.request('mall/reward',config,tokens['operator'])[1]['id']
        self.assertEqual(self.request('mall-admin',token=tokens['verifier'])[0],403)
        self.assertEqual(self.request('mall/redeem',{'code':a,'reward':rid,'requestId':'same-request-123','expectedCost':5},'')[0],409)
        self.assertEqual(self.request('member?code='+a,token='')[1]['balance'],20)
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            attempts=list(pool.map(lambda code:self.request('mall/redeem',{'code':code,'reward':rid,'requestId':'same-request-123','expectedCost':7},''),[a,b]))
        self.assertEqual(sorted(s for s,d in attempts),[200,409])
        index=next(i for i,(s,d) in enumerate(attempts) if s==200)
        winner=[a,b][index];loser=[a,b][1-index];order=attempts[index][1]['order']
        replay=self.request('mall/redeem',{'code':winner,'reward':rid,'requestId':'same-request-123'},'')[1]
        self.assertTrue(replay['replayed'])
        self.assertEqual(self.request('mall?code='+winner,token='')[1]['balance'],13)
        self.assertEqual(self.request('member?code='+winner,token='')[1]['balance'],13)
        self.assertEqual(self.request('member?code='+loser,token='')[1]['balance'],20)
        self.assertEqual(self.request('mall/cancel',{'code':loser,'order':order['code']},'')[0],404)
        self.assertEqual(self.request('mall-ticket?code='+loser+'&order='+order['code'],token='')[0],404)
        self.assertEqual(self.request('mall/cancel',{'code':winner,'order':order['code']},'')[0],200)
        self.assertTrue(self.request('mall/cancel',{'code':winner,'order':order['code']},'')[1]['replayed'])
        self.assertEqual(self.request('member?code='+winner,token='')[1]['balance'],20)
        second=self.request('mall/redeem',{'code':winner,'reward':rid,'requestId':'next-request-456'},'')[1]['order']
        ticket=self.request('mall-ticket?code='+winner+'&order='+second['code'],token='')[1]
        payload={'store':'其他门店','token':ticket['token']}
        self.assertEqual(self.request('mall/fulfill',payload,tokens['verifier'])[0],409)
        payload['store']='蓝莓店'
        self.assertEqual(self.request('mall/fulfill',payload,tokens['readonly'])[0],403)
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda _:self.request('mall/fulfill',payload,tokens['verifier']),range(2)))
        self.assertTrue(all(status==200 for status,data in results))
        self.assertEqual(sum(data['changed'] for status,data in results),1)
        self.assertEqual(self.request('mall/cancel',{'code':winner,'order':second['code']},'')[0],409)
        with server.connect() as db:
            server.points.validate_backup(db);server.mall.validate_backup(db)
        backup=self.request('backup',{})
        self.assertEqual(backup[0],200)
        self.request('points',{'user':['reward-a','reward-b'][index],'store':'蓝莓店','reference':'after-reward-backup','kind':'earn','amount':'1'})
        self.assertEqual(self.request('restore',{'name':backup[1]['name'],'confirm':'确认恢复'})[0],200)
        self.assertEqual(self.request('mall?code='+winner,token='')[1]['orders'][0]['status'],'fulfilled')
        self.assertEqual(self.request('mall?code='+winner,token='')[1]['balance'],13)
        self.assertEqual(self.request('member?code='+winner,token='')[1]['balance'],13)
        self.assertEqual(self.request('mall/redeem',{'code':winner,'reward':rid,'requestId':'invalid'},'')[0],400)
        self.request('mall/reward',{**config,'id':rid,'active':False})
        self.assertNotIn(rid,[r['id'] for r in self.request('mall?code='+winner,token='')[1]['rewards']])

    def test_audit_export_jobs(self):
        server.RATE_BUCKETS.clear()
        sid=self.request('session/create',{'title':'审计导出场','location':'审计门店','starts':0,'capacity':3})[1]['session']
        booking=self.request('reserve',{'session':sid,'user':'=AUDIT-FORMULA'},'')[1]
        self.request('verify',{'session':sid,'code':booking['code'],'device':'审计摄像头-01'})
        self.request('undo',{'session':sid,'code':booking['code'],'device':'审计摄像头-01'})
        with server.connect() as db:
            db.execute("UPDATE logs SET archived=1 WHERE action='/api/verify' AND instr(detail,'审计摄像头-01')>0")
        self.request('points',{'user':booking['user'],'store':'审计门店','reference':'AUDIT-SALE','kind':'earn','amount':'29.99'})
        rid=self.request('mall/reward',{'title':'审计礼物','kind':'gift','cost':2,'stock':1,'store':'审计门店','description':'测试项目','active':True})[1]['id']
        self.request('mall/redeem',{'code':booking['code'],'reward':rid,'requestId':'AUDIT-REQUEST-001'},'')
        verifier=self.request('staff',{'name':'audit-verifier','role':'verifier'})[1]['token']
        readonly=self.request('staff',{'name':'audit-readonly','role':'readonly'})[1]['token']
        self.assertEqual(self.request('export-jobs',{'kind':'verification','session':sid},verifier)[0],403)
        self.assertEqual(self.request('export-jobs',{'kind':'bad'})[0],400)
        self.assertEqual(self.request('export-jobs',{'kind':'points','since':2,'until':1})[0],400)
        for kind,expected in [('verification','审计摄像头-01'),('points','29.99'),('redemptions','审计礼物')]:
            created=self.request('export-jobs',{'kind':kind,'session':sid,'search':'AUDIT'},readonly)
            self.assertEqual(created[0],200)
            job=created[1]['id']
            for _ in range(100):
                item=next(j for j in self.request('export-jobs',token=readonly)[1] if j['id']==job)
                if item['state']!='pending':break
                time.sleep(.05)
            self.assertEqual(item['state'],'done',item.get('error'))
            self.assertEqual(item['kind'],kind)
            text=(server.EXPORT_DIR/(job+'.csv')).read_text(encoding='utf-8-sig')
            self.assertIn(expected,text)
            self.assertIn("'=AUDIT-FORMULA",text)
            self.assertEqual(self.request('export-download?id='+job)[0],404)
        self.assertEqual(self.request('member?code='+booking['code'],token='')[1]['balance'],27)

    def test_case_insensitive_booking_search_and_export(self):
        sid=self.request('session/create',{'title':'大小写搜索','location':'蓝莓店','starts':0,'capacity':3})[1]['session']
        booking=self.request('reserve',{'session':sid,'user':'MiXeD-Member'},'')[1]
        for search in ['mixed-member',booking['code'].lower(),booking['id']]:
            result=self.request('admin?'+__import__('urllib.parse',fromlist=['urlencode']).urlencode({'session':sid,'search':search}))[1]
            self.assertEqual(result['total'],1)
            self.assertEqual(result['bookings'][0]['code'],booking['code'])
            job=self.request('export-jobs',{'session':sid,'search':search})[1]['id']
            for _ in range(100):
                row=next(item for item in self.request('export-jobs')[1] if item['id']==job)
                if row['state']!='pending':break
                time.sleep(.05)
            self.assertEqual(row['state'],'done')
            text=(server.EXPORT_DIR/(job+'.csv')).read_text(encoding='utf-8-sig')
            self.assertIn('MiXeD-Member',text)
            self.assertIn('预约编号',text.splitlines()[0])
            self.assertIn(booking['id'],text.splitlines()[1])

    def test_customer_identity_ownership_and_recovery(self):
        from unittest.mock import patch
        import customer_auth, wechat
        consent={'privacyAccepted':True,'privacyVersion':customer_auth.PRIVACY_VERSION,'code':'one-use-code','nickname':'=会员昵称'}
        self.assertEqual(self.request('auth/login',{'code':'x'},'')[0],400)
        with patch('wechat.login',return_value={'openid':'verified_openid_01','session_key':'DO-NOT-STORE'}):
            first=self.request('auth/login',consent,'')[1]
        token=first['token']
        self.assertNotIn('session_key',first)
        with server.connect() as db:
            stored=db.execute('SELECT token_hash FROM customer_sessions WHERE user=?',(first['user'],)).fetchone()[0]
            self.assertNotEqual(stored,token)
        sid=self.request('session/create',{'title':'微信身份流程','starts':0,'capacity':2})[1]['session']
        with patch.dict(os.environ,{'APP_ENV':'production','WECHAT_APP_ID':'test-id','WECHAT_APP_SECRET':'not-a-real-secret'}):
            booking=self.request('reserve',{'session':sid,'user':'forged-name'},token)[1]
            self.assertEqual(booking['user'],first['user'])
            self.assertEqual(self.request('reserve',{'session':sid,'user':'another'},token)[1]['code'],booking['code'])
            self.assertEqual(self.request('ticket?code='+booking['code'],token='')[0],401)
            self.assertEqual(self.request('auth/me',token=token)[1]['nickname'],'=会员昵称')
            with patch('wechat.login',return_value={'openid':'verified_openid_02'}):
                other=self.request('auth/login',consent,'')[1]['token']
            for path in ['ticket','member','mall','mall-ticket']:
                self.assertEqual(self.request(path+'?code='+booking['code'],token=other)[0],403)
            self.assertEqual(self.request('my-bookings',token=token)[1]['items'][0]['code'],booking['code'])
            self.assertEqual(self.request('my-bookings',token=other)[1]['total'],0)
            with patch('wechat.phone',return_value='13800138000') as phone:
                self.assertEqual(self.request('auth/phone',{'code':'phone-code'},token)[0],200)
                self.assertEqual(self.request('auth/phone',{'code':'phone-code'},'')[0],401)
                self.assertEqual(phone.call_count,1)
            self.assertEqual(self.request('admin?session='+str(sid)+'&search=13800138000')[1]['total'],1)
            self.assertEqual(self.request('customer-admin?search=13800138000')[1]['items'][0]['user'],first['user'])
            job=self.request('export-jobs',{'session':sid,'search':'13800138000'})[1]['id']
            for _ in range(100):
                entry=next(r for r in self.request('export-jobs')[1] if r['id']==job)
                if entry['state']!='pending':break
                time.sleep(.05)
            self.assertEqual(entry['state'],'done')
            text=(server.EXPORT_DIR/(job+'.csv')).read_text(encoding='utf-8-sig')
            self.assertIn('13800138000',text);self.assertIn("'=会员昵称",text);self.assertIn('verified_openid_01',text)

            self.assertEqual(self.request('auth/profile',{'nickname':'新昵称'},token)[0],200)
            with server.connect() as db:
                db.execute('UPDATE customer_sessions SET expires=0 WHERE token_hash=?',(customer_auth.digest(other),))
            self.assertEqual(self.request('auth/me',token=other)[0],401)
            self.assertEqual(self.request('auth/logout',{},token)[0],200)
            self.assertEqual(self.request('auth/me',token=token)[0],401)
        self.assertEqual(self.request('reserve',{'session':sid,'user':first['user']},'')[0],401)

    def test_reminders_delivery_authorization_and_unknown(self):
        from unittest.mock import patch
        import customer_auth, reminders, wechat
        current=server.now();sid=self.request('session/create',{'title':'开抢提醒演练','location':'蓝色小店','starts':current+120000,'capacity':5})[1]['session']
        demo={'session':sid,'user':'reminder-demo','channel':'inbox','enabled':True}
        inbox=self.request('reminders',demo,'')[1]
        self.assertEqual(self.request('reminders',demo,'')[1]['id'],inbox['id'])
        self.assertEqual(self.request('reminders',{**demo,'channel':'wechat','accepted':True},'')[0],403)
        with server.connect() as db:
            auth=customer_auth.issue(db,{'openid':'reminder_openid'},'提醒会员',current)
            auth2=customer_auth.issue(db,{'openid':'reminder_other'},'另一个会员',current)
        token=auth['token']
        self.assertEqual(self.request('reminders',{'session':sid,'channel':'wechat'},token)[0],403)
        task=self.request('reminders',{'session':sid,'channel':'wechat','accepted':True},token)[1]
        with patch.dict(os.environ,{'WECHAT_SEND_ENABLED':'0'}),patch('wechat.send_subscription') as send:
            reminders.tick(server.connect,current+1);send.assert_not_called()
        items=self.request('reminders?user=reminder-demo',token='')[1]['items']
        self.assertEqual(items[0]['status'],'sent')
        self.assertEqual(self.request('reminders/read',{'user':'other','id':inbox['id']},'')[0],404)
        self.assertEqual(self.request('reminders/read',{'user':'reminder-demo','id':inbox['id']},'')[0],200)
        cfg={**reminders.DEFAULT,'templateId':'template-test'}
        self.assertEqual(self.request('reminder-config',cfg)[0],200)
        self.assertEqual(self.request('reminder-config',{**cfg,'leadMinutes':-1})[0],400)
        with patch.dict(os.environ,{'WECHAT_SEND_ENABLED':'1'}),patch('wechat.configured',return_value=True),patch('wechat.send_subscription',return_value={}) as send:
            reminders.tick(server.connect,current+2);reminders.tick(server.connect,current+3)
            self.assertEqual(send.call_count,1)
        self.assertEqual(self.request('reminders',{'session':sid,'channel':'wechat','accepted':True},token)[1]['status'],'sent')
        self.request('reminders',{'session':sid,'channel':'wechat','accepted':True},auth2['token'])
        with patch.dict(os.environ,{'WECHAT_SEND_ENABLED':'1'}),patch('wechat.configured',return_value=True),patch('wechat.send_subscription',side_effect=wechat.WeChatError('timeout')) as send:
            reminders.tick(server.connect,current+4);reminders.tick(server.connect,current+5)
            self.assertEqual(send.call_count,1)
        self.assertEqual(self.request('reminders',token=auth2['token'])[1]['items'][0]['status'],'unknown')
        self.assertEqual(self.request('reminders',{'session':sid,'channel':'wechat','accepted':True},auth2['token'])[0],409)
        self.assertEqual(self.request('reminders',token=token)[1]['total'],1)
        verifier=self.request('staff',{'name':'reminder-verifier','role':'verifier'})[1]['token']
        self.assertEqual(self.request('reminders-admin',token=verifier)[0],403)
        self.assertEqual(self.request('customer-admin',token=verifier)[0],403)
        with server.connect() as db:
            db.execute("UPDATE reminder_jobs SET status='sending' WHERE id=?",(task['id'],))
            reminders.initialize(db)
            self.assertEqual(db.execute('SELECT status FROM reminder_jobs WHERE id=?',(task['id'],)).fetchone()[0],'unknown')

    def test_customer_session_invalidated_by_restore(self):
        import customer_auth
        with server.connect() as db:auth=customer_auth.issue(db,{'openid':'restore_customer'},'恢复会员',server.now())
        sid=self.request('session/create',{'title':'恢复提醒安全','starts':server.now()+600000,'capacity':2})[1]['session']
        job=self.request('reminders',{'session':sid,'channel':'wechat','accepted':True},auth['token'])[1]['id']
        snapshot=self.request('backup',{})[1]['name']
        self.assertEqual(self.request('auth/me',token=auth['token'])[0],200)
        self.assertEqual(self.request('restore',{'name':snapshot,'confirm':'确认恢复'})[0],200)
        self.assertEqual(self.request('auth/me',token=auth['token'])[0],401)
        with server.connect() as db:self.assertEqual(db.execute('SELECT status FROM reminder_jobs WHERE id=?',(job,)).fetchone()[0],'unknown')

    def test_optional_sms_risk_and_operating_alerts(self):
        from unittest.mock import patch
        import customer_auth,reminders,wechat,alerts
        current=server.now()
        consent={'privacyAccepted':True,'privacyVersion':customer_auth.PRIVACY_VERSION,'code':'risk-code'}
        with patch.dict(os.environ,{'WECHAT_RISK_ENABLED':'1','WECHAT_MAX_RISK_RANK':'2'}),patch('wechat.login',return_value={'openid':'risk_checked_user'}),patch('wechat.risk_rank',return_value=4):
            self.assertEqual(self.request('auth/login',consent,'')[0],403)
        with patch.dict(os.environ,{'WECHAT_RISK_ENABLED':'1'}),patch('wechat.login',return_value={'openid':'risk_checked_user'}),patch('wechat.risk_rank',return_value=0):
            auth=self.request('auth/login',consent,'')[1]
            self.assertLessEqual(auth['expires']-current,24*60*60*1000+1000)
        sid=self.request('session/create',{'title':'短信提醒测试','starts':current+120000,'capacity':1})[1]['session']
        sms_data={'session':sid,'channel':'sms','accepted':True}
        self.assertEqual(self.request('reminders',sms_data,auth['token'])[0],400)
        with server.connect() as db:db.execute('UPDATE customer_profiles SET phone=? WHERE user=?',('13800138000',auth['user']))
        self.assertEqual(self.request('reminders',{**sms_data,'accepted':False},auth['token'])[0],403)
        self.assertEqual(self.request('reminders',sms_data,auth['token'])[0],200)
        with patch.dict(os.environ,{'SMS_SEND_ENABLED':'1'}),patch('sms.configured',return_value=True),patch('sms.send',return_value='request-id') as send:
            reminders.tick(server.connect,current+1);reminders.tick(server.connect,current+2)
            self.assertEqual(send.call_count,1);self.assertEqual(send.call_args[0][0],'13800138000')
        self.assertEqual(self.request('reminders',token=auth['token'])[1]['items'][0]['status'],'sent')
        with patch.dict(os.environ,{'ALERT_WEBHOOK_ENABLED':'0'}),patch('alerts.send') as send:
            alerts.tick(server.connect,['测试磁盘告警'],current);alerts.tick(server.connect,['测试磁盘告警'],current+1);send.assert_not_called()
        self.assertEqual(self.request('alert-events')[1]['total'],1)
        alerts.tick(server.connect,[],current+2)
        with patch.dict(os.environ,{'ALERT_WEBHOOK_ENABLED':'1','ALERT_WEBHOOK_URL':'https://example.invalid/webhook'}),patch('alerts.send',side_effect=OSError('unknown')) as send:
            alerts.tick(server.connect,['测试磁盘告警'],current+3);alerts.tick(server.connect,['测试磁盘告警'],current+4)
            self.assertEqual(send.call_count,1)
        events=self.request('alert-events')[1]
        self.assertEqual(events['total'],2);self.assertEqual(events['items'][0]['status'],'unknown')

    def test_reference_admin_controls(self):
        import customer_auth
        sid=self.request('session/create',{'title':'新文档核对','starts':0,'capacity':10})[1]['session']
        with server.connect() as db:
            auth=customer_auth.issue(db,{'openid':'blocked_openid'},'实名会员',server.now())
            db.execute('UPDATE customer_profiles SET phone=? WHERE user=?',('+8613800138000',auth['user']))
        for kind,value in [('openid','blocked_openid'),('phone','13800138000')]:
            self.assertEqual(self.request('block',{'kind':kind,'user':value,'reason':'测试限制'})[0],200)
            self.assertEqual(self.request('reserve',{'session':sid},auth['token'])[0],403)
            self.assertTrue(any(r.get('kind')==kind for r in self.request('blocked')[1]))
            self.request('block',{'kind':kind,'user':value,'remove':True})
        booking=self.request('reserve',{'session':sid},auth['token'])[1]
        self.request('verify',{'session':sid,'code':booking['code']})
        self.assertEqual(self.request('undo',{'session':sid,'code':booking['code'],'reason':''})[0],400)
        self.assertEqual(self.request('undo',{'session':sid,'code':booking['code'],'reason':'误扫，用户尚未入场'})[0],200)
        self.assertEqual(self.request('user-limit',{'limit':[2,60]})[0],200)
        try:
            server.RATE_BUCKETS.clear()
            self.assertEqual(self.request('reserve',{'session':sid},auth['token'])[0],200)
            self.assertEqual(self.request('reserve',{'session':sid},auth['token'])[0],200)
            self.assertEqual(self.request('reserve',{'session':sid},auth['token'])[0],429)
        finally:self.request('user-limit',{'limit':[5,10]});server.RATE_BUCKETS.clear()
        token=self.request('staff',{'name':'editable-worker','role':'operator'})[1]['token']
        self.assertEqual(self.request('staff/update',{'name':'editable-worker','newName':'renamed-worker','role':'readonly','enabled':True},token)[0],403)
        self.assertEqual(self.request('staff/update',{'name':'editable-worker','newName':'renamed-worker','role':'readonly','enabled':True})[0],200)
        self.assertEqual(self.request('session/create',{'title':'denied','starts':0,'capacity':2},token)[0],403)
        self.assertEqual(self.request('admin',token=token)[1]['actor']['name'],'renamed-worker')
        self.request('staff/update',{'name':'renamed-worker','role':'readonly','enabled':False})
        self.assertEqual(self.request('admin',token=token)[0],403)
        for action in ['pause','resume','end','start']:
            self.assertEqual(self.request('session/action',{'session':sid,'action':action,'reason':'人工演练'})[0],200)
            state=self.request('status?session='+str(sid),token='')[1]
            if action=='pause':self.assertTrue(state['paused'])
            if action=='resume':self.assertFalse(state['paused'])
            if action=='end':self.assertGreater(state['ends'],0)
            if action=='start':self.assertEqual(state['ends'],0)
        self.assertEqual(self.request('session/action',{'session':sid,'action':'end','reason':''})[0],400)

    def test_static_assets_without_registry(self):
        from unittest.mock import patch
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with patch('mimetypes.guess_type',side_effect=PermissionError('registry denied')):
            for path,content_type in [('/', 'text/html'),('/admin.js','text/javascript'),('/style.css','text/css')]:
                with opener.open(self.base+path,timeout=10) as response:
                    self.assertEqual(response.status,200)
                    self.assertTrue(response.headers['Content-Type'].startswith(content_type))
                    self.assertTrue(response.read())

    def test_staff_rotation(self):
        name='credential-rotation'
        old=self.request('staff',{'name':name,'role':'verifier'})[1]['token']
        payload={'name':name,'reason':'遗失凭证后交接'}
        self.assertEqual(self.request('staff/rotate',payload,old)[0],403)
        self.assertEqual(self.request('staff/rotate',{'name':name,'reason':''})[0],400)
        response=self.request('staff/rotate',payload)
        self.assertEqual(response[0],200)
        new=response[1]['token'];self.assertNotEqual(old,new)
        self.assertEqual(self.request('admin',token=old)[0],403)
        self.assertEqual(self.request('admin',token=new)[1]['actor']['role'],'verifier')
        self.request('staff/disable',{'name':name})
        self.assertEqual(self.request('staff/rotate',payload)[0],409)
        self.assertEqual(self.request('staff',{'name':name,'role':'readonly'})[0],409)
        self.request('staff/update',{'name':name,'role':'readonly','enabled':True})
        self.assertEqual(self.request('admin',token=new)[1]['actor']['role'],'readonly')
        with server.connect() as db:
            logs=' '.join(row[0] for row in db.execute("SELECT detail FROM logs WHERE action='/api/staff/rotate'"))
            self.assertIn(payload['reason'],logs)
            self.assertNotIn(old,logs);self.assertNotIn(new,logs)
            self.assertEqual(db.execute('SELECT count(*) FROM staff WHERE name=?',(name,)).fetchone()[0],1)

    def test_full_flow(self):
        tokens={role:self.request('staff',{'name':role,'role':role})[1]['token'] for role in ['operator','verifier','readonly']}
        self.assertEqual(self.request('staff/me',token='')[0],403)
        self.assertEqual(self.request('staff/me')[1],{'actor':{'name':'超级管理员','role':'super'}})
        for role, credential in tokens.items():
            self.assertEqual(self.request('staff/me',token=credential)[1],{'actor':{'name':role,'role':role}})
        config={'title':'测试场次','location':'测试门店','starts':0,'capacity':10}
        sid=self.request('session/create',config,tokens['operator'])[1]['session']
        self.assertEqual(self.request('session/create',config,tokens['readonly'])[0],403)
        self.assertEqual(self.request('session/create',config,tokens['verifier'])[0],403)
        with concurrent.futures.ThreadPoolExecutor(max_workers=20) as pool:
            results=list(pool.map(lambda i:self.request('reserve',{'session':sid,'user':'u'+str(i)},''),range(100)))
        success=[d for status,d in results if status==200]
        self.assertEqual(len(success),10)
        self.assertEqual(len({b['code'] for b in success}),10)
        booking=success[0]
        self.assertEqual(self.request('reserve',{'session':sid,'user':booking['user']},'')[1]['code'],booking['code'])
        ticket=self.request('ticket?code='+booking['code'],token='')[1]
        self.assertTrue(base64.b64decode(ticket['image'].split(',')[1]).startswith(b'\x89PNG'))
        data={'session':sid,'token':ticket['token']}
        self.assertEqual(self.request('verify',data,tokens['readonly'])[0],403)
        self.assertEqual(self.request('verify',{**data,'session':1},tokens['verifier'])[0],404)
        self.assertEqual(self.request('verify',{**data,'token':ticket['token']+'x'},tokens['verifier'])[0],400)
        self.assertTrue(self.request('verify',data,tokens['verifier'])[1]['changed'])
        self.assertFalse(self.request('verify',data,tokens['verifier'])[1]['changed'])
        self.assertEqual(self.request('undo',data,tokens['verifier'])[0],403)
        self.assertEqual(self.request('undo',data,tokens['operator'])[0],403)
        self.assertEqual(self.request('undo',data)[1]['status'],'reserved')
        self.assertEqual(self.request('session',{**config,'session':sid,'capacity':9})[0],400)
        self.assertEqual(self.request('staff',{'name':'bad','role':'super'},tokens['operator'])[0],403)
        self.request('staff/disable',{'name':'verifier'})
        self.assertEqual(self.request('staff/me',token=tokens['verifier'])[0],403)
        self.assertEqual(self.request('verify',data,tokens['verifier'])[0],403)
        self.assertEqual(self.request('admin',token=tokens['readonly'])[1]['actor']['role'],'readonly')
        self.assertGreater(len(self.request('admin')[1]['logs']),0)
        draft=self.request('session/create',{**config,'draft':True})[1]['session']
        self.assertNotIn(draft,[s['id'] for s in self.request('sessions',token='')[1]])
        self.assertEqual(self.request('reserve',{'session':draft,'user':'x'},'')[0],409)
        self.request('block',{'user':'blocked'})
        self.assertEqual(self.request('reserve',{'session':1,'user':'blocked'},'')[0],403)

    def test_paging_backup_and_limits(self):
        config={'title':'分页测试','location':'门店','starts':0,'capacity':10}
        sid=self.request('session/create',config)[1]['session']
        for i in range(5):self.request('reserve',{'session':sid,'user':'page-'+str(i)},'')
        result=self.request('admin?session='+str(sid)+'&page=2&size=2')[1]
        self.assertEqual(result['total'],5)
        self.assertEqual(len(result['bookings']),2)
        req=urllib.request.Request(self.base+'/api/export?session='+str(sid),headers={'Authorization':'Bearer test-super'})
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req) as response:
            text=response.read().decode('utf-8-sig')
            self.assertEqual(len(text.strip().splitlines()),6)
        limits=self.request('limits')[1]
        self.assertEqual(self.request('limits',{'limits':limits})[0],200)
        self.assertEqual(self.request('limits',{'limits':{'read':[0,0]}})[0],400)
        existing_backups=len(self.request('backups')[1])
        backup=self.request('backup',{})[1]['name']
        self.request('reserve',{'session':sid,'user':'after-backup'},'')
        self.assertEqual(self.request('restore',{'name':'../bad.sqlite','confirm':'确认恢复'})[0],400)
        self.assertEqual(self.request('restore',{'name':backup,'confirm':'确认恢复'})[0],200)
        self.assertEqual(self.request('admin?session='+str(sid))[1]['total'],5)
        self.assertEqual(len(self.request('backups')[1]),existing_backups+2)
        server.RATE_BUCKETS.clear()
        old=dict(server.RATE_LIMITS)
        self.request('limits',{'limits':{**old,'read':[2,1]}})
        time.sleep(1.05)
        try:
            self.assertEqual(self.request('status')[0],200)
            self.assertEqual(self.request('status')[0],200)
            self.assertEqual(self.request('status')[0],429)
        finally:self.request('limits',{'limits':old});server.RATE_BUCKETS.clear()

    def test_scheduled_backup(self):
        self.assertEqual(self.request('backup-policy',{'enabled':True,'intervalMinutes':1,'keep':1})[0],200)
        server.scheduled_backup()
        snapshots=list(server.BACKUP_DIR.glob('auto-*.sqlite'))
        self.assertEqual(len(snapshots),1)
        first=snapshots[0]
        server.scheduled_backup()
        self.assertEqual(list(server.BACKUP_DIR.glob('auto-*.sqlite')),[first])
        os.utime(first,(time.time()-120,time.time()-120))
        server.scheduled_backup()
        self.assertEqual(len(list(server.BACKUP_DIR.glob('auto-*.sqlite'))),1)
        self.assertFalse(first.exists())
        self.assertIsNone(server.BACKUP_STATE['lastError'])

    def test_stock_logs_and_async_export(self):
        config={'title':'锁定名额测试','location':'门店','starts':0,'capacity':2,'held':1}
        sid=self.request('session/create',config)[1]['session']
        booking=self.request('reserve',{'session':sid,'user':'held-user'},'')[1]
        self.assertEqual(self.request('reserve',{'session':sid,'user':'another'},'')[0],409)
        self.assertEqual(self.request('status?session='+str(sid),token='')[1]['remaining'],0)
        self.assertEqual(self.request('session',{**config,'session':sid,'held':2})[0],400)
        self.assertEqual(self.request('session',{**config,'session':sid,'held':0})[0],200)
        self.assertEqual(self.request('status?session='+str(sid),token='')[1]['remaining'],1)
        self.assertEqual(len(self.request('stock-logs?session='+str(sid))[1]),3)
        self.assertGreater(self.request('logs?'+__import__('urllib.parse',fromlist=['urlencode']).urlencode({'search':'锁定名额测试'}))[1]['total'],0)
        job=self.request('export-jobs',{'session':sid})[1]['id']
        for _ in range(100):
            jobs=self.request('export-jobs')[1]
            current=next(j for j in jobs if j['id']==job)
            if current['state']!='pending':break
            time.sleep(.05)
        self.assertEqual(current['state'],'done')
        req=urllib.request.Request(self.base+'/api/export-download?id='+job,headers={'Authorization':'Bearer test-super'})
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req) as response:
            self.assertIn('held-user',response.read().decode('utf-8-sig'))

    def test_large_export_and_verification_audit(self):
        sid=self.request('session/create',{'title':'万条导出演练','starts':0,'capacity':10000})[1]['session']
        with server.connect() as db:
            db.executemany('INSERT INTO bookings(id,user,session,code,created) VALUES(?,?,?,?,?)',[(f'large-{i}',f'export-user-{i}',sid,f'EXPORT{i:018d}',server.now()) for i in range(10000)])
        job=self.request('export-jobs',{'session':sid})[1]['id']
        for _ in range(100):
            current=next(j for j in self.request('export-jobs')[1] if j['id']==job)
            if current['state']!='pending':break
            time.sleep(.05)
        self.assertEqual(current['state'],'done')
        path=server.EXPORT_DIR/(job+'.csv')
        with path.open(encoding='utf-8-sig',newline='') as file:
            self.assertEqual(sum(1 for _ in __import__('csv').reader(file)),10001)
        self.assertEqual(self.request('verify',{'session':sid,'code':'EXPORT000000000000000000'})[0],200)
        result=self.request('logs?action=%2Fapi%2Fverify')[1]
        detail=json.loads(result['items'][0]['detail'])
        self.assertEqual(detail['booking'],'large-0')
        self.assertTrue(detail['changed'])

    def test_status_does_not_wait_for_application_write_lock(self):
        config={'title':'状态锁隔离回归','starts':0,'capacity':5}
        sid=self.request('session/create',config)[1]['session']
        held=threading.Event()
        release=threading.Event()
        def holder():
            with server.DATA_LOCK:
                held.set()
                release.wait(5)
        thread=threading.Thread(target=holder)
        thread.start()
        held.wait()
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                future=pool.submit(self.request,'status?session='+str(sid),None,'')
                try:
                    status,data=future.result(timeout=1)
                    self.assertEqual(status,200)
                    self.assertEqual(data['remaining'],5)
                finally:
                    release.set()
        finally:
            release.set()
            thread.join()
        # Successful writes invalidate the public cache, including visibility changes.
        self.assertEqual(self.request('session',{**config,'session':sid,'draft':True})[0],200)
        self.assertEqual(self.request('status?session='+str(sid),token='')[0],404)

    def test_banner_archive_health_and_offline_retry(self):
        import io
        buffer=io.BytesIO()
        server.qrcode.make('banner-test',image_factory=server.qrcode.image.pure.PyPNGImage).save(buffer)
        payload={'data':base64.b64encode(buffer.getvalue()).decode()}
        asset=self.request('banner',payload)[1]['path']
        self.assertTrue((server.UPLOAD_DIR/__import__('pathlib').Path(asset).name).is_file())
        self.assertEqual(self.request('banner',{'data':base64.b64encode(b'<svg/>').decode()})[0],400)
        config={'title':'海报与同步测试','starts':0,'capacity':2,'banner':asset}
        sid=self.request('session/create',config)[1]['session']
        self.assertEqual(self.request('status?session='+str(sid),token='')[1]['banner'],asset)
        booking=self.request('reserve',{'session':sid,'user':'offline-user'},'')[1]
        data={'session':sid,'code':booking['code'],'operationId':'offline-test-operation'}
        self.assertTrue(self.request('verify',data)[1]['changed'])
        self.assertEqual(self.request('undo',{'session':sid,'code':booking['code']})[0],200)
        replay=self.request('verify',data)[1]
        self.assertTrue(replay['replayed'])
        with server.connect() as db:
            self.assertEqual(db.execute('SELECT status FROM bookings WHERE id=?',(booking['id'],)).fetchone()[0],'reserved')
        self.assertEqual(self.request('verify',{**data,'code':'different'})[0],409)
        archived=self.request('logs/archive',{'before':server.now()-1})[1]['archived']
        self.assertGreater(archived,0)
        self.assertGreater(self.request('logs?archived=archived')[1]['total'],0)
        self.assertEqual(self.request('health')[1]['database'],'ok')
        name=self.request('backup',{})[1]['name']
        image=server.UPLOAD_DIR/__import__('pathlib').Path(asset).name
        image.unlink()
        self.assertEqual(self.request('restore',{'name':name,'confirm':'确认恢复'})[0],200)
        self.assertTrue(image.is_file())

    def test_visit_window_validation_and_production_guard(self):
        config={'title':'入场时段测试','starts':0,'capacity':3,'visit_start':server.now()+60000,'visit_end':server.now()+120000}
        sid=self.request('session/create',config)[1]['session']
        booking=self.request('reserve',{'session':sid,'user':'window-user'},'')[1]
        self.assertEqual(self.request('verify',{'session':sid,'code':booking['code']})[0],409)
        invalid={**config,'session':sid,'capacity':99,'banner':'/uploads/missing.png'}
        self.assertEqual(self.request('session',invalid)[0],400)
        self.assertEqual(self.request('status?session='+str(sid),token='')[1]['capacity'],3)
        self.assertEqual(self.request('session',{**config,'session':sid,'visit_start':0,'visit_end':0})[0],200)
        self.assertEqual(self.request('verify',{'session':sid,'code':booking['code']})[0],200)
        previous=os.environ.get('APP_ENV')
        os.environ['APP_ENV']='production'
        try:self.assertEqual(self.request('reserve',{'session':sid,'user':'production-demo'},'')[0],503)
        finally:
            if previous is None:os.environ.pop('APP_ENV',None)
            else:os.environ['APP_ENV']=previous

    def test_confirmed_rules_and_points_ledger(self):
        sid=self.request('session/create',{'title':'会员积分规则测试','starts':0,'capacity':5})[1]['session']
        first=self.request('reserve',{'session':sid,'user':'points-user'},'')[1]
        repeated=self.request('reserve',{'session':sid,'user':'points-user'},'')[1]
        self.assertEqual(first['code'],repeated['code'])
        self.assertTrue(repeated['alreadyReserved'])
        with server.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM bookings WHERE session=? AND user=?',(sid,'points-user')).fetchone()[0],1)
        earn={'user':'points-user','store':'测试门店','reference':'POS-1','kind':'earn','amount':'12.99'}
        entry=self.request('points',earn)[1]
        self.assertEqual(entry['balance'],12)
        self.assertEqual(self.request('points',earn)[1]['balance'],12)
        self.assertEqual(self.request('points',{**earn,'amount':'13.00'})[0],409)
        self.assertEqual(self.request('points',{**earn,'reference':'POS-2','amount':'0.99'})[1]['balance'],12)
        self.assertEqual(self.request('points',{**earn,'reference':'POS-3','amount':'-1'})[0],400)
        debit={**earn,'reference':'GIFT-1','kind':'spend','amount':'0.00','points':3}
        self.assertEqual(self.request('points',debit)[1]['balance'],9)
        self.assertEqual(self.request('points',{**debit,'reference':'GIFT-2','points':10})[0],409)
        self.assertEqual(self.request('points',{**debit,'reference':'GIFT-3','points':1.5})[0],400)
        account=self.request('member?code='+first['code'],token='')[1]
        self.assertEqual(account['balance'],9)
        self.assertEqual(account['total'],3)
        self.assertEqual(sum(row['delta'] for row in account['records']),9)
        self.assertTrue(all(row['created']>0 and row['store']=='测试门店' for row in account['records']))
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda i:self.request('points',{**debit,'reference':'CONCURRENT-'+str(i),'points':7}),range(2)))
        self.assertEqual(sorted(status for status,data in results),[200,409])
        self.assertEqual(self.request('member?code='+first['code'],token='')[1]['balance'],2)
        readonly=self.request('staff',{'name':'points-reader','role':'readonly'})[1]['token']
        self.assertEqual(self.request('points',earn,readonly)[0],403)
        verifier=self.request('staff',{'name':'points-verifier','role':'verifier'})[1]['token']
        self.assertEqual(self.request('points',earn,verifier)[0],403)
        self.assertEqual(self.request('member?code=unknown',token='')[0],404)

if __name__=='__main__':unittest.main()
