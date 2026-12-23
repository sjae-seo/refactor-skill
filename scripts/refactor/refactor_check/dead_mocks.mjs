// For each test: vi.mock targets (local paths) that the test's import closure never reaches = mock with no effect.
import fs from 'node:fs'; import path from 'node:path'; import { createRequire } from 'node:module';
const ts = createRequire(path.join(process.cwd(), 'package.json'))('typescript');
const SRC = process.env.REFACTOR_SRC || 'src'; const ALIAS = (process.env.REFACTOR_ALIAS || '@/=src/').split(',').filter(Boolean).map(x => x.split('='));
const files = []; (function w(d){ for (const e of fs.readdirSync(d,{withFileTypes:true})) { const p=path.join(d,e.name); if (e.isDirectory()) w(p); else if (/\.tsx?$/.test(e.name) && !e.name.endsWith('.d.ts')) files.push(p);} })(SRC);
const exts=['','.ts','.tsx','/index.ts','/index.tsx'];
const resolve=(from,spec)=>{ let b; const al=ALIAS.find(([p])=>spec.startsWith(p)); if (al) b=path.join(al[1],spec.slice(al[0].length)); else if (spec.startsWith('.')) b=path.normalize(path.join(path.dirname(from),spec)); else return null; for (const e of exts){const p=b+e; if (fs.existsSync(p)&&fs.statSync(p).isFile()&&/\.tsx?$/.test(p)) return p;} return null; };
const memo=new Map();
function scan(f){ if (memo.has(f)) return memo.get(f); const sf=ts.createSourceFile(f,fs.readFileSync(f,'utf8'),ts.ScriptTarget.Latest,true,f.endsWith('x')?ts.ScriptKind.TSX:ts.ScriptKind.TS); const imp=[],mocks=[];
 (function v(n){ if (ts.isImportDeclaration(n)&&ts.isStringLiteral(n.moduleSpecifier)&&!(n.importClause&&n.importClause.isTypeOnly)) imp.push(n.moduleSpecifier.text);
  else if (ts.isExportDeclaration(n)&&n.moduleSpecifier&&ts.isStringLiteral(n.moduleSpecifier)) imp.push(n.moduleSpecifier.text);
  else if (ts.isCallExpression(n)&&n.arguments.length&&ts.isStringLiteralLike(n.arguments[0])) { if (n.expression.kind===ts.SyntaxKind.ImportKeyword) imp.push(n.arguments[0].text); else if (ts.isPropertyAccessExpression(n.expression)&&n.expression.expression.getText()==='vi'&&/^(mock|doMock)$/.test(n.expression.name.text)) mocks.push(n.arguments[0].text); }
  ts.forEachChild(n,v); })(sf);
 const r={imp:imp.map(s=>resolve(f,s)).filter(Boolean),mocks:mocks.map(s=>[s,resolve(f,s)]).filter(x=>x[1])}; memo.set(f,r); return r; }
let dead=0, total=0;
for (const t of files.filter(f=>/\.test\.tsx?$/.test(f))) { const {imp,mocks}=scan(t); if(!mocks.length) continue;
 const seen=new Set(), st=[...imp]; while(st.length){const v=st.pop(); if(seen.has(v)) continue; seen.add(v); st.push(...scan(v).imp);} 
 for (const [s,r] of mocks){ total++; if(!seen.has(r)){ dead++; console.log('DEAD', t, '->', s);} } }
console.log('local vi.mock targets', total, 'not reached by test imports', dead);
