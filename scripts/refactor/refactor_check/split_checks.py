"""Checks for what goes wrong right after a file is split (spec: notes/automation/refactor-check-split.md). TypeScript only.

  new dead file        FAIL  unreachable from the entries at HEAD, but not at BASE            (graph + reachability of refactor_score.py)
  new import cycle     FAIL  a cycle at HEAD that is not inside a cycle at BASE                (new_cycles of refactor_score.py)
  small new files      WARN  several new files under `split_small_tokens`
  new export           WARN  a name exported at HEAD that was a non-exported top-level declaration of a changed file at BASE
  co-change split      WARN  a file that was split, and a file that changed in the same commit often (last `cochange_days` days of git),
                             that used to import it directly and now only reaches the new files
  pass-through files   WARN  a file that is new at HEAD (or was not re-export-only at BASE) and has only `export ... from` statements; marked
                             `// refactor-check: keep re-export` = listed as INFO "kept", not warned
  merge candidates     INFO  list only; "does the same job" is not judged by the machine

Every threshold is in refactor-fast.tsv; the entry files and the import alias are in refactor-targets.tsv.
Each check returns (ok, lines); a line starts with WARN or INFO when it is not a pass/fail line.
"""
import json, os, re, subprocess, sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from rc_common import fast_cfg, file_tokens, split_list, tracked, TS_TEST, sh  # noqa: E402


def num(cfg, key, default):
    try:
        return float(cfg.get(key, default))
    except ValueError:
        return float(default)


def build_full(wt, target):
    """Graph of every src file including tests: {nodes (non-test), edges, tests, lazy, ext, facade, mocks, roots}."""
    src = target.get("src") or "src"
    under = lambda f: src in (".", "") or f.startswith(src.rstrip("/") + "/")  # noqa: E731
    files = [f for f in tracked(wt, [".ts", ".tsx"]) if not f.endswith(".d.ts") and under(f)]
    alias = {}
    for pair in split_list(target.get("alias")):
        k, _, v = pair.partition("=")
        alias[k] = v
    cfg = Path(wt).parent / f"graph-full-{Path(wt).name}.json"
    cfg.write_text(json.dumps({"files": files, "alias": alias}))
    g = json.loads(sh(wt, "node", str(HERE / "graph.mjs"), str(cfg)))
    nodes = [f for f in files if not TS_TEST.search(f)]
    ns = set(nodes)
    return {"wt": Path(wt), "nodes": nodes, "tests": [f for f in files if TS_TEST.search(f)],
            "edges": {(s, t) for s, t, _ in g["edges"] if s in ns and t in ns},
            "test_edges": {(s, t) for s, t, _ in g["edges"] if s not in ns and t in ns},
            "lazy": {(s, t) for s, t in g["lazy"]}, "ext": g["ext"], "facade": set(g["facade"]), "facade_keep": set(g["facadeKeep"]),
            "mocks": {(s, t) for s, t in g["mocks"] if t in ns},
            "roots": [e for e in split_list(target.get("entries")) if e in ns]}


# ---------------------------------------------------------------- reachability and cycles (same numbers as refactor_score.py)

def dead_and_cycles(g):
    adj = defaultdict(list)
    for s, t in g["edges"]:
        adj[s].append(t)
    unreachable = None
    if g["roots"]:
        seen, st = set(g["roots"]), list(g["roots"])
        while st:
            v = st.pop()
            for w in adj[v]:
                if w not in seen:
                    seen.add(w); st.append(w)
        unreachable = sorted(set(g["nodes"]) - seen)
    from refactor_score import scc
    nodes = sorted(g["nodes"])
    full = {n: sorted(adj[n]) for n in nodes}
    cycles = sorted(sorted(c) for c in scc(nodes, full) if len(c) > 1)
    return unreachable, cycles


def check_dead_and_cycles(gb, gh):
    from refactor_score import new_cycles
    ub, cb = dead_and_cycles(gb)
    uh, ch = dead_and_cycles(gh)
    out, ok = [], True
    if uh is None:
        out.append("split: dead file - skipped (no entry files in refactor-targets.tsv)")
    else:
        new = sorted(set(uh) - set(ub or []))
        for f in new:
            out.append(f"split: new dead file {f} - nothing reachable from the entries imports it" + (" (it did not exist at BASE)" if f not in set(gb["nodes"]) else " (it was reachable at BASE)"))
        ok = ok and not new
        if not new:
            out.append(f"split: OK - no new unreachable file (BASE {len(ub or [])}, HEAD {len(uh)})")
    newc = new_cycles({"cycle_files": cb}, {"cycle_files": ch})
    for c in newc:
        out.append("split: new import cycle " + " <-> ".join(Path(x).name for x in c) + " (" + ", ".join(c) + ")")
    ok = ok and not newc
    if not newc:
        out.append(f"split: OK - no new import cycle (BASE {len(cb)}, HEAD {len(ch)})")
    return ok, out


