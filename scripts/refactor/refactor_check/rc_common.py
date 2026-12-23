"""Shared helpers for refactor_check.py, refactor_check_py.py and refactor_score.py.

Per-repo settings come from refactor-targets.tsv in the settings folder (see refactor-targets.example.tsv for the columns). Nothing about a
specific repo is written in code.

Where the settings live (nothing is written in code):
  REFACTOR_CONFIG_DIR, else the `{refactor_config}` cell of ~/.config/toolbox/company/refactor.md (file REFACTOR_SETTINGS overrides that path),
  holds refactor-targets.tsv (per repo) and refactor-fast.tsv (keys that override the defaults in refactor-fast.tsv next to this tool).
  Without any of them every repo gets the automatic settings and the default thresholds.
"""
import glob, json, os, re, shutil, signal, subprocess, sys, tempfile, time
from pathlib import Path

TOOLS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOLS.parent))  # scripts/ : toolbox_paths
import toolbox_paths  # noqa: E402
COLS = ["match", "lang", "src", "entries", "alias", "limit_tokens", "token_mode", "group_by", "root_re", "mypy", "env_file", "front_doors", "review_tokens", "note"]
TS_TEST = re.compile(r"(\.test\.|\.spec\.)tsx?$|(^|/)__(tests|fixtures|mocks)__/")
PY_TEST = re.compile(r"(^|/)(test_[^/]*|[^/]*_test|conftest)\.py$|(^|/)(tests?|tests_v\d+)/")
PY_SKIP = re.compile(r"(^|/)(\.venv|venv|node_modules|__pycache__|site-packages)/")


def company_cells():
    """{cell: value} from the `- {cell}: `value`` lines of the settings file; `{root}` is the record root. {} when the file is missing."""
    path = Path(os.environ.get("REFACTOR_SETTINGS") or Path.home() / ".config/toolbox/company/refactor.md")
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    root = str(toolbox_paths.work_root())
    out = {}
    for m in re.finditer(r"^- \{(\w+)\}:\s*(.*)$", text, re.M):
        raw = m.group(2).strip()
        tick = re.match(r"`([^`]*)`", raw)
        out[m.group(1)] = (tick.group(1) if tick else raw.split(" — ")[0].strip()).replace("{root}", root)
    return out


def config_dir():
    """Folder with refactor-targets.tsv and refactor-fast.tsv (see the module doc), or None."""
    v = os.environ.get("REFACTOR_CONFIG_DIR") or company_cells().get("refactor_config")
    return Path(v).expanduser() if v else None


def cache_dir():
    """BASE-result cache of refactor_fast.py: REFACTOR_FAST_CACHE, else the `{refactor_cache}` cell, else ~/.cache/refactor-fast-cache."""
    v = os.environ.get("REFACTOR_FAST_CACHE") or company_cells().get("refactor_cache")
    return Path(v).expanduser() if v else Path.home() / ".cache" / "refactor-fast-cache"


def targets_tsv():
    if os.environ.get("REFACTOR_TARGETS_TSV"):
        return Path(os.environ["REFACTOR_TARGETS_TSV"])
    d = config_dir()
    return d / "refactor-targets.tsv" if d else TOOLS / "refactor-targets.example.tsv"  # the example has no repo row of its own


def _kv_lines(path):
    out = {}
    try:
        for ln in Path(path).read_text(encoding="utf-8").splitlines():
            if ln.strip() and not ln.startswith("#"):
                k, _, rest = ln.partition("\t")
                out[k.strip()] = rest.split("\t")[0].strip()
    except OSError:
        pass
    return out


def fast_cfg():
    """`키<탭>값<탭>뜻` 줄들(앞 칸 둘): 이 도구 옆의 refactor-fast.tsv(기본값) 위에 설정 폴더의 refactor-fast.tsv가 덮어쓴다. 없는 키는 호출한 쪽이 기본값을 쓴다."""
    cfg = _kv_lines(TOOLS / "refactor-fast.tsv")
    d = config_dir()
    if d:
        cfg.update(_kv_lines(d / "refactor-fast.tsv"))
    return cfg


def sh(cwd, *cmd, check=True, env=None):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, env=env)
    if check and r.returncode != 0:
        if "MODULE_NOT_FOUND" in r.stderr and "typescript" in r.stderr:
            sys.exit("no `typescript` package found: install the repository's packages first (for example `npm install`), then run again")
        sys.exit(f"failed: {' '.join(cmd)}\n{r.stderr[-800:]}")
    return r.stdout


