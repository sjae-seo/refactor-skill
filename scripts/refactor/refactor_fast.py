"""Fast code-health check for every push (the push hook runs this): only the cheap parts of refactor_score.py / refactor_check*.py.

  python3 refactor_fast.py --repo DIR [--head REV] [--base REV] [--branch NAME] [--types] [--no-cache]   (시험은 ask-before-push-pr.py --selftest)

What it looks at, base = merge-base of HEAD with the nearest base branch (refactor-fast.tsv `base_branches`):
  score   cycles, propagation cost, count of files over the size limit (not file count growth, not modularity)
  names   exported (TS) / public (Python) names removed that files still used at BASE
  mocks   test vi.mock / mock.patch targets that stopped resolving
  types   type-error set diff - only when the branch name or a pushed commit subject has a word from `refactor_words`
          (that run takes minutes, so it runs detached; its result is added to the output of the next run)
Prints "코드 관리: 이상 없음", or a header line plus the worsened lines (max `max_lines`), or "코드 관리: 못 잼 (<reason>)".
Always exits 0 (warn only). Settings: refactor-fast.tsv (defaults next to this tool, overridden by the settings folder's) and refactor-targets.tsv (per repo, shared with the others); see rc_common.py.

Speed: BASE results are cached by base commit (rc_common.cache_dir) (TS: score + dead mocks; Python: the import graph),
the whole result by (head, base). Python HEAD is not re-parsed whole: only changed files are, the rest of the graph comes from the cache.
Worktrees are temporary (REFACTOR_FAST_TMP) and removed, also on SIGTERM/SIGINT (exit 128+signal); folders a SIGKILLed run left are
removed by a later run once over an hour old, unused and clean (rc_common.make_tmp). Nothing is installed, nothing is pushed.
"""
from concurrent.futures import ThreadPoolExecutor
import argparse, hashlib, json, os, re, shutil, signal, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "refactor_check"))
from rc_common import cache_dir, sh, load_target, auto_target, allowed_org, repo_slug, fast_cfg, detect_lang, worktree, make_tmp, cleanup, Stopped, tracked, split_list, file_tokens, PY_TEST, TS_TEST  # noqa: E402
import refactor_score as RS  # noqa: E402
import refactor_check as RC  # noqa: E402
import refactor_check_py as RP  # noqa: E402
from py_tools import Tree, analyze  # noqa: E402

TOOL_VERSION = "5"
TMPROOT = Path(os.environ.get("REFACTOR_FAST_TMP") or Path.home() / ".cache" / "refactor-fast")  # 임시 worktree는 기록 저장소 밖에 둔다(문서 검사가 읽지 않게)
CACHE = cache_dir()
DEFAULTS = {"refactor_words": "refactor,리팩터,리팩토링", "base_branches": "origin/HEAD,origin/main,origin/master,origin/develop,origin/staging",
            "budget_sec": "150", "pc_min_delta": "0.3", "max_lines": "6", "modularity_tolerance": "0.02", "allowed_orgs": "*"}


class Unmeasured(Exception):
    pass


def load_cfg():
    cfg = dict(DEFAULTS)
    cfg.update(fast_cfg())
    return cfg


def git(repo, *args):
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else None


def pick_base(repo, head, cfg):
    """(base sha, base branch name): the candidate whose merge-base is nearest to head (fewest commits in between)."""
    best = None
    for cand in split_list(cfg["base_branches"].replace(",", " ")):
        if git(repo, "rev-parse", "--verify", "-q", cand + "^{commit}") is None:
            continue
        mb = (git(repo, "merge-base", cand, head) or "").strip()
        if not mb:
            continue
        n = int((git(repo, "rev-list", "--count", f"{mb}..{head}") or "0").strip() or 0)
        if best is None or n < best[0]:
            name = (git(repo, "rev-parse", "--abbrev-ref", cand) or cand).strip() if cand.endswith("HEAD") else cand
            best = (n, mb, name)
    if best is None:
        raise Unmeasured("기준 브랜치(origin/main 등)를 못 찾음")
    return best[1], best[2]


def refactor_trigger(repo, base, head, branch, cfg):
    words = [w.lower() for w in cfg["refactor_words"].split(",") if w.strip()]
    text = (branch or "").lower() + "\n" + (git(repo, "log", "--format=%s", f"{base}..{head}") or "").lower()
    return any(w in text for w in words)


