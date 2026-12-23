"""Self-test for refactor_check.py, refactor_check_py.py and refactor_score.py on tiny temp git repos.

  python3 refactor_check_py.py --selftest      (or refactor_score.py --selftest)

One TypeScript repo and one Python repo. Each proves: a removed export / name is caught, a dead mock / patch target is caught,
a worsened score line (a new import cycle) fails, and a harmless change passes. The TS case needs a node_modules with
typescript: set REFACTOR_TEST_NODE_MODULES, or it uses the first ~/*/node_modules that has one; without one it is skipped.
"""
import glob, os, re, subprocess, sys, tempfile
from pathlib import Path

AUTO = Path(__file__).resolve().parent.parent
FAILED = []
# hermetic: never read this machine's settings folder or cache (rc_common.company_cells / config_dir)
os.environ["REFACTOR_SETTINGS"] = "/nonexistent"
os.environ["REFACTOR_LANG"] = "ko"  # the score checks below read the Korean labels; one check reads the English ones
for _k in ("REFACTOR_CONFIG_DIR", "REFACTOR_TARGETS_TSV", "REFACTOR_FAST_CACHE"):
    os.environ.pop(_k, None)


def run(*cmd, cwd=None, env=None):
    e = dict(os.environ, **(env or {}))
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, env=e)


def git(d, *a):
    r = run("git", "-c", "user.name=t", "-c", "user.email=t@t", *a, cwd=d)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def commit(d, files, msg):
    for name, body in files.items():
        p = Path(d) / name
        if body is None:
            p.unlink(); continue
        p.parent.mkdir(parents=True, exist_ok=True); p.write_text(body)
    git(d, "add", "-A"); git(d, "commit", "-q", "-m", msg)
    return git(d, "rev-parse", "HEAD")


def expect(label, cond, out=""):
    print(("ok   " if cond else "FAIL ") + label)
    if not cond:
        FAILED.append(label); print(out[-1500:])


def tool(name, base, head, d, tsv, *extra):
    return run(sys.executable, str(AUTO / name), base, head, "--repo", str(d), *extra, env={"REFACTOR_TARGETS_TSV": str(tsv)})


def nothing_to_read_case(tmp):
    d = Path(tmp) / "rc-selftest-none"; d.mkdir(); git(d, "init", "-q")
    c = commit(d, {"main.go": "package main\n"}, "no Python or TypeScript")
    for name in ("refactor_score.py", "refactor_check.py", "refactor_check_py.py"):
        r = run(sys.executable, str(AUTO / name), c, c, "--repo", str(d))
        expect(f"{name}: a repo with no Python or TypeScript exits 2, no PASS", r.returncode == 2 and "nothing was measured" in r.stderr and "PASS" not in r.stdout, r.stdout + r.stderr)


def ts_case(tmp):
    nm = os.environ.get("REFACTOR_TEST_NODE_MODULES") or next(iter(glob.glob(os.path.expanduser("~/*/node_modules"))), None)
    cands = [os.environ["REFACTOR_TEST_NODE_MODULES"]] if os.environ.get("REFACTOR_TEST_NODE_MODULES") else glob.glob(os.path.expanduser("~/*/node_modules"))
    nm = next((c for c in cands if (Path(c) / "typescript").exists()), None)
    if not nm:
        print("skip TS case: no node_modules with typescript"); return
    d = Path(tmp) / "rc-selftest-ts"; d.mkdir(); git(d, "init", "-q")
    os.symlink(nm, d / "node_modules")
    tsv = Path(tmp) / "ts.tsv"
    tsv.write_text("rc-selftest-ts\tts\tsrc\tsrc/main.ts\t@/=src/\t2000\tchars/4\tdir:1\t-\t-\t-\n")
    (d / ".gitignore").write_text("node_modules\n")
    c0 = commit(d, {"package.json": "{}", ".gitignore": "node_modules\n",
                    "src/a.ts": "export const foo = 1;\nexport const bar = 2;\n",
                    "src/c.ts": "import { bar } from './a';\nexport const baz = bar + 1;\n",
                    "src/main.ts": "import { foo } from './a';\nimport { baz } from './c';\nexport const m = foo + baz;\n",
                    "src/x.test.ts": "import { vi } from 'vitest';\nimport { baz } from './c';\nvi.mock('./a');\nexport { baz };\n"}, "base")
    c1 = commit(d, {"src/extra.ts": "export const e = 1;\n", "src/main.ts": "import { foo } from './a';\nimport { baz } from './c';\nimport { e } from './extra';\nexport const m = foo + baz + e;\n"}, "harmless")
    c2 = commit(d, {"src/a.ts": "export const foo = 1;\n",
                    "src/a2.ts": "import { baz } from './c';\nexport const bar = 2;\nexport const q = baz;\n",
                    "src/c.ts": "import { bar } from './a2';\nexport const baz = bar + 1;\n"}, "move bar, adds a cycle")
    r = tool("refactor_check.py", c0, c1, d, tsv, "--skip-types")
    expect("TS refactor_check passes a harmless change", r.returncode == 0, r.stdout + r.stderr)
    r = tool("refactor_check.py", c1, c2, d, tsv, "--skip-types")
    expect("TS refactor_check catches the removed export", r.returncode == 1 and "no longer exports bar" in r.stdout, r.stdout + r.stderr)
    expect("TS refactor_check catches the dead vi.mock", "src/x.test.ts -> ./a" in r.stdout, r.stdout)
    c3 = commit(d, {"src/c.ts": "export const bar = 2;\nexport const baz = bar + 1;\n", "src/a2.ts": None,
                    "src/x.test.ts": "import { baz } from './c';\nexport { baz };\n"}, "merge a2 into c")
    r = tool("refactor_check.py", c2, c3, d, tsv, "--skip-types", "--skip-split")
    expect("TS refactor_check notes (not fails) a file merged away with all users rewired", "merged away in this range" in r.stdout and "no longer exports" not in r.stdout, r.stdout + r.stderr)
    r = tool("refactor_score.py", c0, c1, d, tsv)
    expect("TS refactor_score passes a harmless change", r.returncode == 0, r.stdout + r.stderr)
    r = tool("refactor_score.py", c1, c2, d, tsv)
    expect("TS refactor_score fails on the new import cycle", r.returncode == 1 and re.search(r"순환 import\s+0\s+1\s+\+1\s+FAIL", r.stdout), r.stdout + r.stderr)


