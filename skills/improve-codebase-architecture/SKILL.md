---
name: improve-codebase-architecture
description: Scan a codebase for hacks, structural smells, and missing foundational subsystems, gather evidence, and design deep modules or subsystems with structural guardrails.
disable-model-invocation: true
metadata:
  opencode/autoinvoke: "false"
---

# Improve Codebase Architecture

Find accumulated hacks, competing conventions, shallow modules, and missing foundational subsystems. Then design deep modules or runtime subsystems backed by codebase evidence. The goal is to remove bad precedents and close structural failure modes so future humans and agents build on clear seams.

## Authority, autonomy, and vocabulary

Apply `principle-never-block-on-the-human` throughout this workflow. Do not invent intermediate checkpoints, pause between discovery and design, or stop with half-finished analysis.

This workflow has at most one pause before production edits so the user can prioritize the proposed work. If the request already authorizes implementation, continue directly from design into implementation. When implementation starts, finish the full migration wave and delete or quarantine the legacy path. Then install the structural guardrail and prove behavior without extra sign-off pauses.

Read and apply `codebase-design` for the architecture vocabulary (**module**, **interface**, **implementation**, **depth**, **seam**, **adapter**, **leverage**, **locality**) and its principles. Use those terms consistently. Do not substitute "component", "service", "unit", or "boundary".

If `CONTEXT.md` exists, read it for domain terms. Treat existing ADRs in `docs/adr/` as historical clues, not as standing constraints. Examine each ADR against current code and git history via `why`. Read [execution](../mako/references/execution.md) before you delegate.

## Altitude and discovery mode

Classify every discovery cluster at one of two altitudes:

- **Foundational:** Missing runtime subsystems, cross-cutting pipelines, or macro topology repairs that span multiple modules or entry points.
- **Module:** Local deep modules, bypassed abstraction repairs, scattered domain rules, flag-bloat removal, or compatibility scar tissue.

Choose one discovery mode from the user request:

- **Balanced (default):** Run all six Pass 1 lenses and tag every cluster as `Foundational` or `Module`. Rank clusters by architectural leverage, failure-mode severity, and agent-contagion risk, not by raw occurrence count alone. If a `Module` cluster wins the Top recommendation, keep the strongest `Foundational` candidate visible in the cluster map. The user can then redirect in one turn.
- **Foundational:** When the user cues broader, structural, or subsystem-level work (for example, "think bigger", "missing subsystems", "foundational architecture", delivery reliability, side effects, eventing, or pipelines), run Lenses 5 and 6 as primary investigators. Run Lenses 1, 2, and 3 only to supply systemic root-cause evidence. Skip standalone Lens 4 dead-code and minor interface-trim hunting unless high-DI or cycle evidence feeds a foundational gap. Select the Top recommendation only from `Foundational` clusters. Put pure `Module` cleanups in a brief secondary note. If no `Foundational` cluster passes the evidence bar, report that no foundational gap has codebase evidence and present the strongest `Module` cluster instead of inventing a speculative subsystem.
- **Local:** When the user asks for quick wins, interface cleanup, or a narrow module scope, run Lenses 1 through 4. Select the Top recommendation from `Module` clusters.

## Process

Run Pass 0, Pass 1, and Pass 2 in one continuous run. Do not stop after Pass 0 or Pass 1 to ask which cluster to investigate.

### Pass 0. Build the structural atlas

1. Run [the structural atlas script](scripts/build-atlas.py) on the target repository before you spawn investigators:

```bash
python3 scripts/build-atlas.py <repo-root> [--scope <subdir>] --cache
```

2. Keep the target repository clean. The script is read-only and stores optional cache files only in the user cache directory outside the repository.
3. If a fast native graph analyzer (such as `knip` or `dependency-cruiser`) is installed, collect its compact summary as extra Pass 0 input. Do not install new packages into the target repository.
4. Give every Pass 1 investigator the Pass 0 atlas so each lens starts from real hotspots. The atlas maps cycles, contagion hubs, hotfix zones, co-change pairs, and guardrail tools. It also maps detected infrastructure packages, capability gaps, entry-point surface, dual-write suspects, fire-and-forget hotspots, and cross-cutting ceremony repetition.

### Pass 1. Discover smells and build evidence clusters

