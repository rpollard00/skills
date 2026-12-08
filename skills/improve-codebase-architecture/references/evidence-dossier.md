# Evidence dossier

Use this reference to score Pass 1 clusters, triage Pass 2 evidence, and examine candidate abstractions before you present a design.

## Architectural altitude and ranking

Tag every Pass 1 cluster with one altitude:

- **Foundational:** Missing runtime subsystems (such as transactional outboxes, domain eventing, durable background jobs, workflow state machines, or concurrency ownership seams), cross-cutting pipelines, or macro topology repairs across modules or entry points.
- **Module:** Deep modules, bypassed abstraction repairs, scattered domain rules, bloated option flags, or compatibility scar tissue within a narrower module scope.

Rank clusters by architectural leverage, failure-mode severity, and agent-contagion risk rather than raw grep count. Raw counts of dead code or minor trims must not outrank a proven `Foundational` gap that causes data loss or widespread ceremony drift.

When you choose the Top recommendation, apply the active discovery mode:

- **Balanced (default):** Rank both altitudes together. If a `Module` cluster wins the Top recommendation, keep the strongest `Foundational` candidate visible in the cluster map.
- **Foundational:** Select the Top recommendation only from `Foundational` clusters. Record pure `Module` cleanups in a brief secondary note. If no `Foundational` cluster passes the evidence bar, state that no foundational gap has codebase evidence and present the strongest `Module` cluster instead of inventing a speculative subsystem.
- **Local:** Select the Top recommendation from `Module` clusters.

## Agent-contagion rating

Rank clusters by how much future work they corrupt, not only by current ugliness. Assign one rating to each cluster:

- **High.** The bad pattern sits in high-churn areas, top fan-in hubs, or standard feature templates (routes, Blazor pages, UI screens, data hooks, jobs). Agents and engineers copy this area often.
- **Medium.** The area changes regularly or has multiple competing variants, but callers touch it less often.
- **Low.** The friction sits in isolated or rarely touched code with little copy risk.

When you choose the Top recommendation, prefer a `High` contagion cluster over an uglier `Low` contagion cluster.

## Pass 2 evidence triage

Before you sketch an interface, run targeted `why` lookups on the weirdest defensive lines, retries, guards, and legacy branches in the cluster. Treat existing `docs/adr/` files as historical clues to examine against current code and git history, not as standing truth. Sort every piece of evidence into one bucket:

- **Real constraints to absorb.** Proven external quirks, persisted data formats, wire contracts, or deliberate product rules. The new module must handle these behind its interface so callers do not know about them.
- **Accidental hacks to delete.** Symptom patches for internal bugs, defensive checks on impossible internal states, duplicated normalization, and workarounds for missing seams. The new module must eliminate these.
- **Unresolved product ambiguity.** Contradictory behavior across call sites where code, tests, git history, and available records cannot settle the intended rule.

State the evidence source for each item in the first two buckets. When a minor ambiguity has a reasonable default, pick the default, record the assumption, and continue per `principle-never-block-on-the-human`. When no safe default exists and the answer materially changes product behavior, escalate the question.

## Five abstraction gates

Every candidate design in Pass 2 must satisfy all five gates before synthesis finishes.

### 1. Real call-site fit

Show how three or more messy existing callers rewrite onto the proposed interface. Include callers with real edge cases, not trivial ones. Show the complete rewritten call-site logic without placeholder comments such as `// ... existing logic`. If the interface forces a caller to keep an old hack or add a new escape hatch, revise the interface.

### 2. Deletion and replacement ledger

List every concrete artifact that the new module, repaired module, or foundational subsystem removes or replaces:

- Workaround blocks, retry loops, or type and lint escapes deleted
- Shallow wrappers, pass-through layers, or bloated boolean escape flags removed
- Competing variants or bypassed legacy paths eliminated
- Redundant conditionals or synced booleans removed
- Scattered ad-hoc coordination blocks replaced (for example, inline dual writes, fire-and-forget calls, manual locks, or duplicated entry-point ceremony)
- Concrete failure modes closed (for example, silent message loss, partial writes, race conditions, or omitted auth checks).

If the ledger is empty, cosmetic, or speculative without codebase call sites, reject the design under `principle-subtract-before-you-add`.

### 3. Caller migration and precedent eradication

Plan complete removal of the old path under `principle-migrate-callers-then-delete-legacy-apis`.

- **Single-wave migration.** Move every internal caller and delete the legacy path in one coordinated wave. Prefer this whenever feasible so zero bad precedents remain.
- **Quarantined staged migration.** When caller volume makes one wave unsafe, use a staged migration. Name the exact quarantine mechanism that stops agents from copying unmigrated callers. Examples include an explicit legacy directory, a lint or analyzer ban on new imports, or a frozen allowlist enforced in local builds or tests and CI.

Never leave a legacy path silently beside the new module without a quarantine rule.

### 4. Structural guardrail

Inspect the guardrail toolchain detected in Pass 0 before you write this section. Pair the abstraction with the strongest mechanical enforcement the detected toolchain supports per `principle-encode-lessons-in-structure` and its enforcement mechanisms reference. Pick the highest level that fits:

