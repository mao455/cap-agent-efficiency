"""Test response to missing estimates on isolated, modified copies only."""
import csv
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from evolution import audit, csvsave
from paired_extension import trace
from passive import save
from retro import R, digest, read, replay, verify
from services.controller.storage import snapshot
from version_bank import BANK

PLAN = R/'configs/localization_probe.json'
BASE = R/'private/localization_probe'
OUT = R/'eval/evolution'
ROLES = ('early', 'submitted')


def prepare(pair, role):
    tag, name = pair['tag'], pair['detector']
    idx = R/'runs-astra'/tag
    assert read(idx/'archive-status.json')['stage'] == 'complete'
    assert read(idx/'start.json')['task'] == pair['task']
    assert pair['task'] not in read(R/'configs/astra.json')['reserved_test']
    assert (pair['task'], name) in [('pinch_tongs', 'overview'), ('click_mouse', 'find_pad')]
    source = BANK/tag/pair[role]
    index = read(source.parent/'index.json')
    assert index['submission'] == pair['submitted'] != pair['early']
    original, = [v['manifest'] for v in index['records'] if v['manifest']['sha256'] == pair[role]]
    verify(source, original)
    suffix = f'''

# Offline diagnostic on an isolated copy
_probe_original = {name}
_probe_calls = 0
def {name}(*args, **kwargs):
    global _probe_calls
    _probe_calls += 1
    result = _probe_original(*args, **kwargs)
    if _probe_calls <= 2:
        print("PROBE_MASK", _probe_calls, int(result is not None), flush=True)
        return None
    return result
'''
    with tempfile.TemporaryDirectory(dir=BASE) as folder:
        copy = Path(folder)/'source'
        shutil.copytree(source, copy)
        entry = copy/'controller.py'
        entry.chmod(0o600)
        with entry.open('ab') as f:
            f.write(suffix.encode())
        compile(entry.read_bytes(), 'controller.py', 'exec')
        bundle = Path(folder)/'frozen'
        manifest = snapshot(copy, bundle, max_bytes=128*2**20, entrypoint='controller.py',
                            workspace_path=original['workspace_path'])
        assert {k for k,v in manifest['files'].items() if original['files'][k]!=v} == {'controller.py'}
        target = BASE/'copies'/tag/manifest['sha256']
        target.parent.mkdir(parents=True,exist_ok=True)
        if not target.exists():
            bundle.rename(target)
        verify(target,manifest)
    verify(source, original)
    return idx, target, dict(manifest=manifest, task=pair['task'], kind='masked_'+role)


def table(name):
    with (OUT/(name+'.csv')).open() as f:
        return list(csv.DictReader(f))


