"""Render sanitized, measured load results for README (requires Pillow)."""
import json
import sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'docs'
FONT=Path('C:/Windows/Fonts/msyh.ttc')
BOLD=Path('C:/Windows/Fonts/msyhbd.ttc')


def canvas(title,subtitle):
    im=Image.new('RGB',(1400,940),'#edf3ff');draw=ImageDraw.Draw(im)
    draw.rounded_rectangle((28,25,1372,150),25,fill='#183567')
    draw.text((60,42),title,font=ImageFont.truetype(str(BOLD),40),fill='white')
    draw.text((62,105),subtitle,font=ImageFont.truetype(str(FONT),22),fill='#c4e5ff')
    return im,draw


def card(draw,box,title,lines,color='#ffffff'):
    draw.rounded_rectangle(box,22,fill=color,outline='#b5c7e5',width=2)
    x,y,_,_=box
    draw.text((x+25,y+20),title,font=ImageFont.truetype(str(BOLD),28),fill='#173b70')
    for index,line in enumerate(lines):
        draw.text((x+25,y+72+index*36),line,font=ImageFont.truetype(str(FONT),23),fill='#284663')


def main():
    baseline=json.loads(Path(sys.argv[1]).read_text(encoding='utf8'))['report']
    final=json.loads(Path(sys.argv[2]).read_text(encoding='utf8'))['report']
    im,d=canvas('需求：停留页面，自动开抢','500 个独立已登录账号 × 同一场次 100 个名额；不刷新、不退出、不重复发号')
    card(d,(45,180,680,420),'01 预约开放前',['校准服务器时间与开放时间','页面每 100ms 更新倒计时','自动同步状态，用户无需下拉刷新'])
    card(d,(720,180,1355,420),'02 放号与补库存',['到时自动切换；补库存自动读取','目标：500 个观察者均在 1 秒内可预约','以云端实测为准，不用本地结果替代'])
    card(d,(45,455,680,720),'03 500 人竞争 100 名额',['应产生 100 个成功、400 个明确约满','数据库不超发，每账号每场一次','每个成功预约有不同的购买 / 入场凭证'])
    card(d,(720,455,1355,720),'04 异常与重放',['超时不等于未预约，须查询原预约','重试返回原码，不再扣库存','核销与积分、兑换等模块独立回归'])
    d.text((65,800),'范围：500 个 HTTP 会话观察者，并非 500 台手机 / 500 个浏览器。',font=ImageFont.truetype(str(BOLD),26),fill='#8b3e30')
    im.save(OUT/'load500-requirements.png')

    im,d=canvas('难点与修复：远程数据库往返','公开读取共享缓存；写入按账号校验，在原子事务中合并，保证唯一和容量约束')
    card(d,(45,180,1355,350),'状态读取',['顾客公开 status / sessions 不携带登录凭证 → 入口合并相同请求 → 100ms 缓存','登录、我的预约、会员码、积分、兑换和订单仍携带账号会话，保持权限隔离。'])
    card(d,(45,390,1355,610),'预约写入',['128 个云端处理槽位 → 15ms 收集小批 → 一次 SQL 流水线原子提交','逐账号检查有效会话、黑名单、会员限流、场次时间、锁定名额与已有预约。','事务内再次检查库存，UNIQUE(user, session) 和 UNIQUE(code) 防重复。'])
    card(d,(45,650,1355,865),'边界与保护',['满额后直接反馈，避免无效写事务；同一账号重试返回原凭证。','库存流水与预约一起提交；故障回滚整个批次。欢迎积分保留原共同事务。','免费云计算、网络、远程库延迟仍需实测；不把超时或失败写成通过。'])
    im.save(OUT/'load500-design.png')

    im,d=canvas('实测：500 账号同时预约','公开 HTTPS 云端；无预约自动重试；基线 300ms 轮询，最终按实际客户端 500ms 轮询')
    def result_box(x,title,r,timing_valid=True):
        statuses=r['reservations']['statuses'];success=statuses.get('200',0);full=statuses.get('409',0)
        errors=500-success-full
        card(d,(x,180,x+635,665),title,[f'成功响应：{success}   明确约满：{full}',f'超时 / 其他错误：{errors}',f"预约响应 P99：{r['reservations']['p99Ms']} ms",f"定时 1 秒内切换：{r['scheduledTransition']['withinOneSecond']} / 500" if timing_valid else '旧校时口径：不作一秒验收依据',f"补库存 1 秒内切换：{r['replenishment']['withinOneSecondOfUpdateResponse']} / 500" if timing_valid else '补库存更新失败：未通过',f"原码重放：{r['duplicateReplay']['passed']} / {r['duplicateReplay']['checked']}"])
        pos=x+25
        for count,color in [(success,'#2c9879'),(full,'#4d7ac9'),(errors,'#ce606d')]:
            width=585*count/500
            if width:d.rectangle((pos,585,pos+width,620),fill=color)
            pos+=width
    result_box(45,'修复前 HTTP/2 基线',baseline,False)
    result_box(720,'固定部署版本复测',final)
    d.text((65,710),'绿色=预约成功　蓝色=明确约满　红色=超时或其他错误',font=ImageFont.truetype(str(BOLD),26),fill='#173b70')
    passed=final['reservations']['statuses']=={'200':100,'409':400} and final['scheduledTransition']['withinOneSecond']==500 and final['replenishment']['withinOneSecondOfUpdateResponse']==500
    d.text((65,775),'整体验收：'+('通过本轮条件' if passed else '尚未达到全部要求，保留失败数据'),font=ImageFont.truetype(str(BOLD),32),fill='#18715b' if passed else '#a4394f')
    d.text((65,850),'发布与测试隔离；完整数据及限制见 docs/LOAD_500_RESULTS.md。',font=ImageFont.truetype(str(FONT),24),fill='#284663')
    im.save(OUT/'load500-results.png')

    im,d=canvas('测试覆盖与边界','普通功能回归、公开云端链路、并发负载和外部平台验收分别记录')
    card(d,(45,180,680,455),'自动回归',['后端原有 28 项 + 批量预约 5 项','网页与小程序客户端回归','会话失效、角色隔离、重复操作','库存、积分及事务回滚'],color='#e4f4ed')
    card(d,(720,180,1355,455),'公开云端复核',['工作人员模块查询、顾客档案与订单','动态会员码、核销与撤销','积分登记、兑换、取消退分与领取','订单确认、地址快照、抽取幂等'],color='#e4f4ed')
    card(d,(45,495,680,810),'隔离与数据保护',['500 账号使用独立验收活动','不在真实业务库做破坏性恢复','活动结束隐藏，保留审计记录','核对原有账号、预约、积分记录'],color='#e5edff')
    card(d,(720,495,1355,810),'不能据此宣称通过',['500 个 HTTP 会话 ≠ 500 台实机','本轮不是 1000 账号压力验收','真实支付、物流、短信、微信实机','免费实例无持续性能保证'],color='#fff0df')
    im.save(OUT/'load500-coverage.png')


if __name__=='__main__':main()
