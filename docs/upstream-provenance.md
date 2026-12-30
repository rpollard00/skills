# Upstream provenance

## Pinned sources

- [cursor/plugins](https://github.com/cursor/plugins/tree/12d587dfb20741cafc376c42c696c5f6e2a64487), `pstack/`
  - Revision: `12d587dfb20741cafc376c42c696c5f6e2a64487`
  - License: MIT, copyright Lauren Tan
- Same repository, `cursor-team-kit/skills/deslop/`
  - Revision: Same revision
  - License: MIT, copyright 2026 Cursor
- [mattpocock/skills](https://github.com/mattpocock/skills/tree/c55ee46073ed923f86ce59a5eb3b6d895095d1b7)
  - Revision: `c55ee46073ed923f86ce59a5eb3b6d895095d1b7`
  - License: MIT, copyright 2026 Matt Pocock
- [anomalyco/blood](https://github.com/anomalyco/blood/tree/42aa6c61e74f9584e6a5bc9c49c3320597d042a6/skills/blood), `skills/blood/`
  - Revision: `42aa6c61e74f9584e6a5bc9c49c3320597d042a6`
  - License: MIT, copyright 2026 Anomaly
- [anomalyco/bloodshot](https://github.com/anomalyco/bloodshot/tree/49a19046cfadd337fe9e77f89d3808b333a1d7a6/skills/bloodshot), `skills/bloodshot/`
  - Revision: `49a19046cfadd337fe9e77f89d3808b333a1d7a6`
  - License: MIT, copyright 2026 Anomaly

The repository's [MIT License](../LICENSE) covers Reese Pollard's original contributions and adaptations. [Third-party notices](../THIRD_PARTY_NOTICES.md) collects the full upstream copyright and license notices.

Each imported or derived skill directory retains the applicable upstream `LICENSE` for its upstream portions. These notices do not assign authorship of the new contributions to upstream authors. The maintained `refine-ui`, `jj`, and writing skills keep their existing provenance. `ui-design` extracts the reusable discipline and PDF helper from `refine-ui`; it adds no upstream import or licensed book content.

[upstream-imports.json](upstream-imports.json) maps source files to local destinations. Its `sha256` values identify upstream bytes before adaptation, not the final local files. The TypeScript entry point also has a historical `list_format_sha256`, computed from upstream text using `scripts/markdown_lists.py`. That value records the table-to-list conversion baseline. Current tests do not compare adapted prose against these hashes. The manifest is a provenance record, not a generated discovery index or an update mechanism.

## Import boundaries

Pstack supplies the selected investigation, design, review, verification, execution, and principle content. Mako's routing contract and harness reference implement the reviewed decisions. Its playbooks derive from the selected `poteto-mode` playbooks, without importing that router or its excluded orchestration runtime.

`no-comments` retains the upstream reviewer persona with two safety exceptions. Verified negative type tests survive comment cleanup. Constraint guidance stays until replacement enforcement passes. Routine constraint encodings use the caller's existing implementation authority. An unavailable or out-of-scope encoding does not authorize deleting the constraint.

TypeScript guidance adapts the upstream examples and matching principle. The duration example validates finite, nonnegative values instead of claiming that a plain number enforces the invariant. The cast example delegates validation to the repository's existing schema. Metadata, dependency references, and list formatting remain local adaptations.

Matt's imported skills are `codebase-design`, `domain-modeling`, `grilling`, and `improve-codebase-architecture`. `grill-me` implements the documented-grilling composition from `grill-with-docs`; it does not install two competing wrappers.

The unified `bug-fix` skill derives from pstack's bug-fix playbook and the reviewed failing-before/passing-after discipline. General TDD and Matt's broader bug-diagnosis workflow were not imported wholesale.

## Adaptation record

The authoritative selection is [skill-router-decisions.md](skill-router-decisions.md). Major changes are:

- Replace Cursor-only models, tools, transcript paths, authoring dependencies, cloud requirements, and wake loops with discovered harness capabilities.
- Name cross-skill dependencies directly. Use harness lookup with a sibling-path fallback; retain file links for specific references, playbooks, and scripts. Retain owned templates and licenses.
- Keep skills in sibling directories under `skills/`, without category directories. Format prose tables as lists; preserve fenced examples and literal fixtures.
- Compose architect, arena, and Design It Twice without nested candidate orchestration. Keep caller gates.
- Remove architecture recency bias, the five-finding heuristic, and automatic rejection by line count.
- Preserve one bug-fix workflow with separate failing-check and fix history.
- Retain `refine-ui` and the existing writing router. Replace competing prose routes.
- Correct the test-matcher blacklist. Preserve meaningful absence, public-contract, relational, and compile-time tests.
- Restore Poteto's autonomy-first posture: make routine engineering decisions and use evidence-backed defaults without extra approval rounds. Preserve explicit task limits, dangerous-action boundaries, and the checkpoints of deliberately invoked interactive skills.
- Separate harness integration notes from the shared execution rules. Delegate investigation and implementation whenever capable subagents are available, and use independent reviewers where supported; disclose direct or sequential fallback rather than blocking merely because a harness lacks delegation.
- The original adaptation selected jj when present; the VCS experiment below supersedes that routing. Destructive Git reset shortcuts and blanket rebases remain excluded.
- Retain real measurement and queryable forensics without mandating SQLite or an arbitrary attempt count.
- Keep readiness separate from landing, and stack delivery separate from merge authority.
- Preserve Pstack's independent PR readiness lifecycle before stack admission. Transfer monitoring to one stack babysitter after admission. The pinned upstream assigns owner-level babysitting and one babysitter per stack, but leaves this handoff implicit. This adaptation makes the phase boundary explicit.
- Reuse an adequate native decision journal; use the upstream TSV format and helper only as the fallback. Do not duplicate mission state.

No automatic upstream updater is included. Future upgrades require a fresh comparison against these adaptations and the current validation commands. Provenance hashes identify source bytes; they are not active content-preservation checks.

## Focused review against newer pstack

The October 2026 review compared pstack at [df581122cde17e6e27686b5a448bde23e4ad4318](https://github.com/cursor/plugins/tree/df581122cde17e6e27686b5a448bde23e4ad4318/pstack) with the original import. The original manifest pins remain unchanged. These are selective adaptations, not a full upstream upgrade:

- [Benchmark checklist](https://github.com/cursor/plugins/blob/df581122cde17e6e27686b5a448bde23e4ad4318/pstack/skills/benchmark-checklist/SKILL.md): add validity, completed-work, comparison, variability, and end-to-end checks to Hillclimb. Keep the checks independent of tools and fixed sample counts.
- [Architecture red flags](https://github.com/cursor/plugins/blob/df581122cde17e6e27686b5a448bde23e4ad4318/pstack/skills/architect/references/design-red-flags.md): reject importable internals and hand-synchronized lists without generation or consistency checks.
- [TypeScript patterns](https://github.com/cursor/plugins/blob/df581122cde17e6e27686b5a448bde23e4ad4318/pstack/skills/typescript-best-practices/references/patterns.md): replace the incomplete validator-and-cast example with schema-owned parsing. Preserve the existing-library policy.

The constraint, negative-type-test, duration, and premise fixes are local corrections. The premise skill uses a falsifiable hypothesis; actor census applies only to an imbalance hypothesis. Cursor model directives, fixed tool choices, and a second correction workflow remain excluded. Existing upstream license notices still apply.

## October 14 throughput and ownership review

This selective update reviewed pstack at [1e5c90a4](https://github.com/cursor/plugins/tree/1e5c90a4b6f249917bd21fe361b3a2a7deb741b8/pstack). The original import pins and license notices remain unchanged.

- [Verification and ownership changes, ce649c03](https://github.com/cursor/plugins/commit/ce649c03ac3b75b6ae80cbd15b7e2c536caedb5a): run the full swarm at code-ready and after new behavior, redesign, or a large new diff. Rebases, conflict resolutions, and minor fixes get one independent verifier at the new head. Current checks, live proof, and evidence audits remain required.
- [Autopilot-full](https://github.com/cursor/plugins/blob/1e5c90a4b6f249917bd21fe361b3a2a7deb741b8/pstack/skills/poteto-mode/playbooks/autopilot-full.md): replace stuck writers immediately, without confirmed-termination or access-revocation gates. Best-effort stop requests and ownership coordination remain. This deliberate throughput tradeoff accepts overlap risk. Pin publication to the last remote revision the owner pushed or explicitly took over. Stop on unexpected remote changes.
- [Autopilot-stack](https://github.com/cursor/plugins/blob/1e5c90a4b6f249917bd21fe361b3a2a7deb741b8/pstack/skills/poteto-mode/playbooks/autopilot-stack.md): freeze agent writes when operator landing starts. Transfer topology ownership to the landing owner. Mid-landing repairs wait for operator direction.
- [Root-cause signal, 36cecbf2](https://github.com/cursor/plugins/commit/36cecbf2b5089b275254d59cb4612d6f96f00fbd): after deep debugging, propose the cheapest reliable always-on signal for the deciding fact. A proposal does not widen repair authority.

That update retained harness-neutral routing, jj-native publication protections (superseded by the VCS experiment below), meaningful change descriptions, and the active forge's policies, including Azure DevOps. No model slugs, editor requirements, ketchup skill, multi-phase template, or unrelated upstream changes were imported.

## October 15 principle review

These two selective adaptations reviewed pstack at [e5136d82](https://github.com/cursor/plugins/tree/e5136d82418d2db3165ea1050d17577cd618cc05/pstack). The original import pins and license notices remain unchanged.

- [Fix root causes](https://github.com/cursor/plugins/blob/e5136d82418d2db3165ea1050d17577cd618cc05/pstack/skills/principle-fix-root-causes/SKILL.md): distinguish legitimate contract states from impossible internal states. Preserve boundary validation, containment, failure evidence, and the authorized repair scope.
- [Make operations idempotent](https://github.com/cursor/plugins/blob/e5136d82418d2db3165ea1050d17577cd618cc05/pstack/skills/principle-make-operations-idempotent/SKILL.md): reconcile observed and desired state, replacing mandatory PID checks with environment-appropriate ownership and staleness evidence. Preserve valid, live, or uncertain work and require atomicity and deduplication where concurrency calls for them.

## October 18 formal verification and catch-up

These are selective additions. Existing source pins and prior adaptation records remain unchanged. The manifest records each new source revision and its original bytes. Both skills retain the pstack MIT notice.

- [Create formal verification skill, 4382e687](https://github.com/cursor/plugins/blob/4382e687a50b8d2c5ce4d141d001186589cff8d5/pstack/skills/create-formal-verification-skill/SKILL.md): retain property-driven tooling and reproducible project-local verification. Add explicit effort limits, source/model mapping, assumptions, exclusions, and drift review. Replace the unconditional source-mutation claim with evidence appropriate to code-level checks or handwritten models. Negative controls establish sensitivity, not proof by themselves. Preserve findings and isolated scratch work.
- [Ketchup, bc144379](https://github.com/cursor/plugins/blob/bc1443790cc980d0ea857663260a831299884508/pstack/skills/ketchup/SKILL.md): adopt the current-conversation, read-only catch-up and complete decision brief. Include the earlier catch-up scope, current-state checks, alternatives, and missing-history disclosure. Remove the earlier 150-word cap and later fixed recap/item targets. Preserve every pending item and its decision evidence. Replace the mandatory bro voice, fixed visualization tools, and geometry rules with the existing writing guidance and available channel capabilities.

Both skills are explicit-only, with portable OpenCode and Codex metadata. Mako routes to them only for their requested workflows. The formal route does not alter the live-app verification or maintenance contracts. No other upstream changes are included.

## October 19 formal maintenance and unsupported-language fallback

These are selective adaptations, not a full upstream upgrade. The creation-specific manifest pin advances from the October 18 source at `4382e687a50b8d2c5ce4d141d001186589cff8d5` to `6b78e9f4e46c75d1697d837e51f07c2692e60b24`; its earlier source SHA-256 was `5f5c08d6f5787ce18ffc9f018113e9cc6e7ddcc7878aa7ae94ef56978978497b`. The earlier adaptation decisions above still apply. All unrelated manifest pins remain unchanged.

- [Maintain formal verification skill, 7b353f78](https://github.com/cursor/plugins/blob/7b353f78f6ec193bdbe48ed8059444eb09b6878e/pstack/skills/maintain-formal-verification-skill/SKILL.md): add the explicit maintenance route and retain discovery, history review, source-driven mapping updates, preserved findings, and verification-only edit scope. Separate mapping freshness from check results; do not infer a confirmed baseline from the latest verification-file edit. Bound investigation and reruns. Require evidence for an introduction commit, implementation bug, intentional contract change, and source/model correspondence. Preserve unknown or blocked states and distinguish model sensitivity from implementation sensitivity.
- [Create formal verification skill fallback, 6b78e9f4](https://github.com/cursor/plugins/blob/6b78e9f4e46c75d1697d837e51f07c2692e60b24/pstack/skills/create-formal-verification-skill/SKILL.md): adopt generated-input property testing or fuzzing against the real implementation when no suitable verifier supports its language. State that this is testing evidence, not formal proof or exhaustive coverage. Preserve least-cost, property-driven tool choice and the prior adaptation's bounds, evidence, and mutation-safety rules. Do not import the upstream blanket TLA+ default or unconditional source-mutation requirement.

The shared [formal claim and evidence contract](../skills/create-formal-verification-skill/references/formal-contract.md) is a local adaptation used by both routes. The manifest hashes identify the newly reviewed upstream bytes before adaptation. Both skills retain the pstack MIT notice and portable explicit-only discovery metadata. Live-app verification, feature-map maintenance, and ordinary feature or bug-fix gates are unchanged.

## October 28 workflow review

These selective adaptations reviewed pstack at [ab1f702c](https://github.com/cursor/plugins/commit/ab1f702ce8e8b6557edb56b09f52cde8bfb83f17). Original import pins and license notices remain unchanged.

- Autopilot-stack keeps independent PRs outside dependency stacks. Landing authority selects the autopilot route independently of dependency topology. Existing topology ownership, publication leases, operator handoff, and evidence freshness rules remain.
- Arena compares and records a cross-judge verdict only when a judge ran. Otherwise it labels self-review and records unavailable independence. Configured routing and explicit independent-review requirements remain.
- Eval freezes promotion evidence, representative repetitions, uncertainty handling, and resource limits before confirmatory trials. A bounded pilot remains exploratory. The existing Hillclimb measurement guidance governs validity, and inconclusive results remain possible.

Broader review or verification reductions, the run-only Interrogate rewrite, automatic publication cadence, and model-family fallbacks remain excluded. Eval does not adopt the automatic stop rule for spread exceeding effect.

## October 28 recall

- [Recall, ce649c03](https://github.com/cursor/plugins/blob/ce649c03ac3b75b6ae80cbd15b7e2c536caedb5a/pstack/skills/recall/SKILL.md): add the explicit-only route the original selection deferred. Retain scope locking, parallel conversation search, the `why` shared-record sweep, live-state checks, and the brief contract. Replace Cursor transcript paths with discovered harness stores and repository-wide worktree scope. Remove `automate-me`, model and speed directives, and the mandatory `unslop` voice. The skill retains the pstack MIT notice.

## VCS experiment (October 2026)

The experiment mirrors pstack's ordinary Git commands and worktree workflows without adding a version-control selection policy. The standalone Jujutsu skill remains available for explicit user invocation. Other workflow instructions do not mention or route to it. Earlier references above record the historical adaptations, not current routing.

Source inspected: [`cursor/plugins` at `88d47514b82e7c44f00f2b2a72ff6dd12158038c`](https://github.com/cursor/plugins/tree/88d47514b82e7c44f00f2b2a72ff6dd12158038c/pstack). Relevant guidance lives in `pstack/skills/poteto-mode/playbooks/opening-a-pr.md`, `playbooks/hillclimb.md`, `playbooks/session-pickup.md`, `pstack/skills/arena/SKILL.md`, and `pstack/skills/why/references/sources/code-archaeology.md`. The inspected package contains no Jujutsu guidance.

The adaptation retains scoped staging, dirty-work protection, topology ownership, exact publication leases, verification, and recovery. Destructive upstream reset and cleanup shortcuts remain excluded. The updater retains its existing Git and Jujutsu support; this experiment changes agent guidance, not updater backend support.

## November 13 executable adversarial review

This selective adaptation follows pstack's [October 27 adversarial review change](https://github.com/cursor/plugins/commit/ab1f702ce8e8b6557edb56b09f52cde8bfb83f17). The original import manifest and license notices remain unchanged.

`interrogate` now requires adversaries to run probes against real behavior and the lead to reproduce each retained finding independently. Plans and designs use prototypes or probes. Source-only speculation, style judgments, and structural preferences no longer become findings. Unavailable execution becomes a coverage gap, not a pass.

The adaptation preserves configured model routing, explicit invocation, isolation, source snapshots, and rendered UI evidence. It does not import Cursor agent names or arena's candidate-selection stages. Review does not authorize repairs, production probes, or changes to shared user state. Other Mako verification gates remain unchanged.

## December 8 evidence-driven architecture discovery

This local adaptation revises `improve-codebase-architecture` while retaining the original upstream manifest pin and Matt Pocock MIT license notice in `skills/improve-codebase-architecture/LICENSE`.

- Add a read-only Pass 0 structural atlas script (`scripts/build-atlas.py`) using Python 3 stdlib with optional multi-language tree-sitter upgrades and optional user-local caching outside the target repository. It maps module sizes, dependency graphs, Tarjan SCC cycles, fan-in and fan-out hubs, high-DI and boolean-flag bloat suspects, git hotfix and co-change overlays, smell density, and existing guardrail toolchains across C#/.NET/Blazor, TypeScript/JavaScript, Python, Go, and Rust.
- Replace the single organic shallowness scan with four parallel read-only smell investigators in `references/smell-lenses.md` covering workaround archaeology, precedent drift and bypassed abstractions, scattered domain rules, and shallowness, interface bloat, or compatibility scar tissue.
- Replace the default grilling loop with a single-run evidence workflow in `references/evidence-dossier.md` that uses `why` to separate real constraints from accidental hacks, runs `architect` with Design It Twice constraints from `codebase-design`, and delivers both the ranked cluster map and the finished Top recommendation design package (with complete call-site proof, deletion ledger, caller migration or quarantine plan, toolchain-grounded structural guardrail, and explicit anti-shortcut rules) before pausing once for prioritization.
- Apply `principle-never-block-on-the-human` so agents record reasonable defaults instead of stalling, skip the prioritization pause when implementation is already authorized, and complete the full refactor wave autonomously once approved.
- Make `grilling` an explicit user opt-in for interactive exploration or early-stage codebases without call-site history.
- Remove `skills/improve-codebase-architecture/HTML-REPORT.md` and present findings through the active harness's native capabilities instead of writing temporary HTML files.
- Add `skills/principle-encode-lessons-in-structure/references/mechanisms.md` documenting concrete guardrail escalation ladders across C#/.NET/Blazor, TypeScript/JavaScript, Python, Go, Rust, and cross-language tools, plus legacy quarantine allowlists and negative verification checks. The original pstack MIT notice in `skills/principle-encode-lessons-in-structure/LICENSE` remains unchanged.
- Decouple `improve-codebase-architecture` from `domain-modeling` and ADR or glossary authoring, treating existing `docs/adr/` files as historical clues for `why` to verify against current code and git history. Make `domain-modeling` explicit-only across frontmatter, OpenCode metadata, and Codex policy while retaining its upstream Matt Pocock license and `grill-me` composition.
- Broaden `improve-codebase-architecture` discovery to find missing foundational subsystems and macro topology breaks alongside local module smells. Add `balanced`, `foundational`, and `local` altitude modes plus Pass 0 runtime and topology hotspots (infrastructure gaps, entry points, dual-write suspects, fire-and-forget hotspots, and ceremony repetition). Add Lenses 5 and 6 in `references/smell-lenses.md` and the Foundational subsystem contract in `references/evidence-dossier.md`. Retain the upstream manifest pin and Matt Pocock MIT license notice in `skills/improve-codebase-architecture/LICENSE`.
- Add `csharp-best-practices` as an original local explicit-only skill (covered by the repository MIT license) with C#, .NET, Razor, and Blazor patterns (`references/patterns.md`) and a build-time mechanical guardrails guide (`references/guardrails.md`). Tighten `principle-encode-lessons-in-structure/references/mechanisms.md` and `improve-codebase-architecture/references/evidence-dossier.md` to forbid CI-only pipeline steps when local builds, analyzers, linters, or tests can enforce a structural rule.

## December 28 Blood language skill

Import the upstream `blood` skill, its four reference documents, and its example programs from [anomalyco/blood at `42aa6c61`](https://github.com/anomalyco/blood/tree/42aa6c61e74f9584e6a5bc9c49c3320597d042a6/skills/blood). Retain the upstream Anomaly MIT license notice in `skills/blood/LICENSE` and record original upstream file hashes in `docs/upstream-imports.json`.

- Keep `blood` model-invocable across all harnesses without `disable-model-invocation`, `opencode/autoinvoke: "false"`, or `agents/openai.yaml`.
- Convert prose Markdown tables in `SKILL.md` and `references/*.md` to lists per repository formatting rules. Keep "Not" contrasts explicit in `SKILL.md`, keep the CLI command prefix lead-in, and unescape leftover pipe characters inside backticks.
- Wire `blood` into Mako's phase triggers for Blood code, packages, and compiler files.

## December 30 Bloodshot skill

Import the upstream `bloodshot` skill, its reference documents, example films, and `scripts/shot` wrapper from [anomalyco/bloodshot at `49a19046`](https://github.com/anomalyco/bloodshot/tree/49a19046cfadd337fe9e77f89d3808b333a1d7a6/skills/bloodshot). Retain the upstream Anomaly MIT license notice in `skills/bloodshot/LICENSE` and record original upstream file hashes in `docs/upstream-imports.json`.

- Keep `bloodshot` explicit-only across all harnesses: `disable-model-invocation: true`, `opencode/autoinvoke: "false"`, and `agents/openai.yaml` with `allow_implicit_invocation: false`. Its description requires an explicit user invocation and must not trigger on general film, video, or 3D work.
- Rewrite links into the bloodshot repository (`../../`, `../../../`) to pinned GitHub URLs at `49a19046`, since the skill no longer sits inside that repository. Keep intra-skill links (`references/`, `examples/`, `scripts/`, `../SKILL.md`) local.
- Convert prose Markdown tables to lists per repository formatting rules.
- Do not wire `bloodshot` into Mako routing; it loads only on explicit user invocation. Vendor `tools/shot/` (std-only) beside `scripts/shot` and rewrite the wrapper to be self-contained: it resolves `BLOOD_BIN` / `blood-0.0.23` / `~/.blood` / PATH, derives the sibling std-store, and caches the built binary under `${XDG_CACHE_HOME:-~/.cache}/bloodshot/`, rebuilding when vendored sources change. No bloodshot checkout required.