def repo_ids(repo):
    """Strings a tsv `match` may hit: origin url and folder name (lower case)."""
    url = sh(repo, "git", "remote", "get-url", "origin", check=False).strip()
    return f"{url} {Path(repo).name}".lower()


def load_target(repo, tsv=None):
    """Row of the settings folder's refactor-targets.tsv whose match is in the repo's origin/folder name, as a dict ('-' and '' become None). Else {}."""
    path = Path(tsv) if tsv else targets_tsv()
    ids = repo_ids(repo)
    if not path.exists():
        return {}
    for line in path.read_text().splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        cells = line.split("\t") + [""] * len(COLS)
        row = {c: (cells[i].strip() or None) for i, c in enumerate(COLS)}
        row = {k: (None if v == "-" else v) for k, v in row.items()}
        if row["match"] and row["match"].lower() in ids:
            return row
    return {}


def repo_slug(repo):
    """`owner/name` (lower case) from the origin url, or None."""
    url = sh(repo, "git", "remote", "get-url", "origin", check=False).strip()
    m = re.search(r"[:/]([^/:]+)/([^/]+?)(?:\.git)?/?$", url)
    return f"{m[1]}/{m[2]}".lower() if m else None


def allowed_org(repo):
    """Only repos of the organizations listed in refactor-fast.tsv `allowed_orgs` are checked (default `*`: every repo that has an origin)."""
    slug = repo_slug(repo)
    orgs = [o.strip().lower() for o in fast_cfg().get("allowed_orgs", "*").split(",") if o.strip()]
    return bool(slug) and ("*" in orgs or slug.split("/")[0] in orgs)


def _git_show(repo, rev, path):
    r = subprocess.run(["git", "-C", str(repo), "show", f"{rev}:{path}"], capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else ""


def _jsonc(text):
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"(^|[^:\"'])//[^\n]*", r"\1", text)
    text = re.sub(r",(\s*[}\]])", r"\1", text)
    try:
        return json.loads(text)
    except ValueError:
        return {}


def auto_target(repo, rev):
    """Default settings for a repo with no row in refactor-targets.tsv, read from the tree at `rev` (no checkout).
    Language: more .ts/.tsx or .py files. Source root: `src` when most files are there, else the repo root. Entry files: the usual places
    (package.json main/module/bin, index.html script, src/main|index|app, manage.py, __main__.py, wsgi/asgi, pyproject scripts).
    No size limit. Result has auto=True; entries None when none were found (the 'unreachable' line is then left out)."""
    files = sh(repo, "git", "ls-tree", "-r", "--name-only", rev, check=False).splitlines()
    skip = re.compile(r"(^|/)(node_modules|\.venv|venv|dist|build|vendor|migrations)/|\.d\.ts$")
    ts = [f for f in files if re.search(r"\.tsx?$", f) and not skip.search(f)]
    py = [f for f in files if f.endswith(".py") and not skip.search(f)]
    lang = "ts" if len(ts) > len(py) else "py"
    mine = ts if lang == "ts" else py
    fileset = set(files)
    in_src = sum(1 for f in mine if f.startswith("src/"))
    src = "src" if mine and in_src >= 0.6 * len(mine) else "."
    entries, alias, root_re = [], [], None
    if lang == "ts":
        pkg = _jsonc(_git_show(repo, rev, "package.json"))
        for key in ("main", "module", "source"):
            v = pkg.get(key)
            if isinstance(v, str):
                entries.append(os.path.normpath(v))
        b = pkg.get("bin")
        entries += [os.path.normpath(x) for x in ([b] if isinstance(b, str) else list((b or {}).values()))]
        for html in [f for f in files if f.endswith("index.html") and not skip.search(f)][:6]:
            for m in re.finditer(r'<script[^>]*src="/?([^"]+)"', _git_show(repo, rev, html)):
                entries.append(os.path.normpath(os.path.join(os.path.dirname(html), m[1])))
        entries += [f for f in ts if re.search(r"(^|/)(src/)?(main|index|app|server|cli)\.tsx?$", f) and f.count("/") <= 3][:30]
        entries = [e for e in dict.fromkeys(entries) if e in fileset and re.search(r"\.tsx?$", e)][:30]
        for cfgname in ("tsconfig.app.json", "tsconfig.json"):
            opts = _jsonc(_git_show(repo, rev, cfgname)).get("compilerOptions", {})
            base = os.path.normpath(opts.get("baseUrl", "."))
            for k, v in (opts.get("paths") or {}).items():
                if k.endswith("/*") and v and str(v[0]).endswith("/*"):
                    alias.append(f"{k[:-1]}={os.path.normpath(os.path.join(base, v[0][:-1]))}/".replace("./", "") if base != "." else f"{k[:-1]}={os.path.normpath(v[0][:-1])}/")
            if alias:
                break
    else:
        for f in files:
            if re.search(r"(^|/)(manage|__main__|wsgi|asgi|main|app)\.py$", f) and f.count("/") <= 3 and not skip.search(f):
                entries.append(f)
        pyproj = _git_show(repo, rev, "pyproject.toml")
        for m in re.finditer(r'=\s*"([\w.]+):[\w.]+"', pyproj.split("[project.scripts]", 1)[1].split("\n[", 1)[0] if "[project.scripts]" in pyproj else ""):
            base = m[1].replace(".", "/")
            pre = "" if src == "." else src + "/"
            for cand in (f"{pre}{base}.py", f"{pre}{base}/__init__.py"):
                if cand in fileset:
                    entries.append(cand)
        entries = list(dict.fromkeys(entries))[:30]
        if "manage.py" in fileset:
            root_re = r"(^|/)(management/commands|migrations)/|(^|/)(apps|admin|tasks|signals|wsgi|asgi)\.py$"
    return {"match": None, "lang": lang, "src": src, "entries": ",".join(entries) or None, "alias": ",".join(alias) or None, "limit_tokens": None,
            "token_mode": "tiktoken", "group_by": "dir:2", "root_re": root_re, "mypy": None, "env_file": None, "note": "자동 설정", "auto": True}


