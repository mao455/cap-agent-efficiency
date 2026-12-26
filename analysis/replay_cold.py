"""Reversible frame packing for completed posthoc replays, after replay_archive.py.
Use the same byte-exact codec as closed_png. No changes to any author run.
"""
import argparse
import base64
import csv
import fcntl
import hashlib
import json
import os
import re
import zlib
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import closed_png as cold

R = Path(__file__).resolve().parents[1]
STORE = R / 'private/retro-archive'
BASE = R / 'runtime/rax/auto-research'
TARGET = R / 'runtime/replay-cold'
check, sha = cold.check, cold.sha


class Replay(cold.Job):
    @property
    def worker(self):
        return '.'

    @property
    def pack(self):
        return self.archive / self.root.name


def identify(x, base, store, target):
    raw = x['raw']
    check(x['clean']=='True' and x['study']=='posthoc_only', 'not a clean posthoc replay')
    check(re.fullmatch(r'posthoc-[AE]-[A-Z0-9-]+-[0-9a-f]{12}-[0-9]+-[0-9]+',raw),raw)
    check(raw.startswith(f"posthoc-{x['tag']}-{x['sha'][:12]}-{x['layout']}-"),raw)
    root = cold.direct(base/raw)
    b = cold.read(root/'state.json')
    check(sha(b)==x['raw_sha'],raw)
    s=json.loads(b)
    item,=s['results']
    check(not any(s.get(k) for k in ('active','submission','formal_reserved','formal_batch')),raw)
    check(item['mode']=='rehearsal' and item['episode_id']==x['episode'] and item['sha256']==x['sha'],raw)
    name=item['run_id']
    check(re.fullmatch('rehearsal-[0-9a-f]{32}',name),name)
    prefix=f'published/runs/{name}/'
    packed=cold.read(store/(raw+'.json.zlib'))
    seal=sha(packed)
    done=cold.record(store/(raw+'.done'))
    check(seal==cold.read(store/(raw+'.sha256')).decode()==done['seal'] and done['raw']==raw,raw)
    data=json.loads(zlib.decompress(packed))
    check(data['raw']==raw and done['mode']=='apply',raw)
    links={}
    for src,dest,h,perm,stamp in data['duplicates']:
        check(dest.startswith(prefix) and re.fullmatch(cold.FRAME+'|'+cold.CALL,dest[len(prefix):]),dest)
        check(src not in links and src!=dest and re.fullmatch(cold.HEX,h),src)
        check((src.startswith(prefix) and re.fullmatch(cold.FRAME+'|'+cold.CALL,src[len(prefix):]))
              or re.fullmatch(cold.WORK+r'/[\w-]+/[\w-]+/[\w-]+\.png',src),src)
        links[src]=(dest[len(prefix):],h)
    return Replay(root,target,int(x['layout']),name,links,seal,sha((x['raw_sha']+seal).encode())),data['transport']


def validate_rpc(job,images,rpc):
    # The first archival layer references its original published files by relative name.
    virtual={job.prefix+k:v for k,v in images.items()}
    for k,(dst,h) in job.links.items():
        check(k not in virtual and sha(images[dst])==h,k)
        virtual[k]=images[dst]
    seen=set()
    for path,perm,ns,h,parts in rpc:
        check(path=='mcp.jsonl' or (path.startswith(job.prefix) and
              re.fullmatch(r'calls/\d+/response\.json',path[len(job.prefix):])),path)
        check(path not in seen and len(parts)%2==1 and not cold.present(job.root/path),path)
        seen.add(path)
        stream=hashlib.sha256()
        for i,val in enumerate(parts):
            stream.update(base64.b64encode(virtual[val]) if i%2 else val.encode('ascii'))
        check(stream.hexdigest()==h,path)