# ---------------------------------------------------------------- small new files, new exports

def check_small_new(hdir, files, cfg, target):
    limit, need = int(num(cfg, "split_small_tokens", 500)), int(num(cfg, "split_small_min_files", 4))
    small = []
    for s, _, h in files:
        if s == "A" and not TS_TEST.search(h):
            t = file_tokens(hdir / h, target.get("token_mode"))
            if t < limit:
                small.append((h, t))
    if len(small) >= need:
        return True, [f"WARN split: {len(small)} new files under {limit} tokens - could some be merged? " + ", ".join(f"{Path(h).name} {t}" for h, t in sorted(small, key=lambda x: x[1]))]
    return True, [f"split: OK - {len(small)} new files under {limit} tokens (warns from {need})"]


def decls(d, paths):
    paths = [p for p in paths if (d / p).exists()]
    if not paths:
        return {}
    return json.loads(sh(d, "node", str(HERE / "decls.mjs"), *paths))


def check_new_exports(bdir, hdir, files):
    src = [(s, b, h) for s, b, h in files if not TS_TEST.search(h) and not TS_TEST.search(b)]
    before = decls(bdir, [b for s, b, _ in src if s in "MRD"])
    after = decls(hdir, [h for s, _, h in src if s in "AMR"])
    internal = {}  # name -> BASE file it was an internal declaration of
    for s, b, _ in src:
        if s in "MRD" and before.get(b):
            for n in before[b]["internal"]:
                internal.setdefault(n, b)
    found = []
    for s, b, h in src:
        if s not in "AMR" or not after.get(h):
            continue
        was_exported = set(before.get(b, {}).get("exported", [])) if s in "MR" and before.get(b) else set()
        for n in after[h]["exported"]:
            if n in internal and n not in was_exported and (s == "A" or internal[n] == b):
                found.append((n, internal[n], h))
    if not found:
        return True, ["split: OK - no name became exported that was an internal declaration at BASE"]
    return True, [f"WARN split: {len(found)} names are exported now that were internal at BASE (split-off code that became public): " + ", ".join(f"{n} ({Path(b).name} -> {Path(h).name})" for n, b, h in sorted(found))]


# ---------------------------------------------------------------- pass-through (re-export only) files

def check_passthrough(gb, gh, files):
    """Files that only forward other files' exports (`export ... from`, `export * from`, `export { default } from`, `export type ... from`) and are new at HEAD,
    or were not re-export-only at BASE (code moved out, a forwarder left behind). A renamed file counts as it was at its BASE path.
    The comment line `// refactor-check: keep re-export` marks one as intended (bridge during a migration, public entry): listed, not warned."""
    base_path = {h: b for s, b, h in files if s in "MR"}
    nodes_h, face_b = set(gh["nodes"]), gb["facade"]
    importers = defaultdict(set)
    for s, t in gh["edges"]:
        importers[t].add(s)
    new, kept = [], []
    for f in sorted(gh["facade"]):
        if f not in nodes_h or base_path.get(f, f) in face_b:
            continue
        (kept if f in gh["facade_keep"] else new).append(f)
    out = []
    if new:
        out.append(f"WARN split: {len(new)} new files only re-export other files (no logic of their own) - point the importers at the real file and delete them, "
                   "or mark the intended ones with `// refactor-check: keep re-export`: "
                   + ", ".join(f"{f} ({len(importers[f])} importers)" for f in new))
    if kept:
        out.append(f"INFO split: {len(kept)} re-export-only files kept on purpose (marked): " + ", ".join(kept))
    if not new:
        out.append("split: OK - no new file that only re-exports")
    return True, out


# ---------------------------------------------------------------- co-change

def since_arg(repo, base, days):
    from datetime import datetime, timedelta
    date = subprocess.run(["git", "-C", str(repo), "show", "-s", "--format=%cI", base], capture_output=True, text=True).stdout.strip()
    return (datetime.fromisoformat(date) - timedelta(days=days)).isoformat()


