"""Additional frozen version comparison. Independent of official scores and pilot estimators."""
from pathlib import Path
import os, math, time, sys, fcntl, json, shutil, itertools, re, csv, hashlib, subprocess
from retro import R, candidates, read, digest, replay, save, PLAN
from evolution import audit, csvsave
from version_bank import collect
from replay_archive import one, STORE

P=R/'configs/paired_extension.json'
F=R/'private/paired_extension'
OUT=R/'eval/evolution'
def exact(g,l):
    n=g+l
    return min(1,2*sum(math.comb(n,i) for i in range(min(g,l)+1))/2**n)

def trace(row):
    root=R/'runtime/rax/auto-research'/row['raw']
    log,=root.glob('published/runs/*/stdout.log')
    mc=log.with_name('mcp.jsonl')
    text=log.read_text(errors='replace')
    actions=[]
    with mc.open() as f:
        for line in f:
            r=json.loads(line)
            if r['event']=='mcp_request' and r['tool'] in ('dexjoco_step','dexjoco_hold'):
                actions.append((r['tool'],r['arguments']))
    def step(pat):
        m=re.search(r'^\d+ (\d+) \S+s '+pat,text,flags=re.M)
        return int(m.group(1)) if m else None
    return dict(raw=row['raw'],tag=row['tag'],sha=row['sha'],layout=int(row['layout']),steps=int(row['steps']),
        log_sha=digest(log),mcp_sha=digest(mc),motion_requests=len(actions),
        motion_sha=hashlib.sha256(json.dumps(actions,sort_keys=True,allow_nan=False).encode()).hexdigest() if actions else None,
        first_lost=step(r'\w+ grid lost'),first_stall=step(r'replan \d+ approach stalled'),exhausted=step('exhausted recovery attempts'),
        low=step('approach low_insert'),shorten=step('shorten reach'))

def prepare():
    assert __debug__
    subprocess.run(['sha256sum','--quiet','-c','manifests/paired_extension.sha256'],cwd=R,check=True)
    spec=read(P)
    idx=R/'runs-astra'/spec['tag']
    assert spec['collection']==0 and spec['tag']=='A-I08-01' and spec['layouts']==list(range(301,325))
    assert not set(spec['layouts']) & set(read(PLAN)['layouts'])
    assert read(idx/'archive-status.json')['stage']=='complete'
    assert read(idx/'start.json')['task']==spec['benchmark'] and spec['benchmark'] not in read(R/'configs/astra.json')['reserved_test']
    config=read(idx/'session/configuration.json')
    assert not set(config['exploration_seeds']) & set(spec['layouts'])
    from services.controller.config import Configuration
    assert Configuration.from_dict(config.copy()).formal_collection==1
    versions={r['manifest']['sha256']:r for r in collect(idx) if r['kind']=='registered'}
    a,b=spec['ordered_hashes']
    assert {a,b}==set(versions) and read(idx/'session/state.json')['submission']['sha256']==b
    assert config['eval_seed']==0
    from services.dexjoco.tasks import validate_layouts
    validate_layouts(spec['benchmark'],0,spec['layouts'])
    F.mkdir(exist_ok=True,parents=True)
    if not (F/'plan.json').exists():save(F/'plan.json',P.read_bytes())
    assert digest(F/'plan.json')==digest(P)
    return spec,idx,versions

