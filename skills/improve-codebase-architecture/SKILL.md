---
name: improve-codebase-architecture
description: Scan a codebase for hacks, workarounds, and structural smells, gather evidence for missing abstractions, and design deep modules with structural guardrails.
disable-model-invocation: true
metadata:
  opencode/autoinvoke: "false"
---

# Improve Codebase Architecture

Find accumulated hacks, competing conventions, bloated interfaces, and shallow modules. Then design deep abstractions backed by codebase evidence. The goal is to remove bad precedents so future humans and agents build on clear modules instead of copying workarounds.

## Authority, autonomy, and vocabulary

Apply `principle-never-block-on-the-human` throughout this workflow. Do not invent intermediate checkpoints, pause between discovery and design, or stop with half-finished analysis.

This workflow has at most one pause before production edits so the user can prioritize the proposed work. If the user's request already authorizes implementation, continue directly from design into implementation without pausing. Once implementation starts, finish the full migration wave, delete the legacy path, install the structural guardrail, and prove behavior without extra sign-off pauses.

Read and apply `codebase-design` for the architecture vocabulary (**module**, **interface**, **implementation**, **depth**, **seam**, **adapter**, **leverage**, **locality**) and its principles. Use those terms consistently. Do not substitute "component", "service", "unit", or "boundary".

Read `CONTEXT.md` and relevant ADRs in `docs/adr/` before you explore. Read [execution](../mako/references/execution.md) before you delegate.

## Process

Run Pass 0, Pass 1, and Pass 2 in one continuous run. Do not stop after Pass 0 or Pass 1 to ask which cluster to investigate.

### Pass 0. Build the structural atlas

1. Run [the structural atlas script](scripts/build-atlas.py) on the target repository before you spawn investigators:

```bash
python3 scripts/build-atlas.py <repo-root> [--scope <subdir>] --cache
```

2. Keep the target repository clean. The script is read-only and stores optional cache files only in the user cache directory outside the repository.
3. If the repository already has a fast native graph analyzer installed (such as `knip` or `dependency-cruiser`), collect its compact summary as extra Pass 0 input. Do not install new packages into the target repository.
4. Give every Pass 1 investigator the Pass 0 atlas so each lens starts on real cycles, contagion hubs, hotfix zones, co-change pairs, and detected guardrail tools rather than scanning blindly.

### Pass 1. Discover smells and build evidence clusters

1. Scope the scan before you start. Prioritize observed friction and agent-copy risk, not recent commit dates.
2. Spawn four parallel read-only investigators with the Pass 0 atlas and the briefs in [smell lenses](references/smell-lenses.md). Assign one lens to each investigator: workaround and patch archaeology, precedent drift and bypassed abstractions, scattered domain rules, and shallowness, bloat, and compatibility scar tissue.
3. If delegation is unavailable or prohibited, run the four lenses sequentially and report the fallback.
4. Synthesize investigator hits into root-cause clusters with the rules in [evidence dossier](references/evidence-dossier.md).
5. Apply `principle-subtract-before-you-add` and the deletion test from `codebase-design`. Drop every candidate that adds indirection without deleting hacks, duplicate paths, or scattered branches.
6. Rank surviving clusters by evidence weight and agent-contagion risk. Select the Top recommendation (or the user's named target) and continue directly to Pass 2.

Record these items for every ranked cluster:

- Involved files and domain concepts from `CONTEXT.md`
- Evidence counts (call sites, hotfix commits, competing variants, or escape hatches)
- Agent-contagion rating (`High`, `Medium`, or `Low`)
- Rough target module shape and hacks deleted
- Proposed structural guardrail matched to the repository's detected toolchain
- Recommendation strength (`Strong`, `Worth exploring`, or `Speculative`)
- ADR conflict callout when friction justifies revisiting an existing ADR.

### Pass 2. Triage evidence and derive the abstraction

Run Pass 2 immediately on the Top recommendation (or the user's named target) before you report back. If the user later redirects to a different ranked cluster, run Pass 2 on that cluster in one continuous run.

1. Run `why` on the defensive lines, retries, guards, and workarounds inside the selected cluster.
2. Sort every finding into the three buckets in [evidence dossier](references/evidence-dossier.md): real constraints to absorb behind the interface, accidental hacks to delete, and unresolved product ambiguity.
3. For ambiguities that have a reasonable default, choose the default, record the assumption in the dossier, and keep moving. Flag an unresolved product question only when it materially changes behavior and has no reasonable default.
4. Run `architect` in sketch-only mode with the evidence dossier and the Design It Twice constraints from `codebase-design`. Do not launch a second competing design round outside `architect`.
5. Make sure that the synthesized design passes all five abstraction gates and the completion bans in [evidence dossier](references/evidence-dossier.md).
6. Present the full ranked cluster map and the finished Pass 2 design package together with native harness capabilities. Use concise prose, code snippets, and native diagrams. Do not generate temporary HTML files or launch external browsers unless the user requests an HTML file.

Every Pass 2 design must satisfy these five gates:

- Real call-site fit across three or more messy existing callers with no placeholder ellipses
- Deletion ledger naming every hack, wrapper, and variant removed
- Complete caller migration or legacy quarantine plan per `principle-migrate-callers-then-delete-legacy-apis`
- Concrete structural guardrail grounded in the repository's real toolchain per `principle-encode-lessons-in-structure`
- Interface testability and dependency category per `codebase-design`.

### Prioritization gate and execution handoff

If the user asked for an audit or proposals without authorizing code edits, stop once here so the user can approve the Top proposal or redirect to another cluster.

If the user authorized implementation up front or approves a proposal, hand off immediately to [Refactoring](../mako/playbooks/refactoring.md) with the evidence dossier, synthesized sketch, caller migration plan, and structural guardrail. Complete the full refactor wave, including caller migration, legacy deletion, guardrail installation, and verification, without pausing for intermediate approvals. Do not migrate a small slice and punt the remaining callers to a follow-up PR without an enforced quarantine rule.

### Opt-in grilling

Only run `grilling` when the user explicitly asks for an interactive interview or when the codebase is too early-stage to supply call-site evidence. In that case, walk the decision tree before you sketch the interface.

### Domain model updates

When a new domain concept, sharpened definition, or hard-to-reverse decision settles, apply `domain-modeling` to update `CONTEXT.md` or offer an ADR. Offer an ADR only when the decision is hard to reverse, surprising without context, and the result of a real trade-off.