def ts_split_case(tmp):
    """The checks of split_checks.py (refactor-check-split.md): new dead file, new cycle, small new files, new export, co-change, merge candidates."""
    cands = [os.environ["REFACTOR_TEST_NODE_MODULES"]] if os.environ.get("REFACTOR_TEST_NODE_MODULES") else glob.glob(os.path.expanduser("~/*/node_modules"))
    nm = next((c for c in cands if (Path(c) / "typescript").exists()), None)
    if not nm:
        print("skip TS split case: no node_modules with typescript"); return
    d = Path(tmp) / "rc-selftest-split"; d.mkdir(); git(d, "init", "-q")
    os.symlink(nm, d / "node_modules")
    tsv = Path(tmp) / "split.tsv"
    tsv.write_text("rc-selftest-split\tts\tsrc\tsrc/main.ts\t@/=src/\t2000\tchars/4\tdir:1\t-\t-\t-\n")
    pad = lambda n: "".join(f"export const pad{i} = {i};\n" for i in range(n))  # noqa: E731  ~ 25 chars per line
    cluster_a = {  # one feature group: a1 uses everything; each small file below has exactly one importer
        "src/a/a1.ts": "import { a2 } from './a2';\nimport { a3 } from './a3';\nimport { a4 } from './a4';\nimport { sA } from './sA';\nimport { sT } from './sT';\nimport { fa } from './fa';\nimport { aBig } from './aBig';\n"
                       "import { sK } from './sK';\nimport { sH } from './sH';\nconst sL = () => import('./sL');\nexport const a1 = a2 + a3 + a4 + sA + sT + fa + sK + sH + aBig + String(sL);\n",
        "src/a/a2.ts": "import { a3 } from './a3';\nimport { fa } from './fa';\nfunction helper() {\n  return 1;\n}\nexport const a2 = a3 + fa + helper();\n",
        "src/a/a3.ts": "import { a4 } from './a4';\nexport const a3 = a4 + 1;\n",
        "src/a/a4.ts": "export const a4 = 1;\n",
        "src/a/sA.ts": "export const sA = 1;\n", "src/a/sT.ts": "export const sT = 1;\n", "src/a/sT.test.ts": "import { sT } from './sT';\nexport const t = sT;\n",
        "src/a/sF.ts": "export const sF = 1;\n", "src/a/fa.ts": "export { sF as fa } from './sF';\n",
        "src/a/sK.tsx": "export const sK = 1;\n", "src/a/sH.ts": "import * as XLSX from 'xlsx';\nexport const sH = XLSX ? 1 : 0;\n",
        "src/a/sL.ts": "export const sL = 1;\n",
        "src/a/aBig.ts": "import { sBig } from './sBig';\nimport { a3 } from './a3';\nimport { a4 } from './a4';\nexport const aBig = sBig + a3 + a4;\n" + pad(180),
        "src/a/sBig.ts": pad(90) + "export const sBig = 1;\n",
    }
    cluster_b = {"src/b/b1.ts": "import { b2 } from './b2';\nimport { b3 } from './b3';\nimport { b4 } from './b4';\nexport const b1 = b2 + b3 + b4;\n",
                 "src/b/b2.ts": "import { b3 } from './b3';\nimport { b4 } from './b4';\nexport const b2 = b3 + b4;\n",
                 "src/b/b3.ts": "import { b4 } from './b4';\nexport const b3 = b4 + 1;\n", "src/b/b4.ts": "export const b4 = 1;\n"}
    main = "import { a1 } from './a/a1';\nimport { b1 } from './b/b1';\nimport { cc2 } from './cc2';\nexport const m = a1 + b1 + cc2;\n"
    commit(d, {"package.json": "{}", ".gitignore": "node_modules\n", "src/cc1.ts": "export const x = 1;\n", "src/cc2.ts": "import { x } from './cc1';\nexport const cc2 = x;\n"}, "history 0")
    for k in range(1, 4):  # cc1 and cc2 change in the same commit three times
        commit(d, {"src/cc1.ts": f"export const x = {k};\n", "src/cc2.ts": f"import {{ x }} from './cc1';\nexport const cc2 = x + {k};\n"}, f"history {k}")
    c0 = commit(d, {**cluster_a, **cluster_b, "src/main.ts": main}, "base")
    c0b = commit(d, {"src/main.ts": main + "// touched\n"}, "harmless")
    c1 = commit(d, {"src/dead.ts": "export const dead = 1;\n",
                    "src/n1.ts": "import { n2 } from './n2';\nexport const n1 = () => n2;\n", "src/n2.ts": "import { n1 } from './n1';\nexport const n2 = n1;\n",
                    "src/t1.ts": "export const t1 = 1;\n", "src/t2.ts": "export const t2 = 1;\n", "src/t3.ts": "export const t3 = 1;\n",
                    "src/cc1x.ts": "export const x = 4;\n", "src/cc1.ts": "export { x } from './cc1x';\nexport const keep = 1;\n",
                    "src/cc2.ts": "import { x } from './cc1x';\nexport const cc2 = x;\n",
                    "src/a/a2h.ts": "export function helper() {\n  return 1;\n}\n",
                    "src/pt/fwd.ts": "export { t1 } from '../t1';\nexport * from '../t2';\nexport { default } from '../t2';\nexport type { T } from '../t2';\n",
                    "src/pt/keep.ts": "// refactor-check: keep re-export\nexport * from '../t3';\n",
                    "src/pt/logic.ts": "export { t3 as t4 } from '../t3';\nexport const own = 1;\n",
                    "src/a/a4x.ts": "export const a4 = 1;\n", "src/a/a4.ts": "export { a4 } from './a4x';\n",
                    "src/a/a2.ts": "import { a3 } from './a3';\nimport { fa } from './fa';\nimport { helper } from './a2h';\nexport const a2 = a3 + fa + helper();\n",
                    "src/main.ts": main + "import { keep } from './cc1';\nimport { n1 } from './n1';\nimport { t1 } from './t1';\nimport { t2 } from './t2';\nimport { t3 } from './t3';\nimport { t1 as f1 } from './pt/fwd';\nimport { t3 as f3 } from './pt/keep';\nimport { own } from './pt/logic';\nexport const more = [keep, n1, t1, t2, t3, f1, f3, own];\n"}, "split things")
    r = tool("refactor_check.py", c0, c0b, d, tsv, "--skip-types")
    expect("split: a harmless change has no FAIL and no WARN", r.returncode == 0 and "WARN" not in r.stdout and "FAIL" not in r.stdout, r.stdout + r.stderr)
    expect("split: merge candidates are listed even on a harmless change", "candidate a1.ts <- sA.ts" in r.stdout and "dropped sBig.ts" in r.stdout, r.stdout)
    for what, why in (("sT.ts", "a test imports or mocks it"), ("sF.ts", "behind a re-export facade"), ("sK.tsx", "kinds differ"), ("sH.ts", "imports xlsx"), ("sL.ts", "lazy import boundary"), ("sBig.ts", "> 1500")):
        expect(f"split: merge candidate {what} is dropped ({why})", re.search(r"dropped " + re.escape(what) + r" into .*" + re.escape(why), r.stdout), r.stdout)
    r = tool("refactor_check.py", c0b, c1, d, tsv, "--skip-types")
    expect("split: new dead file fails", r.returncode == 1 and "FAIL split: new dead file src/dead.ts" in r.stdout and "n1.ts" not in r.stdout.split("new dead file src/dead.ts")[0].split("new import cycle")[0], r.stdout + r.stderr)
    expect("split: new import cycle fails", "FAIL split: new import cycle n1.ts <-> n2.ts" in r.stdout, r.stdout)
    expect("split: small new files warn", "WARN split: " in r.stdout and "new files under 500 tokens" in r.stdout, r.stdout)
    expect("split: a new export of a former internal function warns", "WARN split: 1 names are exported now that were internal at BASE" in r.stdout and "helper (a2.ts -> a2h.ts)" in r.stdout, r.stdout)
    expect("split: new re-export-only files warn, with importer count", "WARN split: 2 new files only re-export other files" in r.stdout and "src/pt/fwd.ts (1 importers)" in r.stdout and "src/a/a4.ts (" in r.stdout, r.stdout)
    expect("split: a file that became re-export-only at HEAD warns (it had code at BASE)", "src/a/a4.ts" in (r.stdout.split("only re-export other files") + [""])[1].split("\n")[0], r.stdout)
    expect("split: a re-export file with its own code is not listed", "logic.ts" not in "".join(l for l in r.stdout.splitlines() if "only re-export" in l), r.stdout)
    expect("split: a marked re-export file is listed as kept, not warned", "INFO split: 1 re-export-only files kept on purpose (marked): src/pt/keep.ts" in r.stdout and "keep.ts (" not in "".join(l for l in r.stdout.splitlines() if "WARN" in l), r.stdout)
    r2 = tool("refactor_check.py", c0, c0b, d, tsv, "--skip-types")
    expect("split: an unchanged re-export file (fa.ts at BASE) is not warned", "OK - no new file that only re-exports" in r2.stdout, r2.stdout)
    expect("split: a split file that lost its usual same-commit partner warns", "WARN split: cc1.ts was split and cc2.ts (same commit 3 of 4" in r.stdout, r.stdout)


