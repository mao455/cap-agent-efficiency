"""Read-only, operator-side accounting. Includes failures and unfinished attempts."""
from pathlib import Path
import bisect, collections, datetime, time, csv, json, hashlib, sys, os, tempfile
R=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(R/'upstream/rax'))
TOKENS=('input_tokens','cached_input_tokens','cache_write_input_tokens','output_tokens','reasoning_output_tokens','total_tokens')
def read(path):
    try:return json.loads(path.read_text())
    except FileNotFoundError:return {}
def stream(path):
    if not path.exists():return
    with path.open() as f:
        for row in f:
            if not row.endswith('\n'):break
            yield json.loads(row)
def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
def csvsave(path,rows):
    with tempfile.NamedTemporaryFile(mode='w',dir=path.parent,delete=False) as f:
        w=csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for row in rows for k in row)))
        w.writeheader()
        w.writerows(rows)
    os.replace(f.name,path)
def author_start(life):
    return min((a['started_at'] for a in [*life.get('attempts',[]),life] if a.get('started_at')),default=None)
def token_report(root,tag,calls):
    usage=collections.Counter()
    ids=set()
    seen=set()
    end=None
    final={}
    images=0
    for f in sorted((root/'codex-home/sessions').rglob('rollout-*.jsonl')):
        for row in stream(f):
            p=row['payload']
            if row['type']=='response_item' and p.get('type') in ('custom_tool_call_output','function_call_output','message'):
                contents=p.get('output',p.get('content',[]))
                if isinstance(contents,list):
                    images+=sum(x.get('type') in ('input_image','image') for x in contents if isinstance(x,dict))
            if row['type']!='token_usage_record':continue
            key=(p['thread_id'],p['response_id'])
            if key in seen:continue
            ids.add(p['thread_id'])
            seen.add(key)
            vals={k:p['usage'].get(k) for k in TOKENS}
            usage.update({k:v for k,v in vals.items() if v is not None})
            end=datetime.datetime.fromisoformat(row['timestamp'].replace('Z','+00:00')).timestamp()
            final[p['thread_id']]=p['thread_token_usage']
            calls.append(dict(tag=tag,at=row['timestamp'],response_id=p['response_id'],**vals))
    consistent=all(sum(x.get(k,0) for x in final.values())==usage[k] for k in TOKENS) if seen else None
    return dict(responses=len(seen),threads=len(ids),usage_reconciled=consistent,
                **{k:usage.get(k) for k in TOKENS},images_in_visible_items=images,last_usage_time=end)
def attempt_rows(life,tag,calls):
    attempts=[*life.get('attempts',[]),life] if life else []
    starts=[a['started_at'] for a in attempts]
    assert starts==sorted(starts)
    bins=[[] for _ in starts]
    for row in calls:
        if row['tag']!=tag:continue
        t=datetime.datetime.fromisoformat(row['at'].replace('Z','+00:00')).timestamp()
        j=bisect.bisect_right(starts,t)-1
        assert j>=0,(tag,t,starts)
        bins[j].append(row)
    for i,(attempt,usage) in enumerate(zip(attempts,bins)):
        values={k:sum(r[k] for r in usage) if usage and all(r.get(k)!=None for r in usage) else None for k in TOKENS}
        yield dict(tag=tag,attempt=i+1,state=attempt.get('status'),start=starts[i],end=attempt.get('finished_at'),
                   agent_errors=len(attempt.get('agent_errors',[])),responses=len(usage),
                   first_receipt=usage[0]['at'] if usage else None,last_receipt=usage[-1]['at'] if usage else None,**values)
