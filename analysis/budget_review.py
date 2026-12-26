"""Development-only progress by author, stratified by phase, allocated episodes and effort."""
from collections import defaultdict
import csv,os,sys,time,fcntl,statistics,shutil,json
from pathlib import Path
from ledger import R,read,digest,csvsave
from passive import save
V=R/'eval/evolution'
D=R/'eval/decisions'
OUT=R/'eval/efficiency_stage'
def rows(path):
    if not path.is_file():return []
    with path.open() as src:return list(csv.DictReader(src))
def num(v):
    return int(v) if v not in ('',None) else None
def mean(group,k):
    return statistics.mean(float(x[k]) for x in group) if group and all(x[k] not in (None,'') for x in group) else None
def fmt(v,rate=False):
    return '—' if v is None else (f'{v:.1%}' if rate else f'{v:,.0f}')
def verified_config(idx, row):
    # E1 exports the shared accounting columns, Astra also exports launch metadata.
    start = read(idx/'start.json')
    actual = digest(idx/'session/operator-input.json')
    if (start['tag'] != row['tag'] or start['session'] != (idx/'session').resolve().name
            or actual != start['config_sha'] or row.get('config_sha',actual) != actual):
        raise ValueError('Configuration mismatch for '+idx.name)
    return actual
def snapshot():
    os.umask(0o077)
    OUT.mkdir(exist_ok=True,parents=True)
    spec=read(R/'configs/astra.json')
    expected={}
    for label,tag,n,effort in read(R/'configs/astra_calibration.json')['allocations']:
        expected[tag]=(spec['pilot'][label][0],n,effort,'Astra')
    for tag,task,n in read(R/'configs/efficiency.json')['allocations']:
        expected[tag]=(task,n,'xhigh','E1')
    budget=defaultdict(list)
    groups=defaultdict(list)
    for tag,(task,n,e,p) in expected.items():
        budget[p,task,n,e].append(tag)
    confirmations={x['tag']:x for x in rows(D/'first_confirmation.csv')}
    decisions=rows(D/'later_version.csv')
    version=rows(V/'versions.csv')
    stages=rows(V/'events.csv')
    ledger=rows(R/'eval/astra/ledger.csv')+rows(OUT/'ledger.csv')
    summaries=[]
    for x in ledger:
        tag=x['tag']
        meta=expected[tag]
        assert (x['task'],int(x['n']),x['effort'],x['phase'])==meta and x['model']==spec['model'] and x['cli']==spec['cli']
        assert meta[0] not in spec['reserved_test']
        idx=R/('runs-astra' if meta[3]=='Astra' else 'runs-efficiency')/tag
        status=read(idx/'archive-status.json')
        if not status or x['result_stage']!=status['stage']:continue
        delivered=status['stage']=='complete'
        assert delivered or status['stage']=='no_delivery'
        assert x['usage_reconciled']=='True' and x['exit_code']=='0'
        if delivered:assert x['full_layout_audit']=='True' and int(x['formal_done'])==150 and x['submitted']=='True'
        score=int(x['formal_wins'])/150 if delivered else 0
        assert abs(float(x['delivery_score'])-score)<1e-9
        ev=[y for y in stages if y['tag']==tag and y['event']=='rehearsal_end']
        points=[y for y in decisions if y['tag']==tag]
        registered=[y for y in version if y['tag']==tag and y['kind']=='registered']
        seen=confirmations.get(tag,{})
        first=ev[0] if ev else {}
        first_success=next((i for i,y in enumerate(ev) if y['task_complete']=='True'),None)
        later_failure=any(y['task_complete']=='False' for y in ev[first_success+1:]) if first_success is not None else None
        seen_rates=[float(y['posthoc_rate']) for y in registered if y['posthoc_rate']]
        switches=[y for y in points if y['changed']=='True']
        summary=dict(tag=tag,task=x['task'],phase=x['phase'],budget=meta[1],effort=meta[2],model=x['model'],delivered=delivered,
         score=score,wins=num(x['formal_wins']) if delivered else None,layouts=150 if delivered else 0,
         output=num(x['output_tokens']),uncached=num(x['uncached_input_tokens']),cached=num(x['cached_input_tokens']),
         reasoning=num(x['reasoning_output_tokens']),seconds=x['development_wall_so_far'],responses=num(x['responses']),
         episodes=num(x['budget_charged']),steps=int(x['interactive_steps'])+int(x['rehearsal_steps']),
         registered=num(x['registered']),rehearsal=num(x['rehearsal']),first_success_then_failure=later_failure,
         first_rehearsal=first.get('task_complete'),first_explicit_score=seen.get('first_score'),submitted_replay=seen.get('submitted_score'),
         after_explicit_output=seen.get('extra_output'),visible_rehearsal_decisions=len(points) if tag in confirmations else None,
         version_switches=len(switches) if tag in confirmations else None,
         independent_authors=1,complete_version_replays=len(seen_rates),
         final_minus_first=seen.get('observed_change'),config_sha=verified_config(idx,x),submitted_sha=x['submitted_sha'])
        assert tag not in {r['tag'] for r in summaries}
        summaries.append(summary)
        groups[meta[3],meta[0],meta[1],meta[2]].append(summary)
    if summaries:csvsave(OUT/'author_outcomes.csv',summaries)
    fields=['score','output','uncached','seconds','steps','episodes']
    lines=['# 不同探索预算下的独立研发','',
    '按原分配统计。不同阶段的观察时间不同，任务、档位、预算和阶段分层显示。交付分数取所交程序在三个正式种子上的 150 局通过比例，正常结束且没有提交计零。只在该格全部作者核验归档后给出均值。逐人结果和成本包含先期完成的作者。','',
    '|阶段|任务|档位|预算|已归档 / 分配|交付分数|输出|未缓存输入|研发秒|控制步|',
    '|---|---|---|---:|---:|---:|---:|---:|---:|---:|']
    rates=[]
    for key,assigned in sorted(budget.items(),key=lambda kv:(kv[0][1],kv[0][3],kv[0][2])):
        p,task,n,e=key
        group=groups[key]
        full=len(group)==len(assigned)
        values={k:mean(group,k) if full else None for k in fields}
        rates.append(dict(phase=p,task=task,effort=e,budget=n,assigned=len(assigned),archived=len(group),**values))
        lines.append(f'|{p}|{task}|{e}|{n}|{len(group)}/{len(assigned)}|'+'|'.join(fmt(values[k],k=='score') for k in fields[:-1])+'|')
    csvsave(OUT/'by_allocation.csv',rates)
    lines+=['','|作者|首次排练成功后又遇到失败|已确认资格后到提交增加的输出|实际提交与首个确认版本的复测差|',
    '|---|---|---:|---:|']
    for q in summaries:
        v=q['final_minus_first']
        lines.append('|'+q['tag']+'|'+{None:'—',True:'是',False:'否'}[q['first_success_then_failure']]+'|'+fmt(num(q['after_explicit_output']))+'|'+(f'{float(v):+.1%}' if v not in ('',None) else '—')+'|')
    lines+=['','资格按公开工具回显确定。后续失败来自新的开发局。版本变化按事后八个开发布局测量，尚未测齐或缺失时留空。相同版本共用一份复测，分差零不等于额外反馈没有信息。两档预算的作者独立启动，任务相同且正式布局配对。短预算下真实结果不能从长预算中间版本代入。','',
    '[独立会话](../eval/efficiency_stage/author_outcomes.csv) · [按分配统计](../eval/efficiency_stage/by_allocation.csv) · [资格证据](visible_choices.md) · [校准计划](../configs/astra_calibration.json) · [低预算计划](../configs/efficiency.json)']
    save(R/'reports/budget_review.md',('\n'.join(lines)+'\n').encode())
    print(len(summaries),'archived of',len(expected),flush=True)
if __name__=='__main__':
    with (R/'logs/budget-review.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        last=None
        while True:
            current=tuple(digest(p) if p.exists() else '' for p in [D/'first_confirmation.csv',D/'later_version.csv',V/'versions.csv',V/'events.csv',OUT/'ledger.csv',R/'eval/astra/ledger.csv'])
            if current!=last:
                snapshot()
                last=current
            if '--watch' not in sys.argv or (R/'logs/stop-budget').exists():break
            time.sleep(95)