def git_grep(repo, rev, pattern_args, pathspec="*.py"):
    """Files at rev that match (git grep -l); paths relative to the repo."""
    r = subprocess.run(["git", "-C", str(repo), "grep", "-l", "--no-color", *pattern_args, rev, "--", pathspec], capture_output=True, text=True)
    return {ln[len(rev) + 1:] for ln in r.stdout.splitlines() if ln.startswith(rev + ":")}


# ---------- cache ----------

def row_hash(target):
    return hashlib.sha1(json.dumps(target, sort_keys=True).encode()).hexdigest()[:8]


def repo_key(repo):
    """Same for every clone and worktree of one GitHub repo, so a cache made from one folder serves pushes from another."""
    return (repo_slug(repo) or Path(repo).name).replace("/", "_")


def cache_path(kind, repo, sha, target):
    return CACHE / f"{kind}-{repo_key(repo)}-{sha[:12]}-{row_hash(target)}-v{TOOL_VERSION}.json"


def cache_get(path, use):
    if use and path.exists():
        try:
            os.utime(path, None)  # 쓴 파일은 정기 점검의 오래된 캐시 정리에서 살아남는다
            return json.loads(path.read_text())
        except (OSError, ValueError):
            return None
    return None


def cache_put(path, data, use):
    if use:
        try:
            CACHE.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data, ensure_ascii=False))
        except OSError:
            pass


# ---------- score ----------

def py_graph(tree, target, edges, strrefs, nodes):
    ns = set(nodes)
    roots = [e for e in split_list(target.get("entries")) if e in ns]
    extra = set()
    if target.get("root_re"):
        rx = re.compile(target["root_re"])
        extra |= {f for f in nodes if rx.search(f)}
    for f, ms in strrefs.items():
        if f in ns:
            extra |= {m for m in ms if m in ns}
    implicit = {}
    for f in nodes:
        parts = tree.mod_of[f].split(".")[:-1]
        implicit[f] = [tree.path_of[".".join(parts[:k])] for k in range(1, len(parts) + 1) if tree.path_of.get(".".join(parts[:k])) in ns]
    return {"nodes": nodes, "edges": edges, "roots": roots, "extra_roots": extra, "implicit": implicit}


def analyze_files(tree, files):
    keep = tree.files
    tree.files = list(files)
    try:
        edges, _, strrefs = analyze(tree)
    finally:
        tree.files = keep
    return edges, strrefs


def py_nodes(tree):
    return [f for f in tree.files if not PY_TEST.search(f)]


def py_base(btree, target, use_cache, key_path):
    """Base measure + graph (cached). A miss parses the whole base tree once."""
    got = cache_get(key_path, use_cache)
    if got:
        return got
    nodes = py_nodes(btree)
    ns = set(nodes)
    edges, _, strrefs = analyze(btree)
    edges = {(s, t) for s, t in edges if s in ns and t in ns and s != t}
    strrefs = {f: sorted(v) for f, v in strrefs.items() if f in ns}
    g = py_graph(btree, target, edges, {f: set(v) for f, v in strrefs.items()}, nodes)
    g["wt"] = btree.root
    out = {"measure": RS.measure(g, target, None), "edges": sorted(edges), "strrefs": strrefs}
    cache_put(key_path, out, use_cache)
    return out


def py_head_measure(htree, target, base_graph, files):
    """HEAD measure without parsing the whole tree: edges of unchanged files come from the base graph."""
    hn = py_nodes(htree)
    hns = set(hn)
    dirty = {b for s, b, h in files if s in "MDR"} | {h for s, b, h in files if s in "AMR"}
    redo = [h for s, b, h in files if s in "AMR" and h in hns]
    new_edges, new_refs = analyze_files(htree, redo)
    edges = {(s, t) for s, t in base_graph["edges"] if s not in dirty and s in hns and t in hns}
    edges |= {(s, t) for s, t in new_edges if s in hns and t in hns and s != t}
    refs = {f: set(v) for f, v in base_graph["strrefs"].items() if f not in dirty and f in hns}
    refs.update({f: set(v) for f, v in new_refs.items() if f in hns})
    g = py_graph(htree, target, edges, refs, hn)
    g["wt"] = htree.root
    return RS.measure(g, target, None)


