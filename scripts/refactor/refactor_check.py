"""Check a TypeScript refactoring commit range for the behavior-preserving rules that review keeps missing.

Rules from the team refactoring rules (the company settings file links them; § below are that document's sections), turned into checks:
  1. exports  - a name a file exported at BASE is gone from that path at HEAD (§5: keep the old path).
                Callers at BASE are counted, so the §5 exception (few callers, same app) can be judged.
  2. mocks    - a test's vi.mock path that the test's own imports no longer reach (the mock silently does nothing).
                Only mocks that are new at HEAD count.
  3. types    - type-check errors compared as a set of (file, code, message), not as a count.
                An error whose (code, message) also disappeared elsewhere is reported as moved, not new.
  4. size     - changed files over the token limit at HEAD, and files that were only a little over at BASE
                (limit..near) and were split instead of trimmed (§4).

Run from anywhere:
  python3 refactor_check.py <BASE> <HEAD> [--repo DIR] [--limit 2000] [--near 2100] [--skip-types] [--allow-moved] [--skip-split] [--scope REGEX]
  5. split    - what goes wrong right after a file is split (refactor_check/split_checks.py, spec refactor-check-split.md; thresholds in refactor-fast.tsv):
                FAIL a file unreachable from the entries at HEAD that was reachable or absent at BASE; FAIL an import cycle at HEAD that is not inside one at BASE.
                WARN several new files under 500 tokens; WARN a name exported at HEAD that was a non-exported top-level declaration of a changed file at BASE;
                WARN a split file whose usual same-commit partner (last 90 days) no longer imports it directly.
                WARN a new file (or one that was not before) with only `export ... from` statements; `// refactor-check: keep re-export` marks it intended (INFO kept).
                INFO merge candidates (small file, one importer, same feature group, merged <=1,500 tokens, minus the exclusions) - list only.
                --scope REGEX narrows the merge-candidate list and the feature grouping to the files it matches.
A Python repo (language from refactor-targets.tsv, else by file extensions) is handed to refactor_check_py.py.
Source root, import alias and the default limit come from refactor-targets.tsv when the repo has a row there.
Exit 1 when a check fails. Builds detached worktrees for BASE and HEAD next to the repo (refactor-check-XXXXXXXX) and removes them after,
also on SIGTERM/SIGINT (exit 128+signal). A folder a SIGKILLed run left is removed by a later run once it is an hour old, unused and clean.
BASE is the commit HEAD grew from. For a branch whose base branch has moved on, pass `git merge-base origin/staging HEAD`, not
origin/staging: the checks compare the two trees, so base-side changes since the fork would count as this range's changes.
A "WARN base:" line with the fork point comes first when BASE is not an ancestor of HEAD.
"""
import argparse, json, os, re, subprocess, sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent / "refactor_check"
sys.path.insert(0, str(HERE))
from rc_common import load_target, detect_lang, require_sources, borrow_typescript, fast_cfg, make_tmp, cleanup  # noqa: E402
TS_ERR = re.compile(r"^(?P<file>[^(\s]+)\(\d+,\d+\): error (?P<code>TS\d+): (?P<msg>.*)$")


def sh(cwd, *cmd, check=True):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if check and r.returncode != 0:
        sys.exit(f"failed: {' '.join(cmd)}\n{r.stderr[-800:]}")
    return r.stdout


def worktree(repo, rev, tmp):
    d = Path(tmp) / rev[:12]
    sh(repo, "git", "worktree", "add", "-q", "--detach", str(d), rev)
    nm = Path(repo) / "node_modules"
    if nm.exists():
        os.symlink(nm.resolve(), d / "node_modules")
    borrow_typescript(d)
    return d


def changed(repo, base, head):
    rows = sh(repo, "git", "diff", "--name-status", "-M", base, head, "--", "*.ts", "*.tsx").splitlines()
    out = []
    for r in rows:
        p = r.split("\t")
        out.append((p[0][0], p[1], p[-1]))  # status, path at base, path at head
    return out


