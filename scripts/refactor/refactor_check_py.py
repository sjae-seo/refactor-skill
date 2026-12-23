"""Check a Python refactoring commit range for the behavior-preserving rules that review keeps missing (Python twin of refactor_check.py).

Rules from the team refactoring rules (the company settings file links them; § below are that document's sections), turned into checks:
  1. names  - a public top-level name (def, class, variable, imported name) a module had at BASE is gone from the same
              dotted module path at HEAD (§5: keep the old path). Callers at BASE are counted (ast, not grep).
  2. patch  - a mock.patch / patch.object / monkeypatch.setattr target in a test that does not resolve to a module attribute
              at HEAD: it resolved at BASE (the change broke it), or the test is new/changed and it never resolved.
  3. types  - mypy errors compared as a set of (file, code, message), only when mypy is configured and the repo's own .venv has it.
              Skipped with a note otherwise. Never installs or syncs anything.
  4. size   - changed files over the token limit at HEAD (only when the repo's tsv row sets a limit or --limit is given).
  5. reexport - a module only passes a name on (`from x import n` or `n = mod.n`, never read in the module itself) while other non-test
              files still reach n through it. FAIL for a re-export that is new at HEAD or gained users; audit mode (BASE == HEAD) fails
              every one; older ones are a note. A declared front door is skipped: the name is in the module's `__all__`, the import
              line has a `front-door` comment, or every user is a consumer listed in the tsv column `front_doors` (files, or folders
              ending in `/`). Package `__init__.py` files are not looked at.
  6. unbound-patch - a test patch target `pkg.mod.name` where mod never reads `name` itself and no non-test file reaches it through
              mod: the patch binds nothing that runs and the test still passes. Same FAIL / note rule as `patch`.
  7. patch-count - (only when named in --only; never fails) how many patch targets the tests have per module at BASE and at HEAD, with the
              change, so the cost of a split ("api.pkg.views.* 138 -> 154") is a number and not a hand count. Targets that are the module
              itself count under the module; with --path only modules whose file matches are listed.

Run from anywhere (refactor_check.py also forwards here when the repo is Python):
  python3 refactor_check_py.py <BASE> <HEAD> [--repo DIR] [--limit N] [--skip-types] [--allow-moved] [--only names,patch,...] [--path REGEX] [--selftest]
  --only takes a comma list of: names patch size types reexport unbound-patch patch-count (patch-count runs only when named).
  --path REGEX keeps the per-file checks (names patch reexport unbound-patch patch-count) to files whose path matches (a module for reexport, the
  patched module or the test file for the patch checks); with it, names that only tests reach are listed too, not just counted.
  BASE == HEAD is an audit of the whole tree at that commit.
Per-repo settings: refactor-targets.tsv. Exit 1 when a check fails. Worktrees for BASE and HEAD are made next to the repo and removed.
"""
import argparse, ast, re, subprocess, sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "refactor_check"))
from rc_common import (sh, load_target, require_sources, worktree, make_tmp, cleanup, tracked, file_tokens, PY_TEST, split_list)  # noqa: E402
from py_tools import Tree, analyze, patch_targets, resolve_target, resolve_from, file_aliases, chain  # noqa: E402

MYPY_ERR = re.compile(r"^(?P<file>[^:\s][^:]*):\d+(?::\d+)?: error: (?P<msg>.*?)(?:  \[(?P<code>[\w-]+)\])?$")
SKIP_PATH = re.compile(r"(^|/)migrations/")


def changed(repo, base, head):
    out = []
    for r in sh(repo, "git", "diff", "--name-status", "-M", base, head, "--", "*.py").splitlines():
        p = r.split("\t")
        out.append((p[0][0], p[1], p[-1]))
    return out


def src_of(target):
    return target.get("src") or "."


