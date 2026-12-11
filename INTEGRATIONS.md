# 外部接入代码与实际验收

微信登录、手机号绑定、会员身份隔离、预约找回及订阅提醒已提供服务端适配器和原生小程序页面。当前没有真实账号配置，平台调用通过模拟响应回归验证，不能据此认定微信联调或正式上线已完成。

## 配置顺序

1. 先用本地体验版核对预约、会员码、积分、兑换、核销、导出和站内提醒。
2. 在服务器环境变量配置 `WECHAT_APP_ID`、`WECHAT_APP_SECRET`、固定的 `ADMIN_TOKEN`、`PRIVACY_OPERATOR`、`PRIVACY_CONTACT`，不把密钥填进小程序源码或后台网页。
3. 配置HTTPS与合法域名；把miniprogram/app.js的baseUrl及project.config.json的AppID改为实际值，启用域名检查。微信公众平台隐私指引应与实际用途一致。
4. 运行 `python check_readiness.py --production`。仅检查存在性与基础配置，不打印秘密，也不代替HTTPS、权限、备案或真机验收。
5. 小程序首页进入“会员中心”，阅读隐私说明并主动登录。手机号绑定可选，不要求手机号授权才能免费预约。会员昵称可修改，预约唯一性始终绑定服务端验证的OpenID。
6. 后台进入“预约提醒与订阅模板”，填写真实模板ID、平台实际字段映射和发送环境。支持title、location、starts、session四种数据源，thing字段最多20字；其他平台格式限制仍需按选定模板验收。
7. 先完成平台白名单、模板权限和真机授权，再由部署者设置 `WECHAT_SEND_ENABLED=1` 并重启。当前默认0，没有发出真实微信通知。
8. 完成真实登录、授权拒绝、过期会话、两会员数据隔离、通知送达/拒绝、断网、切前后台、核销和公网压力验收后，才启用正式发布。

## 身份和隐私

服务端用wx.login的code调用code2Session，不信任客户端传入的OpenID或昵称作为身份。随机登录令牌默认有效期7天，开启平台风控时缩短为24小时，数据库只保存SHA-256摘要；同一会员最多保留5个会话。session_key不持久化也不下发。退出使当前会话失效，备份恢复使全部顾客会话失效。

正式环境拒绝演示身份预约。微信会员的凭证、积分、兑换及预约找回接口都校验登录者与凭证所属者；仅知道入场码不能读取微信会员数据。浏览器未提供微信登录，仅显示活动；真实会员使用原生小程序。测试环境保留明确标识的体验身份，不自动迁移为真实微信会员。

会员手机号仅通过微信授权code交换取得，不接受客户端直接提交号码。后台超级管理员、运营和只读可查看会员档案及名单，核销员不能查看完整档案。名单与CSV支持昵称、手机号、OpenID搜索。CSV对公式前缀进行转义，负数积分可作为文本导入。

经营主体、客服、数据保留和注销处理规则需经营方确认；当前说明页面的占位内容不能替代正式隐私指引。备份中含手机号及业务记录，须限制文件权限和存储访问。

## 提醒语义

站内提醒是持久化消息，需要用户打开页面查看，不是后台系统推送，也不保证用户离线时触达。提醒不占用名额，不代替预约。调度默认提前5分钟，每10秒检查；草稿、暂停场次不发送，过期窗口不补发。修改场次开放时间后，未发任务使用新时间重新判断。

微信订阅是一次性授权。服务端任务唯一键为场次、会员和渠道，成功后不重复发送。未配置账号、模板或发送开关时显示blocked；明确平台拒绝记failed；网络失败或进程中断不能确定是否已送达时记unknown，不自动重试。取消只影响尚未发送的任务，无法撤回已送达消息。

发送在数据库锁外执行；备份恢复与发送使用同一互斥锁。恢复后的未完成微信、短信任务统一转unknown，以免恢复旧快照重发已在平台送达的消息。后台显示任务状态、错误及尝试次数；unknown需核对平台记录，不标成成功。

## 当前范围

可选短信已实现腾讯云SendSms适配器与TC3-HMAC-SHA256签名，默认SMS_SEND_ENABLED=0。须准备短信专用受限云密钥、短信应用ID、审核通过的签名与通知模板；模板参数按SMS_TEMPLATE_FIELDS配置（title,starts等）。用户须先主动授权绑定手机号，再单独选择本场短信提醒。一次任务只向本人绑定号码提交，不提供后台任意群发入口。平台受理不等于运营商已送达，真实费用、模板变量限制及最终送达需联调；当前没有购买短信或发出真实短信。

平台安全等级校验适配器使用getUserRiskRank，在登录时运行，默认WECHAT_RISK_ENABLED=0。启用后拒绝缺失/异常结果，风险等级高于WECHAT_MAX_RISK_RANK（默认2）拒绝登录。使用真实来源IP，不接受客户端伪造的risk_rank；账号权限及当时接口是否可用仍需平台验证。原黑名单、IP限流、身份隔离和事务唯一约束继续生效。

外部告警采用通用HTTPS接收器，默认ALERT_WEBHOOK_ENABLED=0。配置ALERT_WEBHOOK_URL和可选Bearer密钥后，发送source/text两字段JSON；不把用户手机号、OpenID、预约码或平台密钥加入告警内容。不跟随HTTP跳转。同一未解除条件去重，条件恢复后记录解除时间；结果不确定不自动重试。恢复后未确认任务转unknown。此接口面向自有接收器，不声称已经兼容任何特定钉钉/企业微信机器人格式。

当前告警检测磁盘低于200MB、备份失败、提醒调度异常、导出失败及提醒失败/待核对。云主机CPU/内存、网关峰值和供应商监控仍需部署平台配置。异地备份目的地及发布需要实际账号。真实POS与支付不在免费预约范围内，未做在线收款。

## 接口参考

- [微信登录凭证校验](https://developers.weixin.qq.com/miniprogram/dev/OpenApiDoc/user-login/code2Session.html)
- [获取手机号](https://developers.weixin.qq.com/miniprogram/dev/OpenApiDoc/user-info/phone-number/getPhoneNumber.html)
- [稳定版接口凭据](https://developers.weixin.qq.com/miniprogram/dev/OpenApiDoc/mp-access-token/getStableAccessToken.html)
- [发送订阅消息](https://developers.weixin.qq.com/miniprogram/dev/OpenApiDoc/mp-message-management/subscribe-message/sendMessage.html)

本次检索工具无法打开以上官方页面，调用路径另与公开SDK资料交叉核对。上线前需在微信平台核对当时权限、字段和版本要求；模拟测试不替代此步骤。

- [腾讯云SendSms接口与参数](https://cloud.tencent.com/document/api/382/55981)
- [腾讯云签名版本v3](https://cloud.tencent.com/document/product/382/38768)
- [平台风险校验SDK调用示例](https://easywechat.com/5.x/mini-program/safety_control.html)
