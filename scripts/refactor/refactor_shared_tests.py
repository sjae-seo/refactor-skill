#!/usr/bin/env python3
"""Run before-and-after tests on the baseline and on the refactored code, and compare them test by test.

  refactor_shared_tests.py --head DIR --base-tree DIR --run 'CMD' FILE... [--keep] [--logs DIR]
  refactor_shared_tests.py --selftest

A before-and-after test uses only names that exist on the baseline, so it must pass on both sides; that is the
proof the refactor kept the behavior (refactor skill, references/tests.md §2).

--head       the checkout with the new test files (the refactored code).
--base-tree  a checkout of the baseline commit, for example `git worktree add --detach <dir> <base>`. It is only
             read from: the test files are copied in as untracked files and removed again afterwards, and the
             script checks that `git status` there is the same as before. Never commit in it.
FILE         test files, relative to the repository root. A file that the baseline already tracks with other
             content is refused (it is an edited old test, not a new one: put new tests in a new file).
             An untracked file already there is used and left in place when identical, refused when not.
             Missing `__init__.py` and `conftest.py` files on the way to a new test folder are copied too.
--run        the repository's own test command, run in each tree with bash. Placeholders: {tree} the tree,
             {files} the files, {junit} a JUnit XML path to write (pytest: `--junitxml={junit}`). With {junit} the
             result is compared per test; without it only the exit codes are.
             Example: --run 'bash <your test runner> {tree} --junitxml={junit} {files}'
--keep       leave the copied files in the baseline tree.
Exit 0: every test passes on both sides. 1: some test fails on either side (listed by kind). 2: usage or setup error.
"""
import argparse
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path


def git(tree, *args, check=True):
    return subprocess.run(["git", "-C", str(tree), *args], check=check, capture_output=True, text=True)


def plan_copies(head, base, files):
    """Files to copy into the base tree, and the refused ones with a reason."""
    copies, refused = [], []
    for f in files:
        src, dst = head / f, base / f
        if not src.is_file():
            refused.append((f, "not a file in --head"))
            continue
        if git(base, "ls-files", "--error-unmatch", f, check=False).returncode == 0:
            if dst.read_bytes() != src.read_bytes():
                refused.append((f, "the baseline tracks this file with other content (an edited old test)"))
            continue  # tracked and identical: run it as it is
        if dst.exists():
            if dst.read_bytes() != src.read_bytes():
                refused.append((f, "an untracked file with other content is already there (left by someone else?)"))
            continue  # already there and identical: run it, and leave it in place afterwards
        copies.append(f)
        parent = Path(f).parent
        while str(parent) not in ("", "."):
            for helper in ("__init__.py", "conftest.py"):
                rel = str(parent / helper)
                if (head / rel).is_file() and not (base / rel).exists() and rel not in copies:
                    copies.append(rel)
            parent = parent.parent
    return copies, refused


def outcomes(junit):
    """{test id: pass|fail|skip} from a JUnit XML file (pytest, vitest). A file that did not load at all (an import
    that fails on the baseline) is one failing case named after the file, not after a test: vitest gives name ==
    classname, pytest an empty classname. It gets the id `<file>::(file did not load)`."""
    out = {}
    for case in ET.parse(junit).iter("testcase"):
        cls, name = case.get("classname", ""), case.get("name", "")
        kinds = {child.tag for child in case}
        failed = bool(kinds & {"failure", "error"})
        tid = f"{name or cls}::(file did not load)" if failed and (name == cls or not cls) else f"{cls}::{name}"
        out[tid] = "fail" if failed else "skip" if "skipped" in kinds else "pass"
    return out


def run(cmd, tree, files, junit, log):
    text = (cmd.replace("{tree}", shlex.quote(str(tree)))
               .replace("{files}", " ".join(shlex.quote(f) for f in files))
               .replace("{junit}", shlex.quote(str(junit))))
    with open(log, "w") as fh:
        rc = subprocess.run(["bash", "-c", text], cwd=tree, stdout=fh, stderr=subprocess.STDOUT).returncode
    last = next((l for l in reversed(Path(log).read_text().splitlines()) if l.strip()), "")
    return rc, last


