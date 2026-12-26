"""Reversible publication-to-native image references in closed Astra runs."""
from archive_frames import R,read,check,sha
from archive_transport import put
from frozen_audit import audit
from pathlib import Path
import os,sys,stat,fcntl,json,shutil,time,re,zlib
F=R/'private/development_images'
SRC=r'published/runs/(?:rehearsal|interactive)-[0-9a-f]{32}/(?:calls/\d+/image_\d+|frames/sequence_\d+/frame_\d+_[\w-]+)\.png'
DST=r'native/workspace/runtime/frames/dexjoco/\w+_exploration_[\w-]+/seq_[\w-]+/frame_\d+_[\w-]+\.png'
def blocks(p):return p.lstat().st_blocks*512
def checked(idx):
    tag=idx.name
    check(__debug__ and re.fullmatch('[AE]-[A-Z0-9-]+',tag),tag)
    check(idx.parent==R/('runs-astra' if tag.startswith('A-') else 'runs-efficiency') and idx.resolve()==idx,idx)
    meta=read(idx/'start.json')
    root=(idx/'session').resolve(strict=True)
    check(meta['tag']==tag and meta['model']=='gpt-6.3-astra' and meta['task'] not in read(R/'configs/astra.json')['reserved_test'],tag)
    check(root==R/'runtime/rax/auto-research'/meta['session'] and root.parent==R/'runtime/rax/auto-research',root)
    check(read(idx/'archive-status.json').get('stage') in ('complete','no_delivery') and read(idx/'exit.json')['code']==0 and not (idx/'protocol-stop.json').exists(),idx)
    state=read(root/'state.json')
    check(state['exploration_checkpoint'] and not state['active'],tag)
    check((R/'private/evolution'/tag/'closed.json').exists(),tag)
    return root
def prepare(root):
    entries={}
    for f in sorted((root/'native/workspace/runtime/frames/dexjoco').glob('*/*/*.png')):
        rel=str(f.relative_to(root))
        if re.fullmatch(DST,rel) and f.resolve()==f and stat.S_ISREG(f.lstat().st_mode) and f.stat().st_nlink==1:
            entries.setdefault(sha(f.read_bytes()),rel)
    for folder in sorted((root/'published/runs').iterdir()):
        if not re.fullmatch(r'(rehearsal|interactive)-[0-9a-f]{32}',folder.name):continue
        check(folder.resolve()==folder,folder)
        for child in ('frames','calls'):
            for f in sorted((folder/child).glob('*/*.png')):
                src=str(f.relative_to(root))
                if not re.fullmatch(SRC,src):continue
                check(f.resolve()==f and f.lstat().st_nlink==1 and stat.S_ISREG(f.lstat().st_mode),f)
                data=f.read_bytes()
                h=sha(data)
                if h not in entries:continue
                dst=entries[h]
                check(data==(root/dst).read_bytes(),f)
                s=f.stat()
                yield [src,dst,h,stat.S_IMODE(s.st_mode),s.st_mtime_ns,blocks(f)]
def check_entry(root,row):
    src,dst,h,mode,ns,n=row
    check(re.fullmatch(SRC,src) and re.fullmatch(DST,dst) and type(ns) is int and 0<=mode<=0o777,src)
    f,t=root/src,root/dst
    check(f.parent.resolve()==f.parent and t.resolve()==t and t.lstat().st_nlink==1 and stat.S_ISREG(t.lstat().st_mode),src)
    if f.is_symlink():
        check(os.readlink(f)==os.path.relpath(t,f.parent) and f.resolve()==t,f)
    else:
        s=f.lstat()
        check(stat.S_ISREG(s.st_mode) and s.st_nlink==1 and s.st_mtime_ns==ns and stat.S_IMODE(s.st_mode)==mode,f)
    check(sha(t.read_bytes())==h and t.read_bytes()==f.read_bytes(),f)
    return f,t
def process(idx,mode,*,validate=checked,inventory=audit,store=F):
    check(mode in ('apply','restore','verify','plan'),mode)
    root=validate(idx)
    tag=idx.name
    evidence=inventory(idx)
    check(evidence,tag)
    p=store/(tag+'.json.zlib')
    seal=store/(tag+'.sha256')
    done=store/(tag+'.done')
    if not p.exists():
        check(mode in ('apply','plan') and not seal.exists(),tag)
        items=list(prepare(root))
        if mode=='plan':
            print(tag,'plan',len(items),sum(r[-1] for r in items),flush=True)
            return
        buf=zlib.compress(json.dumps(dict(items=items,tag=tag,session=root.name)).encode(),6)
        put(p,buf)
        put(seal,sha(buf).encode())
    check(p.resolve()==p and seal.resolve()==seal and seal.read_text()==sha(p.read_bytes()),p)
    rec=json.loads(zlib.decompress(p.read_bytes()))
    check(rec['session']==root.name and rec['tag']==tag,tag)
    items=rec['items']
    check(len({r[0] for r in items})==len(items),p)
    for r in items:check_entry(root,r)
    if mode=='restore':
        check(shutil.disk_usage(R).free>8*2**30+sum(r[-1] for r in items),tag)
        done.unlink(missing_ok=True)
    if mode=='apply':done.unlink(missing_ok=True)
    for r in items:
        f,t=check_entry(root,r)
        if mode=='restore' and f.is_symlink():put(f,t.read_bytes(),r[3],r[4])
        elif mode=='apply' and not f.is_symlink():
            new=f.with_name(f.name+'.development-link')
            rel=os.path.relpath(t,f.parent)
            if not os.path.lexists(new):new.symlink_to(rel)
            check(new.is_symlink() and os.readlink(new)==rel and new.resolve()==t and new.read_bytes()==f.read_bytes(),new)
            os.replace(new,f)
            fd=os.open(f.parent,os.O_RDONLY|os.O_DIRECTORY)
            try:os.fsync(fd)
            finally:os.close(fd)
    for r in items:
        f,t=check_entry(root,r)
        if mode in ('apply','restore'):check(f.is_symlink()==(mode=='apply'),f)
    check(validate(idx)==root and inventory(idx)==evidence,tag)
    links=sum((root/r[0]).is_symlink() for r in items)
    net=sum(r[-1]-blocks(root/r[0]) for r in items)-blocks(p)-blocks(seal)
    result=dict(tag=tag,mode=mode,total=len(items),links=links,net=net,manifest=sha(p.read_bytes()))
    if mode=='verify' and links==len(items):put(done,json.dumps(result).encode())
    print(json.dumps(result),flush=True)
def main():
    os.umask(0o077)
    os.nice(12)
    F.mkdir(exist_ok=True,parents=True)
    with (F/'lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if sys.argv[1:]==['watch']:
            tags=[a[1] for a in read(R/'configs/astra_calibration.json')['allocations']]+[a[0] for a in read(R/'configs/efficiency.json')['allocations']]
            for tag in tags:
                idx=R/('runs-astra' if tag.startswith('A-') else 'runs-efficiency')/tag
                while not (idx/'archive-status.json').exists() or not (R/'private/evolution'/tag/'closed.json').exists():
                    if (F/'stop').exists():return
                    time.sleep(90)
                if (F/'stop').exists():return
                if not (F/(tag+'.done')).exists():
                    for mode in ('apply','verify'):process(idx,mode)
        else:
            tag,*modes=sys.argv[1:]
            for mode in modes:process(R/('runs-astra' if tag.startswith('A-') else 'runs-efficiency')/tag,mode)
if __name__=='__main__':main()
