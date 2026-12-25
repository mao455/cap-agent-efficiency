"""Operator-only verification timing by author. Excludes post hoc simulations."""
import csv, datetime, os
from ledger import R,csvsave,read
from services.controller.supervisor import qualifying_rehearsal

def summary():
    with (R/'eval/calls.csv').open() as f:calls=list(csv.DictReader(f))
    out=[]
    with (R/'eval/ledger.csv').open() as f:ledger=list(csv.DictReader(f))
    for row in ledger:
        tag=row['tag']
        idx=R/'runs'/tag
        s=read(idx/'session/state.json')
        if not int(row['responses']) or not (idx/'exit.json').exists():continue
        dev=[r for r in s['results'] if r['mode'] in ('interactive','rehearsal')]
        runs=[(i+1,r) for i,r in enumerate(dev) if r['mode']=='rehearsal']
        first=runs[0] if runs else None
        n=int(row['n'])
        count=len(dev)
        used=[x for x in calls if x['tag']==tag]
        assert len(used)==int(row['responses'])
        after=[]
        if first:
            after=[x for x in used if datetime.datetime.fromisoformat(x['at'].replace('Z','+00:00')).timestamp()>=first[1]['started']]
        variants={r['sha256'] for i,r in runs}
        eligible={r['sha256'] for i,r in runs if qualifying_rehearsal(r,r['bundle'],s['bundles'][r['bundle']])}
        out.append(dict(tag=tag,task=row['task'],method=row.get('method','rax'),budget=n,
            charged=s.get('exploration_started'),recorded=count,
            complete_accounting=count==s.get('exploration_started'),rehearsals=len(runs),
            first_rehearsal=first[0] if first else None,remaining=n-first[0] if first else None,
            first_rehearsal_success=first[1].get('task_complete') if first else None,
            distinct_rehearsed=len(variants),eligible_versions=len(eligible),
            revised_and_retested=len(variants)>1,submitted=row['submitted'],delivery=row['delivery_score'],
            output_from_first_rehearsal=sum(int(x['output_tokens']) for x in after) if first else None,
            uncached_from_first_rehearsal=sum(int(x['input_tokens'])-int(x['cached_input_tokens']) for x in after) if first else None))
    csvsave(R/'eval/rehearsals.csv',out)
    return out
if __name__=='__main__':
    os.umask(0o077)
    for x in summary():print(x['tag'],x['first_rehearsal'],x['remaining'],x['eligible_versions'],x['delivery'])
