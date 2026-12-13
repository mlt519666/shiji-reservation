# 本地接口说明

所有时间戳单位为毫秒，展示时间统一为上海时间。请求体与响应为JSON；CSV下载例外。错误响应为`{"error":"说明"}`；400参数错误，401顾客会话无效，403权限不足，404不存在，409状态/库存/余额冲突，429限流（含retryAfter秒），503暂时不可用。

工作人员请求头：`Authorization: Bearer <工作人员凭证>`。super为超级管理员，operator为运营，verifier为核销员，readonly为只读。顾客微信会话使用独立的Bearer令牌。正式环境必须登录；微信凭证在所有环境都校验所属人。本地演示身份仅限体验环境。

## 顾客预约与会员

| 方法及路径 | 输入 | 结果与规则 |
| --- | --- | --- |
| GET /api/sessions | 无 | 非草稿场次；携带工作人员凭证可看草稿 |
| GET /api/status | session | 场次、remaining、serverTime；公开接口短缓存100ms，前端校时 |
| POST /api/reserve | session,user | 预约code、status；同人同场唯一，重复返回alreadyReserved及原凭证，不增加预约 |
| GET /api/ticket | code | 动态token、image（PNG Data URL）、status；签名码30秒有效，每15秒刷新 |
| GET /api/member | code,page（默认1） | 余额、积分流水、规则；每页10条，仅凭证所属会员 |
| GET /api/mall | code,page | 上架兑换项目及本人的订单；订单每页10条 |
| GET /api/mall-ticket | code,order | 本人兑换订单动态二维码、status；入场码与兑换码分开使用 |
| POST /api/mall/redeem | code,reward,requestId | 扣积分、扣库存、创建订单，在同一事务提交。requestId长8至100字符，同会员同requestId幂等，重试须沿用原编号 |
| POST /api/mall/cancel | code,order | 仅取消本人未领取订单；积分及库存仅退回一次。已领取拒绝取消 |

顾客的code属于访问凭证，不应放到公开分享链接或日志。微信会员接口已使用服务端验证的身份及凭证所属人校验；演示数据不自动绑定到微信账号。

## 工作人员业务

| 方法及路径 | 权限 | 输入/说明 |
| --- | --- | --- |
| GET /api/admin | 四级角色 | session,page,size,search,status；核销员不返回完整名单、员工及审计信息 |
| GET /api/staff/me | 四级角色 | 登录校验，仅返回有效工作人员的 `actor.name` 与 `actor.role`。凭证失效、停用或顾客身份返回 403 |
| POST /api/session/create、/api/session | super/operator | title,location,starts,ends,capacity,held,paused,draft,notes,banner,visit_start,visit_end；修改时含session；秒精度配置 |
| POST /api/banner | super/operator | data为PNG/JPEG/WebP图片的Base64，最大2MB；返回path后保存场次 |
| POST /api/verify | super/operator/verifier | session及token或code，可选device；离线重传code+operationId。已核销返回changed=false及原核销人/时间 |
| POST /api/undo | **仅super** | session,code,reason（1–300字，必填）；恢复待核销，不释放原预约名额 |
| POST /api/points | super/operator | user,store,reference,kind（earn/spend）,amount（元字符串）；spend还需整数points。金额最多两位小数。earn按单笔金额向下取整；同门店/单号/类型重复不再入账，内容冲突409；MALL-为系统保留单号前缀 |
| GET /api/mall-admin | super/operator/readonly | page；全部兑换配置及分页订单，核销员无名单权限 |
| POST /api/mall/reward | super/operator | id（新增省略或0）,title,kind（gift/voucher）,cost（正整数积分）,stock（剩余份数）,store,description,active。修改只影响后续兑换，既有订单保留快照 |
| POST /api/mall/fulfill | super/operator/verifier | store及token或order；门店须匹配，取消订单拒绝，重复领取changed=false，不再次扣积分 |
| GET /api/blocked；POST /api/block | super/operator | user,reason,remove；限制/解除顾客预约 |
| POST /api/staff、/api/staff/disable | super | name,role；创建仅允许operator/verifier/readonly，凭证只返回一次；停用按name |

积分登记示例：`{"user":"测试会员","store":"示例门店","reference":"SALE-0001","kind":"earn","amount":"29.99"}`，新增29积分。使用4积分示例：`{"user":"测试会员","store":"示例门店","reference":"USE-0001","kind":"spend","amount":"1.00","points":4}`。amount记录实际单据金额，不代表系统规定了4分抵1元。

## 导出、日志及维护

