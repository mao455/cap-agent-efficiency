"""Only frozen author sessions. Run unmodified, never-registered snapshots in the same isolated harness."""
import os,time,sys,fcntl,shutil
from version_bank import R,collect,closed,BANK,read,digest
from retro import D,PLAN,replay
from passive import save
def run():
    assert __debug__
    os.umask(0o077)
    os.environ['RAX_RUNTIME_ROOT']=str(R/'runtime/rax')
    for key in tuple(os.environ):
        if key.startswith(('OPENAI_','OPENROUTER_','GEMINI_','ANTHROPIC_','DEXJOCO_')) or key in ('RAX_MODEL_KEY','RAX_ARTIFACT_ROOT'):os.environ.pop(key)
    assert digest(PLAN)==digest(D/'plan.json')
    with (D/'draft.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        while not (D/'stop-drafts').exists():
            jobs=[]
            for idx in closed():
                if not (R/'private/evolution'/idx.name/'closed.json').exists():continue
                folder=BANK/idx.name
                rows=read(folder/'index.json').get('records') or collect(idx)
                drafts=[r for r in rows if r['kind']!='registered']
                # Existence of a later version, not its performance, defines these contrasts.
                choices=list({r['manifest']['sha256']:r for r in drafts[:1]+drafts[-1:]+[r for r in drafts if r['kind']=='reconstruction']}.values())
                for j,lid in enumerate(read(PLAN)['layouts']):
                    pos=j%max(1,len(choices))
                    for i,r in enumerate(choices[pos:]+choices[:pos]):
                        m=r['manifest']
                        h=m['sha256']
                        dest=D/idx.name/h/(str(lid)+'.json')
                        if not dest.exists():jobs.append((j,idx.name,i,idx,folder/h,m,lid,dest,r['kind']))
            if not jobs and '--watch' not in sys.argv:break
            if not jobs or shutil.disk_usage(R).free<65*2**30:
                time.sleep(45)
                continue
            _,_,_,idx,path,m,lid,dest,kind=min(jobs)
            dest.parent.mkdir(exist_ok=True,parents=True)
            replay(idx,path,m,lid,dest,kind)
if __name__=='__main__':run()
