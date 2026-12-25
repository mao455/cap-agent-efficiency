"""Reversible same-replay dedup. Do not visit any live, formal, or author workspace."""
import time,os,re,sys,stat,json,zlib,csv,fcntl
from pathlib import Path
from archive_transport import encode,decode,put,check,sha,alloc
from ledger import R,digest,read
ROOT=R/'runtime/rax/auto-research'
STORE=R/'private/retro-archive'
def one(x,mode,*,extension=False):
    raw=x['raw']
    pattern=r'posthoc-[AE]-[A-Z0-9-]+-[a-f0-9]{12}-21[1-8]-[0-9]+'
    if extension:
        plan=R/'configs/paired_extension.json'
        config=read(plan)
        check(x['plan_sha']==digest(plan) and x['tag']==config['tag'] and x['sha'] in config['ordered_hashes'] and int(x['layout']) in config['layouts'],raw)
        pattern=f"posthoc-{x['tag']}-{x['sha'][:12]}-{x['layout']}-[0-9]+"
    check(__debug__ and re.fullmatch(pattern,raw),raw)
    root=ROOT/raw
    check(root.resolve()==root and x['study']=='posthoc_only' and digest(root/'state.json')==x['raw_sha'],raw)
    s=read(root/'state.json')
    r,=s['results']
    check(r['mode']=='rehearsal' and r['episode_id']==x['episode'] and r['sha256']==x['sha'],raw)
    check(not (s.get('active') or s.get('submission') or s.get('formal_reserved')),raw)
    check(re.fullmatch('rehearsal-[a-f0-9]{32}',r['run_id']),raw)
    pub=root/'published/runs'/r['run_id']
    check(pub.resolve()==pub,raw)
    manifest=STORE/(raw+'.json.zlib')
    seal=STORE/(raw+'.sha256')
    initial=alloc(root)
    if not manifest.exists():
        check(mode=='apply',mode)
        by_hash={}
        items=[]
        for tree in (pub/'frames',pub/'calls',root/'native/workspace/runtime/frames/dexjoco'):
            for f in sorted(tree.rglob('*.png')):
                m=f.lstat()
                check(stat.S_ISREG(m.st_mode) and m.st_nlink==1 and f.resolve()==f,f)
                b=f.read_bytes()
                h=sha(b)
                a=str(f.relative_to(root))
                dest=by_hash.setdefault(h,a)
                if dest!=a:
                    check(b==(root/dest).read_bytes(),f)
                    items.append((a,dest,h,stat.S_IMODE(m.st_mode),m.st_mtime_ns))
        trans=[]
        for path in [root/'mcp.jsonl',pub/'mcp.jsonl',*sorted((pub/'calls').glob('*/response.json'))]:
            if not path.exists():continue
            check(path.resolve()==path and path.stat().st_nlink==1,path)
            record=encode(path,root,by_hash)
            check(decode(record,root)==path.read_bytes(),path)
            if len(record[-1])>1:trans.append(record)
        packed=zlib.compress(json.dumps(dict(raw=raw,initial=initial,duplicates=items,transport=trans)).encode(),4)
        put(manifest,packed)
        check(manifest.read_bytes()==packed,manifest)
        put(seal,sha(packed).encode())
    check(seal.read_text()==digest(manifest),raw)
    archive=json.loads(zlib.decompress(manifest.read_bytes()))
    check(archive['raw']==raw,raw)
    # Every blob has a stable target within this root. Revalidate all before replacing any.
    for src,dest,h,perm,ns in archive['duplicates']:
        a=root/src
        b=root/dest
        check(a.parent.resolve()==a.parent and a.is_relative_to(root) and a.suffix=='.png' and b.resolve()==b and b.is_relative_to(root) and a!=b,a)
        check(digest(a)==h==digest(b) and a.read_bytes()==b.read_bytes(),a)
        if a.is_symlink():check(a.resolve()==b and not os.path.isabs(os.readlink(a)),a)
    for rec in archive['transport']:
        f=root/rec[0]
        check(f.resolve()==f and (f in (root/'mcp.jsonl',pub/'mcp.jsonl') or (f.parent.parent==pub/'calls' and f.parent.name.isdigit() and f.name=='response.json')),f)
        b=decode(rec,root)
        if f.exists():check(f.read_bytes()==b,f)
    for src,dest,h,perm,ns in archive['duplicates']:
        a,b=root/src,root/dest
        if a.is_symlink() and mode=='restore':put(a,b.read_bytes(),perm,ns)
        if not a.is_symlink() and mode=='apply':
            link=a.with_name(a.name+'.retro-link')
            link.symlink_to(os.path.relpath(b,a.parent))
            check(link.resolve()==b and digest(link)==h,link)
            os.replace(link,a)
        check(digest(a)==h,a)
    for rec in archive['transport']:
        f=root/rec[0]
        b=decode(rec,root)
        if mode=='apply' and f.exists() and f.read_bytes()==b:f.unlink()
        if mode=='restore' and not f.exists():put(f,b,rec[1],rec[2])
        if f.exists():check(digest(f)==rec[3],f)
    new=alloc(root)+(manifest.stat().st_blocks+seal.stat().st_blocks)*512
    check(digest(root/'state.json')==x['raw_sha'],raw)
    return dict(raw=raw,mode=mode,links=len(archive['duplicates']),rpc=len(archive['transport']),before=archive['initial'],after=new,
                net=archive['initial']-new,seal=digest(manifest))
def main():
    os.umask(0o077)
    os.nice(12)
    STORE.mkdir(exist_ok=True,parents=True)
    mode=sys.argv[1]
    assert mode in ('restore','verify','apply')
    with (STORE/'lock').open('a') as f:
        fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        while True:
            with (R/'eval/evolution/trials.csv').open() as src:rows=list(csv.DictReader(src))
            for x in rows:
                raw=x['raw']
                if '--first' in sys.argv and x!=rows[0]:continue
                if x['clean']!='True':continue
                marker=STORE/(raw+'.done')
                if mode=='apply' and marker.exists():continue
                if mode=='verify' and not marker.exists():continue
                if mode=='restore':marker.unlink(missing_ok=True)
                rec=one(x,mode)
                if mode=='apply':put(marker,json.dumps(rec).encode())
                print(json.dumps(rec),flush=True)
            if '--watch' not in sys.argv or (STORE/'stop').exists():break
            time.sleep(55)
if __name__=='__main__':main()