def check_names(btree, htree, files, allow_moved, only=None):
    deleted = {b for s, b, _ in files if s == "D"}
    _, usage, _ = analyze(btree)
    lines, ok, checked = [], True, 0
    for s, b, h in files:
        if s not in "MDR" or PY_TEST.search(b) or b not in btree.mod_of or (only and not only.search(b)):
            continue
        mod = btree.mod_of[b]
        before = btree.public(mod)
        if before is None:
            continue
        checked += 1
        after = htree.public(mod)
        hinfo = htree.info(mod)
        if after is None:
            gone = sorted(before)
        elif hinfo and (hinfo["star"] or hinfo["getattr"]):
            continue
        else:
            gone = sorted(before - after)
        if not gone:
            continue
        users = {}
        for n in gone:
            u = {x for x in usage.get((mod, n), set()) if x != b and x not in deleted}
            if u:
                users[n] = u
        if not users:
            lines.append(f"names: note {b} drops {len(gone)} name(s) ({', '.join(gone[:6])}{'...' if len(gone) > 6 else ''}) - nobody left uses them")
            continue
        for n, u in sorted(users.items()):
            tests = sum(1 for x in u if PY_TEST.search(x))
            lines.append(f"names: {b} no longer has {n} at module {mod} - files that used it at BASE: {len(u)} ({tests} tests)")
        ok = ok and allow_moved
    if not any("no longer has" in l for l in lines):
        lines.append(f"names: OK - no public name that someone still uses was lost ({checked} changed modules checked)")
    elif allow_moved:
        lines.append("names: allowed by --allow-moved (§5 exception); say 'import paths only, N files' in the PR body")
    return ok, lines


def check_patch(btree, htree, files, only=None):
    """Patch targets in every test file at HEAD. FAIL: resolved at BASE but not HEAD, or new in a changed test and never resolved."""
    changed_tests = {h for s, _, h in files if s in "AMR" and PY_TEST.search(h)}
    base_of = {h: b for s, b, h in files if s in "MR"}
    lines, bad, total, pre = [], 0, 0, 0
    for f in htree.files:
        if not PY_TEST.search(f):
            continue
        for lineno, target in patch_targets(htree, f, btree.path_of):
            if only and not (only.search(f) or only.search(target_file(htree, btree, target))):
                continue
            total += 1
            now = resolve_target(htree, target)
            if now is None or now[0]:
                continue
            was = resolve_target(btree, target)
            if was and was[0]:
                lines.append(f"patch: {f}:{lineno} patches '{target}' - resolved at BASE, not at HEAD ({now[1]})")
                bad += 1
            elif f in changed_tests:
                old = base_of.get(f)
                old_has = old in btree.files and any(t == target for _, t in patch_targets(btree, old, htree.path_of))
                if old_has:
                    pre += 1
                else:
                    lines.append(f"patch: {f}:{lineno} patches '{target}' - added or changed here and does not resolve at HEAD ({now[1]})")
                    bad += 1
            else:
                pre += 1
    if not bad:
        lines.append(f"patch: OK - every repo-local patch target resolves ({total} targets in tests; {pre} were already broken at BASE and left alone)")
    return not bad, lines


def target_file(htree, btree, target):
    """File of the module a patch target points into ('' when it resolves nowhere)."""
    parts = target.split(".")
    for tree in (htree, btree):
        for k in range(len(parts), 0, -1):
            m = ".".join(parts[:k])
            if m in tree.path_of:
                return tree.path_of[m]
    return ""


def patch_module(tree, other, target):
    """Dotted module a patch target belongs to: the longest prefix that is a module in tree or other, else the target without its last part."""
    parts = target.split(".")
    for k in range(len(parts), 0, -1):
        m = ".".join(parts[:k])
        if m in tree.path_of or m in other.path_of:
            return m
    return ".".join(parts[:-1]) or target


