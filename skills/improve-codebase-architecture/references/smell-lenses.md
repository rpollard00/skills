# Smell lenses

Run four read-only investigators in parallel during Pass 1. Give each investigator the Pass 0 structural atlas, one lens, the target scope, and the domain terms from `CONTEXT.md`. Each investigator starts from the atlas hotspots and inspects real code and history rather than scanning blindly.

## Shared investigator contract

Every investigator obeys these rules:

- Stay read-only. Do not edit files, install packages, or run mutating commands.
- Anchor every finding with exact file paths, line ranges, symbol names, and commit hashes when relevant.
- Count occurrences across the scope. One isolated quirk is not a cluster.
- Flag high-traffic template files that future features or agents copy.
- Report skipped checks or unavailable history explicitly as coverage gaps.

Return compact, structured evidence rather than raw logs or full file dumps.

## Lens 1. Workaround and patch archaeology

Hunt for stacked fixes and defensive symptom patches per `principle-fix-root-causes`. Start from the atlas hotfix hotspots, co-change pairs, and smell-density modules.

Examine these signals:

- Git history hotfix clusters: files or directories with repeated `fix`, `revert`, `workaround`, or `edge case` commits
- Co-change coupling: files across separate directories that repeatedly change in the same commits
- Explicit hack markers: `HACK`, `FIXME`, `WORKAROUND`, `XXX`, or paragraph-long comments that justify unusual behavior
- Type and lint escapes: casts to `any`, `@ts-expect-error`, `@ts-ignore`, `#pragma warning disable`, `[SuppressMessage`, `null!`, `default!`, `eslint-disable`, `biome-ignore`, `# type: ignore`, `# noqa`, `//nolint`, and `#[allow(`
- Defensive symptom patches: swallowed errors, retry loops, `sleep` or `Task.Delay` or `setTimeout` timing guards, duplicate null checks on trusted internal data, and manual cache invalidation.

Bounded read-only follow-up commands when you drill into a hotspot module `<dir>`:

```bash
git log -n 100 --no-merges --oneline --grep='fix\|revert\|workaround\|hotfix' -- <dir>
rg -n 'HACK|FIXME|WORKAROUND|pragma warning disable|SuppressMessage|as any|@ts-expect-error|eslint-disable' <dir>
```

Include these fields for each signal group:

- Pattern name and symptom description
- Affected files, line ranges, and commit hashes
- Frequency count across the scope
- Likely shared root cause.

## Lens 2. Precedent drift and bypassed abstractions

Hunt for jobs solved in multiple incompatible ways and for existing abstractions that callers bypass. Agents imitate surrounding code, so divergent precedents spread fast. Start from the atlas fan-in hubs and high-churn modules.

Examine these signals:

- Competing patterns for recurring tasks: data fetching, authentication or permission checks, input parsing, error mapping, optimistic updates, logging, and background job execution
- Bypassed canonical abstractions: an existing shared module that callers skip in favor of raw calls (such as direct `HttpClient`, raw SQL, `fetch`, or direct state mutation). Record why callers bypass it so Pass 2 repairs the existing module instead of inventing another competing variant
- Repeated caller ceremony: multiple call sites that repeat the same setup, error handling, or cleanup steps before calling a helper
- Bad-precedent templates: popular route handlers, Blazor pages, UI screens, or workers that contain older hacks new features copy
- Partial migrations: newer abstractions that coexist with unmigrated call sites.

Bounded read-only follow-up commands for a call-site census in `<dir>`:

```bash
rg -c '<canonical-symbol>|<raw-bypass-symbol>' <dir>
```

Include these fields for each recurring task:

- Task name and list of competing variants
- Exact caller count per variant with representative file paths
- Files that act as copy templates for new work
- Whether repairing an existing bypassed module beats introducing a new module.

## Lens 3. Scattered domain rules

Hunt for domain invariants encoded in branching rather than structure per `principle-model-the-domain` and [design red flags](../../architect/references/design-red-flags.md). Start from the atlas cross-module co-change pairs and high fan-out files.

Examine these signals:

- Repeated conditional chains: the same status, role, feature-flag, or mode branching duplicated across multiple files
- Synced booleans: two or more boolean flags whose valid combinations must stay in sync manually
- Repeated shape assumptions: callers that unpack or normalize the same raw wire or storage shape in multiple places
- Temporal decomposition: separate load, validate, transform, and save modules that share the same internal representation and invariants
- Hand-synchronized lists: registries, enums, switch tables, or exports that require coordinated edits for every new member.

Include these fields for each scattered rule:

- Domain rule or invariant name
- Files and line ranges where the rule repeats
- Invalid states that the current types allow
- Candidate structure that encodes the invariant once.

## Lens 4. Shallowness, interface bloat, and compatibility scar tissue

Hunt for modules that fail the `codebase-design` depth criteria, wrong abstractions bloated with escape flags, and legacy code left behind by fast iteration. Start from the atlas circular dependencies, deep internal imports, high-DI files, and flag-bloat suspects.

Examine these signals:

- Shallow modules: interfaces nearly as complex as their implementations, or callers forced to coordinate several methods for one operation
- Bloated option-bag and high-DI modules: shared modules whose interface accumulated boolean escape hatches (`skipAuth`, `forceRefresh`, `isLegacy`, `rawResponse`, `bypassCache`) or excessive constructor and `@inject` dependencies
- Pass-through layers: wrappers that forward arguments without policy, adaptation, or invariant enforcement
- Leaked internals and cycles: re-exported wire types, circular module dependencies, mutable internal fields, or deep cross-module imports that bypass the intended seam
- Compatibility scar tissue: dead feature flags, legacy fallback paths, and unused shims retained without external contract obligations
- Testability traps: pure helpers extracted only for unit tests while real bugs hide in the glue that calls them, or modules whose interface blocks testing.

Include these fields for each candidate:

- Involved modules and files
- Deletion test result: whether deleting, splitting, or collapsing the module concentrates complexity or only moves it
- Dependency category from `codebase-design` (`in-process`, `local-substitutable`, `ports & adapters`, or `mock`)
- Evidence of external compatibility obligations.

## Synthesizer clustering rules

Merge findings from all four lenses into root-cause clusters before ranking:

1. Group hits that stem from the same missing module, bypassed module, weak seam, or unmodeled domain rule, even when they come from different lenses.
2. Deduplicate overlapping file references and keep the combined evidence counts.
3. Preserve concrete file paths, line ranges, and commit hashes in every cluster.
4. Discard single-instance quirks, cosmetic style complaints, and clusters that fail `principle-subtract-before-you-add`.
5. Keep only clusters where a deep module, a repaired existing module, or a structural check deletes concrete hacks, branches, or competing paths.
