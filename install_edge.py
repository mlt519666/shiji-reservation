"""Install the pinned official Windows ingress into this workspace only."""
import hashlib,io,json,urllib.request,zipfile
from pathlib import Path

VERSION='2.11.9'
URL=f'https://github.com/caddyserver/caddy/releases/download/v{VERSION}/caddy_{VERSION}_windows_amd64.zip'
SHA256='ad93112d335ee687100c4c9f11bced16ca590377976b7fe7883882b9e797e472'

def main():
    request=urllib.request.Request(URL,headers={'User-Agent':'shiji-local-ingress-installer'})
    with urllib.request.urlopen(request,timeout=60) as response:blob=response.read()
    if hashlib.sha256(blob).hexdigest()!=SHA256:raise RuntimeError('Official archive checksum mismatch')
    destination=Path(__file__).resolve().parent/'tools'/'caddy';destination.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        for name in ['caddy.exe','LICENSE']:(destination/name).write_bytes(archive.read(name))
    metadata={'version':'v'+VERSION,'source':URL,'archiveSha256':SHA256,'executableSha256':hashlib.sha256((destination/'caddy.exe').read_bytes()).hexdigest()}
    (destination/'release.json').write_text(json.dumps(metadata,indent=2),encoding='utf-8')
    print('Verified official Caddy '+VERSION+' installed inside tools/caddy')

if __name__=='__main__':main()
