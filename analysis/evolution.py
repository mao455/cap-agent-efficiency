"""Audit and link experimental measurements only on frozen development sessions."""
from collections import defaultdict,Counter
import csv,datetime,os,json,time,sys,re,subprocess as sp
from ledger import R,read,stream,digest,csvsave,author_start,token_report
from version_bank import BANK,closed,collect
from retro import D,PLAN,qualifying_rehearsal,verify
from passive import sha,save
from astra_milestones import moment
E=R/'eval/evolution'
def audit(idx,row,initial,*,plan=PLAN,folder=D):
    path=folder/idx.name/row['manifest']['sha256']
    source=read(idx/'session/configuration.json')
    for file in sorted(path.glob('[0-9]*.json')):
        x=read(file)
        lid=int(file.stem)
        assert x['plan_sha']==digest(plan)==digest(folder/'plan.json')
        assert x['tag']==idx.name and x['kind']==row['kind'] and x['task']==row['task']
        assert x['study']=='posthoc_only' and x['layout']==lid and lid in read(plan)['layouts']
        assert x['sha']==path.name and re.fullmatch('posthoc-'+idx.name+'-'+path.name[:12]+'-'+str(lid)+r'-\d+',x['raw'])
        root=R/'runtime/rax/auto-research'/x['raw']
        s=read(root/'state.json')
        cfg=s['configuration']
        assert cfg['exploration_seeds']==[lid] and lid not in source['exploration_seeds'] and cfg['eval_seed']==0
        for obj in (source,cfg):
            obj.pop('root',None)
            obj.pop('exploration_seeds',None)
        assert cfg==source
        source=read(idx/'session/configuration.json')
        assert not s.get('submission') and not s.get('formal_reserved') and not s.get('formal_batch') and not any(s['gemini_spend'].values()) and all(v['calls']==0 for v in s['usage'].values())
        r,=s['results']
        assert r['mode']=='rehearsal' and r['sha256']==x['sha'] and r['returncode']==x['returncode']
        clone=s['bundles'][r['bundle']]
        assert {k:clone[k] for k in row['manifest']}==row['manifest']
        verify(root/'bundles'/clone['directory'],clone)
        assert digest(root/r['container']/'runtime.py')==clone['runtime_sha256']
        op,=root.glob('native/results/*/sim/operator_state.json')
        o=read(op)
        assert x['state_sha']==digest(op)
        assert x['seed']==o['official_seed']==1000+lid and o['collection']==0 and o['layout_id']==lid
        assert x['episode']==r['episode_id']==o['episode_id']
        assert o['step_id']==r['evaluation']['step_id']==x['steps']
        assert o['reward']['native_success']==x['native_success']==r['task_complete']==r['evaluation']['task_complete']
        assert x['clean']==qualifying_rehearsal(r,r['bundle'],clone)
        assert x['success']==(x['clean'] and x['native_success'])
        p=op.parent/'private_goal_report.json'
        init=sha(json.dumps(read(p)['initial_live'],sort_keys=True).encode())
        assert initial.setdefault((idx.name,lid),init)==init
        yield dict(**x,initial_live_sha=init,goal_sha=digest(p),raw_sha=digest(root/'state.json'),receipt_sha=digest(file),
            simulator_s=round(.02*x['steps'],3),controller_s=r.get('timing',{}).get('controller_processing_seconds'))
