# 拾集快闪预约系统

面向线下门店快闪活动的免费预约系统，包含蓝色Q版竖版顾客页面、微信小程序源码和运营管理后台。预约成功后生成动态入场二维码，到店联网确认核销；支持积分账本、礼品/券兑换、提醒、审计导出和备份恢复。

> 当前是开发与体验版本。微信、短信、平台风控和外部告警已有适配代码，但未使用真实账号完成平台联调。开发机压测与模拟调用不代表公网或微信真机验收通过。

## 功能

| 模块 | 已实现能力 |
| --- | --- |
| 活动与场次 | 多场次、海报、须知、开放/结束/入场时间、草稿发布、立即开放/结束、一键暂停/恢复 |
| 预约 | 服务端校时、自动状态切换、每人每场一次、库存事务、唯一凭证、重复请求找回原预约 |
| 核销 | 15秒刷新动态二维码、30秒签名有效期、图片/摄像头识码、场次校验、重复提示、超管撤销与原因审计 |
| 离线处理 | 本机暂存待核验、联网幂等同步、移除错误暂存；断网不直接确认入场 |
| 会员与积分 | 微信登录/手机号适配、我的预约、昵称、像素积分屏、逐笔账本、消费向下取整、扣分与防重复入账 |
| 积分兑换 | 首页独立商城入口（已移出会员码）、礼品/券上下架与库存、扣分兑换、取消退分、动态领取码、门店核验与重复领取保护 |
| 提醒 | 站内提醒、已读/取消、微信订阅模板、可选短信、任务状态与不确定结果保留 |
| 权限与风控 | 四级角色、工作人员编辑/停用/凭证重置、手机号/OpenID/会员黑名单、IP与按会员限流、平台风险适配 |
| 数据与运维 | 搜索/分页、异步CSV、核销/积分/兑换审计、定时与手动备份、恢复前快照、持久化告警 |

## 已确认业务规则

- 免费预约；同一服务端验证身份每场只能预约一次。
- 只有超级管理员可撤销核销，必须填写原因；撤销后保留原预约及其名额。
- 断网只暂存，联网由服务端确认成功后方可入场。
- 每笔实际消费每满1元累计1积分，向下取整；免费预约不产生消费积分。
- 积分兑换不提供在线收款；已领取兑换单不可取消，取消未领取订单只退分一次。
- 站内提醒需要打开页面查看，不占名额；外部消息提交结果不确定时不自动重发。

## 技术结构

```text
浏览器 / 微信小程序
        │
Go本地入口（Windows可选） / Nginx（Linux部署模板）
        │
Node.js HTTP入口：状态短缓存、并发请求合并、只读/写入队列隔离
        │
Python业务服务：权限、事务、导出、提醒、备份
        │
SQLite WAL：预约唯一约束与串行写事务
```

不是Redis/MQ/微服务实现；参考文档中的架构建议没有直接当作强制要求。数据库部署为单实例本地持久化存储，多进程写入及水平扩容需要重新设计和验收。

## 本地运行

环境：Python 3.12、Node.js 24。Node只使用内置模块，无需npm安装。

```powershell
python -m pip install --target .vendor -r requirements.txt
python server.py
```

