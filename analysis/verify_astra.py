"""Offline checks for the December Astra calibration. Only the standard library is needed."""
from collections import Counter
from decimal import Decimal
from pathlib import Path
from statistics import mean, median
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
    e1 = spec("efficiency")
    assert (e1["model"], e1["cli"]) == (cfg["model"], cfg["cli"])
    allocation = [(t, cfg["pilot"][k][0], n, effort, "Astra")
                  for k, t, n, effort in plan["allocations"]]
    allocation += [(t, task, n, e1["effort"], e1["stage"])
                   for t, task, n in e1["allocations"][:1]]
    assert tags == [x[0] for x in allocation] and len(set(tags)) == 12
    events = by(read("events"), "tag", "ordinal")
    assert len(events) == len(runs) + numbers(runs, "n")
    confirmations = by(read("confirmations"), "tag")
    assert set(confirmations) == set(marks)
    earliest = {}
    for table in (calls, episodes, versions):
        assert set(tags) == {r["tag"] for r in table}
    assert set(marks) == {(t,) for t in tags}
    shares = {}
    for session, (tag, task, cap, effort, phase) in zip(runs, allocation, strict=True):
        assert session["task"] == task and session["task"] not in cfg["reserved_test"]
        assert session["model"] == cfg["model"] and session["cli"] == cfg["cli"]
        assert session["effort"] == effort and session["phase"] == phase
        assert int(session["n"]) == int(session["budget_charged"]) == cap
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
        assert len(eps) == 150 + cap and [int(r["layout"]) for r in dev] == list(range(cap))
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
        shares[tag] = int(m["later_output"]) / int(m["output_at_submission"])
        # Match each timestamp to a prefix of the metering stream. Never sum prefixes.
        def prefix(point):
            n = int(point["responses"])
            assert 0 <= n <= len(usage)
            for field in ("output_tokens", "reasoning_output_tokens"):
                assert int(point[field]) == numbers(usage[:n], field)
            uncached = numbers(usage[:n], "input_tokens") - numbers(usage[:n], "cached_input_tokens")
            assert uncached == int(point["uncached"])

        registered = {r["sha"] for r in vs if r["kind"] == "registered"}
        for v in vs:
            prefix(v)
        timeline = [events[tag, str(i)] for i in range(1, cap + 2)]
        feasible = []
        for i, (event, ep) in enumerate(zip(timeline[:-1], dev, strict=True)):
            prefix(event)
            assert event["event"] == ep["mode"] + "_end"
            assert event["task_complete"] == ep["complete"]
            assert int(event["steps"]) == numbers(dev[:i+1], "steps")
            assert int(event["interactive"]) + int(event["rehearsal"]) == i+1
            if ep["mode"] == "rehearsal":
                assert event["sha"] in registered
                if event["qualifying"] == "True":
                    feasible.append(event["sha"])
            else:
                assert not event["sha"] and event["qualifying"] == "False"
        end = timeline[-1]
        prefix(end)
        assert end["event"] == "submitted" and end["sha"] in feasible
        assert end["sha"] == submitted["sha"] and int(end["steps"]) == numbers(dev,"steps")
        assert timeline[0]["output_tokens"] == m["output_at_first_win"]
        assert end["output_tokens"] == m["output_at_submission"]
        assert int(end["uncached"]) - int(timeline[0]["uncached"]) == int(m["later_uncached"])
        earliest[tag] = feasible[0]
        evidence = confirmations[tag,]
        if evidence["first_sha"]:
            assert evidence["first_sha"] in feasible
            assert 0 <= int(evidence["extra_output"]) <= int(end["output_tokens"])
        else:
            assert not any(v for k,v in evidence.items() if k != "tag")
        print(tag, wins, "development steps", numbers(dev, "steps"), "output", session["output_tokens"])
    for phase in ("Astra", "E1"):
        group = [r for r in runs if r["phase"] == phase]
        total = numbers(group,"formal_wins"), numbers(group,"formal_done")
        assert total == ((1647,1650) if phase == "Astra" else (150,150))
        print(phase, "formal", *total, "median share", format(median(shares[r["tag"]] for r in group),".2%"))
        for k in ("responses","input_tokens","cached_input_tokens","uncached_input_tokens","output_tokens",
                  "reasoning_output_tokens","interactive_steps","rehearsal_steps","formal_steps"):
            print(k,numbers(group,k))
        for n,effort in sorted({(int(r["n"]),r["effort"]) for r in group}):
            g = [r for r in group if int(r["n"])==n and r["effort"]==effort]
            print(phase,n,effort,len(g),"sessions",numbers(g,"formal_wins"),"/",numbers(g,"formal_done"),
                  "output",numbers(g,"output_tokens"),"steps",numbers(g,"interactive_steps")+numbers(g,"rehearsal_steps"))
    short, = [r for r in runs if r["phase"] == "E1"]
    ref = [r for r in runs if r["task"] == short["task"] and r["n"] == "8" and r["effort"] == short["effort"]]
    assert len(ref)==2
    for keys in [("interactive_steps","rehearsal_steps"), ("output_tokens",), ("uncached_input_tokens",)]:
        def measure(r):
            return sum(int(r[k]) for k in keys)
        print("Unlock", keys, "4 vs 8", format(measure(short)/mean(map(measure,ref))-1, "+.1%"))
    version_idx = by(versions, "tag","sha")
    matching = by(read("source_timing"), "tag","sha")
    assert len(matching)==11
    for key, point in matching.items():
        v = version_idx[key]
        assert v["kind"]=="registered" and point["receipt_output"]==v["output_tokens"]
        assert int(point["receipt_output"])-int(point["source_output"])==int(point["output_tokens"])
        assert int(point["receipt_steps"])-int(point["source_steps"])==int(point["steps"])
        assert abs(float(point["receipt_elapsed_s"])-float(point["source_elapsed_s"])-float(point["wall_s"])) < .0011
    print("Median output between matching source and receipt",median(int(x["output_tokens"]) for x in matching.values()))
    print("Explicit confirmations",sum(bool(r["first_sha"]) for r in confirmations.values()))
    layouts = spec("retrospective")["layouts"]
    trials = by(read("replays"),"tag","sha","layout")
    assert len(trials) == 19*8 and len(version_idx) == 21
    print("Replays", len(trials), "trials,", len(version_idx), "indexed versions")
    for v in versions:
        if v["posthoc_completed"] == "0":
            assert v["kind"] == "observed" and not v["posthoc_wins"]
            continue
        panel = [trials[v["tag"],v["sha"],str(i)] for i in layouts]
        assert len(panel) == int(v["posthoc_completed"]) == 8
        assert sum(map(passed,panel)) == int(v["posthoc_wins"])
        assert all(r["motion_sha"] for r in panel)
        if v["submitted"] == "True":
            assert int(v["posthoc_wins"])==8
    for tag in tags:
        order = [r["sha"] for r in versions if r["tag"]==tag and r["posthoc_completed"]=="8"]
        for a,b in zip(order,order[1:]):
            same = sum(trials[tag,a,str(i)]["motion_sha"] == trials[tag,b,str(i)]["motion_sha"] for i in layouts)
            print("Same motion",tag,a[:8],b[:8],same,"/ 8")
    extra = spec("paired_extension")
    assert set(layouts).isdisjoint(extra["layouts"])
    x = by(read("extension"),"tag","sha","layout")
    assert len(x) == 48
    coverage = by(read("coverage"),"panel","tag","k")
    assert len(coverage) == (len(tags)+1)*6
    for name, subset, layout_ids, members in [
            ("initial",trials,layouts,tags), ("extension",x,extra["layouts"],[extra["tag"]])]:
        for tag in members:
            h = earliest[tag]
            n = len(layout_ids)
            panel = [subset[tag,h,str(i)] for i in layout_ids]
            w = sum(map(passed,panel))
            for k in (1,2,3,4,5,8):
                row = coverage[name,tag,str(k)]
                assert row["sha"] == h and (int(row["n"]),int(row["wins"])) == (n,w)
                assert int(row["subsets"])==math.comb(n,k) and int(row["all_success_subsets"])==math.comb(w,k)
                assert math.isclose(float(row["expected_steps_no_early_stop"]), k*numbers(panel,"steps")/n)
                if w<n:
                    assert math.isclose(float(row["miss_if_panel_has_failure"]), math.comb(w,k)/math.comb(n,k))
                    assert math.isclose(float(row["miss_given_first_pass"]), math.comb(w-1,k-1)/math.comb(n-1,k-1))
                else:
                    assert not row["miss_if_panel_has_failure"] and not row["miss_given_first_pass"]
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
