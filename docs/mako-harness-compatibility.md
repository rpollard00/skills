# Mako harness compatibility

The bundle contains one directory per skill under one `reese -> <checkout>/skills` symlink. Tests use isolated homes and temporary discovery directories. No model turn or global installation is required.

## Tested capabilities

- Installed pi loader
  - Discovery evidence: All 53 skills through the bundle symlink, no diagnostics; sibling dependency reads resolve, including ui-design's moved references and PDF helper
  - Explicit-only evidence: All hidden skills absent from `formatSkillsForPrompt`; visible skills remain
- Codex CLI 0.158.0
  - Discovery evidence: All 53 enabled skills returned by `skills/list` through both `.agents/skills` and `.codex/skills`
  - Explicit-only evidence: All 46 explicit-only skills absent from `debug prompt-input`; seven model-invoked bundle skills remain
- OpenCode v2.0.15
  - Discovery evidence: All 53 skills returned by the persistent server's skill API through both `.agents/skills` and native configuration roots; dependency reads resolve
  - Explicit-only evidence: All 46 explicit-only skills return `autoinvoke: false`; the installed prompt-filtering implementation excludes that flag
- Antigravity 1.5.29 (ACP server, through T3 Code)
  - Discovery evidence: All 60 skills returned as slash commands by `session/new`, in both a `.gemini` profile and a T3 Code profile selected with `--gemini-dir`. Antigravity's built-in `grill-me` command is listed beside ours
  - Invocation evidence: See [Antigravity copies](#antigravity-copies). With per-skill symlinks, `/mako` was advertised but could not load
  - Explicit-only evidence: Skills with `disable-model-invocation` are absent from the model's `<skills>` list. With the copy policy, `how` is listed and `mako` is not

The OpenCode check does not render a model prompt. Its API result and version-matched source inspection are separate evidence from pi and Codex's rendered-prompt checks.

## Metadata

Shared source metadata preserves the existing Pi, Codex, and OpenCode invocation policies. Claude Code uses the installation adapter described below.

Pi uses:

```yaml
disable-model-invocation: true
```

Codex uses `agents/openai.yaml`:

```yaml
policy:
  allow_implicit_invocation: false
```

OpenCode 2 uses skill frontmatter:

```yaml
metadata:
  opencode/autoinvoke: "false"
```

The explicit-only skills, including `ui-design`, carry all three. At the original import, `refine-ui` received the OpenCode metadata without a body change; it now composes ui-design. A permission denial is not a substitute: explicit-only skills remain available for deliberate loading.

## Claude Code adapter

Claude Code's `disable-model-invocation` blocks agent invocation and subagent preloading. The shared source flag therefore cannot support automatic dependency loading in Claude. See [Claude's skill controls](https://code.claude.com/docs/en/skills#control-who-invokes-a-skill).

The installer generates `.reese-adapter/skills/` under the Claude destination and links individual skills to that bundle. Mako retains the flag. Dependency entrypoints omit it. The source bundle stays unchanged, preserving Pi's behavior. Supporting resources and sibling references remain in the generated bundle.

The manifest records ownership and generated content. Preview and apply refuse local modifications to generated files. Run the installer with `--apply` after source changes to refresh the adapter. Existing source-owned discovery links migrate during apply. `--no-claude` skips this work. No Claude settings file is changed.

Adapter tests establish generated metadata, dependency paths, refresh behavior, and preservation of local edits. They do not establish Claude model compliance or a complete delegated workflow.

Live validation on Claude Code 2.1.283 passed after applying the adapter. Explicit `/mako` invocation loaded the investigation playbook, invoked `how` through the Skill tool, read its explainer reference, and correctly explained a temporary Python fixture. The session had read-only tools, no delegation, and no permission denials. A separate negative probe confirmed that the Skill tool rejects agent invocation of `mako` because its explicit-only flag remains set. Installed validation found all 53 skills and valid resource links; a second apply left files and the manifest unchanged. This establishes the tested dependency-loading path, not a full feature or delegated workflow.

## Repeat the checks

Install the Python tooling dependency in your development environment:

```bash
python3 -m pip install -r scripts/requirements.txt
python3 scripts/validate_skills.py
python3 scripts/markdown_lists.py
python3 -m unittest discover -s tests -v
```

Run installed-harness checks separately:

```bash
node scripts/test-pi-discovery.mjs /absolute/path/to/pi/dist/core/skills.js
python3 scripts/test-codex-discovery.py --location native
python3 scripts/test-codex-discovery.py --location agents
python3 scripts/test-opencode-discovery.py --location native
python3 scripts/test-opencode-discovery.py --location agents
```

The scripts require the named harness locally. Python integration scripts target a POSIX host. The OpenCode script starts a temporary authenticated loopback server, waits for plugin initialization, and stops its process group afterward. Its generated password stays inside the temporary fixture.

## Probe lessons

The early Codex initialization probe did not establish discovery. A later CLI probe exposed a missing `CODEX_HOME` directory in the fixture. The committed check creates it and successfully initializes the server.

OpenCode's API can return an empty list, then built-in skills, before configuration plugins finish loading. One-shot `api --standalone skill.list` returned too early. The committed test waits on a persistent server for the expected bundle inventory, with a fixed timeout.

The installed v2 parser reads `opencode/autoinvoke` and produces the `autoinvoke` field. Its `SkillInstructions.load` path filters `autoinvoke === false`. The published [skills page](https://opencode.ai/docs/skills/) did not document this v2 field during this check.

Codex documentation: [Agent skills](https://developers.openai.com/codex/skills).

## Not established by these tests

- Interactive invocation UI, multi-turn activation, or behavior after compaction.
- Model compliance with routing, approval gates, or selective dependency loading.
- Full delegated feature, review, or autonomous workflows.
- Runtime enforcement of mission-wide completion evidence.

Tune instructions through actual use. Passing metadata and path checks does not establish model compliance; no standing behavioral test suite is maintained.

## Installation state

`scripts/link-skills.sh` previews by default. It validates the bundle and checks common discovery roots before any mutation. `--apply` creates the bundle link; `--migrate-owned-flat` additionally permits removal of matching symlinks owned by this checkout, including dangling targets from the former category layout.

The original 52-skill installation linked `~/.agents/skills/reese` to this checkout's `skills/` directory. Its validation and second installer preview passed without collisions or pending migrations. The ui-design extraction changes source only and does not replace installed links or configuration. Its isolated Pi discovery check passes for 53 skills. Reload the harness to refresh discovery.

The user authorized deleting the four separate copies of `domain-modeling`, `grilling`, `codebase-design`, and `improve-codebase-architecture` without comparison or backup. The installer then replaced the ten repo-owned per-skill aliases under `~/.agents/skills` and `~/.claude/skills` with the shared bundle installation. Unrelated skills and harness configuration files were left untouched. No new Claude-native bundle link was created; the tested targets are pi, Codex, and OpenCode 2.

## Antigravity copies

A slash command in Antigravity does not inline the skill. It only gives the model the path to `<profile>/config/skills/<name>/SKILL.md`. The model must then read that file. Antigravity refuses model reads through a link that leaves the profile (`Matches hardcoded system protection boundary rule`). It also leaves skills with `disable-model-invocation` out of the model's `<skills>` list. Per-skill symlinks therefore passed the discovery check, but `/mako` ran without its instructions on every machine.

The installer now copies each skill into the profile with the Claude adapter policy and records the copies in `.reese-skills.json`. Preview and apply refuse modified copies and foreign manifests. Earlier links to this checkout are replaced on apply.

Live validation on Antigravity 1.5.29 through T3 Code passed on two hosts after the copies replaced the links. Explicit `/mako` read `SKILL.md` and `references/execution.md` from the copy. Through the skill-name lookup it read `how/SKILL.md`, and `how` was in `<skills>`. A rerun of the installer left the copies and the manifest unchanged. This proves the dependency-loading path, not a full delegated workflow.