1. Scope the scan and select the discovery mode before you start. Prioritize observed friction, failure modes, and agent-copy risk, not recent commit dates.
2. Spawn parallel read-only investigators for the active lenses in [smell lenses](references/smell-lenses.md) with the Pass 0 atlas. Run six lenses in `balanced` mode, five scoped to systemic evidence in `foundational` mode, or four in `local` mode.
3. If delegation is unavailable or prohibited, run the active lenses sequentially and report the fallback.
4. Synthesize investigator hits into root-cause clusters with the rules in [evidence dossier](references/evidence-dossier.md).
5. Apply `principle-subtract-before-you-add`, `principle-foundational-thinking`, `principle-redesign-from-first-principles`, and the deletion test from `codebase-design`. Reject speculative indirection and cosmetic tweaks. Keep `Foundational` subsystems that replace scattered ad-hoc coordination and close proven failure modes.
6. Rank surviving clusters by architectural leverage, failure-mode severity, evidence weight, and agent-contagion risk. Select the Top recommendation (or the named user target) according to the active mode and continue directly to Pass 2.

Record these items for every ranked cluster:

- Cluster altitude (`Foundational` or `Module`)
- Involved files and domain concepts from `CONTEXT.md`
- Evidence counts (call sites, hotfix commits, competing variants, or escape hatches)
- Agent-contagion rating (`High`, `Medium`, or `Low`)
- Rough target module or subsystem shape
- Hacks deleted, scattered ad-hoc machinery replaced, and failure modes closed
- Proposed structural guardrail matched to the detected toolchain
- Recommendation strength (`Strong`, `Worth exploring`, or `Speculative`).

### Pass 2. Triage evidence and derive the abstraction

Run Pass 2 immediately on the Top recommendation (or the named user target) before you report back. If the user later redirects to another ranked cluster, run Pass 2 on that cluster in one continuous run.

1. Run `why` on the defensive lines, retries, guards, and workarounds inside the selected cluster.
2. Sort every finding into the three buckets in [evidence dossier](references/evidence-dossier.md): absorbed constraints, deleted hacks, and unresolved product ambiguity.
3. When an ambiguity has a reasonable default, choose the default, record the assumption, and continue. When no reasonable default exists and behavior changes materially, flag an unresolved product question.
4. Run `architect` in sketch-only mode with the evidence dossier and the Design It Twice constraints from `codebase-design`. Do not launch a second competing design round outside `architect`.
5. Make sure that the synthesized design passes all five abstraction gates and the completion bans in [evidence dossier](references/evidence-dossier.md).
6. When the selected cluster is `Foundational`, also satisfy the Foundational subsystem contract in [evidence dossier](references/evidence-dossier.md). This contract covers the invariant and failure-mode contract, existing-stack alignment before new external infrastructure, and a quarantined rollout with a bypass guardrail.
7. Present the full ranked cluster map and the finished Pass 2 design package together with native harness capabilities. Use concise prose, code snippets, and native diagrams. Unless the user requests an HTML file, do not generate temporary HTML files or launch external browsers.

Every Pass 2 design must satisfy these five gates:

- Real call-site fit across three or more messy existing callers with no placeholder ellipses
- Deletion and replacement ledger naming every hack, wrapper, variant, or ad-hoc coordination block removed
- Complete caller migration or legacy quarantine plan per `principle-migrate-callers-then-delete-legacy-apis`
- Concrete structural guardrail grounded in the detected toolchain per `principle-encode-lessons-in-structure`
- Interface testability and dependency category per `codebase-design`.

Every `Foundational` Pass 2 design must also satisfy the Foundational subsystem contract in [evidence dossier](references/evidence-dossier.md).

### Prioritization gate and execution handoff

Unless the user explicitly authorized code edits, stop once here. The user can then approve the Top proposal or redirect to another cluster.

If implementation is authorized, hand off immediately with the dossier, synthesized sketch, migration or adoption plan, and structural guardrail:

- For behavior-preserving `Module` deepening, hand off to [Refactoring](../mako/playbooks/refactoring.md).
- When a `Foundational` subsystem adds observable runtime behavior, hand off to [Feature](../mako/playbooks/feature.md).
- For behavior-preserving `Foundational` migrations or large topology restructures, hand off to `figure-it-out`.

Complete the full migration wave, legacy deletion or quarantine, guardrail installation, and verification without extra sign-off pauses. Do not leave unmigrated callers in a follow-up PR without an enforced quarantine rule.

### Opt-in grilling

If the user requests an interactive interview, run `grilling`. If the codebase lacks call-site evidence, also run `grilling`. In that case, walk the decision tree before you sketch the interface.
