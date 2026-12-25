"""Prepare or launch a unique, unmodified Code Mode task with the pinned profile."""
from pathlib import Path
import subprocess as sp,os,json,sys,shutil,hashlib,argparse,time,datetime
from validate_demos import check,spec,R
rax=R/'upstream'/'rax'
runtime=R/'runtime'/'rax'
def run(*args):
    return sp.check_output(list(map(str,args)),cwd=rax,text=True).strip()
def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
extension=R/'configs/pilot_extension.json'
extra=json.loads(extension.read_text())['pilot']
assert not set(extra).intersection(spec['pilot'])
assert not any(task in spec['reserved_test'] for task,n in extra.values())
screen=R/'configs/screen.json'
screening=json.loads(screen.read_text())['pilot']
assert not set(screening).intersection(set(spec['pilot'])|set(extra))
assert all(task not in spec['reserved_test'] and n in (8,16) for task,n in screening.values())
options={**spec['pilot'],**extra,**screening}
methods=('rax','plain','early','flex','both')
def overlay(method):
    return R/'scripts'/('controlled.py' if method=='plain' else 'workflow_trial.py')
def launch(label,tag,prepare,method='rax',trial_sha=None):
    if not __debug__ or method not in methods:raise RuntimeError('invalid setup')
    os.umask(0o077)
    if R.name!='cap_round3':
        raise RuntimeError('Clone into cap_round3 to enable the isolation patch')
    task,n=options[label]
    if method not in ('rax','plain') and not prepare and trial_sha is None:
        raise ValueError('Use randomized plan for development interventions')
    stamp=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    assert tag.replace('-','').isalnum()
    if shutil.disk_usage(R).free < 55*1024**3: raise RuntimeError('review disk capacity before launching')
    os.environ['PATH']=str(R/'runtime/codex162/node_modules/.bin')+os.pathsep+os.environ['PATH']
    os.environ['RAX_RUNTIME_ROOT']=str(runtime)
    for key in ('OPENROUTER_API_KEY','OPENAI_API_KEY','GEMINI_API_KEY','ANTHROPIC_API_KEY','RAX_MODEL_KEY','DEXJOCO_SOURCE','DEXJOCO_PYTHON','RAX_ARTIFACT_ROOT'):
        os.environ.pop(key,None)
    assert run('git','rev-parse','HEAD')==spec['rax']
    assert run('git','-C','DexJoCo','rev-parse','HEAD')==spec['dex']
    assert not run('git','-C','DexJoCo','status','--porcelain','-uno')
    assert run('git','diff','HEAD')==(R/'patches/host-isolation.patch').read_text().strip()
    version=run('codex','--version')
    assert version==spec['cli'],version
    check(task)
    profile=R/'private/profiles'
    profile.mkdir(exist_ok=True,parents=True)
    auth=Path.home()/'.codex/auth.json'
    assert auth.is_file()
    profile_file=profile/'existing.config.toml'
    settings='[rax]\nchatgpt_auth = '+json.dumps(str(auth))+'\nmodel = '+json.dumps(spec['model'])+'\n'
    if not profile_file.exists():
        with profile_file.open('x') as f:f.write(settings)
    assert profile_file.read_text()==settings and not (profile/'config.toml').exists()
    index=R/'runs'/tag
    index.mkdir(parents=True,exist_ok=False)
    args=['runtime/envs/host/bin/python','scripts/configure_auto_research.py','--task',task,'--episodes',str(n)]
    for k,v in spec['settings'].items():args+=['--'+k,str(v)]
    cfg=Path(run(*args))
    assert cfg.name=='operator-input.json' and cfg.parent.parent==runtime/'auto-research'
    data=json.loads(cfg.read_text())
    assert data['task']==task and data['external_perception'] is False and data['agent_formal'] is False and data['adaptation_source'] is None
    assert data['formal_episodes']==150 and data['exploration_seeds']==list(range(n))
    (index/'session').symlink_to(cfg.parent)
    meta=dict(tag=tag,method=method,trial_sha=trial_sha,overlay_sha=digest(overlay(method)) if method!='rax' else None,started=stamp,label=label,session=cfg.parent.name,task=task,episodes=n,prepare_only=prepare,
              cli=version,model=spec['model'],profile='existing',provider='codex-chatgpt',config_sha=digest(cfg),
              patch_sha=digest(R/'patches/host-isolation.patch'),pilot_sha=digest(R/'configs/pilot.json'),extension_sha=digest(extension) if label in extra else None,screen_sha=digest(screen) if label in screening else None,config_command=args)
    (index/'start.json').write_text(json.dumps(meta,indent=1))
    print(tag,cfg,flush=True)
    cmd=['bash','scripts/start_auto_research_agent.sh','--config',str(cfg),'--provider-home',str(profile),
         '--profile','existing','--prepare-only' if prepare else '--non-interactive']
    if method=='plain':
        cmd=[str(runtime/'envs/host/bin/python'),str(R/'scripts/controlled.py'),*cmd[2:]]
    elif method!='rax':
        cmd=[str(runtime/'envs/host/bin/python'),str(overlay(method)),method,*cmd[2:]]
    with (index/'launch.log').open('x') as f:
        result=sp.run(cmd,cwd=rax,stdout=f,stderr=sp.STDOUT)
    (index/'exit.json').write_text(json.dumps(dict(time=time.time(),code=result.returncode)))
    sys.exit(result.returncode)
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('label',choices=list(options))
    p.add_argument('tag')
    p.add_argument('--prepare-only',action='store_true')
    p.add_argument('--method',choices=methods,default='rax')
    args=p.parse_args()
    launch(args.label,args.tag,args.prepare_only,args.method)
