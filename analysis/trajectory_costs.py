"""Reconstruct timing for every passive version, including non-runnable early modules, only after freeze."""
from pathlib import Path
from collections import defaultdict
import sys,os,time,json,csv,fcntl,datetime
from ledger import R,read,digest,csvsave,stream
from evolution import records
from passive import D,fetch,sha,save
from version_bank import code
def index(idx):
    meta=read(idx/'start.json')
    state=read(idx/'session/state.json')
    if not state.get('exploration_checkpoint') or not meta or meta['model']!='gpt-6.3-astra':return [],[]
    if (idx/'protocol-stop.json').exists():return [],[]
    obs=D/idx.name
    last=read(obs/'latest.json')
    if not last.get('frozen'):return [],[]
    st,episodes,outputs,cost=records(idx)
    reg={v['sha256']:v for v in st['bundles'].values() if v.get('kind')!='agent_checkpoint' and 'controller.py' in v.get('files',{})}
    trees=[]
    seen_names={}
    program=[]
    previous={}
    for f in sorted((obs/'trees').glob('*.json')):
        row=read(f)
        if row['frozen']:continue
        assert row['config_sha']==meta['config_sha'] and f.stem==str(row['ts_ns'])
        codes={k:v['sha'] for k,v in row['files'].items() if k.startswith('code/')}
        changes={k for k in set(previous)|set(codes) if previous.get(k)!=codes.get(k)}
        if not changes:continue
        for k in changes:
            if k in codes:assert sha(fetch(codes[k]))==codes[k]
        ts=row['ts_ns']/1e9
        x=dict(tag=idx.name,task=meta['task'],effort=meta['effort'],budget=meta['episodes'],tree=f.stem,tree_sha=digest(f),
            changed='|'.join(sorted(changes)),source_count=len(codes),incomplete=any(k.startswith('code/') for k in row['skipped']),
            has_controller=any(k.endswith('/controller.py') for k in codes),**cost(ts))
        trees.append(x)
        for h,m in reg.items():
            prefix=m['workspace_path']+'/'
            files={k[len(prefix):]:v for k,v in codes.items() if k.startswith(prefix)}
            if code(files)!=code(m['files']) or x['incomplete'] or h in seen_names:continue
            seen_names[h]=x
        previous=codes
    for h,m in reg.items():
        x=seen_names.get(h)
        t=next((u for u,_,s in outputs if h in s),None)
        if t and x and t<x['at']:x=None
        y=cost(t)
        program.append(dict(tag=idx.name,task=meta['task'],sha=h,matching_tree=x['tree'] if x else None,
            first_seen=x['at'] if x else None,digest_time=t,wall_gap_s=round(t-x['at'],3) if x and t else None,
            output_gap=y['output_tokens']-x['output_tokens'] if x and t else None,steps_gap=y['steps']-x['steps'] if x and t else None))
    return trees,program
def run():
    out=R/'eval/evolution'
    out.mkdir(exist_ok=True,parents=True)
    tasks=[]
    costs=[]
    bindings=[]
    history=[]
    for folder in ('runs-astra','runs-efficiency'):
        for idx in sorted((R/folder).glob('*')):
            a,b=index(idx)
            costs.extend(a)
            bindings.extend(b)
            if not b and not a:continue
            meta=read(idx/'start.json')
            st=read(idx/'session/state.json')
            rc=[r for r in st['results'] if r['mode']!='formal']
            interactions=[r for r in rc if r['mode']=='interactive']
            rehearsal=[r for r in rc if r['mode']=='rehearsal']
            sub=st.get('submission') or {}
            fs=next((r['evaluation']['decided_at_unix_s'] for r in interactions if (r.get('evaluation') or {}).get('task_complete') is True),None)
            _,_,_,cost=records(idx)
            end=cost(sub.get('at'))
            win=cost(fs)
            sign=1 if win and end and end['at']>=win['at'] else None
            history.append(dict(tag=idx.name,task=meta['task'],effort=meta['effort'],budget=meta['episodes'],sampled_code_states=len(a),registered=len(b),
                interactive=len(interactions),rehearsals=len(rehearsal),rehearsal_success=sum(r.get('task_complete') is True for r in rehearsal),
                distinct_rehearsal_sources=len({r.get('sha256') for r in rehearsal}),submitted=bool(sub),
                first_win=fs,submitted_at=sub.get('at'),output_at_first_win=win.get('output_tokens'),output_at_submission=end.get('output_tokens'),
                later_output=end['output_tokens']-win['output_tokens'] if sign else None,
                later_fraction=(end['output_tokens']-win['output_tokens'])/end['output_tokens'] if sign and end.get('output_tokens') else None,
                later_uncached=end['uncached']-win['uncached'] if sign else None,later_steps=end['steps']-win['steps'] if sign else None,
                later_wall_s=round(end['at']-win['at'],3) if sign else None))
    for name,rows in [('trees',costs),('matches',bindings),('pre_submission',history)]:
        if rows:csvsave(out/(name+'.csv'),rows)
    lines=['# 从交互成功到可交付程序','',
        '只读冻结研发记录。每行是一位作者。即使程序还在正式验收，已冻结的开发成本也可核对。没有出现相应事件的格子留空。','',
        '|作者|任务|代码树变化|排练通过|排练版本数|首次手动成功后新增输出|占提交前输出|新增未缓存输入|新增步数|增加秒数|',
        '|---|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    def fmt(n):return '—' if n is None else f'{n:,}'
    for x in history:
        part='—' if x['later_fraction'] is None else f"{x['later_fraction']:.1%}"
        n=x['sampled_code_states'] or '未观测'
        lines.append(f"|{x['tag']}|{x['task']}|{n}|{x['rehearsal_success']}/{x['rehearsals']}|{x['distinct_rehearsal_sources']}|{fmt(x['later_output'])}|{part}|{fmt(x['later_uncached'])}|{fmt(x['later_steps'])}|{fmt(x['later_wall_s'])}|")
    lines+=['','首次成功按交互闭局判据，提交按 Supervisor 接受时刻。成本里包括研发可执行程序、调试、验证、工具调用和等待。未将提交后的收尾用量或正式评测消耗纳入分母。因此不能把这一比例解释成可节省的比例。','',
        '代码树变化含不具备自主运行入口的片段。匹配表按原项目路径与除说明文档外的文件摘要匹配，首次采到的内容也可能在之后又被修改。未捕获的早期版本保留缺失。前两位只有最终树，另有按日志重建的三份草稿。','',
        '[逐变化成本](../eval/evolution/trees.csv) · [首次匹配](../eval/evolution/matches.csv) · [交互至提交](../eval/evolution/pre_submission.csv) · [复测](evolution.md)']
    save(R/'reports/trajectory_costs.md',('\n'.join(lines)+'\n').encode())
    print(len(history),len(costs),len(bindings),flush=True)
if __name__=='__main__':
    os.umask(0o077)
    with (R/'logs/tree-costs.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        prior=None
        while True:
            ids=sorted((p.parent.name,(p.parent/'closed.json').exists()) for p in D.glob('*/latest.json') if read(p).get('frozen'))
            if prior!=ids:
                run()
                prior=ids
            if '--watch' not in sys.argv or (R/'logs/stop-trees').exists():break
            time.sleep(60)
