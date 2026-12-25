# Requires local development bundles with the original research labels.
"""Isolated import-only counterfactual on already closed development bundles."""
import subprocess as sp, os, tempfile, time, json
from pathlib import Path
from ledger import R, read, csvsave, digest
from services.controller.sandbox import BundleSandbox
from services.controller.config import Limits
from services.controller.storage import verify, RUNTIME_SOURCE

def probe(case):
    tag, path, manifest, sha, condition = case
    verify(path,manifest)
    original=RUNTIME_SOURCE.read_text()
    anchor='    spec.loader.exec_module(module)'
    assert original.count(anchor)==1
    source=original if condition=='released' else original.replace(anchor, '    sys.modules[spec.name] = module\n'+anchor)
    box=BundleSandbox(Limits(25,8192,4,128,64,16*1024**2))
    start=time.monotonic()
    with tempfile.TemporaryDirectory(dir=R/'runtime/archives') as tmp:
        t=Path(tmp)
        layout=t/'layout'
        (layout/manifest['workspace_path']).mkdir(parents=True)
        (layout/'output').mkdir()
        (layout/'api').mkdir()
        (layout/'api/runtime.py').touch()
        (t/'output').mkdir()
        sdk=t/'runtime.py'
        sdk.write_text(source)
        cmd=box.command(path,'rehearsal','controller.py',workspace=t/'agent-workspace',layout=layout,
                        writable=t/'output',sdk=sdk,workspace_path=manifest['workspace_path'])
        # EOF at the first MCP handshake. No episode or robot action is supplied.
        proc=sp.run(cmd,input=b'',capture_output=True,timeout=25,preexec_fn=box.limit)
        lines=[json.loads(line) for line in proc.stdout.splitlines()]
        ok=any(x.get('method')=='initialize' for x in lines)
        assert not any(x.get('method')=='tools/call' for x in lines)
        err=proc.stderr.decode('utf8','replace')
        specific='sys.modules.get(cls.__module__).__dict__' in err and 'AttributeError' in err
        verdict='initialized' if ok else 'dataclass_import' if specific else 'investigate'
        return dict(tag=tag,bundle_sha=sha,condition=condition,loader_sha=digest(sdk),
                    reached_initialize=ok,verdict=verdict,wall_s=round(time.monotonic()-start,4))
def main():
    os.umask(0o077)
    (R/'runtime/archives').mkdir(parents=True,exist_ok=True)
    tasks=[]
    for tag in ['B02-01','B04-01','I02-01','I04-01','M02-01','H04-01','T04-02']:
        idx=R/'runs'/tag
        assert (idx/'exit.json').exists()
        root=(idx/'session').resolve()
        state=read(root/'state.json')
        for m in state['bundles'].values():
            if m.get('kind')=='agent_checkpoint':continue
            path=root/'bundles'/m['directory']
            assert path.resolve().parent==root/'bundles' and m.get('workspace_path')
            for cond in ['released','module_registry']:
                tasks.append((tag,path,m,m['sha256'],cond))
    rows=list(map(probe,tasks))
    csvsave(R/'eval/loader_probe.csv',rows)
    for row in rows:print(row['tag'],row['bundle_sha'][:9],row['condition'],row['verdict'])
if __name__=='__main__':main()
