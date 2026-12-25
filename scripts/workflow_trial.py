"""Development-only interventions on one RAX instruction file, without task examples."""
import hashlib, sys, json
from pathlib import Path
R=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(R/'upstream/rax'))
from harness.codex_cli import auto_research as cli
populate=cli.populate_workspace
MODES=('early','flex','both')
def change(workspace,mode):
    if mode not in MODES:raise ValueError(mode)
    path=workspace/'AGENTS.md'
    text=path.read_text()
    if mode in ('flex','both'):
        pairs=[
            ('Solve the task by hand first to\nlearn what the controller must do.',
             'Start with direct interaction to learn what the controller must do.'),
            ('If manual success is not yet\nconfirmed, begin with step 1 below; if it is, continue development from the saved\nevidence with autonomous-control.',
             'Begin with step 1 below. After direct interaction you may alternate steps 1 and 2,\neven before manual success. This also applies when a skill describes a successful\nexploration as its starting point.'),
            ('**Understand and solve the task yourself.**','**Understand the task through direct interaction.**'),
            ('and confirm success with `evaluate` or native `task_complete: true` before\n   automating.',
             'and use `evaluate` or native `task_complete: true` to confirm any claim\n   of manual success. You may automate before this confirmation.')]
        for a,b in pairs:
            assert text.count(a)==1,a
            text=text.replace(a,b)
    if mode in ('early','both'):
        skill=(workspace/'.agents/skills/rehearse-the-controller/SKILL.md').read_text()
        excerpt=skill[skill.index('- **Rehearsing as soon'):skill.index('- **A failed rehearsal')].strip()
        assert 'roughly every third exploration episode' in excerpt and excerpt.count('](')==1
        excerpt=excerpt.replace('(../change-discipline/SKILL.md)','(.agents/skills/change-discipline/SKILL.md)')
        assert text.count('## Workflow')==1
        text=text.replace('## Workflow','## From rehearse-the-controller\n\n'+excerpt+'\n\n## Workflow')
    path.write_text(text)
    return hashlib.sha256(path.read_bytes()).hexdigest()

def setup(mode):
    def alter(config,workspace,contract=None,*,formal_episode=False):
        assert not formal_episode and not config.agent_formal and not config.adaptation_source
        assert not config.external_perception and config.exploration_envs==1 and not config.subagents
        assert config.task in ('bimanual_unlock_ipad','pick_bucket')
        manifest=populate(config,workspace,contract,formal_episode=False)
        old=manifest['files']['AGENTS.md']['sha256']
        assert old==hashlib.sha256((workspace/'AGENTS.md').read_bytes()).hexdigest()
        new=change(workspace,mode)
        from services.workspace.validate import broken_links,skill_names
        assert not broken_links(workspace) and not skill_names(workspace)
        manifest['files']['AGENTS.md']['sha256']=new
        return {**manifest,'recipe':'round3/'+mode+'-v1','original_instructions':old}
    cli.populate_workspace=alter

if __name__=='__main__':
    if not __debug__:raise RuntimeError('assertions disabled')
    setup(sys.argv.pop(1))
    cli.main()
