from pathlib import Path
import json,sys,tomllib
import pytest
R=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(R/'scripts'))
from receipts import verify_identity,read_session
@pytest.mark.parametrize('name,record',[
    ('turn_context',{'model':'gpt-6.3-astra','effort':'max'}),
    ('token_usage_record',{'model':'different-model'}),
    ('token_usage_record',{}),
    ('session_meta',{'cli_version':'0.180.0','model_provider':'session'})])
def test_prevent_drift(name,record):
    with pytest.raises(ValueError):verify_identity(name,record,'xhigh')
def test_deployed_controls():
    p=R/'private/qualification/A-Q02'
    if not p.exists():pytest.skip('requires local preflight')
    assert read_session(p,True)['compactions']>0
    for idx in [p,*list((R/'runs-astra').glob('A*'))]:
        root=(idx/'session').resolve()
        c=tomllib.loads((root/'codex-home/config.toml').read_text())
        fs=c['permissions'][c['default_permissions']]['filesystem']
        for d in [R/'runs',R/'reports',R/'private',R/'runtime/codex162',R/'upstream/rax',R/'runtime/dex-pin',R/'runtime/rax/envs/dexjoco',root.parent]:
            assert any(fs.get(str(k))=='deny' for k in (d,*d.parents)),d
        assert c['agents']['enabled'] is False and not c['features']['multi_agent_v2']
        assert list(c['mcp_servers'])==['auto_research'] and c['web_search']=='disabled'
        contract=json.loads((root/'agent-workspace/MCP_CONTRACT.json').read_text())
        assert not contract['gemini'] and not contract['subagents']
        assert {'register','rehearse','submit'}.issubset(contract['tools'])
        assert json.loads((root/'operator-input.json').read_text())['adaptation_source'] is None
        assert len(list((root/'agent-workspace/runtime/demonstrations').rglob('terminal.jpg')))==3
