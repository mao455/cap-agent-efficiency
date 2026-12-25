"""Independent follow-on allocation. No writes to original calibration configs, sessions or queue."""
import datetime,fcntl,hashlib,json,os,shutil,subprocess as sp,sys,time
from pathlib import Path
from astra import R,MODEL,VERSION,preflight,profile,patch,protocol,runtime,rax,run,sha,read
from validate_demos import check
from receipts import read_session
sys.path.insert(0,str(R/'analysis'))
from ledger import summarize,csvsave
from frozen_audit import audit
PY=R/'runtime/rax/envs/host/bin/python'
PLAN=R/'configs/efficiency.json'
PARENT=R/'configs/astra_calibration.json'
OUT=R/'runs-efficiency'
def validate():
    assert __debug__
    sp.run(['sha256sum','--check','--quiet','manifests/astra.sha256'],check=True,cwd=R)
    sp.run(['sha256sum','--check','--quiet','manifests/efficiency.sha256'],check=True,cwd=R)
    base=preflight()
    spec=read(PLAN)
    assert spec['model']==MODEL and spec['effort']=='xhigh' and spec['cli']==VERSION
    assert spec['stage']=='E1' and len(set(x[0] for x in spec['allocations']))==len(spec['allocations'])
    for tag,task,episodes in spec['allocations']:
        assert task not in base['reserved_test'] and task in ({a[0] for a in base['pilot'].values()}|set(base['reserve_development']))
        assert tag.startswith('E-') and episodes in (2,4,8)
    for task in set(x[1] for x in spec['allocations']):check(task)
    return spec['allocations']
def ready():
    for _,tag,n,e in read(PARENT)['allocations']:
        idx=R/'runs-astra'/tag
        if not (idx/'archive-status.json').is_file():return False
        x=read(idx/'start.json')
        assert x['model']==MODEL and x['cli']==VERSION and x['effort']==e and x['episodes']==n
        assert read(idx/'exit.json')['code']==0 and not (idx/'protocol-stop.json').exists()
        assert read(idx/'archive-status.json')['stage'] in ('complete','no_delivery')
    return True
def held():
    return any((R/'logs'/n).exists() for n in ['hold-astra','hold-efficiency'])
def build(task,n):
    d=preflight()
    assert task not in d['reserved_test']
    args=['runtime/envs/host/bin/python','scripts/configure_auto_research.py','--task',task,'--episodes',str(n)]
    for k,v in d['settings'].items():args+=['--'+k,str(v)]
    path=Path(run(*args))
    assert path.name=='operator-input.json' and path.parent.parent==runtime/'auto-research'
    obj=read(path)
    assert obj['task']==task and obj['exploration_seeds']==list(range(n)) and obj['formal_episodes']==150
    assert obj['agent_effort']=='xhigh' and obj['agent_cli']=='codex' and obj['formal_seed']==0 and obj['formal_workers']==4
    assert obj['agent_formal'] is False and obj['adaptation_source'] is None and obj['external_perception'] is False
    assert not obj.get('episode_reviews') and obj['subagents']==0
    assert obj['demonstration_context']=='terminal_state' and obj['task_rules']=='public' and obj['expert_demonstrations']==0
    assert obj['observation_profile']=='rgbd' and obj['exploration_envs']==1
    return args,path
def launch(tag,task,n):
    assert [tag,task,n] in validate() and ready() and not held() and shutil.disk_usage(R).free>=58*2**30
    idx=OUT/tag
    idx.mkdir(mode=0o700,exist_ok=False)
    args,path=build(task,n)
    (idx/'session').symlink_to(path.parent)
    meta=dict(tag=tag,method='rax',phase='E1',started=datetime.datetime.now(datetime.UTC).isoformat(),label=tag,
        session=path.parent.name,task=task,episodes=n,prepare_only=False,cli=VERSION,effort='xhigh',model=MODEL,
        profile='astra',provider='codex-chatgpt',config_sha=sha(path),patch_sha=sha(patch),pilot_sha=sha(protocol),
        config_command=args,allocation_sha=sha(PLAN))
    (idx/'start.json').write_text(json.dumps(meta,indent=1))
    cmd=['bash','scripts/start_auto_research_agent.sh','--config',str(path),'--provider-home',str(profile),'--profile','astra','--non-interactive']
    with (idx/'launch.log').open('x') as f:
        p=sp.Popen(cmd,cwd=rax,stdin=sp.DEVNULL,stdout=f,stderr=sp.STDOUT)
        try:
            offsets={}
            while p.poll() is None:
                read_session(idx,offsets=offsets)
                try:p.wait(timeout=2)
                except sp.TimeoutExpired:pass
            (idx/'exit.json').write_text(json.dumps(dict(time=time.time(),code=p.returncode)))
            (idx/'receipts.json').write_text(json.dumps(read_session(idx,True),indent=2))
            assert p.returncode==0
        except BaseException:
            if p.poll() is None:
                p.terminate()
                p.wait()
            (idx/'protocol-stop.json').write_text(json.dumps(dict(time=time.time(),code=p.returncode)))
            raise
def close(idx):
    assert not (idx/'protocol-stop.json').exists() and read(idx/'exit.json')['code']==0
    row=summarize(idx,[],[])
    assert row['usage_reconciled'] and read_session(idx,True)['responses']==row['responses'] and audit(idx)
    assert row['result_stage']=='no_delivery' or (row['result_stage']=='complete' and row['full_layout_audit'])
    if row['result_stage']=='complete':
        for kind,actions in [('frames',['apply','verify']),('transport',['apply','verify']),('calls',['apply','verify']),('transport',['verify'])]:
            for action in actions:sp.run([PY,'analysis/archive_'+kind+'.py',action,idx.name],cwd=R,check=True)
    (idx/'archive-status.json').write_text(json.dumps(dict(completed=row['formal_done'],stage=row['result_stage'],time=time.time())))
def export():
    folder=R/'eval/efficiency_stage'
    folder.mkdir(exist_ok=True,parents=True)
    calls,rows,episodes,attempts,files=[],[],[],[],[]
    for idx in sorted(OUT.glob('E-*')):
        if not (idx/'start.json').is_file():continue
        rows.append(summarize(idx,calls,episodes,attempts))
        if (idx/'exit.json').is_file():files.extend(audit(idx))
    for name,data in [('calls',calls),('ledger',rows),('episodes',episodes),('attempts',attempts),('inventory',files)]:
        if data:csvsave(folder/(name+'.csv'),data)
def main():
    os.umask(0o077)
    os.chdir(R)
    plan=validate()
    if sys.argv[1:]==['--check']:
        print('E1',len(plan),'ready',ready(),'held',held())
        return
    assert sys.argv[1:]==['--watch']
    with (R/'logs/efficiency.lock').open('a') as f:
        fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        OUT.mkdir(exist_ok=True,parents=True)
        print('waiting for normal closure of calibration',flush=True)
        for tag,task,n in plan:
            idx=OUT/tag
            if (idx/'archive-status.json').exists():continue
            while not ready() or shutil.disk_usage(R).free<58*2**30:
                if held():return
                time.sleep(90)
            if held():return
            if not idx.exists():
                print('launch',tag,task,n,flush=True)
                launch(tag,task,n)
            close(idx)
            export()
        print('E1 complete',flush=True)
if __name__=='__main__':main()