def ts_lazy_case(tmp):
    """Two modules importing each other where one edge is import(): not a load-time cycle, so score counts 0 and says 1 excluded."""
    cands = [os.environ["REFACTOR_TEST_NODE_MODULES"]] if os.environ.get("REFACTOR_TEST_NODE_MODULES") else glob.glob(os.path.expanduser("~/*/node_modules"))
    nm = next((c for c in cands if (Path(c) / "typescript").exists()), None)
    if not nm:
        print("skip TS lazy case: no node_modules with typescript"); return
    d = Path(tmp) / "rc-selftest-lazy"; d.mkdir(); git(d, "init", "-q")
    os.symlink(nm, d / "node_modules")
    tsv = Path(tmp) / "lazy.tsv"
    tsv.write_text("rc-selftest-lazy\tts\tsrc\tsrc/main.ts\t@/=src/\t2000\tchars/4\tdir:1\t-\t-\t-\n")
    c0 = commit(d, {"package.json": "{}", ".gitignore": "node_modules\n", "src/a.ts": "export const a = 1;\n", "src/b.ts": "export const b = 1;\n",
                    "src/main.ts": "import { a } from './a';\nimport { b } from './b';\nexport const m = a + b;\n"}, "base")
    c1 = commit(d, {"src/a.ts": "import { b } from './b';\nexport const a = b + 1;\n",
                    "src/b.ts": "export const b = 1;\nexport const load = () => import('./a');\n"}, "a imports b, b lazily imports a")
    c2 = commit(d, {"src/b.ts": "import { a } from './a';\nexport const b = a + 1;\n"}, "b imports a statically: a real cycle")
    r = tool("refactor_score.py", c0, c1, d, tsv)
    expect("TS score: a lazy edge closing a loop is not a cycle, and is counted as excluded 1", re.search(r"순환 import\s+0\s+0\s+0\s+0, ", r.stdout) and "지연 import 고리 1개(제외)" in r.stdout, r.stdout + r.stderr)
    r = tool("refactor_score.py", c1, c2, d, tsv)
    expect("TS score: the same pair with a static edge is a cycle again", r.returncode == 1 and re.search(r"순환 import\s+0\s+1\s+\+1\s+FAIL", r.stdout) and "지연 import 고리 0개(제외)" in r.stdout, r.stdout + r.stderr)


