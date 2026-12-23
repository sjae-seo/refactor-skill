"""Rebuild a stack of branches on a new base, one layer at a time, and check the result.

  python3 restack.py <NEW_BASE> <BRANCH>... [--each "CMD"] [--prefix restack/] [--repo DIR] [--keep]

  NEW_BASE  the commit or branch the stack should now sit on (for example the updated main)
  BRANCH... the layers, lowest first. Each layer's own commits are cherry-picked on top of the previous layer, skipping commits
            whose patch is already there (git's patch-id match), the same rule as stack_check.py --pick.
  --each    a command run inside the rebuilt tree after every layer (none by default). The environment variable RESTACK_BRANCH
            holds the layer's branch name. A non-zero exit stops the run at that layer.
  --prefix  the rebuilt layers are written as new branches named <prefix><branch>. The original branches are never moved.

The work happens in a throwaway detached worktree. A cherry-pick conflict is never resolved here: the run stops, aborts that pick,
and prints the layer, the commit and the conflicting files (exit 2). A failed --each command stops the run too (exit 3).
Nothing is pushed. When every layer is rebuilt it prints one line from stack_check.py (the rebuilt top against a replay of the old
layers on the new base) and one range-diff line (old stack against new stack: same / changed / dropped / added commits).
Exit 0 when all layers are rebuilt, the replay matches and every --each command passed.
"""
import argparse, os, re, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
GIT = ["git", "-c", "user.name=restack", "-c", "user.email=restack@localhost", "-c", "commit.gpgsign=false"]


def git(cwd, *a, check=True):
    r = subprocess.run([*GIT, *a], cwd=cwd, capture_output=True, text=True)
    if check and r.returncode != 0:
        sys.exit(f"failed: git {' '.join(a)}\n{(r.stderr or r.stdout)[-800:]}")
    return r


def range_diff_summary(repo, old_base, old_top, new_base, new_top):
    r = git(repo, "range-diff", "--no-color", f"{old_base}..{old_top}", f"{new_base}..{new_top}", check=False)
    if r.returncode != 0:
        return f"range-diff: not available ({r.stderr.strip()[:120]})"
    n = {"=": 0, "!": 0, "<": 0, ">": 0}
    for ln in r.stdout.splitlines():
        m = re.match(r"^\s*\S+:\s+\S+\s+([=!<>])\s+\S+:", ln)
        if m:
            n[m.group(1)] += 1
    return f"range-diff: {n['=']} same, {n['!']} changed, {n['<']} dropped, {n['>']} added"


def restack(new_base, branches, each=None, prefix="restack/", repo=".", keep=False, out=print):
    repo = git(repo, "rev-parse", "--show-toplevel").stdout.strip()
    rev = lambda r: git(repo, "rev-parse", "--verify", "-q", r + "^{commit}").stdout.strip()
    base = rev(new_base)
    old_tips = [rev(b) for b in branches]
    tmp = tempfile.mkdtemp(prefix="restack-")
    wt = os.path.join(tmp, "wt")
    git(repo, "worktree", "add", "-q", "--detach", wt, base)
    code, built = 0, []
    try:
        out(f"restack {len(branches)} layer(s) onto {new_base} ({base[:9]})")
        for b, tip in zip(branches, old_tips):
            todo = git(wt, "rev-list", "--reverse", "--no-merges", "--right-only", "--cherry-pick", f"HEAD...{tip}").stdout.split()
            bad = None
            for c in todo:
                if git(wt, "cherry-pick", "--allow-empty", "--keep-redundant-commits", c, check=False).returncode != 0:
                    bad = (c, git(wt, "diff", "--name-only", "--diff-filter=U").stdout.split())
                    git(wt, "cherry-pick", "--abort", check=False)
                    break
            if bad:
                out(f"  ! {b}: CONFLICT applying {bad[0][:9]} in {len(bad[1])} file(s): {', '.join(bad[1][:8])}")
                out("stopped: nothing was resolved automatically. Fix it in that layer, or change the layer order, then run again.")
                code = 2
                break
            git(repo, "branch", "-f", prefix + b, git(wt, "rev-parse", "HEAD").stdout.strip())
            built.append(b)
            note = ""
            if each:
                r = subprocess.run(each, shell=True, cwd=wt, capture_output=True, text=True, env={**os.environ, "RESTACK_BRANCH": b})
                if r.returncode != 0:
                    out(f"  ! {b}: {len(todo)} commit(s) picked, --each failed (exit {r.returncode}): {(r.stdout + r.stderr).strip()[-300:]}")
                    code = 3
                    break
                note = ", --each passed"
            out(f"  + {b}: {len(todo)} commit(s) picked -> {prefix}{b}{note}")
        if code == 0:
            top = git(wt, "rev-parse", "HEAD").stdout.strip()
            r = subprocess.run([sys.executable, os.path.join(HERE, "stack_check.py"), top, base, *old_tips, "--pick", "--repo", repo, "--lines", "0"],
                               capture_output=True, text=True)
            lines = [l for l in r.stdout.splitlines() if l.startswith(("MATCH", "MISMATCH"))]
            out("stack_check: " + (lines[0] if lines else f"no result (exit {r.returncode}) {(r.stderr or r.stdout).strip()[-200:]}"))
            if r.returncode != 0:
                code = 1
            ob = git(repo, "merge-base", old_tips[-1], base, check=False).stdout.strip() or base
            out(range_diff_summary(repo, ob, old_tips[-1], base, top))
    finally:
        if keep:
            out(f"kept worktree: {wt}")
        else:
            r = git(repo, "worktree", "remove", "--force", wt, check=False)
            try:
                os.rmdir(tmp)
            except OSError:
                pass
    return code


