# Review an entire functional area

## Bound the review and check coverage

1. Pin a baseline revision for each repository. Start from user-visible entry points and trace each user flow to the last in-scope consumer or side effect. Check routes, callbacks, API registrations, data reads and writes, persisted formats, and connector or job registration where present. Use call sites and the dependency graph in both directions, along with the repository's feature map and tests. Include shared or external callers only where there is a real connection.
2. List every identified flow with its entry point, key files, downstream boundaries, and evidence status. Reconcile this list with the route or task registrations, tests, and previous reviews. Record uncovered or partially understood paths, deployment or tenant differences, and areas outside the request. Distinguish source tracing, existing reports, and tests run on a named revision.
3. Compare candidates against the pinned code and recent landed work. Use a concrete maintenance task to estimate how many files and how much of them someone would need to read and edit. Explain why cohesive or intentionally different behavior stays, and identify evidence needed to revisit the decision. Use counts and scores to scope the investigation and user flow and risk to set priorities.

## Reconcile entry points with the review

Keep a coverage table with one identifiable row per discovered route, callback, or job registration. Use the registered name or exact path and link to the declaration at the pinned revision. Map each row to a flow in the report, then compare the table to the registration inventory for missing or duplicate entries. List distinct deploy-specific mounts or aliases where they change coverage. Mark exclusions with their reason.

| Entry point, route, or registered task | User flow | Evidence status | Remaining verification |
| --- | --- | --- | --- |

Use **registration checked** when only the declaration and handler mapping were inspected, **source traced** when you followed behavior beyond registration, **prior run** with its revision and a link, and **run on baseline** with the command and result. Mark evidence gaps as **unverified** and exclusions as **out of scope**. A prior run can accompany a source finding. Record the missing scenario or deploy in the last column. For large areas, put the table after the summary and proposals.

When you review an area again on a newer baseline, keep the earlier table and verdicts: re-trace only the registrations that changed between the earlier pinned revision and the new one, and carry each earlier verdict over with its size change.

## Present the plan

- Group findings by user flow and give each actionable finding a reference the user can use to request implementation. List its action and behavior effect separately. Distinguish observed bugs, suspected bugs, behavior decisions, efficiency work, and behavior-preserving cleanup even when they touch the same code.
- Give each slice a change estimate (production and test files separately, with line ranges when defensible), complexity and its main cause, concrete changes, preserved behavior, and verification plan. Complexity reflects coupling, state, persisted data, external calls, rollout, and evidence gaps. Record what you counted and use the same unit for later comparisons.
- Put slices in dependency order. A baseline gap can be a verification slice. Give behavior decisions and suspected bugs an explicit next check before edits. Measure efficiency proposals against the same workload and environment. Show prerequisite steps and independent slices so the user can authorize one at a time.

Before returning the proposal, check each actionable row for these fields, including reproduction-only rows:

| Action and effect | Evidence and affected paths | Reading scope for the task (before → after) | Estimated production and test files | Complexity and why | Order or prerequisite | Baseline and verification |
| --- | --- | --- | --- | --- | --- | --- |

Every in-scope file over the repository's split line needs a row, even when the verdict is keep. A keep row gives the serious reason (splitting cannot be proven equivalent, breaks public paths or path-based mocks, or only adds pass-through layers) and the reopen condition. "It does one job" alone does not keep a file over the line. Before returning, run the `--proposal` check from the skill's Tools section. Its PASS means only that each file name appears, so read the rows yourself. A check that the repository guidance names for this replaces it.

An unknown estimate still needs a reason. For example, estimate zero production files and one test file for a reproduction, then give the missing evidence that would let you estimate a fix.
