# refactor

A Claude Code / Codex skill for **behavior-preserving refactors**: it reviews an area and proposes
what to delete, split, merge, move or keep, then changes only the slices you pick and proves that
the code still behaves the same.

The model reads [`SKILL.md`](SKILL.md). This README is for people.

## What you get

| You ask | The skill does | It does not |
|---|---|---|
| "review the payments module" / "what should we clean up here?" | Reads the code and callers and measures sizes and structure. Writes a proposal with one row per slice, then **stops**. | Edit source, tests or baselines. |
| "implement slices 1 and 2" | Records the current behavior first, changes only those slices, reruns the same checks and reports before → after. | Push, open PRs, merge or deploy. Your repository's own rules decide those. |

A recommendation, or the skill loading automatically, is not approval to edit. Editing starts only
when you name the slices.

## How to call it

```
/refactor review the order-sync area and propose slices
/refactor implement the proposed slices 1 and 2 and run the listed checks
```

In Codex, write `$refactor` instead of `/refactor`. Name one change you expect to make, as in
"review the shop folder, next month we raise the free-shipping amount". The proposal then says what
that change costs before and after.

If the target is unclear, for example a feature with both a server part and a frontend part, the
skill asks once which one you mean.

## Examples

The shop in these examples is made up. The tool output is real: [`make_sample.sh`](examples/make_sample.sh)
builds the small repository, so you can run the same commands.

| Example | Shows |
|---|---|
| [An area review and its proposal](examples/area-review.md) | What you get back from a review, with one merge, one deletion, one bug it does not fix and one thing it keeps |
| [One merge slice](examples/merge-slice.md) | Before and after code, the tests that prove it, and the report |
| [Leave it alone](examples/leave-it-alone.md) | Two lines that look the same and must not be shared, and a refund that must not use today's rule |
| [A logic check](examples/logic-check.md) | Decision trees before and after, and one fact kept in two places |

## Flow

```
you            agent                                   tools (refactor-run …)
───            ─────                                   ──────────────────────
area + task ─► read code, trace callers ─────────────► refactor_score: files over the split line
               write proposal ───────────────────────► --proposal: fails if an over-line file has no verdict
            ◄─ proposal (stop)
pick slices ─► record baseline behavior ─────────────► refactor_shared_tests: same tests on base and head
               change only those slices
               compare ──────────────────────────────► refactor_changed_cov: changed lines/branches the tests run
                                                       refactor_break_check: break code on purpose, tests must fail
               logic-check skill: trees before/after, one owner per state
            ◄─ before → after report
push/merge: you decide, separately
after merge ─► branch_leftovers.py: what the base already holds
               go through open rows with you, one at a time
```

## What a proposal contains

- One line for each judgment: delete, split, merge, move, reshape, keep or defer. The proposal also
  has a line for comments and one for folder guides. A judgment with nothing in it says "none" and
  what was checked.
- For each slice: evidence and paths, action and behavior effect, production and test files touched,
  complexity and why, order, and how it will be verified.
- The **reading scope** of one real maintenance task before and after, in the same unit (tokens, or
  lines if no token counter is available). This is the measure. A file size list only finds
  candidates.
- For each number, the command or `path:line` it came from.
- Optionally, a **redesign idea**. It appears when several features act on the same thing by different rules, for example pin, boost and hide on one product. It contains the current rules table, one or two simpler models with what changes for users, and the decisions needed. It is a proposal only. If you pick a model, building it is separate feature work, not a refactor slice.

## Files

| File | Read when |
|---|---|
| [`SKILL.md`](SKILL.md) | Always. Modes, review steps, implement steps, tool table. |
| [`references/structure-judgment.md`](references/structure-judgment.md) | Choosing targets and deciding whether to split, merge, move, keep or defer, and in what order. |
| [`references/tests.md`](references/tests.md) | Finding thin test areas before the first slice, the tests for each slice, coverage and break checks. |
| [`references/tools.md`](references/tools.md) | Running the tools: reading the output, which `FAIL` needs a fix, test-runner flags, what to do when a tool does not run. |
| [`references/server-code.md`](references/server-code.md) | API, service, job or data-access code: boundary records, lookups by name or path, split order. |
| [`references/area-review.md`](references/area-review.md) | Reviewing a whole functional area. Includes the coverage table. |
| [`references/continuation.md`](references/continuation.md) | Work spanning several sessions or PRs: status file, next-session prompt, re-planning with the owner. |
| [`references/review-page.md`](references/review-page.md) | A one-page summary for the team to review a multi-PR refactor, and before-and-after flow pictures. |
| [`config.example.md`](config.example.md) | Starting point for your own settings file. |
| `agents/openai.yaml` | Display name and default prompt for Codex. |

## Install and settings

```
./install.sh                               # links the skill and the refactor tools, no hooks
refactor-run --which                       # shows which Python the tools will use
```

The size tools count tokens with `tiktoken`. If `refactor-run --which` finds no Python with it:

```
python3 -m venv ~/.venvs/refactor && ~/.venvs/refactor/bin/pip install tiktoken
```

Team-specific values go in `~/.config/toolbox/company/refactor.md`. Copy it from
[`config.example.md`](config.example.md). Examples are the split line, the test runner, the check
script for one slice and where the evidence goes. Without that file the skill uses its defaults.
The default split line is 10,000 tokens with no review line, and the proposal says that the value
is a default.

## Checking the tools themselves

Most tools have a `--selftest` that builds a tiny temporary git repo and runs good and bad cases
(`stack_check`, `refactor_diff` and `refactor_fast` have none). The TypeScript cases run only when a
folder directly under your home has `node_modules/typescript`; otherwise they print `skip`:

```
refactor-run refactor_check --selftest      # TypeScript and Python cases (shared self-test)
refactor-run refactor_score --selftest
```
