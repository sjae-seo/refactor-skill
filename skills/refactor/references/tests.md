# Tests around a refactor

Read this before the first slice of an area, while you write each slice, and before you call a refactor proven. A green replay harness does not mean the refactored code is tested.

What can go wrong: a refactor merges with a same-result harness, characterization tests and a comparison over stored records, all identical, and nobody has measured which of the changed lines any test runs. Measured later, some changed lines and more of the changed branches run under no test, and whole logic modules are reached only by API-level tests. Harnesses and API tests feed common inputs. Error branches, empty results, retries and rare settings go unrun, and a later change breaks them silently. What matters is unit tests that cover the refactored parts.

Unit test here means a test that calls one function or class directly with fakes for the outside services, without starting the server or going through the HTTP layer. An API-level test sends a request through the test client.

## 1. Before the first slice: find the thin paths of the whole area

Do this once per area, on the baseline, before any production edit. In review mode it goes into the proposal.

A coverage run taken on a branch before it merged can stand in for the merged baseline only for files and functions unchanged since; measure again the files that are new and the functions that changed. In a read-only review checkout, point `COVERAGE_FILE` at a path outside it, because coverage writes its data file into the working directory.

1. Run every test suite and every deploy configuration that touches the area with branch coverage on, and combine the results.
2. Record per-test contexts (for example `--cov-context=test`) and split the executed lines by which kind of test reaches them: unit or API-level only. `refactor_unit_share.py` does this for pytest (Tools in SKILL.md).
3. List, ranked by count: lines and branches no test runs, per file; lines in logic modules (not routes or views) that only API-level tests reach; modules with no unit test at all.
4. Fill the worst of them in a **tests-only change** that lands before the refactor changes. Use only names that exist on the baseline, so the same tests prove the refactor later (§2).

The proposal gets one row per thin module with its numbers, and every slice row names the tests that pin it. A slice over code with no unit test starts with its tests.

## 2. During each slice: two kinds of tests

- **Before-and-after tests** use only modules, functions and URLs that exist on the baseline. Copy the file into a checkout of the baseline as an untracked file and run it there. It must pass on both sides. This is the proof that behavior held. `refactor_shared_tests.py` does the copy, both runs, the per-test comparison and the clean-up (Tools in SKILL.md).
- **New-code tests** call what the refactor created (a new shared helper, a new pipeline step) directly and run each of its branches.

**Feed both kinds with odd stored data, not only clean examples.** Real records are older than today's rules: a missing or empty value, a list with one entry, the same value in different upper and lower case, a field that no longer exists, a pinned item without a position. Take the shapes from real records where you may read them. A reviewer once found a behavior change that a same-result harness had missed, because no scenario had a pinned item without a position.

New-code tests alone are not enough. They prove the new code does what it does now, not what the old code did.

When a before-and-after test fails on the baseline, do not hide it. Find the commit that changed the behavior (`git log BASE..HEAD -S'<code fragment>'`). If it is an intended fix, move the test to the new-code file and write the commit next to it. If you cannot explain it, record it as a suspected behavior difference with the reproduction and keep going.

## 3. Measure the changed lines

- **Changed lines** are the lines of HEAD that the refactor wrote since the baseline. Moved code counts, because the move is what can break it. Use `git blame` limited to the refactor's commits, or `git diff -U0 BASE HEAD` when nobody else changed the area in between. Leave test files out.
- Run all suites with branch coverage, combine them, and intersect with the changed lines. Count only executable lines (coverage tools skip comments, blank lines and docstrings). Report lines and branches separately, before → after.
- Every changed branch that stays unrun gets a reason: unreachable (a deletion candidate, listed with path:line), framework-only, or not worth a test because the result is identical either way.
- Report the number for every slice and for the area, not only at the end. `refactor_changed_cov.py` does the intersection (Tools in SKILL.md): `--base` takes the changed lines from `git diff`, and `--changed` takes your own list when other people changed the same files in between: `refactor_changed_lines.py --base BASE --main origin/main --branch '<branch name regex>'` (or `--author`) writes it from git blame, keeping only the commits of your merged pull requests and your unpushed work. For TypeScript give it vitest's istanbul `coverage-final.json` (`--coverage.reporter=json`); lines and branches are counted the same way. An lcov tracefile (`lcov.info` from bun, Node's own runner, jest or c8) works too; bun's has no branch records, so report its branches as not measured.

## 4. Check that the tests catch something

For each module you added tests for, break three to five important places on a scratch copy: remove a filter, change a status code, drop a limit, invert a condition. Each break must make a test fail. Restore the file after each one (`git checkout -- <file>`). `refactor_break_check.py` does the change, the run and the restore for each entry of the list, and writes the result back into it (Tools in SKILL.md).

- Write the break list in one file next to the plan: module, what was broken, which test failed. Every later step and every agent brief points to that file. Once, a list lived only in the session's own note, an agent that trimmed the tests never saw it, and two tests that caught real breaks were deleted.
- A break the tests miss because it does not change any result is fine. Write it down as such.

## 5. Keep the tests small

Compare the size with what the repository usually adds. A first fill is often many times larger than that. The rule below usually removes a good part of it with the same coverage.

- Keep a test when it runs a line or branch no other test runs, or when it catches a break in the list.
- Tests that run exactly the same branches: keep one per distinct expected value (a draft result and a published result are two values), delete the rest.
- Move repeated setup (fake search engine, fake cache, fake external API, model factories) into a fixture or one small helper. Merge near-identical tests with parametrize. Shorten long docstrings to one line.
- After trimming, run the break list again, rerun the before-and-after tests on the baseline, and measure coverage again. Trimming must not lower any of the three.

## 6. Fakes and isolation

- **A fake must not hide behavior.** A fake that returned an empty row list made every pinned item disappear, and nine tests passed while the feature was gone. Fakes return realistic rows, and a test asserts the result is not empty when emptiness would hide the point.
- **Tests must not reach outside.** One new test called a real credentials helper and sent a request to a hosted service. Another path created a cloud client in a class attribute, so importing the URL configuration queried the cloud metadata address. Block the network in tests, add an autouse fake where the code reaches out, and report import-time side effects in product code as a separate finding, not a fix inside the test change.
- **Shared state between tests** (cache keys, global settings) makes failures depend on order and show up in one configuration only. Rerun once. If it passes, record it as flaky with the suspected cause, not as clean.
- Lint and type-check the test files too. A push hook once found four type errors in new test files only.

## 7. Shipping the tests

- **Tests first.** Run the new tests on the current main branch. Files that pass there go into a tests-only PR with zero product lines, before the refactor PRs. Files that fail there test a behavior change that has not landed, so they ship with that behavior change.
- The PR body states: product code lines changed (zero), changed-line coverage before → after for lines and branches, the break-it result, and that the before-and-after tests passed on the baseline.
- Bugs found while writing tests get a reproduction in the plan's "found, not fixed" list ([continuation](continuation.md)). Do not fix them inside the test change.

## 8. Handing test work to agents

Split the thin paths by area so no two agents edit the same file, and give each its own worktree. The brief names: the gap file with line numbers at a fixed commit, the before-and-after vs new-code split, the baseline checkout path, three to five breaks to try and the break-list file, coverage measured on its own files only, related tests only (the session runs the full suites once at the end), shared test services it must not start or stop, and a time limit. The agent commits tests only and writes found bugs into its result file instead of fixing them.
