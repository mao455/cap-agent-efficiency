"""Recompute the published pilot statistics using only the Python standard library."""
from collections import Counter
from pathlib import Path
from decimal import Decimal
import csv
import hashlib
import json

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/'data'

def table(name):
    with (DATA/(name+'.csv')).open(encoding='utf8',newline='') as f:
        return list(csv.DictReader(f))

def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def verify():
    if not __debug__:
        raise RuntimeError('Run without -O')
    allocation=json.loads((ROOT/'configs/workflow.json').read_text())
    for path,digest in allocation['hashes'].items():
        assert sha(ROOT/path)==digest,path
    ledger=table('ledger')
    episodes=table('episodes')
    calls=table('calls')
    guidance=table('p1_guidance')
    timing=table('rehearsals')
    trials={r['tag']:r for r in ledger if int(r['responses'])}
    assert len(ledger)==8 and len(trials)==7
    assert [r['tag'] for r in ledger if r['result_stage']=='startup_failure']==['T04-01']
    assert len({r['task'] for r in trials.values()})==5
    for rows in (episodes,calls,guidance,timing):
        assert {r['tag'] for r in rows}==set(trials)
    assert len(timing)==len(guidance)==7
    stats=Counter()
    for tag,entry in trials.items():
        records=[r for r in calls if r['tag']==tag]
        assert [int(r['ordinal']) for r in records]==list(range(1,int(entry['responses'])+1))
        for key in ('input_tokens','cached_input_tokens','output_tokens','reasoning_output_tokens','total_tokens'):
            assert sum(int(r[key]) for r in records)==int(entry[key]),(tag,key)
            stats[key]+=int(entry[key])
        uncached=int(entry['input_tokens'])-int(entry['cached_input_tokens'])
        assert uncached==int(entry['uncached_input_tokens'])
        stats['uncached_input_tokens']+=uncached
        rows=[r for r in episodes if r['tag']==tag]
        for mode in ('interactive','rehearsal','formal'):
            g=[r for r in rows if r['mode']==mode]
            assert len(g)==int(entry[mode if mode!='formal' else 'formal_done'])
            steps=sum(int(r['steps']) for r in g)
            assert steps==int(entry[mode+'_steps'])
            assert all(Decimal(r['physics_s'])==Decimal('0.02')*int(r['steps']) for r in g)
            stats[mode+'_steps']+=steps
        dev=sorted((r for r in rows if r['mode']!='formal'),key=lambda r:int(r['layout']))
        assert len(dev)==int(entry['budget_charged'])==int(entry['n'])
        assert [int(r['layout']) for r in dev]==list(range(len(dev)))
        order=''.join({'interactive':'I','rehearsal':'R'}[r['mode']] for r in dev)
        note,=[r for r in guidance if r['tag']==tag]
        check,=[r for r in timing if r['tag']==tag]
        assert note['mode_order']==order and note['planned_before_first']=='True'
        assert check['first_rehearsal']==(str(order.index('R')+1) if 'R' in order else '')
        assert check['revised_and_retested']=='False'
        if 'R' in order:stats['first_rehearsal_last']+=int(order.index('R')+1==len(dev))
        if len(dev)==4:
            assert note['decision_mode']=='interactive' and note['decision_manual_success_before']=='False'
        formal=[r for r in rows if r['mode']=='formal']
        if entry['submitted']=='True':
            assert sorted(int(r['layout']) for r in formal)==list(range(150))
            wins=sum(r['outcome']=='success' for r in formal)
            assert wins==int(entry['formal_wins']) and float(entry['success_rate'])==wins/150
            assert float(entry['delivery_score'])==wins/150
            stats['programs']+=1
            stats['formal_episodes']+=len(formal)
            stats['formal_wins']+=wins
            stats['early_exit']+=sum(r['reason']=='exit' for r in formal)
        else:
            assert not formal and entry['success_rate']=='' and float(entry['delivery_score'])==0
            stats['no_delivery']+=1
    assert len(calls)==858 and len(episodes)==772
    assert (stats['formal_episodes'],stats['formal_wins'],stats['early_exit'])==(750,0,600)
    assert stats['first_rehearsal_last']==6
    probe=table('loader_probe')
    assert len(probe)==16 and len({r['bundle_sha'] for r in probe})==8
    assert [(r['tag'],r['condition']) for r in probe if r['reached_initialize']=='False']==[('I04-01','released')]
    diag=table('p1_diagnostic_d01')
    plan=ROOT/'configs/p1_diagnostic.json'
    expected={(tag,arm,k) for tag,arm,layouts in json.loads(plan.read_text())['cells'] for k in layouts}
    assert len(diag)==len(expected)==18
    assert {(r['tag'],r['arm'],int(r['layout'])) for r in diag}==expected
    assert {r['plan_sha'] for r in diag}=={sha(plan)}
    for tag,arm,wins in [('I02-01','released',0),('I04-01','released',0),('I04-01','module_registry',5)]:
        cell=[r for r in diag if r['tag']==tag and r['arm']==arm]
        assert len({r['program_sha'] for r in diag if r['tag']==tag})==1
        assert sum(r['success']=='True' for r in cell)==wins
        print('diagnostic',tag,arm,wins,'/',len(cell))
    stats['responses']=len(calls)
    stats['authors']=len(trials)
    print(json.dumps(stats,sort_keys=True,indent=2))

if __name__=='__main__':
    verify()
