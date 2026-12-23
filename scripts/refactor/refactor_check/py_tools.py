"""Python source analysis with ast, shared by refactor_check_py.py and refactor_score.py.

Tree(root, src, files): the .py files of one checked-out revision. Module names are dotted paths below `src`.
"""
import ast, re
from pathlib import Path
from rc_common import PY_TEST

DOTTED = re.compile(r"^[A-Za-z_][\w]*(\.[A-Za-z_][\w]*)+$")


class Tree:
    def __init__(self, root, src, files):
        self.root = Path(root)
        self.src = (src or ".").strip("/").rstrip("/") or "."
        prefix = "" if self.src == "." else self.src + "/"
        self.mod_of, self.path_of = {}, {}
        for f in files:
            if not f.endswith(".py") or not f.startswith(prefix):
                continue
            parts = f[len(prefix):-3].split("/")
            if parts[-1] == "__init__":
                parts = parts[:-1]
            if not parts:
                continue
            name = ".".join(parts)
            # a package's __init__ wins over a same-named module file (python's own order)
            if name in self.path_of and not f.endswith("__init__.py"):
                continue
            self.mod_of[f] = name
            self.path_of[name] = f
        self.files = sorted(self.mod_of)
        self._ast, self._info = {}, {}

    def parse(self, f):
        if f not in self._ast:
            try:
                self._ast[f] = ast.parse((self.root / f).read_text(errors="ignore"), filename=f)
            except (SyntaxError, ValueError, OSError):
                self._ast[f] = None
        return self._ast[f]

    def package_of(self, f):
        name = self.mod_of[f]
        return name if f.endswith("__init__.py") else name.rpartition(".")[0]

    def info(self, dotted):
        """{'names': set, 'classes': {name: members|None}, 'getattr': bool, 'star': bool} for a module, or None."""
        if dotted in self._info:
            return self._info[dotted]
        f = self.path_of.get(dotted)
        tree = self.parse(f) if f else None
        if tree is None:
            self._info[dotted] = None
            return None
        names, classes, flags = set(), {}, {"getattr": False, "star": False}

        def bind(stmts):
            for s in stmts:
                if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    names.add(s.name); flags["getattr"] |= s.name == "__getattr__"
                elif isinstance(s, ast.ClassDef):
                    names.add(s.name)
                    classes[s.name] = None if s.bases or s.keywords else class_members(s)
                elif isinstance(s, ast.Assign):
                    for t in s.targets: names.update(target_names(t))
                elif isinstance(s, (ast.AnnAssign, ast.AugAssign)):
                    names.update(target_names(s.target))
                elif isinstance(s, ast.Import):
                    for a in s.names: names.add((a.asname or a.name).split(".")[0])
                elif isinstance(s, ast.ImportFrom):
                    for a in s.names:
                        if a.name == "*": flags["star"] = True
                        else: names.add(a.asname or a.name)
                elif isinstance(s, (ast.If, ast.Try, ast.With)):
                    bind(getattr(s, "body", []))
                    bind(getattr(s, "orelse", []))
                    bind(getattr(s, "finalbody", []))
                    for h in getattr(s, "handlers", []): bind(h.body)
        bind(tree.body)
        self._info[dotted] = {"names": names, "classes": classes, **flags}
        return self._info[dotted]

    def public(self, dotted):
        i = self.info(dotted)
        return None if i is None else {n for n in i["names"] if not n.startswith("_")}


def target_names(t):
    if isinstance(t, ast.Name): return {t.id}
    if isinstance(t, (ast.Tuple, ast.List)): return set().union(*[target_names(e) for e in t.elts]) if t.elts else set()
    return set()


def class_members(c):
    m = set()
    for s in c.body:
        if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)): m.add(s.name)
        elif isinstance(s, ast.Assign):
            for t in s.targets: m |= target_names(t)
        elif isinstance(s, ast.AnnAssign): m |= target_names(s.target)
    return m


def resolve_from(tree, f, node):
    """Dotted module an ImportFrom points at (relative levels resolved), or None."""
    if node.level == 0:
        return node.module or ""
    pkg = tree.package_of(f).split(".") if tree.package_of(f) else []
    up = node.level - 1
    if up > len(pkg): return None
    base = pkg[:len(pkg) - up]
    return ".".join(base + ([node.module] if node.module else []))


def file_aliases(tree, f, extra_modules=()):
    """local name -> dotted module for imports in file f that bind a module object."""
    mods = set(tree.path_of) | set(extra_modules)
    al = {}
    t = tree.parse(f)
    if t is None: return al
    for n in ast.walk(t):
        if isinstance(n, ast.Import):
            for a in n.names:
                if a.asname and a.name in mods: al[a.asname] = a.name
        elif isinstance(n, ast.ImportFrom):
            m = resolve_from(tree, f, n)
            if m is None: continue
            for a in n.names:
                full = f"{m}.{a.name}" if m else a.name
                if a.name != "*" and full in mods: al[a.asname or a.name] = full
    return al