def compare(base, head):
    kinds = {"fails on the baseline only (an intended fix moves to a new-code test; otherwise a behavior difference)": [],
             "fails after the refactor only (a regression)": [], "fails on both": [],
             "only on one side (not collected on the other: a name the baseline lacks?)": []}
    keys = list(kinds)
    for tid in sorted(set(base) | set(head)):
        b, h = base.get(tid), head.get(tid)
        if b is None or h is None:
            if (b or h) != "skip":
                kinds[keys[3]].append(f"{tid} (base {b or '-'}, head {h or '-'})")
        elif b == "fail" and h == "pass":
            kinds[keys[0]].append(tid)
        elif b == "pass" and h == "fail":
            kinds[keys[1]].append(tid)
        elif b == "fail" and h == "fail":
            kinds[keys[2]].append(tid)
    return kinds


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--head", required=True)
    ap.add_argument("--base-tree", required=True)
    ap.add_argument("--run", required=True)
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--logs")
    ap.add_argument("files", nargs="+")
    a = ap.parse_args(argv)
    head, base = Path(a.head).resolve(), Path(a.base_tree).resolve()
    if git(base, "rev-parse", "--is-inside-work-tree", check=False).returncode:
        print(f"--base-tree {base} is not a git checkout"); return 2
    copies, refused = plan_copies(head, base, a.files)
    for f, why in refused:
        print(f"refused {f}: {why}")
    if refused:
        return 2
    logs = Path(a.logs or tempfile.mkdtemp(prefix="shared-tests-")); logs.mkdir(parents=True, exist_ok=True)
    before = git(base, "status", "--porcelain").stdout
    made_dirs = []
    try:
        for f in copies:
            dst = base / f
            missing = [p for p in reversed(dst.parents) if not p.exists()]
            dst.parent.mkdir(parents=True, exist_ok=True)
            made_dirs += missing
            shutil.copy2(head / f, dst)
        base_sha = git(base, "rev-parse", "--short", "HEAD").stdout.strip()
        res = {}
        for side, tree in (("base", base), ("head", head)):
            res[side] = run(a.run, tree, a.files, logs / f"{side}.xml", logs / f"{side}.log")
            print(f"{side} ({tree}{' @ ' + base_sha if side == 'base' else ''}): exit {res[side][0]} · {res[side][1]}")
    finally:
        if not a.keep:
            for f in copies:
                (base / f).unlink(missing_ok=True)
            for d in sorted(made_dirs, key=lambda p: -len(p.parts)):
                shutil.rmtree(d, ignore_errors=True)
            after = git(base, "status", "--porcelain").stdout
            if after != before:
                print(f"warning: git status in {base} changed:\n{after}")
    print(f"copied {len(copies)} file(s) into the baseline tree{' (kept)' if a.keep else ', removed again'} · logs {logs}")
    ok = res["base"][0] == 0 and res["head"][0] == 0
    if "{junit}" in a.run and (logs / "base.xml").is_file() and (logs / "head.xml").is_file():
        b, h = outcomes(logs / "base.xml"), outcomes(logs / "head.xml")
        print(f"tests: base {sum(v == 'pass' for v in b.values())}/{len(b)} passed · "
              f"head {sum(v == 'pass' for v in h.values())}/{len(h)} passed")
        for kind, ids in compare(b, h).items():
            if ids:
                ok = False
                print(f"{kind}: {len(ids)}")
                for tid in ids[:30]:
                    print(f"  {tid}")
    elif "{junit}" in a.run:
        print("no JUnit file on one side: compared exit codes only (see the logs)")
    return 0 if ok else 1


