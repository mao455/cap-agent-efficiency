"""Operator only. One independent supervisor per replay, no writes to author sessions."""
import sys,os,json,time,hashlib,shutil,fcntl,subprocess,datetime,tempfile
from pathlib import Path
from ledger import R,read,digest,summarize
from services.controller.backend import make_backend
from services.controller.config import Configuration
from services.controller.storage import verify,persist
from services.controller.supervisor import Supervisor,qualifying_rehearsal
from services.dexjoco.benchmark import validate_layouts
from passive import save
PLAN=R/'configs/retrospective.json'
D=R/'private/retro'
def candidates(idx):
    base=idx/'session'
    state=read(base/'state.json')
    info=read(idx/'start.json')
    assert info['model']=='gpt-6.3-astra' and state['exploration_checkpoint'] and read(idx/'exit.json')['code']==0
    assert (idx/'receipts.json').is_file() and not (idx/'protocol-stop.json').exists()
    assert digest(base/'operator-input.json')==info['config_sha']
    if state.get('submission'):
        assert state['formal_batch']['status']=='completed' and state['formal_batch']['completed_episodes']==150
    versions={}
    for m in state['bundles'].values():
        if m.get('kind')=='agent_checkpoint' or 'workspace_path' not in m or 'controller.py' not in m['files']:continue
        path=base.resolve()/'bundles'/m['directory']
        verify(path,m)
        versions[m['sha256']]=(path,m)
    return versions
def replay(idx,path,m,lid,dest,kind='registered',*,plan=PLAN):
    assert __debug__ and lid in read(plan)['layouts']
    source=idx/'session'
    d=read(source/'configuration.json')
    assert d['eval_seed']==0 and not d['external_perception'] and not d['agent_formal'] and not d['adaptation_source']
    assert lid not in d['exploration_seeds'] and lid>=200
    root=R/'runtime/rax/auto-research'/('posthoc-'+idx.name+'-'+m['sha256'][:12]+'-'+str(lid)+'-'+str(time.time_ns()))
    d.update(root=root,exploration_seeds=[lid])
    cfg=Configuration.from_dict(d)
    validate_layouts(cfg)
    verify(path,m)
    assert not root.exists()
    sup=Supervisor(cfg,lambda:make_backend(cfg))
    try:
        ident,new=sup.register(path,workspace_path=m['workspace_path'])
        assert new['sha256']==m['sha256'] and new['files']==m['files']
        t=time.time()
        result=sup.run(ident,formal=False)
        assert result['mode']=='rehearsal'
        sims=list(root.glob('native/results/*/sim/operator_state.json'))
        if len(sims)!=1:raise RuntimeError('missing simulator evidence '+str(root))
        s=read(sims[0])
        assert s['episode_id']==result['episode_id'] and s['collection']==0 and s['layout_id']==lid and s['official_seed']==lid+1000
        assert s['reward']['native_success']==result['task_complete']
        ok=qualifying_rehearsal(result,ident,new)
        row=dict(study='posthoc_only',kind=kind,plan_sha=digest(plan),tag=idx.name,task=cfg.task,sha=m['sha256'],layout=lid,seed=s['official_seed'],steps=s['step_id'],returncode=result.get('returncode'),clean=ok,success=bool(ok and result['task_complete']),reason=result.get('reason'),native_success=s['reward']['native_success'],seconds=round(time.time()-t,3),episode=result['episode_id'],raw=root.name,state_sha=digest(sims[0]))
        persist(dest,row)
        print(idx.name,m['sha256'][:10],lid,ok,row['success'],s['step_id'],row['seconds'],flush=True)
    finally:
        sup.close()
        verify(path,m)
def run():
    assert __debug__
    os.umask(0o077)
    os.environ['RAX_RUNTIME_ROOT']=str(R/'runtime/rax')
    for key in tuple(os.environ):
        if key.startswith(('OPENAI_','OPENROUTER_','GEMINI_','ANTHROPIC_','DEXJOCO_')) or key in ('RAX_MODEL_KEY','RAX_ARTIFACT_ROOT'):os.environ.pop(key)
    D.mkdir(exist_ok=True,parents=True)
    plan=read(PLAN)
    with (D/'queue.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if not (D/'plan.json').exists():save(D/'plan.json',PLAN.read_bytes())
        assert digest(PLAN)==digest(D/'plan.json')
        while True:
            jobs=[]
            for idx in sorted((R/'runs-astra').glob('A-*'))+sorted((R/'runs-efficiency').glob('E-*')):
                if not (idx/'archive-status.json').exists() or not read(idx/'session/state.json').get('exploration_checkpoint'):continue
                versions=candidates(idx)
                for j,lid in enumerate(plan['layouts']):
                    keys=sorted(versions)
                    if not keys:continue
                    pos=j%len(keys)
                    for k,h in enumerate(keys[pos:]+keys[:pos]):
                        dest=D/idx.name/h/(str(lid)+'.json')
                        if dest.exists():
                            assert read(dest)['plan_sha']==digest(PLAN)
                            continue
                        jobs.append((j,idx.name,k,idx,h,lid,dest,versions[h]))
            if (D/'stop').exists():break
            if not jobs:
                if '--watch' not in sys.argv:break
                time.sleep(40)
                continue
            if shutil.disk_usage(R).free<55*2**30:
                time.sleep(60)
                continue
            _,_,_,idx,h,lid,dest,(path,m)=min(jobs)
            dest.parent.mkdir(exist_ok=True,parents=True)
            replay(idx,path,m,lid,dest)
if __name__=='__main__':run()