def score_items(b, h, cfg, lang):
    items = []
    new = RS.new_cycles(b, h)
    if h["cycles"] > b["cycles"] or new:
        shown = " <-> ".join(Path(f).name for f in new[0][:3]) + (" ..." if len(new[0]) > 3 else "") if new else ""
        head = f"순환 import {b['cycles']}개 -> {h['cycles']}개로 늘었다" if h["cycles"] > b["cycles"] else f"기준에 없던 새 순환 고리 {len(new)}개(순환 수는 {b['cycles']}개 -> {h['cycles']}개)"
        items.append(head + (f": {shown}" if shown else ""))
    tol = float(cfg.get("modularity_tolerance", "0.02"))
    if h["modularity"] < b["modularity"] - tol - 1e-9:
        items.append(f"모듈성 Q(칸 안에 import가 모이는 정도) {b['modularity']} -> {h['modularity']}로 {tol:g} 넘게 떨어졌다")
    if h["propagation"] - b["propagation"] >= float(cfg["pc_min_delta"]):
        items.append(f"전파 비용(파일 하나 고칠 때 닿는 파일 비율) {b['propagation']}% -> {h['propagation']}%로 늘었다")
    if b["over"] is not None and h["over"] is not None and h["over"] > b["over"]:
        new = sorted(set(h["over_files"]) - set(b["over_files"]))
        items.append(f"크기 한도 넘는 파일 {b['over']}개 -> {h['over']}개" + (f", 새로 넘음: {', '.join(new[:2])}" + (f" 외 {len(new) - 2}개" if len(new) > 2 else "") if new else ""))
    return items


# ---------- names / mocks ----------

def exports_items(lines):
    items = []
    for l in lines:
        m = re.match(r"exports: (\S+) no longer exports (.*) - files that used these names at BASE: (\d+) \((\d+) tests\)", l)
        if m:
            names = [n.strip() for n in m[2].split(",")]
            items.append(f"{m[1]}에서 {', '.join(names[:3])}{f' 외 {len(names) - 3}개' if len(names) > 3 else ''} 이름이 사라졌는데 기준에선 {m[3]}개 파일이 쓰고 있었다(시험 {m[4]})")
    return items


def names_items(lines):
    items = []
    for l in lines:
        m = re.match(r"names: (\S+) no longer has (\S+) at module (\S+) - files that used it at BASE: (\d+) \((\d+) tests\)", l)
        if m:
            items.append(f"{m[1]}에서 {m[2]} 이름이 사라졌는데 기준에선 {m[4]}개 파일이 쓰고 있었다(시험 {m[5]})")
    return items


def mock_items(lines):
    items = []
    for l in lines:
        m = re.match(r"mocks: DEAD (\S+) -> (.*)$", l)
        if m:
            items.append(f"{m[1]}의 vi.mock('{m[2]}')가 이제 안 닿는다(mock이 아무 효과 없음)")
        m = re.match(r"patch: (\S+) patches '([^']+)' - (.*)$", l)
        if m:
            items.append(f"{m[1]}의 patch 대상 '{m[2]}'가 안 풀린다")
    return items


def py_names_and_patch(repo, base, head, btree, htree, files, base_name):
    changed_mods = {}
    for s, b, h in files:
        if s in "MDR" and not PY_TEST.search(b) and b in btree.mod_of:
            mod = btree.mod_of[b]
            before = btree.public(mod)
            if before is None:
                continue
            after = htree.public(mod)
            info = htree.info(mod)
            if after is not None and info and (info["star"] or info["getattr"]):
                continue
            gone = before if after is None else before - after
            if gone:
                changed_mods[mod] = (sorted(gone), after is None)
    cands = set()
    for mod, (gone, _) in changed_mods.items():
        seg = mod.split(".")[-1]
        by_seg = git_grep(repo, base, ["-w", "-e", seg])
        by_name = git_grep(repo, base, ["-w", *sum((["-e", n] for n in gone[:200]), [])])
        cands |= {f for f in by_seg & by_name if f in btree.mod_of}
    keep = btree.files
    btree.files = sorted(cands)
    try:
        _, nlines = RP.check_names(btree, htree, files, False)
    finally:
        btree.files = keep
    # patch targets: only test files that changed or mention a changed module
    segs = {m.split(".")[-1] for m in (list(changed_mods) + [btree.mod_of[b] for s, b, h in files if s in "MDR" and b in btree.mod_of])}
    mentions = set()
    if segs:
        by_dotted = git_grep(repo, head, ["-F", *sum((["-e", btree.mod_of[b]] for s, b, h in files if s in "MDR" and b in btree.mod_of), [])])
        by_seg = git_grep(repo, head, ["-w", *sum((["-e", s] for s in sorted(segs)), [])])
        mentions = by_dotted | (by_seg if len(by_seg) <= 400 else set())
    tests = {h for s, b, h in files if s in "AMR" and PY_TEST.search(h)} | {f for f in mentions if PY_TEST.search(f)}
    keep = htree.files
    htree.files = sorted(f for f in tests if f in htree.mod_of)
    try:
        _, plines = RP.check_patch(btree, htree, files)
    finally:
        htree.files = keep
    return names_items(nlines) + mock_items(plines)