def check_exports(bdir, hdir, files, allow_moved):
    base_paths = [b for s, b, _ in files if s in "MDR" and not re.search(r"\.test\.tsx?$", b)]
    if not base_paths:
        return True, ["exports: no changed source file existed at BASE"]
    before = json.loads(sh(bdir, "node", str(HERE / "exports.mjs"), *base_paths))
    after = json.loads(sh(hdir, "node", str(HERE / "exports.mjs"), *base_paths))
    lines, ok = [], True
    for p in base_paths:
        gone = sorted(set(before[p] or []) - set(after[p] or []))
        if not gone:
            continue
        users = sh(bdir, "git", "grep", "-l", "-E", r"(from|mock\()\s*['\"][^'\"]*/" + re.escape(Path(p).with_suffix("").name) + r"['\"]", "--", os.environ.get("REFACTOR_SRC", "src"), check=False).split()
        deleted = {b for s2, b, _ in files if s2 == "D"}
        users = [u for u in users if u != p and u not in deleted and re.search(r"\b(" + "|".join(map(re.escape, gone)) + r")\b", (bdir / u).read_text(errors="ignore"))]
        tests = sum(1 for u in users if ".test." in u)
        if not users:
            lines.append(f"exports: note {p} drops {', '.join(gone)} - nobody left uses them")
            continue
        # Merged in the same range: the file is gone and every BASE user now imports these names from somewhere else
        # (what a merge-candidate report asks for). A file that stays but drops an export still falls under §5.
        old_import = re.compile(r"(from|mock\()\s*['\"][^'\"]*/" + re.escape(Path(p).with_suffix("").name) + r"['\"]")
        still = [u for u in users if (hdir / u).exists() and old_import.search((hdir / u).read_text(errors="ignore"))]
        if not still and not (hdir / p).exists():
            lines.append(f"exports: note {p} drops {', '.join(gone)} - merged away in this range: all {len(users)} files that used them at BASE now import from elsewhere ({tests} tests)")
            continue
        lines.append(f"exports: {p} no longer exports {', '.join(gone)} - files that used these names at BASE: {len(users)} ({tests} tests)")
        ok = ok and allow_moved
    if not any("no longer exports" in l for l in lines):
        lines.append(f"exports: OK - no exported name that someone still uses was lost ({len(base_paths)} files checked)")
    if allow_moved and any("no longer exports" in l for l in lines):
        lines.append("exports: allowed by --allow-moved (§5 exception); say 'import paths only, N files' in the PR body")
    return ok, lines


def dead_mocks(d):
    out = sh(d, "node", str(HERE / "dead_mocks.mjs"), check=False)
    return {l for l in out.splitlines() if l.startswith("DEAD")}, out.strip().splitlines()[-1:] or [""]


def check_mocks(bdir, hdir):
    b, _ = dead_mocks(bdir)
    h, summary = dead_mocks(hdir)
    new = sorted(h - b)
    lines = [f"mocks: {l}" for l in new] or [f"mocks: OK - no new unreached vi.mock ({summary[0]})"]
    return not new, lines


def type_errors(d):
    cfg = "tsconfig.app.json" if (d / "tsconfig.app.json").exists() else "tsconfig.json"
    out = sh(d, "npx", "tsc", "--noEmit", "-p", cfg, check=False)
    return Counter((m["file"], m["code"], m["msg"]) for m in map(TS_ERR.match, out.splitlines()) if m)


def check_types(bdir, hdir):
    b, h = type_errors(bdir), type_errors(hdir)
    new = h - b
    gone = b - h
    gone_msgs = Counter((c, m) for (_, c, m), n in gone.items() for _ in range(n))
    really_new = []
    for (f, c, m), n in new.items():
        for _ in range(n):
            if gone_msgs[(c, m)] > 0:
                gone_msgs[(c, m)] -= 1
            else:
                really_new.append(f"{f} {c} {m[:120]}")
    lines = [f"types: BASE {sum(b.values())} errors, HEAD {sum(h.values())}; new {len(really_new)}"]
    lines += [f"types: NEW {x}" for x in really_new[:20]]
    return not really_new, lines


def tokens(path):
    import tiktoken
    return len(tiktoken.get_encoding("cl100k_base").encode(Path(path).read_text(errors="ignore")))


