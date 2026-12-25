"""Astra calibration. Always create a new original RAX Code Mode workspace."""
import argparse, datetime, hashlib, json, os, re, shutil, subprocess as sp, sys, time
from pathlib import Path
from validate_demos import R, check
rax=R/'upstream/rax'
runtime=R/'runtime/rax'
profile=R/'private/profiles'
binary=R/'runtime/codex180/node_modules/.bin/codex'
protocol=R/'configs/astra.json'
patch=R/'patches/astra-host.patch'
MODEL='gpt-6.3-astra'
VERSION='codex-cli 0.180.0'
def read(p):
    return json.loads(p.read_text())
def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
def run(*args):
    return sp.check_output(list(map(str,args)),cwd=rax,text=True).strip()
def preflight():
    if not __debug__:raise RuntimeError('Checks required')
    os.umask(0o077)
    os.environ['PATH']=str(binary.parent)+os.pathsep+os.environ['PATH']
    os.environ['RAX_RUNTIME_ROOT']=str(runtime)
    for k in list(os.environ):
        if k.startswith(('OPENAI_','ANTHROPIC_','OPENROUTER_','GEMINI_','DEXJOCO_')) or k in ('RAX_MODEL_KEY','RAX_ARTIFACT_ROOT'):
            os.environ.pop(k)
    spec=read(protocol)
    assert spec['model']==MODEL and run(binary,'--version')==VERSION==spec['cli']
    assert Path(shutil.which('codex')).resolve()==binary.resolve()
    assert run('git','rev-parse','HEAD')==spec['rax']
    assert run('git','-C','DexJoCo','rev-parse','HEAD')==spec['dex']
    assert not run('git','-C','DexJoCo','status','--porcelain','-uno')
    assert run('git','diff','HEAD')==patch.read_text().strip()
    auth=Path.home()/'.codex/auth.json'
    assert auth.is_file() and not (profile/'config.toml').exists()
    pf=profile/'astra.config.toml'
    settings='[rax]\nchatgpt_auth = '+json.dumps(str(auth))+'\nmodel = '+json.dumps(MODEL)+'\n'
    profile.mkdir(exist_ok=True,parents=True)
    if not pf.exists():
        with pf.open('x') as f:f.write(settings)
    assert pf.read_text()==settings
    return spec
def prepare(label,tag,probe=False,effort='xhigh',n=8):
    spec=preflight()
    assert re.fullmatch('A[A-Z0-9-]+',tag) and effort in ('xhigh','max') and n in (8,16,32)
    task=spec['pilot'][label][0]
    assert task not in spec['reserved_test']
    if not probe and shutil.disk_usage(R).free<55*2**30:raise RuntimeError('storage reserve')
    check(task)
    index=R/('private/qualification' if probe else 'runs-astra')/tag
    index.mkdir(parents=True,exist_ok=False)
    args=['runtime/envs/host/bin/python','scripts/configure_auto_research.py','--task',task,'--episodes',str(n)]
    for k,v in {**spec['settings'],'agent-effort':effort}.items():args+=['--'+k,str(v)]
    cfg=Path(run(*args))
    assert cfg.name=='operator-input.json' and cfg.parent.parent==runtime/'auto-research'
    d=read(cfg)
    assert d['task']==task and d['external_perception'] is False and not d.get('episode_reviews') and d['agent_formal'] is False and d['adaptation_source'] is None
    assert d['formal_episodes']==150 and d['formal_seed']==0 and d['exploration_seeds']==list(range(n))
    assert d['agent_cli']=='codex' and d['agent_effort']==effort and d['subagents']==0
    assert d['demonstration_context']=='terminal_state' and d['task_rules']=='public' and d['expert_demonstrations']==0 and d['observation_profile']=='rgbd' and d['exploration_envs']==1
    (index/'session').symlink_to(cfg.parent)
    meta=dict(tag=tag,method='rax',phase='qualification' if probe else 'Astra',started=datetime.datetime.now(datetime.UTC).isoformat(),label=label,session=cfg.parent.name,task=task,episodes=n,prepare_only=False,cli=VERSION,effort=effort,model=MODEL,profile='astra',provider='codex-chatgpt',config_sha=sha(cfg),patch_sha=sha(patch),pilot_sha=sha(protocol),config_command=args)
    (index/'start.json').write_text(json.dumps(meta,indent=1))
    return index,cfg
def launch(label,tag,effort='xhigh',n=8):
    if (R/'logs/hold-astra').exists():raise SystemExit('hold')
    index,cfg=prepare(label,tag,False,effort,n)
    cmd=['bash','scripts/start_auto_research_agent.sh','--config',str(cfg),'--provider-home',str(profile),'--profile','astra','--non-interactive']
    with (index/'launch.log').open('x') as f:
        from receipts import read_session
        result=sp.Popen(cmd,cwd=rax,stdin=sp.DEVNULL,stdout=f,stderr=sp.STDOUT)
        offsets={}
        try:
            while result.poll() is None:
                read_session(index,offsets=offsets)
                try:result.wait(timeout=2)
                except sp.TimeoutExpired:pass
        except BaseException:
            if result.poll() is None:
                result.terminate()
                result.wait()
            (index/'protocol-stop.json').write_text(json.dumps(dict(time=time.time(),code=result.returncode)))
            raise
    (index/'exit.json').write_text(json.dumps(dict(time=time.time(),code=result.returncode)))
    (index/'receipts.json').write_text(json.dumps(read_session(index,complete=True),indent=2))
    return result.returncode
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('label',choices=list(read(protocol)['pilot']))
    p.add_argument('tag')
    p.add_argument('--effort',choices=['xhigh','max'],default='xhigh')
    p.add_argument('--episodes',type=int,choices=[8,16,32],default=8)
    args=p.parse_args()
    sys.exit(launch(args.label,args.tag,args.effort,args.episodes))
