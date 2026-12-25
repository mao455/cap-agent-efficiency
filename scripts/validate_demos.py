"""Recheck the installed expert copies and the source selection."""
from pathlib import Path
import hashlib,json,sys
R=Path(__file__).resolve().parents[1]
spec=json.loads((R/'configs/pilot.json').read_text())
def check(task):
    root=R/'runtime/rax/reference-demos/dexjoco'/task
    d=json.loads((root/'manifest.json').read_text())
    assert d['revision']==spec['demo'] and d['regime']=='rand_obj' and d['task']==task
    selected=[r for r in d['candidates'] if r.get('replay_success') and r.get('formal_overlap') is False and 'error' not in r][:3]
    assert len(selected)==3 and [r['demo'] for r in selected]==d['experts']
    for name in d['experts']:
        folder=root/'experts'/name
        files={str(f.relative_to(folder)):hashlib.sha256(f.read_bytes()).hexdigest() for f in folder.rglob('*') if f.is_file()}
        assert d['files'][name]==files, name
    return {'task':task,'revision':d['revision'],'replays':len(d['candidates']),'qualified':selected,'raw_manifest_sha256':hashlib.sha256((root/'manifest.json').read_bytes()).hexdigest()}
if __name__=='__main__':
    tasks=sys.argv[1:] or sorted(set(t for t,n in spec['pilot'].values()))
    print(json.dumps([check(t) for t in tasks],indent=1))
