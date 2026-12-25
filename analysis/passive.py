"""Passive, research-only archive of file contents. Never import an author's code."""
import ast,fcntl,hashlib,os,stat,json,sys,time,tempfile,traceback,subprocess,shutil
from pathlib import Path
R=Path(__file__).resolve().parents[1]
D=R/'private/evolution'
def sha(data):return hashlib.sha256(data).hexdigest()
def get(p):
    try:return json.loads(p.read_bytes())
    except FileNotFoundError:return {}
def save(p,data):
    p.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=p.parent,delete=False) as tmp:
        tmp.write(data)
        tmp.flush()
        os.fsync(tmp.fileno())
    os.replace(tmp.name,p)
    fd=os.open(p.parent,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)
def put(data):
    key=sha(data)
    p=D/'objects'/key[:2]/key
    if not p.exists():save(p,data)
    return key
def fetch(h):
    b=(D/'objects'/h[:2]/h).read_bytes()
    if sha(b)!=h:raise ValueError(h)
    return b
def source_tree(base):
    base=Path(base)
    files={}
    skipped={}
    for folder,dirs,names,fd in os.fwalk(base,follow_symlinks=False):
        sub=Path(folder).relative_to(base)
        for n in dirs:
            if sub.parts[:1]==('code',) and (n in ('.git','.codex','.agents','.venv','.ssh') or os.path.islink(Path(folder)/n)):skipped[(sub/n).as_posix()]='excluded_dir'
        dirs[:]=[n for n in dirs if n not in ('.git','.codex','.agents','__pycache__','.venv','.ssh') and not (not sub.parts and n=='runtime') and not os.path.islink(Path(folder)/n)]
        for n in sorted(names):
            rel=(sub/n).as_posix()
            if n.lower() in ('auth.json','.env','credentials.json') or n.startswith('.env.') or n.endswith(('.pyc','.pem','.key')):
                if not n.endswith('.pyc'):skipped[rel]='excluded'
                continue
            if sub.parts[:1]==('output',) and not n.endswith(('.py','.md','.json','.txt','.toml','.csv','.sh')):continue
            s=os.stat(n,dir_fd=fd,follow_symlinks=False)
            if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or s.st_size>128*2**20:
                skipped[rel]=s.st_size
                continue
            with os.fdopen(os.open(n,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_NOATIME,dir_fd=fd),'rb') as stream:
                check=os.fstat(stream.fileno())
                if (s.st_ino,s.st_dev,s.st_mtime_ns)!=(check.st_ino,check.st_dev,check.st_mtime_ns):raise OSError('changed before open')
                data=stream.read(s.st_size+1)
                if len(data)!=s.st_size or os.fstat(stream.fileno()).st_mtime_ns!=s.st_mtime_ns:raise OSError('changed during read')
            files[rel]=dict(sha=put(data),mtime_ns=s.st_mtime_ns,size=len(data))
    return files,skipped
def deps(b):
    try:tree=ast.parse(b)
    except (ValueError,SyntaxError,UnicodeError):return None
    return sorted({a.name for node in ast.walk(tree) if isinstance(node,ast.Import) for a in node.names}|
                  {'.'*node.level+(node.module or '') for node in ast.walk(tree) if isinstance(node,ast.ImportFrom)})
def record(idx):
    base=idx/'session'
    meta=get(idx/'start.json')
    if not meta or meta['model']!='gpt-6.3-astra' or not (base/'agent-workspace').is_dir():return
    if (base/'agent-workspace').is_symlink():raise ValueError('linked workspace')
    if base.resolve().parent!=R/'runtime/rax/auto-research' or base.resolve().name!=meta['session']:raise ValueError('bad root')
    out=D/idx.name
    state=get(base/'state.json')
    frozen=bool(state.get('exploration_checkpoint'))
    if (out/'closed.json').exists():return
    files,skips=source_tree(base/'agent-workspace')
    prior=get(out/'latest.json')
    paths=prior.get('files',{})
    changed=sorted(k for k in set(paths)|set(files) if paths.get(k)!=files.get(k))
    reg={k:v for k,v in state.get('bundles',{}).items() if v.get('kind')!='agent_checkpoint' and 'workspace_path' in v and 'controller.py' in v['files']}
    if changed or not prior or reg!=prior['registered'] or frozen!=prior['frozen'] or skips!=prior['skipped']:
        ts=time.time_ns()
        obj=dict(tag=idx.name,ts_ns=ts,config_sha=meta['config_sha'],source='frozen_only' if not prior and frozen else 'observed',files=files,changed=changed,registered=reg,frozen=frozen,skipped=skips,charged=state.get('exploration_started'),imports={k:deps(fetch(v['sha'])) for k,v in files.items() if k.endswith('.py')})
        payload=json.dumps(obj,sort_keys=True).encode()
        save(out/'trees'/(str(ts)+'.json'),payload)
        save(out/'latest.json',payload)
        print(idx.name,ts,len(files),len(changed),len(reg),len(skips),flush=True)
    for ident,m in reg.items():
        if Path(ident).name!=ident or ident!=m['directory']:raise ValueError('unexpected bundle')
        p=out/'registered'/(ident+'.json')
        if p.exists():continue
        for name,h in m['files'].items():
            file=base/'bundles'/ident/name
            if '..' in Path(name).parts or Path(name).is_absolute() or file.resolve()!=base.resolve()/'bundles'/ident/name:raise ValueError(name)
            if put(file.read_bytes())!=h:raise ValueError('bundle changed')
        save(p,json.dumps(m,sort_keys=True).encode())
    if frozen and (idx/'exit.json').exists():save(out/'closed.json',json.dumps(dict(observed=time.time(),exit=get(idx/'exit.json'),snapshot=sha((out/'latest.json').read_bytes()))).encode())
def main():
    os.umask(0o077)
    D.mkdir(exist_ok=True,parents=True)
    with (D/'observer.lock').open('a') as f:
        fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if not (D/'environment.json').exists():
            import importlib.metadata as md
            save(D/'environment.json',json.dumps(dict(python=sys.version,packages=sorted((p.name,p.version) for p in md.distributions()),sdk=put((R/'upstream/rax/auto_research_agent/api/runtime.py').read_bytes())),indent=1).encode())
        while True:
            for folder in ['runs-astra','runs-efficiency']:
                for idx in sorted((R/folder).glob('*')):
                    try:record(idx)
                    except FileNotFoundError:continue
                    except Exception:traceback.print_exc()
            if '--watch' not in sys.argv or (D/'stop').exists():break
            time.sleep(.65)
if __name__=='__main__':main()
