# Refactor skill settings (example)

Copy this file to `~/.config/toolbox/company/refactor.md` and replace the placeholders with your team's values.
The refactor skill reads it when it exists. Without it the skill still works, using only the generic guidance in this folder.

## Rules to follow

- Structure judgment (what to split, merge, keep, and in what order): `references/structure-judgment.md` in this skill. Add a line here if your team keeps an extra rules page, for example `<docs>/refactoring-rules.md`.
- Split line (the score tool uses 10,000 tokens and has no `--limit`; change its line with the `limit_tokens` column of `refactor-targets.tsv`, see Paths. The check tools read the same column, or take `--limit`): files over `<N>` tokens (or your repo's size limit) are split by default; keeping one needs a serious reason and a condition for reopening it. Review line: files over `<M>` tokens get a one-line judgment in the proposal.

## Baseline and checks

- How to run the tools: `RUN <tool>`, where `RUN` is `refactor-run` in the scripts folder `install.sh` printed (the skill's Tools section). It uses the Python in the `{refactor_python}` cell under Paths, or finds one that has `tiktoken`.
- Structure baseline: pin the base commit, then `RUN refactor_score BASE BASE --repo DIR`; after the change `RUN refactor_score BASE HEAD --repo DIR` and `RUN refactor_check_py BASE HEAD --repo DIR` (Python) or `RUN refactor_check BASE HEAD --repo DIR` (TypeScript). Without a row in `refactor-targets.tsv`, the tools pick one language (whichever has more files) and one source root. In a repository with more than one language or package, give each package its own row (`match`, `lang`, `src`), or report the other language's checks as not run.
- Before handing back a review: `RUN refactor_score BASE BASE --repo DIR --only <scope> --proposal <review file>` fails when a file over the line is not named in the review file. It checks the name only; read each row yourself for the verdict, reason and reopen condition.
- Behavior baseline: first look for CI results or existing reproductions on the same commit; pin only the missing paths with a new test before editing.
- Coverage of the refactored code (`references/tests.md`): `<command that runs every suite with branch coverage and combines them>`; your own changed-line list for `refactor_changed_cov.py --changed` `<optional: script, when git diff BASE HEAD also holds other people's changes>`; baseline checkout for before-and-after tests `<path>`.
- Test runner for this repo: `<command that runs lint, types and the relevant tests in one go>`. If it needs a shared database, say how to check it is up and that the refactor must never start or stop it.
- Review page for the team (`references/review-page.md`): `<path to a page your team liked, to copy as the starting point>`.
- Stacked branches: `RUN stack_check <COMBINED> <BASE> <BRANCH>...` confirms the PR branches add up to the combined branch.

## Paths
Only lines shaped like ``- {key}: `value` ``  are read by the tools; text after ` — ` is a note. `{root}` expands to your record folder (`toolbox_paths.py --root`); otherwise use absolute paths or `~`.
- {refactor_config}: `<folder with refactor-targets.tsv and refactor-fast.tsv>` — start from `scripts/refactor/refactor-targets.example.tsv`
- {refactor_python}: `<optional: a python that can import tiktoken, e.g. ~/.venvs/refactor/bin/python>` — `refactor-run` uses it for every tool; without it, it searches
- {refactor_cache}: `<folder for refactor_fast.py cached baselines>`
- {card_check}: `<optional: your one-shot check script>`
- {lane}: `<optional: your per-suite test runner>`
