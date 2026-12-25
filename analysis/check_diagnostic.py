# Requires local development bundles with the original research labels.
"""Audit development-only counterfactuals and create a standalone evidence report."""
from pathlib import Path
import csv, json, hashlib, os, sys, collections, statistics
from ledger import R,read,csvsave,digest
from services.controller.storage import verify,RUNTIME_SOURCE

def audit(runid):
    assert __debug__ and runid.isalnum()
    name='diagnostic-'+runid
    root=R/'runtime/rax/auto-research'/name
    plan=root/'plan.json'
    assert digest(plan)==digest(R/'configs/p1_diagnostic.json')
    spec=read(plan)
    rows=list(csv.DictReader((R/f'eval/p1_diagnostic_{runid}.csv').open()))
    cells={(x['tag'],x['arm'],int(x['layout'])):x for x in rows}
    assert len(rows)==len(cells)
    expected={(t,arm,lid) for t,arm,lids in spec['cells'] for lid in lids}
    assert set(cells)<=expected
    hashes={}
    observations=[]
    for tag,arm,lids in spec['cells']:
        d=root/(tag+'-'+arm)
        s=read(d/'state.json')
        if not s:continue
        src=R/'runs'/tag/'session'
        source=read(src/'state.json')
        m,=[m for m in source['bundles'].values() if m.get('kind')!='agent_checkpoint']
        verify(src/'bundles'/m['directory'],m)
        assert not source.get('submission') and not source.get('formal_batch')
        assert not s.get('submission') and not s.get('formal_batch')
        assert s['configuration']['exploration_seeds']==lids
        assert s['configuration']['eval_seed']==0
        assert all(s['configuration'][k]==v for k,v in source['configuration'].items() if k not in ('root','exploration_seeds'))
        paths={read(p)['episode_id']:p for p in d.glob('native/results/*/sim/operator_state.json')}
        for r in s['results']:
            p=paths[r['episode_id']]
            op=read(p)
            lid=op['layout_id']
            if (tag,arm,lid) not in cells:continue
            record=cells[tag,arm,lid]
            assert record['diagnostic_id']==name and record['plan_sha']==digest(plan)
            assert r['mode']=='rehearsal' and r['sha256']==m['sha256']==record['program_sha']
            clone=s['bundles'][r['bundle']]
            verify(d/'bundles'/clone['directory'],clone)
            assert clone['files']==m['files']
            assert r['episode_id']==record['episode_id']==op['episode_id']
            assert op['collection']==0 and op['official_seed']==1000+lid
            assert op['step_id']==int(record['steps'])==r['evaluation']['step_id']
            assert r['task_complete']==op['reward']['native_success']==(record['success']=='True')
            assert int(record['returncode'])==r['returncode']
            goal=read(p.parent/'private_goal_report.json')
            init=hashlib.sha256(json.dumps(goal['initial_live'],sort_keys=True).encode()).hexdigest()
            assert hashes.setdefault(lid,init)==init
            sdk=d/r['container']/('runtime.py' if arm=='released' else 'registry_runtime.py')
            source_text=RUNTIME_SOURCE.read_text()
            if arm=='module_registry':
                source_text=source_text.replace('    spec.loader.exec_module(module)','    sys.modules[spec.name] = module\n    spec.loader.exec_module(module)')
            assert sdk.read_text()==source_text
            if tag=='I04-01' and arm=='released':
                assert r['returncode']==1 and op['step_id']==0
                assert 'sys.modules.get(cls.__module__).__dict__' in (d/'published/runs'/r['run_id']/'stderr.log').read_text()
            observations.append(dict(tag=tag,arm=arm,layout=lid,controller=m['files']['controller.py'],runtime=digest(sdk),
                initial_live=init,operator=digest(p),goal_report=digest(p.parent/'private_goal_report.json'),success=r['task_complete']))
    assert len(rows)==len(observations)
    print('checked',len(rows),'of',len(expected),'observations')
    if set(cells)!=expected:return False
    csvsave(R/f'eval/p1_diagnostic_audit_{runid}.csv',observations)
    lines=['# 双臂解锁的登记程序为何未能交付','',
           '这次事后复测只使用开发集合 0。两位原作者均未提交，正式成绩仍缺失，交付得分均为零。两份冻结程序不再改写，所有复测有单独目录和成本。','',
           '|原会话|运行时|布局编号|原生成功|执行步数合计|墙钟秒合计|','|---|---|---|---:|---:|---:|']
    for tag,arm,lids in spec['cells']:
        g=[cells[tag,arm,i] for i in lids]
        wins=sum(x['success']=='True' for x in g)
        lines.append(f"|{tag}|{arm}|{', '.join(map(str,lids))}|{wins}/{len(g)}|{sum(int(x['steps']) for x in g):,}|{sum(float(x['wall_s']) for x in g):.2f}|")
    lines+=['','|布局|I04 原版|I04 临时修复|I02 原版|','|---|---|---|---|']
    for i in sorted(hashes):
        vals=[]
        for tag,arm,_ in spec['cells']:
            x=cells.get((tag,arm,i))
            vals.append('—' if not x else ('成功' if x['success']=='True' else '失败')+' '+x['steps']+' 步')
        lines.append('|'+str(i)+'|'+'|'.join(vals)+'|')
    lines+=['','**加载器故障有直接对照证据。** I04-01 在第三次交互中成功，第四局排练在导入控制程序时失败。作者版 api/runtime.py 使用 importlib 创建模块并直接执行。Python 3.12 在处理延迟类型注解与 dataclass 时，查不到该模块的全局对象。原版在六个布局均复现同一异常。只在临时运行时执行模块前加入 `sys.modules[spec.name] = module`，原失败布局通过，另五个新布局通过四个。布局 102 仍失败。八份登记版本的离线初始化探针中，只有这一份在原加载器下失败，其余七份在两种条件下均到达握手位置。','',
            '**预算与程序性能是两个问题。** I02-01 用完第二局才手动成功。对其唯一登记版，布局 2 是按顺序多给一次排练时的下一局。即使能正常启动，作者也未必会选择该版本或成功完成操作。额外复测没有重现作者可能实施的修改。','',
            '布局 100 至 104 是两份程序均未在研发时使用的开发布局。已核对三组间相同的初始物体状态摘要、逐步结束记录、官方成功标志、登记版文件和实际加载器。六个重复观测只涉及一个受故障影响的程序，不能据此推断跨任务收益。临时加载器没有接入 RAX 基线。','',
            f'复核参见[预先列出的布局](../configs/p1_diagnostic.json)、[离线探针](../eval/loader_probe.csv)、[真实仿真](../eval/p1_diagnostic_{runid}.csv)及[核验摘要](../eval/p1_diagnostic_audit_{runid}.csv)。原件保存在 runtime/rax/auto-research/{name}。','',
            '从工程根目录复核本次数据，或用从未使用过的新编号独立复做。','',
            '```bash',f'runtime/rax/envs/host/bin/python analysis/check_diagnostic.py {runid}','runtime/rax/envs/host/bin/python analysis/p1_diagnostic.py repeat01','runtime/rax/envs/host/bin/python analysis/check_diagnostic.py repeat01','```']
    (R/f'reports/diagnostic_{runid}.md').write_text('\n'.join(lines)+'\n')
    return True
if __name__=='__main__':
    os.umask(0o077)
    if not audit(sys.argv[1]):sys.exit(2)