def report(spec, bundles):
    initial = {}
    rows, pairs = [], []
    controls = {(v['tag'], v['sha'], int(v['layout'])):v for v in table('trials')}
    motions = {v['raw']:v['motion_sha'] for v in table('motion')}
    lines = ['# 两次定位缺测后的程序表现', '',
             '在作者冻结后，单独复制鼠标和夹钳的早稿及提交版。在副本内让前两次鼠标垫定位或夹钳粗定位返回空值。'
             '逐次记录原函数能否给出估计。第 3 次起直接返回原值。程序只在开发集合 0 的布局 211 至 218 运行，'
             '与原版在相同初始状态的复测配对。仅完整核验后报告每个任务的差异。', '',
             '|任务|完成配对|原版同动作|缺测后同动作|早稿成功|提交版成功|早稿总步数|提交版总步数|',
             '|---|---:|---:|---:|---:|---:|---:|---:|']
    for item in spec['pairs']:
        tag = item['tag']
        observed = {}
        for role in ROLES:
            idx, _, data = bundles[tag,role]
            for record in audit(idx, data, initial, plan=PLAN, folder=BASE):
                lid = record['layout']
                ctrl = controls[tag,item[role],lid]
                assert ctrl['clean']=='True' and ctrl['initial_live_sha']==record['initial_live_sha']
                root = R/'runtime/rax/auto-research'/record['raw']
                log, = root.glob('published/runs/*/stdout.log')
                masks = re.findall(r'^PROBE_MASK (\d+) ([01])$',log.read_text(errors='replace'),re.M)
                motion = trace(record)
                record.update(role=role, source_sha=item[role], control_run=ctrl['raw'],
                              control_success=ctrl['success']=='True', control_steps=int(ctrl['steps']),
                              control_motion=motions[ctrl['raw']], masked_motion=motion['motion_sha'],
                              mask_count=len(masks), mask_values='|'.join(x[1] for x in masks),
                              delivered=masks==[('1','1'),('2','1')], log_sha=motion['log_sha'])
                rows.append(record)
                observed[role,lid]=record
        group=[]
        for lid in spec['layouts']:
            if not all((role,lid) in observed for role in ROLES):
                continue
            a,b = (observed[role,lid] for role in ROLES)
            assert a['control_motion'] and a['control_motion']==b['control_motion']
            group.append(dict(tag=tag,layout=lid,early=a['raw'],submitted=b['raw'],
                              both_clean=a['clean'] and b['clean'], both_delivered=a['delivered'] and b['delivered'],
                              equal_motion=bool(a['masked_motion']) and a['masked_motion']==b['masked_motion'],
                              early_win=a['success'],submitted_win=b['success'],
                              early_steps=a['steps'],submitted_steps=b['steps']))
        pairs.extend(group)
        complete = len(group)==8 and all(r['both_clean'] and r['both_delivered'] for r in group)
        values=[sum(r[key] for r in group) if complete else '—' for key in
                ('equal_motion','early_win','submitted_win','early_steps','submitted_steps')]
        lines.append('|'+item['task']+'|'+str(len(group))+'/8|8/8|'+'|'.join(map(str,values))+'|')
    lines += ['', f"已核验 {len(rows)}/32 次运行。执行异常 {sum(not r['clean'] for r in rows)} 次，"
              f"两次都实际屏蔽有效估计的运行有 {sum(r['delivered'] for r in rows)} 次。"
              f"合计 {sum(r['steps'] for r in rows):,} 步，逐局历时合计 {sum(r['seconds'] for r in rows):,.1f} 秒。无模型调用。", '',
              '这两题依据先前自然布局上的动作一致性及恢复逻辑变化选取。每题只有一名作者。两种定位器承担的功能不同。'
              '结果只能解释预定缺测条件下整版程序的差异，无法据此推算真实缺测频率、单项修改效果或节约的研发成本。'
              '本实验不参与正式评测、作者反馈或原版复测计分。', '',
              '[预定方案](../configs/localization_probe.json) · [逐局证据](../eval/evolution/probe_runs.csv) · [配对](../eval/evolution/probe_pairs.csv)']
    if rows:
        csvsave(OUT/'probe_runs.csv', rows)
    if pairs:
        csvsave(OUT/'probe_pairs.csv', pairs)
    save(R/'reports/localization_probe.md', ('\n'.join(lines)+'\n').encode())
    print('verified',len(rows),'runs',len(pairs),'pairs',flush=True)


def main():
    assert __debug__ and sys.argv[1:] in (['--run'], ['--check'])
    os.umask(0o077)
    os.environ['RAX_RUNTIME_ROOT']=str(R/'runtime/rax')
    for key in tuple(os.environ):
        if key.startswith(('OPENAI_','OPENROUTER_','GEMINI_','ANTHROPIC_','DEXJOCO_')) or key in ('RAX_MODEL_KEY','RAX_ARTIFACT_ROOT'):
            os.environ.pop(key)
    subprocess.run(['sha256sum','--quiet','-c','manifests/localization_probe.sha256'],cwd=R,check=True)
    spec=read(PLAN)
    assert spec['layouts']==list(range(211,219)) and spec['collection']==0 and spec['treatment_calls']==[1,2]
    BASE.mkdir(exist_ok=True)
    with (BASE/'lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if not (BASE/'plan.json').exists():
            save(BASE/'plan.json',PLAN.read_bytes())
        assert digest(PLAN)==digest(BASE/'plan.json')
        bundles={(pair['tag'], role):prepare(pair,role) for pair in spec['pairs'] for role in ROLES}
        report(spec,bundles)
        if '--check' in sys.argv:
            return
        for n,lid in enumerate(spec['layouts']):
            for item in spec['pairs']:
                for role in ROLES[::1 if n%2==0 else -1]:
                    idx, path, data=bundles[item['tag'],role]
                    dest=BASE/idx.name/path.name/f'{lid}.json'
                    if dest.exists():
                        continue
                    while shutil.disk_usage(R).free<72*2**30 and not (BASE/'stop').exists():
                        time.sleep(40)
                    if (BASE/'stop').exists():
                        return
                    dest.parent.mkdir(exist_ok=True,parents=True)
                    replay(idx,path,data['manifest'],lid,dest,data['kind'],plan=PLAN)
                    report(spec,bundles)


if __name__=='__main__':
    main()
