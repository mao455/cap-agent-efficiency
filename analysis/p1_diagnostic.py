# Requires local development bundles with the original research labels.
"""Real, development-only postmortem, with immutable author code and fresh exploration resets."""
import os, sys, datetime, json, time, hashlib, shutil
from pathlib import Path
from ledger import R,read,csvsave,digest
from services.controller.backend import make_backend
from services.controller.config import Configuration
from services.controller.storage import verify,RUNTIME_SOURCE
from services.controller.sandbox import BundleSandbox
from services.controller.supervisor import Supervisor
from services.dexjoco.benchmark import validate_layouts

class RegisteredLoader(BundleSandbox):
    def command(self,*a,**kw):
        sdk=kw['sdk']
        assert sdk.read_bytes()==RUNTIME_SOURCE.read_bytes()
        src=sdk.read_text()
        anchor='    spec.loader.exec_module(module)'
        assert src.count(anchor)==1
        modified=sdk.with_name('registry_runtime.py')
        with modified.open('x') as out:
            out.write(src.replace(anchor,'    sys.modules[spec.name] = module\n'+anchor))
        kw['sdk']=modified
        return super().command(*a,**kw)

def run(runid):
    assert __debug__ and runid.isalnum()
    os.umask(0o077)
    runtime=R/'runtime/rax'
    os.environ['RAX_RUNTIME_ROOT']=str(runtime)
    for k in ('OPENROUTER_API_KEY','OPENAI_API_KEY','GEMINI_API_KEY','ANTHROPIC_API_KEY','RAX_MODEL_KEY','DEXJOCO_SOURCE','DEXJOCO_PYTHON','RAX_ARTIFACT_ROOT'):
        os.environ.pop(k,None)
    p=R/'configs/p1_diagnostic.json'
    spec=read(p)
    root=runtime/'auto-research'/('diagnostic-'+runid)
    root.mkdir(exist_ok=False)
    shutil.copyfile(p,root/'plan.json')
    rows=[]
    filename=R/'eval'/('p1_diagnostic_'+runid+'.csv')
    assert not filename.exists()
    for tag,arm,seeds in spec['cells']:
        assert tag in ('I02-01','I04-01') and arm in ('released','module_registry')
        idx=R/'runs'/tag
        assert (idx/'exit.json').exists()
        source=(idx/'session').resolve()
        d=read(source/'configuration.json')
        d.update(root=root/(tag+'-'+arm),exploration_seeds=seeds)
        cfg=Configuration.from_dict(d)
        assert not cfg.external_perception and not cfg.agent_formal and cfg.eval_seed==spec['collection']==0
        validate_layouts(cfg)
        state=read(source/'state.json')
        (m,)=[m for m in state['bundles'].values() if m.get('kind')!='agent_checkpoint']
        path=source/'bundles'/m['directory']
        verify(path,m)
        box=BundleSandbox if arm=='released' else RegisteredLoader
        supervisor=Supervisor(cfg,lambda:make_backend(cfg),runner_factory=box)
        try:
            ident,new=supervisor.register(path,workspace_path=m['workspace_path'])
            assert m['sha256']==new['sha256'] and m['files']==new['files']
            for lid in seeds:
                t=time.monotonic()
                r=supervisor.run(ident,formal=False)
                row=dict(tag=tag,arm=arm,layout=lid,program_sha=m['sha256'],run_id=r.get('run_id'),
                    episode_id=r.get('episode_id'),steps=r.get('end_step_id'),success=r.get('task_complete'),
                    reason=r.get('reason'),returncode=r.get('returncode'),wall_s=round(time.monotonic()-t,3),
                    diagnostic_id=root.name,plan_sha=digest(p))
                if r.get('episode_id'):
                    worlds=[s for f in (cfg.root/'native/results').glob('*/sim/operator_state.json')
                            if (s:=read(f))['episode_id']==r['episode_id']]
                    (s,)=worlds
                    assert s['layout_id']==lid and s['collection']==0 and s['official_seed']==1000+lid
                    assert s['reward']['native_success']==r['task_complete']
                    row['steps']=s['step_id']
                rows.append(row)
                csvsave(filename,rows)
                print(tag,arm,lid,row['reason'],row['steps'],row['success'],row['returncode'],flush=True)
                if r.get('task_complete') is None:raise RuntimeError(str(r.get('error'))[:500])
        finally:
            supervisor.close()
            verify(path,m)
if __name__=='__main__':run(sys.argv[1])
