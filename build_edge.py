"""Build the Windows loopback ingress using a private, pinned Go SDK."""
import hashlib,io,json,os,subprocess,urllib.request,zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parent
VERSION='go1.27.5'
SDK_SHA256='d32fac0b088b92c35df5c230fd5e8a71f3b68c5196c5c53dd349cbcb989e1847'

def main():
    if os.name!='nt':raise RuntimeError('This local ingress build targets Windows; use Nginx on Linux')
    sdk=ROOT/'tools'/'go-sdk';goroot=sdk/'go'
    if not (goroot/'bin/go.exe').is_file():
        with urllib.request.urlopen('https://go.dev/dl/'+VERSION+'.windows-amd64.zip',timeout=60) as response:blob=response.read()
        if hashlib.sha256(blob).hexdigest()!=SDK_SHA256:raise RuntimeError('Official Go SDK checksum mismatch')
        sdk.mkdir(parents=True,exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(blob)) as archive:
            for name in archive.namelist():
                if not (sdk/name).resolve().is_relative_to(sdk.resolve()):raise RuntimeError('Invalid SDK archive path')
            archive.extractall(sdk)
    source=goroot/'src/net/sock_windows.go'
    version=subprocess.check_output([str(goroot/'bin/go.exe'),'version'],text=True,env=dict(os.environ,GOROOT=str(goroot),GOTOOLCHAIN='local',GOENV='off'))
    if not version.startswith('go version '+VERSION+' windows/amd64'):raise RuntimeError('Unexpected private Go SDK version')
    original=source.read_text(encoding='utf-8')
    old='return syscall.SOMAXCONN'
    new='return -4096 // SOMAXCONN_HINT(4096), local shiji ingress build only'
    if old not in original and new not in original:raise RuntimeError('Unexpected Windows Go listener source')
    source.write_text(original.replace(old,new),encoding='utf-8')
    destination=ROOT/'tools'/'edge-proxy';destination.mkdir(parents=True,exist_ok=True)
    cache=ROOT/'tools'/'go-build-cache';cache.mkdir(parents=True,exist_ok=True)
    env=dict(os.environ,GOROOT=str(goroot),GOCACHE=str(cache),GO111MODULE='off',GOTOOLCHAIN='local',GOENV='off',CGO_ENABLED='0',GOOS='windows',GOARCH='amd64')
    sources=[ROOT/'edge_proxy/main.go',ROOT/'edge_proxy/cache.go']
    subprocess.run([str(goroot/'bin/go.exe'),'build','-trimpath','-o',str(destination/'edge-proxy.exe')]+[str(path) for path in sources],env=env,check=True)
    metadata={'sdk':VERSION,'sdkArchiveSha256':SDK_SHA256,'listenerPatch':{'file':'src/net/sock_windows.go','old':old,'new':new},'backlogHint':4096,
        'sourceSha256':hashlib.sha256((ROOT/'edge_proxy/main.go').read_bytes()).hexdigest(),'executableSha256':hashlib.sha256((destination/'edge-proxy.exe').read_bytes()).hexdigest()}
    metadata['sources']={path.name:hashlib.sha256(path.read_bytes()).hexdigest() for path in sources}
    (destination/'build.json').write_text(json.dumps(metadata,indent=2),encoding='utf-8')
    (destination/'Go-LICENSE.txt').write_bytes((goroot/'LICENSE').read_bytes())
    print('Built Windows loopback ingress with backlog hint 4096')

if __name__=='__main__':main()