def chain(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr); node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id); return parts[::-1]
    return None


def analyze(tree):
    """edges {(from_file, to_file)}, usage {(module, name): {files}}, strrefs {file: {module paths named by strings}}."""
    mods = tree.path_of
    edges, usage, strrefs = set(), {}, {}
    for f in tree.files:
        t = tree.parse(f)
        if t is None: continue
        alias = file_aliases(tree, f)
        for n in ast.walk(t):
            if isinstance(n, ast.Import):
                for a in n.names:
                    if a.name in mods: edges.add((f, mods[a.name]))
            elif isinstance(n, ast.ImportFrom):
                m = resolve_from(tree, f, n)
                if m is None: continue
                for a in n.names:
                    if a.name == "*":
                        if m in mods: edges.add((f, mods[m]))
                        continue
                    full = f"{m}.{a.name}" if m else a.name
                    if full in mods: edges.add((f, mods[full]))
                    elif m in mods: edges.add((f, mods[m]))
                    if m in mods and full not in mods: usage.setdefault((m, a.name), set()).add(f)
            elif isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Load):
                parts = chain(n)
                if not parts or len(parts) < 2: continue
                mod = rest = None
                if parts[0] in alias:
                    mod, rest = alias[parts[0]], parts[1:]
                else:
                    for k in range(len(parts) - 1, 0, -1):
                        if ".".join(parts[:k]) in mods: mod, rest = ".".join(parts[:k]), parts[k:]; break
                if mod is None: continue
                while len(rest) > 1 and f"{mod}.{rest[0]}" in mods: mod, rest = f"{mod}.{rest[0]}", rest[1:]
                if rest: usage.setdefault((mod, rest[0]), set()).add(f)
            elif isinstance(n, ast.Constant) and isinstance(n.value, str) and len(n.value) < 200 and DOTTED.match(n.value) and not PY_TEST.search(f):
                parts = n.value.split(".")
                for k in range(len(parts), 0, -1):
                    if ".".join(parts[:k]) in mods:
                        strrefs.setdefault(f, set()).add(mods[".".join(parts[:k])]); break
    return edges, usage, strrefs


def patch_targets(tree, f, extra_modules=()):
    """[(lineno, 'a.b.c')] for mock.patch / patch.object / monkeypatch.setattr targets in test file f."""
    t = tree.parse(f)
    if t is None: return []
    alias = file_aliases(tree, f, extra_modules)
    out = []

    def modname(a):
        p = chain(a) if isinstance(a, (ast.Attribute, ast.Name)) else None
        if not p: return None
        if p[0] in alias: return ".".join([alias[p[0]]] + p[1:])
        return None

    def const_str(a):
        return a.value if isinstance(a, ast.Constant) and isinstance(a.value, str) else None

    for n in ast.walk(t):
        if not isinstance(n, ast.Call) or not n.args: continue
        fn = n.func
        p = chain(fn) if isinstance(fn, (ast.Attribute, ast.Name)) else None
        if not p: continue
        a0 = const_str(n.args[0])
        if p[-1] == "patch" and a0 and DOTTED.match(a0):
            out.append((n.lineno, a0))
        elif p[-1] == "object" and len(p) >= 2 and p[-2] == "patch" and len(n.args) >= 2:
            m, at = modname(n.args[0]), const_str(n.args[1])
            if m and at: out.append((n.lineno, f"{m}.{at}"))
        elif p[-1] == "setattr" and len(p) >= 2 and p[-2] == "monkeypatch":
            if a0 and DOTTED.match(a0) and len(n.args) >= 2: out.append((n.lineno, a0))
            elif len(n.args) >= 3:
                m, at = modname(n.args[0]), const_str(n.args[1])
                if m and at: out.append((n.lineno, f"{m}.{at}"))
    return out


def resolve_target(tree, dotted):
    """None = not about this repo's code (third party); (True, '') resolves; (False, reason) does not."""
    parts = dotted.split(".")
    for k in range(len(parts), 0, -1):
        mod = ".".join(parts[:k])
        if mod in tree.path_of:
            rest = parts[k:]
            if not rest: return True, ""
            i = tree.info(mod)
            if i is None: return True, ""
            if rest[0] not in i["names"]:
                if i["getattr"] or i["star"]: return True, ""
                return False, f"{mod} has no attribute {rest[0]}"
            if len(rest) > 1 and rest[0] in i["classes"] and i["classes"][rest[0]] is not None and rest[1] not in i["classes"][rest[0]]:
                return False, f"class {mod}.{rest[0]} has no member {rest[1]}"
            return True, ""
    if any(m == parts[0] or m.startswith(parts[0] + ".") for m in tree.path_of):
        return False, f"no module {'.'.join(parts[:-1]) or parts[0]}"
    return None