def check_patch_count(btree, htree, only=None):
    """Patch targets in tests per module at BASE and HEAD. Informational: never fails."""
    counts = []
    for tree, other in ((btree, htree), (htree, btree)):
        c = Counter()
        for f in tree.files:
            if PY_TEST.search(f):
                for _, target in patch_targets(tree, f, other.path_of):
                    mod = patch_module(tree, other, target)
                    if only and not (only.search(tree.path_of.get(mod) or other.path_of.get(mod) or "") or only.search(mod)):
                        continue
                    c[mod] += 1
        counts.append(c)
    bc, hc = counts
    rows = sorted(((m, bc[m], hc[m]) for m in set(bc) | set(hc)), key=lambda r: (-abs(r[2] - r[1]), -r[2], r[0]))
    lines = [f"patch-count: {sum(bc.values())} -> {sum(hc.values())} patch targets in tests over {len(rows)} modules{' (matching --path)' if only else ''}; {sum(1 for r in rows if r[1] != r[2])} modules changed"]
    for m, b, h in rows:
        if b != h or only:
            lines.append(f"patch-count:   {m} {b} -> {h} ({h - b:+d})")
    return True, lines


FRONT_DOOR_MARK = re.compile(r"front[- ]door", re.I)
CHECKS = ("names", "patch", "size", "types", "reexport", "unbound-patch")
OPTIONAL = ("patch-count",)  # runs only when named in --only


def declared_all(tree):
    """Names in a module's `__all__ = [...]` (a declared public list), or an empty set."""
    out = set()
    for s in tree.body:
        if isinstance(s, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__all__" for t in s.targets) and isinstance(s.value, (ast.List, ast.Tuple)):
            out |= {e.value for e in s.value.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)}
    return out


def _top_level(stmts):
    for s in stmts:
        if isinstance(s, (ast.If, ast.Try, ast.With)):
            for part in (getattr(s, "body", []), getattr(s, "orelse", []), getattr(s, "finalbody", []), *[h.body for h in getattr(s, "handlers", [])]):
                yield from _top_level(part)
        else:
            yield s


