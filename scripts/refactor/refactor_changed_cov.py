#!/usr/bin/env python3
"""Share of a refactor's changed lines and branches that the tests run. Works on any repository.

  refactor_changed_cov.py --coverage COV.json --repo DIR --base BASE [--head HEAD] [--out OUT.json]
  refactor_changed_cov.py --coverage COV.json --changed CHANGED.json [--out OUT.json]
  refactor_changed_cov.py --selftest

COV.json   Python: `coverage json` output with branch coverage on (`--cov-branch`). Combine every suite and
           deploy configuration first (`coverage combine`), so a line any of them runs counts as run.
           Its file paths must be relative to the repository root, as coverage writes them when run there.
           TypeScript: istanbul `coverage-final.json`, for example vitest with `--coverage.provider=v8` (or
           istanbul) `--coverage.reporter=json`. It is detected by its shape (file paths as top-level keys, each
           with statementMap/s/branchMap/b) and its absolute paths are made relative to --repo. A line is
           executable when a statement starts on it and run when any such statement ran; each branch arm is
           a pair [line, arm index], run when its count is above 0.
           lcov tracefile (`lcov.info`), for example Node's own runner with `--experimental-test-coverage
           --test-reporter=lcov --test-reporter-destination=lcov.info`, jest or c8. DA lines are the executable
           lines; each BRDA arm is a pair [line, "block.arm"], run unless its count is 0 or "-".
--base     changed lines = lines of HEAD that `git diff -U0 BASE HEAD` adds or rewrites. Moved code counts.
           Test files (tests/, test_*.py, *_test.py, conftest.py, *.test.ts, *.spec.tsx, __tests__/) and files
           coverage did not measure are left out.
--changed  your own list instead, {"files": {"path": [line, ...]}} — for example lines git blame gives to the
           refactor's own commits when other people changed the same files in between.
Only executable lines count: coverage skips comments, blank lines and docstrings.
Prints the totals and the files with the most unrun lines and branches. OUT.json keeps every file with the
unrun line numbers and branch pairs [from, to] (to < 0 means leaving the function).
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

TEST = re.compile(r"(^|/)tests?/|(^|/)test_[^/]*\.py$|_test\.py$|(^|/)conftest\.py$"
                  r"|\.(test|spec)\.[cm]?[jt]sx?$|(^|/)__tests__/")
HUNK = re.compile(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@")


def changed_from_git(repo, base, head):
    out = subprocess.run(["git", "-C", repo, "diff", "-U0", "--no-color", "--diff-filter=AM", base, head],
                         check=True, capture_output=True, text=True).stdout
    files, cur = {}, None
    for line in out.splitlines():
        if line.startswith("+++ "):
            cur = line[6:] if line.startswith("+++ b/") else None
            if cur and TEST.search(cur):
                cur = None
        elif cur and (m := HUNK.match(line)):
            start, count = int(m.group(1)), int(m.group(2) or 1)
            files.setdefault(cur, []).extend(range(start, start + count))
    return files


def from_istanbul(data, repo):
    """Istanbul coverage-final.json -> the per-file shape of `coverage json` (paths relative to repo)."""
    root = os.path.realpath(repo)
    out = {}
    for key, c in data.items():
        rel = os.path.relpath(os.path.realpath(c.get("path") or key), root)
        if rel.startswith(".."):
            continue  # a file outside the repository (a dependency)
        by_line = {}
        for sid, loc in c.get("statementMap", {}).items():
            ln = loc["start"]["line"]
            by_line[ln] = by_line.get(ln, 0) + c["s"].get(sid, 0)
        run = [ln for ln in sorted(by_line) if by_line[ln] > 0]
        miss = [ln for ln in sorted(by_line) if by_line[ln] == 0]
        brun, bmiss = [], []
        for bid, br in c.get("branchMap", {}).items():
            locs = br.get("locations") or []
            for i, count in enumerate(c.get("b", {}).get(bid, [])):
                line = (locs[i]["start"].get("line") if i < len(locs) else None) or br.get("line") or br["loc"]["start"]["line"]
                (brun if count > 0 else bmiss).append([line, i])
        out[rel.replace(os.sep, "/")] = dict(executed_lines=run, missing_lines=miss,
                                             executed_branches=brun, missing_branches=bmiss)
    return out


def from_lcov(text, repo):
    """lcov tracefile (SF/DA/BRDA records) -> the per-file shape of `coverage json` (paths relative to repo)."""
    root, out, cur = os.path.realpath(repo), {}, None
    for line in text.splitlines():
        key, _, val = line.strip().partition(":")
        if key == "SF":
            path = val if os.path.isabs(val) else os.path.join(root, val)
            rel = os.path.relpath(os.path.realpath(path), root)
            cur = None if rel.startswith("..") else out.setdefault(
                rel.replace(os.sep, "/"), dict(executed_lines=[], missing_lines=[], executed_branches=[], missing_branches=[]))
        elif cur is None:
            continue
        elif key == "DA":
            ln, count = val.split(",")[:2]
            (cur["executed_lines"] if int(float(count)) > 0 else cur["missing_lines"]).append(int(ln))
        elif key == "BRDA":
            ln, block, arm, taken = val.split(",", 3)
            hit = taken.strip() not in ("-", "0")
            (cur["executed_branches"] if hit else cur["missing_branches"]).append([int(ln), f"{block}.{arm}"])
        elif key == "end_of_record":
            cur = None
    return out


def load_coverage(path, repo):
    """Per-file coverage from coverage.py JSON ({"files": ...}), istanbul coverage-final.json or an lcov tracefile."""
    text = open(path).read()
    if re.match(r"\s*(TN|SF):", text):
        return from_lcov(text, repo)
    data = json.loads(text)
    if isinstance(data.get("files"), dict):
        return data["files"]
    if data and all(isinstance(v, dict) and "statementMap" in v for v in data.values()):
        return from_istanbul(data, repo)
    sys.exit(f"{path}: not coverage.py JSON (a files map), istanbul coverage-final.json (statementMap per file) or lcov (SF: records)")


def measure(changed, cov):
    rows, tot = [], dict(lines=0, hit=0, br=0, br_hit=0)
    for f, lines in sorted(changed.items()):
        c = cov.get(f)
        if c is None:
            continue
        want = set(lines)
        hit = want & set(c["executed_lines"])
        missed = want & set(c["missing_lines"])
        br_run = [b for b in c.get("executed_branches", []) if b[0] in want]
        br_miss = [b for b in c.get("missing_branches", []) if b[0] in want]
        r = dict(file=f, lines=len(hit) + len(missed), hit=len(hit), missed_lines=sorted(missed),
                 br=len(br_run) + len(br_miss), br_hit=len(br_run), missed_branches=br_miss)
        if r["lines"] or r["br"]:
            rows.append(r)
            for k in tot:
                tot[k] += r[k]
    pct = lambda a, b: round(100 * a / b, 1) if b else 100.0
    summary = dict(files=len(rows), lines=tot["lines"], hit=tot["hit"], line_pct=pct(tot["hit"], tot["lines"]),
                   branches=tot["br"], br_hit=tot["br_hit"], br_pct=pct(tot["br_hit"], tot["br"]))
    return summary, rows


def report(summary, rows, top=40):
    print(f'changed lines run: {summary["hit"]}/{summary["lines"]} = {summary["line_pct"]}% · '
          f'branches {summary["br_hit"]}/{summary["branches"]} = {summary["br_pct"]}% · {summary["files"]} files')
    gaps = [r for r in rows if r["missed_lines"] or r["missed_branches"]]
    gaps.sort(key=lambda r: -(len(r["missed_lines"]) + len(r["missed_branches"])))
    for r in gaps[:top]:
        print(f'  {r["file"]}: lines {r["hit"]}/{r["lines"]} · branches {r["br_hit"]}/{r["br"]}'
              f' · unrun lines {r["missed_lines"][:12]}{" …" if len(r["missed_lines"]) > 12 else ""}')
    if len(gaps) > top:
        print(f"  … {len(gaps) - top} more files with gaps (see --out)")


def selftest():
    with tempfile.TemporaryDirectory() as d:
        git = lambda *a: subprocess.run(["git", "-C", d, *a], check=True, capture_output=True, text=True).stdout
        git("init", "-q"); git("config", "user.email", "t@t"); git("config", "user.name", "t")
        Path(d, "pkg").mkdir(); Path(d, "tests").mkdir()
        Path(d, "pkg/a.py").write_text("def f(x):\n    return x\n")
        Path(d, "pkg/b.py").write_text("X = 1\n")
        git("add", "."); git("commit", "-qm", "base"); base = git("rev-parse", "HEAD").strip()
        Path(d, "pkg/a.py").write_text("def f(x):\n    if x:\n        return 1\n    return x\n")
        Path(d, "tests/test_a.py").write_text("def test():\n    pass\n")
        git("add", "."); git("commit", "-qm", "head")
        changed = changed_from_git(d, base, "HEAD")
        assert changed == {"pkg/a.py": [2, 3]}, changed  # unchanged line 4, the test file and pkg/b.py left out
        cov = {"pkg/a.py": {"executed_lines": [1, 2, 4], "missing_lines": [3],
                            "executed_branches": [[2, 4]], "missing_branches": [[2, 3]]}}
        s, rows = measure(changed, cov)
        assert (s["lines"], s["hit"], s["branches"], s["br_hit"]) == (2, 1, 2, 1), s
        assert rows[0]["missed_lines"] == [3] and rows[0]["missed_branches"] == [[2, 3]], rows
        s2, _ = measure({"pkg/none.py": [1]}, cov)  # a file coverage did not measure is not counted
        assert s2["lines"] == 0 and s2["line_pct"] == 100.0, s2
        # istanbul coverage-final.json: absolute paths, statements and branch arms, a dependency outside the repo
        pos = lambda l: {"start": {"line": l, "column": 0}, "end": {"line": l, "column": 9}}
        ist = {str(Path(d, "src/a.ts")): {
                   "path": str(Path(d, "src/a.ts")),
                   "statementMap": {"0": pos(1), "1": pos(2), "2": pos(3), "3": pos(3), "4": pos(5)},
                   "s": {"0": 1, "1": 1, "2": 0, "3": 2, "4": 0},  # line 3 has two statements, one run
                   "branchMap": {"0": {"type": "if", "loc": pos(2), "locations": [pos(3), {"start": {"line": None}}], "line": 2}},
                   "b": {"0": [0, 1]}},
               "/elsewhere/node_modules/x.js": {"path": "/elsewhere/node_modules/x.js", "statementMap": {"0": pos(1)},
                                                "s": {"0": 1}, "branchMap": {}, "b": {}}}
        covf = Path(d, "cov-final.json"); covf.write_text(json.dumps(ist))
        got = load_coverage(covf, d)
        assert list(got) == ["src/a.ts"], got
        assert got["src/a.ts"] == {"executed_lines": [1, 2, 3], "missing_lines": [5],
                                   "executed_branches": [[2, 1]], "missing_branches": [[3, 0]]}, got
        s3, rows3 = measure({"src/a.ts": [2, 3, 5, 6]}, got)  # line 6 has no statement: not executable, not counted
        assert (s3["lines"], s3["hit"], s3["branches"], s3["br_hit"]) == (3, 2, 2, 1), s3
        assert rows3[0]["missed_lines"] == [5], rows3
        Path(d, "cov.json").write_text(json.dumps({"meta": {}, "files": cov}))
        assert load_coverage(Path(d, "cov.json"), d) == cov  # the coverage.py shape is passed through unchanged
        lcov = Path(d, "lcov.info")  # relative and absolute SF paths, an untaken "-" arm, a file outside the repo
        lcov.write_text(f"TN:\nSF:src/b.ts\nDA:1,1\nDA:2,0\nDA:4,3\nBRDA:1,0,0,2\nBRDA:1,0,1,-\nend_of_record\n"
                        f"SF:{Path(d, 'src/c.ts')}\nDA:1,0\nend_of_record\nSF:/elsewhere/x.js\nDA:1,1\nend_of_record\n")
        got = load_coverage(lcov, d)
        assert sorted(got) == ["src/b.ts", "src/c.ts"], got
        assert got["src/b.ts"] == {"executed_lines": [1, 4], "missing_lines": [2],
                                   "executed_branches": [[1, "0.0"]], "missing_branches": [[1, "0.1"]]}, got
        s4, _ = measure({"src/b.ts": [1, 2, 3]}, got)  # line 3 is not in DA: not executable
        assert (s4["lines"], s4["hit"], s4["branches"], s4["br_hit"]) == (2, 1, 2, 1), s4
        assert TEST.search("src/x/foo.test.tsx") and TEST.search("src/__tests__/a.ts") and not TEST.search("src/latest.ts")
    print("refactor_changed_cov selftest: ok")


def main():
    if "--selftest" in sys.argv:
        return selftest()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--coverage", required=True)
    ap.add_argument("--repo", default=".")
    ap.add_argument("--base")
    ap.add_argument("--head", default="HEAD")
    ap.add_argument("--changed")
    ap.add_argument("--out")
    ap.add_argument("--top", type=int, default=40)
    a = ap.parse_args()
    if bool(a.base) == bool(a.changed):
        ap.error("give exactly one of --base or --changed")
    changed = json.load(open(a.changed))["files"] if a.changed else changed_from_git(a.repo, a.base, a.head)
    summary, rows = measure(changed, load_coverage(a.coverage, a.repo))
    report(summary, rows, a.top)
    if a.out:
        json.dump(dict(summary=summary, files=rows), open(a.out, "w"), indent=1)


if __name__ == "__main__":
    main()