def selftest():
    import shutil
    ok = fail = 0
    def check(name, cond):
        nonlocal ok, fail
        if cond: ok += 1
        else: fail += 1; print("FAIL", name)
    d = tempfile.mkdtemp(prefix="restack-selftest-")
    try:
        g = lambda *a: git(d, *a).stdout.strip()
        def commit(path, text, msg):
            with open(os.path.join(d, path), "w") as f: f.write(text)
            g("add", path); g("commit", "-q", "-m", msg)
        g("init", "-q", "-b", "main")
        commit("a.txt", "a\n", "base a"); commit("b.txt", "b\n", "base b")
        old = g("rev-parse", "HEAD")
        g("checkout", "-q", "-b", "l1"); commit("l1.txt", "one\n", "layer 1")
        g("checkout", "-q", "-b", "l2"); commit("l2.txt", "two\n", "layer 2")
        g("checkout", "-q", "main"); commit("c.txt", "c\n", "main moves")
        new = g("rev-parse", "main")
        lines = []
        code = restack("main", ["l1", "l2"], each="test -f c.txt && test -f l1.txt", repo=d, out=lines.append)
        check("clean run exit 0", code == 0)
        check("both layers built", g("rev-parse", "--verify", "-q", "restack/l2") != "" and g("rev-parse", "--verify", "-q", "restack/l1") != "")
        check("l2 sits on new base", g("merge-base", "restack/l2", "main") == new and g("rev-list", "--count", "main..restack/l2") == "2")
        check("originals untouched", g("rev-parse", "l1^") == old)
        check("stack_check MATCH", any(l.startswith("stack_check: MATCH") for l in lines))
        check("range-diff line", any("range-diff: 2 same, 0 changed, 0 dropped, 0 added" in l for l in lines))
        check("worktree removed", "restack-" not in g("worktree", "list").replace("restack-selftest-", ""))
        # --each failure stops at layer 1
        lines = []
        code = restack("main", ["l1", "l2"], each="test -f l2.txt", repo=d, out=lines.append)
        check("each failure exit 3 at l1", code == 3 and any("! l1" in l for l in lines) and not any("l2:" in l for l in lines))
        # conflict: main changes l2.txt differently
        g("checkout", "-q", "main"); commit("l2.txt", "main version\n", "main takes l2.txt")
        lines = []
        code = restack("main", ["l1", "l2"], repo=d, out=lines.append)
        check("conflict exit 2", code == 2)
        check("conflict names layer and file", any("! l2: CONFLICT" in l and "l2.txt" in l for l in lines))
        check("l1 was still built", any("+ l1" in l for l in lines))
        check("no cherry-pick left behind", not os.path.exists(os.path.join(d, ".git", "CHERRY_PICK_HEAD")) and g("status", "--porcelain") == "")
    finally:
        shutil.rmtree(d, ignore_errors=True)
    print(f"selftest: {ok} passed, {fail} failed")
    return 1 if fail else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("new_base", nargs="?"); ap.add_argument("branches", nargs="*")
    ap.add_argument("--each"); ap.add_argument("--prefix", default="restack/")
    ap.add_argument("--repo", default="."); ap.add_argument("--keep", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    if not a.new_base or not a.branches:
        ap.error("restack needs <NEW_BASE> and at least one <BRANCH>")
    return restack(a.new_base, a.branches, a.each, a.prefix, a.repo, a.keep)


if __name__ == "__main__":
    sys.exit(main())