def pack_one(args):
    x,mode,base,store,target=args
    job,rpc=identify(x,base,store,target)
    pack=cold.direct(job.pack)
    stage=cold.direct(pack.with_suffix('.pending'))
    files,links,before=cold.scan(job)
    before+=cold.pack_cost(pack)+cold.pack_cost(stage)
    if cold.present(stage):
        check(mode in ('apply','restore') and not cold.present(pack),'pending archive')
        cold.hot(job,files,links)
        cold.remove_stage(stage)
    if not cold.present(pack):
        records,images=cold.hot(job,files,links)
        validate_rpc(job,images,rpc)
        if mode=='apply':
            cold.capacity(target,8*cold.GIB,sum(map(len,images.values())),4)
            payload,_,_=cold.codec.encode(records,list(images.values()),True)
            meta=dict(identity=job.identity,links=links,sha256=sha(payload),records=sha(json.dumps(records).encode()))
            buf=json.dumps(meta,sort_keys=True).encode()
            stage.mkdir(mode=0o700)
            cold.write_new(stage/'payload',payload)
            cold.write_new(stage/(sha(buf)+'.json'),buf)
            cold.sync(stage)
            del payload
            check(cold.reopen(job,stage)==(records,images,links),'staged archive mismatch')
            cost=sum(s.st_blocks*512 for s in files.values())+sum(cold.blocks(job.root/k) for k in links)
            if cold.pack_cost(stage)+8192>=cost:
                cold.remove_stage(stage)
            else:
                check(cold.scan(job)[:2]==(files,links),'inventory drift')
                cold.prove_hot_subset(job,files,links,records,images,links)
                stage.rename(pack)
                cold.sync(target)
    if cold.present(pack):
        records,images,stamps=cold.reopen(job,pack)
        validate_rpc(job,images,rpc)
        if cold.present(pack/'restore.part'):
            check(mode=='restore','interrupted restore')
            cold.regular(pack/'restore.part')
            (pack/'restore.part').unlink()
        if mode=='restore':
            for k in links:
                if links[k]!=stamps[k]:
                    os.utime(job.root/k,ns=(stamps[k],stamps[k]),follow_symlinks=False)
                    links[k]=stamps[k]
        cold.prove_hot_subset(job,files,links,records,images,stamps)
        if mode=='apply':
            cold.prune(job,files,links)
            check(cold.scan(job)[:2]==({},{}),'incomplete removal')
        elif mode=='verify':
            check(not files and not links,'partial archive')
        else:
            check(mode=='restore',mode)
            cold.capacity(job.root,8*cold.GIB,sum(map(len,images.values()))+4096*(len(stamps)+len(images)),4)
            cold.restore_tree(job,records,images,stamps,files,links)
            f,l,_=cold.scan(job)
            check(l==stamps and cold.hot(job,f,l)==(records,images),'failed restore')
            cold.prove_hot_subset(job,f,l,records,images,stamps)
            pack.rename(stage)
            cold.sync(target)
            cold.remove_stage(stage)
    check(sha(cold.read(job.root/'state.json'))==x['raw_sha'],'state drift')
    after=cold.scan(job)[2]+cold.pack_cost(pack)
    return dict(raw=x['raw'],action=mode,cold=cold.present(pack),before=before,after=after,net=before-after)


def selected():
    for name,plan in [('trials','retrospective'),('extension_trials','paired_extension')]:
        spec=cold.read(R/'configs'/(plan+'.json'))
        table=R/'eval/evolution'/(name+'.csv')
        if name=='extension_trials' and not table.exists():
            continue
        with table.open() as f:
            for x in csv.DictReader(f):
                check(x['plan_sha']==sha(spec) and int(x['layout']) in json.loads(spec)['layouts'],'plan')
                if x['clean']=='True' and (STORE/(x['raw']+'.done')).exists():
                    yield x


def main():
    p=argparse.ArgumentParser()
    p.add_argument('mode',choices=('apply','verify','restore'))
    p.add_argument('--jobs',type=int,choices=range(1,5),default=3)
    p.add_argument('--limit',type=int)
    a=p.parse_args()
    os.umask(0o077)
    os.nice(10)
    cold.direct(TARGET).mkdir(exist_ok=True)
    with (TARGET/'lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        rows=list(selected())[:a.limit]
        check(len({x['raw'] for x in rows})==len(rows),'repeated run')
        known={x['raw'] for x in rows}
        if a.limit is None:
            # Missing rows must never turn an incomplete inventory into a successful check.
            existing={p.name.removesuffix('.done').removesuffix('.pending')
                      for p in TARGET.glob('posthoc-*')}
            check(existing<=known,'restore the full replay index and first-layer receipts')
        if a.mode=='apply':
            rows=[x for x in rows if not (TARGET/(x['raw']+'.done')).exists()]
        jobs=[(x,a.mode,BASE,STORE,TARGET) for x in rows]
        total=0
        with ProcessPoolExecutor(max_workers=a.jobs) as pool:
            for i,r in enumerate(pool.map(pack_one,jobs),1):
                done=TARGET/(r['raw']+'.done')
                if a.mode=='apply' and r['cold']:
                    cold.write_new(done,json.dumps(r).encode())
                if a.mode=='restore':
                    done.unlink(missing_ok=True)
                if a.mode=='verify' and done.exists():
                    check(r['cold'] and cold.record(done)['after']==r['after'],'receipt mismatch')
                total+=r['net']
                print(i,len(rows),r['action'],r['cold'],total,flush=True)
        print('complete',a.mode,len(rows),total,flush=True)


if __name__=='__main__':
    main()
