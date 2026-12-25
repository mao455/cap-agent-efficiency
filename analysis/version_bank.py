"""Inspect a closed research session. Copy bytes into a new private directory, never execute them."""
import os,sys,json,ast,hashlib,re,tempfile,shutil,fcntl
from pathlib import Path
from passive import D,fetch,save,sha,deps
from retro import R,candidates,read,digest,verify
from services.controller.storage import snapshot,project_directory,runtime_digest

BANK=R/'private/versions'
def closed():
    for folder in ['runs-astra','runs-efficiency']:
        for idx in sorted((R/folder).glob('*')):
            if (idx/'archive-status.json').exists() and read(idx/'session/state.json').get('exploration_checkpoint'):
                yield idx

def valid(rel):
    p=Path(rel)
    return not p.is_absolute() and '..' not in p.parts and p.as_posix()==rel and rel not in ('','.','..')
def restore(entries,folder):
    folder.mkdir(mode=0o700,exist_ok=False)
    for name,h in entries.items():
        if not valid(name) or not re.fullmatch('[0-9a-f]{64}',h):raise ValueError(name)
        f=folder/name
        f.parent.mkdir(parents=True,exist_ok=True)
        with f.open('xb') as out:out.write(fetch(h))
        assert digest(f)==h
def code(files):
    return sha(json.dumps({k:v for k,v in files.items() if Path(k).suffix.lower() not in ('.md','.rst')},sort_keys=True).encode())
def syntactic(files):
    # A filter for candidates only. Never claims successful execution.
    try:
        mod=ast.parse(fetch(files['controller.py']))
        return any(isinstance(n,ast.FunctionDef) and n.name=='main' for n in mod.body)
    except (ValueError,SyntaxError,UnicodeError):return False
def collect(idx):
    directory=BANK/idx.name
    directory.mkdir(exist_ok=True,parents=True)
    with (directory/'.collect.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        return _collect(idx)

def _collect(idx):
    assert __debug__
    versions=candidates(idx)
    label=idx.name
    out=BANK/label
    out.mkdir(exist_ok=True,parents=True)
    obs=D/label
    if not (obs/'closed.json').is_file():raise RuntimeError('waiting for recording to close '+label)
    meta=read(idx/'start.json')
    assert read(obs/'closed.json')['snapshot']==digest(obs/'latest.json')
    state=read(idx/'session/state.json')
    records=[]
    stored=set()
    def add(path,m,kind,t,evidence,source):
        verify(path,m)
        h=m['sha256']
        assert m['runtime_sha256']==runtime_digest() and h not in stored
        stored.add(h)
        with tempfile.TemporaryDirectory(dir=out) as tmp:
            copy=Path(tmp)/'program'
            clone=snapshot(path,copy,max_bytes=512*2**20,entrypoint='controller.py',workspace_path=m['workspace_path'])
            assert h==clone['sha256'] and clone['files']==m['files']
            target=out/h
            if not target.exists():os.rename(copy,target)
        verify(target,m)
        records.append(dict(tag=label,task=meta['task'],kind=kind,observed_by=t,clock_source=evidence,
            source=source,config_sha=meta['config_sha'],manifest=clone,code_sha=code(m['files']),
            imports={k:deps((target/k).read_bytes()) for k in m['files'] if k.endswith('.py')}))
    for h,(p,m) in versions.items():
        # The bundle store has no exact registration timestamp.
        archive=read(obs/'registered'/(m['directory']+'.json'))
        assert archive==m
        with tempfile.TemporaryDirectory(dir=out) as tmp:
            cp=Path(tmp)/'copy'
            restore(m['files'],cp)
            verify(cp,m)
        add(p,m,'registered',None,'see first visible digest',m['directory'])
    seen={r['code_sha'] for r in records}
    for row in read(R/'data/recovered/manifest.json') or []:
        if row['run']!=label:continue
        path=R/row['path']
        assert path.resolve()==path and path.parent==R/'data/recovered'/label
        assert row['launch_log_sha256']==digest(idx/'launch.log')
        with tempfile.TemporaryDirectory(dir=out) as tmp:
            m=snapshot(path,Path(tmp)/'copy',max_bytes=128*2**20,entrypoint='controller.py',workspace_path=row['workspace_path'])
        assert m['files']==row['sha256']
        if m['sha256'] not in stored:
            add(path,m,'reconstruction',row['observed_at_unix'],'inferred_by_mcp',row['draft'])
            seen.add(code(m['files']))
    # Only complete subtrees with the canonical entrypoint, captured before freezing.
    changes=[]
    for file in sorted((obs/'trees').glob('*.json')):
        row=read(file)
        assert row['config_sha']==meta['config_sha']
        changes.append(dict(ns=row['ts_ns'],tree=digest(file),charged=row['charged'],changes=row['changed'],
                    skipped=row['skipped'],source=row['source'],frozen=row['frozen']))
        if row['frozen']:continue
        for k in sorted(row['files']):
            if not (k.startswith('code/') and k.endswith('/controller.py')):continue
            project=k.rsplit('/',1)[0]
            if project=='code':continue
            project_directory(project)
            if any(x.startswith(project+'/') for x in row['skipped']):continue
            files={x[len(project)+1:]:v['sha'] for x,v in row['files'].items() if x.startswith(project+'/')}
            if code(files) in seen or not syntactic(files):continue
            with tempfile.TemporaryDirectory(dir=out) as tmp:
                path=Path(tmp)/'source'
                restore(files,path)
                m=snapshot(path,Path(tmp)/'copy',max_bytes=512*2**20,entrypoint='controller.py',workspace_path=project)
                add(path,m,'observed',row['ts_ns']/1e9,'passive_snapshot',file.stem)
            seen.add(code(files))
    payload=json.dumps(dict(records=records,changes=changes,registered=len(versions),
                     submission=(state.get('submission') or {}).get('sha256')),sort_keys=True,indent=1).encode()
    index=out/'index.json'
    if index.exists():assert index.read_bytes()==payload,'index drift'
    else:save(index,payload)
    return records
if __name__=='__main__':
    os.umask(0o077)
    for idx in closed():
        for row in collect(idx):print(idx.name,row['kind'],row['manifest']['sha256'][:12],row['source'])