def borrow_typescript(wt):
    """graph.mjs/exports.mjs need a `typescript` with the JS API (lib/typescript.js) next to the worktree. When the clone has no node_modules,
    no typescript, or the native 7.x without that API, give the worktree its own node_modules holding a link to another clone's typescript.
    Only inside the temporary worktree; nothing in the clone changes."""
    wt = Path(wt)
    if (wt / "node_modules" / "typescript" / "lib" / "typescript.js").exists():
        return
    donors = sorted(glob.glob(os.path.expanduser("~/*/node_modules/typescript/lib/typescript.js")), reverse=True)
    if not donors:
        return
    nm = wt / "node_modules"
    if nm.is_symlink():
        nm.unlink()
    nm.mkdir(exist_ok=True)
    link = nm / "typescript"
    if link.is_symlink() or link.exists():
        link.unlink() if link.is_symlink() else shutil.rmtree(link)
    os.symlink(Path(donors[0]).parent.parent, link)


def require_sources(repo, rev):
    """Exit 2 on a repository the tools cannot read, so a PASS over zero files never looks like a result."""
    if not re.search(r"\.(py|tsx?)$", sh(repo, "git", "ls-tree", "-r", "--name-only", rev), re.M):
        sys.stderr.write(f"no Python or TypeScript files at {rev[:8]}: this tool reads only those, so nothing was measured\n")
        sys.exit(2)


def detect_lang(repo, rev, target):
    if target.get("lang"):
        return target["lang"]
    files = sh(repo, "git", "ls-tree", "-r", "--name-only", rev).splitlines()
    ts = sum(1 for f in files if re.search(r"\.tsx?$", f))
    py = sum(1 for f in files if f.endswith(".py"))
    return "ts" if ts > py else "py"


def worktree(repo, rev, tmp, link_node_modules=True, link_venv=True):
    d = Path(tmp) / rev[:12]
    sh(repo, "git", "worktree", "add", "-q", "--detach", str(d), rev)
    for name, flag in (("node_modules", link_node_modules), (".venv", link_venv)):
        src = Path(repo) / name
        if flag and src.exists() and not (d / name).exists():
            os.symlink(src.resolve(), d / name)
    if link_node_modules:
        borrow_typescript(d)
    return d


TMP_NAME = re.compile(r"^refactor-(check|fast|types)-[a-z0-9_]{8}$")  # exactly what make_tmp makes (refactor_fast.py uses the fast/types prefixes)
TMP_ENTRY = re.compile(r"^([0-9a-f]{12}|graph-[a-z]+-[0-9a-f]{12}\.json)$")  # what the tools put in it: worktrees named rev[:12], graph configs
OWN_UNTRACKED = {"node_modules", ".venv", ".mypy_cache_rc"}  # links and caches the tools add inside a worktree
STALE_SEC = 3600


class Stopped(SystemExit):
    """Raised by the SIGTERM/SIGINT handler; a caller that turns SystemExit into a message must let this one through."""


def _stop(signum, frame):
    """SIGTERM/SIGINT (an agent's stop, Ctrl-C): leave through the caller's `finally: cleanup()` and exit 128+signum.
    The exception also makes subprocess.run kill the child it waits on, so no git or tsc keeps writing into the folder being removed."""
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, signal.SIG_IGN)  # a second signal must not cut the cleanup short
    raise Stopped(128 + signum)


