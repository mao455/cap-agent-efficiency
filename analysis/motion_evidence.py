"""Per-layout control requests and stage evidence for frozen development trials only."""
from paired_extension import trace, exact, csvsave, OUT, R, save, digest
from collections import defaultdict
import csv,json,os,fcntl,sys,time,math

def rows(name):
    with (OUT/(name+'.csv')).open() as f:return list(csv.DictReader(f))
def main():
    os.umask(0o077)
    selected=rows('trials')
    traces={}
    versions=rows('versions')
    for row in selected:
        if row['clean']!='True':continue
        folder=R/'runtime/rax/auto-research'/row['raw']
        if digest(folder/'state.json')!=row['raw_sha']:raise ValueError(row['raw'])
        assert row['study']=='posthoc_only'
        v=trace(row)
        v.update(initial_live_sha=row['initial_live_sha'],win=row['success']=='True')
        traces[row['tag'],row['sha'],int(row['layout'])]=v
    result=[]
    for pair in rows('pairs'):
        key=lambda sha:{i:v for (tag,h,i),v in traces.items() if tag==pair['tag'] and h==sha}
        x=key(pair['before'])
        y=key(pair['after'])
        ids=sorted(x.keys()&y.keys())
        if not ids:continue
        assert all(x[i]['initial_live_sha']==y[i]['initial_live_sha'] for i in ids)
        gains=[i for i in ids if y[i]['win'] and not x[i]['win']]
        losses=[i for i in ids if x[i]['win'] and not y[i]['win']]
        eq=sum(bool(x[i]['motion_sha']) and x[i]['motion_sha']==y[i]['motion_sha'] for i in ids)
        completed=len(ids)==8
        result.append(dict(tag=pair['tag'],before=pair['before'],after=pair['after'],observed_pairs=len(ids),equal_requests=eq,
            gain_ids='|'.join(map(str,gains)),loss_ids='|'.join(map(str,losses)),
            exact_two_sided=exact(len(gains),len(losses)) if completed else None,
            output=pair['delta_output_tokens'],steps=pair['delta_steps']))
    if traces:csvsave(OUT/'motion.csv',list(traces.values()))
    if result:csvsave(OUT/'motion_pairs.csv',result)
    if not result:return
    lines=['# 程序修订改变了哪些实际动作','',
    '在相同初始布局上，把每次发出的 dexjoco_step 和 dexjoco_hold 请求按顺序排列，保留完整参数，去掉时间、调用编号和传输信息。逐局比较规范 JSON 的 SHA-256。动作请求相同也可能有不同的视觉处理和内部计算。缺少完整复测时省略整组比较。','',
    '|研发会话|前版 → 后版|相同动作请求|改善布局|退步布局|精确双侧 p|新增输出|新增控制步|',
    '|---|---|---:|---|---|---:|---:|---:|']
    for q in result:
        if q['observed_pairs']!=8:continue
        lines.append(f"|{q['tag']}|{q['before'][:8]} → {q['after'][:8]}|{q['equal_requests']}/8|{q['gain_ids'].replace('|',', ') or '无'}|{q['loss_ids'].replace('|',', ') or '无'}|{q['exact_two_sided']:.5g}|{q['output']}|{q['steps']}|")
    lines+=['','配对检验以布局分歧方向为单位，假定方向独立且零假设下等可能。此处同时检查多个变化，使用固定开发布局，p 值仅作描述。零分歧返回 1，不能据此确认两版等效。控制请求、控制步和程序成败分别计量。','',
     '[逐局证据和日志摘要](../eval/evolution/motion.csv) · [版本配对](../eval/evolution/motion_pairs.csv) · [原始布局账本](../eval/evolution/trials.csv)']
    save(R/'reports/motion_evidence.md',('\n'.join(lines)+'\n').encode())
    print('programs',len(versions),'clean runs',len(traces),'adjacent contrasts',len(result),flush=True)
if __name__=='__main__':
    with (R/'logs/motion-evidence.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        prev=None
        while True:
            stamp=tuple(digest(OUT/(p+'.csv')) for p in ('versions','pairs','trials'))
            if stamp!=prev:
                main()
                prev=stamp
            if '--watch' not in sys.argv or (R/'logs/stop-motion').exists():break
            time.sleep(75)
