# Evidence dossier

Use this reference to score Pass 1 clusters, triage Pass 2 evidence, and examine candidate abstractions before you present a design.

## Agent-contagion rating

Rank clusters by how much future work they corrupt, not only by current ugliness. Assign one rating to each cluster:

- **High.** The bad pattern sits in high-churn areas, top fan-in hubs, or standard feature templates (routes, Blazor pages, UI screens, data hooks, jobs). Agents and engineers copy this area often.
- **Medium.** The area changes regularly or has multiple competing variants, but callers touch it less often.
- **Low.** The friction sits in isolated or rarely touched code with little copy risk.

Prefer a `High` contagion cluster over an uglier `Low` contagion cluster when you choose the Top recommendation.

## Pass 2 evidence triage

Before you sketch an interface, run targeted `why` lookups on the weirdest defensive lines, retries, guards, and legacy branches in the cluster. Treat existing `docs/adr/` files as historical clues to verify against current code and git history, not as standing truth. Sort every piece of evidence into one bucket:

- **Real constraints to absorb.** Proven external quirks, persisted data formats, wire contracts, or deliberate product rules. The new module must handle these behind its interface so callers do not know about them.
- **Accidental hacks to delete.** Symptom patches for internal bugs, defensive checks on impossible internal states, duplicated normalization, and workarounds for missing seams. The new module must eliminate these.
- **Unresolved product ambiguity.** Contradictory behavior across call sites where code, tests, git history, and available records cannot settle the intended rule.

State the evidence source for each item in the first two buckets. For minor ambiguities in the third bucket that have a reasonable default, pick the default, record the assumption, and continue designing per `principle-never-block-on-the-human`. Escalate a question only when no safe default exists and the answer materially changes product behavior.

## Five abstraction gates

Every candidate design in Pass 2 must satisfy all five gates before synthesis finishes.

### 1. Real call-site fit

Show how three or more messy existing callers rewrite onto the proposed interface. Include callers with real edge cases, not trivial ones. Show the complete rewritten call-site logic without placeholder comments such as `// ... existing logic`. If the interface forces a caller to keep an old hack or add a new escape hatch, revise the interface.

### 2. Deletion ledger

List every concrete artifact that the new or repaired module removes:

- Workaround blocks, retry loops, or type and lint escapes deleted
- Shallow wrappers, pass-through layers, or bloated boolean escape flags removed
- Competing variants or bypassed legacy paths eliminated
- Redundant conditionals or synced booleans removed.

If the ledger is empty or mostly cosmetic, reject the abstraction under `principle-subtract-before-you-add`.

### 3. Caller migration and precedent eradication

Plan complete removal of the old path under `principle-migrate-callers-then-delete-legacy-apis`.

- **Single-wave migration.** Move every internal caller and delete the legacy path in one coordinated wave. Prefer this whenever feasible so zero bad precedents remain.
- **Quarantined staged migration.** Use this only when caller volume makes one wave unsafe. Name the exact quarantine mechanism that stops agents from copying unmigrated callers. Examples include an explicit legacy directory, a lint or analyzer ban on new imports, or a frozen allowlist checked in CI.

Never leave a legacy path silently beside the new module without a quarantine rule.

### 4. Structural guardrail

Inspect the guardrail toolchain detected in Pass 0 before you write this section. Pair the abstraction with the strongest mechanical enforcement the repository's actual toolchain supports per `principle-encode-lessons-in-structure` and its enforcement mechanisms reference. Pick the highest level that fits:

1. **Unrepresentable state in types.** Invalid states or bypasses fail compilation or type-checking.
2. **Static analyzer, lint rule, or CI check.** Direct use of the raw helper, escaped type, or banned pattern fails CI. Name the exact config file and rule for this repository (for example, `BannedSymbols.txt` with Roslyn `BannedApiAnalyzers`, `.editorconfig` analyzer severity, ESLint `no-restricted-imports`, Biome lint rules, or `dependency-cruiser` rules).
3. **Canonical module visibility at the seam.** Hide raw helpers behind `internal` visibility, package exports, or unexported module internals so callers receive only the safe module.
4. **Runtime invariant check.** Use this only when compile-time or static checks cannot enforce the rule.

Do not write a vague "add a lint rule" note. Name the exact mechanism and file path. Do not rely on prose instructions alone when a static check can enforce the seam.

### 5. Interface testability

Classify cluster dependencies with `codebase-design` (`in-process`, `local-substitutable`, `ports & adapters`, or `mock`). Make sure that the interface is the test surface:

- Name the behavior tests to write at the new interface.
- Name the shallow unit tests to delete once interface tests pass.
- Do not add a port unless two adapters are justified.

## Disallowed shortcuts

Reject any Pass 2 output or implementation handoff that commits one of these failures:

- Hiding messy edge cases behind `// ... existing logic` placeholders in the before/after caller proof
- Citing smells without exact file paths, line ranges, and real occurrence counts
- Listing low-stakes defaults as blocking questions to avoid completing the Pass 2 design package
- Naming a vague guardrail without checking the repository's actual compiler, analyzer, or lint toolchain
- Leaving partial caller migrations unquarantined across follow-up PRs.

## Presentation format

Present results with the native capabilities of the active harness. Keep prose concise and use exact `codebase-design` and `CONTEXT.md` terminology. Use native diagrams (such as Mermaid blocks or harness-rendered visuals) when a call graph, dependency collapse, or before/after seam view clarifies a cluster faster than text.

Deliver the Pass 1 cluster map and the Pass 2 design package for the Top recommendation in one combined response.

### Section 1. Ranked cluster map

1. **Scope, atlas summary, and coverage gaps.** State the scanned scope, key structural metrics from Pass 0, and unavailable evidence sources.
2. **Ranked candidate clusters.** Order by Top recommendation first. Include files, evidence counts, contagion rating, target module shape, hacks deleted, concrete structural guardrail, and recommendation strength.

### Section 2. Top recommendation design package

1. **Evidence triage and assumptions.** Real constraints absorbed, accidental hacks deleted, recorded defaults, and blocking product ambiguities.
2. **Synthesized interface and rationale.** Output from `architect` with `codebase-design` terms, including rejected alternatives.
3. **Before/after caller proof.** Three or more real call sites rewritten completely against the new interface.
4. **Deletion ledger, migration wave, and structural guardrail.** Concrete lists grounded in the repository's real toolchain, ready to hand to implementation.
