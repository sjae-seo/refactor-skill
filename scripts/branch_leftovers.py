#!/usr/bin/env python3
"""List local branches and worktrees left after a piece of work, and say which ones the base branch already holds.

Use it before deleting branches, backup branches, push folders or worktrees (the cleanup skill's git step).
It fetches the base first, so a stale remote-tracking branch cannot make merged work look missing.

For each local branch it reports one verdict:
  merged            the branch tip is an ancestor of the base
  same patches      every commit has a patch-equivalent commit in the base (squash or cherry-pick)
  content in base   a three-way merge into the base changes nothing: the base already has the content
                    (for example the same lines landed through another PR)
  would change      merging still changes these files (listed): real work not in the base
  conflicts         merging conflicts in these files (listed): read them before deleting
For each worktree it adds uncommitted and untracked file counts, because deleting the folder loses those.

It never deletes anything. Read-only except `git fetch`.

  branch_leftovers.py --repo DIR [--base origin/develop] [--no-fetch] [--only REGEX]
  branch_leftovers.py --selftest
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile


def git(repo, *args, check=True):
    p = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
    if check and p.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {p.stderr.strip()}")
    return p


def default_base(repo):
    p = git(repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD", check=False)
    if p.returncode == 0 and p.stdout.strip():
        return p.stdout.strip()
    for cand in ("origin/main", "origin/master", "main", "master"):
        if git(repo, "rev-parse", "--verify", "--quiet", cand, check=False).returncode == 0:
            return cand
    raise RuntimeError("no base branch found; pass --base")


def worktrees(repo):
    out = git(repo, "worktree", "list", "--porcelain").stdout
    res, cur = {}, {}
    for line in out.splitlines() + [""]:
        if not line:
            if cur.get("branch"):
                res[cur["branch"]] = cur["path"]
            cur = {}
        elif line.startswith("worktree "):
            cur["path"] = line[9:]
        elif line.startswith("branch refs/heads/"):
            cur["branch"] = line[len("branch refs/heads/"):]
    return res


def dirty(path):
    p = subprocess.run(["git", "-C", path, "status", "--porcelain"], capture_output=True, text=True)
    lines = [l for l in p.stdout.splitlines() if l]
    untracked = sum(1 for l in lines if l.startswith("??"))
    return len(lines) - untracked, untracked


def verdict(repo, base, branch):
    if git(repo, "merge-base", "--is-ancestor", branch, base, check=False).returncode == 0:
        return "merged", []
    ahead = int(git(repo, "rev-list", "--count", f"{base}..{branch}").stdout.strip())
    cherry = git(repo, "cherry", base, branch).stdout.split()
    marks = [c for c in cherry if c in "+-"]
    if marks and all(m == "-" for m in marks):
        return "same patches", []
    p = git(repo, "merge-tree", "--write-tree", "--name-only", base, branch, check=False)
    lines = p.stdout.splitlines()
    tree = lines[0].strip() if lines else ""
    if p.returncode == 1:
        files = []
        for l in lines[1:]:
            if not l.strip():
                break
            files.append(l.strip())
        return "conflicts", sorted(set(files))
    if p.returncode != 0:
        return f"unknown ({p.stderr.strip()[:80]})", []
    base_tree = git(repo, "rev-parse", f"{base}^{{tree}}").stdout.strip()
    if tree == base_tree:
        return "content in base", []
    files = git(repo, "diff", "--name-only", base_tree, tree).stdout.split()
    return f"would change ({ahead} commits)", files


def report(repo, base, only=None, fetch=True):
    if fetch and "/" in base:
        remote, ref = base.split("/", 1)
        p = git(repo, "fetch", "--quiet", remote, ref, check=False)
        if p.returncode != 0:
            print(f"warning: fetch {base} failed, comparing with the local copy: {p.stderr.strip()[:120]}")
    tip = git(repo, "log", "-1", "--format=%h %cs", base).stdout.strip()
    print(f"base {base} = {tip}")
    wts = worktrees(repo)
    main_wt = git(repo, "rev-parse", "--show-toplevel").stdout.strip()
    branches = git(repo, "for-each-ref", "--format=%(refname:short)", "refs/heads").stdout.split()
    rows = []
    for br in branches:
        if only and not re.search(only, br):
            continue
        v, files = verdict(repo, base, br)
        path = wts.get(br, "")
        extra = ""
        if path:
            mod, unt = dirty(path)
            extra = f"  worktree {path}" + (f" (uncommitted {mod}, untracked {unt})" if mod or unt else " (clean)")
            if os.path.realpath(path) == os.path.realpath(main_wt):
                extra += " [this checkout]"
        rows.append((br, v, files, extra))
        print(f"{v:<26} {br}{extra}")
        for f in files[:15]:
            print(f"    {f}")
        if len(files) > 15:
            print(f"    ... {len(files) - 15} more")
    safe = [r for r in rows if r[1] in ("merged", "same patches", "content in base") and "uncommitted" not in r[3] and "[this checkout]" not in r[3]]
    print(f"\n{len(rows)} branches; {len(safe)} hold nothing the base lacks and have no uncommitted files.")
    print("Before deleting a 'conflicts' or 'would change' branch, read its files: part of it may already be in the base in another form.")
    return rows


def selftest():
    with tempfile.TemporaryDirectory() as d:
        r = os.path.join(d, "repo")
        def g(*a, cwd=None):
            subprocess.run(["git", "-C", cwd or r, *a], check=True, capture_output=True, text=True)
        def write(name, text, cwd=None):
            with open(os.path.join(cwd or r, name), "w") as f:
                f.write(text)
        os.makedirs(r)
        g("init", "-q", "-b", "main")
        g("config", "user.email", "selftest"); g("config", "user.name", "t")
        write("a.txt", "one\ntwo\nthree\n"); write("b.txt", "x\n"); g("add", "."); g("commit", "-qm", "base")
        # merged: branch tip later included by a merge
        g("checkout", "-qb", "merged"); write("c.txt", "c\n"); g("add", "."); g("commit", "-qm", "c")
        g("checkout", "-q", "main"); g("merge", "-q", "--no-ff", "-m", "m", "merged")
        # same patches: cherry-picked into main
        g("checkout", "-qb", "picked"); write("d.txt", "d\n"); g("add", "."); g("commit", "-qm", "d")
        g("checkout", "-q", "main"); write("g.txt", "g\n"); g("add", "."); g("commit", "-qm", "g"); g("cherry-pick", "picked")
        # content in base: same line arrives in main inside a bigger, different commit
        g("checkout", "-qb", "samecontent", "main~1")
        write("a.txt", "one\nTWO\nthree\n"); g("commit", "-qam", "two upper")
        g("checkout", "-q", "main"); write("a.txt", "one\nTWO\nthree\n"); write("e.txt", "e\n"); g("add", "."); g("commit", "-qm", "two upper plus e")
        # would change: real work
        g("checkout", "-qb", "work"); write("f.txt", "f\n"); g("add", "."); g("commit", "-qm", "f")
        g("checkout", "-q", "main")
        # conflicts
        g("checkout", "-qb", "clash", "main~1"); write("b.txt", "y\n"); g("commit", "-qam", "y")
        g("checkout", "-q", "main"); write("b.txt", "z\n"); g("commit", "-qam", "z")
        # worktree with an untracked file
        wt = os.path.join(d, "wt")
        g("worktree", "add", "-q", wt, "work")
        write("scratch.txt", "s\n", cwd=wt)
        import io, contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rows = report(r, "main", fetch=False)
        got = {b: v for b, v, _, _ in rows}
        want = {"merged": "merged", "picked": "same patches", "samecontent": "content in base", "clash": "conflicts"}
        bad = [f"{b}: {got.get(b)} != {v}" for b, v in want.items() if got.get(b) != v]
        if not got.get("work", "").startswith("would change"):
            bad.append(f"work: {got.get('work')}")
        extra = {b: e for b, _, _, e in rows}
        if "untracked 1" not in extra.get("work", ""):
            bad.append(f"work worktree: {extra.get('work')!r}")
        files = {b: f for b, _, f, _ in rows}
        if files.get("clash") != ["b.txt"] or files.get("work") != ["f.txt"]:
            bad.append(f"files: {files}")
        if bad:
            print("selftest FAIL\n" + "\n".join(bad) + "\n" + buf.getvalue())
            return 1
    print("selftest: all ok")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", default=".")
    ap.add_argument("--base")
    ap.add_argument("--no-fetch", action="store_true")
    ap.add_argument("--only", help="regex on branch names")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    base = a.base or default_base(a.repo)
    report(a.repo, base, a.only, fetch=not a.no_fetch)
    return 0


if __name__ == "__main__":
    sys.exit(main())
