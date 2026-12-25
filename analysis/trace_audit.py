"""Audit public conversation events only. Never decode reasoning or internal compaction payloads."""
from ledger import R,stream,read,csvsave,digest
from pathlib import Path
from collections import Counter
import hashlib,base64,datetime,json,os,re
def sha(b):return hashlib.sha256(b).hexdigest()
def images(content):
    if not isinstance(content,list):return
    for obj in content:
        if not isinstance(obj,dict) or obj.get('type') not in ('input_image','image'):continue
        dat=obj.get('data') or str(obj.get('image_url','')).partition(',')[2]
        if dat:yield sha(base64.b64decode(dat,validate=True))
def analyze(index,events,chain):
    root=index/'session'
    meta=read(index/'start.json')
    if not meta or meta['prepare_only']:return
    w=root/'agent-workspace'
    if not (w/'MCP_CONTRACT.json').exists():return
    contract=read(w/'MCP_CONTRACT.json')
    declared=read(root/'workspace-manifest.json').get('files',{})
    changed=[k for k,v in declared.items() if not (w/k).is_file() or digest(w/k)!=v['sha256']]
    demos={digest(f) for f in (w/'runtime/demonstrations').rglob('terminal.jpg')}
    mcp=Counter()
    frozen=Counter()
    first={}
    for row in stream(root/'mcp.jsonl'):
        if row.get('event')!='mcp_result':continue
        operator=str(row.get('request_id','')).startswith('supervisor-')
        for h in images(row['result'].get('content')):
            if operator:frozen[h]+=1
            else:
                mcp[h]+=1
                first.setdefault(h,(row.get('tool'),row['time']))
    visible=Counter()
    cnt=Counter()
    seen=set()
    identity=set()
    last=None
    pending=[]
    prev=0
    segment=None
    for f in (root/'codex-home/sessions').rglob('rollout-*.jsonl'):
        for line,row in enumerate(stream(f),1):
            t,x=row['type'],row['payload']
            if t=='session_meta':cnt['metadata']+=1
            if t=='turn_context':identity.add((x.get('model'),x.get('effort')))
            if t=='compacted':
                cnt['compactions']+=1
                types=Counter(item.get('type') for item in (x.get('replacement_history') or []))
                pending.append(line)
                segment=dict(tag=index.name,line=line,prior_input=prev,history_messages=types['message'],history_tool_outputs=types['function_call_output']+types['custom_tool_call_output'],history_compaction=types['compaction'],subsequent_memory_mentions=0,subsequent_images=0,subsequent_tool_calls=0)
                events.append(segment)
                continue
            if t=='token_usage_record':
                key=x['thread_id'],x['response_id']
                if key in seen:continue
                seen.add(key)
                now=x['usage']['input_tokens']
                drop=prev-now>=50000 and now<=0.65*prev
                if drop:cnt['large_drops']+=1
                if drop and pending:cnt['matched_drops']+=1
                if pending:segment.update(next_input=now,large_drop=drop)
                if drop and not pending:events.append(dict(tag=index.name,line=line,prior_input=prev,next_input=now,large_drop=True,without_marker=True))
                prev=now
                pending=[]
                last=row['timestamp']
            if t!='response_item':continue
            if x.get('type') in ('custom_tool_call','function_call'):
                args=str(x.get('input',x.get('arguments','')))
                if segment:
                    segment['subsequent_tool_calls']+=1
                    if 'memory/' in args:segment['subsequent_memory_mentions']+=1
                if '.agents/skills/' in args:cnt['skill_path_calls']+=1
                if 'view_image' in args or x.get('name')=='view_image':cnt['viewer_calls']+=1
            if x.get('type') not in ('custom_tool_call_output','function_call_output','message'):continue
            if x.get('type')=='message' and x.get('role')!='user':continue
            for h in images(x.get('output',x.get('content'))):
                visible[h]+=1
                if segment:segment['subsequent_images']+=1
                source=first.get(h)
                when=datetime.datetime.fromisoformat(row['timestamp'].replace('Z','+00:00')).timestamp()
                chain.append(dict(tag=index.name,line=line,sha256=h,kind=x.get('type'),terminal=h in demos,mcp_first_tool=source[0] if source else None,after_mcp=source[1]<=when+0.1 if source else None,at=row['timestamp']))
    if not seen:return
    assert identity=={(meta['model'],read(root/'operator-input.json')['agent_effort'])},(index,identity)
    return dict(tag=index.name,model=meta['model'],task=meta['task'],responses=len(seen),last=last,metadata=cnt['metadata'],compactions=cnt['compactions'],large_drops=cnt['large_drops'],matched_drops=cnt['matched_drops'],mcp_images=sum(mcp.values()),mcp_distinct=len(mcp),supervisor_images=sum(frozen.values()),visible_images=sum(visible.values()),visible_distinct=len(visible),mcp_visible_distinct=len(set(mcp)&set(visible)),demos_distinct=len(demos),demos_visible_distinct=len(demos&set(visible)),viewer_calls=cnt['viewer_calls'],skill_path_calls=cnt['skill_path_calls'],manifest_files=len(declared),manifest_changes='|'.join(changed),gemini=contract['gemini'],gemini_advice='Gemini' in (w/'AGENTS.md').read_text())
def main():
    os.umask(0o077)
    events,chain,rows=[],[],[]
    dest=R/'eval/audit'
    dest.mkdir(exist_ok=True,parents=True)
    for parent in ('runs','runs-astra'):
        for index in sorted((R/parent).iterdir()):
            row=analyze(index,events,chain)
            if row:rows.append(row)
    for k,values in [('trace',rows),('compaction',events),('images',chain)]:csvsave(dest/(k+'.csv'),values)
    print('Sessions',len(rows),'image items',len(chain),'boundary records',len(events))
if __name__=='__main__':main()