def cochange_stats(repo, base, cfg):
    days, cap = int(num(cfg, "cochange_days", 90)), int(num(cfg, "cochange_max_files", 20))
    out = subprocess.run(["git", "-C", str(repo), "log", base, f"--since={since_arg(repo, base, days)}", "--no-merges", "--name-only", "--format=%x00", "--", "*.ts", "*.tsx"],
                         capture_output=True, text=True).stdout
    per_file, pair = defaultdict(int), defaultdict(int)
    for chunk in out.split("\0"):
        fs = sorted({l for l in chunk.splitlines() if l.strip()})
        if not fs or len(fs) > cap:
            continue
        for f in fs:
            per_file[f] += 1
        for i, a in enumerate(fs):
            for b in fs[i + 1:]:
                pair[(a, b)] += 1
    return per_file, pair


def check_cochange(repo, base, gb, gh, files, cfg):
    """A BASE file that shrank into new files, and a file that changes with it in the same commit often, that imported it at BASE and now only
    imports the new files (so the code they change together has been pulled apart)."""
    ratio, need = num(cfg, "cochange_ratio", 0.5), int(num(cfg, "cochange_min_commits", 3))
    added = {h for s, _, h in files if s == "A"}
    hn = set(gh["nodes"])
    hout = defaultdict(set)
    for s, t in gh["edges"]:
        hout[s].add(t)
    bin_ = defaultdict(set)
    for s, t in gb["edges"]:
        bin_[t].add(s)
    per_file, pair = cochange_stats(repo, base, cfg)
    found = []
    for s, b, h in files:
        if s not in "MR" or TS_TEST.search(h) or h not in hn:
            continue
        parts = {n for n in hout[h] if n in added}  # new files that the split source now points at
        if not parts:
            continue
        for p in bin_[b]:  # files that imported the source at BASE
            if p not in hn or h in hout[p]:
                continue
            a, c = sorted((b, p))
            together = pair.get((a, c), 0)
            either = per_file[a] + per_file[c] - together
            if together >= need and either and together / either >= ratio:
                found.append((b, p, together, either))
    if not found:
        return True, [f"split: OK - no split source lost a file that usually changes with it (last {int(num(cfg, 'cochange_days', 90))} days, ratio >= {ratio:g})"]
    return True, [f"WARN split: {Path(b).name} was split and {Path(p).name} (same commit {t} of {e} = {t / e:.0%}) no longer imports it directly" for b, p, t, e in found]


# ---------------------------------------------------------------- feature groups (spectral split of the import graph, same method as the collection map)

def feature_groups(g, scope_nodes, cfg, target):
    """{file: group id}. Modularity-matrix (Newman leading eigenvector) split, recursive, after taking out hubs: screens (files the owners file
    imports) and files that `feature_hub_importers` or more files import. Groups of fewer than 3 files or without enough inner edges stay ungrouped."""
    import numpy as np
    nodes = sorted(scope_nodes)
    ix = {f: i for i, f in enumerate(nodes)}
    imp = defaultdict(int)
    for s, t in g["edges"]:
        if t in ix:
            imp[t] += 1
    hubn = int(num(cfg, "feature_hub_importers", 30))
    screens = set()
    kind, _, arg = (target.get("group_by") or "").partition(":")
    if kind == "owners":
        screens = {t for s, t in g["edges"] if s == arg}
    hub = [imp[f] >= hubn or f in screens for f in nodes]
    n = len(nodes)
    A = np.zeros((n, n))
    for s, t in g["edges"]:
        if s in ix and t in ix and not hub[ix[s]] and not hub[ix[t]]:
            A[ix[s], ix[t]] = A[ix[t], ix[s]] = 1
    k = A.sum(1); m2 = k.sum()
    gamma = num(cfg, "feature_gamma", 1.5)
    if m2 == 0:
        return {}

    def split(idx):
        if len(idx) < 4:
            return [idx]
        B = A[np.ix_(idx, idx)] - gamma * np.outer(k[idx], k[idx]) / m2
        B = B - np.diag(B.sum(1))
        w, v = np.linalg.eigh(B)
        if w[-1] <= 1e-9:
            return [idx]
        s = np.where(v[:, -1] >= 0, 1.0, -1.0)
        for _ in range(3):
            moved = False
            for i in range(len(s)):
                if -4 * s[i] * (B[i] @ s - B[i, i] * s[i]) > 1e-9:
                    s[i] *= -1; moved = True
            if not moved:
                break
        if s @ B @ s <= 1e-9 or abs(s.sum()) == len(s):
            return [idx]
        return split([idx[i] for i in range(len(idx)) if s[i] > 0]) + split([idx[i] for i in range(len(idx)) if s[i] < 0])

    use = [i for i in range(n) if not hub[i]]
    comps = split(use)
    out = {}
    for ci, c in enumerate(comps):
        cs = set(c)
        inside = sum(1 for s, t in g["edges"] if s in ix and t in ix and ix[s] in cs and ix[t] in cs and not hub[ix[s]] and not hub[ix[t]])
        if len(c) >= 3 and inside >= len(c) - 1:
            for i in c:
                out[nodes[i]] = ci
    return out


