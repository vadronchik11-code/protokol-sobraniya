from pathlib import Path
import urllib.request, json, hashlib, shutil
import sys
ROOT=Path(__file__).resolve().parent
ver='1.13.8'
name=f'sherpa-onnx-v{ver}-win-x64-shared-MT-Release-lib.tar.bz2'
def load(url):
    return urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'autoprotocol-hybrid-builder','Accept':'application/vnd.github+json'}),timeout=120)
with load(f'https://api.github.com/repos/k2-fsa/sherpa-onnx/releases/tags/v{ver}') as r:
    release=json.load(r)
a=next(x for x in release['assets'] if x['name']==name)
fp=ROOT/'.native-archives'/name
fp.parent.mkdir(exist_ok=True)
if not fp.exists():
    with urllib.request.urlopen(urllib.request.Request(a['browser_download_url'],headers={'User-Agent':'autoprotocol-hybrid-builder'}),timeout=120) as r:
        with fp.with_suffix('.tmp').open('wb') as w:shutil.copyfileobj(r,w)
    fp.with_suffix('.tmp').replace(fp)
h=hashlib.sha256()
with fp.open('rb') as f:
    for b in iter(lambda:f.read(1024*1024),b''): h.update(b)
digest='sha256:'+h.hexdigest()
assert fp.stat().st_size==a['size'], 'Wrong archive size'
if a.get('digest'):assert a['digest']==digest, 'Wrong GitHub-published digest'
rec=dict(tag=f'v{ver}',name=name,size=fp.stat().st_size,reported_sha=a.get('digest'),local_digest=digest,url=a['browser_download_url'])
(ROOT/'native-release.json').write_text(json.dumps(rec,indent=2),encoding='utf-8')
print(json.dumps(rec))
