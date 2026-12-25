"""Store identical PNGs returned by multiple formal tools once within a single published episode."""
import argparse, datetime, fcntl, json, os, re, stat, zlib
from archive_frames import R, read, check, alloc, sha, summarize, audit
from archive_transport import put

def plan(root, names):
    for name in names:
        base=root/'published/runs'/name
        check(base.resolve()==base and base.is_dir(),base)
        seen={}
        for group in ('frames','calls'):
            for f in sorted((base/group).rglob('*.png')):
                s=f.lstat()
                check(f.resolve()==f and stat.S_ISREG(s.st_mode) and s.st_nlink==1, f)
                raw=f.read_bytes()
                digest=sha(raw)
                target=seen.setdefault(digest,f)
                if target==f or group!='calls':continue
                check(target.read_bytes()==raw, f)
                yield [name,f.relative_to(base).as_posix(),target.relative_to(base).as_posix(),
                       digest,stat.S_IMODE(s.st_mode),s.st_mtime_ns]

def process(tag,action):
    check(__debug__ and re.fullmatch('[A-Za-z0-9-]+',tag),tag)
    idx=R/('runs-astra' if tag.startswith('A-') else 'runs-efficiency' if tag.startswith('E-') else 'runs')/tag
    root=(idx/'session').resolve()
    check((idx/'exit.json').is_file() and root.parent==R/'runtime/rax/auto-research',tag)
    check(summarize(idx,[],[])['full_layout_audit'],tag)
    evidence=audit(idx)
    names=[v['run_id'] for v in read(root/'state.json')['results'] if v['mode']=='formal']
    check(len(set(names))==len(names)==150 and all(re.fullmatch('formal-[a-f0-9]{32}',s) for s in names),tag)
    folder=R/'runtime/archives'/tag
    check(folder.resolve()==folder and (folder/'transport.json').is_file() and (folder/'frames.json').is_file(),folder)
    with (folder/'frames.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        start=alloc(root)+alloc(folder)
        save=folder/'calls.json.zlib'
        check(save.resolve()==save,save)
        if not save.exists():
            check(action=='apply',action)
            items=list(plan(root,names))
            packed=zlib.compress(json.dumps(dict(tag=tag,session=root.name,items=items)).encode(),3)
            put(save,packed)
            check(save.read_bytes()==packed,save)
        blob=save.read_bytes()
        manifest=json.loads(zlib.decompress(blob))
        check((manifest['tag'],manifest['session'])==(tag,root.name),tag)
        log=R/'manifests'/('calls_'+tag+'.jsonl')
        if log.exists():
            for row in log.read_text().splitlines():check(json.loads(row)['manifest_sha256']==sha(blob),save)
        changed=linked=0
        for name,src,dst,digest,perm,ns in manifest['items']:
            base=root/'published/runs'/name
            f,t=base/src,base/dst
            check(name in names and re.fullmatch(r'calls/[0-9]+/image_[0-9]+\.png',src),src)
            check(re.fullmatch(r'(calls/[0-9]+/image_[0-9]+|frames/[a-zA-Z0-9_-]+/[a-zA-Z0-9_-]+)\.png',dst),dst)
            check(f.parent.resolve()==f.parent and t.resolve()==t and f!=t and t.is_file(),f)
            raw=t.read_bytes()
            check(sha(raw)==digest and f.read_bytes()==raw,f)
            if f.is_symlink():
                check(f.resolve()==t and not os.path.isabs(os.readlink(f)),f)
                if action=='restore':
                    put(f,raw,perm,ns)
                    changed+=1
            elif action=='apply':
                check(f.stat().st_nlink==1 and f.stat().st_mtime_ns==ns,f)
                link=f.with_name(f.name+'.duplicate')
                link.symlink_to(os.path.relpath(t,f.parent))
                check(link.resolve()==t and link.read_bytes()==raw,f)
                os.replace(link,f)
                changed+=1
            check(f.read_bytes()==raw,f)
            linked+=int(f.is_symlink())
        if action=='apply':check(linked==len(manifest['items']),tag)
        if action=='restore':check(not linked,tag)
        check(evidence==audit(idx),tag)
        result=dict(tag=tag,action=action,count=len(manifest['items']),changed=changed,linked=linked,
                    manifest_sha256=sha(blob),time=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                    before=start,after=alloc(root)+alloc(folder))
        with log.open('a') as fd:print(json.dumps(result),file=fd)
        print(json.dumps(result),flush=True)

if __name__=='__main__':
    os.umask(0o077)
    p=argparse.ArgumentParser()
    p.add_argument('action',choices=['verify','apply','restore'])
    p.add_argument('tags',nargs='+')
    args=p.parse_args()
    for tag in args.tags:process(tag,args.action)
