"""Descriptive, finite development panels only. No assumption of independent re-authoring."""
from collections import defaultdict
from pathlib import Path
from math import comb
import fcntl,os,sys,csv,time,json,itertools
from ledger import R,read,csvsave,digest
from passive import save
V=R/'eval/evolution'
def rows(filename):
    p=V/(filename+'.csv')
    if not p.is_file():return []
    with p.open() as f:return list(csv.DictReader(f))
def miss(n,w,k):
    if not 0<=w<=n or not 0<=k<=n:raise ValueError((n,w,k))
    return comb(w,k)/comb(n,k)
def summary(panel,tag,task,effort,cap,h,entries,expected):
    if not entries or len(entries)!=len(expected) or any(x['clean']!='True' for x in entries):return []
    assert {int(r['layout']) for r in entries}==set(expected)
    assert all(x['tag']==tag and x['sha']==h and x['study']=='posthoc_only' and x['task']==task for x in entries)
    assert len({r['initial_live_sha'] for r in entries})==len(entries)
    n=len(entries)
    passed=[x for x in entries if x['success']=='True']
    w=len(passed)
    ret=[]
    for k in [1,2,3,4,5,8]:
        if k>n:continue
        bad=n-w
        chance=miss(n,w,k)
        conditional=miss(n-1,w-1,k-1) if w>0 else None
        ret.append(dict(panel=panel,tag=tag,task=task,effort=effort,budget=cap,sha=h,n=n,wins=w,k=k,
          subsets=comb(n,k),all_success_subsets=comb(w,k),all_success_fraction=chance,
          miss_if_panel_has_failure=chance if bad else None,
          miss_given_first_pass=conditional if w>0 and bad else None,
          expected_steps_no_early_stop=k*sum(int(x['steps']) for x in entries)/n,
          detection_by_k=1-chance if bad else None))
    return ret
def build():
    os.umask(0o077)
    first={}
    v=rows('versions')
    for item in rows('choices'):
        if item['first_clean']:first.setdefault(item['tag'],item['first_clean'])
    trials=rows('trials')
    ext=rows('extension_trials')
    study=read(R/'configs/paired_extension.json')
    output=[]
    for tag,h in sorted(first.items()):
        chosen=[x for x in v if x['tag']==tag and x['sha']==h]
        if len(chosen)!=1:continue
        row=chosen[0]
        assert row['kind']=='registered' and row['eligible_at']
        args=[tag,row['task'],row['effort'],row['budget'],h]
        members=[x for x in trials if x['tag']==tag and x['sha']==h]
        output+=summary('initial',*args,members,read(R/'configs/retrospective.json')['layouts'])
        if tag==study['tag'] and len(ext)==2*len(study['layouts']) and all(x['clean']=='True' for x in ext):
            assert h==study['ordered_hashes'][0]
            output+=summary('extension',*args,[x for x in ext if x['sha']==h],study['layouts'])
    if not output:return
    csvsave(V/'coverage.csv',output)
    lines=['# 首个取得资格的版本需要多少验证才能看见反例','',
    '每位作者只取第一次获得提交资格的程序。固定一组已经独立跑完的开发布局，枚举不放回、等概率选择 k 个布局的全部组合。如果整组有失败，将子集全过称为漏检。表中是漏检组合数除以全部组合数。整组没有失败时，漏检比例无从定义。','',
    '|作者|样本组|程序通过数|只测 1 局|测 2 局|测 4 局|测 5 局|首局已通过，再测 1 局|',
    '|---|---|---:|---:|---:|---:|---:|---:|']
    def p(v):return '—' if v is None else f'{v:.1%}'
    grouped=defaultdict(dict)
    for r in output:grouped[r['tag'],r['panel']][r['k']]=r
    for (tag,panel),data in grouped.items():
        r=data[1]
        desc='首批' if panel=='initial' else '追加'
        lines.append(f"|{tag}|{desc}|{r['wins']}/{r['n']}|"+'|'.join(p(data[i]['miss_if_panel_has_failure']) for i in [1,2,4,5])+'|'+p(data[2]['miss_given_first_pass'])+'|')
    lines+=['','若固定样本有 n 个布局，w 个成功，验证 k 个布局而全通过的比例为 C(w,k) / C(n,k)。若已知第一次通过，累计测 k 局仍全通过的比例为 C(w−1,k−1) / C(n−1,k−1)。所有分母和控制步期望都在[复核表](../eval/evolution/coverage.csv)。','',
    '作者在原系统中按既定顺序接触布局。这里仅改变同一冻结程序的验证子集，既没有重放作者的选择，也没有让作者看见复测结果。这个实验只能说明验证覆盖范围。不能由此推算真实作者会不会改版、改版后会不会成功、节省多少 Token，或推断未测分布的失败率。追加组仅在两版都测齐后独立列出。']
    save(R/'reports/verification_coverage.md',('\n'.join(lines)+'\n').encode())
    print(len(grouped),'fully measured panels',flush=True)
def tests():
    for n in (4,8):
        for w in range(0,n+1):
            for k in range(1,n+1):
                samples=list(itertools.combinations(range(n),k))
                assert miss(n,w,k)==sum(all(x<w for x in item) for item in samples)/len(samples)
                if w:
                    passed=[a for a in samples if 0 in a]
                    assert miss(n-1,w-1,k-1)==sum(all(x<w for x in item) for item in passed)/len(passed)
    print('enumeration verified')
if __name__=='__main__':
    if '--test' in sys.argv:tests()
    else:
        with (R/'logs/coverage.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            last=None
            while True:
                stamp=tuple(digest(v) if v.exists() else '' for v in [V/(key+'.csv') for key in ('choices','trials','versions','extension_trials')])
                if last!=stamp:
                    build()
                    last=stamp
                if '--watch' not in sys.argv or (R/'logs/stop-coverage').exists():break
                time.sleep(90)