def module_reads(tree):
    """Names a module reads as globals: Load names, minus those a function shadows with a parameter, an assignment or a `global`-less local."""
    reads = set()

    def visit(node, local):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            a = node.args
            args = {x.arg for x in a.posonlyargs + a.args + a.kwonlyargs} | {x.arg for x in (a.vararg, a.kwarg) if x}
            body = node.body if isinstance(node.body, list) else [node.body]
            stores = {n.id for b in body for n in ast.walk(b) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
            declared_global = {g for b in body for n in ast.walk(b) if isinstance(n, ast.Global) for g in n.names}
            local = local | args | (stores - declared_global)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id not in local:
            reads.add(node.id)
        for child in ast.iter_child_nodes(node):
            visit(child, local)

    visit(tree, frozenset())
    return reads


def find_reexports(tree):
    """{(module, name): defining_module} for names a module only passes on: bound by `from <repo module> import n` or `n = <repo module>.n`
    at module level, never read as a name in the module itself, not in `__all__`, no `front-door` comment on the import. Test files and
    package __init__.py files are not looked at."""
    out = {}
    for f in tree.files:
        if PY_TEST.search(f) or f.endswith("__init__.py") or SKIP_PATH.search(f):
            continue
        t = tree.parse(f)
        if t is None:
            continue
        mod, mods = tree.mod_of[f], tree.path_of
        reads = module_reads(t)
        declared = declared_all(t)
        lines = (tree.root / f).read_text(errors="ignore").splitlines()
        alias = None
        for s in _top_level(t.body):
            if isinstance(s, ast.ImportFrom):
                src = resolve_from(tree, f, s)
                if src not in mods or src == mod:
                    continue
                if FRONT_DOOR_MARK.search("\n".join(lines[s.lineno - 1:getattr(s, "end_lineno", s.lineno)])):
                    continue
                for a in s.names:
                    name = a.asname or a.name
                    if a.name == "*" or f"{src}.{a.name}" in mods or name in reads or name in declared:
                        continue
                    out[(mod, name)] = src
            elif isinstance(s, ast.Assign) and len(s.targets) == 1 and isinstance(s.targets[0], ast.Name) and isinstance(s.value, ast.Attribute):
                name, parts = s.targets[0].id, chain(s.value)
                if alias is None:
                    alias = file_aliases(tree, f)
                if not parts or len(parts) != 2 or parts[0] not in alias or name in reads or name in declared:
                    continue
                if FRONT_DOOR_MARK.search(lines[s.lineno - 1]):
                    continue
                out[(mod, name)] = alias[parts[0]]
    return out


def _front_door(f, doors):
    return any(f == d or (d.endswith("/") and f.startswith(d)) for d in doors)


def reexport_users(tree, usage, found, doors):
    """{(module, name): sorted non-test files outside the module (and outside the declared front doors) that reach name through module}"""
    res = {}
    for (mod, name) in found:
        own = tree.path_of[mod]
        us = sorted(u for u in usage.get((mod, name), ()) if u != own and not PY_TEST.search(u) and not _front_door(u, doors))
        res[(mod, name)] = us
    return res


def check_reexport(btree, htree, target, audit, only=None):
    doors = split_list(target.get("front_doors") or "")
    _, h_usage, _ = analyze(htree)
    h_found = find_reexports(htree)
    if only:
        h_found = {k: v for k, v in h_found.items() if only.search(htree.path_of[k[0]])}
    h_users = reexport_users(htree, h_usage, h_found, doors)
    if audit:
        b_users = {}
    else:
        _, b_usage, _ = analyze(btree)
        b_users = reexport_users(btree, b_usage, {k: v for k, v in find_reexports(btree).items() if k in h_found}, doors)
    bad, old = {}, {}
    for key, us in h_users.items():
        if not us:
            continue
        before = b_users.get(key)
        (bad if audit or before is None or len(us) > len(before) else old)[key] = us
    lines = []
    for group, note in ((bad, ""), (old, "note (already at BASE, not grown) ")):
        by_mod = {}
        for (mod, name), us in sorted(group.items()):
            by_mod.setdefault(mod, []).append((name, us))
        for mod, items in by_mod.items():
            lines.append(f"reexport: {note}{htree.path_of[mod]} passes on {len(items)} name(s) that non-test files still reach through it (import them from where they are defined and delete the re-export, or declare a front door):")
            for name, us in items[:10]:
                lines.append(f"reexport:   {name} <- {h_found[(mod, name)]}; used by {len(us)}: {', '.join(us[:3])}{' ...' if len(us) > 3 else ''}")
            if len(items) > 10:
                lines.append(f"reexport:   ... {len(items) - 10} more names")
    tests_only = sum(1 for us in h_users.values() if not us)
    if only and tests_only:  # in an area review the names that only tests reach are the ones to read, so list them
        by_mod = {}
        for (mod, name), us in sorted(h_users.items()):
            if not us:
                by_mod.setdefault(mod, []).append(name)
        for mod, names in by_mod.items():
            lines.append(f"reexport: note (reached only by tests or front doors) {htree.path_of[mod]}: {', '.join(names)}")
    lines.append(f"reexport: {'OK - ' if not bad else ''}{len(h_found)} pass-through name(s) in {len({m for m, _ in h_found})} modules; {len(bad)} reached by non-test files and new or grown, {len(old)} older and unchanged, {tests_only} reached by nobody outside tests and front doors"
                 + (" (audit of one commit)" if audit else ""))
    return not bad, lines


def check_unbound_patch(btree, htree, files, audit, only=None):
    """A patch target `pkg.mod.name` whose module never reads `name` and that no non-test file reaches through the module."""
    changed_tests = {h for s, _, h in files if s in "AMR" and PY_TEST.search(h)}
    _, usage, _ = analyze(htree)
    reads = {}
    lines, bad, total, pre = [], 0, 0, 0
    for f in htree.files:
        if not PY_TEST.search(f):
            continue
        for lineno, target in patch_targets(htree, f, btree.path_of):
            parts = target.split(".")
            mod = next((".".join(parts[:k]) for k in range(len(parts) - 1, 0, -1) if ".".join(parts[:k]) in htree.path_of), None)
            if mod is None or len(parts) != len(mod.split(".")) + 1:
                continue
            name, mf = parts[-1], htree.path_of[mod]
            if only and not (only.search(f) or only.search(mf)):
                continue
            info = htree.info(mod)
            if info is None or name not in info["names"]:
                continue
            total += 1
            if mod not in reads:
                t = htree.parse(mf)
                reads[mod] = module_reads(t) if t else None
            if reads[mod] is None or name in reads[mod]:
                continue
            if any(u != mf and not PY_TEST.search(u) for u in usage.get((mod, name), ())):
                continue
            if audit or f in changed_tests:
                lines.append(f"unbound-patch: {f}:{lineno} patches '{target}' - {mod} never reads {name} and no non-test file reaches it through {mod}; the patch changes nothing that runs")
                bad += 1
            else:
                pre += 1
    if not bad:
        lines.append(f"unbound-patch: OK - every repo-local patch target is read through its module ({total} targets checked; {pre} older ones bind nothing and are left alone)")
    return not bad, lines


def mypy_configured(d):
    for n in ("mypy.ini", ".mypy.ini", "mypy-strict.ini"):
        if (d / n).exists():
            return True
    for n, pat in (("pyproject.toml", r"^\[tool\.mypy\]"), ("setup.cfg", r"^\[mypy\]")):
        if (d / n).exists() and re.search(pat, (d / n).read_text(errors="ignore"), re.M):
            return True
    return False


def mypy_errors(d, rev_files, target):
    exe = d / ".venv" / "bin" / "mypy"
    env_file = Path(target["env_file"]).expanduser() if target.get("env_file") else None
    if env_file and env_file.exists() and not (d / ".env").exists():
        (d / ".env").symlink_to(env_file)
    spec = target.get("mypy") or "{changed}"
    files = [f for f in rev_files if (d / f).exists() and not SKIP_PATH.search(f) and not f.endswith("__init__.pyi")]
    if "{changed}" in spec and not files:
        return Counter(), "no changed Python file at this revision"
    args = []
    for a in split_list(spec):
        args += files if a == "{changed}" else [a]
    r = subprocess.run([str(exe), "--no-error-summary", "--no-color-output", "--show-error-codes", "--cache-dir", str(d / ".mypy_cache_rc")] + args,
                       cwd=d, capture_output=True, text=True)
    errs = Counter()
    for l in r.stdout.splitlines():
        m = MYPY_ERR.match(l)
        if m:
            errs[(m["file"], m["code"] or "", m["msg"])] += 1
    if r.returncode >= 2 and not errs:
        text = (r.stdout + r.stderr).strip().splitlines() or ["mypy crashed"]
        return None, next((l for l in text if "Error" in l or l.startswith("error")), text[-1])
    return errs, ""


def check_types(bdir, hdir, files, target):
    if not mypy_configured(hdir):
        return True, ["types: skipped - mypy is not configured in this repo"]
    if not (hdir / ".venv" / "bin" / "mypy").exists():
        return True, ["types: skipped - no .venv/bin/mypy in the repo (this tool never installs or syncs)"]
    b, why_b = mypy_errors(bdir, [b for s, b, _ in files if s != "A"], target)
    h, why_h = mypy_errors(hdir, [h for s, _, h in files if s != "D"], target)
    if b is None or h is None:
        return True, [f"types: skipped - mypy would not run ({why_b if b is None else why_h})"]
    new, gone = h - b, b - h
    gone_msgs = Counter((c, m) for (_, c, m), n in gone.items() for _ in range(n))
    really_new = []
    for (f, c, m), n in new.items():
        for _ in range(n):
            if gone_msgs[(c, m)] > 0:
                gone_msgs[(c, m)] -= 1
            else:
                really_new.append(f"{f} [{c}] {m[:120]}")
    lines = [f"types: BASE {sum(b.values())} errors, HEAD {sum(h.values())}; new {len(really_new)} (mypy args: {target.get('mypy') or '{changed}'})"]
    lines += [f"types: NEW {x}" for x in really_new[:20]]
    return not really_new, lines


def check_size(bdir, hdir, files, limit, mode):
    if not limit:
        return True, ["size: skipped - no token limit for this repo (set limit_tokens in refactor-targets.tsv or pass --limit)"]
    lines, ok = [], True
    for s, b, h in files:
        if s == "D" or PY_TEST.search(h):
            continue
        t = file_tokens(hdir / h, mode)
        t0 = file_tokens(bdir / b, mode) if s in "MR" else 0
        if t > limit and (s == "A" or t0 <= limit or t > t0 * 1.01):
            ok = False
            lines.append(f"size: {h} is {t} tokens at HEAD (limit {limit}; BASE {t0 or 'new'})")
        elif t > limit:
            lines.append(f"size: note {h} was already over ({t0} -> {t}), not grown more than 1%")
    return ok, lines or [f"size: OK - every changed file at HEAD is under {limit} tokens"]


def run(a, repo, base, head, target):
    files = changed(repo, base, head)
    tmp = make_tmp(repo)
    try:
        bdir = worktree(repo, base, tmp, link_node_modules=False)
        hdir = bdir if head == base else worktree(repo, head, tmp, link_node_modules=False)  # BASE == HEAD: audit of one commit
        src = src_of(target)
        btree = Tree(bdir, src, tracked(bdir, [".py"]))
        htree = btree if hdir == bdir else Tree(hdir, src, tracked(hdir, [".py"]))
        limit = a.limit if a.limit is not None else (int(target["limit_tokens"]) if target.get("limit_tokens") else None)
        want = set(a.only.split(",")) if getattr(a, "only", None) else set(CHECKS)
        only = re.compile(a.path) if getattr(a, "path", None) else None
        audit = base == head
        results = []
        if "names" in want:
            results.append(check_names(btree, htree, files, a.allow_moved, only))
        if "patch" in want:
            results.append(check_patch(btree, htree, files, only))
        if "size" in want:
            results.append(check_size(bdir, hdir, files, limit, target.get("token_mode")))
        if "types" in want and not a.skip_types:
            results.append(check_types(bdir, hdir, files, target))
        if "reexport" in want:
            results.append(check_reexport(btree, htree, target, audit, only))
        if "unbound-patch" in want:
            results.append(check_unbound_patch(btree, htree, files, audit, only))
        if "patch-count" in want:
            results.append(check_patch_count(btree, htree, only))
    finally:
        cleanup(repo, tmp)
    print(f"refactor_check {base[:8]}..{head[:8]} ({len(files)} changed Python files)")
    for ok, lines in results:
        for l in lines:
            print(("PASS " if ok else "FAIL ") + l)
    return 0 if all(ok for ok, _ in results) else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("base", nargs="?"); ap.add_argument("head", nargs="?")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--skip-types", action="store_true")
    ap.add_argument("--allow-moved", action="store_true")
    ap.add_argument("--only", default=None, help="comma list of checks to run: " + " ".join(CHECKS + OPTIONAL))
    ap.add_argument("--path", default=None, help="regex on file paths: keep the per-file checks (names patch reexport unbound-patch patch-count) to the matching files")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.only and (set(a.only.split(",")) - set(CHECKS + OPTIONAL)):
        ap.error("--only takes: " + " ".join(CHECKS + OPTIONAL))
    if a.selftest:
        sys.path.insert(0, str(Path(__file__).resolve().parent / "refactor_check"))
        import selftest
        sys.exit(selftest.main())
    if not (a.base and a.head):
        ap.error("BASE and HEAD are required")
    repo = sh(a.repo, "git", "rev-parse", "--show-toplevel").strip()
    base, head = (sh(repo, "git", "rev-parse", r).strip() for r in (a.base, a.head))
    require_sources(repo, head)
    sys.exit(run(a, repo, base, head, load_target(repo)))


if __name__ == "__main__":
    main()