# ---------- types (slow, detached) ----------

def types_job(repo, base, head, target, lang, out_path):
    TMPROOT.mkdir(parents=True, exist_ok=True)
    tmp = make_tmp(repo, "refactor-types-", TMPROOT)
    try:
        bd = worktree(repo, base, tmp, link_node_modules=(lang == "ts"), link_venv=(lang == "py"))
        hd = worktree(repo, head, tmp, link_node_modules=(lang == "ts"), link_venv=(lang == "py"))
        os.environ["REFACTOR_SRC"] = target.get("src") or "src"
        if lang == "ts":
            ok, lines = RC.check_types(bd, hd)
        else:
            files = RP.changed(repo, base, head)
            ok, lines = RP.check_types(bd, hd, files, target)
        new = [l[len("types: NEW "):] for l in lines if l.startswith("types: NEW ")]
        skipped = next((l for l in lines if l.startswith("types: skipped")), None)
        items = ([f"새 타입 오류 {len(new)}건: " + "; ".join(x[:110] for x in new[:2])] if new else [])
        out = {"items": items, "note": skipped or lines[0]}
    finally:
        cleanup(repo, tmp)
    out_path.write_text(json.dumps(out, ensure_ascii=False))


# ---------- TS base cache, size without re-counting every file ----------

def ts_base(bd, repo, base, target, limit, use_cache):
    bp = cache_path("base", repo, base, target)
    got = cache_get(bp, use_cache)
    if not got:
        os.environ["REFACTOR_SRC"] = target.get("src") or "src"
        os.environ["REFACTOR_ALIAS"] = target.get("alias") or "@/=src/"
        g = RS.build_ts(bd, target); g["wt"] = bd
        got = {"measure": RS.measure(g, target, limit), "dead": sorted(RC.dead_mocks(bd)[0])}
        cache_put(bp, got, use_cache)
    return got


def ts_over(hm, bm, hd, files, target, limit):
    """Files over the size limit at HEAD: BASE's list for untouched files, tokens counted again only for changed ones."""
    if not limit or bm["over"] is None:
        return {"over": None, "over_files": []}
    changed = {h for s, b, h in files if s in "AMR"} | {b for s, b, h in files if s in "MDR"}
    keep = [f for f in bm["over_files"] if f not in changed]
    over = set(keep)
    for f in changed:
        if (Path(hd) / f).exists() and not TS_TEST.search(f) and not f.endswith(".d.ts") and RS.under(f, target.get("src") or "src") and f.endswith((".ts", ".tsx")):
            if file_tokens(Path(hd) / f, target.get("token_mode")) > limit:
                over.add(f)
    return {"over": len(over), "over_files": sorted(over)}


# ---------- prewarm (scheduled check) ----------

def prewarm(repo, cfg, use_cache=True):
    """Build the BASE cache for the tip of every base branch candidate (no fetch: whatever the local origin refs are now)."""
    done, have = 0, 0
    tips = {}
    for cand in split_list(cfg["base_branches"].replace(",", " ")):
        sha = (git(repo, "rev-parse", "--verify", "-q", cand + "^{commit}") or "").strip()
        if sha:
            tips.setdefault(sha, cand)
    try:  # 이 폴더에서 일하는 브랜치의 기준(merge-base)도: 다음 push가 바로 쓸 캐시
        head = (git(repo, "rev-parse", "HEAD^{commit}") or "").strip()
        if head and head not in tips:
            mb, name = pick_base(repo, head, cfg)
            tips.setdefault(mb, name)
    except Unmeasured:
        pass
    for sha, cand in tips.items():
        target = load_target(repo) or auto_target(repo, sha)
        lang = detect_lang(repo, sha, target)
        path = cache_path("base", repo, sha, target)
        if use_cache and path.exists():
            have += 1
            continue
        CACHE.mkdir(parents=True, exist_ok=True)
        TMPROOT.mkdir(parents=True, exist_ok=True)
        tmp = make_tmp(repo, "refactor-fast-", TMPROOT)
        try:
            if lang == "ts":
                bd = worktree(repo, sha, tmp, link_node_modules=True, link_venv=False)
                ts_base(bd, repo, sha, target, int(target["limit_tokens"]) if target.get("limit_tokens") else None, True)
            else:
                bd = worktree(repo, sha, tmp, link_node_modules=False, link_venv=False)
                py_base(Tree(bd, RP.src_of(target), tracked(bd, [".py"])), target, True, path)
            done += 1
        finally:
            cleanup(repo, tmp)
    return done, have


