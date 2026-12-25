"""Decision intervals defined by rendered qualification/status evidence in archived Astra runs."""
from collections import defaultdict
from pathlib import Path
import os,sys,json,csv,time,fcntl,hashlib,datetime
from ledger import R,stream,read,csvsave,digest
from passive import save
from astra_milestones import moment
D=R/'data/decisions'
P=R/'data/decision_study'
E=R/'eval/decisions'
V=R/'eval/evolution'
def table(p):
    with p.open() as f:return list(csv.DictReader(f))
def visible(events,actions):
    """No access to outcomes, runtime state or future action text."""
    group=defaultdict(list)
    for event in events:
        group[event['tag']].append(event)
    bytag=defaultdict(list)
    for current in actions:
        bytag[current['tag']].append(current)
    for tag,lines in group.items():
        registered={}
        flags={}
        seen={}
        submitted=False
        prev=0
        i=0
        assert all(l['line']<r['line'] for l,r in zip(lines,lines[1:]))
        for act in bytag[tag]:
            cut=act['before_line']
            assert cut>prev
            prev=cut
            while i<len(lines) and lines[i]['line']<cut:
                e=lines[i]
                i+=1
                for obs in e.get('facts',[]):
                    k=obs['kind']
                    if k=='registered':
                        assert registered.setdefault(obs['bundle'],obs['sha256'])==obs['sha256']
                    elif k=='qualified':
                        flags.setdefault(obs['bundle'],(e['line'],e['utc']))
                    elif k=='rehearsal':
                        old=seen.setdefault(obs['ref'],(obs['success'],obs['steps'],e['line']))
                        assert old[:2]==(obs['success'],obs['steps'])
                    elif k=='submitted':
                        submitted=True
            assert len(seen)==act['rehearsals'] and len(flags)==act['qualified']
            if submitted:continue
            available=[dict(bundle=k,sha=registered.get(k),proof_line=v[0],proof_time=v[1]) for k,v in flags.items()]
            assert all(q['proof_line']<cut for q in available)
            yield dict(id=act['event_id'],tag=tag,before_line=cut,available=available,
                visible_attempts=len(seen),visible_passed=sum(x[0] is True for x in seen.values()),
                last_receipt_line=max((x[2] for x in seen.values()),default=None),
                latest_remaining=act['last_reported_remaining'],remaining_line=act['remaining_line'],
                pending_cells=act['pending_cells'],output=act['output_tokens'],uncached=act['uncached'])
