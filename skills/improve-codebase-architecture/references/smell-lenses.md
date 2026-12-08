# Smell lenses

Pass 1 uses up to six read-only investigators in parallel. Give each investigator the Pass 0 structural atlas, one assigned lens, the target scope, and the domain terms from `CONTEXT.md`. Each investigator starts from the atlas hotspots and inspects real code and history rather than scanning blindly.

Activate lenses according to the discovery mode in `SKILL.md`:

- **Balanced (default):** Run all six lenses in parallel.
- **Foundational:** Run Lenses 5 and 6 as primary investigators. Run Lenses 1, 2, and 3 only for systemic root-cause evidence. Skip standalone Lens 4 dead-code and interface-trim hunting unless high-DI or cycle evidence feeds a foundational gap.
- **Local:** Run Lenses 1 through 4 in parallel.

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
- Defensive symptom patches: swallowed errors, retry loops, `sleep` or `Task.Delay` or `setTimeout` timing guards, duplicate null checks on trusted internal data, and manual cache invalidation
- Systemic escalation: repeated hotfixes for lost messages, partial failures, race conditions, or manual retries across modules. Escalate these to a `Foundational` candidate instead of a shallow wrapper.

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
- Repeated caller ceremony: multiple call sites that duplicate the same setup, error handling, or cleanup steps before a helper call
- Bad-precedent templates: popular route handlers, Blazor pages, UI screens, or workers that contain older hacks new features copy
- Partial migrations: newer abstractions that coexist with unmigrated call sites
- Systemic escalation: repeated entry-point ceremony across routes, handlers, pages, or workers for auth, logging, validation, or transactions. Escalate this to a `Foundational` pipeline candidate instead of a helper wrapper.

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
- Hand-synchronized lists: registries, enums, switch tables, or exports that require coordinated edits for every new member
- Systemic escalation: multi-step async lifecycles or state transitions spread across timers, webhooks, and handlers. Escalate these to a `Foundational` workflow or eventing candidate instead of a local status helper.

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
- Testability traps: pure helpers extracted only for unit tests while real bugs hide in the glue that calls them, or modules whose interface blocks testing
- Systemic escalation: high-DI hubs that coordinate persistence plus several external side effects or sit inside module cycles. Escalate these to a `Foundational` eventing, outbox, or topology candidate instead of a shallow facade.

Include these fields for each candidate:

- Involved modules and files
- Deletion test result: whether deleting, splitting, or collapsing the module concentrates complexity or only moves it
- Dependency category from `codebase-design` (`in-process`, `local-substitutable`, `ports & adapters`, or `mock`)
- Evidence of external compatibility obligations.

## Lens 5. Missing runtime subsystems and delivery guarantees

Hunt for missing runtime subsystems that cause silent data loss, partial failures, or ad-hoc coordination across modules. Start from the atlas infrastructure gaps, dual-write suspects, fire-and-forget hotspots, high-DI files, and hotfix modules.

Examine these signals:

- Non-atomic dual writes: code that writes to a database and then publishes to a queue, webhook, or external client without a transactional outbox
- Inline side-effect fan-out: write paths that directly call email, billing, search, audit, or cache updates instead of a domain eventing or pub-sub seam
- Fragile async work: inline multi-step orchestrations, fire-and-forget tasks (`Task.Run`, `setTimeout`, unawaited promises, goroutines), or ad-hoc retry loops that require durable background jobs or a workflow state machine
- Uncoordinated shared state: manual locking, race-prone read-modify-write paths, or scattered manual cache invalidation without a single ownership seam per `principle-make-operations-idempotent` and `principle-separate-before-serializing-shared-state`.

Reject speculative subsystem patterns that lack concrete codebase symptoms and call-site evidence.

Include these fields for each foundational candidate:

- Failure mode and crash or partial-failure impact
- Exact write paths and call sites with occurrence counts
- Existing stack capabilities detected in Pass 0
- Scattered ad-hoc machinery that the subsystem replaces
- Candidate subsystem seam and ownership model.

## Lens 6. Cross-cutting pipelines and macro topology

Hunt for missing cross-cutting pipelines and macro dependency breaks that span entry points or layers. Start from the atlas entry-point surface, ceremony counts, .NET project or module graph, cycles, fan-out hubs, and co-change pairs.

Examine these signals:

- Missing request or command pipeline: entry points (controllers, endpoints, RPC handlers, Blazor pages, CLI commands, or job handlers) that duplicate auth, validation, logging, error mapping, or transaction setup without middleware or a command pipeline
- Layer and dependency inversions: UI or transport modules that bypass domain seams to hit persistence directly, or cyclic dependencies across domain modules
- God orchestrators: oversized coordinator modules that mix transport, policy, and persistence because vertical domain seams are missing
- Missing policy or transaction seam: scattered authorization checks or manual persistence coordination where one authorization policy or unit-of-work seam belongs.

Include these fields for each foundational candidate:

- Entry-point or module census across the target scope
- Repeated ceremony or dependency inversion counts with exact file paths
- Risk of omitted checks or bypassed seams on new features
- Candidate pipeline or topology seam.

## Synthesizer clustering rules

Merge findings from all active lenses into root-cause clusters before ranking:

1. When hits across lenses stem from the same missing subsystem, pipeline, bypassed module, weak seam, or domain rule, group them.
2. When Lens 1 through 4 hits match a Lens 5 or 6 root cause, merge them into one `Foundational` cluster.
3. Tag every cluster as `Foundational` or `Module` and preserve exact file paths, line ranges, commit hashes, and deduplicated evidence counts.
4. Discard single-instance quirks, cosmetic style complaints, speculative subsystems without codebase symptoms, and clusters that fail `principle-subtract-before-you-add`.
5. Keep only clusters that delete concrete hacks, replace scattered ad-hoc machinery, or close proven failure modes.
6. Rank by architectural leverage, failure-mode severity, and agent-contagion risk. Do not let raw counts of dead code or flag cleanups outrank strong `Foundational` gaps.
7. Apply the active mode filter during selection. In `balanced` mode, rank both altitudes. In `foundational` mode, select only `Foundational` clusters, and in `local` mode, select `Module` clusters.
