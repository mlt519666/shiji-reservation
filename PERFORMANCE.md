# 混合压测修复与报告索引

## 最新有效结果

总负载始终为1000名状态查询客户端（500ms目标间隔）和1000名已建连抢号客户端，共抢100个号。状态查询每次新建HTTP/1.0 TCP连接；不复用客户端连接、不重试、不丢弃冷启动或失败样本。四个发生器各承担250名客户端，使用共同屏障释放全部抢号请求，所有原始耗时合并后计算总体P99。

| 验证器 | 轮数 | 状态查询数 | 每轮状态P99范围（ms） | HTTP及库存 | 汇总 |
| --- | ---: | ---: | ---: | --- | --- |
| python，4进程 | 10 | 71350 | 160.19–373.23 | 全部查询200；每轮100成功/900约满，100个唯一凭证 | [逐轮汇总](performance-reports/batches/20261211T101135.452575Z-e52ca1/summary.json) |
| node，4进程 | 10 | 67288 | 170.02–248.67 | 全部查询200；每轮100成功/900约满，100个唯一凭证 | [逐轮汇总](performance-reports/batches/20261211T101649.577790Z-ba7926/summary.json) |

共138638次状态查询，20轮全部通过。已从每个samples.json.gz独立重算P99并核对请求数、预约数和唯一凭证数，见[重算校验](performance-reports/accepted-verification.json)。

## 修复内容与边界

1. 原Node入口与Caddy对照使用的Windows默认监听队列不能按字面理解为可排队数千连接。新增自有Go本地入口，在首次监听时使用SOMAXCONN_HINT(4096)，并把状态与业务回源连接池分开为64/32。只监听127.0.0.1，不修改系统注册表、不开放公网。
2. 入口使用50ms公共状态短缓存及并发同请求合并，成功写入后清除缓存；缓存命中也计入IP滑动窗口限流，后台限流修改会同步到入口。现有Node/Python缓存仍在，库存写入始终以数据库事务为准。
3. 单进程Python/Node发生器在本机也出现过明显调度排队。有效验证使用4个发生器但总客户端数量不变。旧单进程模式并未全部达标，不能把这20轮说成“原单进程工具全部通过”。原始计时范围和旧诊断模式均保留。
4. 另有一轮记录约495秒的整体停顿，事件循环也有同量级暂停；原因未确认，该轮仍判失败并保留。还有一批UTF-8/GBK报告读取失败，保留了标准错误，未当作有效通过数据。
5. 这些是Windows本机的开发验收，不能替代正式Linux主机、公网和微信真机测试。

Windows入口源码见edge_proxy/，构建命令python build_edge.py。构建脚本下载并核对固定Go SDK校验和，只修改工作区内私有SDK的Windows监听队列常量；不修改已安装的系统Go。补丁、源码及可执行文件哈希见tools/edge-proxy/build.json，Go许可证同目录。仅运行已编译入口不需要Go工具链。Caddy安装与APP_EDGE=caddy保留为对照方案，不作为最终达标入口。