def merge_candidates(gh, cfg, target, scope=None):
    """Raw pairs and the pairs left after the exclusions. Returns (raw, kept, dropped) where dropped is [(small, importer, reason)]."""
    small_max, merge_max = int(num(cfg, "merge_small_tokens", 700)), int(num(cfg, "merge_max_tokens", 1500))
    raw_max = int(target.get("limit_tokens") or num(cfg, "merge_raw_max_tokens", 2000))
    heavy = {x.strip() for x in cfg.get("merge_heavy_libs", "").split(",") if x.strip()}
    wt = gh["wt"]
    nodes = [f for f in gh["nodes"] if not scope or re.search(scope, f)]
    ns = set(nodes)
    tok = {f: file_tokens(wt / f, target.get("token_mode")) for f in nodes}
    importers = defaultdict(set)
    for s, t in gh["edges"]:
        if s in ns and t in ns:
            importers[t].add(s)
    full_importers = defaultdict(set)  # every src file, not only the scope: a small file used from outside the scope has more than one user
    for s, t in gh["edges"]:
        full_importers[t].add(s)
    test_used = {t for _, t in gh["test_edges"]} | {t for _, t in gh["mocks"]}
    lazy_targets = {t for _, t in gh["lazy"]}
    adj = defaultdict(set)
    for s, t in gh["edges"]:
        adj[s].add(t)
    groups = feature_groups({"edges": {(s, t) for s, t in gh["edges"] if s in ns and t in ns}}, ns, cfg, target)
    roots = set(gh["roots"])
    raw, kept, dropped = [], [], []
    for f in sorted(nodes):
        if tok[f] >= small_max or f in roots or len(full_importers[f]) != 1:
            continue
        (i,) = full_importers[f]
        if i not in ns or groups.get(f) is None or groups.get(f) != groups.get(i) or tok[f] + tok[i] > raw_max:
            continue
        raw.append((f, i))
        why = []
        if tok[f] + tok[i] > merge_max:
            why.append(f"merged {tok[f] + tok[i]} tokens > {merge_max}")
        if f in test_used:
            why.append("a test imports or mocks it")
        if i in gh["facade"]:
            why.append("behind a re-export facade")
        if heavy & set(gh["ext"].get(f, [])):
            why.append("imports " + ", ".join(sorted(heavy & set(gh["ext"][f]))))
        if f in lazy_targets:
            why.append("lazy import boundary")
        if Path(f).suffix != Path(i).suffix:
            why.append(f"kinds differ ({Path(f).suffix} vs {Path(i).suffix})")
        # a cycle would appear if something S imports can get back to I without going through S
        seen, st = {f}, [w for w in adj[f] if w != f]
        back = False
        while st and not back:
            v = st.pop()
            if v == i:
                back = True
                break
            if v in seen:
                continue
            seen.add(v); st.extend(adj[v])
        if back:
            why.append("merging would make an import cycle")
        (dropped if why else kept).append((f, i, "; ".join(why)) if why else (f, i, tok[f] + tok[i]))
    return raw, kept, dropped, tok


def report_merge(gh, cfg, target, scope=None):
    raw, kept, dropped, tok = merge_candidates(gh, cfg, target, scope)
    lines = [f"INFO merge: {len(raw)} pairs before the exclusions, {len(kept)} left (list only - whether they do the same job is for a person to judge)"]
    for f, i, t in kept:
        lines.append(f"INFO merge: candidate {Path(i).name} <- {Path(f).name} ({tok[f]} + {tok[i]} = {t} tokens)")
    for f, i, why in dropped:
        lines.append(f"INFO merge: dropped {Path(f).name} into {Path(i).name} - {why}")
    return True, lines
