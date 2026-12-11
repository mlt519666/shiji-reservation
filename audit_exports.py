"""Stream audit CSV rows from the immutable export snapshot."""
import json
from datetime import datetime,timezone,timedelta

KINDS=('bookings','verification','points','redemptions')
def stamp(value):
    return datetime.fromtimestamp(value/1000,timezone(timedelta(hours=8))).strftime('%Y-%m-%d %H:%M:%S') if value else ''

def rows(db,job):
    kind=job['kind'];search=job['search'];start=job['from_time'];end=job['until_time']
    if kind=='verification':
        cursor=db.execute('''SELECT l.created,l.action,l.detail,s.title,s.location,b.user,b.code
          FROM logs l LEFT JOIN bookings b ON b.id=CASE WHEN json_valid(l.detail) THEN json_extract(l.detail,'$.booking') END
          LEFT JOIN sessions s ON s.id=COALESCE(b.session,CASE WHEN json_valid(l.detail) THEN COALESCE(json_extract(l.detail,'$.session'),json_extract(l.detail,'$.data.session')) END)
          WHERE l.action IN ('/api/verify','/api/undo') AND l.created BETWEEN ? AND ?
          AND (?=0 OR s.id=?) AND (instr(l.detail,?)>0 OR instr(COALESCE(b.user,''),?)>0 OR instr(COALESCE(b.code,''),?)>0)
          ORDER BY l.id''',(start,end,job['session'],job['session'],search,search,search))
        def entries():
            for created,action,detail,title,location,user,code in cursor:
                try:data=json.loads(detail)
                except (ValueError,TypeError):data={}
                if not isinstance(data,dict):data={}
                yield [stamp(created),'撤销核销' if action.endswith('/undo') else '核销',title,location,user,code,data.get('actor',''),data.get('device',''),(data.get('data') or {}).get('reason',''),data.get('changed',''),detail]
        return ['时间（上海）','操作','场次','门店地址','会员','预约凭证','工作人员','设备','撤销原因','是否改变状态','原始审计详情'],entries()
    if kind=='points':
        cursor=db.execute('''SELECT created,user,store,reference,kind,amount_cents,delta,balance_after,actor FROM points_ledger
          WHERE created BETWEEN ? AND ? AND (instr(user,?)>0 OR instr(store,?)>0 OR instr(reference,?)>0) ORDER BY id''',(start,end,search,search,search))
        def entries():
            for created,user,store,reference,kind,cents,delta,balance,actor in cursor:
                yield [stamp(created),user,store,reference,{'earn':'消费累计','spend':'使用积分','refund':'取消退回'}.get(kind,kind),f'{cents/100:.2f}',delta,balance,actor]
        return ['时间（上海）','会员','门店','业务单号','类型','消费/抵扣金额（元）','变动积分','变动后余额','登记人'],entries()
    if kind=='redemptions':
        cursor=db.execute('''SELECT created,user,code,title,kind,cost,store,status,fulfilled_at,fulfilled_by,description FROM redemptions
          WHERE created BETWEEN ? AND ? AND (instr(user,?)>0 OR instr(code,?)>0 OR instr(title,?)>0 OR instr(store,?)>0) ORDER BY created,code''',(start,end,search,search,search,search))
        def entries():
            for created,user,code,title,kind,cost,store,status,fulfilled,actor,description in cursor:
                yield [stamp(created),user,code,title,'现金券' if kind=='voucher' else '礼品',cost,store,{'pending':'待领取','fulfilled':'已领取','cancelled':'已取消'}.get(status,status),stamp(fulfilled),actor,description]
        return ['创建时间（上海）','会员','兑换凭证','项目','类型','所需积分','门店','状态','领取时间（上海）','领取核验人','兑换说明'],entries()
    raise ValueError('Unknown audit export kind')
