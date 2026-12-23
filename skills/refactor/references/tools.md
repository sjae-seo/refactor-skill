# Tools: how to run them and how to read them

Read this before the first tool run of a task. `RUN` is `refactor-run`, as in the skill's Tools section. `RUN <tool> --help` prints every option of a tool.

## Before you trust a result

- **The tools read commits, not your working folder.** An edit you have not committed is invisible: the check tools then say `0 changed` files and pass. Read the first line of every output and check that the two commits and the file count are what you expect.
- **Give them a commit.** Commit the slice on a local work branch when the repository's workflow and your permission allow it. Otherwise make a snapshot commit that touches no branch, index or file, and pass it as HEAD:

  ```
  SNAP=$(export GIT_INDEX_FILE=$(mktemp -u); git read-tree HEAD && git add -A && git -c user.name=snapshot -c user.email=snapshot@localhost commit-tree "$(git write-tree)" -p HEAD -m snapshot)
  RUN refactor_check_py BASE $SNAP --repo DIR --limit 10000
  ```
- **Python and TypeScript only.** On any other repository `refactor_score` and the check tools stop with `nothing was measured` and exit 2. The skill still works there: count lines by hand with the same method on both sides, search callers with the language's own tools, and say in the report which checks do not exist for this language. `refactor_changed_cov` (lcov), `refactor_break_check`, `refactor_shared_tests`, `stack_check` and `restack` work in any language.
- **BASE is the commit the work grew from.** When the main branch has moved on, use `git merge-base origin/<main branch> HEAD`.

## refactor_score: the structure table

| Row | Meaning | Better |
| --- | --- | --- |
| modularity Q | How much files import inside their own folder group rather than across groups | higher |
| propagation % | Share of the code a change in one file can reach through imports, on average | lower |
| import cycles | Loops of files that import each other | 0 |
| unreachable files | Files no entry point imports. In Python only a candidate, because frameworks load modules by name | 0 |
| files over the line | Files larger than the split line | fewer |

The scores say where to look and how careful to be. They do not decide an action. On a small area the first two swing a lot with one new file.

**What to do when a row says `FAIL`:**

- **New import cycle, or a file newly over the split line:** fix it before you hand the slice over.
- **Propagation or modularity after a merge:** normal when a new shared module gained callers. Compare the slice's own measure: places to edit and reading scope. If those fell, keep the change and report the score with this reason. If they did not fall, the new layer bought nothing, so take it out.
- **Propagation or modularity after a split or move:** the cut may run through one job. Look again at the seam (structure judgment §2C and §4).

`REFACTOR_LANG=en` or `ko` sets the language of this tool's text output. The `--html` page and `refactor_fast` are in Korean only.

**Reading scope in tokens.** Save the size of every file, then add up the files of the task:

```
RUN refactor_score BASE BASE --repo DIR --map-out sizes.json
python3 -c 'import json,sys; t={n["id"]:n["tokens"] for n in json.load(open(sys.argv[1]))["nodes"]}; print(sum(t[f] for f in sys.argv[2:]))' sizes.json path/one.py path/two.py
```

With two different commits the map holds the sizes at HEAD.

**`--proposal FILE`** fails when a file over the line is not named in the review. It looks for the name only, so read each row yourself for the verdict, reason and reopen condition. When nobody asked for a saved proposal, write the draft to a temporary file outside the checkout for this check.

## refactor_check_py and refactor_check

- **Review (Python).** With the same commit twice, `--only reexport,unbound-patch` audits the whole repository, so `FAIL` and exit 1 are normal before any change. `--path '<path regex of the area>'` keeps the per-file checks to your area and then also lists the names only tests reach. Without `--path` those are counted, not listed, so no entry does not mean no re-export: grep the imports of your area's modules too.
- **`--only patch-count`** with two different commits counts patch targets per module at BASE and HEAD.
- **After a change** a `FAIL` is about your change. Older re-exports and patches are only notes. Add `--limit <split line>`: `refactor_check_py` skips the size check without it, `refactor_check` uses 2,000.
- **`names` or `exports` fails:** a name that was importable at BASE is gone from that path. Keep the old path, or move every caller in the same change and pass `--allow-moved`.
- **`patch` or `mocks` fails:** a test replaces something that no longer runs. Point it at the new place, then break the real code once and see the test fail.
- **TypeScript** needs the repository's `typescript` package installed. `--skip-types` leaves out the slow type comparison: say so in the report.

## Tests: before and after, coverage, breaks

- **refactor_shared_tests** copies the test files into the baseline checkout as untracked files, runs both sides, compares per test and removes the copies. vitest: `--run 'npx vitest run --reporter=junit --outputFile={junit} {files}'`; the baseline checkout needs `node_modules` (a link to the head's is enough). "Only on one side" means the file uses a name the baseline lacks: it is a new-code test, not a before-and-after test.
- **refactor_changed_cov** reads one combined coverage file:
  - Python: run every suite with branch coverage, combine, then `coverage json`.
  - TypeScript: istanbul `coverage-final.json`, which `npx vitest run --coverage.provider=v8 --coverage.reporter=json` writes (needs `@vitest/coverage-v8` installed).
  - lcov: bun `test --coverage --coverage-reporter=lcov` (lines only, bun records no branches), Node `--experimental-test-coverage --test-reporter=lcov`, jest or c8.
- **refactor_break_check** needs a list like this one. `find` must occur exactly once in the file:

  ```json
  [{"file": "shop/shipping.py", "find": ">= FREE_FROM", "replace": "> FREE_FROM", "why": "an order of exactly 50 must ship free"}]
  ```

  It runs the untouched code first, restores each file, and with `--write` puts caught or missed and the failing tests back into the list. Node's own runner: `--test-reporter=junit --test-reporter-destination={junit}`. It edits the checkout while it runs, so do not edit there at the same time.
- **refactor_unit_share** needs the `coverage` package, so use the repository's Python: `REFACTOR_PYTHON=<repo's Python> RUN refactor_unit_share ...` on data recorded with `--cov-context=test`.
- **refactor_changed_lines** writes the changed-line list from git blame when other people changed the same files ([tests](tests.md) §3).

## Several branches

- **stack_check** replays the PR branches and compares the result with the combined branch. **restack** rebuilds the branches on a new base. Both: [continuation](continuation.md).
- **branch_leftovers.py** says for each local branch whether the base already holds its work. It is a script of its own, not a `RUN` tool, and it never deletes anything.

## When a tool does not run

| Message | Do this |
| --- | --- |
| `no python with tiktoken found` | `python3 -m venv ~/.venvs/refactor && ~/.venvs/refactor/bin/pip install tiktoken` |
| `nothing was measured` | The repository has no Python or TypeScript. Measure by hand, as above |
| ``no `typescript` package found`` | Install the repository's packages, for example `npm install` |
| `the same commit` | `refactor_check` needs two commits. For a review use `refactor_score BASE BASE` |
| `the tests fail on the untouched code` | Fix the tests or the `--run` command first. Until then every break would look caught |
| A connection error that names `cl100k_base` | `tiktoken` downloads its token table once. Run once with network access, or set `token_mode` to `lines` for the repository in `refactor-targets.tsv` |

If a tool still fails, do not leave the check out in silence. Do it by hand if you can, and name the missing check and the reason in the report.
