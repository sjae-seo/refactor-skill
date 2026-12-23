// Print, for each given TS/TSX file, the top-level names it declares: {file: {exported:[...], internal:[...]}} (null when the file does not exist).
// internal = functions, classes, variables, types, interfaces, enums that are not exported. Run from the repo root (uses its typescript). Usage: node decls.mjs <files...>
import fs from 'node:fs'; import path from 'node:path'; import { createRequire } from 'node:module';
const ts = createRequire(path.join(process.cwd(), 'package.json'))('typescript');
const out = {};
for (const f of process.argv.slice(2)) {
  if (!fs.existsSync(f)) { out[f] = null; continue; }
  const sf = ts.createSourceFile(f, fs.readFileSync(f, 'utf8'), ts.ScriptTarget.Latest, true, f.endsWith('x') ? ts.ScriptKind.TSX : ts.ScriptKind.TS);
  const exported = new Set(), internal = new Set(), local = new Set();
  const isExp = (n) => (ts.getCombinedModifierFlags?.(n) ?? 0) & ts.ModifierFlags.Export;
  for (const st of sf.statements) {
    if (ts.isExportDeclaration(st)) {
      if (st.exportClause && ts.isNamedExports(st.exportClause)) st.exportClause.elements.forEach((e) => { exported.add(e.name.text); if (!st.moduleSpecifier) local.add((e.propertyName || e.name).text); });
    } else if (ts.isExportAssignment(st)) exported.add('default');
    else if (ts.isVariableStatement(st) || ts.isFunctionDeclaration(st) || ts.isClassDeclaration(st) || ts.isInterfaceDeclaration(st) || ts.isTypeAliasDeclaration(st) || ts.isEnumDeclaration(st)) {
      const names = ts.isVariableStatement(st) ? st.declarationList.declarations.filter((d) => ts.isIdentifier(d.name)).map((d) => d.name.text) : st.name ? [st.name.text] : [];
      if (isExp(st)) names.forEach((n) => exported.add(n)); else names.forEach((n) => internal.add(n));
    }
  }
  // `export { x }` of a local declaration is an export, not an internal name
  out[f] = { exported: [...exported].sort(), internal: [...internal].filter((n) => !exported.has(n) && !local.has(n)).sort() };
}
console.log(JSON.stringify(out));
