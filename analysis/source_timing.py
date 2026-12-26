"""Compare first observed matching code with registration receipts and measured operation costs."""
from pathlib import Path
from ledger import R,read,csvsave,digest
from passive import save
from evolution import records
import csv,os
V=R/'eval/evolution'
def rows(p):
    if not p.exists():return []
    with p.open() as f:return list(csv.DictReader(f))
def main():
    os.umask(0o077)
    data=[]
    trees={(r['tag'],r['tree']):r for r in rows(V/'trees.csv')}
    cache={}
    for m in rows(V/'matches.csv'):
        tag=m['tag']
        if not m['matching_tree']:continue
        idx=R/('runs-astra' if tag.startswith('A-') else 'runs-efficiency')/tag
        if not (idx/'session/state.json').is_file() or (idx/'protocol-stop.json').exists():continue
        state=read(idx/'session/state.json')
        if not state.get('exploration_checkpoint'):continue
        if tag not in cache:cache[tag]=records(idx)
        st,episodes,outputs,cost=cache[tag]
        tree=trees.get((tag,m['matching_tree']))
        if tree is None:continue
        path=R/'private/evolution'/tag/'trees'/(m['matching_tree']+'.json')
        assert digest(path)==tree['tree_sha']
        snapshot=read(path)
        assert not snapshot['frozen'] and tree['incomplete']=='False'
        if not m['digest_time']:continue
        start,stop=map(float,(m['first_seen'],m['digest_time']))
        before,after=cost(start),cost(stop)
        assert start==float(tree['at']) and stop>=start
        assert next(t for t,_,s in outputs if m['sha'] in s)==stop
        elapsed={k:after[k]-before[k] for k in ('uncached','output_tokens','steps','responses','opened','interactive_steps','rehearsal_steps','input_tokens','cached_input_tokens')}
        assert min(elapsed.values())>=0
        assert int(m['output_gap'])==elapsed['output_tokens'] and int(m['steps_gap'])==elapsed['steps']
        assert (before['steps'],before['output_tokens'])==(int(tree['steps']),int(tree['output_tokens']))
        finished=[]
        for eid,r in episodes.items():
            ev=r.get('evaluation') or {}
            if start<ev.get('decided_at_unix_s',-1)<=stop:
                finished.append((eid,r['mode'],ev['task_complete'],ev['step_id']))
        data.append(dict(tag=tag,task=m['task'],sha=m['sha'],matching_tree=m['matching_tree'],tree_sha=tree['tree_sha'],
            source_at=start,receipt_at=stop,source_elapsed_s=before['elapsed_s'],source_output=before['output_tokens'],
            source_steps=before['steps'],receipt_elapsed_s=after['elapsed_s'],receipt_output=after['output_tokens'],
            receipt_steps=after['steps'],wall_s=round(stop-start,3),tool_union_s=round(after['tool_union_s']-before['tool_union_s'],3),
            pure_compute_s=None,**elapsed,closures=len(finished),closed_ids='|'.join(x[0] for x in finished),
            closures_success=sum(x[2] is True for x in finished),closures_full_steps=sum(x[3] for x in finished)))
    if data:
        csvsave(V/'source_timing.csv',data)
    lines=['# 源码首次匹配与登记回显之间的研发投入','',
    '从冻结记录中定位第一次与登记包代码一致的被动快照，忽略说明文档。仅在已观察到源码和登记摘要两个时间点时列出。首两位作者在监听开始前已冻结，缺少该时间差。','',
    '|作者|登记包摘要|匹配时输出|回显时输出|区间增加的输出|增加的控制步|闭局数|区间秒|其中工具占用秒|',
    '|---|---|---:|---:|---:|---:|---:|---:|---:|']
    for r in data:
        lines.append(f"|{r['tag']}|{r['sha'][:10]}|{r['source_output']:,}|{r['receipt_output']:,}|{r['output_tokens']:,}|{r['steps']:,}|{r['closures']}|{r['wall_s']:.2f}|{r['tool_union_s']:.2f}|")
    lines+=['','区间起点是第一次采到对应字节的时刻，随后可能有修改、恢复或补充文档。控制步按截至各时刻已记录的步数之差计算。局已开始、动作尚未回显时，两侧读数都可能滞后。闭局数按判定时刻落入区间计算。表中工具占用为有明确起止时间的命令、图像和 MCP 调用区间的并集。CLI 用量回执没有纯推理秒数，故不以时间差代替。','',
    '[逐程序区间](../eval/evolution/source_timing.csv) · [代码变化](../eval/evolution/trees.csv)']
    save(R/'reports/source_timing.md',('\n'.join(lines)+'\n').encode())
    print('matched',len(data),'versions',flush=True)


if __name__=='__main__':
    main()
