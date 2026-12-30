from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import importlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


REPO = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO / "scripts"
SCRIPT = SCRIPTS_DIR / "audit_skill_usage.py"
REAL_SKILLS_DIR = REPO / "skills"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import audit_skill_usage as asu  # noqa: E402


FIXED_NOW = datetime(2026, 6, 15, 12, 0, 0, tzinfo=timezone.utc)
FIXED_NOW_ISO = "2026-06-15T12:00:00Z"


def write_text(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def write_jsonl(path: Path, records: list[object]) -> Path:
    lines: list[str] = []
    for rec in records:
        if isinstance(rec, str):
            lines.append(rec)
        else:
            lines.append(json.dumps(rec))
    return write_text(path, "\n".join(lines) + "\n")


def write_zst_jsonl(path: Path, records: list[object]) -> Path | None:
    payload = (
        "\n".join(rec if isinstance(rec, str) else json.dumps(rec) for rec in records)
        + "\n"
    ).encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = asu._has_zstd_support()
    if mode == "stdlib":
        zstd_mod = importlib.import_module("compression.zstd")
        with zstd_mod.open(path, mode="wb") as handle:
            handle.write(payload)
        return path
    if mode == "cli":
        subprocess.run(
            ["zstd", "-q", "-f", "-o", str(path)],
            input=payload,
            check=True,
        )
        return path
    return None


def make_synthetic_skills_dir(root: Path) -> Path:
    skills_dir = root / "skills"

    write_text(
        skills_dir / "mako" / "SKILL.md",
        """---
name: mako
description: Orchestrator workflow.
disable-model-invocation: true
---

# Mako

Use `architect` for design, `writing` for prose, `deslop` for cleanup, and [reflect](../reflect/SKILL.md).

```markdown
Ignore `eval` inside fenced code.
```
""",
    )
    write_text(
        skills_dir / "mako" / "references" / "execution.md",
        "# Execution\n\nFollow **how** conventions.\n",
    )

    write_text(
        skills_dir / "architect" / "SKILL.md",
        """---
name: architect
description: Architecture design skill.
metadata:
  opencode/autoinvoke: "false"
---

# Architect

Reference `writing` when documenting decisions.
""",
    )

    write_text(
        skills_dir / "reflect" / "SKILL.md",
        """---
name: reflect
description: Post-task reflection.
---

# Reflect
""",
    )
    write_text(
        skills_dir / "reflect" / "agents" / "openai.yaml",
        "policy:\n  allow_implicit_invocation: false\n",
    )

    write_text(
        skills_dir / "deslop" / "SKILL.md",
        """---
name: deslop
description: Remove AI slop.
disable-model-invocation: true
---

# Deslop

Read [execution](../mako/references/execution.md) for repo mechanics.
""",
    )

    for name in ("how", "eval"):
        write_text(
            skills_dir / name / "SKILL.md",
            f"""---
name: {name}
description: Explicit skill {name}.
disable-model-invocation: true
---

# {name}
""",
        )

    write_text(
        skills_dir / "writing" / "SKILL.md",
        """---
name: writing
description: Prose router.
---

# Writing

Route to `simple-technical-english` or `unslop`.
""",
    )
    for name in ("simple-technical-english", "unslop", "grilling"):
        write_text(
            skills_dir / name / "SKILL.md",
            f"""---
name: {name}
description: Model-invocable skill {name}.
---

# {name}
""",
        )

    return skills_dir


def make_empty_locations(base: Path) -> asu.StoreLocations:
    return asu.StoreLocations(
        claude_dir=base / "claude_projects",
        codex_dir=base / "codex_home",
        pi_dir=base / "pi_sessions",
        opencode_db=base / "opencode" / "opencode.db",
        antigravity_dirs=(base / "antigravity",),
        t3_db=base / "t3" / "statev2.sqlite",
    )


def make_filters(
    *,
    since: datetime | None = None,
    until: datetime | None = None,
    projects: tuple[str, ...] = (),
    harnesses: tuple[str, ...] = asu.VALID_HARNESSES,
    include_subagents: bool = True,
    top: int = 20,
    redact_paths: bool = False,
    now: datetime = FIXED_NOW,
) -> asu.AuditFilters:
    return asu.AuditFilters(
        since=since,
        until=until,
        projects=projects,
        harnesses=harnesses,
        include_subagents=include_subagents,
        top=top,
        redact_paths=redact_paths,
        now=now,
    )


def location_cli_args(locations: asu.StoreLocations, skills_dir: Path) -> list[str]:
    args = [
        "--skills-dir",
        str(skills_dir),
        "--claude-dir",
        str(locations.claude_dir),
        "--codex-dir",
        str(locations.codex_dir),
        "--pi-dir",
        str(locations.pi_dir),
        "--opencode-db",
        str(locations.opencode_db),
        "--t3-db",
        str(locations.t3_db),
    ]
    for ag_dir in locations.antigravity_dirs:
        args.extend(["--antigravity-dir", str(ag_dir)])
    return args


def run_cli(
    args: list[str], *, home_dir: Path, check: bool = False
) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "HOME": str(home_dir)}
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        env=env,
        capture_output=True,
        text=True,
        check=check,
        timeout=30,
    )


def snapshot_tree(root: Path) -> dict[str, str]:
    snapshot: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            snapshot[path.relative_to(root).as_posix()] = digest
    return snapshot


def create_opencode_v2_db(db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE project (id TEXT PRIMARY KEY, worktree TEXT);
            CREATE TABLE session_v2 (
                id TEXT PRIMARY KEY,
                project_id TEXT,
                parent_id TEXT,
                directory TEXT,
                time_created INTEGER,
                time_updated INTEGER
            );
            CREATE TABLE session_message (
                id TEXT PRIMARY KEY,
                session_id TEXT,
                seq INTEGER,
                role TEXT,
                time_created INTEGER,
                data TEXT
            );
            CREATE TABLE session_part (
                id TEXT PRIMARY KEY,
                session_id TEXT,
                message_id TEXT,
                ordinal INTEGER,
                type TEXT,
                time_created INTEGER,
                data TEXT
            );
            """
        )
        t1 = int(datetime(2026, 6, 10, 10, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)
        t2 = int(datetime(2026, 6, 10, 10, 5, 0, tzinfo=timezone.utc).timestamp() * 1000)
        conn.execute("INSERT INTO project VALUES ('proj-1', '/work/alpha')")
        conn.execute(
            "INSERT INTO session_v2 VALUES ('oc-main', 'proj-1', NULL, NULL, ?, ?)",
            (t1, t2),
        )
        conn.execute(
            "INSERT INTO session_v2 VALUES ('oc-child', 'proj-1', 'oc-main', '/work/alpha', ?, ?)",
            (t1 + 1000, t2),
        )
        conn.execute(
            "INSERT INTO session_message VALUES ('m1', 'oc-main', 1, 'user', ?, '{}')",
            (t1,),
        )
        conn.execute(
            "INSERT INTO session_message VALUES ('m2', 'oc-main', 2, 'assistant', ?, '{}')",
            (t1 + 500,),
        )
        conn.execute(
            "INSERT INTO session_part VALUES ('p1', 'oc-main', 'm1', 1, 'text', ?, ?)",
            (t1, json.dumps({"text": "/mako build feature"})),
        )
        conn.execute(
            "INSERT INTO session_part VALUES ('p2', 'oc-main', 'm2', 2, 'tool', ?, ?)",
            (
                t1 + 500,
                json.dumps(
                    {
                        "tool": "skill",
                        "state": {"input": {"name": "writing"}},
                    }
                ),
            ),
        )
        conn.execute(
            "INSERT INTO session_part VALUES ('p3', 'oc-main', 'm2', 3, 'text', ?, ?)",
            (t1 + 600, json.dumps({"text": "/grilling ignore assistant prose"})),
        )
        conn.execute(
            "INSERT INTO session_message VALUES ('mc1', 'oc-child', 1, 'user', ?, '{}')",
            (t1 + 1000,),
        )
        conn.execute(
            "INSERT INTO session_message VALUES ('mc2', 'oc-child', 2, 'assistant', ?, '{}')",
            (t1 + 1500,),
        )
        conn.execute(
            "INSERT INTO session_part VALUES ('pc1', 'oc-child', 'mc1', 1, 'text', ?, ?)",
            (t1 + 1000, json.dumps({"text": "clean up diff"})),
        )
        conn.execute(
            "INSERT INTO session_part VALUES ('pc2', 'oc-child', 'mc2', 2, 'tool', ?, ?)",
            (
                t1 + 1500,
                json.dumps(
                    {
                        "tool": "read",
                        "state": {"input": {"filePath": "/repo/skills/deslop/SKILL.md"}},
                    }
                ),
            ),
        )
        conn.commit()
    finally:
        conn.close()


def create_opencode_legacy_db(db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE session (
                id TEXT PRIMARY KEY,
                directory TEXT,
                time_created INTEGER,
                time_updated INTEGER
            );
            CREATE TABLE message (
                id TEXT PRIMARY KEY,
                session_id TEXT,
                time_created INTEGER,
                data TEXT
            );
            CREATE TABLE part (
                id TEXT PRIMARY KEY,
                session_id TEXT,
                message_id TEXT,
                time_created INTEGER,
                data TEXT
            );
            """
        )
        t1 = int(datetime(2026, 6, 11, 8, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)
        conn.execute(
            "INSERT INTO session VALUES ('leg-1', '/work/legacy', ?, ?)",
            (t1, t1 + 5000),
        )
        conn.execute(
            "INSERT INTO message VALUES ('lm1', 'leg-1', ?, ?)",
            (t1, json.dumps({"role": "user"})),
        )
        conn.execute(
            "INSERT INTO message VALUES ('lm2', 'leg-1', ?, ?)",
            (t1 + 1000, json.dumps({"role": "assistant"})),
        )
        conn.execute(
            "INSERT INTO part VALUES ('lp1', 'leg-1', 'lm1', ?, ?)",
            (t1, json.dumps({"type": "text", "text": "$writing polish docs"})),
        )
        conn.execute(
            "INSERT INTO part VALUES ('lp2', 'leg-1', 'lm2', ?, ?)",
            (
                t1 + 1000,
                json.dumps(
                    {
                        "type": "tool",
                        "name": "bash",
                        "input": {"command": "cat /repo/skills/unslop/SKILL.md"},
                    }
                ),
            ),
        )
        conn.commit()
    finally:
        conn.close()


def create_antigravity_summaries_db(
    db_path: Path,
    rows: list[tuple[str, str | None, str | None, int, str | None]],
) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE conversation_summaries (
                conversation_id TEXT PRIMARY KEY,
                workspace_uris TEXT,
                parent_conversation_id TEXT,
                nesting_depth INTEGER,
                last_modified_time TEXT
            );
            """
        )
        conn.executemany(
            "INSERT INTO conversation_summaries VALUES (?, ?, ?, ?, ?)",
            rows,
        )
        conn.commit()
    finally:
        conn.close()


def create_t3_db(
    db_path: Path,
    *,
    projects: list[tuple[str, str]],
    threads: list[tuple[str, str | None, str | None, str, str, str | None]],
    provider_threads: list[tuple[str, str | None, str | None, str | None, str | None]],
    subagents: list[tuple[str, str]],
    turn_items: list[tuple[str, int, str, str, str]],
) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE projection_projects (
                project_id TEXT PRIMARY KEY,
                workspace_root TEXT
            );
            CREATE TABLE orchestration_v2_projection_threads (
                thread_id TEXT PRIMARY KEY,
                project_id TEXT,
                default_provider TEXT,
                created_at TEXT,
                updated_at TEXT,
                payload_json TEXT
            );
            CREATE TABLE orchestration_v2_projection_provider_threads (
                thread_id TEXT,
                provider TEXT,
                driver TEXT,
                provider_session_id TEXT,
                payload_json TEXT
            );
            CREATE TABLE orchestration_v2_projection_subagents (
                child_thread_id TEXT,
                thread_id TEXT
            );
            CREATE TABLE orchestration_v2_projection_turn_items (
                thread_id TEXT,
                ordinal INTEGER,
                type TEXT,
                updated_at TEXT,
                payload_json TEXT
            );
            """
        )
        conn.executemany("INSERT INTO projection_projects VALUES (?, ?)", projects)
        conn.executemany(
            "INSERT INTO orchestration_v2_projection_threads VALUES (?, ?, ?, ?, ?, ?)",
            threads,
        )
        conn.executemany(
            "INSERT INTO orchestration_v2_projection_provider_threads VALUES (?, ?, ?, ?, ?)",
            provider_threads,
        )
        conn.executemany(
            "INSERT INTO orchestration_v2_projection_subagents VALUES (?, ?)",
            subagents,
        )
        conn.executemany(
            "INSERT INTO orchestration_v2_projection_turn_items VALUES (?, ?, ?, ?, ?)",
            turn_items,
        )
        conn.commit()
    finally:
        conn.close()


