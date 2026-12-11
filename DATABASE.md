# 数据库设计

SQLite单实例、WAL模式。本文件仅列结构，不包含会员数据或凭证。正式环境使用本地持久盘，禁止多个应用实例共享此SQLite文件。

所有时间戳为毫秒；金额存整数分，界面显示元；积分为整数。业务写入使用BEGIN IMMEDIATE、应用锁及数据库事务，提交后才返回成功。

预约可用库存 = capacity − held − 预约总数。撤销核销仍保留原预约，因此不会增加名额。兑换扣分、扣库存和生成订单一起提交；取消时退分、回补库存和更新订单一起提交。积分余额始终应等于该会员流水delta之和。

关联关系由服务事务及备份校验维护；现有兼容数据库未启用外键约束。备份恢复前校验库存、唯一预约、积分余额/流水及兑换订单的扣分/退分。

## blocked

被限制预约的体验身份及原因。

```sql
CREATE TABLE blocked(user TEXT PRIMARY KEY,reason TEXT);
```

## bookings

预约记录，同会员同场次唯一，唯一凭证；核销状态、人员及时间。

```sql
CREATE TABLE bookings(id TEXT PRIMARY KEY,user TEXT,session INTEGER,code TEXT UNIQUE,status TEXT DEFAULT 'reserved',created INTEGER, verified_at INTEGER, verified_by TEXT,UNIQUE(user,session));
```

## export_jobs

异步导出任务及创建者凭证摘要。

```sql
CREATE TABLE export_jobs(id TEXT PRIMARY KEY,owner TEXT,session INTEGER,search TEXT,status_filter TEXT,state TEXT,error TEXT,created INTEGER,kind TEXT NOT NULL DEFAULT 'bookings',from_time INTEGER NOT NULL DEFAULT 0,until_time INTEGER NOT NULL DEFAULT 9223372036854775807);
```

## logs

操作审计、归档标记；保留关键变更前后数据。

```sql
CREATE TABLE logs(id INTEGER PRIMARY KEY,action TEXT,detail TEXT,created INTEGER, archived INTEGER DEFAULT 0);
```

## members

会员积分余额，不允许小于零。

```sql
CREATE TABLE members(user TEXT PRIMARY KEY,balance INTEGER NOT NULL DEFAULT 0 CHECK(balance>=0));
```

## points_ledger

不可变积分流水；金额存整数分，积分存整数；kind为earn/spend/refund。

```sql
CREATE TABLE points_ledger(
        id INTEGER PRIMARY KEY AUTOINCREMENT,user TEXT NOT NULL,store TEXT NOT NULL,
        reference TEXT NOT NULL,kind TEXT NOT NULL,amount_cents INTEGER NOT NULL,
        delta INTEGER NOT NULL,balance_after INTEGER NOT NULL,created INTEGER NOT NULL,
        actor TEXT NOT NULL,UNIQUE(store,reference,kind));
```

## redemptions

兑换订单与项目快照；pending/fulfilled/cancelled；同会员同请求编号唯一。

```sql
CREATE TABLE redemptions(
      code TEXT PRIMARY KEY,user TEXT NOT NULL,reward INTEGER NOT NULL,title TEXT NOT NULL,
      kind TEXT NOT NULL,cost INTEGER NOT NULL,store TEXT NOT NULL,description TEXT NOT NULL,
      request_id TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'pending',created INTEGER NOT NULL,
      fulfilled_at INTEGER,fulfilled_by TEXT,UNIQUE(user,request_id));
```

## rewards

礼品/现金券配置及可兑换库存。

```sql
CREATE TABLE rewards(
      id INTEGER PRIMARY KEY AUTOINCREMENT,title TEXT NOT NULL,kind TEXT NOT NULL,
      cost INTEGER NOT NULL CHECK(cost>0),stock INTEGER NOT NULL CHECK(stock>=0),
      store TEXT NOT NULL,description TEXT NOT NULL,active INTEGER NOT NULL DEFAULT 0);
```

## sessions

活动场次、库存总数/锁定数、预约与入场时间、海报及草稿状态。

```sql
CREATE TABLE sessions(id INTEGER PRIMARY KEY,title TEXT,location TEXT,starts INTEGER,capacity INTEGER,paused INTEGER DEFAULT 0, ends INTEGER DEFAULT 0, notes TEXT DEFAULT '', draft INTEGER DEFAULT 0, held INTEGER DEFAULT 0, banner TEXT DEFAULT '', visit_start INTEGER DEFAULT 0, visit_end INTEGER DEFAULT 0);
```

## settings

限流与备份计划等JSON配置。

```sql
CREATE TABLE settings(key TEXT PRIMARY KEY,value TEXT);
```

## staff

员工角色及凭证哈希，不保存明文凭证。

```sql
CREATE TABLE staff(token_hash TEXT PRIMARY KEY,name TEXT,role TEXT,enabled INTEGER DEFAULT 1);
```

## stock_logs

场次库存及锁定名额变动流水。

```sql
CREATE TABLE stock_logs(id INTEGER PRIMARY KEY,session INTEGER,delta INTEGER,held_delta INTEGER,reason TEXT,actor TEXT,created INTEGER);
```

## verification_ops

离线同步幂等记录，绑定工作人员凭证摘要、原预约及响应。

```sql
CREATE TABLE verification_ops(id TEXT PRIMARY KEY,owner TEXT,booking TEXT,response TEXT,created INTEGER);
```

## 显式索引

```sql
CREATE INDEX booking_session_created ON bookings(session,created,id);
CREATE INDEX log_action_created ON logs(action,created);
CREATE INDEX logs_archive_created ON logs(archived,created);
CREATE INDEX points_user_id ON points_ledger(user,id);
CREATE INDEX redemption_user_created ON redemptions(user,created DESC);
```

表中PRIMARY KEY和UNIQUE另生成SQLite内部索引。历史备份可缺少后来新增的积分/兑换表；恢复后初始化迁移会创建空表。不得只删积分或兑换表之一后恢复。

## 顾客身份、提醒与告警（自动迁移）

- customer_profiles：user主键、openid唯一、nickname、phone、privacy_version、consented_at；wx:标识不从客户端接受。
- customer_sessions：token_hash主键、user、expires；仅令牌SHA-256摘要，过期清理，最多5个设备会话，恢复后全部清空。
- reminder_jobs：id主键、session、user、channel、status、created、sent_at、read_at、attempts、error；(session,user,channel)唯一，渠道inbox/wechat/sms。
- alert_events：id主键、fingerprint、message、status、created、last_seen、resolved_at、error；仅对resolved_at为空的fingerprint设唯一索引。

提醒状态scheduled/blocked/sending/sent/cancelled/expired/failed/unknown。发送中断不会当作成功或自动重试。恢复后未完成外部提醒和未确认告警转unknown，防止历史快照重新发出外部通知。恢复与发送按同一锁顺序互斥。新增表随SQLite快照备份，旧备份恢复时自动迁移。


identity_blocks：kind/value复合主键、reason、created、actor，用于OpenID及规范化手机号限制；旧blocked继续保存会员标识限制。settings.userReserveLimit存储用户预约窗口；用户计数在内存中，重启清空，单实例部署。

工作人员凭证重置在事务中替换staff.token_hash，不保存明文；保留姓名、角色与启用状态。审计只含姓名与重置原因，不记录新旧凭证。历史遗留重名记录拒绝重置，需先整理为唯一姓名。