| 方法及路径 | 权限 | 说明 |
| --- | --- | --- |
| POST /api/export-jobs | super/operator/readonly | session,search,status；可选kind（bookings/verification/points/redemptions）、since、until毫秒；创建CSV异步任务。核销按session筛选（0为全部），积分/兑换按关键词及时间筛选 |
| GET /api/export-jobs、/api/export-download?id= | 同上 | 仅能查询、下载当前凭证创建的任务；CSV带UTF-8 BOM并防公式注入 |
| GET /api/export | 同上 | 兼容流式CSV；后台优先使用异步任务 |
| GET /api/logs | super/operator/readonly | page,search,action,archived（active/archived/all）,since,until（每页20条）；日志筛选分页 |
| GET /api/stock-logs | super/operator/readonly | session；最近100笔库存流水 |
| POST /api/logs/archive | super | before；标记归档，保留数据库记录 |
| GET/POST /api/limits | super | POST传limits对象：read/reserve/ticket/admin的[请求数,秒数] |
| GET/POST /api/backup-policy | super | enabled,intervalMinutes,keep；计划、执行状态和失败原因 |
| POST /api/backup；GET /api/backups | super | 创建快照、列出快照；含数据库及海报 |
| POST /api/restore | super | name,confirm（固定为“确认恢复”）；恢复前创建安全快照，校验预约库存、积分账本及兑换数据 |
| GET /api/health | super | 请求统计、错误、服务耗时样本、磁盘和备份告警。服务端耗时样本不等于客户端端到端压测延迟 |

## 外部接入边界

微信登录、手机号、订阅消息、可选短信、平台风险校验和外部告警已有接入代码；未配置真实账号、模板或接收端，尚未完成平台联调。没有伪造发送成功或支付成功的接口。当前现金券属于可配置的积分兑换凭证，真实抵现仍由门店按公示规则执行；不涉及在线收款、退款或POS自动结算。


## 顾客身份与提醒（本轮新增）

除client-config、privacy和auth/login外，auth及my-bookings接口必须带顾客Bearer会话，不能使用工作人员凭证代替。

| 方法及路径 | 输入 | 说明 |
| --- | --- | --- |
| GET /api/client-config | 无 | authMode、账号配置布尔值、privacyVersion、提醒模板ID；不包含密钥 |
| GET /api/privacy | 无 | 经营主体、客服、用途、权利说明及版本 |
| POST /api/auth/login | code,privacyAccepted=true,privacyVersion,nickname可选 | 服务端code2Session，返回随机token、user、nickname、expires；默认7天，开启平台风控时24小时 |
| GET /api/auth/me | 无 | 当前会员档案，不返回session_key |
| POST /api/auth/profile | nickname | 修改本人昵称，不改变身份或积分归属 |
| POST /api/auth/phone | code | 使用微信手机号授权code绑定本人号码 |
| POST /api/auth/logout | {} | 撤销当前顾客会话 |
| GET /api/my-bookings | page | 本人所有场次预约，每页20条，可找回入场凭证 |
| GET /api/reminders | page；演示时另带user | 本人提醒列表，每页20条 |
| POST /api/reminders | session,channel,enabled；演示时另带user | channel=inbox/wechat/sms；外部渠道启用须accepted=true，短信还须已授权手机号。真实送达未验证 |
| POST /api/reminders/read | id；演示时另带user | 只能标记本人已送达站内提醒 |

新登录身份一律采用wx:前缀保留标识，演示输入不能冒用。正式预约忽略客户端user，使用登录者身份。动态入场码、会员积分及兑换接口也必须携带顾客令牌。

## 管理接入与告警（本轮新增）

| 方法及路径 | 权限 | 说明 |
| --- | --- | --- |
| GET /api/customer-admin | super/operator/readonly | search,page；微信会员昵称、手机号、OpenID及余额，每页20条 |
| GET /api/reminder-config | super/operator/readonly | 模板、提前分钟、发送环境、字段映射及账号/开关布尔状态 |
| POST /api/reminder-config | 仅super | enabled,leadMinutes(0–1440),templateId,scene(trial/developer/formal),fields；修改写审计 |
| GET /api/reminders-admin | super/operator/readonly | page；全部任务及状态、错误、尝试次数，每页20条 |
| GET /api/alert-events | 仅super | page；持久化告警、解除时间及外部发送状态，每页20条 |

预约名单及其CSV增加昵称、手机号、OpenID列，可按这些字段搜索。外部短信、风控和告警参数仅从服务端环境加载，详见[INTEGRATIONS.md](INTEGRATIONS.md)。


## 新参考文档补齐

- POST /api/session/action：super/operator；session、action(publish/start/end/pause/resume)、reason必填；记录前后快照及状态流水。
- POST /api/staff/update：仅super；name、newName可选、role、enabled布尔值；立即更新权限，保留历史账号数据。
- GET/POST /api/user-limit：仅super；配置limit=[次数,窗口秒数]，默认[5,10]；不同验证会员独立计数。
- POST /api/block：增加kind=user/openid/phone，user为对应标识，remove解除；GET /api/blocked返回kind。
- POST /api/undo：reason必填；核销CSV增加“撤销原因”列。

- POST /api/staff/rotate：仅super；name及1–300字reason必填。仅重置唯一且启用的工作人员，返回一次新token；旧token立即失效，不改变角色。停用/重名409，不存在409；不重置启动环境中的超级管理员凭证。
- 创建工作人员时姓名在启用与停用账号中均须唯一，已有账号应编辑、重新启用或重置凭证。

顾客GET /api/mall返回balance（当前身份可用积分）；后台跨会员列表不返回合计余额。余额只是当前读取快照，兑换时仍在事务内检查并扣减。
