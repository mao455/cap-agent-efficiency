"""Replace only byte-identical formal worker PNGs by relative links to the same episode's publication."""
import argparse, datetime, hashlib, json, os, re, shutil, subprocess, tempfile, fcntl
from pathlib import Path
from ledger import R, read, summarize
from frozen_audit import audit

def check(ok, info):
    if not ok:
        raise ValueError(info)

def alloc(p):
    return int(subprocess.check_output(['du','-s','-B1',str(p)]).split()[0])

def sha(b):
    return hashlib.sha256(b).hexdigest()

def paired(root, i):
    worker = root/'formal-workers'/f'episode-{i:03}'
    rr = read(worker/'state.json')['results']
    check(len(rr)==1 and rr[0]['mode']=='formal', worker)
    name = Path(rr[0]['artifacts']['directory']).name
    check(re.fullmatch('formal-[a-f0-9]+', name), name)
    output = root/'published/runs'/name/'frames'
    source = worker/'native/workspace/runtime/frames/dexjoco'
    check(source.resolve()==source and output.resolve()==output, worker)
    return source, output

def plan(root, i):
    src, dest = paired(root,i)
    candidates = {}
    for f in sorted(dest.rglob('*.png')):
        check(f.resolve()==f, f)
        b = f.read_bytes()
        candidates.setdefault(sha(b), f)
    for f in sorted(src.rglob('*.png')):
        check(f.resolve()==f and f.stat().st_nlink==1, f)
        st = f.stat()
        b = f.read_bytes()
        digest = sha(b)
        target = candidates.get(digest)
        if target is None:
            continue
        check(target.read_bytes()==b, f)
        yield [str(f.relative_to(root)),str(target.relative_to(root)),digest,st.st_mode & 0o777,st.st_mtime_ns]

def process(tag,action):
    check(__debug__ and re.fullmatch('[A-Za-z0-9-]+',tag),tag)
    idx=R/('runs-astra' if tag.startswith('A-') else 'runs-efficiency' if tag.startswith('E-') else 'runs')/tag
    root=(idx/'session').resolve()
    check(root.parent==R/'runtime/rax/auto-research' and (idx/'exit.json').is_file(), tag)
    check(summarize(idx,[],[])['full_layout_audit'],tag)
    evidence=audit(idx)
    folder=R/'runtime/archives'/tag
    folder.mkdir(mode=0o700,parents=True,exist_ok=True)
    with (folder/'frames.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        save=folder/'frames.json'
        start=alloc(root)+alloc(folder)
        if not save.exists():
            check(action=='apply',action)
            items=[]
            for i in range(1,151):
                items.extend(plan(root,i))
                if i%50==0:print(tag,i,len(items),flush=True)
            check(items, tag)
            with tempfile.NamedTemporaryFile('w',dir=folder,delete=False) as stream:
                json.dump(dict(tag=tag,session=root.name,before=start,items=items),stream)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(stream.name,save)
            os.sync()
        rec=read(save)
        check((rec['tag'],rec['session'])==(tag,root.name),tag)
        changed=0
        for src,dest,digest,mode,ns in rec['items']:
            f,t=root/src,root/dest
            check(re.fullmatch(r'formal-workers/episode-\d{3}/native/workspace/runtime/frames/dexjoco/[^/]+/[^/]+/[^/]+\.png',src)
                  and f.parent.resolve()==f.parent and t.resolve()==t and t.is_relative_to(root/'published/runs')
                  and t.suffix=='.png',f)
            b=t.read_bytes()
            check(sha(b)==digest and f.read_bytes()==b,f)
            if f.is_symlink():
                check(f.resolve()==t,f)
                if action!='restore':continue
                with tempfile.NamedTemporaryFile(dir=f.parent,delete=False) as tmp:
                    tmp.write(b)
                os.chmod(tmp.name,mode)
                os.utime(tmp.name,ns=(ns,ns))
                check(sha(Path(tmp.name).read_bytes())==digest,f)
                os.replace(tmp.name,f)
                changed+=1
            elif action=='apply':
                link=f.with_name(f.name+'.archive-link')
                link.symlink_to(os.path.relpath(t,f.parent))
                check(link.resolve()==t,f)
                os.replace(link,f)
                changed+=1
            check(sha(f.read_bytes())==digest,f)
        check(evidence==audit(idx),tag)
        result=dict(tag=tag,action=action,changed=changed,count=len(rec['items']),manifest_sha256=sha(save.read_bytes()),
                    time=datetime.datetime.now(datetime.timezone.utc).isoformat(),initial=rec['before'],before=start,
                    after=alloc(root)+alloc(folder))
        log=R/'manifests'/('frames_'+tag+'.jsonl')
        with log.open('a') as file:print(json.dumps(result),file=file)
        print(result,flush=True)

if __name__=='__main__':
    os.umask(0o077)
    p=argparse.ArgumentParser()
    p.add_argument('action',choices=['verify','apply','restore'])
    p.add_argument('tags',nargs='+')
    args=p.parse_args()
    for tag in args.tags:process(tag,args.action)
