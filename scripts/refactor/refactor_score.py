"""Structure scorecard (score lines from the team refactoring rules, linked from the company settings file) for any repo, at BASE and HEAD, plus the change.

Numbers: modularity Q, propagation cost, import cycles, files unreachable from the entry file(s), files over the size limit.
Output language: REFACTOR_LANG=en or ko.
Exit 1 when a "must not get worse" line gets worse. Python: "unreachable" is only a candidate (Django loads modules by
dotted string), so it never fails.

  python3 refactor_score.py <BASE> <HEAD> [--repo DIR] [--tsv FILE] [--only REGEX] [--json] [--list N] [--selftest] [--proposal FILE.md]
                            [--html OUT.html] [--prev PREV.json] [--map-out FILE.json] [--label L] [--prev-label L] [--title T]

--html writes a score page (tabs: what changed, only with --prev; scores; file table; graph) and saves HEAD's file map next to it (OUT.json, or --map-out).
--prev takes a map json saved by an earlier run (or any older map in the same shape) and adds the version comparison; the earlier files are never touched.
Details: refactor_diff.py.
Always lists HEAD files over the split line (the size limit, or SPLIT_LINE_DEFAULT tokens without one): splitting them is the
default. A file that newly crosses the line at HEAD fails (exit 1). Files already over it end the output with a WARN line
unless --proposal FILE is given; --proposal fails (exit 1) when an over-line file is not named in that review/plan file
(full path or its last two parts). Needs tiktoken unless the repo sets another token mode; without it the list is skipped with a WARN.

Per-repo settings (entry files, source root, size limit, how tokens are counted, language, grouping) are in
refactor-targets.tsv, keyed by a string found in the repo's origin url or folder name. Worktrees are made next to the repo
and removed afterwards. Nothing is installed.
"""
import argparse, json, os, re, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "refactor_check"))
from rc_common import (fast_cfg, auto_target, sh, load_target, detect_lang, require_sources, worktree, make_tmp, cleanup, tracked, file_tokens, split_list, TS_TEST, PY_TEST)  # noqa: E402
from py_tools import Tree, analyze  # noqa: E402

HERE = Path(__file__).resolve().parent / "refactor_check"
SPLIT_LINE_DEFAULT = 10000  # 크기 한도가 없는 레포의 분리 선(팀 리팩터링 규칙 — 회사 설정 파일이 가리킴). 한도가 있으면 한도가 선이다
# 검토 선(refactor-targets.tsv review_tokens): 이 선부터 분리 선까지는 "두 가지 일이 섞였나"를 파일마다 판단한다. 판단 줄에는 아래 말 중 하나가 있어야 한다.
JUDGED = re.compile(r"섞|mixed|한 가지|두 가지|one job|single[- ]purpose|two jobs", re.I)
LANG_DEFAULT = "en"  # REFACTOR_LANG=ko prints Korean


def say(ko, en):
    return en if (os.environ.get("REFACTOR_LANG") or LANG_DEFAULT) == "en" else ko


LABEL = {"modularity": say("모듈성 Q", "modularity Q"), "propagation": say("전파 비용 %", "propagation %"), "cycles": say("순환 import", "import cycles"),
         "unreachable": say("닿지 않는 파일", "unreachable files"), "over": say("크기 한도 넘는 파일", "files over the line")}
CANDIDATE = say(" (후보)", " (maybe)")
WIDTH = say(20, 27)


def under(f, src):
    return src in (".", "") or f.startswith(src.rstrip("/") + "/")


def build_ts(wt, target):
    src = target.get("src") or "src"
    files = [f for f in tracked(wt, [".ts", ".tsx"]) if not f.endswith(".d.ts") and under(f, src) and not TS_TEST.search(f)]
    alias = {}
    for pair in split_list(target.get("alias")):
        k, _, v = pair.partition("=")
        alias[k] = v
    cfg = Path(wt).parent / f"graph-cfg-{Path(wt).name}.json"
    cfg.write_text(json.dumps({"files": files, "alias": alias}))
    out = sh(wt, "node", str(HERE / "graph.mjs"), str(cfg))
    gj = json.loads(out)
    edges = {(s, t) for s, t, _ in gj["edges"]}
    return {"nodes": files, "edges": edges, "lazy": {(s, t) for s, t in gj["lazyOnly"]}, "roots": [e for e in split_list(target.get("entries")) if e in set(files)], "extra_roots": set(), "implicit": {}}


