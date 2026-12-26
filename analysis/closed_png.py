"""Reversible per-episode cold storage for closed, already indexed formal runs."""
import argparse
import base64
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
import fcntl
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import zlib

sys.dont_write_bytecode = True
if __package__:
    from . import frame_pack_probe as codec
else:
    import frame_pack_probe as codec

R = Path(__file__).resolve().parents[1]
check, sha = codec.require, codec.sha
FRAME = r"frames/sequence_\d+/frame_\d+_[a-zA-Z0-9_-]+\.png"
CALL = r"calls/\d+/image_\d+\.png"
WORK = "native/workspace/runtime/frames/dexjoco"
WORKER = rf"formal-workers/episode-(\d{{3}})/{WORK}/[\w-]+/[\w-]+/[\w-]+\.png"
FORMAL = r"formal-[a-f0-9]{32}"
HEX = r"[a-f0-9]{64}"
GIB = 2**30


def direct(p):
    check(p.resolve() == p, f"alias: {p}")
    return p


def regular(p):
    direct(p.parent)
    s = p.lstat()
    check(stat.S_ISREG(s.st_mode) and s.st_nlink == 1, p)
    return s


def read(p):
    regular(p)
    return codec.data(p)


def record(p):
    return json.loads(read(p))


def sync(directory):
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_new(p, blob, mode=0o600, stamp=None):
    with p.open("xb") as f:
        f.write(blob)
        f.flush()
        os.fchmod(f.fileno(), mode)
        if stamp is not None:
            os.utime(f.fileno(), ns=(stamp, stamp))
        os.fsync(f.fileno())


def blocks(p):
    return p.lstat().st_blocks * 512


def present(p):
    return os.path.lexists(p)


def healthy(r):
    return (r.get("formal_outcome") == "success" and r.get("task_complete") is True
            and r.get("reason") in {"exit", "episode_ended"}
            and r.get("worker_returncode") == r.get("returncode") == 0
            and not any(r.get(k) for k in ("recording_errors", "output_error", "simulator_exited")))