# ---------- main run ----------

def run(repo, head, base, base_name, branch, cfg, target, lang, use_cache, force_types):
    files_all = sh(repo, "git", "diff", "--name-only", base, head).splitlines()
    exts = (".ts", ".tsx") if lang == "ts" else (".py",)
    if not any(f.endswith(exts) for f in files_all):
        return [], "바뀐 소스 없음"
    CACHE.mkdir(parents=True, exist_ok=True)
    TMPROOT.mkdir(parents=True, exist_ok=True)
    tmp = make_tmp(repo, "refactor-fast-", TMPROOT)
    limit = int(target["limit_tokens"]) if target.get("limit_tokens") else None
    items = []
    try:
        if lang == "ts":
            os.environ["REFACTOR_SRC"] = target.get("src") or "src"
            os.environ["REFACTOR_ALIAS"] = target.get("alias") or "@/=src/"
            hd = worktree(repo, head, tmp, link_node_modules=True, link_venv=False)
            bd = worktree(repo, base, tmp, link_node_modules=True, link_venv=False)
            files = RC.changed(repo, base, head)
            got = ts_base(bd, repo, base, target, limit, use_cache)
            with ThreadPoolExecutor(2) as ex:  # node가 도는 동안 기다리는 일이라 겹쳐 돌린다
                f_dead = ex.submit(RC.dead_mocks, hd)
                f_exp = ex.submit(RC.check_exports, bd, hd, files, False)
                g = RS.build_ts(hd, target); g["wt"] = hd
                hm = RS.measure(g, target, None)  # 크기는 아래에서 바뀐 파일만 다시 센다
                hm.update(ts_over(hm, got["measure"], hd, files, target, limit))
                items += score_items(got["measure"], hm, cfg, lang)
                items += exports_items(f_exp.result()[1])
                items += mock_items(sorted(f_dead.result()[0] - set(got["dead"])))
        else:
            hd = worktree(repo, head, tmp, link_node_modules=False, link_venv=False)
            bd = worktree(repo, base, tmp, link_node_modules=False, link_venv=False)
            files = RP.changed(repo, base, head)
            src = RP.src_of(target)
            btree = Tree(bd, src, tracked(bd, [".py"]))
            htree = Tree(hd, src, tracked(hd, [".py"]))
            got = py_base(btree, target, use_cache, cache_path("base", repo, base, target))
            items += score_items(got["measure"], py_head_measure(htree, target, got, files), cfg, lang)
            items += py_names_and_patch(repo, base, head, btree, htree, files, base_name)
    finally:
        cleanup(repo, tmp)
    return items, None


def render(items, base_name, base, cfg, pending_note=None):
    n = int(cfg["max_lines"])
    if not items:
        return ["코드 관리: 이상 없음" + (f" ({pending_note})" if pending_note else "")]
    lines = [f"코드 관리: 전보다 나빠진 것 {len(items)}건 ({base_name} 기준 {base[:7]})"]
    room = n - 1
    if len(items) > room:
        lines += [f"- {x}" for x in items[:room - 1]] + [f"- 외 {len(items) - room + 1}건: python3 {Path(__file__).resolve()} --repo <레포> 로 전부"]
    else:
        lines += [f"- {x}" for x in items]
    if pending_note:
        lines[-1] += f" ({pending_note})"
    return lines