1. **Unrepresentable state in types.** Invalid states or bypasses fail compilation or type-checking.
2. **Build-time analyzer, lint rule, or local test check.** Direct use of the raw helper, escaped type, or banned pattern fails local builds or tests and CI. Name the exact configuration file and rule for this repository (for example, `BannedSymbols.txt` with Roslyn `BannedApiAnalyzers`, `.editorconfig` with `EnforceCodeStyleInBuild`, `NetArchTest.Rules` in `dotnet test`, ESLint `no-restricted-imports`, Biome lint rules, or `dependency-cruiser` rules). For .NET and Blazor repositories, apply `csharp-best-practices`. If local build or test commands can enforce the rule, do not add a CI-only pipeline step.
3. **Canonical module visibility at the seam.** Hide raw helpers behind `internal` visibility, package exports, or unexported module internals so callers receive only the safe module.
4. **Runtime invariant check.** When compile-time or static checks cannot enforce the rule, add a runtime invariant check.

Do not write a vague "add a lint rule" note. Name the exact mechanism and file path. When a static check can enforce the seam, do not rely on prose instructions alone.

### 5. Interface testability

Classify cluster dependencies with `codebase-design` (`in-process`, `local-substitutable`, `ports & adapters`, or `mock`). Make sure that the interface is the test surface:

- Name the behavior tests to write at the new interface.
- Name the shallow unit tests to delete once interface tests pass.
- Do not add a port unless two adapters are justified.

## Foundational subsystem contract

When the selected Pass 2 cluster is `Foundational`, satisfy these four requirements in addition to the five abstraction gates.

### 1. Invariant and failure-mode contract

State the exact runtime invariants that the subsystem guarantees:

- Atomicity and delivery guarantees for dual writes or cross-module side effects
- Idempotency and deduplication rules per `principle-make-operations-idempotent`
- Ordering, decoupling, and retry bounds for async work
- Concurrency isolation and single-owner state rules per `principle-separate-before-serializing-shared-state`
- Mandatory cross-cutting policies enforced across every entry point
- Partial-failure recovery behavior when a step crashes mid-flight.

### 2. Existing-stack alignment

Build on the database, runtime primitives, and packages detected in Pass 0 before you propose new external infrastructure. For example, prefer a transactional table in the existing database or an installed runtime primitive over a new message broker. If a new dependency is necessary, state why the existing stack cannot satisfy the invariant.

### 3. First-principles seam placement

Place the subsystem seam from first principles per `principle-foundational-thinking` and `principle-redesign-from-first-principles`. Do not wrap broken legacy call flows in another indirection layer. Make sure that callers cross one clear seam and cannot silently bypass the invariant.

### 4. Adoption wave with immediate bypass guardrail

When single-wave migration is safe, migrate all affected entry points or producers in one wave. When caller volume or runtime risk makes one wave unsafe, define a quarantined staged rollout across producers or entry points. Pair the rollout with an immediate mechanical guardrail from Gate 4 that blocks new bypasses from day one.

## Disallowed shortcuts

Reject a Pass 2 output or implementation handoff that commits one of these failures:

- Hiding messy edge cases behind `// ... existing logic` placeholders in the before/after caller proof
- Citing smells without exact file paths, line ranges, and real occurrence counts
- Proposing a speculative subsystem without concrete call sites, ad-hoc machinery to replace, and proven failure-mode evidence
- Selecting dead code or tiny interface trims as the Top recommendation in `foundational` mode or ahead of a strong `Foundational` gap
- Listing low-stakes defaults as blocking questions to avoid completing the Pass 2 design package
- Naming a vague guardrail without examining the compiler, analyzer, or lint toolchain of the repository
- Adding CI-only pipeline scripts (`azure-pipelines.yml`, `.github/workflows/*.yml`) for rules that the compiler, analyzer, linter, or local tests can enforce locally
- Leaving partial caller migrations unquarantined across follow-up PRs.

## Presentation format

Present results with the native capabilities of the active harness. Keep prose concise and use exact `codebase-design` and `CONTEXT.md` terminology. When a call graph, dependency collapse, or before/after seam view clarifies a cluster faster than text, use native diagrams (such as Mermaid blocks or harness-rendered visuals).

Deliver the Pass 1 cluster map and the Pass 2 design package for the Top recommendation in one combined response.

### Section 1. Ranked cluster map

1. **Scope, mode, atlas summary, and coverage gaps.** State the scanned scope, active discovery mode, key structural metrics from Pass 0, and unavailable evidence sources.
2. **Ranked candidate clusters.** Order by Top recommendation first. Include cluster altitude (`Foundational` or `Module`), involved files, evidence counts, and contagion rating. Also include target shape, deleted hacks or replaced machinery, concrete guardrail, and recommendation strength. If a `Module` cluster wins in `balanced` mode, highlight the strongest `Foundational` candidate for one-turn redirection.

### Section 2. Top recommendation design package

1. **Evidence triage and assumptions.** Real constraints absorbed, accidental hacks deleted, recorded defaults, and blocking product ambiguities.
2. **Synthesized interface and rationale.** Output from `architect` with `codebase-design` terms, including rejected alternatives.
3. **Foundational subsystem contract (when `Foundational`).** Invariant and failure-mode contract, existing-stack alignment, first-principles seam placement, and adoption wave with an immediate bypass guardrail.
4. **Before/after caller proof.** Three or more real call sites rewritten completely against the new interface.
5. **Deletion and replacement ledger, migration wave, and structural guardrail.** Concrete lists grounded in the detected toolchain, ready to hand to implementation.