def report(spec,idx,versions,archive=False):
    live={}
    rows=[x for r in versions.values() for x in audit(idx,r,live,plan=P,folder=F)]
    if not rows:return
    a,b=spec['ordered_hashes']
    trials={(x['layout'],x['sha']):x for x in rows}
    assert len(trials)==len(rows)
    logs={x['raw']:trace(x) for x in rows}
    csvsave(OUT/'extension_trials.csv',rows)
    csvsave(OUT/'extension_traces.csv',list(logs.values()))
    if archive:
        for row in rows:
            marker=STORE/(row['raw']+'.done')
            if not row['clean'] or marker.exists():continue
            result=one(row,'apply',extension=True)
            save(marker,json.dumps(result).encode())
    pairs=[]
    for layout in spec['layouts']:
        x,y=trials.get((layout,a)),trials.get((layout,b))
        if not (x and y):continue
        assert x['initial_live_sha']==y['initial_live_sha']
        pairs.append(dict(layout=layout,initial_live_sha=x['initial_live_sha'],before=x['raw'],after=y['raw'],
             clean=x['clean'] and y['clean'],first_win=x['success'],submitted_win=y['success'],
             first_stall=logs[x['raw']]['first_stall'],submitted_stall=logs[y['raw']]['first_stall'],
             steps_before=x['steps'],steps_after=y['steps']))
    if pairs:csvsave(OUT/'extension_pairs.csv',pairs)
    docs=['# 双臂解锁两份登记程序的追加复测','',
       '最早可提交版本和实际提交版本来自同一位已冻结的作者。发现首批八局中有两次改善后，另行固定开发集合 0 的布局 301 至 324。两版轮流先行，原版 RAX 独立启动，每局重新核对初始状态、SDK 和内容摘要。','',
       f'目前已核验 {len(rows)}/48 局，配对 {len(pairs)}/24。执行异常 {sum(not r["clean"] for r in rows)} 局。']
    if len(pairs)==24 and all(r['clean'] for r in pairs):
        g=sum(not r['first_win'] and r['submitted_win'] for r in pairs)
        l=sum(r['first_win'] and not r['submitted_win'] for r in pairs)
        docs+=['',f"首个合格版 {sum(r['first_win'] for r in pairs)}/24，实际提交版 {sum(r['submitted_win'] for r in pairs)}/24。改善 {g} 局，退步 {l} 局，配对分差 {(g-l)/24:+.1%}。在不同布局的分歧方向独立且等可能的假设下，精确双侧检验 p = {exact(g,l):.5g}。",
           '',f"首版有 {sum(r['first_stall'] is not None for r in pairs)} 局报告接近停滞，提交版有 {sum(r['submitted_stall'] is not None for r in pairs)} 局。日志事件单独用于描述。两版同时有多处变更，无法分离单一改动贡献。固定布局和一名作者限制了外推范围。"]
    docs+=['',f"合计 {sum(x['steps'] for x in rows):,} 控制步，逐局耗时之和 {sum(x['seconds'] for x in rows):,.1f} 秒，外部模型调用为零。与首批复测和正式评测分别统计。",'',
         '[预定条件](../configs/paired_extension.json) · [逐局原件索引](../eval/evolution/extension_trials.csv) · [配对](../eval/evolution/extension_pairs.csv) · [动作和日志](../eval/evolution/extension_traces.csv)']
    save(R/'reports/paired_extension.md',('\n'.join(docs)+'\n').encode())

def run():
    os.umask(0o077)
    os.environ['RAX_RUNTIME_ROOT']=str(R/'runtime/rax')
    for key in tuple(os.environ):
        if key.startswith(('OPENAI_','OPENROUTER_','GEMINI_','ANTHROPIC_','DEXJOCO_')) or key in ('RAX_MODEL_KEY','RAX_ARTIFACT_ROOT'):os.environ.pop(key)
    spec,idx,versions=prepare()
    with (F/'lock').open('a') as fd:
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        paths=candidates(idx)
        if '--check' in sys.argv:
            report(spec,idx,versions)
            return
        assert sys.argv[1:]==['--run']
        for i,layout in enumerate(spec['layouts']):
            for h in spec['ordered_hashes'][::1 if i%2==0 else -1]:
                dest=F/idx.name/h/(str(layout)+'.json')
                if dest.exists():continue
                while shutil.disk_usage(R).free<68*2**30 and not (F/'stop').exists():time.sleep(45)
                if (F/'stop').exists():return
                dest.parent.mkdir(parents=True,exist_ok=True)
                replay(idx,*paths[h],layout,dest,plan=P)
                report(spec,idx,versions,archive=True)
        report(spec,idx,versions,archive=True)
        print('complete')
if __name__=='__main__':run()
