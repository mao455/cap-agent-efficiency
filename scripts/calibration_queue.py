"""A finite queue for the frozen Astra development allocation. No resume or automatic retry."""
import os,sys,time,json,datetime,shutil,subprocess as sp,fcntl
from pathlib import Path
from astra import R,read,preflight,sha
sys.path.insert(0,str(R/'analysis'))
from astra_ledger import export
from receipts import read_session
from ledger import summarize
from frozen_audit import audit
PY=R/'runtime/rax/envs/host/bin/python'
PLAN=R/'configs/astra_calibration.json'
G=2**30
def note(event,**kv):
    now=datetime.datetime.now(datetime.UTC).isoformat()
    print(json.dumps(dict(utc=now,event=event,GiB=round(shutil.disk_usage(R).free/G,2),**kv)),flush=True)
def validate():
    spec=preflight()
    sp.run(['sha256sum','--quiet','-c','manifests/astra.sha256'],cwd=R,check=True)
    plan=read(PLAN)
    assert plan['model']==spec['model'] and plan['cli']==spec['cli']
    assert len({r[1] for r in plan['allocations']})==len(plan['allocations'])
    for label,tag,budget,effort in plan['allocations']:
        assert label in spec['pilot'] and tag.startswith('A-') and effort in ('xhigh','max') and budget in (8,16)
        idx=R/'runs-astra'/tag
        if not idx.is_dir():continue
        meta=read(idx/'start.json')
        assert (meta['episodes'],meta['effort'],meta['label'],meta['tag'])==(budget,effort,label,tag)
        assert meta['model']==plan['model'] and meta['cli']==plan['cli'] and meta['pilot_sha']==sha(R/'configs/astra.json')
        assert meta['patch_sha']==sha(R/'patches/astra-host.patch')
        if (idx/'protocol-stop.json').exists():raise RuntimeError('quarantine '+tag)
    return plan['allocations']
def close(index):
    tag=index.name
    marker=index/'archive-status.json'
    if marker.exists():return
    agg=read_session(index,True)
    row=summarize(index,[],[])
    assert row['usage_reconciled'] and row['responses']==agg['responses']
    if row['exit_code']!=0 or row['result_stage'] not in ('complete','no_delivery'):raise RuntimeError('operator review '+tag)
    assert audit(index)
    if row['result_stage']=='complete':
        assert row['full_layout_audit'] and row['formal_done']==150
        for kind,actions in [('frames',['apply','verify']),('transport',['apply','verify']),('calls',['apply','verify']),('transport',['verify'])]:
            for action in actions:
                sp.run([PY,'analysis/archive_'+kind+'.py',action,tag],cwd=R,check=True)
        assert summarize(index,[],[])['full_layout_audit']
    marker.write_text(json.dumps(dict(completed=row['formal_done'],stage=row['result_stage'],time=time.time())))
    note('verified',tag=tag,formal=row['formal_done'],wins=row['formal_wins'])
def main():
    os.chdir(R)
    os.umask(0o077)
    if sys.argv[1:]==['--check']:
        validate()
        note('validated',plan=sha(PLAN))
        return
    if sys.argv[1:]:raise SystemExit('expected --check or no arguments')
    with (R/'logs/astra-queue.lock').open('a') as f:
        fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        plan=validate()
        note('validated',plan=sha(PLAN))
        while True:
            if (R/'logs/hold-astra').exists():
                note('hold')
                return
            rows=export()['ledger']
            running=[]
            for r in rows:
                idx=R/'runs-astra'/r['tag']
                if (idx/'protocol-stop.json').exists():raise RuntimeError('quarantine '+idx.name)
                if (idx/'exit.json').exists():
                    close(idx)
                else:
                    if not sp.run(['systemctl','--user','is-active','--quiet','cap3-'+idx.name+'.scope']).returncode==0:
                        if not (idx/'exit.json').exists():raise RuntimeError('scope missing '+idx.name)
                    running.append(idx.name)
            waiting=[row for row in plan if not (R/'runs-astra'/row[1]).exists()]
            if not waiting and not running:
                export()
                sp.run([PY,'analysis/trace_audit.py'],check=True)
                note('complete')
                return
            note('observe',active=running,pending=len(waiting))
            if waiting and len(running)<2:
                free=shutil.disk_usage(R).free/G
                if free >= (105 if running else 58):
                    plan=validate()
                    label,tag,budget,effort=waiting[0]
                    if (R/'logs/hold-astra').exists():return
                    note('launch',tag=tag,effort=effort,budget=budget)
                    sp.run([PY,'scripts/astra_scope.py',label,tag,'--episodes',str(budget),'--effort',effort],check=True)
                    if not (R/'runs-astra'/tag/'start.json').exists():raise RuntimeError('launch verification failed')
                elif not running:
                    note('storage_review',pending=len(waiting))
                    return
            time.sleep(90)
if __name__=='__main__':main()