def build_py(wt, target):
    src = target.get("src") or "."
    tree = Tree(wt, src, tracked(wt, [".py"]))
    nodes = [f for f in tree.files if not PY_TEST.search(f)]
    ns = set(nodes)
    edges, _, strrefs = analyze(tree)
    edges = {(s, t) for s, t in edges if s in ns and t in ns and s != t}
    prefix = "" if src == "." else src.strip("/") + "/"
    roots = [e for e in split_list(target.get("entries")) if e in ns]
    extra = set()
    if target.get("root_re"):
        rx = re.compile(target["root_re"])
        extra |= {f for f in nodes if rx.search(f)}
    for f, ms in strrefs.items():
        if f in ns:
            extra |= {m for m in ms if m in ns}
    # importing a.b.c also runs a/__init__.py and a/b/__init__.py: they count as reached, but are not graph edges (that would invent cycles)
    implicit = {}
    for f in nodes:
        parts = tree.mod_of[f].split(".")[:-1]
        implicit[f] = [tree.path_of[".".join(parts[:k])] for k in range(1, len(parts) + 1) if tree.path_of.get(".".join(parts[:k])) in ns]
    return {"nodes": nodes, "edges": edges, "roots": roots, "extra_roots": extra, "implicit": implicit}


def scc(nodes, adj):
    """Tarjan, iterative. Returns components in reverse topological order (sinks first)."""
    index, low, on, st, comps, idx = {}, {}, set(), [], [], [0]
    for root in nodes:
        if root in index:
            continue
        work = [(root, iter(adj[root]))]
        index[root] = low[root] = idx[0]; idx[0] += 1; st.append(root); on.add(root)
        while work:
            v, it = work[-1]
            for w in it:
                if w not in index:
                    index[w] = low[w] = idx[0]; idx[0] += 1; st.append(w); on.add(w)
                    work.append((w, iter(adj[w])))
                    break
                elif w in on:
                    low[v] = min(low[v], index[w])
            else:
                work.pop()
                if work:
                    low[work[-1][0]] = min(low[work[-1][0]], low[v])
                if low[v] == index[v]:
                    c = []
                    while True:
                        w = st.pop(); on.discard(w); c.append(w)
                        if w == v:
                            break
                    comps.append(c)
    return comps


def group_of(g, nodes, adj):
    spec = g or "dir:2"
    kind, _, arg = spec.partition(":")
    if kind == "owners":
        screens = sorted(adj.get(arg, []))
        owners = {n: [] for n in nodes}
        for s in screens:
            seen, stack = {s}, [s]
            while stack:
                v = stack.pop()
                for w in adj[v]:
                    if w not in seen:
                        seen.add(w); stack.append(w)
            for n in seen:
                owners[n].append(Path(s).name)
        return {n: ("unowned" if not o else "+".join(sorted(o)) if len(o) <= 2 else "shared") for n, o in owners.items()}
    depth = int(arg or 2)
    return {n: "/".join(n.split("/")[:-1][:depth]) or "." for n in nodes}


def review_floor(target, tokens_limit):
    """검토 선과 분리 선 중 낮은 쪽: 이보다 큰 파일을 모은다(분리 선 넘는 것 + 검토 선 구간)."""
    line = tokens_limit or SPLIT_LINE_DEFAULT
    rt = int(target["review_tokens"]) if target.get("review_tokens") else None
    return min(rt, line) if rt else line


