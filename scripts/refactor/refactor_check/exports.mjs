// Print the exported names of each given TS/TSX file as JSON {file: [names]}. Run from the repo root (uses its typescript).
import fs from 'node:fs'; import path from 'node:path'; import { createRequire } from 'node:module';
const ts = createRequire(path.join(process.cwd(), 'package.json'))('typescript');
const out = {};
for (const f of process.argv.slice(2)) {
  if (!fs.existsSync(f)) { out[f] = null; continue; }
  const sf = ts.createSourceFile(f, fs.readFileSync(f, 'utf8'), ts.ScriptTarget.Latest, true, f.endsWith('x') ? ts.ScriptKind.TSX : ts.ScriptKind.TS);
  const names = new Set();
  const isExported = n => (ts.getCombinedModifierFlags?.(n) ?? 0) & ts.ModifierFlags.Export;
  for (const st of sf.statements) {
    if (ts.isExportDeclaration(st)) {
      if (st.exportClause && ts.isNamedExports(st.exportClause)) st.exportClause.elements.forEach(e => names.add(e.name.text));
      else names.add('* from ' + (st.moduleSpecifier?.text ?? '?'));
    } else if (ts.isExportAssignment(st)) names.add('default');
    else if (isExported(st)) {
      if (st.modifiers?.some(m => m.kind === ts.SyntaxKind.DefaultKeyword)) names.add('default');
      else if (ts.isVariableStatement(st)) st.declarationList.declarations.forEach(d => ts.isIdentifier(d.name) && names.add(d.name.text));
      else if (st.name) names.add(st.name.text);
    }
  }
  out[f] = [...names].sort();
}
console.log(JSON.stringify(out));