def py_case(tmp):
    d = Path(tmp) / "rc-selftest-py"; d.mkdir(); git(d, "init", "-q")
    tsv = Path(tmp) / "py.tsv"
    tsv.write_text("rc-selftest-py\tpy\t.\tmain.py\t-\t-\tchars/4\tdir:1\t-\t-\t-\n")
    c0 = commit(d, {"pkg/__init__.py": "", "pkg/mod.py": "def foo():\n    return 1\n\n\ndef bar():\n    return 2\n",
                    "pkg/user.py": "from pkg.mod import bar\n\n\ndef baz():\n    return bar()\n",
                    "pkg/plugin.py": "X = 1\n", "pkg/orphan.py": "Y = 1\n",
                    "main.py": "from pkg.user import baz\nfrom pkg import mod\nPLUGINS = ['pkg.plugin']\nprint(baz(), mod.foo())\n",
                    "tests/test_user.py": "from unittest import mock\nfrom pkg import user\n\n\ndef test_a():\n    with mock.patch('pkg.mod.bar'):\n        user.baz()\n"}, "base")
    baseline_map = Path(tmp) / "baseline.json"
    r = tool("refactor_score.py", c0, c0, d, tsv, "--map-out", str(baseline_map))
    expect("score records a single revision as a baseline, including its file map",
           r.returncode == 0 and baseline_map.is_file() and f"{c0[:8]}..{c0[:8]}" in r.stdout,
           r.stdout + r.stderr)
    c1 = commit(d, {"pkg/orphan2.py": "Z = 1\n"}, "harmless, one more unreferenced file")
    c2 = commit(d, {"pkg/mod.py": "def foo():\n    return 1\n",
                    "pkg/helpers.py": "from pkg import user\n\n\ndef bar():\n    return 2\n",
                    "pkg/user.py": "from pkg.helpers import bar\n\n\ndef baz():\n    return bar()\n",
                    "tests/test_new.py": "from unittest import mock\n\n\ndef test_b():\n    with mock.patch('pkg.mod.nope'):\n        pass\n"}, "move bar, adds a cycle")
    r = tool("refactor_check_py.py", c0, c1, d, tsv)
    expect("Python refactor_check_py passes a harmless change", r.returncode == 0 and "types: skipped" in r.stdout, r.stdout + r.stderr)
    r = tool("refactor_check.py", c1, c2, d, tsv)
    expect("Python refactor_check.py hands over to the Python checks", "changed Python files" in r.stdout, r.stdout + r.stderr)
    expect("Python check catches the lost name bar (1 caller)", r.returncode == 1 and "pkg/mod.py no longer has bar" in r.stdout, r.stdout)
    expect("Python check catches the patch target that stopped resolving", "tests/test_user.py:6 patches 'pkg.mod.bar'" in r.stdout, r.stdout)
    expect("Python check catches a new patch target that never resolves", "tests/test_new.py:5 patches 'pkg.mod.nope'" in r.stdout, r.stdout)
    r = tool("refactor_score.py", c0, c1, d, tsv)
    en = run(sys.executable, str(AUTO / "refactor_score.py"), c0, c1, "--repo", str(d), env={"REFACTOR_TARGETS_TSV": str(tsv), "REFACTOR_LANG": "en"})
    expect("Python score: REFACTOR_LANG=en prints no Korean", re.search(r"unreachable files \(maybe\)\s+1\s+2\s", en.stdout) and not re.search("[가-힣]", en.stdout), en.stdout + en.stderr)
    expect("Python score: an extra unreferenced file is only a candidate, exit 0", r.returncode == 0 and "닿지 않는 파일 (후보)" in r.stdout, r.stdout + r.stderr)
    expect("Python score: a module named in a string counts as reached", re.search(r"닿지 않는 파일 \(후보\)\s+1\s+2\s", r.stdout), r.stdout)
    r = tool("refactor_score.py", c1, c2, d, tsv)
    expect("Python score fails on the new import cycle", r.returncode == 1 and re.search(r"순환 import\s+0\s+1\s+\+1\s+FAIL", r.stdout), r.stdout + r.stderr)
    # 분리 선(한도 없는 레포 10,000토큰, 여기선 chars/4): 새로 넘으면 FAIL, 이미 넘은 것은 맨 끝 WARN, --proposal은 경로·끝 두 칸으로 찾는다
    c3 = commit(d, {"pkg/big.py": "x = 1\n" * 7000, "main.py": "from pkg.user import baz\nfrom pkg import mod, big\nPLUGINS = ['pkg.plugin']\nprint(baz(), mod.foo())\n"}, "one file over the split line")
    r = tool("refactor_score.py", c2, c3, d, tsv)
    expect("split line: a file that newly crosses it fails", r.returncode == 1 and "FAIL 새로 분리 선을 넘은 파일 1개: pkg/big.py" in r.stdout, r.stdout + r.stderr)
    expect("split line: with no limit column the size-limit row counts with the default line, no contradiction", re.search(r"크기 한도 넘는 파일\s+0\s+1\s+\+1\s+FAIL", r.stdout) and "한도 줄 없음: 기본 10,000토큰" in r.stdout and "못 잼" not in r.stdout.split("분리 선")[0].split("크기 한도")[-1], r.stdout + r.stderr)
    r = tool("refactor_score.py", c3, c3, d, tsv)
    expect("split line: an already-over file warns on the last line, exit 0", r.returncode == 0 and r.stdout.strip().splitlines()[-1].startswith("WARN 분리 선 넘는 파일 1개"), r.stdout + r.stderr)
    prop = Path(tmp) / "proposal.md"
    prop.write_text("other/big.py 나누기\n")
    r = tool("refactor_score.py", c3, c3, d, tsv, "--proposal", str(prop))
    expect("split line: --proposal fails when the file is only named by another folder", r.returncode == 1 and "판단이 없는 분리 선 초과 파일 1개: pkg/big.py" in r.stdout, r.stdout + r.stderr)
    prop.write_text("pkg/big.py 둔다 — 이유 ..., 다시 열 조건 ...\n")
    r = tool("refactor_score.py", c3, c3, d, tsv, "--proposal", str(prop))
    expect("split line: --proposal passes when every over-line file is named, and no WARN", r.returncode == 0 and "PASS 분리 선 넘는 파일 이름이 모두" in r.stdout and "WARN" not in r.stdout, r.stdout + r.stderr)
    # 검토 선(review_tokens 열): 선~분리 선 사이 파일은 제안서에 "섞임" 판단 줄이 있어야 한다. 이 선을 새로 넘어도 FAIL은 아니다
    tsv2 = Path(tmp) / "py-review.tsv"
    tsv2.write_text("rc-selftest-py\tpy\t.\tmain.py\t-\t-\tchars/4\tdir:1\t-\t-\t-\t-\t6000\n")
    c4 = commit(d, {"pkg/mid.py": "x = 1\n" * 5000}, "one file between the review line and the split line")
    r = tool("refactor_score.py", c4, c4, d, tsv2)
    expect("review line: a file between the lines is listed and warns on the last line, exit 0", r.returncode == 0 and "pkg/mid.py" in r.stdout and r.stdout.strip().splitlines()[-1].startswith("WARN 검토 선 구간 파일 1개"), r.stdout + r.stderr)
    r = tool("refactor_score.py", c3, c4, d, tsv2)
    expect("review line: newly crossing it does not fail", "FAIL 새로 분리 선을 넘은" not in r.stdout, r.stdout + r.stderr)
    c5 = commit(d, {f"pkg/mid{i}.py": "x = 1\n" * 5000 for i in range(1, 10)}, "nine more files in the review band")
    r = tool("refactor_score.py", c5, c5, d, tsv2)
    expect("review line: the band list names every file, never cut off with '...'", all(f"pkg/mid{i}.py" in r.stdout for i in range(1, 10)) and "pkg/mid.py" in r.stdout and " ..." not in r.stdout, r.stdout + r.stderr)
    prop.write_text("pkg/big.py 둔다\npkg/mid.py 나누기 안\n")
    r = tool("refactor_score.py", c4, c4, d, tsv2, "--proposal", str(prop))
    expect("review line: --proposal fails when the file has no 섞임 judgment line", r.returncode == 1 and "섞임 판단 줄이 없는 검토 선 구간 파일 1개: pkg/mid.py" in r.stdout, r.stdout + r.stderr)
    prop.write_text("pkg/big.py 둔다\npkg/mid.py 섞임 아님 — 한 가지 일\n")
    r = tool("refactor_score.py", c4, c4, d, tsv2, "--proposal", str(prop))
    expect("review line: --proposal passes with a 섞임 judgment line", r.returncode == 0 and "PASS 검토 선 구간 파일마다" in r.stdout, r.stdout + r.stderr)