def measure(g, target, tokens_limit, only=None, want_map=False, split=False):
    nodes = sorted(g["nodes"])
    adj = {n: [] for n in nodes}
    for s, t in sorted(g["edges"]):
        adj[s].append(t)
    # reachability always runs on the whole graph; --only then narrows what is counted
    seeds = list(g["roots"]) + sorted(g["extra_roots"])
    unreachable = None
    if seeds:
        seen, stack = set(seeds), list(seeds)
        while stack:
            v = stack.pop()
            for w in adj[v] + g["implicit"].get(v, []):
                if w not in seen:
                    seen.add(w); stack.append(w)
        unreachable = sorted(set(nodes) - seen)
    grp_all = group_of(target.get("group_by"), nodes, adj)
    if only:
        keep = {n for n in nodes if only.search(n)}
        nodes = sorted(keep)
        g = dict(g, edges={(s, t) for s, t in g["edges"] if s in keep and t in keep})
        adj = {n: [t for t in adj[n] if t in keep] for n in nodes}
        unreachable = None if unreachable is None else [n for n in unreachable if n in keep]
    m = len(g["edges"])
    # modularity Q: edges inside a group minus what chance gives
    grp = grp_all
    inside = sum(1 for s, t in g["edges"] if grp[s] == grp[t])
    deg = {}
    for s, t in g["edges"]:
        deg[grp[s]] = deg.get(grp[s], 0) + 1; deg[grp[t]] = deg.get(grp[t], 0) + 1
    q = (inside / m - sum((d / (2 * m)) ** 2 for d in deg.values())) if m else 0.0
    # cycles and propagation cost over the condensation (sinks first), bitsets as ints
    comps = scc(nodes, adj)
    comp_of = {v: i for i, c in enumerate(comps) for v in c}
    bit = {n: 1 << i for i, n in enumerate(nodes)}
    memb = [sum(bit[v] for v in c) for c in comps]
    desc = [0] * len(comps)
    for i, c in enumerate(comps):
        acc = memb[i] if len(c) > 1 else 0
        for v in c:
            for w in adj[v]:
                j = comp_of[w]
                if j != i:
                    acc |= desc[j] | memb[j]
        desc[i] = acc
    total = sum(bin(desc[comp_of[n]]).count("1") for n in nodes)
    pc = total / (len(nodes) ** 2) * 100 if nodes else 0.0
    # cycles ignore lazy-only import() edges (not a load-time cycle); propagation cost above keeps them
    lazy = g.get("lazy") or set()
    sadj = {n: [t for t in adj[n] if (n, t) not in lazy] for n in nodes}
    scomps = scc(nodes, sadj) if lazy else comps
    cycles = sorted(sorted(c) for c in scomps if len(c) > 1)
    inner = [set(c) for c in cycles]
    lazy_cycles = sum(1 for c in comps if len(c) > 1 and not any(i <= set(c) for i in inner))
    over, tok, lines = None, {}, {}
    counted = bool(tokens_limit or want_map or split)  # split=False (push hook via refactor_fast) keeps the old cost
    if split and not (tokens_limit or want_map) and (target.get("token_mode") or "tiktoken") == "tiktoken":
        try:
            import tiktoken  # noqa: F401
        except ImportError:  # 근사로 세면 목록이 틀린다(Python은 1.3배쯤 부풂) — 목록을 건너뛰고 알린다
            counted = False
    if counted:
        wt = g["wt"]
        for n in nodes:
            tok[n] = file_tokens(wt / n, target.get("token_mode"))
            if want_map:
                lines[n] = (wt / n).read_text(errors="ignore").count("\n") + 1
    if tokens_limit:
        over = sorted(n for n in nodes if tok[n] > tokens_limit)
    res = {"files": len(nodes), "edges": m, "modularity": round(q, 2), "propagation": round(pc, 1), "cycles": len(cycles), "cycle_files": cycles, "lazy_cycles": lazy_cycles,
            "unreachable": None if unreachable is None else len(unreachable), "unreachable_files": unreachable or [],
            "over": None if over is None else len(over), "over_files": over or [],
            "split_files": None if not (split and counted) else sorted(((n, tok[n]) for n in nodes if tok[n] > review_floor(target, tokens_limit)), key=lambda x: -x[1])}
    if want_map:  # refactor_diff.py가 읽는 파일 지도(판끼리 비교용). 값은 위 점수와 같은 것
        res["_map"] = {"nodes": [{"id": n, "name": Path(n).name, "tokens": tok[n], "lines": lines[n], "group": grp_all[n],
                                  "status": "over" if tokens_limit and tok[n] > tokens_limit else "near" if tokens_limit and tok[n] > tokens_limit * 0.8 else "ok"} for n in nodes],
                       "edges": [{"s": s_, "t": t_, "type": 0} for s_, t_ in sorted(g["edges"])],
                       "system": {"modularity": res["modularity"], "propagationCost": res["propagation"], "cycles": res["cycles"], "dead": res["unreachable"],
                                  "over": res["over"], "edges": m}}
    return res


