"""Does the PR stack add up to the combined branch? Replay branches in order on a base and diff the result against the combined branch.

  python3 stack_check.py <COMBINED> <BASE> <BRANCH>... [--pick] [--repo DIR] [--list N] [--lines K] [--keep]

  COMBINED  the branch you checked everything on (all the layers merged or cherry-picked together)
  BASE      the commit the stack starts from (what master was when the combined branch was made)
  BRANCH... the PR branches, lowest layer first. Each is merged into a throwaway detached worktree on BASE, in the order given.
  --pick    cherry-pick each branch's own commits instead of merging, skipping commits whose patch is already in the replay
            (git's patch-id match). Use it when upper layers were built on a combined branch that holds cherry-pick copies of the
            lower layers: a plain merge then conflicts on the copies.

Output: one line per branch (merged, already included, or conflict), then the files whose content differs between the replayed
tree and COMBINED, with +/- line counts: "-" lines are in the replay only, "+" lines are in COMBINED only (a fix that lives in the
combined branch and never reached any PR branch shows up as "+"). Exit 0 when the trees are identical, 1 when they differ,
2 when a merge conflicts (the conflict files are listed and the replay stops: later branches depend on it).

Read-only for the repo: the worktree is detached under a mktemp directory and removed afterwards; the merge commits made inside it are
unreferenced (no branch, no push). Nothing is installed. Needs only git.
"""
import argparse, os, subprocess, sys, tempfile


def git(cwd, *a, check=True):
    r = subprocess.run(["git", "-c", "user.name=stack-check", "-c", "user.email=stack-check@localhost", "-c", "commit.gpgsign=false", *a],
                       cwd=cwd, capture_output=True, text=True)
    if check and r.returncode != 0:
        sys.exit(f"failed: git {' '.join(a)}\n{(r.stderr or r.stdout)[-800:]}")
    return r


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("combined"); ap.add_argument("base"); ap.add_argument("branches", nargs="+")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--list", type=int, default=30, help="show at most this many differing files")
    ap.add_argument("--lines", type=int, default=6, help="show this many changed lines per differing file (0 = none)")
    ap.add_argument("--pick", action="store_true")
    ap.add_argument("--keep", action="store_true", help="keep the worktree and print its path")
    a = ap.parse_args(argv)
    repo = git(a.repo, "rev-parse", "--show-toplevel").stdout.strip()
    rev = lambda r: git(repo, "rev-parse", "--verify", "-q", r + "^{commit}").stdout.strip()
    combined, base = rev(a.combined), rev(a.base)
    tmp = tempfile.mkdtemp(prefix="stack-check-")
    wt = os.path.join(tmp, "wt")
    git(repo, "worktree", "add", "-q", "--detach", wt, base)
    code = 0
    try:
        print(f"stack_check {a.combined} ({combined[:9]}) vs {len(a.branches)} branch(es) replayed on {base[:9]}")
        for b in a.branches:
            tip = rev(b)
            if git(wt, "merge-base", "--is-ancestor", tip, "HEAD", check=False).returncode == 0:
                print(f"  = {b} ({tip[:9]}): already included"); continue
            before = git(wt, "rev-parse", "HEAD").stdout.strip()
            if a.pick:
                todo = git(wt, "rev-list", "--reverse", "--no-merges", "--right-only", "--cherry-pick", f"HEAD...{tip}").stdout.split()
                bad = None
                for c in todo:
                    if git(wt, "cherry-pick", "--allow-empty", "--keep-redundant-commits", c, check=False).returncode != 0:
                        bad = (c, git(wt, "diff", "--name-only", "--diff-filter=U").stdout.split())
                        git(wt, "cherry-pick", "--abort", check=False)
                        break
                if bad:
                    print(f"  ! {b} ({tip[:9]}): CONFLICT applying {bad[0][:9]} in {len(bad[1])} file(s): {', '.join(bad[1][:8])}")
                    print("replay stopped: resolve this in the combined branch first, or list the branches in a different order")
                    code = 2
                    break
                n = len(git(wt, "diff", "--name-only", before, "HEAD").stdout.split())
                print(f"  + {b} ({tip[:9]}): {len(todo)} commit(s) picked, {n} file(s) changed")
                continue
            r = git(wt, "merge", "--no-edit", "--no-ff", "--no-verify", "-q", tip, check=False)
            if r.returncode != 0:
                files = git(wt, "diff", "--name-only", "--diff-filter=U").stdout.split()
                git(wt, "merge", "--abort", check=False)
                print(f"  ! {b} ({tip[:9]}): CONFLICT in {len(files)} file(s): {', '.join(files[:8])}{' ...' if len(files) > 8 else ''}")
                print("replay stopped: resolve this in the combined branch first, or list the branches in a different order")
                code = 2
                break
            n = len(git(wt, "diff", "--name-only", before, "HEAD").stdout.split())
            print(f"  + {b} ({tip[:9]}): merged, {n} file(s) changed")
        if code == 0:
            stat = git(wt, "diff", "--numstat", "HEAD", combined).stdout.splitlines()
            if not stat:
                print(f"MATCH: the replayed tree is identical to {a.combined}")
            else:
                code = 1
                print(f"MISMATCH: {len(stat)} file(s) differ  ('-' = only in the replay, '+' = only in {a.combined})")
                for ln in stat[:a.list]:
                    add, dele, path = ln.split("\t", 2)
                    print(f"  {path}  +{add} -{dele}")
                    if a.lines:
                        body = [l for l in git(wt, "diff", "-U0", "HEAD", combined, "--", path).stdout.splitlines()
                                if l[:1] in "+-" and not l.startswith(("+++", "---"))]
                        for l in body[:a.lines]:
                            print("      " + l[:160])
                        if len(body) > a.lines:
                            print(f"      ... {len(body) - a.lines} more changed line(s)")
                if len(stat) > a.list:
                    print(f"  ... {len(stat) - a.list} more file(s)")
    finally:
        if a.keep:
            print(f"kept worktree: {wt}")
        else:
            r = git(repo, "worktree", "remove", "--force", wt, check=False)
            try:
                os.rmdir(tmp)
            except OSError:
                pass
            print("worktree removed" if r.returncode == 0 else f"worktree NOT removed: {wt} ({r.stderr.strip()[:200]})")
    return code


if __name__ == "__main__":
    sys.exit(main())
