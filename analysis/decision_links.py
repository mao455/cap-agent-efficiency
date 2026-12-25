"""Build a private decision dataset. Separate write-ahead observations from delayed measurements."""
from pathlib import Path
from collections import defaultdict
import csv,os,sys,json,time,fcntl,subprocess as sp
from passive import save,sha
from ledger import R,digest,read,stream,csvsave
from astra_decisions import build
from astra_milestones import moment

P=R/'data/decision_study'
E=R/'eval/decisions'
def dump(path,items):
    save(path,b''.join((json.dumps(x,sort_keys=True)+'\n').encode() for x in items))
def by(rows,key):
    d={x[key]:x for x in rows}
    assert len(d)==len(rows)
    return d
def table(path):
    with path.open() as f:return list(csv.DictReader(f))
def link():
    os.umask(0o077)
    P.mkdir(exist_ok=True,parents=True)
    for rel,text in build().items():
        path=R/rel
        path.parent.mkdir(exist_ok=True,parents=True)
        save(path,text.encode())
    base=R/'data/decisions'
    actions=by(list(stream(base/'actions.jsonl')),'event_id')
    prefix=by(list(stream(base/'prefix.jsonl')),'event_id')
    facts=defaultdict(list)
    for r in stream(base/'evidence.jsonl'):facts[r['tag']].append(r)
    sessions=by(table(E/'summary.csv'),'tag')
    holdout=set(read(R/'configs/astra.json')['reserved_test'])
    assert all(x['task'] not in holdout for x in sessions.values())
    lookup={}
    for tag,row in sessions.items():
        idx=R/('runs-astra' if tag.startswith('A-') else 'runs-efficiency')/tag
        root=(idx/'session').resolve()

        f,=(root/'codex-home/sessions').rglob('rollout-*.jsonl')
        lookup[tag]=digest(f)
    assert actions.keys()==prefix.keys()
    inputs,decisions,targets=[],[],[]
    checkpoints=table(R/'eval/evolution/versions.csv')
    events=sorted(table(R/'eval/evolution/events.csv'), key=lambda r:float(r['at']))
    real={}
    episodes=table(E/'episodes.csv')
    for r in episodes:
        if r['receipt_line'] and r['mode']=='rehearsal':
            real[r['tag'],int(r['receipt_line']),r['ref']]=r
            if r['episode_id']:
                real[r['tag'],int(r['receipt_line']),r['episode_id']]=r
    tagged=defaultdict(list)
    for event,pr in prefix.items():
        task=sessions[pr['tag']]['task']
        a=actions[event]
        tag=a['tag']
        assert tag==pr['tag'] and pr['before_line']==a['first_line']
        cut=pr['before_line']
        src=[r for r in facts[tag] if r['line']<cut]
        assert all((v is None or v<cut) for k,v in pr.items() if k in ('last_output','last_message','last_image_line','last_evaluation_line','last_usage','remaining_line'))
        # Exclude identifiers, action text and future bills from the numerical view.
        keys=['calls','images','interactive_evaluations','interactive_success','messages','open_ids_seen','output_tokens',
              'pending_cells','qualified','receipts','registered','rehearsal_success','rehearsals','submitted','uncached','last_reported_remaining']
        x={k:pr[k] for k in keys}
        inp=dict(id=event,x=x,prior_evidence=len(src),evidence_through=max((r['line'] for r in src),default=0))
        inputs.append(inp)
        decisions.append(dict(id=event,labels=a['labels'],source_lines=a['call_lines']+a['message_lines']))
        tagged[tag].append(event)
        obs=pr['last_evaluation']
        if not obs or obs['kind']!='rehearsal' or pr['submitted']:continue
        ref=real.get((tag,pr['last_evaluation_line'],obs['ref']))
        if not ref:continue
        t=moment(a['utc'])
        if any(r['tag']==tag and r['event']=='submitted' and float(r['at'])<=t for r in events):continue
        # Limit one row per first response to each distinct rehearsal.
        if any(y['tag']==tag and y['after_receipt']==ref['receipt_line'] for y in targets):continue
        prior=[r for r in checkpoints if r['tag']==tag and r['sha']==ref['version']]
        if not prior:continue
        assert len(prior)==1 and prior[0]['kind']=='registered'
        same=next((r for r in events if r['tag']==tag and r['event']=='rehearsal_end' and r['eid']==ref['episode_id']),None)
        if not same:continue
        assert same['sha']==ref['version'] and float(same['at'])<=t
        nxt=next((y for y in events if y['tag']==tag and y['event'] in ('rehearsal_end','submitted') and float(y['at'])>t),None)
        # Later action and post hoc endpoints live only in the outcome file.
        destination=next((x for x in checkpoints if x['tag']==tag and nxt and x['sha']==nxt['sha']),None)
        left=prior[0]['posthoc_rate']
        right=destination['posthoc_rate'] if destination else ''
        delta=float(right)-float(left) if left and right else None
        prior_episodes=[r for r in episodes if r['tag']==tag and int(r['episode'])<=int(ref['episode'])]
        step_delta=None
        if nxt and all(r['steps'] for r in prior_episodes):
            step_delta=int(nxt['steps'])-sum(int(r['steps']) for r in prior_episodes)
        targets.append(dict(id=event,tag=tag,after_receipt=ref['receipt_line'],episode_id=ref['episode_id'],from_version=ref['version'],next_event=nxt['event'] if nxt else None,
             to_version=nxt['sha'] if nxt else None,changed=ref['version']!=nxt['sha'] if nxt else None,paired_rate_delta=delta,
             add_output=int(nxt['output_tokens'])-pr['output_tokens'] if nxt else None,
             add_uncached=int(nxt['uncached'])-pr['uncached'] if nxt else None,
             add_steps=step_delta))
    split=[]
    for task in sorted(set(x['task'] for x in sessions.values())):
        train=[t for t,s in sessions.items() if s['task']!=task]
        test=[t for t,s in sessions.items() if s['task']==task]
        assert set(train).isdisjoint(test)
        split.append(dict(validation_development_task=task,train_sessions=train,validation_sessions=test))
    dump(P/'inputs.jsonl',inputs)
    dump(P/'action.jsonl',decisions)
    dump(P/'development_folds.jsonl',split)
    dump(P/'sources.jsonl',[dict(tag=t,task=sessions[t]['task'],rollout_sha=lookup[t],responses=len(v)) for t,v in tagged.items()])
    csvsave(E/'later_version.csv',targets)
    # visible_choices.py separately refreshes its own tables after index.json changes.
    owned=['inputs','action','development_folds','sources']
    save(P/'index.json',json.dumps(dict(sessions=len(tagged),tasks=len(split),responses=len(inputs),after_rehearsal=len(targets),
        files={k+'.jsonl':digest(P/(k+'.jsonl')) for k in owned}),indent=2).encode())
    print(read(P/'index.json'),flush=True)
if __name__=='__main__':
    with (R/'logs/decision-links.lock').open('a') as f:
        fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        last=None
        while True:
            stamp=(digest(R/'eval/evolution/versions.csv'),digest(R/'eval/evolution/events.csv'),
                   tuple(sorted(str(p) for p in R.glob('runs-*/*/archive-status.json'))))
            if stamp!=last:
                link()
                last=stamp
            if '--watch' not in sys.argv or (R/'logs/stop-decisions').exists():break
            time.sleep(55)
