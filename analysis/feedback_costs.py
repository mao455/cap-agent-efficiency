"""Measure the same decision interval at the simulator and at visible delivery.

Operator-side only. No feedback from this audit enters the author's prefix.
"""
import csv
import fcntl
import os
import sys
import time
from collections import defaultdict

from astra_decisions import ROOT, read, records, replay
from astra_milestones import moment
from ledger import csvsave, digest, stream
from passive import save

D = ROOT/'eval/decisions'
P = ROOT/'data/decision_study'
V = ROOT/'eval/evolution/events.csv'


def table(path):
    with path.open() as f:
        return list(csv.DictReader(f))


def endpoint(events, episodes, evidence, r, start):
    """Join exact IDs instead of taking the next arbitrary result in the log."""
    if not r['next_event']:
        return None, None
    later = [e for e in events if e['event'] in ('submitted', 'rehearsal_end')
             and float(e['at']) > start]
    if not later:
        return None, None
    e = min(later, key=lambda row: float(row['at']))
    assert e['event']==r['next_event'] and e['sha']==r['to_version']
    if e['event']=='submitted':
        line = next((x['line'] for x in evidence if any(
            q['kind']=='submitted' and q['sha256']==e['sha'] for q in x.get('facts',[]))), None)
    else:
        target = episodes[e['eid']]
        assert target['mode']=='rehearsal' and target['version']==e['sha']
        line = int(target['receipt_line']) if target['receipt_line'] else None
    return e, line


def windows(tag, rows, expected, events, episodes):
    idx = ROOT/('runs-astra' if tag.startswith('A-') else 'runs-efficiency')/tag
    assert (idx/'archive-status.json').exists() and not (idx/'protocol-stop.json').exists()
    assert read(idx/'start.json')['task'] not in read(ROOT/'configs/astra.json')['reserved_test']
    src, = (idx/'session/codex-home/sessions').rglob('rollout-*.jsonl')
    assert digest(src)==expected
    with src.open('rb') as f:
        states, actions, evidence, _, timeline = replay(tag, records(f))
    lookup = {a['event_id']:(p,a) for p,a in zip(states,actions,strict=True)}
    outputs = {e['line']:e for e in evidence if e['kind']=='output'}
    for r in rows:
        p,a = lookup[r['id']]
        assert p['last_evaluation_line']==int(r['after_receipt'])<p['before_line']
        assert episodes[r['episode_id']]['receipt_line']==r['after_receipt']
        start = moment(a['utc'])
        evt, line = endpoint(events, episodes, evidence, r, start)
        result = dict(tag=tag, id=r['id'], prior_line=p['last_evaluation_line'],
                      decision_line=p['before_line'], next_event=r['next_event'],
                      environment_at=None, output_at_environment=None, uncached_at_environment=None,
                      delivery_line=line, delivery_at=None, delay_s=None, request_event=None,
                      pending_before_decision=None, output_at_delivery=None, uncached_at_delivery=None,
                      later_receipts=None, later_output=None, later_uncached=None)
        if evt:
            result.update(environment_at=float(evt['at']), output_at_environment=int(r['add_output']),
                          uncached_at_environment=int(r['add_uncached']))
            assert int(evt['output_tokens'])-p['output_tokens']==int(r['add_output'])
            assert int(evt['uncached'])-p['uncached']==int(r['add_uncached'])
        if line:
            returned = outputs[line]
            assert line>p['before_line']
            delivery = moment(returned['utc'])
            assert delivery >= float(evt['at'])-.001
            _, usage, count = next(q for q in reversed(timeline) if q[0]<line)
            out = usage['output_tokens']-p['output_tokens']
            inp = usage['input_tokens']-usage['cached_input_tokens']-p['uncached']
            result.update(delivery_at=delivery,delay_s=round(delivery-float(evt['at']),4),
                          request_event=returned['origin'],
                          pending_before_decision=lookup[returned['origin']][1]['first_line']<p['before_line'],
                          output_at_delivery=out, uncached_at_delivery=inp,
                          later_receipts=count-int(evt['responses']),
                          later_output=out-int(r['add_output']), later_uncached=inp-int(r['add_uncached']))
        yield result


def report():
    sources = {s['tag']:s['rollout_sha'] for s in stream(P/'sources.jsonl')}
    events, episodes, groups = defaultdict(list), defaultdict(dict), defaultdict(list)
    for e in table(V):
        events[e['tag']].append(e)
    for e in table(D/'episodes.csv'):
        episodes[e['tag']][e['episode_id']] = e
    for r in table(D/'later_version.csv'):
        groups[r['tag']].append(r)
    rows = [w for t in groups for w in windows(t,groups[t],sources[t],events[t],episodes[t])]
    assert len({r['id'] for r in rows})==len(rows)
    csvsave(D/'feedback_costs.csv',rows)
    lines=['# 环境判定和作者收到结果之间的用量回执','',
           '每个区间从一次可见排练结果后的首条作者响应开始。左端取该响应开始前的累计回执。'
           '两个终点分别取下一次排练的原生判定或提交获接受时，以及作者日志出现对应结构化回显时。'
           '仅计两个终点均可核验的区间。没有结果回显的区间保留空值。','',
           '|终点|可核对 / 已关联|两时点用量不同|较晚回执数|较晚计入的输出|较晚计入的未缓存输入|',
           '|---|---:|---:|---:|---:|---:|']
    for key,label in [('rehearsal_end','排练'),('submitted','提交')]:
        group = [r for r in rows if r['next_event']==key]
        both = [r for r in group if r['delivery_line']]
        changed = sum(bool(r['later_output'] or r['later_uncached']) for r in both)
        total = [sum(r[k] for r in both) for k in ['later_receipts','later_output','later_uncached']]
        lines.append(f'|{label}|{len(both)}/{len(group)}|{changed}|'+'|'.join(map(str,total))+'|')
    lines += ['', '较晚记账可能包含发起请求的响应或等待期间的其他响应。时间戳只能说明回执的记录顺序，'
              '无法据此确定模型计算的具体时段。两种统计使用相同的响应 ID，不能相加。'
              '这些字段只能用于事后解释。完整会话成本仍按全部唯一回执核算。','',
              '[逐区间](../eval/decisions/feedback_costs.csv) · [程序版本](../eval/decisions/later_version.csv) · [研发过程](astra_decisions.md)']
    save(ROOT/'reports/feedback_costs.md',('\n'.join(lines)+'\n').encode())
    print('verified',len(rows),'decision windows across',len(groups),'authors',flush=True)


if __name__=='__main__':
    os.umask(0o077)
    with (ROOT/'logs/feedback-costs.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        last = None
        while True:
            deps = (P/'index.json',D/'later_version.csv',D/'episodes.csv',P/'sources.jsonl',V)
            stamp = tuple(map(digest,deps))
            if stamp!=last:
                try:
                    report()
                except (AssertionError, KeyError):
                    if stamp==tuple(map(digest,deps)):
                        raise
                else:
                    last = stamp
            if '--watch' not in sys.argv or (ROOT/'logs/stop-feedback-costs').exists():
                break
            time.sleep(75)
