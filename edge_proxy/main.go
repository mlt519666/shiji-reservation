// Local HTTP ingress. Business logic remains in the Node/Python services.
package main

import (
    "context"
    "flag"
    "fmt"
    "io"
    "log"
    "net"
    "net/http"
    "net/http/httputil"
    "net/url"
    "os"
    "time"
)

func proxy(target *url.URL, connections int, cache *statusCache) *httputil.ReverseProxy {
    result := httputil.NewSingleHostReverseProxy(target)
    director := result.Director
    result.Director = func(request *http.Request) {
        director(request)
        host, _, _ := net.SplitHostPort(request.RemoteAddr)
        request.Header.Set("X-Real-IP", host)
        request.Header.Del("X-Gateway-Key")
        request.Header.Del("X-Client-IP")
    }
    result.Transport = &http.Transport{
        Proxy: nil,
        DialContext: (&net.Dialer{Timeout:5*time.Second,KeepAlive:30*time.Second}).DialContext,
        MaxConnsPerHost:connections,MaxIdleConnsPerHost:connections,
        MaxIdleConns:connections,IdleConnTimeout:60*time.Second,
        ResponseHeaderTimeout:30*time.Second,DisableCompression:true,
    }
    result.ModifyResponse=func(response *http.Response) error {
        cache.policy(response.Header)
        if response.Request.Method==http.MethodPost && response.StatusCode>=200 && response.StatusCode<300 {cache.invalidate()}
        return nil
    }
    result.ErrorHandler = func(writer http.ResponseWriter, request *http.Request, err error) {
        writer.Header().Set("Content-Type","application/json; charset=utf-8")
        writer.WriteHeader(http.StatusServiceUnavailable)
        _, _ = io.WriteString(writer,`{"error":"Local upstream unavailable"}`)
    }
    return result
}

func main() {
    listen := flag.String("listen","127.0.0.1:0","loopback listen address")
    upstream := flag.String("upstream","","loopback Node upstream")
    flag.Parse()
    listenHost,_,err := net.SplitHostPort(*listen)
    if err!=nil || listenHost!="127.0.0.1" {log.Fatal("Only 127.0.0.1 ingress is supported")}
    upstreamHost,_,err:=net.SplitHostPort(*upstream)
    if err!=nil || upstreamHost!="127.0.0.1" {log.Fatal("Only 127.0.0.1 upstream is supported")}
    target,err := url.Parse("http://"+*upstream)
    if err!=nil {log.Fatal(err)}
    cache:=newStatusCache(target)
    status,business := proxy(target,64,cache),proxy(target,32,cache)
    handler:=http.HandlerFunc(func(writer http.ResponseWriter,request *http.Request) {
        publicRead:=request.Method==http.MethodGet && request.Header.Get("Authorization")=="" && (request.URL.Path=="/api/status" || request.URL.Path=="/api/sessions")
        if publicRead {
            host,_,_:=net.SplitHostPort(request.RemoteAddr)
            if retry:=cache.retry(host);retry>0 {limitedStatus(writer,retry);return}
            if request.URL.Path=="/api/status" && request.ContentLength<=0 {cache.serve(writer,request);return}
        }
        if request.URL.Path=="/api/status" {status.ServeHTTP(writer,request)} else {business.ServeHTTP(writer,request)}
    })
    server:=&http.Server{Handler:handler,ReadHeaderTimeout:10*time.Second,ReadTimeout:30*time.Second,WriteTimeout:30*time.Second,IdleTimeout:60*time.Second,MaxHeaderBytes:32768}
    // build_edge.py applies SOMAXCONN_HINT(4096) to the private Go SDK's
    // Windows listener implementation, before this first listen call.
    listener,err:=net.Listen("tcp4",*listen)
    if err!=nil {log.Fatal(err)}
    go func(){
        _,_ = io.Copy(io.Discard,os.Stdin)
        context,cancel:=context.WithTimeout(context.Background(),2*time.Second)
        defer cancel()
        _ = server.Shutdown(context)
        _ = server.Close()
    }()
    fmt.Println(listener.Addr().(*net.TCPAddr).Port)
    if err=server.Serve(listener);err!=nil && err!=http.ErrServerClosed {log.Fatal(err)}
}