def records(idx):
    root=idx/'session'
    st=read(root/'state.json')
    calls=[]
    usage=token_report(root,idx.name,calls)
    assert st.get('exploration_checkpoint') and usage['usage_reconciled']
    receipt=read(idx/'receipts.json')
    if not receipt:
        sys.path.insert(0,str(R/'scripts'))
        from receipts import read_session
        receipt=read_session(idx,True)
    assert receipt['model']=='gpt-6.3-astra' and usage['responses']==receipt['responses']
    assert all(usage[k]==receipt[k] for k in ('input_tokens','cached_input_tokens','output_tokens','reasoning_output_tokens','total_tokens'))
    t0=author_start(read(root/'agent-lifecycle.json'))
    episodes={r['episode_id']:r for r in st['results'] if r['mode'] in ('interactive','rehearsal') and r.get('episode_id')}
    opened={k:r['started'] for k,r in episodes.items() if r['mode']=='rehearsal'}
    steps=defaultdict(list)
    for x in stream(root/'mcp.jsonl'):
        if x.get('event')=='episode_start' and x['mode']=='interactive':
            opened[x['result']['episode_id']]=x['time']
        if x.get('event')!='mcp_result' or x['tool'] not in ('dexjoco_observe','dexjoco_step','dexjoco_hold','dexjoco_status'):continue
        try:
            q=json.loads(x['result']['content'][0]['text'])
            steps[q['episode_id']].append((x['time'],q['step_id']))
        except (KeyError,IndexError,ValueError,TypeError):pass
    for k,r in episodes.items():
        v=r.get('evaluation') or {}
        if v.get('decided_at_unix_s'):steps[k].append((v['decided_at_unix_s'],v['step_id']))
    outputs=[]
    intervals=[]
    for p in sorted((root/'codex-home/sessions').rglob('rollout-*.jsonl')):
        for i,x in enumerate(stream(p),1):
            v=x['payload']
            if x['type']=='event_msg' and v.get('type')=='item_completed' and v['item'].get('type') in ('CommandExecution','McpToolCall','ImageView'):
                if v.get('started_at_ms') and v.get('completed_at_ms'):
                    intervals.append((v['started_at_ms']/1000,v['completed_at_ms']/1000))
            if x['type']!='response_item' or v.get('type') not in ('function_call_output','custom_tool_call_output'):continue
            raw=v.get('output')
            if isinstance(raw,list):raw='\n'.join(y.get('text','') for y in raw if isinstance(y,dict))
            if isinstance(raw,str):outputs.append((moment(x['timestamp']),i,raw))
    def cost(t):
        if t is None:return {}
        receipts=[x for x in calls if moment(x['at'])<=t]
        tokens={}
        for k in ('input_tokens','cached_input_tokens','output_tokens','reasoning_output_tokens','total_tokens'):
            tokens[k]=sum(x[k] for x in receipts) if all(x[k] is not None for x in receipts) else None
        ticks=Counter()
        n=Counter()
        for eid,r in episodes.items():
            if opened.get(eid,float('inf'))<=t:n[r['mode']]+=1
            ticks[r['mode']]+=max((v for u,v in steps[eid] if u<=t),default=0)
        tool=0
        end=t0
        for a,b in sorted(intervals):
            if a>=t:break
            tool+=max(0,min(t,b)-max(end,a))
            end=max(end,b)
        return dict(at=t,elapsed_s=round(t-t0,3),tool_union_s=round(tool,3),model_compute_s=None,
            responses=len(receipts),uncached=tokens['input_tokens']-tokens['cached_input_tokens'],**tokens,
            interactive=n['interactive'],rehearsal=n['rehearsal'],opened=sum(n.values()),interactive_steps=ticks['interactive'],
            rehearsal_steps=ticks['rehearsal'],steps=sum(ticks.values()),physics_s=round(.02*sum(ticks.values()),2))
    return st,episodes,outputs,cost
