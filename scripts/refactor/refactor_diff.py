#!/usr/bin/env python3
"""두 판(PREV, CUR)의 파일 지도(map json)를 하나로 합치고, 구조 점수 HTML을 만든다. 어느 레포에도 쓴다(레포·파일 이름은 코드에 없음).

map json = {nodes:[{id,name,tokens,lines,group,status}], edges:[{s,t}], system:{modularity,propagationCost,cycles,dead,over,edges}, meta, versions}
  refactor_score.py --html/--map-out 이 이것을 쓴다. 같은 모양의 옛 지도 json도 그대로 읽는다.

  python3 refactor_diff.py PREV.json CUR.json OUT.html [--prev-label L] [--cur-label L] [--title T] [--diff-json OUT.json]

합친 결과 = CUR 그대로 + 다음 덧붙임 (diff_maps.py 규칙 그대로 옮김, 확장자 제한만 일반화).
  nodes[].diff   : 'added' | 'changed' | 'same' | 'removed'(PREV에만 있던 "유령" 노드, nodes 끝에 붙음)
  nodes[].prevTokens : changed·removed 에만
  edges[].diff   : 'added'(CUR에만) | 'same' | 'removed'(PREV에만, 유령 노드에 닿은 것) | 'split'(나뉜 출처 연결)
  diff           : 요약(라벨·개수·id 목록·나뉨 출처·판별 숫자 versions)
나뉨 규칙: 바뀐 파일의 토큰이 30% 넘게(또는 500토큰 넘게) 줄면 "나뉜 파일"이고, 그 파일이 import하는 새 파일(import)과 같은 폴더에서 이름이 이어지는 새 파일(name)에 선을 긋는다.
           이미 import로 출처가 잡힌 새 파일에는 이름만 보고 잇지 않는다(헛선 방지). 나뉘어 나온 새 파일이 부르는 새 파일도 그 출처에 잇는다(via).
"""
import argparse
import json
import os
import sys
from pathlib import Path

SHRINK = 0.30  # 토큰이 30% 넘게 줄면 "나뉜 파일"
SHRINK_ABS = 500  # 아주 큰 파일은 비율이 작아도 500토큰 넘게 줄면 나뉜 파일
TEMPLATE = Path(__file__).resolve().parent / "refactor_score_template.html"


def stem(path):
    return os.path.splitext(os.path.basename(path))[0]


def summary(m, label):
    """한 판의 판별 숫자. system에 없는 값은 노드에서 센다(없으면 None)."""
    s = m.get("system", {}) or {}
    nodes = m.get("nodes", [])
    cyc = s.get("cycles")
    if cyc is None and isinstance(m.get("cycles"), list):
        cyc = len(m["cycles"])
    over = s.get("over")
    if over is None and any(n.get("status") for n in nodes):
        over = sum(1 for n in nodes if n.get("status") == "over")
    return {"label": label, "files": len(nodes), "edges": len(m.get("edges", [])), "tokens": sum(n.get("tokens", 0) for n in nodes),
            "modularity": s.get("modularity"), "propagation": s.get("propagationCost"), "cycles": cyc, "dead": s.get("dead"), "over": over}


def versions_of(m, label):
    """지금까지의 판별 숫자 목록(앞선 판들 + 이 판). 앞선 판 기록이 없으면 이 판 하나."""
    prior = list(m.get("versions") or [])
    if prior and prior[-1].get("label") == label:
        prior = prior[:-1]
    return prior + [summary(m, label)]