def py_reexport_case(tmp):
    """reexport: a pass-through name still reached by non-test files fails; __all__, a front-door comment and tsv front_doors declare it; unbound-patch."""
    d = Path(tmp) / "rc-selftest-reexport"; d.mkdir(); git(d, "init", "-q")
    tsv = Path(tmp) / "reexport.tsv"
    tsv.write_text("rc-selftest-reexport\tpy\t.\tmain.py\t-\t-\tchars/4\tdir:1\t-\t-\t-\tdoor/\t-\n")
    c0 = commit(d, {"pkg/__init__.py": "", "pkg/core.py": "def a():\n    return 1\n\n\ndef b():\n    return 2\n\n\ndef c():\n    return 3\n\n\ndef dead():\n    return 0\n",
                    "pkg/front.py": "from pkg.core import a\nfrom pkg.core import b  # front-door: declared\nfrom pkg.core import c\n\n\ndef own():\n    return c()\n",
                    "pkg/user.py": "from pkg.front import a, b\n\n\ndef u():\n    return a() + b()\n",
                    "door/conn.py": "from pkg.front import a\n\n\ndef k():\n    return a()\n",
                    "main.py": "from pkg.user import u\nfrom door.conn import k\nprint(u(), k())\n",
                    "tests/test_x.py": "from unittest import mock\n\n\ndef test_x():\n    with mock.patch('pkg.core.dead'), mock.patch('pkg.user.u'):\n        pass\n"}, "base")
    r = tool("refactor_check_py.py", c0, c0, d, tsv, "--only", "reexport,unbound-patch")
    expect("reexport: a pass-through name reached by a non-test file fails (audit)", r.returncode == 1 and "pkg/front.py passes on 1 name(s)" in r.stdout and "a <- pkg.core; used by 1: pkg/user.py" in r.stdout, r.stdout + r.stderr)
    expect("reexport: a front-door comment and the module's own read (c) are not flagged, tsv front_doors users are not counted", " b <- " not in r.stdout and " c <- " not in r.stdout and "door/conn.py" not in r.stdout, r.stdout)
    expect("unbound-patch: patching a name that nothing reads through the module fails", "tests/test_x.py:5 patches 'pkg.core.dead'" in r.stdout and "patches 'pkg.user.u'" not in r.stdout, r.stdout)
    r = tool("refactor_check_py.py", c0, c0, d, tsv, "--only", "reexport,unbound-patch", "--path", "^pkg/front")
    expect("--path keeps reexport to the matching module and lists its test-only names", "pkg/front.py passes on 1 name(s)" in r.stdout and "pkg/user.py" not in r.stdout.replace("used by 1: pkg/user.py", ""), r.stdout + r.stderr)
    r = tool("refactor_check_py.py", c0, c0, d, tsv, "--only", "reexport,unbound-patch", "--path", "^door/")
    expect("--path with another area: nothing from pkg/front is reported, exit 0", r.returncode == 0 and "pkg/front.py" not in r.stdout and "patches 'pkg.core.dead'" not in r.stdout, r.stdout + r.stderr)
    r = tool("refactor_check_py.py", c0, c0, d, tsv, "--only", "unbound-patch", "--path", "^pkg/core")
    expect("--path on the patched module keeps its unbound patch", r.returncode == 1 and "patches 'pkg.core.dead'" in r.stdout, r.stdout + r.stderr)
    c1 = commit(d, {"pkg/user.py": "from pkg.front import a\nfrom pkg.core import b\n\n\ndef u():\n    return a() + b()\n"}, "touch only")
    r = tool("refactor_check_py.py", c0, c1, d, tsv, "--only", "reexport")
    expect("reexport: a re-export that already existed and did not grow is a note, exit 0", r.returncode == 0 and "note (already at BASE" in r.stdout, r.stdout + r.stderr)
    c2 = commit(d, {"pkg/front.py": "from pkg.core import a\nfrom pkg.core import b  # front-door: declared\nfrom pkg.core import c\nfrom pkg.core import __name__ as nm\n\n\ndef own():\n    return c()\n",
                    "pkg/core.py": "def a():\n    return 1\n\n\ndef b():\n    return 2\n\n\ndef c():\n    return 3\n\n\ndef dead():\n    return 0\n\n\ndef e():\n    return 4\n",
                    "pkg/more.py": "from pkg.front import a\n\n\ndef m():\n    return a()\n"}, "a second user reaches a through front")
    r = tool("refactor_check_py.py", c1, c2, d, tsv, "--only", "reexport")
    expect("reexport: a pass-through name that gained a user fails", r.returncode == 1 and "used by 2" in r.stdout, r.stdout + r.stderr)
    c3 = commit(d, {"tests/test_y.py": "from unittest import mock\n\n\ndef test_y():\n    with mock.patch('pkg.core.a'), mock.patch('pkg.core.b'):\n        pass\n"}, "two more patches into pkg.core")
    r = tool("refactor_check_py.py", c2, c3, d, tsv, "--only", "patch-count")
    expect("patch-count: per-module patch targets at BASE and HEAD", r.returncode == 0 and "2 -> 4 patch targets" in r.stdout and "pkg.core 1 -> 3 (+2)" in r.stdout, r.stdout + r.stderr)
    r = tool("refactor_check_py.py", c2, c3, d, tsv, "--only", "patch-count", "--path", "^pkg/user")
    expect("patch-count with --path lists only the matching module", "pkg.user 1 -> 1 (+0)" in r.stdout and "pkg.core" not in r.stdout, r.stdout + r.stderr)
    r = tool("refactor_check_py.py", c2, c3, d, tsv, "--skip-types")
    expect("patch-count does not run unless named", "patch-count" not in r.stdout, r.stdout + r.stderr)