def selftest():
    with tempfile.TemporaryDirectory() as d:
        d = Path(d); repo, base = d / "repo", d / "base"
        g = lambda *x: git(repo, *x)
        repo.mkdir(); g("init", "-q"); g("config", "user.email", "t@t"); g("config", "user.name", "t")
        (repo / "pkg").mkdir(); (repo / "pkg/__init__.py").write_text("")
        (repo / "pkg/m.py").write_text("def total(xs):\n    return sum(xs) if xs else 0\n")
        (repo / "tests").mkdir(); (repo / "tests/test_old.py").write_text("assert True\n")
        (repo / ".gitignore").write_text("__pycache__/\n")  # as in a real repository
        g("add", "."); g("commit", "-qm", "base")
        g("worktree", "add", "-q", "--detach", str(base), "HEAD")
        # the refactor rewrites total() and adds helper(); new tests go in a new folder
        (repo / "pkg/m.py").write_text("def helper(xs):\n    return list(xs or [])\n\ndef total(xs):\n    return sum(helper(xs))\n")
        (repo / "tests/new").mkdir(); (repo / "tests/new/__init__.py").write_text("")
        (repo / "tests/new/test_shared.py").write_text("from pkg.m import total\nassert total([1, 2]) == 3\nassert total(None) == 0\n")
        (repo / "tests/new/test_newonly.py").write_text("from pkg.m import helper\nassert helper(None) == []\n")
        (repo / "tests/test_old.py").write_text("assert 1\n")
        g("add", "."); g("commit", "-qm", "head")
        runner = d / "runner.py"  # a stand-in for pytest: one testcase per file, JUnit out
        runner.write_text(
            "import subprocess, sys, os\nout, files = sys.argv[1], sys.argv[2:]\nrows, bad = [], 0\n"
            "for f in files:\n    r = subprocess.run([sys.executable, f], env={**os.environ, 'PYTHONPATH': '.'}, capture_output=True)\n"
            "    bad += r.returncode != 0\n    rows.append(f'<testcase classname=\"{f}\" name=\"t\">' + ('<failure/>' if r.returncode else '') + '</testcase>')\n"
            "open(out, 'w').write('<testsuite>' + ''.join(rows) + '</testsuite>')\nprint(f'{len(files) - bad} passed, {bad} failed')\nsys.exit(1 if bad else 0)\n")
        cmd = f"python3 {runner} {{junit}} {{files}}"
        import contextlib, io
        q = lambda *x: contextlib.redirect_stdout(io.StringIO())
        with q():
            rc_shared = main(["--head", str(repo), "--base-tree", str(base), "--run", cmd, "tests/new/test_shared.py"])
        assert rc_shared == 0, "shared test should pass on both sides"
        assert git(base, "status", "--porcelain").stdout == "", "base tree must be clean afterwards"
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc_new = main(["--head", str(repo), "--base-tree", str(base), "--run", cmd,
                           "tests/new/test_shared.py", "tests/new/test_newonly.py"])
        assert rc_new == 1 and "fails on the baseline only" in buf.getvalue() and "test_newonly" in buf.getvalue(), buf.getvalue()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc_old = main(["--head", str(repo), "--base-tree", str(base), "--run", cmd, "tests/test_old.py"])
        assert rc_old == 2 and "edited old test" in buf.getvalue(), buf.getvalue()
        assert git(base, "status", "--porcelain").stdout == ""
        (base / "tests/new").mkdir(); (base / "tests/new/test_shared.py").write_text("# someone else's copy\n")
        with q():
            rc_other = main(["--head", str(repo), "--base-tree", str(base), "--run", cmd, "tests/new/test_shared.py"])
        assert rc_other == 2 and (base / "tests/new/test_shared.py").read_text() == "# someone else's copy\n"
        xml = d / "vitest.xml"  # vitest's shape: classname is the file; a file that did not load is one failing case
        xml.write_text('<testsuites><testsuite name="a.test.ts"><testcase classname="a.test.ts" name="s &gt; ok"/>'
                       '<testcase classname="a.test.ts" name="s &gt; later"><skipped/></testcase></testsuite>'
                       '<testsuite name="b.test.ts"><testcase classname="b.test.ts" name="b.test.ts"><failure message="x"/></testcase>'
                       '</testsuite><testsuite name="c.py"><testcase classname="" name="tests/c"><error/></testcase></testsuite></testsuites>')
        assert outcomes(xml) == {"a.test.ts::s > ok": "pass", "a.test.ts::s > later": "skip",
                                 "b.test.ts::(file did not load)": "fail", "tests/c::(file did not load)": "fail"}, outcomes(xml)
    print("refactor_shared_tests selftest: ok")
    return 0


if __name__ == "__main__":
    sys.exit(selftest() if "--selftest" in sys.argv else main())