def candidates(rows):
    # Keep the boundaries and first/last clean win of each 50-layout seed.
    eligible = set()
    for seed in range(3):
        wins = sorted(i for i, r in rows.items() if (i-1)//50 == seed and healthy(r))
        eligible.update(i for i in wins[1:-1] if (i-1) % 50 not in (0, 49))
    return eligible


@dataclass(frozen=True)
class Job:
    root: Path
    archive: Path
    number: int
    name: str
    links: dict  # source relative to session -> (target relative to publication, digest)
    transport: str
    evidence: str

    @property
    def prefix(self):
        return f"published/runs/{self.name}/"

    @property
    def worker(self):
        return f"formal-workers/episode-{self.number:03}"

    @property
    def pack(self):
        return self.archive / "closed_png" / f"episode-{self.number:03}"

    @property
    def identity(self):
        return [1, self.root.name, self.archive.name, self.name, self.number, self.evidence]


def session(tag, archive):
    idx = direct(R / ("runs-astra" if tag.startswith("A-") else "runs-efficiency" if tag.startswith("E-") else "runs") / tag)
    start, exit_info = record(idx/"start.json"), record(idx/"exit.json")
    check(start["tag"] == tag and start["prepare_only"] is False and exit_info["code"] == 0, tag)
    check(re.fullmatch(r"\d{8}T\d{6}Z_[a-f0-9]{10}", start["session"]), "session id")
    root = direct(R/"runtime/rax/auto-research"/start["session"])
    check((idx/"session").resolve(strict=True) == root, root)
    state_bytes = read(root/"state.json")
    state = json.loads(state_bytes)
    batch = state["formal_batch"]
    check(state["active"] is None and batch["status"] == "completed" and batch["finished"]
          and not batch["active_episodes"] and batch["episode_count"] == batch["completed_episodes"] == 150
          and batch["sha256"] == state["submission"]["sha256"]
          and batch["bundle"] == state["submission"]["bundle"], "not closed")
    formal = [r for r in state["results"] if r["mode"] == "formal"]
    rows = {r["formal_episode_index"]: r for r in formal}
    ids = {r["run_id"]: i for i, r in rows.items()}
    check(len(formal) == len(ids) == 150 and sorted(rows) == list(range(1, 151)), "incomplete")
    for i, r in rows.items():
        check(r["layout_id"] == i-1 and re.fullmatch(FORMAL, r["run_id"])
              and r["sha256"] == batch["sha256"] and r["bundle"] == batch["bundle"], i)
    hashes = [sha(state_bytes)]

    def index(kind, file):
        raw = read(archive/file)
        digest = sha(raw)
        receipts = read(R/"manifests"/f"{kind}_{tag}.jsonl").splitlines()
        check(receipts and all(json.loads(x)["manifest_sha256"] == digest for x in receipts), file)
        hashes.append(digest)
        if kind == "transport":
            return json.loads(raw)
        meta = json.loads(zlib.decompress(raw) if kind == "calls" else raw)
        check(meta["session"] == root.name and meta["tag"] == tag, file)
        return meta["items"]

    maps = defaultdict(dict)
    for src, dst, h, mode, ns in index("frames", "frames.json"):
        m = re.fullmatch(WORKER, src)
        check(m and re.fullmatch(HEX, h), src)
        i = int(m[1])
        prefix = "published/runs/" + rows[i]["run_id"] + "/"
        check(dst.startswith(prefix) and re.fullmatch(FRAME, dst[len(prefix):])
              and src not in maps[i] and 0 <= mode <= 0o777 and isinstance(ns, int), src)
        maps[i][src] = (dst[len(prefix):], h)
    for name, src, dst, h, mode, ns in index("calls", "calls.json.zlib"):
        i = ids[name]
        key = f"published/runs/{name}/{src}"
        check(re.fullmatch(CALL, src) and re.fullmatch(FRAME+"|"+CALL, dst) and src != dst
              and re.fullmatch(HEX, h) and key not in maps[i]
              and 0 <= mode <= 0o777 and isinstance(ns, int), key)
        maps[i][key] = (dst, h)
    transport = index("transport", "transport.json")
    check(all(k in {str(i) for i in rows} and re.fullmatch(HEX, v)
              for k, v in transport.items()), "transport index")
    proof = sha("".join(hashes).encode())
    jobs = {i: Job(root, archive, i, rows[i]["run_id"], maps[i], digest, proof)
            for k, digest in transport.items() for i in [int(k)]}
    return rows, jobs


def verify_dependencies(job, images):
    # Check the target and every alias even when all PNGs are already cold.
    virtual = {job.prefix+k: v for k, v in images.items()}
    for source, (dst, h) in job.links.items():
        check(source not in virtual and dst in images and sha(images[dst]) == h, source)
        virtual[source] = images[dst]
    blob = read(job.archive/"transport"/(job.pack.name+".json.zlib"))
    check(sha(blob) == job.transport, "transport digest")
    records = json.loads(zlib.decompress(blob))
    seen = set()
    for path, mode, stamp, expected, parts in records:
        check(path == job.worker+"/mcp.jsonl" or
              (path.startswith(job.prefix) and re.fullmatch(r"calls/\d+/response\.json", path[len(job.prefix):])),
              path)
        check(path not in seen and len(parts) % 2 and 0 <= mode <= 0o777 and isinstance(stamp, int), path)
        seen.add(path)
        h = hashlib.sha256()
        for i, value in enumerate(parts):
            if i % 2:
                check(value.startswith(job.prefix) and re.fullmatch(CALL, value[len(job.prefix):]), value)
                h.update(base64.b64encode(virtual[value]))
            else:
                h.update(value.encode("ascii"))
        check(h.hexdigest() == expected, path)
        original = job.root/path
        if present(original):
            check(sha(read(original)) == expected, original)
    calls = {job.prefix+v.rsplit("/", 1)[0]+"/response.json" for v in images if v.startswith("calls/")}
    calls.update(v.rsplit("/", 1)[0]+"/response.json" for v in job.links if v.startswith(job.prefix))
    check(job.worker+"/mcp.jsonl" in seen and calls <= seen, "missing transport")
    return len(records)


def corroborated(job, row):
    pub = job.root/job.prefix
    worker = record(job.root/job.worker/"state.json")
    if len(worker["results"]) != 1 or worker["active"] or regular(pub/"stderr.log").st_size:
        return False
    keys = ("mode", "run_id", "layout_id", "episode_id", "sha256", "task_complete",
            "reason", "returncode", "output_error", "recording_errors", "simulator_exited")
    return all(other.get(k) == row.get(k)
               for other in (record(pub/"result.json"), worker["results"][0]) for k in keys)


def scan(job):
    """Inventory only the two published PNG namespaces and same-index worker frames."""
    files, links = {}, {}
    directories = set()

    def abort(exc):
        raise exc

    for prefix in (job.prefix+"frames", job.prefix+"calls", job.worker+"/"+WORK):
        base = direct(job.root/prefix)
        check(base.is_dir(), base)
        for folder, dirs, names in os.walk(base, onerror=abort):
            parent = Path(folder)
            check(not any((parent/d).is_symlink() for d in dirs), folder)
            directories.add(parent)
            for name in names:
                p = parent/name
                rel = p.relative_to(job.root).as_posix()
                if p.is_symlink():
                    check(rel in job.links, f"untracked link {rel}")
                    target = job.root/job.prefix/job.links[rel][0]
                    check(os.readlink(p) == os.path.relpath(target, p.parent)
                          and p.lstat().st_nlink == 1, p)
                    regular(target)
                    links[rel] = p.lstat().st_mtime_ns
                elif name.endswith(".png"):
                    s = regular(p)
                    check(rel not in job.links, f"expected pre-existing link {rel}")
                    if rel.startswith(job.prefix):
                        key = rel[len(job.prefix):]
                        check(re.fullmatch(FRAME+"|"+CALL, key) and not s.st_mode & 0o7000, p)
                        files[key] = s
    allocated = sum(blocks(p) for p in directories) + sum(s.st_blocks*512 for s in files.values())
    allocated += sum(blocks(job.root/k) for k in links)
    return files, links, allocated


def hot(job, files, links):
    check(files and links.keys() == job.links.keys(), "incomplete hot tree")
    check(0 < sum(s.st_size for s in files.values()) < codec.LIMIT, "episode exceeds codec limit")
    records, images = [], {}
    for k in sorted(files, key=lambda k: (not k.startswith("frames/"), k)):
        p = job.root/job.prefix/k
        b = read(p)
        s = files[k]
        check(b.startswith(codec.PNG) and len(b) == s.st_size, p)
        records.append([k, stat.S_IMODE(s.st_mode), s.st_mtime_ns, len(b), sha(b)])
        images[k] = b
    return records, images


def pack_cost(folder):
    return blocks(folder) + sum(blocks(p) for p in folder.iterdir()) if present(folder) else 0


def reopen(job, folder):
    direct(folder)
    names = {p.name for p in folder.iterdir()}
    if "restore.part" in names and folder == job.pack:
        regular(folder/"restore.part")
        names.remove("restore.part")
    check(len(names) == 2 and "payload" in names, folder)
    sidecar = (names-{"payload"}).pop()
    check(re.fullmatch(HEX+r"\.json", sidecar), sidecar)
    buf = read(folder/sidecar)
    check(sha(buf) == sidecar[:-5], "index digest")
    meta = json.loads(buf)
    check(meta["identity"] == job.identity and meta["links"].keys() == job.links.keys()
          and all(type(t) is int for t in meta["links"].values()), "wrong job or link list")
    regular(folder/"payload")
    records, blobs = codec.decode(folder/"payload", meta["sha256"])
    images = {}
    for (k, mode, stamp, _, _), data in zip(records, blobs, strict=True):
        check(k not in images and re.fullmatch(FRAME+"|"+CALL, k) and 0 <= mode <= 0o777
              and type(stamp) is int and data.startswith(codec.PNG), k)
        direct((job.root/job.prefix/k).parent)
        images[k] = data
    check(images and sha(json.dumps(records).encode()) == meta["records"], "inventory digest")
    for rel in job.links:
        direct((job.root/rel).parent)
    return records, images, meta["links"]


def remove_stage(stage):
    direct(stage)
    members = list(stage.iterdir())
    for path in members:
        check(path.name == "payload" or re.fullmatch(HEX+r"\.json", path.name), path)
        regular(path)
    for path in members:
        path.unlink()
    stage.rmdir()
    sync(stage.parent)


def capacity(where, reserve, required, jobs):
    check(shutil.disk_usage(where).free >= reserve + jobs * (required + 2**22), "free space reserve")


def prove_hot_subset(job, files, links, records, images, stamps):
    check(files.keys() <= images.keys() and links.items() <= stamps.items(), "unexpected hot entries")
    for k, perm, ns, size, _ in records:
        p = job.root/job.prefix/k
        if k in files:
            s = regular(p)
            check((stat.S_IMODE(s.st_mode), s.st_mtime_ns, s.st_size) == (perm, ns, size)
                  and read(p) == images[k], p)
    for rel in links:
        check(codec.data(job.root/job.prefix/job.links[rel][0]) == images[job.links[rel][0]], rel)


def prune(job, files, links):
    # Durably remove all aliases before their targets, including on retry.
    for names in (job.links, files):
        parents = set()
        for k in names:
            p = job.root/k if names is job.links else job.root/job.prefix/k
            parents.add(p.parent)
            if names is job.links and k not in links:
                check(not present(p), p)
                continue
            if names is job.links:
                check(p.is_symlink() and os.readlink(p) == os.path.relpath(
                    job.root/job.prefix/job.links[k][0], p.parent), p)
            else:
                check(regular(p) == files[k], p)
            p.unlink()
        for directory in parents:
            sync(directory)


def restore_tree(job, records, images, stamps, files, links):
    for k, perm, ns, _, _ in records:
        dest = job.root/job.prefix/k
        if k in files:
            continue
        tmp = job.pack/"restore.part"
        write_new(tmp, images[k], perm, ns)
        check(not present(dest), dest)
        os.replace(tmp, dest)
    for directory in {(job.root/job.prefix/k).parent for k in images}:
        sync(directory)
    for k, stamp in stamps.items():
        dest = job.root/k
        if k in links:
            continue
        target = job.root/job.prefix/job.links[k][0]
        dest.symlink_to(os.path.relpath(target, dest.parent))
        os.utime(dest, ns=(stamp, stamp), follow_symlinks=False)
    for directory in {(job.root/k).parent for k in stamps}:
        sync(directory)


def one(args):
    job, action, reserve, jobs = args
    pack = direct(job.pack)
    stage = direct(pack.with_suffix(".pending"))
    pending = present(stage)
    files, links, initial = scan(job)
    initial += pack_cost(pack) + pack_cost(stage)
    if pending:
        check(action in {"apply", "restore"} and not present(pack), "uncommitted stage, resume")
        hot(job, files, links)
        remove_stage(stage)
    if not present(pack):
        records, images = hot(job, files, links)
        stamps = links
        count = verify_dependencies(job, images)
        if action == "apply":
            capacity(job.archive, reserve, sum(map(len, images.values())), jobs)
            payload, _, _ = codec.encode(records, list(images.values()), True)
            buf = json.dumps(dict(identity=job.identity, links=links, sha256=sha(payload),
                                  records=sha(json.dumps(records).encode())), sort_keys=True).encode()
            stage.mkdir(mode=0o700)
            write_new(stage/"payload", payload)
            write_new(stage/(sha(buf)+".json"), buf)
            sync(stage)
            del payload
            check(reopen(job, stage) == (records, images, stamps), "reopened bytes changed")
            # Include both the package directory and the sidecar in the cost.
            reclaimed = sum(s.st_blocks*512 for s in files.values()) + sum(blocks(job.root/k) for k in links)
            if pack_cost(stage) + 8192 >= reclaimed:
                remove_stage(stage)
            else:
                # Re-check every original after writing and before the commit.
                now, aliases, _ = scan(job)
                check(files == now and aliases == stamps, "inventory changed")
                prove_hot_subset(job, now, aliases, records, images, stamps)
                stage.rename(pack)
                sync(pack.parent)
    else:
        records, images, stamps = reopen(job, pack)
        count = verify_dependencies(job, images)
        if present(pack/"restore.part"):
            check(action != "verify", "interrupted restore, rerun restore or apply")
            (pack/"restore.part").unlink()
        # A process may have stopped between symlink() and utime().
        if action == "restore":
            for k in links:
                if links[k] != stamps[k]:
                    os.utime(job.root/k, ns=(stamps[k], stamps[k]), follow_symlinks=False)
                    links[k] = stamps[k]
        prove_hot_subset(job, files, links, records, images, stamps)
        if action == "verify":
            check(not files and not links, "interrupted job: rerun apply or restore")

    if present(pack) and action == "apply":
        prune(job, files, links)
        files, links, _ = scan(job)
        check(not files and not links, "incomplete removal")
    elif present(pack) and action == "restore":
        capacity(job.root, reserve, sum(len(v)+4096 for k,v in images.items() if k not in files)
                 + len(stamps)*4096, jobs)
        restore_tree(job, records, images, stamps, files, links)
        files, links, _ = scan(job)
        check(links == stamps and hot(job, files, links) == (records, images), "restore mismatch")
        prove_hot_subset(job, files, links, records, images, stamps)
        pack.rename(stage)
        sync(pack.parent)
        remove_stage(stage)
    final = scan(job)[2] + pack_cost(pack)
    worker_links = sum(k.startswith("formal-workers/") for k in stamps)
    return dict(episode=job.number, cold=present(pack), png=len(records),
                frames_links=worker_links, calls_links=len(stamps)-worker_links,
                transport=count, before=initial, after=final, net=initial-final,
                package_bytes=pack_cost(pack), free=shutil.disk_usage(job.archive).free)


def emit(**row):
    print(json.dumps(row, sort_keys=True), flush=True)


def process(tag, action, jobs=2, reserve=4*GIB, limit=None):
    check(re.fullmatch(r"[A-Za-z0-9-]+", tag), "invalid tag")
    check(action in {"apply", "plan", "restore", "verify"} and 1 <= jobs <= 8 and reserve >= 0,
          "invalid action or limits")
    check(limit is None or (limit > 0 and action == "apply"), "limit is apply-only")
    archive = direct(R/"runtime/archives"/tag)
    regular(archive/"frames.lock")
    with (archive/"frames.lock").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        rows, jobs_by_id = session(tag, archive)
        selection = candidates(rows)
        eligible = {i for i in selection & jobs_by_id.keys()
                    if corroborated(jobs_by_id[i], rows[i])}
        folder = direct(archive/"closed_png")
        existing = set()
        if present(folder):
            for p in folder.iterdir():
                match = re.fullmatch(r"episode-(\d{3})(?:\.pending)?", p.name)
                check(match and direct(p).is_dir() and int(match[1]) in eligible, p)
                existing.add(int(match[1]))
        emit(event="plan", tag=tag, action=action, protected=len(rows)-len(eligible),
             eligible=len(eligible), existing=len(existing), jobs=jobs, free=shutil.disk_usage(archive).free)
        if action == "plan":
            return []
        if action == "apply" and limit:
            eligible = existing | set(sorted(eligible-existing)[:limit])
        def overhead():
            return blocks(archive) + (blocks(folder) if present(folder) else 0)
        before = overhead()
        if action == "apply" and eligible and not present(folder):
            folder.mkdir(mode=0o700)
            sync(archive)
        # Fork while holding frames.lock. Children inherit its open file description.
        args = [(jobs_by_id[i], action, reserve, jobs) for i in sorted(eligible)]
        results = []
        if args:
            with ProcessPoolExecutor(jobs, mp_context=multiprocessing.get_context("fork")) as pool:
                for row in pool.map(one, args):
                    emit(event="episode", tag=tag, **row)
                    results.append(row)
        check(session(tag, archive) == (rows, jobs_by_id), "state or archive metadata changed")
        if action == "restore" and present(folder):
            folder.rmdir()
            sync(archive)
        net = before - overhead() + sum(r["net"] for r in results)
        emit(event="complete", tag=tag, action=action, net=net, cold=sum(r["cold"] for r in results),
             checked=len(results), free=shutil.disk_usage(archive).free)
        return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("plan", "apply", "verify", "restore"))
    parser.add_argument("tag")
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--reserve-gib", type=int, default=4)
    parser.add_argument("--limit", type=int, help="at most this many additional episodes for apply")
    args = parser.parse_args()
    os.umask(0o077)
    os.nice(12)
    check(1 <= args.jobs <= 8, "jobs must be 1 through 8")
    os.sched_setaffinity(0, set(sorted(os.sched_getaffinity(0))[:args.jobs]))
    process(args.tag, args.action, args.jobs, args.reserve_gib*GIB, args.limit)


if __name__ == "__main__":
    main()