def analyze_session(idx,initial):
    versions=collect(idx)
    st,episodes,outputs,cost=records(idx)
    tag=idx.name
    spec=read(idx/'start.json')
    origin=dict(tag=tag,task=spec['task'],model=spec['model'],effort=spec['effort'],budget=spec['episodes'],phase=spec['phase'])
    sub=st.get('submission') or {}
    trials=[]
    per={}
    info=[]
    milestones=[]
    qualified={}
    for eid,r in episodes.items():
        dec=r.get('evaluation') or {}
        t=dec.get('decided_at_unix_s')
        if t is None:continue
        h=r.get('sha256')
        good=r['mode']=='rehearsal' and qualifying_rehearsal(r,r['bundle'],st['bundles'][r['bundle']])
        if good:qualified.setdefault(h,t)
        matches=[(ts,line) for ts,line,txt in outputs if ts>=t and (eid in txt or (r.get('run_id') and r['run_id'] in txt))]
        vis,line=min(matches,default=(None,None))
        milestones.append(dict(**origin,event=r['mode']+'_end',eid=eid,sha=h,task_complete=dec['task_complete'],
            qualifying=good,first_output_ref=vis,ref_line=line,**cost(t)))
    for row in versions:
        m=row['manifest']
        h=m['sha256']
        t=row['observed_by']
        clock=row['clock_source']
        line=None
        if row['kind']=='registered':
            t,line=min(((u,i) for u,i,s in outputs if h in s),default=(None,None))
            clock='digest_visible' if t else 'unknown'
            early=min((r['started'] for r in episodes.values() if r.get('sha256')==h),default=None)
            if early and (not t or early<t):t,clock,line=early,'first_run_bound',None
        a=list(audit(idx,row,initial))
        per[h]={x['layout']:x for x in a}
        trials.extend(a)
        errs=sum(not x['clean'] for x in a)
        finished=len(a)==len(read(PLAN)['layouts'])
        wins=sum(x['success'] for x in a)
        info.append(dict(**origin,kind=row['kind'],sha=h,source=row['source'],code_sha=row['code_sha'],time_basis=clock,visible_line=line,
            eligible_at=qualified.get(h),submitted=h==sub.get('sha256'),posthoc_completed=len(a),posthoc_clean_errors=errs,
            posthoc_wins=wins,posthoc_rate=wins/len(a) if finished and not errs else None,**cost(t)))
    if sub:milestones.append(dict(**origin,event='submitted',sha=sub['sha256'],**cost(sub['at'])))
    order=sorted(info,key=lambda x:x.get('at',float('inf')))
    for j,x in enumerate(order):x['version']=j+1
    pairs=[]
    choices=[]
    for l,r in zip(order,order[1:]):
        a,b=per[l['sha']],per[r['sha']]
        common=sorted(set(a)&set(b))
        valid=[i for i in common if a[i]['clean'] and b[i]['clean']]
        gains=sum(not a[i]['success'] and b[i]['success'] for i in valid)
        losses=sum(a[i]['success'] and not b[i]['success'] for i in valid)
        m,n=(next(x['manifest']['files'] for x in versions if x['manifest']['sha256']==y['sha']) for y in [l,r])
        changed=sorted(k for k in set(m)|set(n) if m.get(k)!=n.get(k))
        pairs.append(dict(**origin,before=l['sha'],after=r['sha'],changed='|'.join(changed),paired=len(common),clean_pairs=len(valid),
            gains=gains,losses=losses,net_rate=(gains-losses)/len(valid) if len(valid)==len(read(PLAN)['layouts']) else None,
            **{'delta_'+k:r[k]-l[k] if k in l and k in r else None for k in ('elapsed_s','uncached','output_tokens','opened','steps')}))
    rate={x['sha']:x['posthoc_rate'] for x in order}
    first=None
    for x in sorted(milestones,key=lambda v:v['at']):
        if x['event'] not in ('rehearsal_end','submitted'):continue
        t=x['at']
        feasible=sorted([h for h,u in qualified.items() if u<=t],key=lambda h:qualified[h])
        if first is None and feasible:first=feasible[0]
        ref=[h for h in feasible if any(y.get('sha')==h and y.get('qualifying') and (y.get('first_output_ref') or float('inf'))<=t for y in milestones)]
        best=max(rate[h] for h in feasible) if feasible and all(rate[h]!=None for h in feasible) else None
        chosen=x['sha'] if x['event']=='submitted' else None
        choices.append(dict(**origin,**cost(t),event=x['event'],eligible='|'.join(feasible),output_referenced='|'.join(ref),first_clean=first,
            first_clean_posthoc=rate.get(first),last_clean=feasible[-1] if feasible else None,last_clean_posthoc=rate.get(feasible[-1]) if feasible else None,
            actual_submission=chosen,actual_posthoc=rate.get(chosen),oracle_eligible_posthoc=best))
    return dict(versions=order,trials=trials,pairs=pairs,choices=choices,events=milestones)
def export():
    assert __debug__
    os.umask(0o077)
    E.mkdir(exist_ok=True,parents=True)
    tables=defaultdict(list)
    initial={}
    for idx in closed():
        if not (R/'private/evolution'/idx.name/'closed.json').exists():continue
        for k,rows in analyze_session(idx,initial).items():tables[k].extend(rows)
    for k,rows in tables.items():
        if rows:csvsave(E/(k+'.csv'),rows)
    print('verified', {k:len(v) for k,v in tables.items()},flush=True)
    return tables
if __name__=='__main__':export()