def main():
    views=list(visible(stream(D/'evidence.jsonl'),stream(D/'prefix.jsonl')))
    actions={x['event_id']:x for x in stream(D/'actions.jsonl')}
    sessions={r['tag']:r for r in table(E/'summary.csv')}
    versions={(r['tag'],r['sha']):r for r in table(V/'versions.csv')}
    evals=table(V/'events.csv')
    answers=[]
    training=[]
    milestones=[]
    for v in views:
        tag=v['tag']
        n=actions[v['id']]
        assert n['first_line']==v['before_line']
        training.append(dict(id=v['id'],x=dict(n_choices=len(v['available']),
             last_receipt_visible=v['last_receipt_line'] is not None,visible_attempts=v['visible_attempts'],
             visible_passed=v['visible_passed'],latest_remaining=v['latest_remaining'],
             pending_cells=v['pending_cells'],output=v['output'],uncached=v['uncached'])))
        if not v['available']:continue
        # Score all alternatives only after finalizing the visible input.
        choices=v['available']
        scored=[versions.get((tag,x['sha'])) for x in choices]
        for opt,row in zip(choices,scored):
            if row:
                assert row['eligible_at'] and float(row['eligible_at'])<=moment(opt['proof_time'])+.01
        rewards=[float(r['posthoc_rate']) if r and r['posthoc_rate'] else None for r in scored]
        best=max(rewards) if all(x is not None for x in rewards) else None
        final=next((x for x in evals if x['tag']==tag and x['event']=='submitted'),None)
        now=moment(n['utc'])
        if final and float(final['at'])<now:continue
        later=next((x for x in evals if x['tag']==tag and float(x['at'])>now),None)
        actual=versions.get((tag,final['sha'])) if final else None
        rate=float(actual['posthoc_rate']) if actual and actual['posthoc_rate'] else None
        answers.append(dict(id=v['id'],tag=tag,decision_line=v['before_line'],first_proof=choices[0]['proof_line'],
              explicit_choices=len(choices),first_sha=choices[0]['sha'],first_score=rewards[0],best_visible_posthoc=best,
              submitted_sha=final['sha'] if final else None,submitted_score=rate,
              submission_already_confirmed=final['sha'] in [x['sha'] for x in choices] if final else None,
              observed_change=rate-rewards[0] if rate is not None and rewards[0] is not None else None,
              next_event=later['event'] if later else None,labels='|'.join(n['labels']),
              extra_output=int(final['output_tokens'])-v['output'] if final else None,
              extra_uncached=int(final['uncached'])-v['uncached'] if final else None,
              first_proof_to_submission_s=round(float(final['at'])-moment(choices[0]['proof_time']),3) if final else None))
    for tag,s in sessions.items():
        a=next((x for x in answers if x['tag']==tag),None)
        first=next((x for x in views if x['tag']==tag and x['last_receipt_line']),None)
        row=dict(tag=tag,task=s['task'],effort=s['effort'],budget=s['budget'],first_rehearsal_visible=first['last_receipt_line'] if first else None)
        if a:row.update(a)
        milestones.append(row)
    for name,items in [('visible_provenance',views),('choice_inputs',training)]:
        save(P/(name+'.jsonl'),b''.join((json.dumps(o,sort_keys=True)+'\n').encode() for o in items))
    if answers:csvsave(E/'choice_outcomes.csv',answers)
    csvsave(E/'first_confirmation.csv',milestones)
    def val(x):
        return '—' if x is None else f'{x:.1%}' if isinstance(x,float) else str(x)
    lines=['# 作者何时获知程序已有提交资格','',
      '逐响应重放公开工具返回。只有工具明确显示 rehearsal_qualified 为真才计入已确认集合。未显示资格时，作者仍可能从协议和排练结果自行推断。下表以第一条已有确认信息的响应为界，用该响应前已收到的用量回执计算后续投入。','',
      '|作者|首见排练结果行|首见资格行|下一响应行|首个已确认版本复测|实际提交复测|至提交新增输出|至提交新增未缓存输入|',
      '|---|---:|---:|---:|---:|---:|---:|---:|']
    for r in milestones:
        lines.append('|'+'|'.join(val(r.get(k)) for k in ('tag','first_rehearsal_visible','first_proof','decision_line','first_score','submitted_score','extra_output','extra_uncached'))+'|')
    lines+=['','结果与资格可能来自不同请求。确认之前的用量和确认之后的用量分开计算，发起提交的响应若先于 Supervisor 接受动作记账则计入。多次判断可能引用同一反馈。所有未来收益只用于事后评价。','',
    '[纯前缀数值](../data/decision_study/choice_inputs.jsonl) · [候选与证据](../data/decision_study/visible_provenance.jsonl) · [后续结果](../eval/decisions/choice_outcomes.csv) · [每人首个确认点](../eval/decisions/first_confirmation.csv)']
    save(R/'reports/visible_choices.md',('\n'.join(lines)+'\n').encode())
    print(len(views),'before submission;',len(answers),'with confirmed choices;',len(milestones),'authors',flush=True)
if __name__=='__main__':
    os.umask(0o077)
    with (R/'logs/visible-choices.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        prev=None
        while True:
            current=tuple(digest(p) for p in (P/'index.json',V/'versions.csv',V/'events.csv'))
            if current!=prev:
                main()
                prev=current
            if '--watch' not in sys.argv or (R/'logs/stop-visible').exists():break
            time.sleep(65)