def new_cycles(b, h):
    """Cycles at HEAD that were not already inside one cycle at BASE (a new loop, or a loop that grew) - even when the count is the same."""
    base_sets = [set(c) for c in b["cycle_files"]]
    return [c for c in h["cycle_files"] if not any(set(c) <= bs for bs in base_sets)]


def modularity_tolerance():
    return float(fast_cfg().get("modularity_tolerance", "0.02"))


def compare(b, h, lang):
    """[(key, base, head, worse:bool, rule text)] for the five §7 lines."""
    tol = modularity_tolerance()
    def row(k, rule, worse_if, cand=False):
        bv, hv = b[k], h[k]
        if bv is None or hv is None:
            return (k, bv, hv, False, rule + say(" (설정에 없어 못 잼)", " (not measured: no setting for it)"))
        return (k, bv, hv, worse_if(bv, hv) and not cand, rule + (say(" (후보라 실패로 치지 않음)", " (a candidate only, never a failure)") if cand else ""))
    return [row("modularity", say(f"0.30 이상, 전보다 {tol:g} 넘게 안 내려감", f"0.30 or more; must not drop by more than {tol:g}"), lambda x, y: y < x - tol - 1e-9),
            row("propagation", say("10% 이하, 전보다 안 늘어남", "10% or less; must not grow"), lambda x, y: y > x),
            row("cycles", say("0, 전보다 안 늘어남, 새 순환 고리 없음", "0; must not grow, no new cycle"), lambda x, y: y > x or bool(new_cycles(b, h))),
            row("unreachable", say("0, 전보다 안 늘어남", "0; must not grow"), lambda x, y: y > x, cand=(lang == "py")),
            row("over", say("전보다 안 늘어남", "must not grow") + ("" if b.get("has_limit", True) else say(f" (한도 줄 없음: 기본 {SPLIT_LINE_DEFAULT:,}토큰)", f" (no limit set: default {SPLIT_LINE_DEFAULT:,} tokens)")), lambda x, y: y > x)]


def fmt(v, k):
    if v is None: return "-"
    return f"{v:.2f}" if k == "modularity" else f"{v:.1f}" if k == "propagation" else str(v)


def delta(bv, hv, k):
    if bv is None or hv is None: return ""
    d = hv - bv
    return "0" if d == 0 else (f"{d:+.2f}" if k == "modularity" else f"{d:+.1f}" if k == "propagation" else f"{d:+d}")


def more(items, n):
    rest = len(items) - n
    return say(f" ... 외 {rest}개(--list N으로 늘림)", f" ... and {rest} more (--list N shows more)") if rest > 0 else ""


