"""Reproduce the task-blocked development allocation and audit actual workspaces."""
import hashlib, json, random, sys
from pathlib import Path
from pilot import R,digest,launch,methods,options
PLAN=R/'configs/workflow.json'
def read(p):
    return json.loads(p.read_text())
def tree_signature(root):
    wk=root/'agent-workspace'
    declared=read(root/'workspace-manifest.json')['files']
    files={f.relative_to(wk).as_posix():digest(f) for f in wk.rglob('*')
           if f.is_file() and not f.is_symlink() and '__pycache__' not in f.parts}
    assert all(files[k]==v['sha256'] for k,v in declared.items())
    assert not list((wk/'code').iterdir()) and not list((wk/'memory').iterdir())
    assert sum(k.endswith('terminal.jpg') for k in files)==3
    assert 'TASK.md' in files and 'MCP_CONTRACT.json' in files and 'api/runtime.py' in files
    return files
def plan():
    data={}
    for t in ['i4','b4']:
        groups={}
        for method in methods:
            idx=R/'runs'/('prep-'+method+'-'+t)
            assert read(idx/'exit.json')['code']==0
            meta=read(idx/'start.json')
            assert meta['method']==method and meta['prepare_only'] and meta['episodes']==4
            root=idx/'session'
            config=read(root/'configuration.json')
            del config['root']
            f=tree_signature(root)
            if method=='rax':
                original=f
                base=config
            else:
                assert base==config
                diff={k for k in set(f)|set(original) if f.get(k)!=original.get(k)}
                if method=='plain':
                    assert all(x.startswith('.agents/skills/') or x in ['START_PROMPT.md','AGENTS.md'] for x in diff),diff
                else:assert diff=={'AGENTS.md'},diff
            groups[method]=dict(agents=f['AGENTS.md'],start=f['START_PROMPT.md'],task=f['TASK.md'],
                 files=hashlib.sha256(json.dumps(f,sort_keys=True).encode()).hexdigest(),n=len(f))
        data[t]=groups
    seed=2026122503
    rng=random.Random(seed)
    blocks=['i4','b4']
    rng.shuffle(blocks)
    items=[]
    for t in blocks:
        arms=list(methods)
        rng.shuffle(arms)
        items.append(arms)
    order=[]
    for i in range(5):
        for b,t in enumerate(blocks):
            method=items[b][i]
            order.append([{'i4':'ipad4','b4':'bucket4'}[t],'D'+str(len(order)+1).zfill(2),method])
    return {'phase':'P3 development mechanism screen','seed':seed,'order':order,'preparations':data,
            'hashes':{k:digest(R/k) for k in ['configs/pilot.json','configs/pilot_extension.json','scripts/workflow_trial.py',
                      'scripts/controlled.py','patches/host-isolation.patch','data/p1_guidance.csv']}}
def validate():
    result=plan()
    assert result==read(PLAN)
    return result
if __name__=='__main__':
    if not __debug__:raise RuntimeError('assertions required')
    if sys.argv[1:]==['--freeze']:
        value=plan()
        with PLAN.open('x') as f:json.dump(value,f,indent=2)
    trial=validate()
    print(trial['order'],digest(PLAN),flush=True)
    if sys.argv[1:2]==['--run']:
        [(label,tag,method)]=[r for r in trial['order'] if r[1]==sys.argv[2]]
        launch(label,tag,False,method,digest(PLAN))