def types_case(tmp):
    cands = [os.environ["REFACTOR_TEST_VENV"]] if os.environ.get("REFACTOR_TEST_VENV") else glob.glob(os.path.expanduser("~/*/.venv"))
    venv = next((c for c in cands if (Path(c) / "bin" / "mypy").exists()), None)
    if not venv:
        print("skip types case: no .venv with mypy (set REFACTOR_TEST_VENV)"); return
    d = Path(tmp) / "rc-selftest-types"; d.mkdir(); git(d, "init", "-q")
    os.symlink(venv, d / ".venv")
    tsv = Path(tmp) / "types.tsv"
    tsv.write_text("rc-selftest-types\tpy\t.\t-\t-\t-\tchars/4\tdir:1\t-\t{changed}\t-\t-\n")
    c0 = commit(d, {".gitignore": ".venv\n.mypy_cache_rc\n", "mypy.ini": "[mypy]\n", "m.py": "def f(x: int) -> int:\n    return x\n"}, "base")
    c1 = commit(d, {"m.py": "def f(x: int) -> int:\n    return x\n\n\ny: int = 'a'\n"}, "adds a type error")
    r = tool("refactor_check_py.py", c0, c1, d, tsv)
    expect("Python mypy error set diff catches a new type error", r.returncode == 1 and "types: NEW m.py" in r.stdout, r.stdout + r.stderr)


