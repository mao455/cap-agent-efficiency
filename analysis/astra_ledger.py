"""Separate run tables, CLI cumulative usage checked against response receipts."""
from ledger import R,read,token_report,summarize,csvsave,stream
import sys,json,collections,os,datetime
sys.path.insert(0,str(R/'scripts'))
from receipts import read_session
from frozen_audit import audit
def export():
    os.umask(0o077)
    path=R/'eval/astra'
    path.mkdir(exist_ok=True,parents=True)
    batches=collections.defaultdict(list)
    for p in sorted((R/'runs-astra').glob('A*')):
        if not (p/'start.json').is_file():continue
        done=(p/'exit.json').exists()
        account=read_session(p,complete=done and read(p/'exit.json').get('code')==0)
        meta=read(p/'start.json')
        info={k:meta[k] for k in ('model','cli','effort','phase','task','episodes','config_sha','patch_sha')}
        calls,episodes,attempts=[],[],[]
        row=summarize(p,calls,episodes,attempts)
        row['compactions']=account['compactions']
        if (p/'protocol-stop.json').exists():row['result_stage']='protocol_stop'
        if done and row['responses']:
            assert row['usage_reconciled'] and row['responses']==account['responses']
            assert row['total_tokens']==account['total_tokens']
        batches['ledger'].append({**info,**row})
        for name,rows in [('calls',calls),('episodes',episodes),('attempts',attempts)]:
            batches[name].extend({**info,**item} for item in rows)
        if done:batches['inventory'].extend(audit(p))
        print(p.name,row['status'],row['responses'],row['budget_charged'],row['registered'],row['rehearsal'],row['submitted'],row['formal_done'],row['formal_wins'],row['result_stage'],row['usage_reconciled'],flush=True)
    for name,rows in batches.items():
        if rows:csvsave(path/(name+'.csv'),rows)
    return batches
if __name__=='__main__':export()