class Budget(Exception):
    pass


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=".")
    ap.add_argument("--head", default="HEAD")
    ap.add_argument("--base", default=None)
    ap.add_argument("--branch", default=None)
    ap.add_argument("--types", action="store_true", help="also run the type-error diff now (minutes), in the foreground")
    ap.add_argument("--types-only", action="store_true", help="internal: the detached type diff")
    ap.add_argument("--prewarm", action="store_true", help="only build the BASE caches for the base branches' tips (scheduled check)")
    ap.add_argument("--no-cache", action="store_true")
    a = ap.parse_args(argv)
    cfg = load_cfg()
    t0 = time.time()

    def alarm(_s, _f):
        raise Budget()
    signal.signal(signal.SIGALRM, alarm)
    signal.alarm(int(cfg["budget_sec"]) * (3 if (a.types or a.types_only) else 1) + (240 if (a.types or a.types_only) else 0))
    try:
        repo = Path(sh(a.repo, "git", "rev-parse", "--show-toplevel").strip())
        head = sh(repo, "git", "rev-parse", a.head + "^{commit}").strip()
        if not allowed_org(repo):
            print(f"코드 관리: 건너뜀 (허용 조직 밖: {cfg['allowed_orgs']}만 본다)")
            return
        if a.prewarm:
            done, have = prewarm(repo, cfg, not a.no_cache)
            print(f"미리 계산 {done}개 만듦, 이미 있음 {have}개")
            return
        if a.base:
            base, base_name = sh(repo, "git", "rev-parse", a.base + "^{commit}").strip(), a.base
        else:
            base, base_name = pick_base(repo, head, cfg)
        target = load_target(repo) or auto_target(repo, base)  # 줄이 없으면 기준 커밋의 파일에서 자동 설정(기준·HEAD에 같은 설정을 쓴다)
        lang = detect_lang(repo, base, target)
        branch = a.branch or (git(repo, "rev-parse", "--abbrev-ref", "HEAD") or "").strip()
        if base == head:
            print("코드 관리: 이상 없음 (기준과 같은 커밋)")
            return
        key = f"{repo_key(repo)}-{head[:12]}-{base[:12]}-{row_hash(target)}-v{TOOL_VERSION}"
        tpath = CACHE / f"types-{key}.json"
        if a.types_only:
            CACHE.mkdir(parents=True, exist_ok=True)
            types_job(repo, base, head, target, lang, tpath)
            return
        want_types = a.types or refactor_trigger(repo, base, head, branch, cfg)
        rpath = CACHE / f"result-{key}.json"
        res = cache_get(rpath, not a.no_cache)
        if res is None:
            items, skip = run(repo, head, base, base_name, branch, cfg, target, lang, not a.no_cache, a.types)
            res = {"items": items, "skip": skip}
            cache_put(rpath, res, not a.no_cache)
        items, skip = res["items"], res.get("skip")
        pending = None
        if want_types and not skip:
            if not tpath.exists() and a.types:
                types_job(repo, base, head, target, lang, tpath)
            if tpath.exists():
                tr = json.loads(tpath.read_text())
                items = items + tr["items"]
            else:
                lock = CACHE / f"types-{key}.lock"
                if not lock.exists() or time.time() - lock.stat().st_mtime > 900:
                    lock.write_text(str(os.getpid()))
                    subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--repo", str(repo), "--head", head, "--base", base, "--types-only"],
                                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
                pending = "타입 비교는 뒤에서 도는 중, 다음 push에 보임"
        if skip:
            print(f"코드 관리: 이상 없음 ({skip})" + (" (자동 설정)" if target.get("auto") else ""))
        else:
            out = render(items, base_name, base, cfg, pending)
            if target.get("auto"):
                out[0] += " (자동 설정)"
            print("\n".join(out))
        print(f"[{time.time() - t0:.1f}s]", file=sys.stderr)
    except Budget:
        print(f"코드 관리: 못 잼 (시간 예산 {cfg['budget_sec']}초 초과)")
    except Unmeasured as e:
        print(f"코드 관리: 못 잼 ({e})")
    except Stopped:
        raise  # SIGTERM/SIGINT: worktrees are already removed, exit 128+signal
    except SystemExit as e:
        if e.code not in (0, None):
            print(f"코드 관리: 못 잼 ({str(e.code).strip().splitlines()[0][:100] if str(e.code).strip() else 'git 실패'})")
    except Exception as e:  # warn only: never break the push flow
        print(f"코드 관리: 못 잼 ({type(e).__name__}: {str(e)[:100]})")


if __name__ == "__main__":
    main()
    sys.exit(0)