def _users_of(path):
    """Pids whose cwd is under path."""
    out = []
    for p in Path("/proc").iterdir():
        try:
            if p.name.isdigit() and (os.readlink(p / "cwd") + "/").startswith(str(path) + "/"):
                out.append(int(p.name))
        except OSError:
            pass
    return out


def _stop_users(path):
    import signal, time
    for pid in _users_of(path):
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    time.sleep(0.3)


def _node_modules():
    cands = [os.environ["REFACTOR_TEST_NODE_MODULES"]] if os.environ.get("REFACTOR_TEST_NODE_MODULES") else glob.glob(os.path.expanduser("~/*/node_modules"))
    return next((c for c in cands if (Path(c) / "typescript").exists()), None)


def _ts_repo(tmp, name, nm, origin=None):
    """A two-commit TS repo in a parent folder of its own (refactor_check puts its folders next to the repo)."""
    par = Path(tmp) / f"{name}-parent"; par.mkdir()
    d = par / name; d.mkdir(); git(d, "init", "-q"); os.symlink(nm, d / "node_modules")
    if origin:
        git(d, "remote", "add", "origin", origin)
    tsv = Path(tmp) / f"{name}.tsv"
    tsv.write_text(f"{name}\tts\tsrc\tsrc/main.ts\t@/=src/\t2000\tchars/4\tdir:1\t-\t-\t-\n")
    c0 = commit(d, {"package.json": "{}", ".gitignore": "node_modules\n", "src/a.ts": "export const foo = 1;\n",
                    "src/main.ts": "import { foo } from './a';\nexport const m = foo;\n"}, "base")
    c1 = commit(d, {"src/main.ts": "import { foo } from './a';\nexport const m = foo + 1;\n"}, "harmless")
    return par, d, tsv, c0, c1


def _start_held(tmp, cmd, env, held):
    """Start cmd with a fake `held` program first on PATH that marks when it is reached and then waits; return once it is reached."""
    import time
    fake = Path(tmp) / f"fake-{held}"
    if not fake.exists():
        fake.mkdir(); (fake / held).write_text('#!/bin/sh\ntouch "$RC_TEST_MARK"\nexec sleep 60\n'); (fake / held).chmod(0o755)
    mark = Path(tempfile.mktemp(prefix="mark-", dir=tmp))
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         env=dict(os.environ, **env, PATH=f"{fake}:{os.environ['PATH']}", RC_TEST_MARK=str(mark)))
    for _ in range(600):
        if mark.exists() or p.poll() is not None:
            break
        time.sleep(0.1)
    return p


def _leftovers(where, d):
    """refactor-* folders in where, and repo d's worktree registrations under them."""
    return sorted(x.name for x in Path(where).glob("refactor-*")), [l for l in git(d, "worktree", "list").splitlines() if l.startswith(f"{where}/refactor-")]


def cleanup_case(tmp):
    """Temp worktrees (refactor-check-* next to the repo): a run stopped by SIGTERM removes its own and exits 143; a SIGKILLed run's
    folder is removed by the next run once it is an hour old; a folder under an hour old, one a process still uses, a dirty one and one
    whose name is not the tool's are left alone, while a stale one whose registration is already gone is removed.
    A fake `npx` holds the run inside the type check, after both worktrees exist, until the test sends the signal."""
    import signal, time
    nm = _node_modules()
    if not nm:
        print("skip cleanup case: no node_modules with typescript"); return
    old = time.time() - 2 * 3600
    check = lambda d, tsv, c0, c1, *extra: [sys.executable, str(AUTO / "refactor_check.py"), c0, c1, "--repo", str(d), *extra]  # noqa: E731

    # SIGTERM while the type check runs: both worktrees, the folder and the registrations go, exit 128+15
    par, d, tsv, c0, c1 = _ts_repo(tmp, "rc-sigterm", nm)
    p = _start_held(tmp, check(d, tsv, c0, c1, "--skip-split"), {"REFACTOR_TARGETS_TSV": str(tsv)}, "npx")
    p.send_signal(signal.SIGTERM)
    out, err = p.communicate(timeout=60)
    _stop_users(par)
    left = _leftovers(par, d)
    expect("cleanup: SIGTERM mid-run removes the run's worktrees and exits 143", p.returncode == 143 and left == ([], []), f"exit {p.returncode} left {left}\n{err}")

    # SIGKILL mid-run leaves the folder; the next run (folder now over an hour old) removes it and its registrations
    par, d, tsv, c0, c1 = _ts_repo(tmp, "rc-sigkill", nm)
    p = _start_held(tmp, check(d, tsv, c0, c1, "--skip-split"), {"REFACTOR_TARGETS_TSV": str(tsv)}, "npx")
    p.kill(); p.wait()
    _stop_users(par)
    dirs, regs = _leftovers(par, d)
    for x in dirs:
        os.utime(par / x, (old, old))
    r = tool("refactor_check.py", c0, c1, d, tsv, "--skip-types", "--skip-split")
    left = _leftovers(par, d)
    expect("cleanup: a SIGKILLed run's folder is removed by the next run", len(dirs) == 1 and len(regs) == 2 and r.returncode == 0 and left == ([], []),
           f"before {dirs} {regs} after {left}\n{r.stdout}{r.stderr}")

    # what the next run must leave alone, and an orphan it must remove
    par, d, tsv, c0, c1 = _ts_repo(tmp, "rc-keep", nm)
    def make(name, backdate=True):
        t = par / name; t.mkdir()
        git(d, "worktree", "add", "-q", "--detach", str(t / c0[:12]), c0)
        if backdate:
            os.utime(t, (old, old))
        return t
    make("refactor-check-young001", backdate=False)
    busy = make("refactor-check-busy0001")
    user = subprocess.Popen(["sleep", "60"], cwd=busy / c0[:12])
    dirty = make("refactor-check-dirty001")
    (dirty / c0[:12] / "src" / "a.ts").write_text("export const foo = 2;\n"); os.utime(dirty, (old, old))
    make("refactor-check-keep")
    orphan = make("refactor-check-orphan01")
    git(d, "worktree", "remove", "--force", str(orphan / c0[:12]))
    (orphan / c0[:12]).mkdir(); (orphan / c0[:12] / "x.ts").write_text("x\n"); os.utime(orphan, (old, old))
    r = tool("refactor_check.py", c0, c1, d, tsv, "--skip-types", "--skip-split")
    user.kill(); user.wait()
    dirs, regs = _leftovers(par, d)
    expect("cleanup: keeps a folder under an hour old, one in use, a dirty one and one with another name",
           {"refactor-check-young001", "refactor-check-busy0001", "refactor-check-dirty001", "refactor-check-keep"} <= set(dirs) and len(regs) == 4,
           f"{dirs} {regs}\n{r.stdout}{r.stderr}")
    expect("cleanup: removes a stale folder whose worktree registration is already gone", "refactor-check-orphan01" not in dirs, f"{dirs}\n{r.stderr}")