def summarize(index,calls,episodes,attempts=None):
    tag=index.name
    info=read(index/'start.json')
    if not info or info['prepare_only']:return
    root=(index/'session').resolve()
    assert root.parent==R/'runtime/rax/auto-research' and root.name==info['session']
    state=read(root/'state.json')
    life=read(root/'agent-lifecycle.json')
    conf=read(root/'operator-input.json')
    assert digest(root/'operator-input.json')==info['config_sha']
    assert conf['external_perception'] is False and conf['adaptation_source'] is None and conf['agent_formal'] is False
    report=token_report(root,tag,calls)
    launches=list(attempt_rows(life,tag,calls))
    if attempts is not None:attempts.extend(launches)
    results=state.get('results',[])
    by_id={r['episode_id']:r for r in results if r.get('episode_id')}
    requests=collections.Counter()
    for row in stream(root/'mcp.jsonl'):
        if row.get('event')=='mcp_request' and not str(row.get('request_id','')).startswith('supervisor-'):
            requests[row['tool']]+=1
    steps=collections.Counter()
    modes=collections.Counter()
    layout_ids=[]
    passed=[0,0,0]
    for pattern in ['native/results/*/sim/operator_state.json','formal-workers/episode-*/native/results/*/sim/operator_state.json']:
        for path in sorted(root.glob(pattern)):
            s=read(path)
            eid=s['episode_id']
            result=by_id.get(eid,{})
            mode=result.get('mode') or ('formal' if s['collection']==1 else (state.get('active') or {}).get('mode','unknown'))
            steps[mode]+=s['step_id']
            modes[mode]+=1
            if mode=='formal':
                layout_ids.append(s['layout_id'])
                assert (s['official_seed'],s['official_episode_index'])==divmod(s['layout_id'],50)
                if result.get('formal_outcome')=='success':passed[s['official_seed']]+=1
            row=dict(tag=tag,mode=mode,episode_id=eid,collection=s['collection'],layout=s['layout_id'],seed=s['official_seed'],
                     reset=s['official_episode_index']+1,steps=s['step_id'],fixed_preroll=30 if info['task']=='click_mouse' else 0,physics_s=round(s['step_id']*.02,3),
                     complete=result.get('task_complete',(result.get('evaluation') or {}).get('task_complete')),native_success=s['reward'].get('native_success'),reason=result.get('reason'),
                     outcome=result.get('formal_outcome'),bundle=result.get('bundle'),source=str(path.relative_to(root)))
            row.update({k:v for k,v in result.get('timing',{}).items() if k.endswith('_seconds') and isinstance(v,(int,float))})
            episodes.append(row)
    batch=state.get('formal_batch') or {}
    submitted=state.get('submission')
    checkpoint=state.get('exploration_checkpoint') or {}
    success=None
    audited=False
    done=(index/'exit.json').exists()
    final=read(root/'formal.json')
    status='authoring'
    if batch:status='evaluating'
    elif done:status='no_delivery' if report['responses'] else 'startup_failure'
    if batch.get('status')=='interrupted':status='interrupted'
    if tag=='M08-01' and life.get('status')=='stopped' and read(index/'exit.json').get('code')==130:status='user_interrupted'
    if batch.get('status')=='completed' and (root/'formal-scores.json').exists():
        status='complete'
        from services.controller.supervisor import qualifying_rehearsal
        from services.controller.storage import verify
        from services.scoring import formal_scores
        from services.controller.supervisor import formal_outcome
        assert batch['episode_count']==batch['completed_episodes']==150
        recorded=[r for r in results if r['mode']=='formal']
        assert sorted(r['formal_episode_index'] for r in recorded)==list(range(1,151))
        assert all(r['formal_outcome']==formal_outcome(r) and r['layout_id']==r['formal_episode_index']-1 and r['sha256']==batch['sha256'] for r in recorded)
        assert sum(r['formal_outcome']=='success' for r in recorded)==batch['success_count']
        assert submitted and checkpoint and batch['bundle']==(submitted.get('bundle') if isinstance(submitted,dict) else submitted)
        ident=batch['bundle']
        manifest=state['bundles'][ident]
        assert any(qualifying_rehearsal(r,ident,manifest) for r in results)
        verify(root/'bundles'/manifest['directory'],manifest)
        assert batch['sha256']==manifest['sha256']==submitted['sha256']
        scores=read(root/'formal-scores.json')
        assert scores==formal_scores(root,read(root/'published/formal_batch.json'))
        assert len(set(layout_ids))==len(layout_ids)
        if sorted(layout_ids)==list(range(150)):
            assert sum(passed)==batch['success_count']
            audited=True
        success=batch['success_count']/150
    end=batch.get('started') or life.get('finished_at') or read(index/'exit.json').get('time') or time.time()
    manual=[x for x in episodes if x['tag']==tag and x['mode']=='interactive']
    rehearse=[x for x in episodes if x['tag']==tag and x['mode']=='rehearsal']
    manual_success=sum(x['complete'] is True for x in manual)
    manual_success=max(manual_success,int(bool(state.get('interactive_success'))))
    inp=report.get('input_tokens')
    cached=report.get('cached_input_tokens')
    unused=info['episodes']-state.get('exploration_started',0)
    return dict(tag=tag,id=root.name,task=info['task'],n=info['episodes'],status=life.get('status'),budget_charged=state.get('exploration_started'),
                interactive=modes['interactive'],interactive_steps=steps['interactive'],rehearsal=modes['rehearsal'],rehearsal_steps=steps['rehearsal'],
                development_physics_s=round((steps['interactive']+steps['rehearsal'])*.02,3),
                motion_calls=requests['dexjoco_step']+requests['dexjoco_hold'],observe_calls=requests['dexjoco_observe'],preview_requests=requests['dexjoco_preview_run'],
                registered=sum(v.get('kind')!='agent_checkpoint' and 'workspace_path' in v for v in state.get('bundles',{}).values()),submitted=bool(submitted),frozen=bool(checkpoint),
                submitted_sha=batch.get('sha256'),formal_status=batch.get('status'),formal_done=batch.get('completed_episodes',0),formal_steps=steps['formal'],
                formal_errors=batch.get('error_count'),formal_wins=batch.get('success_count'),success_rate=success,
                method=info.get('method','rax'),phase=info.get('phase') or ('P3' if info.get('trial_sha') else 'P2' if info.get('screen_sha') else 'P1'),model=info['model'],cli=info['cli'],effort=conf.get('agent_effort'),
                by_seed='/'.join(map(str,passed)) if success is not None else None,full_layout_audit=audited,
                result_stage=status,unused=unused,manual_wins=manual_success,rehearsal_wins=sum(x['complete'] is True for x in rehearse),
                closed_without_rehearsal=bool(unused==0 and not rehearse and not submitted and done and len(manual)==info['episodes']),
                delivery_score=success if audited else (0 if status=='no_delivery' and not submitted and final.get('status')=='completed' and bool(checkpoint) and unused==0 else None),
                uncached_input_tokens=inp-cached if inp is not None and cached is not None else None,
                development_fixed_preroll_steps=(modes['interactive']+modes['rehearsal'])*30 if info['task']=='click_mouse' else 0,
                formal_wall_s=round(batch['finished']-batch['started'],2) if batch.get('finished') else None,
                formal_infrastructure_errors=batch.get('infrastructure_error_count'),
                operator_status=final.get('status'),exit_code=read(index/'exit.json').get('code'),
                development_wall_so_far=round(end-author_start(life),2) if author_start(life) is not None else None,
                launcher_attempts=1+len(life.get('attempts',[])) if life else 0,
                resumed=bool(life.get('resumed')),agent_error_count=sum(r['agent_errors'] for r in launches),
                last_launch_responses=launches[-1]['responses'] if launches else None,
                operations_intervention=bool(list(index.glob('interruption-*.json'))),
                auxiliary_calls=sum(x.get('calls',0) for x in state.get('usage',{}).values()),**report)
def main():
    calls,episodes,rows,attempts=[],[],[],[]
    for index in sorted((R/'runs').iterdir()):
        row=summarize(index,calls,episodes,attempts)
        if row:
            rows.append(row)
            print(row['tag'],row['status'],row['responses'],row['output_tokens'],row['usage_reconciled'],row['budget_charged'],row['interactive_steps'],row['rehearsal_steps'],row['submitted'],row['formal_done'],row['success_rate'])
    for name,data in [('calls',calls),('episodes',episodes),('attempts',attempts),('ledger',rows)]:csvsave(R/'eval'/(name+'.csv'),data)
if __name__=='__main__':main()
