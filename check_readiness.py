"""Read-only configuration checks; never prints secrets or contacts."""
import argparse,json,os,shutil
from pathlib import Path


def inspect():
    root=Path(__file__).resolve().parent
    checks={
        'pythonSource':(root/'server.py').is_file(),
        'nodeRuntime':bool(shutil.which('node')),
        'wechatAppId':bool(os.environ.get('WECHAT_APP_ID')),
        'wechatAppSecret':bool(os.environ.get('WECHAT_APP_SECRET')),
        'adminSecret':len(os.environ.get('ADMIN_TOKEN',''))>=24 and 'REPLACE' not in os.environ.get('ADMIN_TOKEN',''),
        'privacyOperator':bool(os.environ.get('PRIVACY_OPERATOR','').strip()),
        'privacyContact':bool(os.environ.get('PRIVACY_CONTACT','').strip()),
    }
    return {'checks':checks,'configurationReady':all(checks.values()),
        'wechatDeliveryEnabled':os.environ.get('WECHAT_SEND_ENABLED')=='1',
        'stillRequiresLiveAcceptance':['HTTPS合法域名与备案','微信开发工具编译与隐私配置','安卓/iPhone登录与扫码','微信模板授权及真实送达','公网混合压测','异地备份与恢复','主体素材、客服与平台发布审核']}


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--production',action='store_true');args=parser.parse_args()
    result=inspect();print(json.dumps(result,ensure_ascii=False,indent=2))
    raise SystemExit(1 if args.production and not result['configurationReady'] else 0)
