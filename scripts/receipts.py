"""Check recorded model and controls. Only read identity and aggregate metering fields."""
from pathlib import Path
import json, tomllib, collections, os
FIELDS=('input_tokens','cached_input_tokens','cache_write_input_tokens','output_tokens','reasoning_output_tokens','total_tokens')
def require(ok,why):
    if not ok:raise ValueError(why)
def verify_identity(t,p,effort):
    if t=='session_meta':
        require(p.get('cli_version')=='0.180.0' and p.get('model_provider')=='openai','provider or CLI drift')
    if t in ('turn_context','token_usage_record'):
        require(p.get('model')=='gpt-6.3-astra','model drift or unidentified model')
    if t=='turn_context':
        require(p.get('effort')==effort,'effort drift')
def read_session(index,complete=False,offsets=None):
    spec=json.loads((index/'start.json').read_text())
    home=index/'session/codex-home'
    effort=spec['effort']
    if (home/'config.toml').is_file():
        c=tomllib.loads((home/'config.toml').read_text())
        require(c['model']=='gpt-6.3-astra' and c['model_reasoning_effort']==effort and 'model_providers' not in c,'wrong model config')
        require(c['web_search']=='disabled' and not c['features']['multi_agent_v2'] and not c.get('agents',{}).get('enabled',c['features'].get('multi_agent',True)),'subagents or internet enabled')
    counts=collections.Counter()
    total=collections.Counter()
    ids=set()
    files=list((home/'sessions').rglob('rollout-*.jsonl'))
    require(len(files)<=1,'unexpected second author')
    last=None
    for f in files:
        with f.open('rb') as stream:
            if offsets is not None:stream.seek(offsets.get(f,0))
            while line:=stream.readline():
                if not line.endswith(b'\n'):
                    require(not complete,'truncated rollout')
                    break
                if offsets is not None:offsets[f]=stream.tell()
                r=json.loads(line)
                t,p=r['type'],r['payload']
                verify_identity(t,p,effort)
                counts[t]+=1
                if t=='token_usage_record':
                    key=p['thread_id'],p['response_id']
                    if key in ids:continue
                    ids.add(key)
                    total.update({k:p['usage'][k] for k in FIELDS})
                    last=p['thread_token_usage']
    if complete:
        require(counts['session_meta'] and counts['turn_context'] and ids,'no verifiable model response')
        require(all(total[k]==last[k] for k in FIELDS),'counter discrepancy')
    return dict(model=spec['model'],cli=spec['cli'],effort=effort,threads=len(files),responses=len(ids),compactions=counts['compacted'],**total)