Windows API依据：[Microsoft listen说明](https://learn.microsoft.com/en-us/windows/win32/api/winsock2/nf-winsock2-listen)。

## 复现

```powershell
$env:APP_EDGE='go'
python build_edge.py
python load_test.py --mixed --workers 4 --rounds 10
python load_test.py --mixed --node --workers 4 --rounds 10
# 旧单进程诊断模式，不隐去其失败
python load_test.py --mixed
```

每个有效轮次均有独立runId，保存JSON、压缩请求级耗时与错误样本、代码哈希和构建信息。批次另存逐轮stdout/stderr及汇总，不覆盖历史批次。后台运行监控中的请求数和服务耗时仅指应用回源，不是入口访问总量或完整客户端延迟。

## 本次全部有效轮次（含失败）

| runId | 发生器/进程 | 入口 | 状态P99（ms） | 总体验收 | 报告 |
| --- | --- | --- | ---: | --- | --- |
| 20261211T091025.649994Z-b0aa71 | python/1 | node | 810.6 | 通过 | [JSON](performance-reports/20261211T091025.649994Z-b0aa71/report.json) |
| 20261211T091125.851879Z-5a77dc | python/1 | node | 1456.43 | 未通过 | [JSON](performance-reports/20261211T091125.851879Z-5a77dc/report.json) |
| 20261211T091723.805417Z-6c0a8d | python/1 | caddy | 1225.43 | 未通过 | [JSON](performance-reports/20261211T091723.805417Z-6c0a8d/report.json) |
| 20261211T091740.408253Z-a2020c | node/1 | caddy | 510.91 | 通过 | [JSON](performance-reports/20261211T091740.408253Z-a2020c/report.json) |
| 20261211T091829.104937Z-c92d29 | python/1 | caddy | 1165.3 | 未通过 | [JSON](performance-reports/20261211T091829.104937Z-c92d29/report.json) |
| 20261211T091958.724834Z-8765ca | node/1 | caddy | 271.52 | 通过 | [JSON](performance-reports/20261211T091958.724834Z-8765ca/report.json) |
| 20261211T092004.233244Z-a3e19d | node/1 | caddy | 265.69 | 通过 | [JSON](performance-reports/20261211T092004.233244Z-a3e19d/report.json) |
| 20261211T092009.523608Z-f6c4bd | node/1 | caddy | 259.56 | 通过 | [JSON](performance-reports/20261211T092009.523608Z-f6c4bd/report.json) |
| 20261211T092105.878660Z-e80c86 | python/4 | caddy | 1602.71 | 未通过 | [JSON](performance-reports/20261211T092105.878660Z-e80c86/report.json) |
| 20261211T092213.365881Z-4cc8ca | python/4 | caddy | 2169.82 | 未通过 | [JSON](performance-reports/20261211T092213.365881Z-4cc8ca/report.json) |
| 20261211T092325.241504Z-b54386 | node/1 | node | 402.7 | 未通过 | [JSON](performance-reports/20261211T092325.241504Z-b54386/report.json) |
| 20261211T093159.359127Z-f28005 | node/1 | caddy | 494985.68 | 未通过 | [JSON](performance-reports/20261211T093159.359127Z-f28005/report.json) |
| 20261211T093206.460931Z-c4717c | node/1 | caddy | 685.09 | 通过 | [JSON](performance-reports/20261211T093206.460931Z-c4717c/report.json) |
| 20261211T093213.554852Z-cd9099 | node/1 | caddy | 680.09 | 通过 | [JSON](performance-reports/20261211T093213.554852Z-cd9099/report.json) |
| 20261211T093220.787826Z-cd2223 | node/1 | caddy | 528.16 | 通过 | [JSON](performance-reports/20261211T093220.787826Z-cd2223/report.json) |
| 20261211T093227.536817Z-e7dcc6 | node/1 | caddy | 659.87 | 通过 | [JSON](performance-reports/20261211T093227.536817Z-e7dcc6/report.json) |
| 20261211T093234.214154Z-9a5fa2 | node/1 | caddy | 484.74 | 通过 | [JSON](performance-reports/20261211T093234.214154Z-9a5fa2/report.json) |
| 20261211T093240.728371Z-88eea9 | node/1 | caddy | 380.83 | 通过 | [JSON](performance-reports/20261211T093240.728371Z-88eea9/report.json) |
| 20261211T093247.581018Z-7d1eed | node/1 | caddy | 572.3 | 通过 | [JSON](performance-reports/20261211T093247.581018Z-7d1eed/report.json) |
| 20261211T093254.751967Z-916f09 | node/1 | caddy | 547.95 | 通过 | [JSON](performance-reports/20261211T093254.751967Z-916f09/report.json) |
| 20261211T093302.316854Z-b3b679 | node/1 | caddy | 681.49 | 通过 | [JSON](performance-reports/20261211T093302.316854Z-b3b679/report.json) |
| 20261211T093347.118289Z-904dc0 | node/1 | caddy | 796.41 | 通过 | [JSON](performance-reports/20261211T093347.118289Z-904dc0/report.json) |
| 20261211T093353.777984Z-59a3de | node/1 | caddy | 400.83 | 通过 | [JSON](performance-reports/20261211T093353.777984Z-59a3de/report.json) |
| 20261211T093400.415068Z-de53cc | node/1 | caddy | 311.93 | 通过 | [JSON](performance-reports/20261211T093400.415068Z-de53cc/report.json) |
| 20261211T093406.394974Z-c064af | node/1 | caddy | 733.02 | 通过 | [JSON](performance-reports/20261211T093406.394974Z-c064af/report.json) |
| 20261211T093412.983428Z-33d141 | node/1 | caddy | 401.68 | 通过 | [JSON](performance-reports/20261211T093412.983428Z-33d141/report.json) |
| 20261211T093419.899379Z-715935 | node/1 | caddy | 731 | 通过 | [JSON](performance-reports/20261211T093419.899379Z-715935/report.json) |
| 20261211T093426.145588Z-351093 | node/1 | caddy | 737.3 | 通过 | [JSON](performance-reports/20261211T093426.145588Z-351093/report.json) |
| 20261211T093433.612114Z-126851 | node/1 | caddy | 767.22 | 通过 | [JSON](performance-reports/20261211T093433.612114Z-126851/report.json) |
| 20261211T093440.211004Z-85e9f0 | node/1 | caddy | 718.09 | 通过 | [JSON](performance-reports/20261211T093440.211004Z-85e9f0/report.json) |
| 20261211T093446.797112Z-ca5b9a | node/1 | caddy | 353.97 | 通过 | [JSON](performance-reports/20261211T093446.797112Z-ca5b9a/report.json) |
| 20261211T094145.795063Z-f57238 | node/1 | caddy | 314.09 | 通过 | [JSON](performance-reports/20261211T094145.795063Z-f57238/report.json) |
| 20261211T094151.546337Z-0db24c | node/1 | caddy | 335.72 | 通过 | [JSON](performance-reports/20261211T094151.546337Z-0db24c/report.json) |
| 20261211T094157.339174Z-1b66c1 | node/1 | caddy | 395.94 | 未通过 | [JSON](performance-reports/20261211T094157.339174Z-1b66c1/report.json) |
| 20261211T094203.365548Z-fd3c63 | node/1 | caddy | 302.61 | 通过 | [JSON](performance-reports/20261211T094203.365548Z-fd3c63/report.json) |
| 20261211T094208.760770Z-78c33e | node/1 | caddy | 278.84 | 通过 | [JSON](performance-reports/20261211T094208.760770Z-78c33e/report.json) |
| 20261211T094213.871535Z-c66edb | node/1 | caddy | 256.15 | 通过 | [JSON](performance-reports/20261211T094213.871535Z-c66edb/report.json) |
| 20261211T094219.319603Z-2c363c | node/1 | caddy | 297.12 | 通过 | [JSON](performance-reports/20261211T094219.319603Z-2c363c/report.json) |
| 20261211T094224.860170Z-fe31f9 | node/1 | caddy | 266.45 | 通过 | [JSON](performance-reports/20261211T094224.860170Z-fe31f9/report.json) |
| 20261211T094230.318327Z-d82783 | node/1 | caddy | 274.43 | 未通过 | [JSON](performance-reports/20261211T094230.318327Z-d82783/report.json) |
| 20261211T094236.134624Z-dfbbb7 | node/1 | caddy | 309.64 | 通过 | [JSON](performance-reports/20261211T094236.134624Z-dfbbb7/report.json) |
| 20261211T095427.752574Z-5e045e | python/1 | go | 695.97 | 通过 | [JSON](performance-reports/20261211T095427.752574Z-5e045e/report.json) |
| 20261211T095531.618587Z-acc859 | python/1 | go | 1046.12 | 未通过 | [JSON](performance-reports/20261211T095531.618587Z-acc859/report.json) |
| 20261211T095539.033072Z-0d2dee | python/1 | go | 1354.93 | 未通过 | [JSON](performance-reports/20261211T095539.033072Z-0d2dee/report.json) |
| 20261211T095546.603684Z-d05ca4 | python/1 | go | 1503.62 | 未通过 | [JSON](performance-reports/20261211T095546.603684Z-d05ca4/report.json) |
| 20261211T095554.519491Z-3e33cc | python/1 | go | 1061.31 | 未通过 | [JSON](performance-reports/20261211T095554.519491Z-3e33cc/report.json) |
| 20261211T095602.427351Z-7be23f | python/1 | go | 1154.44 | 未通过 | [JSON](performance-reports/20261211T095602.427351Z-7be23f/report.json) |
| 20261211T095609.251180Z-c4e4bd | python/1 | go | 816.56 | 通过 | [JSON](performance-reports/20261211T095609.251180Z-c4e4bd/report.json) |
| 20261211T095616.090788Z-c166f5 | python/1 | go | 1023.37 | 未通过 | [JSON](performance-reports/20261211T095616.090788Z-c166f5/report.json) |
| 20261211T095622.777511Z-029e95 | python/1 | go | 983.12 | 通过 | [JSON](performance-reports/20261211T095622.777511Z-029e95/report.json) |
| 20261211T095628.540687Z-a8b4d6 | python/1 | go | 600.69 | 通过 | [JSON](performance-reports/20261211T095628.540687Z-a8b4d6/report.json) |
| 20261211T095634.376923Z-9b8e6a | python/1 | go | 564.64 | 通过 | [JSON](performance-reports/20261211T095634.376923Z-9b8e6a/report.json) |
| 20261211T100042.558857Z-ee07ef | python/1 | go | 586.79 | 通过 | [JSON](performance-reports/20261211T100042.558857Z-ee07ef/report.json) |
| 20261211T100104.452116Z-10b79d | python/1 | go | 1023.59 | 未通过 | [JSON](performance-reports/20261211T100104.452116Z-10b79d/report.json) |
| 20261211T100110.507714Z-9178b6 | python/1 | go | 699.96 | 通过 | [JSON](performance-reports/20261211T100110.507714Z-9178b6/report.json) |
| 20261211T100116.731505Z-b5d55c | python/1 | go | 820.02 | 通过 | [JSON](performance-reports/20261211T100116.731505Z-b5d55c/report.json) |
| 20261211T100123.271927Z-c3200e | python/1 | go | 862.64 | 通过 | [JSON](performance-reports/20261211T100123.271927Z-c3200e/report.json) |
| 20261211T100128.807796Z-654c05 | python/1 | go | 460.97 | 通过 | [JSON](performance-reports/20261211T100128.807796Z-654c05/report.json) |
| 20261211T100134.672657Z-1d2da3 | python/1 | go | 501.22 | 通过 | [JSON](performance-reports/20261211T100134.672657Z-1d2da3/report.json) |
| 20261211T100140.283554Z-f61260 | python/1 | go | 644.29 | 通过 | [JSON](performance-reports/20261211T100140.283554Z-f61260/report.json) |
| 20261211T100145.900750Z-0ca1dd | python/1 | go | 493.35 | 通过 | [JSON](performance-reports/20261211T100145.900750Z-0ca1dd/report.json) |
| 20261211T100151.909897Z-9bfb5b | python/1 | go | 553.99 | 通过 | [JSON](performance-reports/20261211T100151.909897Z-9bfb5b/report.json) |
| 20261211T100157.727569Z-b38936 | python/1 | go | 716.4 | 通过 | [JSON](performance-reports/20261211T100157.727569Z-b38936/report.json) |
| 20261211T100714.795785Z-673814 | python/1 | go | 1056.3 | 未通过 | [JSON](performance-reports/20261211T100714.795785Z-673814/report.json) |
| 20261211T100722.260998Z-69a270 | python/1 | go | 842.47 | 通过 | [JSON](performance-reports/20261211T100722.260998Z-69a270/report.json) |
| 20261211T100729.554468Z-3df519 | python/1 | go | 1051.25 | 未通过 | [JSON](performance-reports/20261211T100729.554468Z-3df519/report.json) |
| 20261211T100736.498432Z-65231b | python/1 | go | 838.58 | 通过 | [JSON](performance-reports/20261211T100736.498432Z-65231b/report.json) |
| 20261211T100743.583807Z-6d3f3a | python/1 | go | 822.14 | 通过 | [JSON](performance-reports/20261211T100743.583807Z-6d3f3a/report.json) |
| 20261211T100751.361189Z-5cd296 | python/1 | go | 1335.19 | 未通过 | [JSON](performance-reports/20261211T100751.361189Z-5cd296/report.json) |
| 20261211T100759.508133Z-4927ae | python/1 | go | 1500.38 | 未通过 | [JSON](performance-reports/20261211T100759.508133Z-4927ae/report.json) |
| 20261211T100807.285264Z-b71519 | python/1 | go | 1463.26 | 未通过 | [JSON](performance-reports/20261211T100807.285264Z-b71519/report.json) |
| 20261211T100814.670204Z-2f158a | python/1 | go | 1268.88 | 未通过 | [JSON](performance-reports/20261211T100814.670204Z-2f158a/report.json) |
| 20261211T100821.354358Z-439ba5 | python/1 | go | 889.06 | 通过 | [JSON](performance-reports/20261211T100821.354358Z-439ba5/report.json) |
| 20261211T100928.663185Z-8caec4 | python/1 | go | 1386.81 | 未通过 | [JSON](performance-reports/20261211T100928.663185Z-8caec4/report.json) |
| 20261211T101030.475184Z-e426be | python/4 | go | 298.33 | 通过 | [JSON](performance-reports/20261211T101030.475184Z-e426be/report.json) |
| 20261211T101141.987165Z-d8a862 | python/4 | go | 264.4 | 通过 | [JSON](performance-reports/20261211T101141.987165Z-d8a862/report.json) |
| 20261211T101148.928191Z-774341 | python/4 | go | 301.89 | 通过 | [JSON](performance-reports/20261211T101148.928191Z-774341/report.json) |
| 20261211T101156.647282Z-d8a9d3 | python/4 | go | 362.55 | 通过 | [JSON](performance-reports/20261211T101156.647282Z-d8a9d3/report.json) |
| 20261211T101202.951431Z-abbfbb | python/4 | go | 257.86 | 通过 | [JSON](performance-reports/20261211T101202.951431Z-abbfbb/report.json) |
| 20261211T101208.799788Z-1a7fc6 | python/4 | go | 346.83 | 通过 | [JSON](performance-reports/20261211T101208.799788Z-1a7fc6/report.json) |
| 20261211T101214.559902Z-d53649 | python/4 | go | 238.13 | 通过 | [JSON](performance-reports/20261211T101214.559902Z-d53649/report.json) |
| 20261211T101220.319664Z-fe3454 | python/4 | go | 160.19 | 通过 | [JSON](performance-reports/20261211T101220.319664Z-fe3454/report.json) |
| 20261211T101226.225748Z-053e9a | python/4 | go | 373.23 | 通过 | [JSON](performance-reports/20261211T101226.225748Z-053e9a/report.json) |
| 20261211T101232.323954Z-0a058d | python/4 | go | 266.07 | 通过 | [JSON](performance-reports/20261211T101232.323954Z-0a058d/report.json) |
| 20261211T101238.466528Z-0ce427 | python/4 | go | 299.76 | 通过 | [JSON](performance-reports/20261211T101238.466528Z-0ce427/report.json) |
| 20261211T101244.629117Z-d76a22 | node/1 | go | 439.1 | 通过 | [JSON](performance-reports/20261211T101244.629117Z-d76a22/report.json) |
| 20261211T101250.113690Z-0032c1 | node/1 | go | 321.99 | 通过 | [JSON](performance-reports/20261211T101250.113690Z-0032c1/report.json) |
| 20261211T101256.204055Z-949ac8 | node/1 | go | 1045.99 | 未通过 | [JSON](performance-reports/20261211T101256.204055Z-949ac8/report.json) |
| 20261211T101302.034581Z-40011f | node/1 | go | 326.64 | 通过 | [JSON](performance-reports/20261211T101302.034581Z-40011f/report.json) |
| 20261211T101307.581984Z-994eca | node/1 | go | 432.38 | 通过 | [JSON](performance-reports/20261211T101307.581984Z-994eca/report.json) |
| 20261211T101313.531934Z-bb9cd7 | node/1 | go | 488.22 | 通过 | [JSON](performance-reports/20261211T101313.531934Z-bb9cd7/report.json) |
| 20261211T101319.288492Z-822161 | node/1 | go | 293.96 | 通过 | [JSON](performance-reports/20261211T101319.288492Z-822161/report.json) |
| 20261211T101325.242015Z-39082a | node/1 | go | 358.02 | 通过 | [JSON](performance-reports/20261211T101325.242015Z-39082a/report.json) |
| 20261211T101331.357360Z-e206c0 | node/1 | go | 469.9 | 通过 | [JSON](performance-reports/20261211T101331.357360Z-e206c0/report.json) |
| 20261211T101337.423529Z-f06ff9 | node/1 | go | 517.22 | 通过 | [JSON](performance-reports/20261211T101337.423529Z-f06ff9/report.json) |
| 20261211T101655.744952Z-7cb74d | node/4 | go | 170.02 | 通过 | [JSON](performance-reports/20261211T101655.744952Z-7cb74d/report.json) |
| 20261211T101701.392491Z-a556e3 | node/4 | go | 179.58 | 通过 | [JSON](performance-reports/20261211T101701.392491Z-a556e3/report.json) |
| 20261211T101707.298637Z-3e73ce | node/4 | go | 201.09 | 通过 | [JSON](performance-reports/20261211T101707.298637Z-3e73ce/report.json) |
| 20261211T101712.751831Z-f0b05f | node/4 | go | 215.31 | 通过 | [JSON](performance-reports/20261211T101712.751831Z-f0b05f/report.json) |
| 20261211T101718.332795Z-7d8725 | node/4 | go | 214.09 | 通过 | [JSON](performance-reports/20261211T101718.332795Z-7d8725/report.json) |
| 20261211T101724.112080Z-5b421c | node/4 | go | 226.11 | 通过 | [JSON](performance-reports/20261211T101724.112080Z-5b421c/report.json) |
| 20261211T101730.086760Z-6fcf70 | node/4 | go | 227.78 | 通过 | [JSON](performance-reports/20261211T101730.086760Z-6fcf70/report.json) |
| 20261211T101736.257352Z-7d9a30 | node/4 | go | 189.24 | 通过 | [JSON](performance-reports/20261211T101736.257352Z-7d9a30/report.json) |
| 20261211T101741.806627Z-202cc6 | node/4 | go | 233.95 | 通过 | [JSON](performance-reports/20261211T101741.806627Z-202cc6/report.json) |
| 20261211T101747.829735Z-0c63e3 | node/4 | go | 248.67 | 通过 | [JSON](performance-reports/20261211T101747.829735Z-0c63e3/report.json) |

## 包含执行/编码失败的全部批次

| 批次 | 发生器 | 完成轮数 | HTTP/库存全部正确 | P99全部达标 |
| --- | --- | ---: | --- | --- |
| [20261211T091915.792042Z-b8e3aa](performance-reports/batches/20261211T091915.792042Z-b8e3aa/summary.json) | node / 见逐轮 | 10 | False | False |
| [20261211T092339.052431Z-6673a2](performance-reports/batches/20261211T092339.052431Z-6673a2/summary.json) | node / 见逐轮 | 10 | False | False |
| [20261211T093340.181407Z-4bbb22](performance-reports/batches/20261211T093340.181407Z-4bbb22/summary.json) | node / 见逐轮 | 10 | True | True |
| [20261211T094140.312066Z-054545](performance-reports/batches/20261211T094140.312066Z-054545/summary.json) | node / 见逐轮 | 10 | False | True |
| [20261211T095524.777112Z-466118](performance-reports/batches/20261211T095524.777112Z-466118/summary.json) | python / 见逐轮 | 10 | True | False |
| [20261211T100058.374525Z-f4bb30](performance-reports/batches/20261211T100058.374525Z-f4bb30/summary.json) | python / 见逐轮 | 10 | True | False |
| [20261211T100705.150986Z-47dfb2](performance-reports/batches/20261211T100705.150986Z-47dfb2/summary.json) | python / 见逐轮 | 10 | True | False |
| [20261211T101135.452575Z-e52ca1](performance-reports/batches/20261211T101135.452575Z-e52ca1/summary.json) | python / 4 | 10 | True | True |
| [20261211T101239.223724Z-b5ac9b](performance-reports/batches/20261211T101239.223724Z-b5ac9b/summary.json) | node / 1 | 10 | True | False |
| [20261211T101649.577790Z-ba7926](performance-reports/batches/20261211T101649.577790Z-ba7926/summary.json) | node / 4 | 10 | True | True |