def score(repo, base, head, target, lang, list_n=8, only=None, want_map=False, proposal=None):
    tmp = make_tmp(repo)
    try:
        limit = int(target["limit_tokens"]) if target.get("limit_tokens") else None
        measured = {}
        for rev in dict.fromkeys((base, head)):
            wt = worktree(repo, rev, tmp, link_node_modules=(lang == "ts"), link_venv=False)
            g = build_ts(wt, target) if lang == "ts" else build_py(wt, target)
            g["wt"] = wt
            measured[rev] = measure(g, target, limit, only, want_map, split=True)
    finally:
        cleanup(repo, tmp)
    b = measured[base].copy()
    h = measured[head].copy()
    b["has_limit"] = h["has_limit"] = bool(limit)
    if not limit:  # 한도 줄이 없으면 분리 선 기본값으로 센다 — 아래 분리 선 줄과 같은 숫자
        for d in (b, h):
            if d["split_files"] is not None:
                d["over_files"] = [n for n, t in d["split_files"] if t > SPLIT_LINE_DEFAULT]
                d["over"] = len(d["over_files"])
    rows = compare(b, h, lang)
    lines = [f"refactor_score {base[:8]}..{head[:8]} ({lang}, files {b['files']} -> {h['files']}, import edges {b['edges']} -> {h['edges']}; entries: {target.get('entries') or 'none set'}; groups: {target.get('group_by') or 'dir:2'}{'; only ' + only.pattern if only else ''}){say(' (자동 설정)', ' (automatic settings)') if target.get('auto') else ''}",
             f"{say('점수', 'score'):<{WIDTH}}{'BASE':>8}{'HEAD':>8}{say('변화', 'change'):>8}   {say('기준', 'rule')}"]
    for k, bv, hv, worse, rule in rows:
        lines.append(f"{LABEL[k] + (CANDIDATE if k == 'unreachable' and lang == 'py' else ''):<{WIDTH}}{fmt(bv, k):>8}{fmt(hv, k):>8}{delta(bv, hv, k):>8}   {'FAIL ' if worse else ''}{rule}")
    if lang == "ts":
        lines.append(say(f"지연 import 고리 {h['lazy_cycles']}개(제외) — BASE {b['lazy_cycles']}개. React.lazy·import()로만 이어진 고리는 순환 import 줄에서 뺐다",
                         f"lazy import cycles: {h['lazy_cycles']} (BASE {b['lazy_cycles']}), not counted above: loops closed only by React.lazy or import()"))
    out_of_rule = []
    if h["modularity"] < 0.30: out_of_rule.append(f"{LABEL['modularity']} {h['modularity']} < 0.30")
    if h["propagation"] > 10: out_of_rule.append(say(f"전파 비용 {h['propagation']}% > 10%", f"propagation {h['propagation']}% > 10%"))
    if h["cycles"] > 0: out_of_rule.append(say(f"순환 {h['cycles']}개 > 0", f"import cycles {h['cycles']} > 0"))
    if h["unreachable"]: out_of_rule.append(say(f"닿지 않는 파일 {h['unreachable']}개 > 0", f"unreachable files {h['unreachable']} > 0") + (CANDIDATE if lang == "py" else ""))
    if out_of_rule:
        lines.append(say("note 절대 기준 밖(전보다 나빠진 것은 아님): ", "note outside the target values (not worse than before): ") + " · ".join(out_of_rule))
    for c in new_cycles(b, h):
        lines.append(say(f"detail 새 순환 {len(c)}파일: ", f"detail new cycle, {len(c)} files: ") + " <-> ".join(c[:list_n]) + more(c, list_n))
    new_unr = sorted(set(h["unreachable_files"]) - set(b["unreachable_files"]))
    if new_unr:
        lines.append(say(f"detail 새로 닿지 않게 된{'(후보)' if lang == 'py' else ''} 파일 {len(new_unr)}개: ", f"detail newly unreachable{CANDIDATE if lang == 'py' else ''}, {len(new_unr)} files: ") + ", ".join(new_unr[:list_n]) + more(new_unr, list_n))
    new_over = sorted(set(h["over_files"]) - set(b["over_files"]))
    if new_over:
        lines.append(say(f"detail 새로 한도를 넘은 파일 {len(new_over)}개: ", f"detail newly over the line, {len(new_over)} files: ") + ", ".join(new_over))
    line = limit or SPLIT_LINE_DEFAULT
    review = int(target["review_tokens"]) if target.get("review_tokens") and int(target["review_tokens"]) < line else None
    split_all = h["split_files"]
    split = None if split_all is None else [(n, t) for n, t in split_all if t > line]
    band = [] if split_all is None else [(n, t) for n, t in split_all if review and review < t <= line]
    missing, warn, warns = [], None, []
    if split is None:
        lines.append(say("분리 선 목록 건너뜀: 이 python에 tiktoken이 없다 — tiktoken이 있는 python으로 다시 돌린다", "split-line list skipped: this python has no tiktoken. Run again with one that has it"))
        warn = say("WARN 분리 선을 넘는 파일을 세지 못함(tiktoken 없음) — 큰 파일 판단은 확인되지 않았다", "WARN files over the split line were not counted (no tiktoken), so large files are unchecked")
        if proposal is not None:
            missing = [say("(tiktoken 없음)", "(no tiktoken)")]
            lines.append(say("FAIL --proposal을 확인하지 못함(tiktoken 없음)", "FAIL --proposal could not be checked (no tiktoken)"))
    else:
        lines.append(say(f"분리 선 {line:,}토큰{'(크기 한도)' if limit else '(한도 없음, 기본값)'} 넘는 파일 {len(split)}개 — 기본은 나누기, 두려면 심각한 이유와 다시 열 조건",
                         f"files over the split line of {line:,} tokens ({'the size limit' if limit else 'default, no limit set'}): {len(split)}. Default is to split; to keep one, give a serious reason and a reopen condition")
                     + (": " + ", ".join(f"{n} {t:,}" for n, t in split) if split else ""))
    crossed = []
    if split is not None and b["split_files"] is not None:
        before = {n for n, t in b["split_files"] if t > line}
        crossed = [n for n, _ in split if n not in before]
        if crossed and base != head:
            lines.append(say(f"FAIL 새로 분리 선을 넘은 파일 {len(crossed)}개: ", f"FAIL newly over the split line, {len(crossed)} files: ") + ", ".join(crossed))
        else:
            crossed = []
    if proposal is None and split:
        warn = say(f"WARN 분리 선 넘는 파일 {len(split)}개 — 파일마다 판단(나누기 안 또는 둘 이유+다시 열 조건)이 있는지 확인 안 함: --proposal <검토 파일>",
                   f"WARN {len(split)} files over the split line; not checked whether each has a verdict: --proposal <review file>")
    if proposal is not None and split is not None:
        # 경로 전체 또는 끝 두 칸(pkg/views.py)으로 찾는다 — 파일 이름만으로는 같은 이름(views.py)이 겹친다
        missing = [n for n, _ in split if n not in proposal and "/".join(n.split("/")[-2:]) not in proposal]
        lines.append((say(f"FAIL 제안서에 판단이 없는 분리 선 초과 파일 {len(missing)}개: ", f"FAIL over the split line but not named in the proposal, {len(missing)} files: ") + ", ".join(missing)) if missing else say("PASS 분리 선 넘는 파일 이름이 모두 제안서에 나옴 — 이름만 본 것이다. 판정·이유·다시 열 조건은 줄마다 직접 확인", "PASS the proposal names every file over the split line. Names only: read each row for the verdict, reason and reopen condition"))
    if band:
        lines.append(say(f"검토 선 {review:,}토큰 넘고 분리 선 {line:,} 이하 파일 {len(band)}개 — 파일마다 \"한 파일에 두 가지 일이 섞였나\" 판단 한 줄(섞인 것만 나누기)",
                         f"files over the review line of {review:,} and up to {line:,} tokens: {len(band)}. One line each: one job or mixed (split only the mixed ones)")
                     + ": " + ", ".join(f"{n} {t:,}" for n, t in band))
        if proposal is None:
            warns.append(say(f"WARN 검토 선 구간 파일 {len(band)}개 — 섞임 여부 판단이 있는지 확인 안 함: --proposal <검토 파일>",
                             f"WARN {len(band)} files between the lines; not checked whether each is judged one job or mixed: --proposal <review file>"))
        else:
            nomiss = [n for n, _ in band if not any((n in ln or "/".join(n.split("/")[-2:]) in ln) and JUDGED.search(ln) for ln in proposal.splitlines())]
            missing += nomiss
            lines.append((say(f"FAIL 제안서에 섞임 판단 줄이 없는 검토 선 구간 파일 {len(nomiss)}개: ", f"FAIL no 'one job' or 'mixed' line in the proposal for {len(nomiss)} files between the lines: ") + ", ".join(nomiss)) if nomiss else say("PASS 검토 선 구간 파일마다 제안서에 섞임 판단 줄이 있음", "PASS the proposal judges every file between the lines"))
    fails = [r for r in rows if r[3]]
    lines.append(("FAIL " + ", ".join(LABEL[r[0]] for r in fails) + say(" 이(가) 전보다 나빠졌다", ": worse than before")) if fails else say("PASS 전보다 나빠진 줄 없음", "PASS no score got worse"))
    for w in ([warn] if warn else []) + warns:
        lines.append(w)  # 맨 끝 줄: PASS 뒤에 묻히지 않게
    return (1 if fails or missing or crossed else 0), lines, {"base": b, "head": h}


