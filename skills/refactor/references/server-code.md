# Refactor server code

Server code has no screen to compare, and code is often found by name at run time. Read this before proposing or making a split in API, service, job, or data-access code.

## Pin behavior at the boundary

Compare what leaves the code, not how it looks inside. For the same inputs and settings, record before and after:

- API status codes, response bodies, and error bodies.
- Rows written, updated, or deleted, and the stored values.
- Outbound queries: the search or database query body, and the number of queries per request.
- External calls, queued jobs, retries, and their arguments.

Prefer an existing replay harness or contract snapshot over new tests. Add a characterization test only for a path that the existing evidence does not cover, and run it on the baseline first.

## Count name-based lookups before moving code

Code can be reached by a string or by an attribute on a class, not only by import:

- Test doubles patched by import path (`patch("pkg.module.Class.method")`) or by attribute (`patch.object(Class, "method")`).
- Framework registrations by dotted string: URL routes, task or job names, signal receivers, settings entries, serializer or form references.

Count these per symbol before proposing a move (`refactor_check_py.py BASE HEAD --only patch-count [--path REGEX]` counts patch targets per module on both commits). A moved implementation can leave a patch pointing at the old object. The test then patches nothing that runs and still passes. Keep the old name as a thin forwarding entry until every caller and every patch target has moved, then delete the old name in the same wave if the re-export rule below allows it. Prove each moved patch still binds: break the moved implementation on a scratch copy and see the test fail.

A re-export is a front door only when it is declared: the name is in the module's `__all__`, the import line carries a `front-door` comment, or the repository guidance lists the consumers that go through it. Without a declaration, intent is unknown. Delete a re-export only when every consumer is inside this repository (the code is an application, not a published package, and no stored string or other repository imports the path) and you have moved them all. In a published library, or when you cannot rule out outside consumers, keep it and propose declaring it instead. `refactor_check_py.py` (`reexport`, `unbound-patch`) lists re-exports and patches that bind nothing; the skill's Tools section gives the command and how to read its exit code.

## Check every deploy branch and the stored data

Tests on the default branch cannot see code or data that exists only in production. What can go wrong: a cleanup makes a search skip saved filters whose field is no longer defined. Its tests pass. But a deploy branch carries its own field list that the default branch does not have, so after the deploy saved filters silently lose conditions and pages show far more items than before. Count the affected records first, on the code that is really deployed.

Do this for any change that decides whether stored data is valid, visible or included, and for any deletion:

1. **List the branches that deploy.** For each one, look for commits and files in the area that the default branch does not have (`git log <default>..<deploy branch> -- <paths>`). Put each one in the proposal: move it to the default branch first, or show that the change does not depend on it.
2. **Count the stored records that change result,** per deployment, with a read-only query and the code that will be deployed there. Report original → new. If you may not read production, write the query down and mark the slice "not counted".
3. **Make an open count or check a stop before the deploy,** not a note. Name who runs it and put it at the top of the change description. Until it is done, the slice is not ready to deploy.
4. **Never drop what the code does not understand without a trace.** An unknown field or a condition that cannot be built must fail visibly or be logged and counted. Dropping a filter shows more items, not fewer, so it does not look broken.
5. **Look at one real result after the deploy,** on the page or endpoint users see, and compare its count with the one from before.

## Split by responsibility, starting from pure computation

- **One large class.** Group its methods by what they do, using method names, callers, and which instance state each method reads or writes. Extract in this order: pure computation (inputs to outputs, such as query builders), then storage reads, then orchestration that calls the others. Each step keeps the class as the public entry until callers move.
- **A module of sibling classes** (serializers, forms, views). Split into a package with one file per group and re-export the public names from the package entry file, so existing import paths keep working. Declare those names as a front door; delete them later only under the re-export rule above. This is usually low risk.
- Watch for import cycles created by the move. Prefer moving shared helpers down a layer over adding imports inside functions.

## Compare each step

After every step, rerun the same inputs and compare the boundary records above, including query counts. A step that changes any of them is a behavior change and goes in its own change.
