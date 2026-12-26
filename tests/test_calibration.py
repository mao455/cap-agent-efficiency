"""Tests that use only the public tables and disposable fixtures."""
import hashlib
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "analysis"))
import budget_review as budget
import verification_coverage as coverage
import verify_astra as snapshot


def test_config_provenance(tmp_path):
    session = tmp_path / "session"
    session.mkdir()
    payload = b'{"formal_episodes":150}'
    actual = hashlib.sha256(payload).hexdigest()
    (session / "operator-input.json").write_bytes(payload)
    record = {"tag": "test", "session": session.name, "config_sha": actual}
    (tmp_path / "start.json").write_text(json.dumps(record))
    assert budget.verified_config(tmp_path, {"tag": "test"}) == actual
    assert budget.verified_config(tmp_path, record) == actual
    with pytest.raises(ValueError):
        budget.verified_config(tmp_path, dict(record, config_sha="0"*64))
    (session / "operator-input.json").write_bytes(payload+b" ")
    with pytest.raises(ValueError):
        budget.verified_config(tmp_path, record)


def test_finite_coverage():
    assert coverage.miss(8,6,2) == 15/28
    assert coverage.miss(8,6,7) == 0
    with pytest.raises(ValueError):
        coverage.miss(8,9,2)


@pytest.mark.parametrize("table,field", [
    ("usage","output_tokens"), ("events","responses"), ("episodes","steps"),
    ("source_timing","receipt_steps"), ("coverage","subsets"),
])
def test_inconsistent_exports_are_rejected(monkeypatch, table, field):
    original = snapshot.read
    def tampered(name):
        rows = original(name)
        if name == table:
            rows[0][field] = str(int(rows[0][field])+1)
        return rows
    monkeypatch.setattr(snapshot, "read", tampered)
    with pytest.raises(AssertionError):
        snapshot.check()


def test_codec(tmp_path):
    """Derive fresh input bytes. No private frame, task solution or session is required."""
    import struct
    import random
    pytest.importorskip("zstandard")
    pytest.importorskip("numpy")
    import frame_pack_probe as codec
    header = struct.pack(">IIBBBBB",640,640,8,2,0,0,0)
    rng = random.Random(7)
    raw = b"".join(bytes([0]) + rng.randbytes(640*3) for _ in range(640))
    a = codec.make_png(header, raw)
    b = codec.make_png(header, raw[:-1] + bytes([raw[-1]^1]))
    blobs = [a,b,a]
    records = [[f"frames/sequence_000001/frame_{i:06}_test.png", 384, i, len(v), codec.sha(v)]
               for i,v in enumerate(blobs)]
    data, counts, _ = codec.encode(records, blobs, True)
    assert counts["D"] == counts["K"] == counts["X"] == 1
    path = tmp_path/"payload"
    path.write_bytes(data)
    assert codec.decode(path,codec.sha(data)) == (records,blobs)
    path.write_bytes(data[:-1])
    with pytest.raises(ValueError):
        codec.decode(path,codec.sha(data))