def write_outputs(a, repo, base, head, lang, data, maps, lines):
    """HEAD 파일 지도 json 저장 + (--html이면) 판 비교가 들어간 점수 HTML. 숫자는 전부 데이터에서 온다."""
    import refactor_diff as rd
    cur = maps["head"]
    label = a.label or head[:8]
    prev = json.load(open(a.prev)) if a.prev else None
    pl = (a.prev_label or (prev.get("meta") or {}).get("label") or Path(a.prev).stem) if prev else None
    cur["meta"] = {"label": label, "base": base, "head": head, "repo": Path(repo).name}
    cur["versions"] = (rd.versions_of(prev, pl) if prev else []) + [rd.summary(cur, label)]
    map_out = a.map_out or (str(Path(a.html).with_suffix(".json")) if a.html else None)
    if map_out:
        Path(map_out).write_text(json.dumps(cur, ensure_ascii=False))
        print(f"map {map_out}")
    if not a.html:
        return
    b, h = data["base"], data["head"]
    rows = []
    for k, bv, hv, worse, rule in compare(b, h, lang):
        rows.append({"key": k, "label": LABEL[k] + (CANDIDATE if k == "unreachable" and lang == "py" else ""), "baseText": fmt(bv, k), "headText": fmt(hv, k),
                     "deltaText": delta(bv, hv, k), "worse": worse, "rule": rule})
    notes = [ln.split(" ", 1)[1] for ln in lines if ln.startswith(("note ", "detail "))]
    page = rd.diff_maps(prev, cur, pl, label) if prev else dict(cur)
    page["score"] = {"baseLabel": "BASE " + base[:8], "headLabel": "HEAD " + head[:8], "lang": lang, "rows": rows, "notes": notes,
                     "baseFiles": b["files"], "headFiles": h["files"], "baseEdges": b["edges"], "headEdges": h["edges"]}
    if prev:
        print(rd.counts_line(page))
    print("html", rd.render(page, a.html, a.title or f"코드 구조 점수 — {Path(repo).name}"))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("base", nargs="?"); ap.add_argument("head", nargs="?")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--tsv", default=None)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--only", default=None, help="regex on file paths: count only these files (graph and reachability stay whole)")
    ap.add_argument("--list", type=int, default=8)
    ap.add_argument("--proposal", default=None, help="review or plan file: every HEAD file over the split line must be named in it (else exit 1)")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--html", default=None, help="write a score page here (also saves the HEAD file map as .json next to it); the page is in Korean")
    ap.add_argument("--prev", default=None, help="file map json of an earlier run: adds a comparison tab to the page")
    ap.add_argument("--map-out", default=None, help="write the HEAD file map here: every file with its tokens and lines (also the next run's --prev)")
    ap.add_argument("--label", default=None, help="name of this run (default: first 8 characters of HEAD)")
    ap.add_argument("--prev-label", default=None, help="name of the earlier run (default: the json file name)")
    ap.add_argument("--title", default=None)
    a = ap.parse_args(argv)
    if a.selftest:
        import selftest
        sys.exit(selftest.main())
    if not (a.base and a.head):
        ap.error("BASE and HEAD are required")
    repo = sh(a.repo, "git", "rev-parse", "--show-toplevel").strip()
    base, head = (sh(repo, "git", "rev-parse", r).strip() for r in (a.base, a.head))
    require_sources(repo, head)
    target = load_target(repo, a.tsv) or auto_target(repo, base)  # tsv에 줄이 없으면 파일에서 자동 설정(출력에 표시)
    lang = detect_lang(repo, head, target)
    want_map = bool(a.html or a.map_out or a.prev)
    proposal = Path(a.proposal).read_text() if a.proposal else None
    code, lines, data = score(repo, base, head, target, lang, a.list, re.compile(a.only) if a.only else None, want_map, proposal)
    maps = {k: d.pop("_map", None) for k, d in data.items()}
    print("\n".join(lines))
    if want_map:
        write_outputs(a, repo, base, head, lang, data, maps, lines)
    if a.json:
        for d in data.values():
            for k in ("cycle_files", "unreachable_files", "over_files", "split_files"):
                d[k] = (d[k] or [])[:50]
        print(json.dumps(data, ensure_ascii=False))
    sys.exit(code)


if __name__ == "__main__":
    main()
