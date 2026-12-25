"""Cache official raw candidates atomically. RAX still selects and replays them itself."""
import sys, os, time, hashlib, subprocess, concurrent.futures, json, tempfile
from pathlib import Path
base = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(base / 'upstream/rax'))
from scripts import setup_dexjoco_demos as upstream
revision = upstream.locked_revision()
assert revision == '125df5c1019e97503929ef1a0ad8f90373436afa'
def retry(fn,*args):
    for k in range(6):
        try:
            return fn(*args)
        except Exception as ex:
            print(type(ex).__name__,k,flush=True)
            if k==5: raise
            time.sleep(2**k)
def fetch(pair):
    item,target=pair
    def good():
        if not target.is_file() or target.stat().st_size!=item['size']: return False
        raw=target.read_bytes()
        if 'lfs' in item: return hashlib.sha256(raw).hexdigest()==item['lfs']['oid']
        return hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()==item['oid']
    if good(): return
    upstream.download(item['path'],target,revision)
    if not good():raise ValueError('checksum mismatch')
def prefetch(task):
    assert task.isidentifier()
    listing=sorted(i['path'] for i in retry(upstream.tree,'dexjoco_raw_datasets/'+task,revision) if i['type']=='directory')
    root=base/'runtime/rax/reference-demos/dexjoco'/task/'candidates'
    with concurrent.futures.ThreadPoolExecutor(max_workers=7) as pool:
        for path in listing[:8]:
            directory=root/Path(path).name
            target=directory/'official'
            stage=directory/'partial'
            data=retry(upstream.tree,path,revision,True)
            assert len(data)<1000
            files=[i for i in data if i['type']=='file']
            assert files
            pairs=[]
            for item in files:
                key=Path(item['path']).relative_to(path)
                assert '..' not in key.parts
                pairs.append((item,(target if target.exists() else stage)/key))
            list(pool.map(lambda p:retry(fetch,p),pairs))
            if not target.exists():stage.rename(target)
            (directory/'download.json').write_text(json.dumps(files,indent=1))
            print(task,Path(path).name,len(files),sum(i['size'] for i in files),flush=True)
if __name__=='__main__':
    for task in sys.argv[1:]: prefetch(task)
