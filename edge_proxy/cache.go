package main

import (
    "fmt"
    "io"
    "net"
    "net/http"
    "net/url"
    "strconv"
    "sync"
    "time"
)

type statusValue struct {code int;body []byte;retry string;expires time.Time}
type statusFlight struct {done chan struct{};value statusValue}
type readBucket struct {times []int64;head int;last int64}
type statusCache struct {
    mutex sync.Mutex
    values map[string]statusValue
    flights map[string]*statusFlight
    buckets map[string]*readBucket
    generation uint64
    limit int
    window int64
    target *url.URL
    client *http.Client
}

func newStatusCache(target *url.URL) *statusCache {
    return &statusCache{values:make(map[string]statusValue),flights:make(map[string]*statusFlight),buckets:make(map[string]*readBucket),limit:30000,window:10000,target:target,
        client:&http.Client{Timeout:5*time.Second,Transport:&http.Transport{Proxy:nil,MaxConnsPerHost:64,MaxIdleConnsPerHost:64,IdleConnTimeout:time.Minute,DisableCompression:true}}}
}

func (cache *statusCache) policy(header http.Header) {
    limit,err1:=strconv.Atoi(header.Get("X-Edge-Read-Limit"))
    seconds,err2:=strconv.Atoi(header.Get("X-Edge-Read-Window"))
    if err1==nil && err2==nil && limit>0 && seconds>0 {
        cache.mutex.Lock();cache.limit=limit;cache.window=int64(seconds)*1000;cache.mutex.Unlock()
    }
    header.Del("X-Edge-Read-Limit");header.Del("X-Edge-Read-Window")
}

func (cache *statusCache) invalidate() {
    cache.mutex.Lock();cache.generation++;cache.values=make(map[string]statusValue);cache.mutex.Unlock()
}

func (cache *statusCache) retry(ip string) int {
    now:=time.Now().UnixMilli()
    cache.mutex.Lock();defer cache.mutex.Unlock()
    bucket:=cache.buckets[ip]
    if bucket==nil {
        if len(cache.buckets)>=4096 {for key,value:=range cache.buckets {if now-value.last>60000 {delete(cache.buckets,key)}}}
        if len(cache.buckets)>=4096 {return 1}
        bucket=&readBucket{};cache.buckets[ip]=bucket
    }
    for bucket.head<len(bucket.times) && now-bucket.times[bucket.head]>=cache.window {bucket.head++}
    if bucket.head>4096 {bucket.times=append([]int64(nil),bucket.times[bucket.head:]...);bucket.head=0}
    bucket.last=now
    if len(bucket.times)-bucket.head>=cache.limit {return int((cache.window-(now-bucket.times[bucket.head])+999)/1000)}
    bucket.times=append(bucket.times,now);return 0
}

func (cache *statusCache) serve(writer http.ResponseWriter,request *http.Request) {
    key:=request.URL.RequestURI()
    cache.mutex.Lock()
    if value,found:=cache.values[key];found && time.Now().Before(value.expires) {cache.mutex.Unlock();writeStatus(writer,value);return}
    if flight,found:=cache.flights[key];found {
        cache.mutex.Unlock()
        select {case <-flight.done:writeStatus(writer,flight.value);case <-request.Context().Done():}
        return
    }
    if len(cache.flights)>=1024 {cache.mutex.Unlock();writeStatus(writer,statusValue{code:503,body:[]byte(`{"error":"Status queue busy"}`)});return}
    flight:=&statusFlight{done:make(chan struct{})};cache.flights[key]=flight;generation:=cache.generation
    cache.mutex.Unlock()
    // The shared read has its own timeout so one disconnected browser cannot
    // cancel the response used by the other waiting browsers.
    upstream,_:=http.NewRequest(http.MethodGet,cache.target.String()+key,nil)
    host,_,_:=net.SplitHostPort(request.RemoteAddr);upstream.Header.Set("X-Real-IP",host)
    response,err:=cache.client.Do(upstream)
    value:=statusValue{code:503,body:[]byte(`{"error":"Status upstream unavailable"}`)}
    if err==nil {
        cache.policy(response.Header)
        body,readErr:=io.ReadAll(io.LimitReader(response.Body,65537));_ = response.Body.Close()
        if readErr==nil && len(body)<=65536 {value=statusValue{code:response.StatusCode,body:body,retry:response.Header.Get("Retry-After"),expires:time.Now().Add(50*time.Millisecond)}}
    }
    cache.mutex.Lock()
    flight.value=value
    if value.code==200 && generation==cache.generation {
        if len(cache.values)>=1024 {for old:=range cache.values {delete(cache.values,old);break}}
        cache.values[key]=value
    }
    delete(cache.flights,key);close(flight.done);cache.mutex.Unlock()
    writeStatus(writer,value)
}

func writeStatus(writer http.ResponseWriter,value statusValue) {
    writer.Header().Set("Content-Type","application/json; charset=utf-8")
    writer.Header().Set("Cache-Control","no-store")
    writer.Header().Set("Content-Length",strconv.Itoa(len(value.body)))
    if value.retry!="" {writer.Header().Set("Retry-After",value.retry)}
    writer.WriteHeader(value.code);_,_=writer.Write(value.body)
}

func limitedStatus(writer http.ResponseWriter,retry int) {
    writeStatus(writer,statusValue{code:429,retry:strconv.Itoa(retry),body:[]byte(fmt.Sprintf(`{"error":"操作过于频繁，请稍后重试","retryAfter":%d}`,retry))})
}