def check_size(bdir, hdir, files, limit, near):
    lines, ok = [], True
    added = [h for s, _, h in files if s == "A" and not re.search(r"\.test\.tsx?$", h)]
    for s, b, h in files:
        if re.search(r"\.test\.tsx?$", h) or s == "D":
            continue
        t = tokens(hdir / h)
        t0 = tokens(bdir / b) if s in "MR" else 0
        if t > limit and (s == "A" or t0 <= limit or t > t0 * 1.01):
            ok = False
            lines.append(f"size: {h} is {t} tokens at HEAD (limit {limit}; BASE {t0 or 'new'})")
        elif t > limit:
            lines.append(f"size: note {h} was already over ({t0} -> {t}), not grown more than 1%")
        if s in "MR" and added:
            if limit < t0 <= near and t < t0 * 0.7:
                lines.append(f"size: {b} was {t0} tokens (just over) and was split to {t} - §4 says trim instead")
    return ok, lines or [f"size: OK - every changed file at HEAD is under {limit} tokens"]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("base", nargs="?"); ap.add_argument("head", nargs="?")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--near", type=int, default=2100)
    ap.add_argument("--skip-types", action="store_true")
    ap.add_argument("--allow-moved", action="store_true")
    ap.add_argument("--skip-split", action="store_true")
    ap.add_argument("--scope", default=None)
    ap.add_argument("--selftest", action="store_true", help="run the shared self-test (TypeScript and Python cases)")
    a = ap.parse_args()
    if a.selftest:
        sys.path.insert(0, str(Path(__file__).resolve().parent / "refactor_check"))
        import selftest
        sys.exit(selftest.main())
    if not (a.base and a.head):
        ap.error("BASE and HEAD are required")
    repo = sh(a.repo, "git", "rev-parse", "--show-toplevel").strip()
    base, head = (sh(repo, "git", "rev-parse", r).strip() for r in (a.base, a.head))
    if subprocess.run(["git", "merge-base", "--is-ancestor", base, head], cwd=repo).returncode != 0:
        fork = sh(repo, "git", "merge-base", base, head, check=False).strip()
        print(f"WARN base: BASE {base[:8]} is not an ancestor of HEAD {head[:8]} - changes on the base side since the fork count as changes here"
              + (f" and can raise false FAILs; for a branch rerun with BASE = fork point {fork[:8]}" if fork else ""), flush=True)
    require_sources(repo, head)
    target = load_target(repo)
    if detect_lang(repo, head, target) == "py":
        import refactor_check_py
        sys.exit(refactor_check_py.run(a, repo, base, head, target))
    if base == head:
        sys.stderr.write("BASE and HEAD are the same commit: this tool compares two. For a review, run `refactor_score BASE BASE`\n")
        sys.exit(2)
    a.limit = a.limit or int(target.get("limit_tokens") or 2000)
    os.environ["REFACTOR_SRC"] = target.get("src") or "src"
    os.environ["REFACTOR_ALIAS"] = target.get("alias") or "@/=src/"
    files = changed(repo, base, head)
    tmp = make_tmp(repo)
    try:
        bdir, hdir = worktree(repo, base, tmp), worktree(repo, head, tmp)
        results = [check_exports(bdir, hdir, files, a.allow_moved), check_mocks(bdir, hdir), check_size(bdir, hdir, files, a.limit, a.near)]
        if not a.skip_split:
            import split_checks
            cfg = fast_cfg()
            gb, gh = split_checks.build_full(bdir, target), split_checks.build_full(hdir, target)
            results.append(split_checks.check_dead_and_cycles(gb, gh))
            results.append(split_checks.check_small_new(hdir, files, cfg, target))
            results.append(split_checks.check_new_exports(bdir, hdir, files))
            results.append(split_checks.check_cochange(repo, base, gb, gh, files, cfg))
            results.append(split_checks.check_passthrough(gb, gh, files))
            results.append(split_checks.report_merge(gh, cfg, target, a.scope))
        if not a.skip_types:
            results.append(check_types(bdir, hdir))
    finally:
        cleanup(repo, tmp)
    print(f"refactor_check {base[:8]}..{head[:8]} ({len(files)} changed TS files)")
    for ok, lines in results:
        for l in lines:
            print(l if l.startswith(("WARN ", "INFO ")) else ("PASS " if ok or " OK - " in l else "FAIL ") + l)
    sys.exit(0 if all(ok for ok, _ in results) else 1)


if __name__ == "__main__":
    main()
