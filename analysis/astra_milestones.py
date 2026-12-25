"""Map author decisions and independent program lifecycle to the usage receipts already recorded."""
import csv,os,datetime,sys
from collections import Counter
from ledger import R,read,stream,csvsave,author_start,token_report
from services.controller.supervisor import qualifying_rehearsal
def moment(t):
    return datetime.datetime.fromisoformat(t.replace('Z','+00:00')).timestamp()
def timeline(index):
    root=index/'session'
    records=read(root/'state.json')
    meta=read(index/'start.json')
    if not records or not meta:return []
    start=author_start(read(root/'agent-lifecycle.json'))
    if not start:return []
    calls=[]
    token_report(root,index.name,calls)
    if not calls:return []
    events=[]
    def add(t,event,episode=None,success=None,version=None):
        if not isinstance(t,(float,int)):return
        events.append((t,event,episode,success,version))
    # First explicit bundle digest in a returned tool item is an upper bound on registration time.
    versions={v['sha256'] for v in records.get('bundles',{}).values() if 'workspace_path' in v}
    for f in sorted((root/'codex-home/sessions').rglob('rollout-*.jsonl')):
        for row in stream(f):
            if not versions:break
            if row['type']!='response_item':continue
            item=row['payload']
            if item.get('type') not in ('function_call_output','custom_tool_call_output'):continue
            out=item.get('output','')
            if isinstance(out,list):out=' '.join(x.get('text','') for x in out if isinstance(x,dict))
            if not isinstance(out,str):continue
            for version in tuple(versions):
                if version in out:
                    add(moment(row['timestamp']),'first_digest_in_output',version=version)
                    versions.remove(version)
    for r in stream(root/'mcp.jsonl'):
        if r.get('event')=='episode_start' and r.get('mode')=='interactive':add(r['time'],'interactive_open',r['result']['episode_id'])
        if r.get('event')!='mcp_result' or r.get('tool') not in ('dexjoco_step','dexjoco_hold','dexjoco_status'):continue
        import json
        try:v=json.loads(r['result']['content'][0]['text'])
        except (ValueError,IndexError,KeyError,TypeError):continue
        if isinstance(v,dict) and v.get('task_complete') is True:
            add(r['time'],'task_complete_signal',v.get('episode_id'),True)
    for ident,v in records.get('bundles',{}).items():
        if 'workspace_path' in v:add(v.get('registered_at') or v.get('created_at') or v.get('registered') or v.get('created'),'register',version=v['sha256'])
    for r in [*records.get('results',[]),records.get('active') or {}]:
        evaluation=r.get('evaluation') or {}
        if r.get('mode')=='interactive':
            add(evaluation.get('decided_at_unix_s'),'interactive_evaluation',r.get('episode_id'),evaluation.get('task_complete'))
        if r.get('mode')!='rehearsal':continue
        add(r.get('started'),'rehearsal_open',r.get('episode_id'),version=r.get('sha256'))
        decision=evaluation.get('decided_at_unix_s')
        if decision and r.get('bundle') in records['bundles']:
            eligible=qualifying_rehearsal(r,r['bundle'],records['bundles'][r['bundle']])
            add(decision,'rehearsal_evaluation_qualified' if eligible else 'rehearsal_evaluation_error',r.get('episode_id'),r.get('task_complete'),r.get('sha256'))
    sub=records.get('submission') or {}
    add(sub.get('at'),'submitted',version=sub.get('sha256'))
    add((records.get('formal_batch') or {}).get('started'),'formal_start',version=sub.get('sha256'))
    add((records.get('formal_batch') or {}).get('finished'),'formal_end',version=sub.get('sha256'))
    seen=set()
    effort=read(root/'operator-input.json')['agent_effort']
    result=[]
    for t,e,i,won,h in sorted(events,key=lambda x:x[0]):
        if e=='task_complete_signal' and i in seen:continue
        if e=='task_complete_signal':seen.add(i)
        receipts=[x for x in calls if moment(x['at'])<=t]
        costs=Counter()
        for k in ['input_tokens','cached_input_tokens','output_tokens','reasoning_output_tokens']:
            costs[k]=sum(x[k] for x in receipts if x[k] is not None)
        result.append(dict(tag=index.name,model=meta['model'],effort=effort,task=meta['task'],budget=meta['episodes'],event=e,episode=i,success=won,program_sha=h,elapsed_s=round(t-start,3),utc=datetime.datetime.fromtimestamp(t,datetime.UTC).isoformat(),responses=len(receipts),uncached=costs['input_tokens']-costs['cached_input_tokens'],**costs))
    return result
def main():
    os.umask(0o077)
    all_events=[]
    for index in sorted((R/'runs-astra').glob('A-*')):
        all_events.extend(timeline(index))
    if all_events:csvsave(R/'eval/astra/milestones.csv',all_events)
    for row in all_events:print(row['tag'],row['event'],row['elapsed_s'],row['responses'],row['uncached'],row['output_tokens'])
if __name__=='__main__':main()
