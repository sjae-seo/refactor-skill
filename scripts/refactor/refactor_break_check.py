#!/usr/bin/env python3
"""Break the code on purpose, one place at a time, and check that the tests fail. Works on any repository.

  refactor_break_check.py --repo DIR --list BREAKS.json --run 'CMD' [--write] [--timeout 600]
  refactor_break_check.py --selftest

BREAKS.json is the break list the refactor skill keeps next to the plan (references/tests.md §4), one entry per break:
  [{"file": "pkg/ideas.py", "find": "return ideas[:IDEA_COUNT]", "replace": "return ideas", "why": "drop the 3-idea cap"}]
  `find` must occur exactly once in the file; an entry that does not is reported and skipped.
--run   the test command, run with bash in --repo. Placeholder {junit}: a JUnit XML path (pytest `--junitxml={junit}`,
        vitest `--reporter=junit --outputFile={junit}`, node `--test-reporter=junit --test-reporter-destination={junit}`),
        so the result names the tests that failed. Give it only the tests that matter for these files: it runs once
        per break.
First the command runs once on the untouched code. It must pass, or every break would look caught, and the script stops.
Each break: write the change, run, put the original bytes back (also on Ctrl-C or kill), check the file is restored.
A break counts as caught when the command exits non-zero. A miss that cannot change any result is fine: write why.
--write  store each result in the list file (result, failed_tests, checked_at), so the list stays the one record.
Exit 0: every break caught. 1: some missed. 2: setup error (baseline fails, bad entry, file not restored).
"""
import argparse
import datetime
import json
import os
import signal
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path


def failed_tests(junit):
    try:
        root = ET.parse(junit).getroot()
    except (OSError, ET.ParseError):
        return []
    return [f'{c.get("classname", "")}::{c.get("name", "")}'.strip(":") for c in root.iter("testcase")
            if any(ch.tag in ("failure", "error") for ch in c)]


def run(cmd, repo, timeout, log):
    # Python reuses __pycache__ when a file has the same size and the same whole second as before. Two breaks in one second
    # could then run each other's code, so: write no cache here, and give every break a file time that nothing else has.
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    with tempfile.TemporaryDirectory() as d:
        junit = Path(d, "junit.xml")
        with open(log, "w") as fh:
            try:
                rc = subprocess.run(["bash", "-c", cmd.replace("{junit}", str(junit))], cwd=repo, env=env, stdout=fh,
                                    stderr=subprocess.STDOUT, timeout=timeout).returncode
            except subprocess.TimeoutExpired:
                rc = "timeout"
        return rc, failed_tests(junit)


def check(repo, entries, cmd, timeout, logs):
    repo = Path(repo)
    rc, _ = run(cmd, repo, timeout, logs / "untouched.log")
    if rc != 0:
        return None, f"the tests fail on the untouched code (exit {rc}, see {logs / 'untouched.log'}); fix that first"
    results = []
    for i, e in enumerate(entries, 1):
        path = repo / e["file"]
        try:
            original, stat = path.read_bytes(), path.stat()
        except OSError as err:
            results.append(dict(e, result="error", note=str(err))); continue
        text = original.decode("utf-8")
        n = text.count(e["find"])
        if n != 1:
            results.append(dict(e, result="error", note=f"`find` occurs {n} times, it must occur once")); continue
        try:
            path.write_text(text.replace(e["find"], e["replace"], 1), encoding="utf-8")
            os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + i * 10**9))  # a time of its own, see run()
            rc, failed = run(cmd, repo, timeout, logs / f"break-{i}.log")
        finally:
            path.write_bytes(original)
            os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        if path.read_bytes() != original:
            raise SystemExit(f"{path} was not restored: restore it from git before anything else")
        result = "caught" if rc != 0 else "missed"
        results.append(dict(e, result=result, failed_tests=failed[:20], exit=rc))
        print(f'{result:7} {e["file"]}: {e.get("why", e["find"][:60])}' + (f'  ({len(failed)} failing: {failed[0]} …)' if failed else ""))
    return results, None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", default=".")
    ap.add_argument("--list", required=True)
    ap.add_argument("--run", required=True)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--logs")
    a = ap.parse_args(argv)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # so `finally` restores the file on kill too
    entries = json.load(open(a.list))
    logs = Path(a.logs or tempfile.mkdtemp(prefix="break-check-")); logs.mkdir(parents=True, exist_ok=True)
    results, err = check(a.repo, entries, a.run, a.timeout, logs)
    if err:
        print(err); return 2
    caught = sum(r["result"] == "caught" for r in results)
    missed = [r for r in results if r["result"] == "missed"]
    errors = [r for r in results if r["result"] == "error"]
    print(f"caught {caught}/{len(results)} · missed {len(missed)} · bad entries {len(errors)} · logs {logs}")
    for r in errors:
        print(f'  bad entry {r["file"]}: {r["note"]}')
    if a.write:
        now = datetime.datetime.now().isoformat(timespec="minutes")
        json.dump([dict(r, checked_at=now) for r in results], open(a.list, "w"), indent=1, ensure_ascii=False)
    return 2 if errors else 1 if missed else 0