- 顾客预览：[http://127.0.0.1:8000/](http://127.0.0.1:8000/)
- 运营后台：[http://127.0.0.1:8000/admin.html](http://127.0.0.1:8000/admin.html)
- 启动后先对首页做HTTP自检，通过才显示预览地址和管理员凭证；服务默认只监听本机。
- 可设置`ADMIN_TOKEN`为自己生成的固定随机密钥。不要把真实密钥写进源码或提交到Git。
- 首次启动自动初始化数据库，后续启动自动迁移。体验身份、品牌、门店和活动素材均为演示，不自动变成真实微信会员。

直接运行server.py的本地预览默认使用Node入口，不因磁盘上残留Go产物而自动切换。Windows可显式选择Go入口以复现连接峰值优化：

```powershell
python build_edge.py
$env:APP_EDGE='go'
python server.py
```

构建脚本下载固定校验和的私有Go SDK，只在项目私有SDK内调整Windows监听队列提示，不修改系统Go或注册表。编译产物不进Git；没有产物时可用`APP_EDGE=node`启动。Caddy仅保留作历史对照。首次下载需要网络。

## 微信小程序与外部服务

在微信开发者工具导入`miniprogram/`。配置真实AppID、HTTPS API域名、开发/体验成员及平台隐私指引；`touristappid`和本机地址只用于本地代码准备。AppSecret只能保存在服务端环境。

服务端环境变量模板：[deploy/environment.example](deploy/environment.example)。`server.py`读取进程环境，不会自动加载`.env`文件。Linux部署可通过systemd的EnvironmentFile加载。

```powershell
python check_readiness.py
# 使用实际部署环境检查；缺少必要配置时非零退出
python check_readiness.py --production
```

`WECHAT_SEND_ENABLED`、`SMS_SEND_ENABLED`、`WECHAT_RISK_ENABLED`、`ALERT_WEBHOOK_ENABLED`默认关闭。真实启用需要账号、权限、模板及对应验收。正式模式`APP_ENV=production`拒绝演示身份预约，微信会员的凭证/积分/兑换接口必须验证所属人。

详细配置：[INTEGRATIONS.md](INTEGRATIONS.md)；公网、异地备份与发布步骤：[DEPLOYMENT.md](DEPLOYMENT.md)。

## 权限

| 角色 | 主要权限 |
| --- | --- |
| 超级管理员 | 系统配置、工作人员、备份恢复、撤销核销及所有运营操作 |
| 运营 | 活动/场次/库存、核销、积分和兑换项目、名单及导出 |
| 核销员 | 入场核销、兑换领取及本人待同步记录；不能看完整会员档案或撤销 |
| 只读 | 查看允许的数据、日志与导出；不能修改业务 |

角色当前按全门店授权。工作人员停用保留历史审计，不硬删除历史姓名。后台可更改姓名、角色和启用状态，服务端权限即时生效。

## 验证

```powershell
python -m unittest test_flows test_wechat_adapter -q
node test_client_flows.js
node test_web_flows.js
# 隔离数据库下的混合压测；输出独立轮次报告与请求级样本
python load_test.py --mixed --workers 4 --rounds 3
python load_test.py --mixed --node --workers 4 --rounds 3
```

压测总负载为1000名状态查询客户端与1000名已建连预约客户端共同抢100号，四个发生器分担客户端，总数不变。已有20轮及后续3轮有效本机报告，状态P99低于1秒；旧单进程工具有未达标轮次，失败记录保留，不只选择最快结果。

原始压测样本和本机演练文件保留在开发机，不默认上传GitHub；共享仓库中的摘要见[性能验证摘要](docs/PERFORMANCE_SUMMARY.md)。正式机器、公网及微信真机必须独立验收。

## 项目导航

```text
server.py                 HTTP业务、事务及后台任务
admin_controls.py         状态操作、黑名单、人员编辑及用户限流配置
points.py / mall.py       积分账本与兑换
customer_auth.py          顾客会话及数据归属校验
wechat.py / sms.py        外部平台适配器
reminders.py / alerts.py  提醒队列与告警
public/                   浏览器顾客端、后台及本地第三方资源
miniprogram/              微信小程序源码
gateway.js / edge_proxy/  HTTP入口及Windows Go入口源码
deploy/                   Linux、HTTPS、备份镜像模板
```

- [功能清单](MODULES.md) / [新参考文档对照](docs/REFERENCE_AUDIT.md)
- [API](API.md) / [数据库](DATABASE.md) / [操作手册](OPERATIONS.md)
- [验收记录](ACCEPTANCE.md) / [开发历史](docs/HISTORY.md)

## 数据与源码同步

仓库排除数据库及WAL、备份、导出、真实上传媒体、`.env`/密钥、二维码图片、运行日志、工具链与编译产物。同步清单与SHA-256在本地生成后检查，不把GitHub登录凭证加入文件。历史压力报告保留在本机，不因Git同步而删除。

本项目自有代码未附加对外开源许可；私有仓库共享不等于授权公众使用。jsQR、像素字体、Go等第三方组件各自遵循原许可证，见[第三方说明](THIRD_PARTY_NOTICES.md)。
