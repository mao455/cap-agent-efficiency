"""Lossless cold storage of redundant Base64 images in closed formal RPC transcripts."""
from pathlib import Path
import argparse, base64, datetime, fcntl, hashlib, json, os, re, tempfile, zlib
from archive_frames import R, read, check, alloc, sha, summarize, audit
PNG=re.compile(rb'iVBORw0KGgo[A-Za-z0-9+/=]+')

def encode(path,root,by_hash):
    b=path.read_bytes()
    parts=[];offset=0
    for m in PNG.finditer(b):
        image=base64.b64decode(m[0],validate=True)
        name=by_hash.get(sha(image))
        if name is not None:
            parts.extend([b[offset:m.start()].decode('ascii'),name])
            offset=m.end()
    parts.append(b[offset:].decode('ascii'))
    stat=path.stat()
    return [str(path.relative_to(root)),stat.st_mode & 0o777,stat.st_mtime_ns,sha(b),parts]

def decode(record,root):
    parts=record[-1]
    result=b''.join(part.encode('ascii') if i%2==0 else base64.b64encode((root/part).read_bytes()) for i,part in enumerate(parts))
    check(sha(result)==record[3],record[0])
    return result

def put(path,data,mode=0o600,mtime=None):
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as tmp:
        tmp.write(data);tmp.flush();os.fsync(tmp.fileno())
    os.chmod(tmp.name,mode)
    if mtime is not None:os.utime(tmp.name,ns=(mtime,mtime))
    os.replace(tmp.name,path)
    fd=os.open(path.parent,os.O_RDONLY)
    try:os.fsync(fd)
    finally:os.close(fd)

def one(root,folder,episode,action):
    i=episode['formal_episode_index']
    name=episode['run_id']
    check(re.fullmatch('formal-[0-9a-f]+',name),name)
    worker=root/'formal-workers'/f'episode-{i:03}'
    pub=root/'published/runs'/name
    check(worker.resolve()==worker and pub.resolve()==pub,root)
    archive=folder/f'episode-{i:03}.json.zlib'
    if not archive.exists():
        check(action=='apply',archive)
        images={}
        for png in (pub/'calls').glob('*/image_*.png'):
            check(png.resolve()==png,png)
            images[sha(png.read_bytes())]=str(png.relative_to(root))
        paths=[worker/'mcp.jsonl',*sorted((pub/'calls').glob('*/response.json'))]
        check(all(p.is_file() and p.resolve()==p and p.stat().st_nlink==1 for p in paths),worker)
        records=[encode(p,root,images) for p in paths]
        data=zlib.compress(json.dumps(records,separators=(',',':')).encode(),3)
        put(archive,data)
    data=archive.read_bytes()
    records=json.loads(zlib.decompress(data))
    changed=0
    for rec in records:
        path=root/rec[0]
        check(path.resolve()==path and (path==worker/'mcp.jsonl' or
              (path.parent.parent==pub/'calls' and path.name=='response.json' and path.parent.name.isdigit())),path)
        b=decode(rec,root)
        if path.exists():
            check(path.read_bytes()==b,path)
            if action=='apply':
                path.unlink();changed+=1
        elif action=='restore':
            put(path,b,rec[1],rec[2])
            check(path.read_bytes()==b,path)
            changed+=1
    return dict(episode=i,files=len(records),changed=changed,sha256=sha(data))

def process(tag,action):
    check(__debug__ and re.fullmatch('[A-Za-z0-9-]+',tag),tag)
    idx=R/('runs-astra' if tag.startswith('A-') else 'runs-efficiency' if tag.startswith('E-') else 'runs')/tag
    root=(idx/'session').resolve()
    check(root.parent==R/'runtime/rax/auto-research' and (idx/'exit.json').is_file(),tag)
    check(summarize(idx,[],[])['full_layout_audit'],tag)
    evidence=audit(idx)
    folder=R/'runtime/archives'/tag/'transport'
    folder.mkdir(mode=0o700,parents=True,exist_ok=True)
    with (folder.parent/'frames.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        start=alloc(root)+alloc(folder.parent)
        rows=[]
        markers=set()
        for r in read(root/'state.json')['results']:
            if r['mode']!='formal':continue
            # Keep complete originals at seed boundaries, first of each outcome, and every error.
            key=(r['layout_id']//50,r['formal_outcome'])
            seen=key in markers
            markers.add(key)
            if not seen or r['layout_id']%50 in (0,49) or r['formal_outcome'] not in ('success','unsuccessful') or r.get('recording_errors') or r.get('output_error') or r.get('returncode')!=0:
                continue
            rows.append(one(root,folder,r,action))
            if len(rows)%50==0:print(tag,len(rows),flush=True)
        hashes={str(x['episode']):x['sha256'] for x in rows}
        manifest=folder.parent/'transport.json'
        if not manifest.exists():
            check(action=='apply',tag)
            put(manifest,json.dumps(hashes,sort_keys=True).encode())
        check(read(manifest)==hashes,tag)
        check(evidence==audit(idx) and summarize(idx,[],[])['full_layout_audit'],tag)
        result=dict(tag=tag,action=action,episodes=len(rows),files=sum(r['files'] for r in rows),
                    changed=sum(r['changed'] for r in rows),manifest_sha256=sha(manifest.read_bytes()),
                    time=datetime.datetime.now(datetime.timezone.utc).isoformat(),before=start,after=alloc(root)+alloc(folder.parent))
        with (R/'manifests'/('transport_'+tag+'.jsonl')).open('a') as f:print(json.dumps(result),file=f)
        print(result,flush=True)
if __name__=='__main__':
    os.umask(0o077)
    p=argparse.ArgumentParser()
    p.add_argument('action',choices=['verify','apply','restore'])
    p.add_argument('tags',nargs='+')
    args=p.parse_args()
    for tag in args.tags:process(tag,args.action)
