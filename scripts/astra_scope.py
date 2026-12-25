"""Place one independent fresh author under a native login scope, with no restart."""
from pathlib import Path
import os,sys,subprocess as sp,re
from astra import R,preflight
if __name__=='__main__':
    os.chdir(R)
    preflight()
    label,tag,*args=sys.argv[1:]
    assert re.fullmatch('A[A-Z0-9-]+',tag) and not (R/'runs-astra'/tag).exists()
    sp.run(['systemd-run','--user','--scope','--quiet','bwrap','--unshare-user','--unshare-net',
            '--ro-bind','/','/','/usr/bin/true'],check=True,stdin=sp.DEVNULL)
    with (R/'logs'/(tag+'.scope.log')).open('xb') as f:
        proc=sp.Popen(['systemd-run','--user','--scope','--collect','--unit=cap3-'+tag,str(R/'runtime/rax/envs/host/bin/python'),'scripts/astra.py',label,tag,*args],stdin=sp.DEVNULL,start_new_session=True,close_fds=True,stdout=f,stderr=f)
        try:sys.exit(proc.wait(timeout=3))
        except sp.TimeoutExpired:print('scope',tag,proc.pid)