def fast_cleanup_case(tmp):
    """refactor_fast.py (the push hook's check) keeps its temp worktrees in REFACTOR_FAST_TMP (~/.cache/refactor-fast), shared by every
    repo, as refactor-fast-* and refactor-types-*. A SIGTERM removes the run's own and exits 143; the next run removes what a SIGKILLed
    run left once it is an hour old, and leaves a young folder and another repo's stale folder alone.
    A fake `node` holds the run at the first graph build, after both worktrees exist."""
    import signal, time
    nm = _node_modules()
    if not nm:
        print("skip fast cleanup case: no node_modules with typescript"); return
    old = time.time() - 2 * 3600
    env = lambda tsv, ftmp: {"REFACTOR_TARGETS_TSV": str(tsv), "REFACTOR_FAST_TMP": str(ftmp), "REFACTOR_FAST_CACHE": str(Path(tmp) / "fast-cache")}  # noqa: E731
    fast = lambda d, c0, c1: [sys.executable, str(AUTO / "refactor_fast.py"), "--repo", str(d), "--head", c1, "--base", c0, "--branch", "x", "--no-cache"]  # noqa: E731

    ftmp = Path(tmp) / "fast-tmp-term"
    par, d, tsv, c0, c1 = _ts_repo(tmp, "rc-fast-term", nm, origin="git@github.com:example-org/rc-fast-term.git")
    p = _start_held(tmp, fast(d, c0, c1), env(tsv, ftmp), "node")
    p.send_signal(signal.SIGTERM)
    out, err = p.communicate(timeout=60)
    _stop_users(ftmp)
    left = _leftovers(ftmp, d)
    expect("fast cleanup: SIGTERM mid-run removes the run's worktrees and exits 143", p.returncode == 143 and left == ([], []), f"exit {p.returncode} left {left}\n{out}{err}")

    ftmp = Path(tmp) / "fast-tmp-kill"
    par, d, tsv, c0, c1 = _ts_repo(tmp, "rc-fast-kill", nm, origin="git@github.com:example-org/rc-fast-kill.git")
    p = _start_held(tmp, fast(d, c0, c1), env(tsv, ftmp), "node")
    p.kill(); p.wait()
    _stop_users(ftmp)
    killed, regs0 = _leftovers(ftmp, d)
    def make(repo, name, rev):
        t = ftmp / name; t.mkdir()
        git(repo, "worktree", "add", "-q", "--detach", str(t / rev[:12]), rev)
        return t
    types = make(d, "refactor-types-old00001", c0)
    young = make(d, "refactor-fast-young001", c0)
    _, d2, _, o0, _ = _ts_repo(tmp, "rc-fast-other", nm)
    other = make(d2, "refactor-fast-other001", o0)
    for x in killed + [types.name, other.name]:
        os.utime(ftmp / x, (old, old))
    r = run(*fast(d, c0, c1), env=env(tsv, ftmp))
    dirs, regs = _leftovers(ftmp, d)
    expect("fast cleanup: the next run removes the refactor-fast-* and refactor-types-* folders a killed run left",
           len(killed) == 1 and len(regs0) == 2 and killed[0] not in dirs and types.name not in dirs and r.stdout.startswith("코드 관리"),
           f"killed {killed} {regs0} after {dirs} {regs}\n{r.stdout}{r.stderr}")
    expect("fast cleanup: keeps a folder under an hour old and another repo's stale folder in the shared temp folder",
           {young.name, other.name} <= set(dirs) and len(regs) == 1 and str(other) in git(d2, "worktree", "list"), f"{dirs} {regs}\n{r.stderr}")


def main():
    tmp = tempfile.mkdtemp(prefix="rc-selftest-")
    try:
        nothing_to_read_case(tmp); ts_case(tmp); ts_lazy_case(tmp); ts_split_case(tmp); py_case(tmp); py_reexport_case(tmp); types_case(tmp); cleanup_case(tmp); fast_cleanup_case(tmp)
    finally:
        import shutil; shutil.rmtree(tmp, ignore_errors=True)
    try:
        import tiktoken  # noqa: F401
    except ImportError:
        # The cases above count with chars/4, so they pass without tiktoken while a real run cannot count tokens.
        print("WARN this python has no tiktoken: real runs skip the files-over-the-split-line list and --proposal fails. Run the tools with a python that has it")
    print("selftest:", "FAILED " + ", ".join(FAILED) if FAILED else "all ok")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