class CatalogLoadingTests(unittest.TestCase):
    def test_real_repo_catalog_counts_and_policies(self) -> None:
        catalog = asu.load_skill_catalog(REAL_SKILLS_DIR)
        expected_dirs = sorted(
            p.parent.name
            for p in REAL_SKILLS_DIR.glob("*/SKILL.md")
            if ".artifacts" not in p.parts
        )
        self.assertEqual(sorted(catalog.skills), expected_dirs)
        self.assertGreaterEqual(len(catalog.skills), 62)
        self.assertEqual(
            catalog.model_invocable_names,
            (
                "blood",
                "codebase-design",
                "grilling",
                "setup-skills-sync",
                "simple-technical-english",
                "unslop",
                "writing",
            ),
        )
        self.assertEqual(
            len(catalog.explicit_only_names),
            len(catalog.skills) - len(catalog.model_invocable_names),
        )

    def test_real_repo_dependency_graph(self) -> None:
        catalog = asu.load_skill_catalog(REAL_SKILLS_DIR)
        mako_deps = catalog.transitive_deps["mako"]
        for expected in (
            "architect",
            "writing",
            "unslop",
            "simple-technical-english",
            "deslop",
            "reflect",
        ):
            self.assertIn(expected, mako_deps)

        self.assertEqual(
            catalog.skills["writing"].direct_deps,
            frozenset({"simple-technical-english", "unslop"}),
        )
        self.assertNotIn("mako", catalog.skills["deslop"].direct_deps)
        self.assertEqual(catalog.transitive_deps["deslop"], frozenset())

    def test_synthetic_catalog_policy_mechanisms_and_dependencies(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            skills_dir = make_synthetic_skills_dir(Path(tmp))
            catalog = asu.load_skill_catalog(skills_dir)

            self.assertTrue(catalog.skills["mako"].explicit_only)
            self.assertTrue(catalog.skills["architect"].explicit_only)
            self.assertTrue(catalog.skills["reflect"].explicit_only)
            self.assertTrue(catalog.skills["deslop"].explicit_only)

            self.assertFalse(catalog.skills["writing"].explicit_only)
            self.assertFalse(catalog.skills["unslop"].explicit_only)
            self.assertFalse(catalog.skills["simple-technical-english"].explicit_only)
            self.assertFalse(catalog.skills["grilling"].explicit_only)

            self.assertEqual(
                catalog.skills["writing"].direct_deps,
                frozenset({"simple-technical-english", "unslop"}),
            )
            self.assertTrue(
                {"architect", "writing", "deslop", "reflect", "how", "unslop", "simple-technical-english"}
                <= catalog.transitive_deps["mako"]
            )
            self.assertNotIn("eval", catalog.transitive_deps["mako"])
            self.assertEqual(catalog.transitive_deps["deslop"], frozenset())

    def test_missing_or_empty_skills_dir_exits_1(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            locations = make_empty_locations(root)
            missing_dir = root / "does-not-exist"
            empty_dir = root / "empty-skills"
            empty_dir.mkdir()

            with self.assertRaises(ValueError):
                asu.load_skill_catalog(missing_dir)
            with self.assertRaises(ValueError):
                asu.load_skill_catalog(empty_dir)

            proc_missing = run_cli(
                location_cli_args(locations, missing_dir),
                home_dir=root,
            )
            self.assertEqual(proc_missing.returncode, 1)
            self.assertIn("error:", proc_missing.stderr)

            proc_empty = run_cli(
                location_cli_args(locations, empty_dir),
                home_dir=root,
            )
            self.assertEqual(proc_empty.returncode, 1)
            self.assertIn("error:", proc_empty.stderr)


class ClaudeStoreTests(unittest.TestCase):
    def test_claude_main_subagent_signals_and_filtering(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            catalog = asu.load_skill_catalog(make_synthetic_skills_dir(root))
            locations = make_empty_locations(root)
            proj_dir = locations.claude_dir / "-work-demo"

            main_path = proj_dir / "sess-claude-1.jsonl"
            write_jsonl(
                main_path,
                [
                    {
                        "type": "api-request-blob",
                        "sessionId": "sess-claude-1",
                        "timestamp": "2026-06-10T10:00:00Z",
                        "body": "/grilling $eval",
                    },
                    {
                        "type": "api-request-shape",
                        "sessionId": "sess-claude-1",
                        "timestamp": "2026-06-10T10:00:01Z",
                        "body": "/how",
                    },
                    {
                        "type": "attachment",
                        "sessionId": "sess-claude-1",
                        "timestamp": "2026-06-10T10:00:02Z",
                        "attachment": {
                            "type": "skill_listing",
                            "skills": ["grilling", "eval", "how"],
                        },
                    },
                    {
                        "type": "user",
                        "sessionId": "sess-claude-1",
                        "cwd": "/work/demo",
                        "isMeta": True,
                        "timestamp": "2026-06-10T10:00:03Z",
                        "message": {
                            "content": "<system-reminder>Use /grilling and $eval</system-reminder>"
                        },
                    },
                    {
                        "type": "user",
                        "sessionId": "sess-claude-1",
                        "cwd": "/work/demo",
                        "timestamp": "2026-06-10T10:01:00Z",
                        "message": {
                            "content": "<command-name>/mako</command-name>\nShip feature"
                        },
                    },
                    {
                        "type": "assistant",
                        "sessionId": "sess-claude-1",
                        "timestamp": "2026-06-10T10:01:10Z",
                        "message": {
                            "content": [
                                {
                                    "type": "text",
                                    "text": "Assistant prose mentioning /eval and $grilling",
                                },
                                {
                                    "type": "tool_use",
                                    "name": "Skill",
                                    "input": {"skill": "writing"},
                                },
                                {
                                    "type": "tool_use",
                                    "name": "Read",
                                    "input": {
                                        "file_path": "/repo/skills/unslop/SKILL.md"
                                    },
                                },
                                {
                                    "type": "tool_use",
                                    "name": "Bash",
                                    "input": {
                                        "command": "cat /repo/skills/simple-technical-english/SKILL.md"
                                    },
                                },
                            ]
                        },
                    },
                    {
                        "type": "user",
                        "sessionId": "sess-claude-1",
                        "timestamp": "2026-06-10T10:01:20Z",
                        "message": {
                            "content": [
                                {
                                    "type": "tool_result",
                                    "content": "/grilling $eval <command-name>/how</command-name>",
                                }
                            ]
                        },
                    },
                    {
                        "type": "attachment",
                        "sessionId": "sess-claude-1",
                        "timestamp": "2026-06-10T10:02:00Z",
                        "attachment": {
                            "type": "invoked_skills",
                            "skills": [
                                "mako",
                                {"name": "architect"},
                                {"path": "/repo/skills/grilling/SKILL.md"},
                            ],
                        },
                    },
                ],
            )

            sub_path = proj_dir / "sess-claude-1" / "subagents" / "agent-sub1.jsonl"
            write_jsonl(
                sub_path,
                [
                    {
                        "type": "user",
                        "sessionId": "sess-claude-1",
                        "agentId": "sub1",
                        "timestamp": "2026-06-10T10:03:00Z",
                        "message": {"content": "Run cleanup pass"},
                    },
                    {
                        "type": "assistant",
                        "sessionId": "sess-claude-1",
                        "agentId": "sub1",
                        "timestamp": "2026-06-10T10:03:10Z",
                        "message": {
                            "content": [
                                {
                                    "type": "tool_use",
                                    "name": "Read",
                                    "input": {
                                        "file_path": "/repo/skills/deslop/SKILL.md"
                                    },
                                }
                            ]
                        },
                    },
                ],
            )

            report = asu.run_audit(catalog, locations, make_filters(harnesses=("claude",)))
            store = report.stores[0]
            self.assertEqual(store.state, "ok")
            self.assertEqual(store.sessions_scanned, 2)
            self.assertEqual(store.sessions_matched, 2)

            by_skill = {(inv.session_id, inv.skill_name): inv for inv in report.invocations}
            self.assertEqual(by_skill[("sess-claude-1", "mako")].kind, "explicit")
            self.assertEqual(by_skill[("sess-claude-1", "writing")].kind, "dependency")
            self.assertEqual(by_skill[("sess-claude-1", "writing")].parent_skill, "mako")
            self.assertEqual(by_skill[("sess-claude-1", "unslop")].kind, "dependency")
            self.assertEqual(by_skill[("sess-claude-1", "unslop")].parent_skill, "writing")
            self.assertEqual(
                by_skill[("sess-claude-1", "simple-technical-english")].parent_skill,
                "writing",
            )
            self.assertEqual(by_skill[("sess-claude-1", "architect")].kind, "dependency")
            self.assertEqual(by_skill[("sess-claude-1", "architect")].source, "claude_attachment")
            self.assertEqual(by_skill[("sess-claude-1", "grilling")].kind, "implicit")
            self.assertEqual(by_skill[("sess-claude-1", "grilling")].source, "claude_attachment")
            self.assertEqual(
                by_skill[("sess-claude-1:agent:sub1", "deslop")].kind, "dependency"
            )
            self.assertEqual(
                by_skill[("sess-claude-1:agent:sub1", "deslop")].parent_skill, "mako"
            )
            invoked_names = {inv.skill_name for inv in report.invocations}
            self.assertNotIn("eval", invoked_names)
            self.assertNotIn("how", invoked_names)


class CodexStoreTests(unittest.TestCase):
    def test_codex_jsonl_zst_signals_and_parent_propagation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            catalog = asu.load_skill_catalog(make_synthetic_skills_dir(root))
            locations = make_empty_locations(root)

            parent_file = (
                locations.codex_dir
                / "sessions"
                / "2026"
                / "06"
                / "10"
                / "rollout-parent.jsonl"
            )
            write_jsonl(
                parent_file,
                [
                    {
                        "type": "session_meta",
                        "timestamp": "2026-06-10T11:00:00Z",
                        "payload": {
                            "id": "codex-parent",
                            "cwd": "/work/codex-proj",
                        },
                    },
                    {
                        "type": "response_item",
                        "timestamp": "2026-06-10T11:00:01Z",
                        "payload": {
                            "type": "message",
                            "role": "developer",
                            "content": [
                                {
                                    "type": "input_text",
                                    "text": "### Available skills\n- $eval\n- /how\n- $grilling",
                                }
                            ],
                        },
                    },
                    {
                        "type": "response_item",
                        "timestamp": "2026-06-10T11:00:05Z",
                        "payload": {
                            "type": "message",
                            "role": "user",
                            "content": [{"type": "input_text", "text": "$mako run plan"}],
                        },
                    },
                    {
                        "type": "response_item",
                        "timestamp": "2026-06-10T11:00:06Z",
                        "payload": {
                            "type": "message",
                            "role": "user",
                            "content": [
                                {
                                    "type": "input_text",
                                    "text": "<skill><name>mako</name><instructions>...</instructions></skill>",
                                }
                            ],
                        },
                    },
                    {
                        "type": "response_item",
                        "timestamp": "2026-06-10T11:00:07Z",
                        "payload": {
                            "type": "message",
                            "role": "assistant",
                            "content": [{"type": "text", "text": "Maybe use $eval or /how"}],
                        },
                    },
                    {
                        "type": "response_item",
                        "timestamp": "2026-06-10T11:00:10Z",
                        "payload": {
                            "type": "custom_tool_call",
                            "name": "exec",
                            "input": 'cmd: "cat /repo/skills/writing/SKILL.md /repo/skills/unslop/SKILL.md"',
                        },
                    },
                    {
                        "type": "response_item",
                        "timestamp": "2026-06-10T11:00:15Z",
                        "payload": {
                            "type": "function_call",
                            "name": "exec_command",
                            "arguments": json.dumps(
                                {
                                    "cmd": "sed -n '1,80p' /repo/skills/simple-technical-english/SKILL.md"
                                }
                            ),
                        },
                    },
                ],
            )

            child_file = (
                locations.codex_dir
                / "sessions"
                / "2026"
                / "06"
                / "10"
                / "rollout-child.jsonl"
            )
            write_jsonl(
                child_file,
                [
                    {
                        "type": "session_meta",
                        "timestamp": "2026-06-10T11:01:00Z",
                        "payload": {
                            "id": "codex-child",
                            "parent_thread_id": "codex-parent",
                        },
                    },
                    {
                        "type": "session_meta",
                        "timestamp": "2026-06-10T11:00:00Z",
                        "payload": {
                            "id": "codex-parent",
                            "cwd": "/work/codex-proj",
                        },
                    },
                    {
                        "type": "response_item",
                        "timestamp": "2026-06-10T11:01:05Z",
                        "payload": {
                            "type": "function_call",
                            "name": "exec_command",
                            "arguments": json.dumps(
                                {"cmd": "cat /repo/skills/deslop/SKILL.md"}
                            ),
                        },
                    },
                ],
            )

            zst_path = locations.codex_dir / "archived_sessions" / "archived-1.jsonl.zst"
            created_zst = write_zst_jsonl(
                zst_path,
                [
                    {
                        "type": "session_meta",
                        "timestamp": "2026-06-10T11:05:00Z",
                        "payload": {
                            "id": "codex-zst-1",
                            "cwd": "/work/codex-proj",
                        },
                    },
                    {
                        "type": "response_item",
                        "timestamp": "2026-06-10T11:05:05Z",
                        "payload": {
                            "type": "message",
                            "role": "user",
                            "content": [{"type": "input_text", "text": "$grilling check"}],
                        },
                    },
                ],
            )

            report = asu.run_audit(catalog, locations, make_filters(harnesses=("codex",)))
            store = report.stores[0]
            self.assertEqual(store.state, "ok")
            expected_sessions = 3 if created_zst is not None else 2
            self.assertEqual(store.sessions_scanned, expected_sessions)
            self.assertEqual(store.skipped_files, 0)

            parent_invs = [i for i in report.invocations if i.session_id == "codex-parent"]
            mako_invs = [i for i in parent_invs if i.skill_name == "mako"]
            self.assertEqual(len(mako_invs), 1)
            self.assertEqual(mako_invs[0].kind, "explicit")

            parent_by_skill = {i.skill_name: i for i in parent_invs}
            self.assertEqual(parent_by_skill["writing"].kind, "dependency")
            self.assertEqual(parent_by_skill["writing"].parent_skill, "mako")
            self.assertEqual(parent_by_skill["unslop"].kind, "dependency")
            self.assertEqual(parent_by_skill["unslop"].parent_skill, "writing")
            self.assertEqual(
                parent_by_skill["simple-technical-english"].parent_skill, "writing"
            )
            self.assertNotIn("eval", parent_by_skill)
            self.assertNotIn("how", parent_by_skill)

            child_invs = [i for i in report.invocations if i.session_id == "codex-child"]
            self.assertEqual(len(child_invs), 1)
            self.assertEqual(child_invs[0].skill_name, "deslop")
            self.assertEqual(child_invs[0].kind, "dependency")
            self.assertEqual(child_invs[0].parent_skill, "mako")

            if created_zst is not None:
                zst_invs = [i for i in report.invocations if i.session_id == "codex-zst-1"]
                self.assertEqual(len(zst_invs), 1)
                self.assertEqual(zst_invs[0].skill_name, "grilling")
                self.assertEqual(zst_invs[0].kind, "explicit")

    def test_codex_zst_skipped_when_zstd_unavailable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            catalog = asu.load_skill_catalog(make_synthetic_skills_dir(root))
            locations = make_empty_locations(root)

            write_jsonl(
                locations.codex_dir / "sessions" / "plain.jsonl",
                [
                    {
                        "type": "session_meta",
                        "timestamp": "2026-06-10T11:00:00Z",
                        "payload": {"id": "codex-plain", "cwd": "/work/a"},
                    }
                ],
            )
            zst_file = locations.codex_dir / "archived_sessions" / "old.jsonl.zst"
            zst_file.parent.mkdir(parents=True, exist_ok=True)
            zst_file.write_bytes(b"fake-zst-bytes")

            with mock.patch.object(asu, "_has_zstd_support", return_value=None):
                report = asu.run_audit(
                    catalog, locations, make_filters(harnesses=("codex",))
                )

            store = report.stores[0]
            self.assertEqual(store.state, "ok")
            self.assertEqual(store.sessions_scanned, 1)
            self.assertEqual(store.skipped_files, 1)
            self.assertTrue(
                any(".jsonl.zst" in note for note in store.notes),
                f"Expected coverage gap note for .jsonl.zst, got {store.notes}",
            )

    def test_codex_corrupt_zst_counted_as_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            catalog = asu.load_skill_catalog(make_synthetic_skills_dir(root))
            locations = make_empty_locations(root)

            write_jsonl(
                locations.codex_dir / "sessions" / "good.jsonl",
                [
                    {
                        "type": "session_meta",
                        "timestamp": "2026-06-10T11:00:00Z",
                        "payload": {"id": "codex-good", "cwd": "/work/a"},
                    }
                ],
            )
            corrupt_zst = locations.codex_dir / "archived_sessions" / "corrupt.jsonl.zst"
            corrupt_zst.parent.mkdir(parents=True, exist_ok=True)
            corrupt_zst.write_bytes(b"not-a-valid-zstd-frame!!!")

            class FakeZstdError(Exception):
                pass

            class FakeZstdModule:
                ZstdError = FakeZstdError

                @staticmethod
                def open(*_args: object, **_kwargs: object) -> object:
                    raise FakeZstdError("corrupt frame")

            with (
                mock.patch.object(asu, "_has_zstd_support", return_value="stdlib"),
                mock.patch.object(
                    asu.importlib, "import_module", return_value=FakeZstdModule
                ),
            ):
                report = asu.run_audit(
                    catalog, locations, make_filters(harnesses=("codex",))
                )
            store = report.stores[0]
            self.assertEqual(store.state, "ok")
            self.assertEqual(store.sessions_scanned, 1)
            self.assertEqual(store.skipped_files, 1)

            fake_proc = mock.MagicMock()
            fake_proc.stdout = mock.MagicMock()
            fake_proc.stdout.__iter__.return_value = iter([])
            fake_proc.wait.return_value = 39
            with mock.patch.object(asu.subprocess, "Popen", return_value=fake_proc):
                with self.assertRaises(OSError):
                    with asu.open_jsonl_lines(corrupt_zst, "cli") as lines:
                        list(lines)

            real_mode = asu._has_zstd_support()
            if real_mode is not None:
                report_real = asu.run_audit(
                    catalog, locations, make_filters(harnesses=("codex",))
                )
                real_store = report_real.stores[0]
                self.assertEqual(real_store.sessions_scanned, 1)
                self.assertEqual(real_store.skipped_files, 1)


class PiStoreTests(unittest.TestCase):
    def test_pi_main_run_subagent_delegate_and_filtering(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            catalog = asu.load_skill_catalog(make_synthetic_skills_dir(root))
            locations = make_empty_locations(root)
            proj_dir = locations.pi_dir / "--work-pi--"

            main_path = proj_dir / "2026-06-10_main.jsonl"
            write_jsonl(
                main_path,
                [
                    {
                        "type": "session",
                        "id": "pi-main",
                        "cwd": "/work/pi",
                        "timestamp": "2026-06-10T12:00:00Z",
                    },
                    {
                        "type": "custom",
                        "timestamp": "2026-06-10T12:00:01Z",
                        "data": {"text": "/eval $how"},
                    },
                    {
                        "type": "message",
                        "timestamp": "2026-06-10T12:00:05Z",
                        "message": {
                            "role": "user",
                            "content": [
                                {
                                    "type": "text",
                                    "text": '<skill name="mako">body</skill>\nAlso /skill:writing',
                                }
                            ],
                        },
                    },
                    {
                        "type": "message",
                        "timestamp": "2026-06-10T12:00:10Z",
                        "message": {
                            "role": "assistant",
                            "content": [
                                {"type": "text", "text": "Prose /eval and $how"},
                                {
                                    "type": "toolCall",
                                    "name": "read",
                                    "arguments": {"path": "/repo/skills/unslop/SKILL.md"},
                                },
                                {
                                    "type": "toolCall",
                                    "name": "bash",
                                    "arguments": {
                                        "command": "cat /repo/skills/simple-technical-english/SKILL.md"
                                    },
                                },
                            ],
                        },
                    },
                    {
                        "type": "message",
                        "timestamp": "2026-06-10T12:00:15Z",
                        "message": {
                            "role": "toolResult",
                            "content": [{"type": "text", "text": "/eval /skill:how"}],
                        },
                    },
                ],
            )

            sub_path = proj_dir / "subagents" / "task-1" / "run-0" / "session.jsonl"
            write_jsonl(
                sub_path,
                [
                    {
                        "type": "session",
                        "id": "pi-run0",
                        "parentSession": str(main_path),
                        "timestamp": "2026-06-10T12:01:00Z",
                    },
                    {
                        "type": "message",
                        "timestamp": "2026-06-10T12:01:05Z",
                        "message": {
                            "role": "assistant",
                            "content": [
                                {
                                    "type": "toolCall",
                                    "name": "read",
                                    "arguments": {"path": "/repo/skills/deslop/SKILL.md"},
                                }
                            ],
                        },
                    },
                ],
            )

            delegate_path = (
                proj_dir / "subagent-artifacts" / "run42_delegate_transcript.jsonl"
            )
            write_jsonl(
                delegate_path,
                [
                    {
                        "runId": "run42",
                        "cwd": "/work/pi",
                        "ts": "2026-06-10T12:02:00Z",
                        "recordType": "message",
                        "role": "user",
                        "text": "/skill:grilling review edge cases",
                    },
                    {
                        "runId": "run42",
                        "ts": "2026-06-10T12:02:05Z",
                        "recordType": "tool_call",
                        "toolName": "read",
                        "arguments": {"path": "/repo/skills/reflect/SKILL.md"},
                    },
                    {
                        "runId": "run42",
                        "ts": "2026-06-10T12:02:06Z",
                        "recordType": "tool_result",
                        "role": "user",
                        "text": "/eval must be ignored",
                    },
                ],
            )

            report = asu.run_audit(catalog, locations, make_filters(harnesses=("pi",)))
            store = report.stores[0]
            self.assertEqual(store.state, "ok")
            self.assertEqual(store.sessions_scanned, 3)
            self.assertEqual(store.sessions_matched, 3)

            by_key = {(i.session_id, i.skill_name): i for i in report.invocations}
            self.assertEqual(by_key[("pi-main", "mako")].kind, "explicit")
            self.assertEqual(by_key[("pi-main", "writing")].kind, "explicit")
            self.assertEqual(by_key[("pi-main", "unslop")].kind, "dependency")
            self.assertEqual(by_key[("pi-main", "unslop")].parent_skill, "writing")
            self.assertEqual(
                by_key[("pi-main", "simple-technical-english")].parent_skill, "writing"
            )
            self.assertEqual(by_key[("pi-run0", "deslop")].kind, "dependency")
            self.assertEqual(by_key[("pi-run0", "deslop")].parent_skill, "mako")
            self.assertEqual(by_key[("delegate:run42", "grilling")].kind, "explicit")
            self.assertEqual(by_key[("delegate:run42", "reflect")].kind, "implicit")

            invoked_names = {i.skill_name for i in report.invocations}
            self.assertNotIn("eval", invoked_names)
            self.assertNotIn("how", invoked_names)


class OpenCodeStoreTests(unittest.TestCase):
    def test_opencode_v2_schema(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            catalog = asu.load_skill_catalog(make_synthetic_skills_dir(root))
            locations = make_empty_locations(root)
            create_opencode_v2_db(locations.opencode_db)

            report = asu.run_audit(
                catalog, locations, make_filters(harnesses=("opencode",))
            )
            store = report.stores[0]
            self.assertEqual(store.state, "ok")
            self.assertEqual(store.sessions_scanned, 2)
            self.assertEqual(store.sessions_matched, 2)

            by_key = {(i.session_id, i.skill_name): i for i in report.invocations}
            self.assertEqual(by_key[("oc-main", "mako")].kind, "explicit")
            self.assertEqual(by_key[("oc-main", "writing")].kind, "dependency")
            self.assertEqual(by_key[("oc-main", "writing")].parent_skill, "mako")
            self.assertEqual(by_key[("oc-child", "deslop")].kind, "dependency")
            self.assertEqual(by_key[("oc-child", "deslop")].parent_skill, "mako")
            self.assertNotIn(("oc-main", "grilling"), by_key)

    def test_opencode_legacy_schema(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            catalog = asu.load_skill_catalog(make_synthetic_skills_dir(root))
            locations = make_empty_locations(root)
            create_opencode_legacy_db(locations.opencode_db)

            report = asu.run_audit(
                catalog, locations, make_filters(harnesses=("opencode",))
            )
            store = report.stores[0]
            self.assertEqual(store.state, "ok")
            self.assertEqual(store.sessions_scanned, 1)
            by_key = {(i.session_id, i.skill_name): i for i in report.invocations}
            self.assertEqual(by_key[("leg-1", "writing")].kind, "explicit")
            self.assertEqual(by_key[("leg-1", "unslop")].kind, "dependency")
            self.assertEqual(by_key[("leg-1", "unslop")].parent_skill, "writing")

    def test_opencode_empty_and_unsupported_schemas(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            catalog = asu.load_skill_catalog(make_synthetic_skills_dir(root))
            locations = make_empty_locations(root)

            locations.opencode_db.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(locations.opencode_db)
            conn.executescript(
                """
                CREATE TABLE session_v2 (id TEXT PRIMARY KEY);
                CREATE TABLE session_message (id TEXT PRIMARY KEY, session_id TEXT);
                CREATE TABLE session_part (id TEXT PRIMARY KEY, session_id TEXT);
                """
            )
            conn.close()
            empty_report = asu.run_audit(
                catalog, locations, make_filters(harnesses=("opencode",))
            )
            self.assertEqual(empty_report.stores[0].state, "empty")

            unsupported_db = root / "opencode" / "unsupported.db"
            conn = sqlite3.connect(unsupported_db)
            conn.execute("CREATE TABLE unrelated (id TEXT PRIMARY KEY)")
            conn.close()
            locations2 = asu.StoreLocations(
                claude_dir=locations.claude_dir,
                codex_dir=locations.codex_dir,
                pi_dir=locations.pi_dir,
                opencode_db=unsupported_db,
                antigravity_dirs=locations.antigravity_dirs,
                t3_db=locations.t3_db,
            )
            unsup_report = asu.run_audit(
                catalog, locations2, make_filters(harnesses=("opencode",))
            )
            self.assertEqual(unsup_report.stores[0].state, "unsupported")


class AntigravityStoreTests(unittest.TestCase):
    def test_antigravity_layouts_summaries_fallback_and_filtering(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            catalog = asu.load_skill_catalog(make_synthetic_skills_dir(root))
            ag_direct = root / "ag-direct"
            ag_acp_root = root / "ag-acp"
            ag_acp_profile = ag_acp_root / "profilehash123" / "antigravity-acp"

            create_antigravity_summaries_db(
                ag_direct / "conversation_summaries.db",
                [
                    (
                        "conv-parent",
                        json.dumps(
                            [
                                "file:///tmp/cache/attachments",
                                "file:///work/ag%20project",
                            ]
                        ),
                        None,
                        0,
                        "2026-06-10T14:00:00Z",
                    ),
                    (
                        "conv-child",
                        None,
                        "conv-parent",
                        1,
                        "2026-06-10T14:05:00Z",
                    ),
                ],
            )
            parent_logs = (
                ag_direct / "brain" / "conv-parent" / ".system_generated" / "logs"
            )
            write_jsonl(
                parent_logs / "transcript_full.jsonl",
                [
                    {
                        "type": "SYSTEM_MESSAGE",
                        "created_at": "2026-06-10T14:00:00Z",
                        "content": "/eval $how",
                    },
                    {
                        "type": "GENERIC",
                        "created_at": "2026-06-10T14:00:01Z",
                        "content": "/grilling",
                        "tool_calls": [
                            {
                                "name": "read_file",
                                "args": {"Path": "/repo/skills/eval/SKILL.md"},
                            }
                        ],
                    },
                    {
                        "type": "USER_INPUT",
                        "created_at": "2026-06-10T14:00:05Z",
                        "content": (
                            "<t3_code_instructions>/eval $how</t3_code_instructions>\n"
                            "<runtime_info>/grilling</runtime_info>\n"
                            "/mako run audit"
                        ),
                    },
                    {
                        "type": "PLANNER_RESPONSE",
                        "created_at": "2026-06-10T14:00:10Z",
                        "tool_calls": [
                            {
                                "name": "read_file",
                                "args": {"Path": "/repo/skills/writing/SKILL.md"},
                            }
                        ],
                    },
                ],
            )
            write_jsonl(
                parent_logs / "transcript.jsonl",
                [
                    {
                        "type": "USER_INPUT",
                        "created_at": "2026-06-10T14:00:05Z",
                        "content": "/eval should not be read",
                    }
                ],
            )
            write_jsonl(
                parent_logs / "chunks" / "chunk_000.jsonl",
                [
                    {
                        "type": "USER_INPUT",
                        "created_at": "2026-06-10T14:00:05Z",
                        "content": "/how should not be read",
                    }
                ],
            )

            child_logs = (
                ag_direct / "brain" / "conv-child" / ".system_generated" / "logs"
            )
            write_jsonl(
                child_logs / "transcript.jsonl",
                [
                    {
                        "type": "USER_INPUT",
                        "created_at": "2026-06-10T14:05:00Z",
                        "content": "Polish prose",
                    },
                    {
                        "type": "PLANNER_RESPONSE",
                        "created_at": "2026-06-10T14:05:05Z",
                        "tool_calls": [
                            {
                                "name": "read_file",
                                "args": {
                                    "Path": json.dumps("/repo/skills/unslop/SKILL.md")
                                },
                            }
                        ],
                    },
                ],
            )

            acp_logs = (
                ag_acp_profile / "brain" / "conv-acp" / ".system_generated" / "logs"
            )
            write_jsonl(
                acp_logs / "transcript.jsonl",
                [
                    {
                        "type": "USER_INPUT",
                        "created_at": "2026-06-10T14:10:00Z",
                        "content": "@grilling check assumptions",
                    }
                ],
            )

            locations = asu.StoreLocations(
                claude_dir=root / "missing-claude",
                codex_dir=root / "missing-codex",
                pi_dir=root / "missing-pi",
                opencode_db=root / "missing-oc.db",
                antigravity_dirs=(ag_direct, ag_acp_root),
                t3_db=root / "missing-t3.sqlite",
            )

            report = asu.run_audit(
                catalog,
                locations,
                make_filters(harnesses=("antigravity",)),
            )
            store = report.stores[0]
            self.assertEqual(store.state, "ok")
            self.assertEqual(store.sessions_scanned, 3)
            self.assertEqual(store.sessions_matched, 3)

            by_key = {(i.session_id, i.skill_name): i for i in report.invocations}
            self.assertEqual(by_key[("conv-parent", "mako")].kind, "explicit")
            self.assertEqual(by_key[("conv-parent", "writing")].kind, "dependency")
            self.assertEqual(by_key[("conv-parent", "writing")].parent_skill, "mako")
            self.assertEqual(by_key[("conv-child", "unslop")].kind, "dependency")
            self.assertEqual(by_key[("conv-child", "unslop")].parent_skill, "writing")
            self.assertEqual(by_key[("conv-acp", "grilling")].kind, "explicit")
            self.assertNotIn(("conv-parent", "eval"), by_key)
            self.assertNotIn(("conv-parent", "how"), by_key)
            self.assertNotIn(("conv-parent", "grilling"), by_key)

            proj_report = asu.run_audit(
                catalog,
                locations,
                make_filters(harnesses=("antigravity",), projects=("/work/ag project",)),
            )
            self.assertEqual(proj_report.sessions_matched, 2)


class T3StoreTests(unittest.TestCase):
    def test_t3_dedup_pruned_cross_store_parent_and_turn_items(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            catalog = asu.load_skill_catalog(make_synthetic_skills_dir(root))
            locations = make_empty_locations(root)

            write_jsonl(
                locations.claude_dir / "-work-alpha" / "native-claude-parent.jsonl",
                [
                    {
                        "type": "user",
                        "sessionId": "native-claude-parent",
                        "cwd": "/work/alpha",
                        "timestamp": "2026-06-12T09:00:00Z",
                        "message": {"content": "/mako orchestrate"},
                    }
                ],
            )

            create_t3_db(
                locations.t3_db,
                projects=[("p1", "/work/t3")],
                threads=[
                    (
                        "t3-dup-parent",
                        None,
                        "claudeAgent",
                        "2026-06-12T09:00:00Z",
                        "2026-06-12T09:05:00Z",
                        json.dumps({}),
                    ),
                    (
                        "t3-sub-child",
                        None,
                        "claudeAgent",
                        "2026-06-12T09:02:00Z",
                        "2026-06-12T09:04:00Z",
                        json.dumps({}),
                    ),
                    (
                        "t3-pruned-only",
                        "p1",
                        "codex",
                        "2026-06-12T10:00:00Z",
                        "2026-06-12T10:10:00Z",
                        json.dumps({}),
                    ),
                ],
                provider_threads=[
                    (
                        "t3-dup-parent",
                        "claudeAgent",
                        "claudeAgent",
                        None,
                        json.dumps(
                            {
                                "nativeThreadRef": {
                                    "driver": "claudeAgent",
                                    "nativeId": "native-claude-parent",
                                }
                            }
                        ),
                    ),
                    (
                        "t3-pruned-only",
                        "codex",
                        "codex",
                        "deleted-codex-session-id",
                        json.dumps(
                            {
                                "nativeThreadRef": {
                                    "driver": "codex",
                                    "nativeId": "deleted-codex-session-id",
                                }
                            }
                        ),
                    ),
                ],
                subagents=[("t3-sub-child", "t3-dup-parent")],
                turn_items=[
                    (
                        "t3-dup-parent",
                        1,
                        "user_message",
                        "2026-06-12T09:00:00Z",
                        json.dumps({"text": "/mako orchestrate"}),
                    ),
                    (
                        "t3-sub-child",
                        1,
                        "user_message",
                        "2026-06-12T09:02:00Z",
                        json.dumps({"text": "Run cleanup"}),
                    ),
                    (
                        "t3-sub-child",
                        2,
                        "dynamic_tool",
                        "2026-06-12T09:02:10Z",
                        json.dumps(
                            {
                                "toolName": "read_file",
                                "input": {"Path": "/repo/skills/deslop/SKILL.md"},
                            }
                        ),
                    ),
                    (
                        "t3-pruned-only",
                        1,
                        "user_message",
                        "2026-06-12T10:00:00Z",
                        json.dumps({"text": "$writing draft notes"}),
                    ),
                    (
                        "t3-pruned-only",
                        2,
                        "dynamic_tool",
                        "2026-06-12T10:01:00Z",
                        json.dumps(
                            {
                                "toolName": "skill",
                                "input": {"name": "unslop"},
                            }
                        ),
                    ),
                    (
                        "t3-pruned-only",
                        3,
                        "command_execution",
                        "2026-06-12T10:02:00Z",
                        json.dumps(
                            {
                                "input": {
                                    "command": "cat /repo/skills/simple-technical-english/SKILL.md"
                                }
                            }
                        ),
                    ),
                    (
                        "t3-pruned-only",
                        4,
                        "output",
                        "2026-06-12T10:02:05Z",
                        json.dumps({"text": "/eval $how"}),
                    ),
                    (
                        "t3-pruned-only",
                        5,
                        "reasoning",
                        "2026-06-12T10:02:06Z",
                        json.dumps({"text": "/grilling $eval"}),
                    ),
                    (
                        "t3-pruned-only",
                        6,
                        "assistant_message",
                        "2026-06-12T10:02:07Z",
                        json.dumps({"text": "/how $eval"}),
                    ),
                ],
            )

            report = asu.run_audit(
                catalog, locations, make_filters(harnesses=("claude", "t3"))
            )
            stores = {s.harness: s for s in report.stores}
            self.assertEqual(stores["claude"].sessions_matched, 1)
            self.assertEqual(stores["t3"].state, "ok")
            self.assertEqual(stores["t3"].sessions_deduplicated, 1)
            self.assertEqual(stores["t3"].sessions_scanned, 2)
            self.assertEqual(stores["t3"].sessions_matched, 2)

            mako_invs = [i for i in report.invocations if i.skill_name == "mako"]
            self.assertEqual(len(mako_invs), 1)
            self.assertEqual(mako_invs[0].harness, "claude")

            by_key = {
                (i.harness, i.session_id, i.skill_name): i for i in report.invocations
            }
            sub_deslop = by_key[("t3", "t3-sub-child", "deslop")]
            self.assertEqual(sub_deslop.kind, "dependency")
            self.assertEqual(sub_deslop.parent_skill, "mako")

            self.assertEqual(
                by_key[("t3", "t3-pruned-only", "writing")].kind, "explicit"
            )
            self.assertEqual(
                by_key[("t3", "t3-pruned-only", "unslop")].kind, "dependency"
            )
            self.assertEqual(
                by_key[("t3", "t3-pruned-only", "unslop")].parent_skill, "writing"
            )
            self.assertEqual(
                by_key[("t3", "t3-pruned-only", "simple-technical-english")].kind,
                "dependency",
            )
            self.assertEqual(
                by_key[("t3", "t3-pruned-only", "simple-technical-english")].parent_skill,
                "writing",
            )

            invoked_names = {i.skill_name for i in report.invocations}
            self.assertNotIn("eval", invoked_names)
            self.assertNotIn("how", invoked_names)
            self.assertNotIn("grilling", invoked_names)

            proj_report = asu.run_audit(
                catalog,
                locations,
                make_filters(harnesses=("claude", "t3"), projects=("/work/alpha",)),
            )
            proj_keys = {
                (i.harness, i.session_id, i.skill_name): i
                for i in proj_report.invocations
            }
            self.assertIn(("t3", "t3-sub-child", "deslop"), proj_keys)
            self.assertEqual(
                proj_keys[("t3", "t3-sub-child", "deslop")].kind, "dependency"
            )
            self.assertNotIn(("t3", "t3-pruned-only", "writing"), proj_keys)


class ClassificationAndHealthTests(unittest.TestCase):
    def test_most_recent_parent_same_turn_dedup_and_later_turn_rules(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            catalog = asu.load_skill_catalog(make_synthetic_skills_dir(Path(tmp)))
            t = datetime(2026, 6, 10, 10, 0, 0, tzinfo=timezone.utc)
            session = asu.SessionRecord(
                harness="codex",
                session_id="s1",
                native_id="s1",
                parent_session_id=None,
                is_subagent=False,
                cwd="/work/app",
                first_activity=t,
                last_activity=t,
                signals=(
                    asu.RawSignal(1, t, "mako", "explicit", "user_dollar"),
                    asu.RawSignal(1, t, "mako", "model", "file_read"),
                    asu.RawSignal(1, t, "writing", "model", "file_read"),
                    asu.RawSignal(1, t, "unslop", "model", "file_read"),
                    asu.RawSignal(2, t, "mako", "model", "file_read"),
                    asu.RawSignal(2, t, "writing", "model", "file_read"),
                    asu.RawSignal(2, t, "reflect", "explicit", "user_slash"),
                    asu.RawSignal(2, t, "reflect", "model", "file_read"),
                    asu.RawSignal(3, t, "grilling", "model", "file_read"),
                ),
                source_path="/tmp/s1.jsonl",
            )

            invs, _ = asu.classify_session(session, catalog, ())
            summary = [(i.skill_name, i.kind, i.parent_skill, i.turn_index) for i in invs]
            self.assertEqual(
                summary,
                [
                    ("mako", "explicit", None, 1),
                    ("writing", "dependency", "mako", 1),
                    ("unslop", "dependency", "writing", 1),
                    ("reflect", "explicit", None, 2),
                    ("grilling", "implicit", None, 3),
                ],
            )

    def test_model_invocable_health_and_unexpected_implicit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            catalog = asu.load_skill_catalog(make_synthetic_skills_dir(root))
            locations = make_empty_locations(root)
            proj_dir = locations.claude_dir / "-work-health"

            session_specs = [
                ("s1", "hello", ["unslop", "writing", "grilling", "how"]),
                ("s2", "hello", ["unslop", "writing", "grilling"]),
                ("s3", "hello", ["writing", "grilling"]),
                ("s4", "hello", ["writing"]),
                ("s5", "<command-name>/mako</command-name>", ["deslop"]),
                ("s6", "plain chat", []),
                ("s7", "plain chat", []),
            ]
            for sid, user_text, read_skills in session_specs:
                write_jsonl(
                    proj_dir / f"{sid}.jsonl",
                    [
                        {
                            "type": "user",
                            "sessionId": sid,
                            "cwd": "/work/health",
                            "timestamp": "2026-06-12T10:00:00Z",
                            "message": {"content": user_text},
                        },
                        {
                            "type": "assistant",
                            "sessionId": sid,
                            "timestamp": "2026-06-12T10:00:05Z",
                            "message": {
                                "content": [
                                    {
                                        "type": "tool_use",
                                        "name": "Read",
                                        "input": {
                                            "file_path": f"/repo/skills/{skill}/SKILL.md"
                                        },
                                    }
                                    for skill in read_skills
                                ]
                            },
                        },
                    ],
                )

            report = asu.run_audit(catalog, locations, make_filters(harnesses=("claude",)))
            health = {h.name: h for h in report.model_invocable_health}
            self.assertEqual(health["writing"].status, "noisy")
            self.assertEqual(health["writing"].implicit, 4)
            self.assertAlmostEqual(health["writing"].session_rate, round(4 / 7, 4))

            self.assertEqual(health["grilling"].status, "active")
            self.assertEqual(health["grilling"].implicit, 3)
            self.assertAlmostEqual(health["grilling"].session_rate, round(3 / 7, 4))

            self.assertEqual(health["unslop"].status, "active")
            self.assertEqual(health["unslop"].implicit, 2)
            self.assertEqual(health["unslop"].dependency, 0)

            self.assertEqual(health["simple-technical-english"].status, "unused")
            self.assertEqual(health["simple-technical-english"].sessions, 0)

            unexpected_names = [m.name for m in report.unexpected_implicit]
            self.assertEqual(unexpected_names, ["how"])
            self.assertNotIn("deslop", unexpected_names)

    def test_subagent_reading_parent_active_explicit_skill_is_dependency(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            catalog = asu.load_skill_catalog(make_synthetic_skills_dir(root))
            locations = make_empty_locations(root)
            proj_dir = locations.claude_dir / "-work-sub"

            write_jsonl(
                proj_dir / "parent-1.jsonl",
                [
                    {
                        "type": "user",
                        "sessionId": "parent-1",
                        "cwd": "/work/sub",
                        "timestamp": "2026-06-12T10:00:00Z",
                        "message": {"content": "<command-name>/mako</command-name>"},
                    }
                ],
            )
            write_jsonl(
                proj_dir / "parent-1" / "subagents" / "agent-s1.jsonl",
                [
                    {
                        "type": "user",
                        "sessionId": "parent-1",
                        "agentId": "s1",
                        "cwd": "/work/sub",
                        "timestamp": "2026-06-12T10:01:00Z",
                        "message": {"content": "Re-read parent instructions"},
                    },
                    {
                        "type": "assistant",
                        "sessionId": "parent-1",
                        "agentId": "s1",
                        "timestamp": "2026-06-12T10:01:05Z",
                        "message": {
                            "content": [
                                {
                                    "type": "tool_use",
                                    "name": "Read",
                                    "input": {"file_path": "/repo/skills/mako/SKILL.md"},
                                }
                            ]
                        },
                    },
                ],
            )

            report = asu.run_audit(catalog, locations, make_filters(harnesses=("claude",)))
            by_key = {(i.session_id, i.skill_name): i for i in report.invocations}
            sub_inv = by_key[("parent-1:agent:s1", "mako")]
            self.assertEqual(sub_inv.kind, "dependency")
            self.assertEqual(sub_inv.parent_skill, "mako")
            self.assertEqual(report.unexpected_implicit, ())


class FalsePositiveFilteringTests(unittest.TestCase):
    def test_casual_prose_code_paths_emails_scoped_pkgs_and_unknown_skills(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            catalog = asu.load_skill_catalog(make_synthetic_skills_dir(Path(tmp)))
            t = FIXED_NOW

            false_positive_prompts = [
                "Please explain how writing works in this codebase.",
                "We should architect the eval pipeline carefully.",
                "Inline code `$mako`, `/how`, `@writing`, and `/skill:grilling` should be ignored.",
                "```bash\n$mako\n/how\n@writing\n/skill:unslop\n```",
                "~~~\n$mako\n/how\n@writing\n~~~",
                "Check /tmp/how and skills/writing/SKILL.md in the repo.",
                "Contact a@writing.com or install @eval/core.",
                "/unknown $foo @unknown /skill:missing",
                "/tmp/how at line start is a path, not a slash command.",
                "@eval/core at line start is a scoped npm package.",
            ]
            for prompt in false_positive_prompts:
                signals = asu.extract_explicit_signals(prompt, 1, t, catalog)
                self.assertEqual(
                    signals,
                    [],
                    f"Unexpected explicit signal extracted from: {prompt!r} -> {signals}",
                )

            self.assertIsNone(
                asu.extract_skill_from_path("/repo/skills/unknown/SKILL.md", catalog)
            )
            self.assertEqual(
                asu.extract_tool_signals("Skill", {"skill": "unknown"}, 1, t, catalog),
                [],
            )

    def test_non_read_shell_commands_and_edit_write_tools(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            catalog = asu.load_skill_catalog(make_synthetic_skills_dir(Path(tmp)))
            t = FIXED_NOW

            non_read_commands = [
                "git diff skills/mako/SKILL.md",
                "git status skills/mako/SKILL.md",
                "ls -la skills/mako/SKILL.md",
                "rg TODO skills/mako/SKILL.md",
                "sed -i 's/foo/bar/' skills/mako/SKILL.md",
                "sed -i.bak 's/foo/bar/' skills/mako/SKILL.md",
                "python3 scripts/validate_skills.py skills/mako/SKILL.md",
                "python3 scripts/link_skills.py skills/mako/SKILL.md",
            ]
            for cmd in non_read_commands:
                self.assertEqual(
                    asu.extract_skills_from_shell_command(cmd, catalog),
                    [],
                    f"Non-read shell command should be ignored: {cmd!r}",
                )

            for tool_name in ("edit_file", "write_file", "Edit", "Write", "MultiEdit"):
                self.assertEqual(
                    asu.extract_tool_signals(
                        tool_name,
                        {"file_path": "/repo/skills/mako/SKILL.md", "Path": "/repo/skills/mako/SKILL.md"},
                        1,
                        t,
                        catalog,
                    ),
                    [],
                )

            self.assertEqual(
                asu.extract_skills_from_shell_command(
                    "cat /repo/skills/mako/SKILL.md", catalog
                ),
                ["mako"],
            )

    def test_exec_input_preserves_utf8_characters(self) -> None:
        double_quoted = r'cmd: "cat \"/tmp/café/日本語/skills/mako/SKILL.md\""'
        self.assertEqual(
            asu.extract_commands_from_exec_input(double_quoted),
            ['cat "/tmp/café/日本語/skills/mako/SKILL.md"'],
        )
        single_quoted = r"command: 'cat \'/tmp/café/日本語/skills/mako/SKILL.md\''"
        self.assertEqual(
            asu.extract_commands_from_exec_input(single_quoted),
            ["cat '/tmp/café/日本語/skills/mako/SKILL.md'"],
        )


class CliFilteringFormattingResilienceTests(unittest.TestCase):
    def _populate_all_six_stores(self, root: Path) -> tuple[Path, asu.StoreLocations]:
        skills_dir = make_synthetic_skills_dir(root)
        locations = make_empty_locations(root)

        write_jsonl(
            locations.claude_dir / "-work-alpha" / "claude-span.jsonl",
            [
                {
                    "type": "user",
                    "sessionId": "claude-span",
                    "cwd": "/work/alpha",
                    "timestamp": "2026-05-01T10:00:00Z",
                    "message": {"content": "<command-name>/mako</command-name>"},
                },
                {
                    "type": "user",
                    "sessionId": "claude-span",
                    "cwd": "/work/alpha",
                    "timestamp": "2026-06-12T10:00:00Z",
                    "message": {"content": "/writing draft"},
                },
                {
                    "type": "assistant",
                    "sessionId": "claude-span",
                    "timestamp": "2026-06-12T10:01:00Z",
                    "message": {
                        "content": [
                            {
                                "type": "tool_use",
                                "name": "Read",
                                "input": {"file_path": "/repo/skills/eval/SKILL.md"},
                            }
                        ]
                    },
                },
            ],
        )
        write_jsonl(
            locations.claude_dir
            / "-work-alpha"
            / "claude-span"
            / "subagents"
            / "agent-a1.jsonl",
            [
                {
                    "type": "user",
                    "sessionId": "claude-span",
                    "agentId": "a1",
                    "cwd": "/work/alpha",
                    "timestamp": "2026-06-12T10:02:00Z",
                    "message": {"content": "cleanup"},
                },
                {
                    "type": "assistant",
                    "sessionId": "claude-span",
                    "agentId": "a1",
                    "timestamp": "2026-06-12T10:02:05Z",
                    "message": {
                        "content": [
                            {
                                "type": "tool_use",
                                "name": "Read",
                                "input": {"file_path": "/repo/skills/deslop/SKILL.md"},
                            }
                        ]
                    },
                },
            ],
        )

        write_jsonl(
            locations.codex_dir / "sessions" / "2026" / "06" / "13" / "codex-1.jsonl",
            [
                {
                    "type": "session_meta",
                    "timestamp": "2026-06-13T10:00:00Z",
                    "payload": {"id": "codex-1", "cwd": "/work/beta"},
                },
                {
                    "type": "response_item",
                    "timestamp": "2026-06-13T10:00:05Z",
                    "payload": {
                        "type": "message",
                        "role": "user",
                        "content": [{"type": "input_text", "text": "$grilling review"}],
                    },
                },
            ],
        )

        write_jsonl(
            locations.pi_dir / "--work-alpha--" / "pi-1.jsonl",
            [
                {
                    "type": "session",
                    "id": "pi-1",
                    "cwd": "/work/alpha",
                    "timestamp": "2026-06-13T11:00:00Z",
                },
                {
                    "type": "message",
                    "timestamp": "2026-06-13T11:00:05Z",
                    "message": {
                        "role": "user",
                        "content": [{"type": "text", "text": "/skill:how explain"}],
                    },
                },
            ],
        )

        create_opencode_v2_db(locations.opencode_db)

        ag_root = locations.antigravity_dirs[0]
        create_antigravity_summaries_db(
            ag_root / "conversation_summaries.db",
            [
                (
                    "ag-1",
                    json.dumps(["file:///work/beta"]),
                    None,
                    0,
                    "2026-06-14T10:00:00Z",
                )
            ],
        )
        write_jsonl(
            ag_root / "brain" / "ag-1" / ".system_generated" / "logs" / "transcript_full.jsonl",
            [
                {
                    "type": "USER_INPUT",
                    "created_at": "2026-06-14T10:00:00Z",
                    "content": "@reflect summarize",
                }
            ],
        )

        create_t3_db(
            locations.t3_db,
            projects=[("p-beta", "/work/beta")],
            threads=[
                (
                    "t3-only",
                    "p-beta",
                    "codex",
                    "2026-06-14T11:00:00Z",
                    "2026-06-14T11:05:00Z",
                    json.dumps({"worktreePath": "/work/beta"}),
                )
            ],
            provider_threads=[],
            subagents=[],
            turn_items=[
                (
                    "t3-only",
                    1,
                    "user_message",
                    "2026-06-14T11:00:00Z",
                    json.dumps({"text": "$architect design"}),
                )
            ],
        )

        return skills_dir, locations

    def test_time_window_filters_and_spanning_session(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skills_dir, locations = self._populate_all_six_stores(root)
            base = location_cli_args(locations, skills_dir)

            proc = run_cli(
                [
                    *base,
                    "--harness",
                    "claude",
                    "--no-subagents",
                    "--days",
                    "7",
                    "--now",
                    FIXED_NOW_ISO,
                    "--format",
                    "json",
                ],
                home_dir=root,
                check=True,
            )
            data = json.loads(proc.stdout)
            skill_names = {s["name"] for s in data["skills"]}
            self.assertIn("writing", skill_names)
            self.assertIn("eval", skill_names)
            self.assertNotIn("mako", skill_names)

            proc_range = run_cli(
                [
                    *base,
                    "--since",
                    "2026-06-14",
                    "--until",
                    "2026-06-14",
                    "--now",
                    FIXED_NOW_ISO,
                    "--format",
                    "json",
                ],
                home_dir=root,
                check=True,
            )
            data_range = json.loads(proc_range.stdout)
            self.assertEqual(
                {s["name"] for s in data_range["skills"]}, {"reflect", "architect"}
            )

            bad_combos = [
                ["--days", "7", "--since", "2026-06-01"],
                ["--since", "2026-06-15", "--until", "2026-06-01"],
                ["--days", "0"],
            ]
            for extra in bad_combos:
                bad = run_cli([*base, *extra], home_dir=root)
                self.assertEqual(bad.returncode, 2)

    def test_project_harness_subagent_top_and_redact_filters(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skills_dir, locations = self._populate_all_six_stores(root)
            base = location_cli_args(locations, skills_dir)

            p_proj = run_cli(
                [*base, "--project", "/work/beta", "--now", FIXED_NOW_ISO, "--format", "json"],
                home_dir=root,
                check=True,
            )
            p_cwd = run_cli(
                [*base, "--cwd", "/work/beta", "--now", FIXED_NOW_ISO, "--format", "json"],
                home_dir=root,
                check=True,
            )
            self.assertEqual(p_proj.stdout, p_cwd.stdout)
            beta_skills = {s["name"] for s in json.loads(p_proj.stdout)["skills"]}
            self.assertEqual(beta_skills, {"grilling", "reflect", "architect"})

            p_rep = run_cli(
                [
                    *base,
                    "--harness",
                    "codex",
                    "--harness",
                    "pi",
                    "--now",
                    FIXED_NOW_ISO,
                    "--format",
                    "json",
                ],
                home_dir=root,
                check=True,
            )
            p_csv = run_cli(
                [
                    *base,
                    "--harness",
                    "codex,pi",
                    "--now",
                    FIXED_NOW_ISO,
                    "--format",
                    "json",
                ],
                home_dir=root,
                check=True,
            )
            self.assertEqual(p_rep.stdout, p_csv.stdout)
            self.assertEqual(
                json.loads(p_rep.stdout)["filters"]["harnesses"], ["codex", "pi"]
            )

            p_bad_h = run_cli([*base, "--harness", "not-a-harness"], home_dir=root)
            self.assertEqual(p_bad_h.returncode, 2)

            p_with_sub = run_cli(
                [*base, "--now", FIXED_NOW_ISO, "--format", "json"],
                home_dir=root,
                check=True,
            )
            p_no_sub = run_cli(
                [*base, "--no-subagents", "--now", FIXED_NOW_ISO, "--format", "json"],
                home_dir=root,
                check=True,
            )
            self.assertGreater(
                json.loads(p_with_sub.stdout)["summary"]["sessions_matched"],
                json.loads(p_no_sub.stdout)["summary"]["sessions_matched"],
            )
            self.assertNotIn(
                "deslop", {s["name"] for s in json.loads(p_no_sub.stdout)["skills"]}
            )

            p_top = run_cli(
                [*base, "--top", "2", "--now", FIXED_NOW_ISO, "--format", "markdown"],
                home_dir=root,
                check=True,
            )
            self.assertIn("Showing top 2 of", p_top.stdout)

            p_redact = run_cli(
                [
                    *base,
                    "--project",
                    str(root / "work"),
                    "--redact-paths",
                    "--now",
                    FIXED_NOW_ISO,
                    "--format",
                    "json",
                ],
                home_dir=root,
                check=True,
            )
            redacted = json.loads(p_redact.stdout)
            self.assertNotIn(str(root), p_redact.stdout)
            self.assertEqual(redacted["filters"]["projects"], ["<HOME>/work"])
            for store in redacted["stores"]:
                for loc in store["locations"]:
                    self.assertTrue(
                        loc.startswith("<HOME>/"),
                        f"Expected redacted location starting with <HOME>/, got {loc!r}",
                    )

    def test_end_to_end_json_determinism_and_markdown_headings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skills_dir, locations = self._populate_all_six_stores(root)
            base = location_cli_args(locations, skills_dir)

            run1 = run_cli(
                [*base, "--now", FIXED_NOW_ISO, "--format", "json"],
                home_dir=root,
                check=True,
            )
            run2 = run_cli(
                [*base, "--now", FIXED_NOW_ISO, "--format", "json"],
                home_dir=root,
                check=True,
            )
            self.assertEqual(run1.stdout, run2.stdout)
            parsed = json.loads(run1.stdout)
            self.assertEqual(parsed["generated_at"], FIXED_NOW_ISO)
            self.assertEqual(len(parsed["stores"]), 6)
            self.assertTrue(all(s["state"] == "ok" for s in parsed["stores"]))

            md_proc = run_cli(
                [*base, "--now", FIXED_NOW_ISO, "--format", "markdown"],
                home_dir=root,
                check=True,
            )
            md = md_proc.stdout
            for heading in (
                "# Skill Usage Audit",
                "## Summary",
                "## Store Coverage and Gaps",
                "## Top Skills",
                "## Per-Harness Breakdown",
                "## Model-Invocable Skill Health",
                "## Zero-Usage Skills",
                "### Model-Invocable (",
                "### Explicit-Only (",
                "## Unexpected Implicit Usage",
            ):
                self.assertIn(heading, md)

    def test_missing_stores_malformed_jsonl_and_corrupt_sqlite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skills_dir = make_synthetic_skills_dir(root)
            locations = make_empty_locations(root)

            missing_proc = run_cli(
                [*location_cli_args(locations, skills_dir), "--format", "json"],
                home_dir=root,
                check=True,
            )
            missing_data = json.loads(missing_proc.stdout)
            self.assertTrue(
                all(s["state"] == "missing" for s in missing_data["stores"])
            )

            write_jsonl(
                locations.claude_dir / "proj" / "s1.jsonl",
                [
                    "{not valid json",
                    {
                        "type": "user",
                        "sessionId": "s1",
                        "cwd": "/work/x",
                        "timestamp": "2026-06-12T10:00:00Z",
                        "message": {"content": "/mako ok"},
                    },
                    "truncated-line",
                ],
            )
            write_jsonl(
                locations.codex_dir / "sessions" / "c1.jsonl",
                [
                    "{bad",
                    {
                        "type": "session_meta",
                        "timestamp": "2026-06-12T10:00:00Z",
                        "payload": {"id": "c1", "cwd": "/work/x"},
                    },
                    {
                        "type": "response_item",
                        "timestamp": "2026-06-12T10:00:01Z",
                        "payload": {
                            "type": "message",
                            "role": "user",
                            "content": [{"type": "input_text", "text": "$writing ok"}],
                        },
                    },
                ],
            )
            write_jsonl(
                locations.pi_dir / "proj" / "p1.jsonl",
                [
                    "{broken",
                    {
                        "type": "session",
                        "id": "p1",
                        "cwd": "/work/x",
                        "timestamp": "2026-06-12T10:00:00Z",
                    },
                    {
                        "type": "message",
                        "timestamp": "2026-06-12T10:00:01Z",
                        "message": {
                            "role": "user",
                            "content": [{"type": "text", "text": "/skill:how ok"}],
                        },
                    },
                ],
            )
            ag_root = locations.antigravity_dirs[0]
            write_jsonl(
                ag_root / "brain" / "a1" / ".system_generated" / "logs" / "transcript.jsonl",
                [
                    "not-json",
                    {
                        "type": "USER_INPUT",
                        "created_at": "2026-06-12T10:00:00Z",
                        "content": "@grilling ok",
                    },
                ],
            )

            locations.opencode_db.parent.mkdir(parents=True, exist_ok=True)
            locations.opencode_db.write_bytes(b"definitely not a sqlite database!!!")
            locations.t3_db.parent.mkdir(parents=True, exist_ok=True)
            locations.t3_db.write_bytes(b"corrupted t3 sqlite bytes!!!")

            proc = run_cli(
                [
                    *location_cli_args(locations, skills_dir),
                    "--now",
                    FIXED_NOW_ISO,
                    "--format",
                    "json",
                ],
                home_dir=root,
                check=True,
            )
            data = json.loads(proc.stdout)
            stores = {s["harness"]: s for s in data["stores"]}
            for h in ("claude", "codex", "pi", "antigravity"):
                self.assertEqual(stores[h]["state"], "ok")
                self.assertEqual(stores[h]["sessions_matched"], 1)
            self.assertEqual(stores["opencode"]["state"], "error")
            self.assertEqual(stores["t3"]["state"], "error")
            self.assertEqual(
                {s["name"] for s in data["skills"]},
                {"mako", "writing", "how", "grilling"},
            )

    def test_read_only_guarantee_across_all_stores(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skills_dir, locations = self._populate_all_six_stores(root)
            before = snapshot_tree(root)

            proc = run_cli(
                [
                    *location_cli_args(locations, skills_dir),
                    "--now",
                    FIXED_NOW_ISO,
                    "--format",
                    "json",
                ],
                home_dir=root,
                check=True,
            )
            self.assertEqual(proc.returncode, 0)
            after = snapshot_tree(root)

            self.assertEqual(
                before,
                after,
                "Audit run modified fixture files or created SQLite sidecars (-wal/-shm/-journal)",
            )
            for rel_path in after:
                self.assertFalse(rel_path.endswith(("-wal", "-shm", "-journal")))

    def test_parse_timestamp_nanoseconds_and_lowercase_z(self) -> None:
        self.assertEqual(
            asu.parse_timestamp("2026-06-10T10:00:00.123456789z"),
            datetime(2026, 6, 10, 10, 0, 0, 123456, tzinfo=timezone.utc),
        )
        self.assertEqual(
            asu.parse_timestamp("2026-06-10T10:00:00.5z"),
            datetime(2026, 6, 10, 10, 0, 0, 500000, tzinfo=timezone.utc),
        )
        self.assertEqual(
            asu.parse_timestamp("2026-06-10T10:00:00.12+02:00"),
            datetime(2026, 6, 10, 8, 0, 0, 120000, tzinfo=timezone.utc),
        )

    def test_sqlite_wal_coverage_gap_notes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skills_dir, locations = self._populate_all_six_stores(root)
            catalog = asu.load_skill_catalog(skills_dir)

            Path(f"{locations.opencode_db}-wal").write_bytes(b"pending-wal-data")
            Path(f"{locations.t3_db}-wal").write_bytes(b"pending-wal-data")
            ag_summaries = locations.antigravity_dirs[0] / "conversation_summaries.db"
            Path(f"{ag_summaries}-wal").write_bytes(b"pending-wal-data")

            report = asu.run_audit(
                catalog,
                locations,
                make_filters(harnesses=("opencode", "antigravity", "t3")),
            )
            stores = {s.harness: s for s in report.stores}
            for harness in ("opencode", "antigravity", "t3"):
                self.assertTrue(
                    any("WAL" in note for note in stores[harness].notes),
                    f"Expected WAL coverage-gap note for {harness}, got {stores[harness].notes}",
                )


if __name__ == "__main__":
    unittest.main()
