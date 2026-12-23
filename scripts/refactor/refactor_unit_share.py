#!/usr/bin/env python3
"""Which executed lines only API-level tests reach, so no unit test runs them. Python repositories with pytest.

  <python with coverage> refactor_unit_share.py --repo DIR --data .coverage [--only REGEX] [--skip REGEX] [--out OUT.json]
  <python with coverage> refactor_unit_share.py --selftest

--data   a coverage data file recorded with per-test contexts: `pytest --cov=<pkg> --cov-context=test`.
--only   source paths to report (regex on the path relative to DIR), for example the refactored area.
--skip   source paths to leave out. Default: test files and migrations. Route and view files are reported too,
         but API-level tests are the right tests for them, so read their rows apart from the logic modules.
A test counts as API-level when its function body calls a test HTTP client (`client.get(` … `.delete(`,
`self.client`, APIClient, RequestFactory, force_authenticate) or it takes a fixture whose name has "client".
Everything else counts as a unit test. A test whose source cannot be read counts as unit, so the API-only
number is a lower bound. The check reads the test's own body only: a fixture that calls the client inside
it is not seen.
Needs the `coverage` package, so run it with the repository's own Python.
"""
import argparse
import ast
import collections
import json
import re
import sys
import tempfile
from pathlib import Path

HTTP = re.compile(r"\b\w*client\s*\.\s*(get|post|put|patch|delete)\s*\(|self\.client\b|APIClient|"
                  r"RequestFactory|force_authenticate", re.I)
SKIP = r"(^|/)tests?/|(^|/)test_[^/]*\.py$|_test\.py$|(^|/)conftest\.py$|(^|/)migrations/"


class Classifier:
    def __init__(self, repo):
        self.repo, self.kinds, self.trees = Path(repo), {}, {}

    def __call__(self, context):
        key = re.sub(r"\[.*\]$", "", context.split("|")[0])  # drop the |run / |setup phase and parametrize ids
        if key not in self.kinds:
            self.kinds[key] = self._classify(key)
        return self.kinds[key]

    def _classify(self, key):
        parts = key.split("::")
        try:
            if parts[0] not in self.trees:
                src = (self.repo / parts[0]).read_text()
                self.trees[parts[0]] = (src, ast.parse(src))
            src, tree = self.trees[parts[0]]
        except (OSError, SyntaxError):
            return "unknown"
        node, scope = None, tree.body
        for name in parts[1:]:
            node = next((n for n in scope if getattr(n, "name", None) == name), None)
            scope = getattr(node, "body", [])
        if node is None:
            return "unknown"
        args = [x.arg for x in node.args.args] if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) else []
        seg = ast.get_source_segment(src, node) or ""
        return "api" if HTTP.search(seg) or any("client" in x for x in args) else "unit"


def measure(repo, data_file, only, skip):
    from coverage import CoverageData
    data = CoverageData(data_file)
    data.read()
    classify, repo_s = Classifier(repo), str(Path(repo).resolve())
    only_re, skip_re = re.compile(only) if only else None, re.compile(skip)
    rows, tot = [], collections.Counter()
    for path in sorted(data.measured_files()):
        rel = str(Path(path).relative_to(repo_s)) if path.startswith(repo_s + "/") else path  # coverage may store relative paths
        if skip_re.search(rel) or (only_re and not only_re.search(rel)):
            continue
        c, api_only = collections.Counter(), []
        for line, ctxs in sorted(data.contexts_by_lineno(path).items()):
            ks = {classify(x) for x in ctxs if x}
            if not ks:
                continue
            if ks == {"api"}:
                c["api_only"] += 1
                api_only.append(line)
            else:
                c["unit"] += 1
        if c:
            tot.update(c)
            rows.append(dict(file=rel, unit=c["unit"], api_only=c["api_only"], api_only_lines=api_only))
    if not any(data.measured_contexts()):
        print("warning: no per-test contexts in the data file; record it with --cov-context=test", file=sys.stderr)
    summary = dict(executed=tot["unit"] + tot["api_only"], unit=tot["unit"], api_only=tot["api_only"],
                   tests=dict(collections.Counter(classify.kinds.values())))
    return summary, rows


def report(summary, rows, top=25):
    print(f'executed lines {summary["executed"]} · reached only by API-level tests {summary["api_only"]} · '
          f'tests {summary["tests"]}')
    for r in sorted(rows, key=lambda r: -r["api_only"])[:top]:
        if r["api_only"]:
            print(f'{r["api_only"]:5d} api-only / {r["unit"] + r["api_only"]:5d}  {r["file"]}')


def selftest():
    try:
        from coverage import CoverageData
    except ImportError:
        print("refactor_unit_share selftest: ok (warning: no coverage package in this Python, data part skipped)")
        return
    with tempfile.TemporaryDirectory() as d:
        Path(d, "pkg").mkdir(); Path(d, "tests").mkdir()
        Path(d, "pkg/logic.py").write_text("def f():\n    return 1\ndef g():\n    return 2\n")
        Path(d, "tests/test_x.py").write_text(
            "def test_unit():\n    assert f() == 1\n\n"
            "def test_api(client):\n    client.get('/x')\n\n"
            "class TestView:\n    def test_view(self):\n        self.client.post('/y')\n")
        data = CoverageData(str(Path(d, ".coverage")))
        src = str(Path(d, "pkg/logic.py"))
        for ctx, lines in [("tests/test_x.py::test_unit|run", [1, 2]),
                           ("tests/test_x.py::test_api|run", [1, 2, 3, 4]),
                           ("tests/test_x.py::TestView::test_view|run", [3])]:
            data.set_context(ctx)
            data.add_lines({src: lines})
        data.write()
        s, rows = measure(d, str(Path(d, ".coverage")), None, SKIP)
        assert (s["unit"], s["api_only"]) == (2, 2), s
        assert rows[0]["api_only_lines"] == [3, 4], rows
        assert s["tests"] == {"unit": 1, "api": 2}, s
        s2, _ = measure(d, str(Path(d, ".coverage")), r"^other/", SKIP)
        assert s2["executed"] == 0, s2
    print("refactor_unit_share selftest: ok")


def main():
    if "--selftest" in sys.argv:
        return selftest()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", default=".")
    ap.add_argument("--data", default=".coverage")
    ap.add_argument("--only")
    ap.add_argument("--skip", default=SKIP)
    ap.add_argument("--out")
    ap.add_argument("--top", type=int, default=25)
    a = ap.parse_args()
    try:
        summary, rows = measure(a.repo, a.data, a.only, a.skip)
    except ImportError:
        sys.exit("needs the coverage package: run with the repository's own Python")
    report(summary, rows, a.top)
    if a.out:
        json.dump(dict(summary=summary, files=rows), open(a.out, "w"), indent=1)


if __name__ == "__main__":
    main()
