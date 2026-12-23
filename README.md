# Refactor skill

Two skills for Claude Code and Codex, and the small tools they run. They help you change the structure of code without changing what it does.

- **refactor** reviews an area and proposes what to delete, split, merge, move or keep. When you pick parts of the proposal ("slices"), it changes only those and shows that the code still behaves the same.
- **logic-check** follows the decisions in a change or a plan and looks for one fact kept in two places, a new path, or the same rule written twice. The refactor skill uses it before you ship.

## The problem

Ask an agent to "clean this up" and three things often go wrong. It edits more than you wanted. It merges code that only looks the same. It says "all tests pass" when no test runs the lines it changed.

This skill splits the work into two steps. The review only reads and proposes. The change needs your choice, a record of the old behavior from before the first edit, and tests that fail when the code is broken on purpose.

## When to use it

| Use it when | Do something else when |
| --- | --- |
| One change means editing the same rule in several files | You want new behavior. That is a feature |
| A file is hard to work in and you want to know where to cut | You know the bug and only need the fix |
| You want to know if two similar pieces should be shared | You want formatting or lint fixes. Use those tools |
| You need to show that a structural change is safe | The code will be deleted soon |

"Leave it alone" is a normal answer. [One example](skills/refactor/examples/leave-it-alone.md) ends that way.

## Install

```
git clone <this repository>
cd <the folder>
./install.sh             # Claude Code
./install.sh --codex     # Codex
```

This makes links in `~/.claude/skills` (or `~/.codex/skills`) and `~/.local/bin`. It never replaces a file that is already there.

You need `git` and `python3`. The size tools also need the `tiktoken` package. If the last line of the install says `no python with tiktoken found`, run:

```
python3 -m venv ~/.venvs/refactor && ~/.venvs/refactor/bin/pip install tiktoken
refactor-run --which
```

`--which` prints the Python that the tools will use. For TypeScript code you also need `node` and the repository's own packages installed.

## First run

Try it on a small made-up shop before you use it on your own code:

```
skills/refactor/examples/make_sample.sh ~/shop-sample --before-only
cd ~/shop-sample
claude
```

Then type this in the session (in Codex, start with `$refactor`):

```
/refactor review the shop folder. Next month we raise the free-shipping amount from 50 to 75.
```

You get a proposal like this one, and no file has changed. This is a shortened illustration. Your wording will differ.

> **The free-shipping rule is written in three places, and one copy already disagrees.**
>
> | ID | What | Files (production, test) | Order |
> | --- | --- | --- | --- |
> | S1 | Merge the fee rule of cart and checkout into one function | 3, 2 | 1 |
> | S2 | Delete `old_quote_text`, which nothing calls | 1, 0 | any |
>
> **Found, not fixed:** for an order of exactly 50 the quote email shows a fee that checkout does not charge. Decision needed.
>
> **Kept:** the label also says "50 or more", but that is the carrier's rule.

Pick what you want:

```
/refactor implement S1 and run the listed checks
```

It pins the old behavior with tests, makes that one change, runs the checks and reports before and after. S2 and the bug stay untouched.

On your own code, name the area and one change you expect to make there. That change is how the proposal measures what gets easier.

## Examples

The shop is made up, and the files say which parts are real tool output and which are illustrations.

- [An area review and its proposal](skills/refactor/examples/area-review.md): the full version of the proposal above.
- [One merge slice, from baseline to report](skills/refactor/examples/merge-slice.md): the code before and after, and the tests that prove it.
- [The right answer is "leave it alone"](skills/refactor/examples/leave-it-alone.md): two equal lines that must not be shared, and a refund that must not use today's rule.
- [A logic check, with trees before and after](skills/refactor/examples/logic-check.md): a clean fix, and an order that ships after it was cancelled.

## What it never does

- A review never edits code, tests or recorded results. It stops after the proposal.
- It does not change a slice that you did not pick.
- It does not push, open pull requests, merge or deploy. Your repository's rules and your own permission decide those.
- It does not fix a bug inside a refactor. It lists the bug with a way to reproduce it.
- `logic-check` never edits code.

These are instructions to the agent, not a lock. Keep your usual permission settings and branch protection.

## The tools

The agent runs these for you. To run one yourself: `refactor-run <tool> ...`. Add `--help` to see its options.

| Tool | What it does |
| --- | --- |
| `refactor_score` | Compares structure numbers of two commits and lists files over the size line |
| `refactor_check_py` | Python: finds lost names, test patches that no longer replace anything, and new type errors |
| `refactor_check` | TypeScript: the same idea for exports, mocks and types, and problems right after a split |
| `refactor_shared_tests` | Runs the same tests on the old and the new code and compares them one by one |
| `refactor_changed_cov` | Shows which changed lines and branches the tests run |
| `refactor_changed_lines` | Lists the lines your work wrote when other people changed the same files |
| `refactor_break_check` | Breaks the code on purpose, one place at a time, and checks that a test fails |
| `refactor_unit_share` | Python: shows which lines only API-level tests reach |
| `stack_check` | Checks that several branches together equal the combined branch you tested |
| `restack` | Rebuilds a stack of branches on a new base |
| `refactor_diff` | Builds the page for `refactor_score --html` (in Korean) |
| `refactor_fast` | A quick check for a push hook (in Korean). The skill does not use it |

`branch_leftovers.py` runs without `refactor-run`. It says which local branches the base already holds, and deletes nothing.

[How to read the output](skills/refactor/references/tools.md), and which `FAIL` needs a fix.

## Settings

It works without settings. The default size line is 10,000 tokens per file.

To set your team's size line, test command or rules page, copy [config.example.md](skills/refactor/config.example.md) to `~/.config/toolbox/company/refactor.md` and fill it in. For a repository with more than one language or package, also add rows as in [refactor-targets.example.tsv](scripts/refactor/refactor-targets.example.tsv).

## Update and uninstall

- **Update:** `git pull`. Run `./install.sh` again if new tools were added.
- **Move the folder:** move it, then run `./install.sh` in the new place.
- **Uninstall:** `./install.sh --uninstall` (add `--codex` for Codex). It removes only the links that point into this folder. Your settings file and `~/.venvs/refactor` stay.

## When something does not work

| You see | Why, and what to do |
| --- | --- |
| The agent says a check needed approval and was not run | The tools run as shell commands. Approve `refactor-run` when the session asks. A session that runs without you (`claude -p`) cannot ask, so use a normal session or allow the command in your settings first |
| `KEEP ... already exists, not touched` | You already have a skill or tool with that name, and that one is used. Rename or remove it, then install again |
| `note ... is not on PATH`, or `refactor-run: command not found` | Add `~/.local/bin` to your `PATH` |
| `no python with tiktoken found` | Run the two lines under [Install](#install) |
| A connection error that names `cl100k_base` | `tiktoken` downloads its token table once. Run it once with network access |
| `no Python or TypeScript files ... nothing was measured` | The measuring tools read only those two languages. The skill still works, but the agent has to count by hand |
| ``no `typescript` package found`` | Install the repository's packages, for example `npm install` |
| The check says `0 changed` files after an edit | The tools compare commits. Commit first, or use [a snapshot commit](skills/refactor/references/tools.md#before-you-trust-a-result) |
| `FAIL propagation %` after merging code | Often expected: more files now use the shared code. [When it matters](skills/refactor/references/tools.md#refactor_score-the-structure-table) |

## More

- [How the skill works, step by step](skills/refactor/README.md)
- [How it decides what to split, merge or keep](skills/refactor/references/structure-judgment.md)
- [How it tests a refactor](skills/refactor/references/tests.md)

## License

[MIT](LICENSE)
