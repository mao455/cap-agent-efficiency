"""Offline checks for the December Astra calibration. Only the standard library is needed."""
from collections import Counter
from decimal import Decimal
from pathlib import Path
from statistics import median
import csv
import hashlib
import json
import math

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/astra"


def read(name):
    with (DATA / (name + ".csv")).open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def spec(name):
    return json.loads((ROOT / "configs" / (name + ".json")).read_text(encoding="utf-8"))


def by(rows, *keys):
    result = {tuple(row[k] for k in keys): row for row in rows}
    assert len(result) == len(rows), keys
    return result


def numbers(rows, k):
    return sum(int(r[k]) for r in rows)


def passed(row):
    assert row["success"] in ("True", "False") and row["clean"] == "True"
    return int(row["success"] == "True")


def check():
    if not __debug__:
        raise RuntimeError("Run without -O")
    plan = spec("astra_calibration")
    cfg = spec("astra")
    assert cfg["model"] == plan["model"] == "gpt-6.3-astra"
    assert cfg["cli"] == plan["cli"] == "codex-cli 0.180.0"
    for name in ("astra", "efficiency", "paired_extension", "localization_probe"):
        for line in (ROOT / "manifests" / (name + ".sha256")).read_text().splitlines():
            expected, rel = line.split()
            if not rel.startswith("runtime/"):
                assert hashlib.sha256((ROOT / rel).read_bytes()).hexdigest() == expected, rel
    runs = read("sessions")
    episodes = read("episodes")
    calls = read("usage")
    versions = read("versions")
    marks = by(read("milestones"), "tag")
    tags = [r["tag"] for r in runs]
    assert tags == [r[1] for r in plan["allocations"][:6]] and len(set(tags)) == 6
    for table in (calls, episodes, versions):
        assert set(tags) == {r["tag"] for r in table}
    assert set(marks) == {(t,) for t in tags}
    shares = []
    for session, (label, tag, cap, effort) in zip(runs, plan["allocations"][:6], strict=True):
        assert session["task"] == cfg["pilot"][label][0] and session["task"] not in cfg["reserved_test"]
        assert session["model"] == cfg["model"] and session["cli"] == cfg["cli"]
        assert session["effort"] == effort == "xhigh" and session["phase"] == "Astra"
        assert int(session["n"]) == int(session["budget_charged"]) == cap == 8
        assert session["frozen"] == session["submitted"] == "True"
        assert session["formal_errors"] == session["formal_infrastructure_errors"] == session["auxiliary_calls"] == "0"
        usage = [r for r in calls if r["tag"] == tag]
        assert [int(r["ordinal"]) for r in usage] == list(range(1, int(session["responses"]) + 1))
        for k in ("input_tokens","cached_input_tokens","output_tokens","reasoning_output_tokens","total_tokens"):
            assert numbers(usage, k) == int(session[k]), (tag, k)
        assert numbers(usage, "input_tokens") - numbers(usage, "cached_input_tokens") == int(session["uncached_input_tokens"])
        for r in usage:
            assert int(r["input_tokens"]) >= int(r["cached_input_tokens"]) >= 0
            assert int(r["output_tokens"]) >= int(r["reasoning_output_tokens"]) >= 0
            assert int(r["input_tokens"]) + int(r["output_tokens"]) == int(r["total_tokens"])
        eps = [r for r in episodes if r["tag"] == tag]
        for mode in ("interactive", "rehearsal", "formal"):
            subset = [r for r in eps if r["mode"] == mode]
            assert len(subset) == int(session[mode if mode != "formal" else "formal_done"])
            assert numbers(subset,"steps") == int(session[mode + "_steps"])
            assert all(Decimal(r["physics_s"]) == Decimal(".02") * int(r["steps"]) for r in subset)
            if mode != "formal":
                key = "manual_wins" if mode == "interactive" else "rehearsal_wins"
                assert sum(r["complete"]=="True" for r in subset) == int(session[key])
        dev = [r for r in eps if r["collection"] == "0"]
        assert len(eps) == 158 and [int(r["layout"]) for r in dev] == list(range(cap))
        assert dev[0]["mode"] == "interactive" and dev[0]["complete"] == "True"
        formal = [r for r in eps if r["mode"] == "formal"]
        assert sorted(int(r["layout"]) for r in formal) == list(range(150))
        wins = [0, 0, 0]
        for r in formal:
            seed, index = divmod(int(r["layout"]), 50)
            assert r["collection"] == "1" and seed == int(r["seed"]) and index + 1 == int(r["reset"])
            assert r["outcome"] in ("success", "unsuccessful")
            wins[seed] += r["outcome"] == "success"
        assert "/".join(map(str,wins)) == session["by_seed"] and sum(wins) == int(session["formal_wins"])
        vs = [r for r in versions if r["tag"] == tag]
        assert [int(r["version"]) for r in vs] == list(range(1,len(vs)+1))
        assert sum(v["kind"] == "registered" for v in vs) == int(session["registered"])
        submitted, = [v for v in vs if v["submitted"] == "True"]
        assert submitted["sha"] == session["submitted_sha"] and submitted["kind"] == "registered"
        m = marks[tag,]
        assert int(m["output_at_first_win"]) + int(m["later_output"]) == int(m["output_at_submission"]) <= int(session["output_tokens"])
        assert int(m["later_steps"]) + int(dev[0]["steps"]) == numbers(dev,"steps")
        shares.append(int(m["later_output"]) / int(m["output_at_submission"]))
        print(tag, wins, "development steps", numbers(dev, "steps"), "output", session["output_tokens"])
    print("Formal", numbers(runs, "formal_wins"), "/", numbers(runs, "formal_done"))
    for k in ("responses","input_tokens","cached_input_tokens","uncached_input_tokens","output_tokens",
              "reasoning_output_tokens","interactive_steps","rehearsal_steps","formal_steps"):
        print(k,numbers(runs,k))
    print("Median output share after first success", format(median(shares),".1%"))
    layouts = spec("retrospective")["layouts"]
    trials = by(read("replays"),"tag","sha","layout")
    assert len(trials) == 12*8 and len(by(versions,"tag","sha")) == 12
    for v in versions:
        panel = [trials[v["tag"],v["sha"],str(i)] for i in layouts]
        assert len(panel) == int(v["posthoc_completed"]) == 8
        assert sum(map(passed,panel)) == int(v["posthoc_wins"])
        assert all(r["motion_sha"] for r in panel)
    for tag in tags:
        order = [r["sha"] for r in versions if r["tag"]==tag]
        for a,b in zip(order,order[1:]):
            same = sum(trials[tag,a,str(i)]["motion_sha"] == trials[tag,b,str(i)]["motion_sha"] for i in layouts)
            print("Same motion",tag,a[:8],b[:8],same,"/ 8")
    extra = spec("paired_extension")
    assert set(layouts).isdisjoint(extra["layouts"])
    x = by(read("extension"),"tag","sha","layout")
    assert len(x) == 48
    pairs = [tuple(passed(x[extra["tag"],h,str(i)]) for h in extra["ordered_hashes"]) for i in extra["layouts"]]
    c = Counter(pairs)
    g,l = c[0,1],c[1,0]
    p = min(1, 2*sum(math.comb(g+l,j) for j in range(min(g,l)+1))/2**(g+l))
    print("Extension",sum(a for a,b in pairs),sum(b for a,b in pairs),"gains",g,"losses",l,"p",p)
    probe = spec("localization_probe")
    masked = by(read("probe"),"tag","role","layout")
    assert len(masked) == 32
    for group in probe["pairs"]:
        t = group["tag"]
        panels = []
        for role in ("early","submitted"):
            sub = [masked[t,role,str(i)] for i in probe["layouts"]]
            assert all(r["delivered"]=="True" and r["source_sha"]==group[role] and r["masked_motion"] for r in sub)
            assert len({r["sha"] for r in sub}) == 1 and sub[0]["sha"] != group[role]
            print("Masked",t,role,"wins",sum(map(passed,sub)),"steps",numbers(sub,"steps"))
            panels.append(sub)
        for a,b in zip(*panels,strict=True):
            assert trials[t,a["source_sha"],a["layout"]]["motion_sha"] == trials[t,b["source_sha"],b["layout"]]["motion_sha"]
        print("Same motion after masking",t,sum(a["masked_motion"]==b["masked_motion"] for a,b in zip(*panels)))


if __name__ == "__main__":
    check()
