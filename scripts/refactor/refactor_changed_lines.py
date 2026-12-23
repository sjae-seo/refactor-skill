#!/usr/bin/env python3
"""Lines of HEAD that one piece of work wrote since a base commit, chosen by git blame. Works on any repository.

  refactor_changed_lines.py --repo DIR --base BASE --out CHANGED.json [--author NAME] [--branch REGEX]
                            [--main origin/main] [--paths REGEX] [--no-unpushed]
  refactor_changed_lines.py --selftest

Use it when `git diff BASE HEAD` also holds other people's work, for example a refactor that ran for weeks while
the main branch kept moving. Feed the output to `refactor_changed_cov.py --changed CHANGED.json`.

The work's commits are:
  - the commits of every pull request merged into --main after BASE whose merge commit matches --author (merge
    author name) and whose source branch matches --branch (GitHub's "Merge pull request #N from org/branch"
    subject), at least one of the two given;
  - plus, unless --no-unpushed, the commits on HEAD that are not on --main yet.
A line of HEAD counts when git blame names one of those commits. Moved code counts (the move commit wrote it).
Test files (tests/, test_*, *_test.*, *.test.*, *.spec.*, conftest.py) are left out; --paths keeps only matching paths.
Output: {"base", "prs": [numbers], "files": {path: [line, ...]}}.
"""
import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

TEST = re.compile(r"(^|/)tests?/|(^|/)test_[^/]*$|_test\.\w+$|\.(test|spec)\.\w+$|(^|/)conftest\.py$")
MERGE = re.compile(r"Merge pull request #(\d+) from [^/\s]+/(\S+)")


def collect(repo, base, main, author=None, branch=None, unpushed=True, paths=None):
    git = lambda *a: subprocess.run(["git", "-C", repo, *a], check=True, capture_output=True, text=True).stdout
    ours, prs = set(), []
    branch_re = re.compile(branch) if branch else None
    for line in git("log", "--first-parent", "--merges", "--format=%H|%an|%s", f"{base}..{main}").splitlines():
        h, who, subject = line.split("|", 2)
        m = MERGE.search(subject)
        if not m or (author and who != author) or (branch_re and not branch_re.search(m.group(2))):
            continue
        prs.append(int(m.group(1)))
        ours.update(git("rev-list", f"{h}^1..{h}^2").split())
    if unpushed:
        ours.update(git("rev-list", f"{main}..HEAD").split())
    keep = re.compile(paths) if paths else None
    files = [f for f in git("diff", "--name-only", "--diff-filter=d", base, "HEAD").splitlines()
             if not TEST.search(f) and (not keep or keep.search(f))]
    result = {}
    for f in files:
        lines = []
        for row in git("blame", "--line-porcelain", "HEAD", "--", f).splitlines():
            m = re.match(r"^([0-9a-f]{40}) \d+ (\d+)", row)
            if m and m.group(1) in ours:
                lines.append(int(m.group(2)))
        if lines:
            result[f] = lines
    return {"base": base, "prs": sorted(prs), "files": result}


def selftest():
    with tempfile.TemporaryDirectory() as d:
        git = lambda *a, **kw: subprocess.run(["git", "-C", d, *a], check=True, capture_output=True, text=True, **kw).stdout
        def commit(msg, who="me", **files):
            for name, text in files.items():
                p = Path(d, name.replace("__", "/")); p.parent.mkdir(parents=True, exist_ok=True); p.write_text(text)
            git("add", "."); git("-c", f"user.name={who}", "-c", "user.email=t@t", "commit", "-qm", msg)
        def merge(branch, num, who):
            git("-c", f"user.name={who}", "-c", "user.email=t@t", "merge", "-q", "--no-ff", branch,
                "-m", f"Merge pull request #{num} from org/{branch}")
        git("init", "-q", "-b", "main")
        commit("base", app__a="1\n2\n3\n", app__b="x\n")
        base = git("rev-parse", "HEAD").strip()
        git("checkout", "-qb", "refactor/area-one"); commit("ours", app__a="1\nNEW\n3\n", app__tests__test_a="t\n"); git("checkout", "-q", "main")
        merge("refactor/area-one", 11, "me")
        git("checkout", "-qb", "feature/other"); commit("theirs", who="them", app__b="x\nTHEIRS\n"); git("checkout", "-q", "main")
        merge("feature/other", 12, "them")
        git("checkout", "-qb", "work"); commit("unpushed", app__b="x\nTHEIRS\nMINE\n")
        r = collect(d, base, "main", branch=r"^refactor/")
        assert r["prs"] == [11], r
        assert r["files"] == {"app/a": [2], "app/b": [3]}, r  # their line 2 of app/b is left out, the test file too
        assert collect(d, base, "main", author="them", unpushed=False)["files"] == {"app/b": [2]}
        assert collect(d, base, "main", author="me", paths=r"^app/a")["files"] == {"app/a": [2]}
    print("refactor_changed_lines selftest: ok")


def main():
    if "--selftest" in sys.argv:
        return selftest()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", default=".")
    ap.add_argument("--base", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--author")
    ap.add_argument("--branch")
    ap.add_argument("--main", default="origin/main")
    ap.add_argument("--paths")
    ap.add_argument("--no-unpushed", action="store_true")
    a = ap.parse_args()
    if not (a.author or a.branch):
        ap.error("give --author, --branch or both, so other people's merged work stays out")
    r = collect(a.repo, a.base, a.main, a.author, a.branch, not a.no_unpushed, a.paths)
    json.dump(r, open(a.out, "w"), indent=0)
    print(f"PRs {len(r['prs'])}, files {len(r['files'])}, lines {sum(map(len, r['files'].values()))}")


if __name__ == "__main__":
    main()
