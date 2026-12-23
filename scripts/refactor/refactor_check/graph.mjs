// Import graph of TS/TSX files. Run from the repo (worktree) root, which must have node_modules/typescript.
// Usage: node graph.mjs <config.json>   config: {files:[...], src:"src", alias:{"@/":"src/"}}
// Prints JSON {edges:[[from,to,typeOnly]], errors:[...], lazy:[[from,to]], lazyOnly:[[from,to]] (import() with no static import of the same pair), ext:{file:[bare specs]}, facade:[files], mocks:[[testFile,to]]}.
// Only edges between listed files; local specs only (relative or alias). lazy = import() edges, ext = unresolved package specs,
// facade = files whose statements are only `export ... from`, facadeKeep = the facades that carry the comment line `// refactor-check: keep re-export`, mocks = vi.mock/vi.doMock targets that resolve to a listed file.
import fs from 'node:fs'; import path from 'node:path'; import { createRequire } from 'node:module';
const ts = createRequire(path.join(process.cwd(), 'package.json'))('typescript');
const cfg = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const files = new Set(cfg.files);
const alias = Object.entries(cfg.alias || {});
const exts = ['', '.ts', '.tsx', '/index.ts', '/index.tsx'];
function resolve(from, spec) {
  let base;
  const hit = alias.find(([p]) => spec.startsWith(p));
  if (hit) base = path.posix.join(hit[1], spec.slice(hit[0].length));
  else if (spec.startsWith('.')) base = path.posix.normalize(path.posix.join(path.posix.dirname(from), spec));
  else return null;
  const bases = [base]; if (/\.[cm]?jsx?$/.test(base)) bases.push(base.replace(/\.[cm]?jsx?$/, ''));
  for (const b of bases) for (const e of exts) if (files.has(b + e)) return b + e;
  return null;
}
const edges = new Map(), errors = [], lazy = new Set(), stat = new Set(), ext = {}, facade = [], facadeKeep = [], mocks = new Set();
for (const f of cfg.files) {
  let text; try { text = fs.readFileSync(f, 'utf8'); } catch { errors.push('unreadable ' + f); continue; }
  const sf = ts.createSourceFile(f, text, ts.ScriptTarget.Latest, true, f.endsWith('x') ? ts.ScriptKind.TSX : ts.ScriptKind.TS);
  const add = (spec, typeOnly, dyn) => { const r = resolve(f, spec); if (!r && !spec.startsWith('.') && !alias.some(([p]) => spec.startsWith(p))) (ext[f] ||= new Set()).add(spec.startsWith('@') ? spec.split('/').slice(0, 2).join('/') : spec.split('/')[0]); if (!r || r === f) return; if (dyn) lazy.add(f + '\0' + r); else stat.add(f + '\0' + r); const k = f + '\0' + r; edges.set(k, edges.has(k) ? edges.get(k) && typeOnly : typeOnly); };
  (function visit(n) {
    if (ts.isImportDeclaration(n) && ts.isStringLiteral(n.moduleSpecifier)) {
      const c = n.importClause;
      const typeOnly = !!c && (c.isTypeOnly || (!c.name && c.namedBindings && ts.isNamedImports(c.namedBindings) && c.namedBindings.elements.length > 0 && c.namedBindings.elements.every((e) => e.isTypeOnly)));
      add(n.moduleSpecifier.text, typeOnly);
    } else if (ts.isExportDeclaration(n) && n.moduleSpecifier && ts.isStringLiteral(n.moduleSpecifier)) add(n.moduleSpecifier.text, n.isTypeOnly);
    else if (ts.isCallExpression(n) && n.arguments.length && ts.isStringLiteralLike(n.arguments[0]) && n.expression.kind === ts.SyntaxKind.ImportKeyword) add(n.arguments[0].text, false, true);
    else if (ts.isCallExpression(n) && n.arguments.length && ts.isStringLiteralLike(n.arguments[0]) && ts.isPropertyAccessExpression(n.expression) && n.expression.expression.getText() === 'vi' && /^(mock|doMock)$/.test(n.expression.name.text)) { const r = resolve(f, n.arguments[0].text); if (r) mocks.add(f + '\0' + r); }
    ts.forEachChild(n, visit);
  })(sf);
  const sts = sf.statements.filter((st) => !ts.isEmptyStatement(st));
  if (sts.length && sts.every((st) => ts.isExportDeclaration(st) && st.moduleSpecifier)) { facade.push(f); if (/^\s*\/\/\s*refactor-check:\s*keep re-export\b/m.test(text)) facadeKeep.push(f); }
}
console.log(JSON.stringify({ edges: [...edges].map(([k, v]) => [...k.split('\0'), v ? 1 : 0]), errors, lazy: [...lazy].map((k) => k.split('\0')), lazyOnly: [...lazy].filter((k) => !stat.has(k)).map((k) => k.split('\0')), ext: Object.fromEntries(Object.entries(ext).map(([k, v]) => [k, [...v]])), facade, facadeKeep, mocks: [...mocks].map((k) => k.split('\0')) }));
