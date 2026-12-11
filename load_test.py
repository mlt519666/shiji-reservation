"""1000 asynchronous clients, one release gate, isolated database."""
import asyncio, json, time, tempfile, subprocess, sys, os, gzip, uuid
from datetime import datetime, timezone
from pathlib import Path
import server

async def run(base_port, mixed=False, clients=1000, user_offset=0, coordination=None):
    gate=asyncio.Event()
    ready=asyncio.Queue()
    async def client(i):
        try:
            reader,writer=await asyncio.wait_for(asyncio.open_connection('127.0.0.1',base_port),30)
            ready.put_nowait(True)
            await gate.wait()
            start=time.perf_counter()
            body=json.dumps({'session':1,'user':'load-'+str(user_offset+i)}).encode()
            writer.write(b'POST /api/reserve HTTP/1.0\r\nHost: localhost\r\nContent-Type: application/json\r\nContent-Length: '+str(len(body)).encode()+b'\r\n\r\n'+body)
            await writer.drain()
            response=await asyncio.wait_for(reader.read(),60)
            elapsed=(time.perf_counter()-start)*1000
            writer.close();await writer.wait_closed()
            head,body=response.split(b'\r\n\r\n',1)
            return {'status':int(head.split()[1]),'ms':elapsed,'body':json.loads(body)}
        except Exception as error:
            if not gate.is_set():ready.put_nowait(False)
            return {'status':0,'error':str(error),'ms':0}
    status_results=[]
    stop_polling=asyncio.Event()
    loop_lags=[]
    async def monitor_loop():
        while not stop_polling.is_set():
            expected=time.perf_counter()+.01
            await asyncio.sleep(.01)
            loop_lags.append(max(0,(time.perf_counter()-expected)*1000))
    loop_monitor=asyncio.create_task(monitor_loop())
    async def poller():
        while not stop_polling.is_set():
            start=time.perf_counter()
            status=0
            connected=None
            failure=None
            try:
                reader,writer=await asyncio.wait_for(asyncio.open_connection('127.0.0.1',base_port),30)
                connected=time.perf_counter()
                writer.write(b'GET /api/status?session=1 HTTP/1.0\r\nHost: localhost\r\n\r\n')
                await writer.drain()
                response=await asyncio.wait_for(reader.read(),60)
                status=int(response.split()[1])
                writer.close();await writer.wait_closed()
            except Exception as error: failure=repr(error)
            status_results.append({'status':status,'ms':(time.perf_counter()-start)*1000,'error':failure,'connectMs':(connected-start)*1000 if connected else 0,'responseMs':(time.perf_counter()-connected)*1000 if connected else 0})
            await asyncio.sleep(max(0,.5-(time.perf_counter()-start)))
    pollers=[asyncio.create_task(poller()) for _ in range(clients)] if mixed else []
    if mixed: await asyncio.sleep(1)
    tasks=[asyncio.create_task(client(i)) for i in range(clients)]
    connections=[await ready.get() for _ in range(clients)]
    if coordination:
        coordination['events'].put(('ready',sum(connections)))
        await asyncio.to_thread(coordination['release'].wait)
    gate.set()
    results=await asyncio.gather(*tasks)
    if coordination:
        coordination['events'].put(('done',clients))
        await asyncio.to_thread(coordination['finish'].wait)
    if mixed: await asyncio.sleep(1)
    stop_polling.set()
    await asyncio.gather(*pollers)
    await loop_monitor
    statuses={str(status):sum(r['status']==status for r in results) for status in {r['status'] for r in results}}
    latencies=sorted(r['ms'] for r in results if r['status'])
    success=[r['body'] for r in results if r['status']==200]
    report={'clients':clients,'connectionsReady':sum(connections),'release':'all connected clients released by one event','statuses':statuses,'uniqueCodes':len({b['code'] for b in success}),'latencyMs':{'p50':round(latencies[len(latencies)//2],2),'p95':round(latencies[int(len(latencies)*.95)-1],2),'p99':round(latencies[int(len(latencies)*.99)-1],2),'max':round(max(latencies),2)}}
    report['generatorLoopLagMs']={'p99':round(sorted(loop_lags)[max(0,int(len(loop_lags)*.99)-1)],2),'max':round(max(loop_lags),2)}
    report['pythonIO']='asyncio-streams'
    if mixed:
        values=sorted(r['ms'] for r in status_results)
        report['polling']={'clients':clients,'intervalMs':500,'requests':len(values),'statuses':{str(code):sum(r['status']==code for r in status_results) for code in {r['status'] for r in status_results}},'p99Ms':round(values[int(len(values)*.99)-1],2),'maxMs':round(max(values),2),'connectP99Ms':round(sorted(r['connectMs'] for r in status_results)[int(len(values)*.99)-1],2),'responseP99Ms':round(sorted(r['responseMs'] for r in status_results)[int(len(values)*.99)-1],2)}
    report['_samples']={'status':status_results,'reservations':results,'loopLag':loop_lags}
    return report

def generator_worker(port,mixed,clients,offset,coordination,reports):
    if os.name=='nt' and os.environ.get('LOAD_SELECTOR')=='1':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    coordination['events'].put(('boot',offset))
    coordination['start'].wait()
    try:reports.put(asyncio.run(run(port,mixed,clients,offset,coordination)))
    except BaseException as error:reports.put({'error':repr(error)})

def run_distributed(port,mixed,count):
    import multiprocessing
    ctx=multiprocessing.get_context('spawn')
    coordination={'events':ctx.Queue(),'start':ctx.Event(),'release':ctx.Event(),'finish':ctx.Event()}
    reports=ctx.Queue();workers=[]
    offset=0
    for index in range(count):
        clients=1000//count+(index<1000%count)
        process=ctx.Process(target=generator_worker,args=(port,mixed,clients,offset,coordination,reports))
        process.start();workers.append(process);offset+=clients
    try:
        for phase,event in [('boot','start'),('ready','release'),('done','finish')]:
            for _ in workers:
                received=coordination['events'].get(timeout=90)
                if received[0]!=phase:raise RuntimeError('Load barrier mismatch: '+repr(received))
            coordination[event].set()
        parts=[reports.get(timeout=90) for _ in workers]
        if any('error' in part for part in parts):raise RuntimeError(repr(parts))
        samples={key:[row for part in parts for row in part['_samples'][key]] for key in ['status','reservations','loopLag']}
        reservations=samples['reservations'];polling=samples['status']
        def p99(values):
            values=sorted(values);return round(values[max(0,int(len(values)*.99)-1)],2)
        times=sorted(row['ms'] for row in reservations if row['status'])
        result={'clients':1000,'connectionsReady':sum(part['connectionsReady'] for part in parts),'release':'all 1000 connected clients released by one shared multiprocessing event','generators':count,'pythonIO':'asyncio-streams',
            'statuses':{str(status):sum(row['status']==status for row in reservations) for status in {row['status'] for row in reservations}},
            'uniqueCodes':len({row['body']['code'] for row in reservations if row['status']==200}),
            'latencyMs':{'p50':times[len(times)//2],'p95':times[int(len(times)*.95)-1],'p99':p99(times),'max':max(times)},
            'generatorLoopLagMs':{'p99':p99(samples['loopLag']),'max':max(samples['loopLag'])},'_samples':samples}
        if mixed:result['polling']={'clients':1000,'intervalMs':500,'requests':len(polling),'statuses':{str(status):sum(row['status']==status for row in polling) for status in {row['status'] for row in polling}},'p99Ms':p99([row['ms'] for row in polling]),'maxMs':max(row['ms'] for row in polling),'connectP99Ms':p99([row['connectMs'] for row in polling]),'responseP99Ms':p99([row['responseMs'] for row in polling])}
        return result
    finally:
        for key in ['start','release','finish']:coordination[key].set()
        for process in workers:
            process.join(timeout=5)
            if process.is_alive():process.terminate();process.join(timeout=5)
        reports.close();reports.join_thread();coordination['events'].close();coordination['events'].join_thread()

def main():
    mixed="--mixed" in __import__("sys").argv
    with tempfile.TemporaryDirectory() as folder:
        server.DB=folder+'/load.db';server.BACKUP_DIR=Path(folder)/'backups';server.initialize()
        with server.connect() as db:db.execute('UPDATE sessions SET starts=0,capacity=100 WHERE id=1')
        server.close_database()
        env=dict(os.environ,APP_DB=server.DB,BACKUP_DIR=str(server.BACKUP_DIR),ADMIN_TOKEN='load-test',PYTHONIOENCODING='utf-8')
        command="import server; server.initialize(); http=server.AppServer(('127.0.0.1',0),server.Handler); print(http.server_port,flush=True); http.serve_forever()"
        process=subprocess.Popen([sys.executable,'-c',command],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        line=process.stdout.readline().strip()
        if not line:
            error=process.stderr.read()
            process.wait()
            process.stdout.close();process.stderr.close()
            raise RuntimeError('Test server failed to start: '+error)
        port=int(line)
        try:
            node_client='--node' in sys.argv
            workers=int(sys.argv[sys.argv.index('--workers')+1]) if '--workers' in sys.argv else 1
            if not 1<=workers<=8:raise ValueError('workers must be 1..8')
            if node_client:
                command=['node','load_test_node_cluster.js',str(port),str(workers)] if workers>1 else ['node','load_test_node.js',str(port)]
                output=subprocess.check_output(command+(['--mixed'] if mixed else []),text=True,encoding='utf-8',timeout=180)
                report=json.loads(output)
            elif workers>1:report=run_distributed(port,mixed,workers)
            else: report=asyncio.run(run(port,mixed))
            samples=report.pop('_samples',None)
            import urllib.request
            request=urllib.request.Request('http://127.0.0.1:'+str(port)+'/api/health',headers={'Authorization':'Bearer load-test'})
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request,timeout=10) as response:
                report['serverHttpSample']=json.load(response).get('http')
            report.setdefault('generators',1)
            report['pythonSelector']=os.name=='nt' and os.environ.get('LOAD_SELECTOR')=='1' and not node_client and workers>1
            with server.connect() as db:
                report['databaseBookings']=db.execute('SELECT count(*) FROM bookings').fetchone()[0]
                report['databaseUniqueCodes']=db.execute('SELECT count(DISTINCT code) FROM bookings').fetchone()[0]
            report['passed']=report['statuses']=={'200':100,'409':900} and report['databaseBookings']==100 and report['uniqueCodes']==100
            report['environment']=sys.platform+' localhost; load generator and service in separate processes'
            output_name=('node-' if node_client else '')+('mixed-load-test-report.json' if mixed else 'load-test-report.json')
            Path(output_name).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
            if mixed:
                report['passed']=report['passed'] and set(report['polling']['statuses'])=={'200'}
                report['pollingLatencyTargetMs']=1000
                report['pollingLatencyTargetMet']=report['polling']['p99Ms']<=1000
                report['allAcceptanceChecksPassed']=report['passed'] and report['pollingLatencyTargetMet']
                Path(output_name).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
            report['runId']=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')+'-'+uuid.uuid4().hex[:6]
            report['recordedAt']=datetime.now(timezone.utc).isoformat()
            report['generator']='node' if node_client else 'python'
            report['sourceHashes']={name:__import__('hashlib').sha256(Path(name).read_bytes()).hexdigest() for name in ['server.py','gateway.js','edge.js','audit_exports.py','admin_controls.py','customer_auth.py','wechat.py','reminders.py','sms.py','alerts.py','points.py','mall.py','load_test.py','load_test_node.js','load_test_node_cluster.js']}
            if report.get('serverHttpSample',{}).get('edge')=='caddy':report['edgeRuntime']=json.loads(Path('tools/caddy/release.json').read_text(encoding='utf-8'))
            if report.get('serverHttpSample',{}).get('edge')=='go':report['edgeRuntime']=json.loads(Path('tools/edge-proxy/build.json').read_text(encoding='utf-8'))
            archive=Path('performance-reports')/report['runId'];archive.mkdir(parents=True)
            if samples:
                with gzip.open(archive/'samples.json.gz','wt',encoding='utf-8') as file:json.dump(samples,file,ensure_ascii=False)
            (archive/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
            Path(output_name).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
            print(json.dumps(report,ensure_ascii=False,indent=2))
            if not report['passed'] or (mixed and not report['pollingLatencyTargetMet']):raise SystemExit(1)
        finally:
            process.terminate();process.wait(timeout=10)
            process.stdout.close();process.stderr.close()
            server.close_database()
def run_rounds(count):
    node_client='--node' in sys.argv
    worker_args=['--workers',sys.argv[sys.argv.index('--workers')+1]] if '--workers' in sys.argv else []
    batch=Path('performance-reports')/'batches'/(datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')+'-'+uuid.uuid4().hex[:6])
    batch.mkdir(parents=True)
    reports=[]
    for index in range(count):
        result=subprocess.run([sys.executable,__file__,'--mixed']+(['--node'] if node_client else [])+worker_args,capture_output=True,text=True,encoding='utf-8',env=dict(os.environ,PYTHONIOENCODING='utf-8'),timeout=180)
        (batch/('round-'+str(index+1)+'.stdout.txt')).write_text(result.stdout,encoding='utf-8')
        (batch/('round-'+str(index+1)+'.stderr.txt')).write_text(result.stderr,encoding='utf-8')
        try:report=json.loads(result.stdout)
        except ValueError:report={'passed':False,'pollingLatencyTargetMet':False,'executionError':result.stderr}
        report['round']=index+1
        report['exitCode']=result.returncode
        reports.append(report)
        summary={'rounds':count,'completed':len(reports),'generator':'node' if node_client else 'python','generatorProcesses':int(sys.argv[sys.argv.index('--workers')+1]) if '--workers' in sys.argv else 1,'reports':reports,
            'allCorrect':all(r['passed'] for r in reports),
            'allPollingP99Under1s':all(r['pollingLatencyTargetMet'] for r in reports),
            'worstPollingP99Ms':max((r.get('polling',{}).get('p99Ms',0) for r in reports),default=0)}
        (batch/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
        Path('performance-latest-batch.json').write_text(json.dumps({'summary':str(batch/'summary.json'),**{k:v for k,v in summary.items() if k!='reports'}},ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({'round':index+1,'runId':report.get('runId'),'pollingP99Ms':report.get('polling',{}).get('p99Ms'),'correct':report['passed'],'targetMet':report['pollingLatencyTargetMet']}),flush=True)
    if not summary['allCorrect'] or not summary['allPollingP99Under1s']:
        raise SystemExit(1)


if __name__=='__main__':
    if '--rounds' in sys.argv:
        rounds=int(sys.argv[sys.argv.index('--rounds')+1])
        if not 1<=rounds<=30:raise ValueError('rounds must be between 1 and 30')
        run_rounds(rounds)
    else:main()
