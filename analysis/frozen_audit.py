"""Evidence inventory. Hash individual finalized records, never traverse an account directory."""
import sys, json,hashlib,os,pathlib,collections,csv
from ledger import R,read,stream,csvsave,digest
def hashfile(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def audit(idx):
    root=(idx/'session').resolve()
    info=read(idx/'start.json')
    if not info or info['prepare_only'] or not (idx/'exit.json').is_file():return []
    assert root==R/'runtime/rax/auto-research'/info['session']
    if not (root/'state.json').is_file():return []
    state=read(root/'state.json')
    assert digest(root/'operator-input.json')==info['config_sha']
    if state.get('formal_batch',{}).get('status')=='running':return []
    checkpoint=state.get('exploration_checkpoint')
    files=[]
    for name in ['agent-lifecycle.json','configuration.json','workspace-manifest.json','state.json','operator-input.json','demonstration-context.json','formal.json','formal-scores.json','published/formal_batch.json','mcp.jsonl']:
        f=root/name
        if f.is_file():files.append(f)
    for wildcard in ['native/results/*/sim','formal-workers/episode-*/native/results/*/sim']:
        for directory in sorted(root.glob(wildcard)):
            for file in ('operator_state.json','evaluation_outcome.json'):
                f=directory/file
                if f.is_file():files.append(f)
    for ident,manifest in state.get('bundles',{}).items():
        loc=root/'bundles'/manifest['directory']
        assert loc.is_dir() and not loc.is_symlink() and loc.resolve().parent==root/'bundles'
        from services.controller.storage import verify
        verify(loc,manifest)
        for k in sorted(manifest['files']):
            f=loc/k
            assert not f.is_symlink() and f.resolve().is_relative_to(loc)
            if 'workspace_path' in manifest:files.append(f)
    for f in sorted((root/'codex-home/sessions').rglob('rollout-*.jsonl')):
        assert f.resolve().is_relative_to(root/'codex-home/sessions')
        files.append(f)
    found=[]
    for f in files:
        assert f.resolve()==f and f.is_relative_to(root)
        found.append(dict(tag=idx.name,role='operator',name=f.relative_to(root).as_posix(),bytes=f.stat().st_size,sha256=hashfile(f)))
    return found
def main():
    files=[]
    for idx in sorted((R/'runs').iterdir()):
        batch=audit(idx)
        if batch:print(idx.name,len(batch),'evidence files')
        files.extend(batch)
    if files:
        p=R/'eval/inventory.csv'
        if p.exists():
            entries={(r['tag'],r['name']):r['sha256'] for r in files}
            for row in csv.DictReader(p.open()):
                assert entries.get((row['tag'],row['name']))==row['sha256'],('changed evidence',row['tag'],row['name'])
        csvsave(p,files)
if __name__=='__main__':main()