def selftest():
    import contextlib, io
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        (d / "m.py").write_text("def cap(xs):\n    return xs[:3]\n\ndef same(x):\n    return x + 0\n")
        (d / "t.py").write_text(  # a stand-in test runner: one testcase, JUnit out
            "import sys; sys.path.insert(0, '.'); from m import cap, same\n"
            "ok = cap([1, 2, 3, 4]) == [1, 2, 3] and same(2) == 2\n"
            "open(sys.argv[1], 'w').write('<testsuite><testcase classname=\"t\" name=\"cap\">' + ('' if ok else '<failure/>') + '</testcase></testsuite>')\n"
            "sys.exit(0 if ok else 1)\n")
        breaks = [{"file": "m.py", "find": "xs[:3]", "replace": "xs", "why": "drop the cap"},
                  {"file": "m.py", "find": "x + 0", "replace": "x - 0", "why": "same result either way"},
                  {"file": "m.py", "find": "return", "replace": "return None or", "why": "ambiguous find"}]
        lst = d / "breaks.json"; lst.write_text(json.dumps(breaks))
        before = (d / "m.py").read_bytes()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = main(["--repo", str(d), "--list", str(lst), "--run", "python3 t.py {junit}", "--write", "--logs", str(d / "logs")])
        assert rc == 2, (rc, out.getvalue())  # the ambiguous entry makes it a setup error
        got = json.loads(lst.read_text())
        assert [r["result"] for r in got] == ["caught", "missed", "error"], got
        assert got[0]["failed_tests"] == ["t::cap"], got[0]
        assert (d / "m.py").read_bytes() == before, "file not restored"
        lst.write_text(json.dumps(breaks[:1]))
        with contextlib.redirect_stdout(io.StringIO()):
            assert main(["--repo", str(d), "--list", str(lst), "--run", "python3 t.py {junit}"]) == 0
        (d / "n.py").write_text("def a():\n    return 11\n\ndef b():\n    return 22\n")
        (d / "u.py").write_text(
            "import sys; sys.path.insert(0, '.'); import n\n"
            "bad = [k for k, v in (('a', 11), ('b', 22)) if getattr(n, k)() != v]\n"
            "open(sys.argv[1], 'w').write('<testsuite>' + ''.join('<testcase classname=\"u\" name=\"%s\"><failure/></testcase>' % k for k in bad) + '</testsuite>')\n"
            "sys.exit(1 if bad else 0)\n")
        lst.write_text(json.dumps([{"file": "n.py", "find": "return 11", "replace": "return 1"}, {"file": "n.py", "find": "return 22", "replace": "return 2"}]))
        when = (d / "n.py").stat().st_mtime_ns
        with contextlib.redirect_stdout(io.StringIO()):
            assert main(["--repo", str(d), "--list", str(lst), "--run", "python3 u.py {junit}", "--write"]) == 0
        got = [r["failed_tests"] for r in json.loads(lst.read_text())]
        assert got == [["u::a"], ["u::b"]], f"a break ran with the cached code of another one: {got}"
        assert (d / "n.py").stat().st_mtime_ns == when, "file time not restored"
        lst.write_text(json.dumps(breaks[:1]))
        (d / "m.py").write_text("def cap(xs):\n    return xs\n\ndef same(x):\n    return x\n")  # tests already fail
        with contextlib.redirect_stdout(io.StringIO()):
            assert main(["--repo", str(d), "--list", str(lst), "--run", "python3 t.py {junit}"]) == 2
    print("refactor_break_check selftest: ok")
    return 0


if __name__ == "__main__":
    sys.exit(selftest() if "--selftest" in sys.argv else main())