def _in_use(path):
    """A process has its cwd, root, executable or an open file under path."""
    p = os.path.realpath(path)
    for proc in Path("/proc").iterdir():
        if not proc.name.isdigit():
            continue
        try:
            links = [proc / "cwd", proc / "root", proc / "exe", *(proc / "fd").iterdir()]
        except OSError:
            links = [proc / "cwd", proc / "root", proc / "exe"]
        for link in links:
            try:
                t = os.readlink(link)
            except OSError:
                continue
            if t == p or t.startswith(p + "/"):
                return True
    return False


def stale_reason(t, registered, now=None):
    """None when t is a folder an earlier run left behind and may be removed, else why it stays."""
    if not TMP_NAME.match(t.name) or t.is_symlink() or not t.is_dir():
        return "not this tool's folder"
    if (now or time.time()) - t.stat().st_mtime < STALE_SEC:
        return "changed less than an hour ago"
    if _in_use(t):
        return "a process uses it"
    env = dict(os.environ, GIT_CEILING_DIRECTORIES=str(t))  # never let git find a repo above the folder
    for e in t.iterdir():
        if not TMP_ENTRY.match(e.name) or e.is_symlink():
            return f"unexpected entry {e.name}"
        if not e.is_dir():
            continue
        if os.path.realpath(e) not in registered:
            if subprocess.run(["git", "-C", str(e), "rev-parse", "--git-dir"], capture_output=True, env=env).returncode == 0:
                return f"{e.name} is a worktree of another repo"
            continue  # registration already gone: a plain leftover copy
        st = subprocess.run(["git", "-C", str(e), "status", "--porcelain"], capture_output=True, text=True, env=env)
        dirty = [l for l in st.stdout.splitlines() if not (l.startswith("?? ") and l[3:].rstrip("/") in OWN_UNTRACKED)]
        if st.returncode != 0 or dirty:
            return f"{e.name}: git status is not clean ({(dirty or [st.stderr.strip()])[0]})"
    return None


def sweep_stale(repo, where=None, now=None):
    """Remove tool folders in where (default: next to repo) that a killed run left (SIGKILL skips every cleanup). [(folder, reason or None=removed)]."""
    registered = {os.path.realpath(l[9:]) for l in sh(repo, "git", "worktree", "list", "--porcelain").splitlines() if l.startswith("worktree ")}
    out = []
    for t in sorted(Path(where or Path(repo).parent).glob("refactor-*")):
        why = stale_reason(t, registered, now)
        if why is None:
            cleanup(repo, t)
            print(f"refactor tools: removed {t}, left by a run that was killed", file=sys.stderr)
        out.append((t, why))
    return out


def make_tmp(repo, prefix="refactor-check-", where=None):
    """A temp folder for worktrees, in where (default: next to repo). Sweeps what killed runs left there first."""
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, _stop)
    where = Path(where or Path(repo).parent)
    sweep_stale(repo, where)
    return tempfile.mkdtemp(prefix=prefix, dir=str(where))


def cleanup(repo, tmp):
    for d in Path(tmp).iterdir():
        subprocess.run(["git", "worktree", "remove", "--force", str(d)], cwd=repo, capture_output=True)
    shutil.rmtree(tmp, ignore_errors=True)
    subprocess.run(["git", "worktree", "prune"], cwd=repo, capture_output=True)


def tracked(repo_or_wt, exts):
    """git-tracked files at the checked-out rev (never walks .venv or node_modules)."""
    out = sh(repo_or_wt, "git", "ls-files", "-z").split("\0")
    return sorted(f for f in out if f and f.endswith(tuple(exts)) and not PY_SKIP.search(f))


_enc = None


def count_tokens(text, mode):
    global _enc
    if mode == "chars/4":
        return (len(text) + 3) // 4
    if mode == "lines":
        return text.count("\n") + 1
    if _enc is None:
        try:
            import tiktoken
            _enc = tiktoken.get_encoding("cl100k_base")
        except ImportError:  # 패키지가 없는 파이썬에서도 측정이 멈추지 않게 글자 수로 어림한다
            sys.stderr.write("rc_common: no tiktoken, tokens are estimated as characters / 4\n")
            _enc = False
    if _enc is False:
        return (len(text) + 3) // 4
    return len(_enc.encode(text, disallowed_special=()))


def file_tokens(path, mode):
    return count_tokens(Path(path).read_text(errors="ignore"), mode or "tiktoken")


def split_list(v):
    return [x.strip() for x in re.split(r"[,\s]+", v) if x.strip()] if v else []
