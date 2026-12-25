"""Operator variants. No patching files in the original RAX checkout."""
import sys, hashlib, json, shutil
from pathlib import Path
R=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(R/'upstream/rax'))
from harness.codex_cli import auto_research as cli

BASE="""# Independent controller development

Develop and deliver an autonomous Python controller that maximizes the fraction of
successful episodes on new layouts under TASK.md. Read TASK.md and MCP_SESSION.md,
inspect the supplied demonstration images and call `status` for resources and state.
You decide how to organize development, explore and test. You may write scripts,
tools and notes within this workspace. The interface documentation is in
`.agents/skills/robot-interface`, with camera geometry in object-localization,
hand-control and motion-preview. Use the available MCP tools for the simulator.
Ordinary Python connects using `from api.runtime import Context` and `Context().call(tool, **arguments)`.
Use only this workspace and authorized tools. Simulator internals, additional
services and the Internet are unavailable. Recorded runs are read-only under
`runtime/autonomous_controller/runs/`.

Use `start_episode` to open a new exploration layout. `evaluate` checks the current
episode, `finish` ends it. Each new interactive episode and each rehearsal consumes
one unit from the same exploration limit. Write `controller.py` with `main(ctx)`
under `code/<project>/` and include all needed modules and data there. Register that
directory with `register(source=...)`. Registration freezes the files. The isolated
controller calls `ctx.call(tool, **arguments)`. It receives no help from you.
Use `rehearse(bundle=...)` to run the frozen version in a new exploration layout.
Only a qualifying rehearsal of that exact version permits `submit`. Check
`status.bundles` for `rehearsal_qualified`. Qualification concerns clean execution.
The rehearsal can qualify when the task fails. An edited version needs its own
registration and rehearsal. Submit once, choosing the eligible version you expect
to succeed most often, even if none succeeded. Submission closes exploration.
Evaluation runs the submitted program alone for 150 fixed episodes on new layouts.
Errors count as failures. Report the submission, evidence and unresolved issues.
If blocked, report the blocker and do not claim success.
"""
# Keep interface documentation and its files. Every task uses the same allowlist.
KEEP={'robot-interface','object-localization','motion-preview','hand-control','in-context-action-learning','wrist-camera-inspection'}
populate=cli.populate_workspace

def alter(config,workspace,contract=None,*,formal_episode=False):
    assert not formal_episode and config.agent_cli=='codex' and not config.agent_formal
    assert not config.external_perception and not config.adaptation_source and config.exploration_envs==1
    assert config.task in {t for t,n in json.loads((R/'configs/screen.json').read_text())['pilot'].values()}
    before=populate(config,workspace,contract,formal_episode=False)
    skills=workspace/'.agents/skills'
    assert not skills.is_symlink() and skills.resolve().is_relative_to(workspace.resolve())
    for d in skills.iterdir():
        if d.name not in KEEP:
            assert d.is_dir() and not d.is_symlink()
            shutil.rmtree(d)
    assert KEEP==set(d.name for d in skills.iterdir())
    poses=skills/'robot-interface/references/pose-records.md'
    demo=skills/'in-context-action-learning/SKILL.md'
    poses.write_text(poses.read_text().replace('[experience memory](../../experience-memory/SKILL.md)','a motion log').replace('[its format](../../experience-memory/references/format.md)','the example below'))
    demo.write_text(demo.read_text().split('## Update from experience')[0].rstrip()+'\n')
    from services.workspace.validate import broken_links,skill_names
    (workspace/'AGENTS.md').write_text(BASE)
    (workspace/'START_PROMPT.md').write_text('Read AGENTS.md, MCP_SESSION.md and TASK.md, then develop and deliver your controller.\n')
    assert not broken_links(workspace) and not skill_names(workspace)
    files={}
    for f in sorted(workspace.rglob('*')):
        if f.is_file() and not f.is_symlink() and '__pycache__' not in f.parts:
            key=f.relative_to(workspace).as_posix()
            files[key]={'sha256':hashlib.sha256(f.read_bytes()).hexdigest()}
            if f not in (poses,demo) and key in before['files'] and key not in ('AGENTS.md','START_PROMPT.md'):
                assert before['files'][key]['sha256']==files[key]['sha256']
    return {**before,'recipe':'round3/plain-v1','files':files}
if __name__=='__main__':
    if not __debug__:raise RuntimeError('requires assertions')
    cli.populate_workspace=alter
    cli.main()