def diff_maps(prev, cur, prev_label="이전 판", cur_label="이번 판"):
    pn = {n["id"]: n for n in prev["nodes"]}
    cn = {n["id"]: n for n in cur["nodes"]}
    out = json.loads(json.dumps(cur))  # deep copy; base = CUR
    for n in out["nodes"]:
        n.setdefault("tokens", 0)
    removed, added, changed = [], [], []
    for n in out["nodes"]:
        p = pn.get(n["id"])
        if p is None:
            n["diff"] = "added"
            added.append(n["id"])
        elif p.get("tokens", 0) != n["tokens"]:
            n["diff"] = "changed"
            n["prevTokens"] = p.get("tokens", 0)
            changed.append(n["id"])
        else:
            n["diff"] = "same"
    for pid, p in pn.items():  # 유령 노드: PREV에만 있던 것
        if pid not in cn:
            g = json.loads(json.dumps(p))
            g.setdefault("tokens", 0)
            g["diff"] = "removed"
            g["prevTokens"] = g["tokens"]
            out["nodes"].append(g)
            removed.append(pid)
    ids = {n["id"] for n in out["nodes"]}
    pedges = {(e["s"], e["t"]) for e in prev["edges"]}
    n_added_e = 0
    for e in out["edges"]:
        if (e["s"], e["t"]) in pedges:
            e["diff"] = "same"
        else:
            e["diff"] = "added"
            n_added_e += 1
    rem = set(removed)
    n_rem_e = 0
    for e in prev["edges"]:
        if (e["s"] in rem or e["t"] in rem) and e["s"] in ids and e["t"] in ids:
            out["edges"].append({"s": e["s"], "t": e["t"], "type": e.get("type", 0), "diff": "removed"})
            n_rem_e += 1
    # 나뉨 연결: 30% 넘게 줄어든 changed 노드 -> 새 파일
    shrunk = [i for i in changed if cn[i]["tokens"] < max(pn[i].get("tokens", 0), 1) * (1 - SHRINK)
              or pn[i].get("tokens", 0) - cn[i]["tokens"] >= SHRINK_ABS]
    added_set = set(added)
    links = {}  # (src, new) -> 'import' | 'name'
    for src in shrunk:
        for e in cur["edges"]:
            if e["s"] == src and e["t"] in added_set:
                links[(src, e["t"])] = "import"
        st, sdir = stem(src), os.path.dirname(src)
        for nid in added:
            if os.path.dirname(nid) == sdir and stem(nid).startswith(st) and (src, nid) not in links:  # 이름 규칙은 같은 폴더 안에서만
                links[(src, nid)] = "name"
    by_import = {t for (s, t), how in links.items() if how == "import"}
    links = {k: v for k, v in links.items() if not (v == "name" and k[1] in by_import)}
    # 두 단계 아래: 나뉘어 나온 새 파일이 부르는 새 파일도 그 출처에 'via'로 잇는다
    while True:
        src_of = {}
        for (s, t) in links:
            src_of.setdefault(t, s)
        more = {(src_of[e["s"]], e["t"]): "via" for e in cur["edges"]
                if e["s"] in src_of and e["t"] in added_set and e["t"] not in src_of}
        if not more:
            break
        links.update(more)
    for (s, t), how in links.items():
        out["edges"].append({"s": s, "t": t, "type": 0, "diff": "split", "via": how})

    def common(x, y):
        n = 0
        while n < min(len(x), len(y)) and x[n] == y[n]:
            n += 1
        return n

    origin = {}  # 새 파일마다 "주 출처" 하나: 이름이 더 길게 겹치는 것 > 더 크게 줄어든 것
    for nid in added:
        cands = [s for (s, t) in links if t == nid]
        if cands:
            cands.sort(key=lambda s: (-common(stem(s), stem(nid)), cn[s]["tokens"] / max(pn[s].get("tokens", 0), 1)))
            origin[nid] = cands[0]
    out["diff"] = {
        "prevLabel": prev_label, "curLabel": cur_label,
        "counts": {"removed": len(removed), "added": len(added), "changed": len(changed), "same": len(cn) - len(added) - len(changed),
                   "shrunk": len(shrunk), "splitLinks": len(links), "removedEdges": n_rem_e, "addedEdges": n_added_e,
                   "prevFiles": len(pn), "curFiles": len(cn), "prevEdges": len(prev["edges"]), "curEdges": len(cur["edges"])},
        "removed": removed, "added": added, "changed": changed, "shrunk": shrunk, "origin": origin,
        "splits": [{"s": s, "t": t, "via": how} for (s, t), how in sorted(links.items())],
        "versions": versions_of(prev, prev_label) + [summary(cur, cur_label)],
    }
    return out


def render(data, out_html, title):
    data = dict(data, title=title)
    html = TEMPLATE.read_text().replace("__TITLE__", title.replace("<", "&lt;")).replace("__DATA__", json.dumps(data, ensure_ascii=False).replace("</", "<\\/"))
    Path(out_html).write_text(html)
    return out_html


def counts_line(d):
    c = d["diff"]["counts"]
    return "removed %d / added %d / changed %d / split links %d (shrunk %d)" % (c["removed"], c["added"], c["changed"], c["splitLinks"], c["shrunk"])


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("prev"); ap.add_argument("cur"); ap.add_argument("out")
    ap.add_argument("--prev-label", default=None); ap.add_argument("--cur-label", default=None)
    ap.add_argument("--title", default="코드 구조 점수")
    ap.add_argument("--diff-json", default=None, help="합친 json도 이 파일에 쓴다")
    a = ap.parse_args(argv)
    prev, cur = json.load(open(a.prev)), json.load(open(a.cur))
    pl = a.prev_label or (prev.get("meta") or {}).get("label") or Path(a.prev).stem
    cl = a.cur_label or (cur.get("meta") or {}).get("label") or Path(a.cur).stem
    d = diff_maps(prev, cur, pl, cl)
    if a.diff_json:
        json.dump(d, open(a.diff_json, "w"), ensure_ascii=False)
    print(counts_line(d))
    print("wrote", render(d, a.out, a.title))


if __name__ == "__main__":
    main()
