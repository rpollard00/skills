#!/usr/bin/env python3
"""Read-only skill usage audit across local AI coding harness transcripts."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict, deque
from contextlib import closing, contextmanager
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
import importlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
from typing import Callable, Iterable, Iterator, Sequence
from urllib.parse import quote, unquote, urlsplit


SKILL_NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
BACKTICK_SKILL_RE = re.compile(r"(?<!`)`([a-z0-9]+(?:-[a-z0-9]+)*)`(?!`)")
BOLD_SKILL_RE = re.compile(r"\*\*([a-z0-9]+(?:-[a-z0-9]+)*)\*\*")
REL_SKILL_LINK_RE = re.compile(
    r"\.\./([a-z0-9]+(?:-[a-z0-9]+)*)/(?:SKILL\.md)?(?:[#)\s\"']|$)"
)
REL_PLAYBOOK_LINK_RE = re.compile(r"\.\./([a-z0-9-]+/playbooks/[^\s)#\"']+\.md)")

WRAPPER_BLOCK_RE = re.compile(
    r"<(t3_code_instructions|system-reminder|local-command-caveat|"
    r"runtime_info|ADDITIONAL_METADATA|USER_SETTINGS_CHANGE|skills)\b[^>]*>"
    r".*?</\1>",
    re.DOTALL | re.IGNORECASE,
)
INJECTED_SKILL_BLOCK_RE = re.compile(
    r"<skill\b[^>]*>.*?</skill>",
    re.DOTALL | re.IGNORECASE,
)
COMMAND_NAME_BLOCK_RE = re.compile(
    r"<command-name>.*?</command-name>",
    re.DOTALL | re.IGNORECASE,
)
CLAUDE_COMMAND_RE = re.compile(
    r"<command-name>/([a-z0-9]+(?:-[a-z0-9]+)*)</command-name>"
)
CODEX_SKILL_TAG_RE = re.compile(
    r"<skill>\s*<name>([a-z0-9]+(?:-[a-z0-9]+)*)</name>",
    re.DOTALL,
)
PI_SKILL_TAG_RE = re.compile(
    r'<skill\s+name="([a-z0-9]+(?:-[a-z0-9]+)*)"'
)

INLINE_CODE_RE = re.compile(r"`[^`\n]+`")
USER_DOLLAR_RE = re.compile(
    r"(?<![A-Za-z0-9_/.\\-])\$([a-z0-9]+(?:-[a-z0-9]+)*)(?![A-Za-z0-9_-])"
)
USER_PI_SLASH_RE = re.compile(
    r"(?<![A-Za-z0-9_/.:-])/skill:([a-z0-9]+(?:-[a-z0-9]+)*)(?![A-Za-z0-9_-])"
)
USER_SLASH_RE = re.compile(
    r"(?:^|\n)\s*(?:<[Uu][Ss][Ee][Rr]_[Rr][Ee][Qq][Uu][Ee][Ss][Tt]>\s*)?"
    r"/([a-z0-9]+(?:-[a-z0-9]+)*)(?=\s|$)"
)
USER_AT_RE = re.compile(
    r"(?:^|\n)\s*(?:<[Uu][Ss][Ee][Rr]_[Rr][Ee][Qq][Uu][Ee][Ss][Tt]>\s*)?"
    r"@([a-z0-9]+(?:-[a-z0-9]+)*)(?=\s|$)"
)

SKILL_MD_TOKEN_RE = re.compile(r"""([^\s"'`<>|;&()]+[/\\]SKILL\.md)""")
SHELL_SEGMENT_SPLIT_RE = re.compile(r"\s*(?:&&|\|\||;|\n)\s*")
SHELL_ENV_PREFIX_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
SHELL_READ_VERB_RE = re.compile(
    r"(?:\b(?:cat|sed|head|tail|less|more|bat|awk|nl|tac|view)\b|"
    r"open\(|read_text|Path\(|readFileSync|fs\.readFile)"
)
SHELL_SED_INPLACE_RE = re.compile(r"\bsed\b[^\n|]*\s-(?:[A-Za-z]*i|-in-place)\b")
SHELL_NON_READ_COMMANDS = frozenset(
    {
        "git",
        "jj",
        "ls",
        "find",
        "rg",
        "grep",
        "egrep",
        "fgrep",
        "ag",
        "rm",
        "mv",
        "cp",
        "ln",
        "chmod",
        "chown",
        "stat",
        "test",
        "[",
        "wc",
        "diff",
        "cmp",
        "touch",
        "mkdir",
        "rmdir",
        "realpath",
        "readlink",
        "dirname",
        "basename",
        "file",
        "md5sum",
        "sha256sum",
        "echo",
        "printf",
    }
)
SHELL_NON_READ_SCRIPTS = ("validate_skills", "link_skills")
EXEC_CMD_STRING_RE = re.compile(
    r"""(?:cmd|command)\s*:\s*(?:"((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)')"""
)
JS_SINGLE_QUOTE_ESCAPE_RE = re.compile(r'\\(.)|"')
ISO_FRAC_RE = re.compile(r"(?<=:\d\d)(\.\d+)(?=(?:[+-]\d{2}:\d{2}|[+-]\d{4}|$))")

SKILL_TOOL_NAMES = frozenset({"skill", "use_skill"})
FILE_READ_TOOL_NAMES = frozenset({"read", "read_file", "view_file"})
SHELL_TOOL_NAMES = frozenset(
    {"bash", "exec", "exec_command", "run_command", "shell", "shell_command"}
)

VALID_HARNESSES = ("claude", "codex", "pi", "opencode", "antigravity", "t3")
T3_PROVIDER_MAP = {
    "claude": "claude",
    "claudeagent": "claude",
    "claude-code": "claude",
    "codex": "codex",
    "pi": "pi",
    "opencode": "opencode",
    "antigravity": "antigravity",
}


@dataclass(frozen=True)
class SkillSpec:
    name: str
    explicit_only: bool
    path: Path
    direct_deps: frozenset[str]


@dataclass(frozen=True)
class SkillCatalog:
    skills_dir: Path
    skills: dict[str, SkillSpec]
    transitive_deps: dict[str, frozenset[str]]

    @property
    def model_invocable_names(self) -> tuple[str, ...]:
        return tuple(
            sorted(name for name, spec in self.skills.items() if not spec.explicit_only)
        )

    @property
    def explicit_only_names(self) -> tuple[str, ...]:
        return tuple(
            sorted(name for name, spec in self.skills.items() if spec.explicit_only)
        )


@dataclass(frozen=True)
class RawSignal:
    turn_index: int
    timestamp: datetime | None
    skill_name: str
    kind_hint: str
    source: str


@dataclass(frozen=True)
class SessionRecord:
    harness: str
    session_id: str
    native_id: str | None
    parent_session_id: str | None
    is_subagent: bool
    cwd: str | None
    first_activity: datetime | None
    last_activity: datetime | None
    signals: tuple[RawSignal, ...]
    source_path: str


@dataclass(frozen=True)
class SkillInvocation:
    harness: str
    session_id: str
    skill_name: str
    kind: str
    parent_skill: str | None
    turn_index: int
    timestamp: datetime | None
    source: str


@dataclass(frozen=True)
class StoreStatus:
    harness: str
    state: str
    locations: tuple[str, ...]
    sessions_scanned: int
    sessions_matched: int
    sessions_deduplicated: int
    skipped_files: int
    notes: tuple[str, ...]


@dataclass(frozen=True)
class StoreScanResult:
    status: StoreStatus
    sessions: tuple[SessionRecord, ...]
    native_ids: frozenset[str]
    dedup_parent_aliases: dict[str, tuple[str, ...]] = field(default_factory=dict)


@dataclass(frozen=True)
class StoreLocations:
    claude_dir: Path
    codex_dir: Path
    pi_dir: Path
    opencode_db: Path
    antigravity_dirs: tuple[Path, ...]
    t3_db: Path


@dataclass(frozen=True)
class AuditFilters:
    since: datetime | None
    until: datetime | None
    projects: tuple[str, ...]
    harnesses: tuple[str, ...]
    include_subagents: bool
    top: int
    redact_paths: bool
    now: datetime


@dataclass(frozen=True)
class ScanContext:
    locations: StoreLocations
    catalog: SkillCatalog
    filters: AuditFilters
    native_seen_ids: frozenset[str] = frozenset()
    scanned_native_harnesses: frozenset[str] = frozenset()


@dataclass(frozen=True)
class SkillMetrics:
    name: str
    policy: str
    sessions: int
    total: int
    explicit: int
    implicit: int
    dependency: int
    harnesses: dict[str, int]
    last_used: datetime | None


@dataclass(frozen=True)
class HarnessMetrics:
    harness: str
    state: str
    sessions_scanned: int
    sessions_matched: int
    sessions_with_skills: int
    total_invocations: int
    explicit: int
    implicit: int
    dependency: int
    unique_skills: int


@dataclass(frozen=True)
class ModelInvocableHealth:
    name: str
    sessions: int
    session_rate: float
    total: int
    explicit: int
    implicit: int
    dependency: int
    status: str


@dataclass(frozen=True)
class AuditReport:
    generated_at: datetime
    filters: AuditFilters
    catalog: SkillCatalog
    stores: tuple[StoreStatus, ...]
    sessions_scanned: int
    sessions_matched: int
    sessions_with_skills: int
    invocations: tuple[SkillInvocation, ...]
    skill_metrics: tuple[SkillMetrics, ...]
    harness_metrics: tuple[HarnessMetrics, ...]
    model_invocable_health: tuple[ModelInvocableHealth, ...]
    zero_usage_model_invocable: tuple[str, ...]
    zero_usage_explicit_only: tuple[str, ...]
    unexpected_implicit: tuple[SkillMetrics, ...]


def strip_fenced_code(text: str) -> str:
    kept: list[str] = []
    marker: str | None = None
    for line in text.splitlines():
        match = FENCE_RE.match(line)
        if match:
            fence = match.group(1)
            info = match.group(2)
            if marker is None:
                if fence[0] != "`" or "`" not in info:
                    marker = fence
                    continue
            elif (
                fence[0] == marker[0]
                and len(fence) >= len(marker)
                and not info.strip(" \t")
            ):
                marker = None
                continue
        if marker is None:
            kept.append(line)
    return "\n".join(kept)


def _unquote_yaml_scalar(value: str) -> str:
    raw = value.strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in ('"', "'"):
        return raw[1:-1]
    if " #" in raw:
        raw = raw.split(" #", 1)[0].strip()
    return raw


def _parse_yaml_bool(value: str) -> bool | None:
    lowered = _unquote_yaml_scalar(value).lower()
    if lowered == "true":
        return True
    if lowered == "false":
        return False
    return None


def parse_frontmatter(text: str) -> dict[str, object]:
    normalized = text.replace("\r\n", "\n")
    if not normalized.startswith("---\n"):
        raise ValueError("missing YAML frontmatter opening delimiter")
    body = normalized[4:]
    if "\n---\n" in body:
        fm_text = body.split("\n---\n", 1)[0]
    elif body.endswith("\n---"):
        fm_text = body[:-4]
    else:
        raise ValueError("missing YAML frontmatter closing delimiter")

    data: dict[str, object] = {}
    current_section: str | None = None
    current_map: dict[str, str] | None = None

    for raw_line in fm_text.splitlines():
        if not raw_line.strip() or raw_line.lstrip().startswith("#"):
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        line = raw_line.strip()
        if indent == 0:
            current_section = None
            current_map = None
            if ":" not in line:
                continue
            key, rest = line.split(":", 1)
            key = key.strip()
            val = rest.strip()
            if not val:
                current_section = key
                current_map = {}
                data[key] = current_map
            else:
                bool_val = _parse_yaml_bool(val)
                if key == "disable-model-invocation" and bool_val is not None:
                    data[key] = bool_val
                else:
                    data[key] = _unquote_yaml_scalar(val)
        elif current_section is not None and current_map is not None and ":" in line:
            subkey, subrest = line.split(":", 1)
            current_map[subkey.strip()] = _unquote_yaml_scalar(subrest)

    return data


def _openai_disables_implicit(skill_dir: Path) -> bool:
    policy_path = skill_dir / "agents" / "openai.yaml"
    if not policy_path.is_file():
        return False
    try:
        text = policy_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        key, rest = line.split(":", 1)
        if key.strip() == "allow_implicit_invocation":
            parsed = _parse_yaml_bool(rest)
            if parsed is False:
                return True
    return False


def _extract_markdown_skill_refs(prose_text: str, known_names: set[str]) -> set[str]:
    refs: set[str] = set()
    for pattern in (BACKTICK_SKILL_RE, BOLD_SKILL_RE, REL_SKILL_LINK_RE):
        for match in pattern.findall(prose_text):
            if match in known_names:
                refs.add(match)
    return refs


def load_skill_catalog(skills_dir: Path) -> SkillCatalog:
    resolved_dir = skills_dir.resolve()
    if not resolved_dir.is_dir():
        raise ValueError(f"skills directory does not exist: {resolved_dir}")

    skill_files = sorted(
        p for p in resolved_dir.glob("*/SKILL.md") if ".artifacts" not in p.parts
    )
    if not skill_files:
        raise ValueError(f"no skills found under {resolved_dir}")

    cached_texts: dict[Path, str] = {}
    raw_specs: dict[str, tuple[bool, Path]] = {}
    for skill_md in skill_files:
        text = skill_md.read_text(encoding="utf-8", errors="replace")
        cached_texts[skill_md] = text
        fm = parse_frontmatter(text)
        name = fm.get("name")
        if not isinstance(name, str) or not SKILL_NAME_RE.fullmatch(name):
            name = skill_md.parent.name
        dmi = fm.get("disable-model-invocation") is True
        metadata = fm.get("metadata")
        opencode_disabled = False
        if isinstance(metadata, dict):
            raw_auto = metadata.get("opencode/autoinvoke")
            if isinstance(raw_auto, str) and raw_auto.lower() == "false":
                opencode_disabled = True
        openai_disabled = _openai_disables_implicit(skill_md.parent)
        explicit_only = dmi or opencode_disabled or openai_disabled
        raw_specs[name] = (explicit_only, skill_md)

    known_names = set(raw_specs.keys())
    direct_map: dict[str, frozenset[str]] = {}

    for name, (_, skill_md) in raw_specs.items():
        skill_dir = skill_md.parent
        md_files = [skill_md]
        for sub in ("playbooks", "references"):
            sub_dir = skill_dir / sub
            if sub_dir.is_dir():
                md_files.extend(
                    sorted(
                        p
                        for p in sub_dir.glob("*.md")
                        if ".artifacts" not in p.parts
                    )
                )
        deps: set[str] = set()
        for md_file in md_files:
            raw_text = cached_texts.get(md_file)
            if raw_text is None:
                try:
                    raw_text = md_file.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                cached_texts[md_file] = raw_text
            prose_text = strip_fenced_code(raw_text)
            deps.update(_extract_markdown_skill_refs(prose_text, known_names))
            for rel_pb in REL_PLAYBOOK_LINK_RE.findall(prose_text):
                pb_path = resolved_dir / rel_pb
                if not pb_path.is_file():
                    continue
                pb_raw = cached_texts.get(pb_path)
                if pb_raw is None:
                    try:
                        pb_raw = pb_path.read_text(encoding="utf-8", errors="replace")
                    except OSError:
                        continue
                    cached_texts[pb_path] = pb_raw
                deps.update(
                    _extract_markdown_skill_refs(strip_fenced_code(pb_raw), known_names)
                )
        deps.discard(name)
        direct_map[name] = frozenset(deps)

    skills: dict[str, SkillSpec] = {}
    for name, (explicit_only, skill_md) in sorted(raw_specs.items()):
        skills[name] = SkillSpec(
            name=name,
            explicit_only=explicit_only,
            path=skill_md,
            direct_deps=direct_map[name],
        )

    transitive_deps: dict[str, frozenset[str]] = {}
    for name in skills:
        visited: set[str] = set()
        queue: deque[str] = deque(direct_map[name])
        while queue:
            current = queue.popleft()
            if current == name or current in visited:
                continue
            visited.add(current)
            queue.extend(direct_map.get(current, ()))
        transitive_deps[name] = frozenset(visited)

    return SkillCatalog(
        skills_dir=resolved_dir,
        skills=skills,
        transitive_deps=transitive_deps,
    )


def parse_timestamp(value: object) -> datetime | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        num = float(value)
        if num <= 0:
            return None
        if abs(num) > 1e14:
            num /= 1_000_000.0
        elif abs(num) > 1e11:
            num /= 1_000.0
        try:
            dt = datetime.fromtimestamp(num, tz=timezone.utc)
        except (OSError, OverflowError, ValueError):
            return None
        return dt if dt.year > 1970 else None
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        if raw.isdigit():
            return parse_timestamp(int(raw))
        if raw.endswith(("Z", "z")):
            raw = raw[:-1] + "+00:00"
        raw = ISO_FRAC_RE.sub(lambda m: "." + m.group(1)[1:7].ljust(6, "0"), raw)
        try:
            dt = datetime.fromisoformat(raw)
        except ValueError:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        else:
            dt = dt.astimezone(timezone.utc)
        return dt if dt.year > 1970 else None
    return None


def parse_cli_date(raw: str, *, end_of_day: bool) -> datetime:
    text = raw.strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        dt = datetime.fromisoformat(text).replace(tzinfo=timezone.utc)
        if end_of_day:
            dt = dt.replace(hour=23, minute=59, second=59, microsecond=999999)
        return dt
    parsed = parse_timestamp(text)
    if parsed is None:
        raise ValueError(f"invalid date or ISO-8601 timestamp: {raw!r}")
    return parsed


def file_mtime_utc(path: Path) -> datetime | None:
    try:
        return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
    except OSError:
        return None


def update_bounds(
    first: datetime | None,
    last: datetime | None,
    candidate: datetime | None,
) -> tuple[datetime | None, datetime | None]:
    if candidate is None:
        return first, last
    if first is None or candidate < first:
        first = candidate
    if last is None or candidate > last:
        last = candidate
    return first, last


def open_sqlite_readonly(path: Path) -> sqlite3.Connection:
    quoted = quote(str(path.resolve()), safe="/:")
    uri = f"file:{quoted}?mode=ro&immutable=1"
    conn = sqlite3.connect(uri, uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    return conn


def _sqlite_wal_note(path: Path) -> str | None:
    wal_path = Path(f"{path}-wal")
    try:
        if wal_path.is_file() and wal_path.stat().st_size > 0:
            return (
                f"non-empty WAL file ({wal_path.name}); "
                "uncheckpointed writes are skipped under immutable read-only mode"
            )
    except OSError:
        return None
    return None


def _has_zstd_support() -> str | None:
    if importlib.util.find_spec("compression.zstd") is not None:
        return "stdlib"
    if shutil.which("zstd"):
        return "cli"
    return None


@contextmanager
def open_jsonl_lines(path: Path, zstd_mode: str | None) -> Iterator[Iterable[str]]:
    if path.suffix == ".zst":
        if zstd_mode == "stdlib":
            zstd_mod = importlib.import_module("compression.zstd")
            try:
                handle = zstd_mod.open(
                    path, mode="rt", encoding="utf-8", errors="replace"
                )
            except OSError:
                raise
            except Exception as exc:
                raise OSError(f"zstd decompression failed: {exc}") from exc
            try:
                def _iter_zstd_lines() -> Iterator[str]:
                    try:
                        yield from handle
                    except OSError:
                        raise
                    except Exception as exc:
                        raise OSError(f"zstd decompression failed: {exc}") from exc

                yield _iter_zstd_lines()
            finally:
                try:
                    handle.close()
                except OSError:
                    raise
                except Exception as exc:
                    raise OSError(f"zstd decompression failed: {exc}") from exc
            return
        if zstd_mode == "cli":
            proc = subprocess.Popen(
                ["zstd", "-dc", "--", str(path)],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            assert proc.stdout is not None
            caller_failed = False
            try:
                yield proc.stdout
            except BaseException:
                caller_failed = True
                raise
            finally:
                proc.stdout.close()
                returncode = proc.wait()
                if not caller_failed and returncode != 0:
                    raise OSError(f"zstd exited with status {returncode}")
            return
        raise RuntimeError("zstd decompression unavailable")

    with path.open("r", encoding="utf-8", errors="replace") as handle:
        yield handle


def extract_skill_from_path(raw_path: str, catalog: SkillCatalog) -> str | None:
    cleaned = raw_path.strip().strip("\"'`")
    if not cleaned:
        return None
    normalized = cleaned.replace("\\", "/")
    parts = [part for part in normalized.split("/") if part]
    if len(parts) < 3 or parts[-1] != "SKILL.md":
        return None
    candidate = parts[-2]
    if candidate not in catalog.skills:
        return None
    if not any(ancestor.lower() == "skills" for ancestor in parts[:-2]):
        return None
    return candidate


def _first_shell_command(segment: str) -> str | None:
    tokens = segment.strip().split()
    index = 0
    while index < len(tokens):
        token = tokens[index].lstrip("(!")
        if not token:
            index += 1
            continue
        if SHELL_ENV_PREFIX_RE.match(token):
            index += 1
            continue
        if token in ("sudo", "env", "command", "builtin", "nohup"):
            index += 1
            continue
        if token == "timeout":
            index += 2
            continue
        return token.rsplit("/", 1)[-1]
    return None


def extract_skills_from_shell_command(
    command: str, catalog: SkillCatalog
) -> list[str]:
    if "SKILL.md" not in command:
        return []
    found: list[str] = []
    seen: set[str] = set()
    for segment in SHELL_SEGMENT_SPLIT_RE.split(command):
        if "SKILL.md" not in segment:
            continue
        if any(script in segment for script in SHELL_NON_READ_SCRIPTS):
            continue
        first_cmd = _first_shell_command(segment)
        if first_cmd in SHELL_NON_READ_COMMANDS:
            continue
        if SHELL_SED_INPLACE_RE.search(segment):
            continue
        if not SHELL_READ_VERB_RE.search(segment):
            continue
        for token in SKILL_MD_TOKEN_RE.findall(segment):
            skill_name = extract_skill_from_path(token, catalog)
            if skill_name and skill_name not in seen:
                seen.add(skill_name)
                found.append(skill_name)
    return found


def _unescape_js_string(raw_cmd: str, *, single_quoted: bool) -> str:
    if single_quoted:
        def _convert(match: re.Match[str]) -> str:
            if match.group(0) == '"':
                return '\\"'
            if match.group(1) == "'":
                return "'"
            return match.group(0)

        candidate = JS_SINGLE_QUOTE_ESCAPE_RE.sub(_convert, raw_cmd)
    else:
        candidate = raw_cmd
    try:
        decoded = json.loads(f'"{candidate}"')
    except json.JSONDecodeError:
        return raw_cmd
    return decoded if isinstance(decoded, str) else raw_cmd


def extract_commands_from_exec_input(raw_input: str) -> list[str]:
    text = raw_input.strip()
    if not text:
        return []
    if text.startswith("{"):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                cmd = parsed.get("cmd") or parsed.get("command")
                if isinstance(cmd, str):
                    return [cmd]
        except json.JSONDecodeError:
            pass
    extracted: list[str] = []
    for double_quoted, single_quoted in EXEC_CMD_STRING_RE.findall(text):
        if double_quoted:
            extracted.append(_unescape_js_string(double_quoted, single_quoted=False))
        elif single_quoted:
            extracted.append(_unescape_js_string(single_quoted, single_quoted=True))
    if extracted:
        return extracted
    return [text]


def extract_explicit_signals(
    text: str,
    turn_index: int,
    timestamp: datetime | None,
    catalog: SkillCatalog,
) -> list[RawSignal]:
    if not text:
        return []
    without_wrappers = WRAPPER_BLOCK_RE.sub("\n", text)
    signals: list[RawSignal] = []

    for pattern, source in (
        (CLAUDE_COMMAND_RE, "claude_command"),
        (CODEX_SKILL_TAG_RE, "codex_skill_tag"),
        (PI_SKILL_TAG_RE, "pi_skill_tag"),
    ):
        for match in pattern.findall(without_wrappers):
            if match in catalog.skills:
                signals.append(
                    RawSignal(
                        turn_index=turn_index,
                        timestamp=timestamp,
                        skill_name=match,
                        kind_hint="explicit",
                        source=source,
                    )
                )

    sanitized = INJECTED_SKILL_BLOCK_RE.sub("\n", without_wrappers)
    sanitized = COMMAND_NAME_BLOCK_RE.sub("\n", sanitized)
    sanitized = strip_fenced_code(sanitized)
    sanitized = INLINE_CODE_RE.sub(" ", sanitized)

    for pattern, source in (
        (USER_DOLLAR_RE, "user_dollar"),
        (USER_PI_SLASH_RE, "user_pi_slash"),
        (USER_SLASH_RE, "user_slash"),
        (USER_AT_RE, "user_at"),
    ):
        for match in pattern.findall(sanitized):
            if match in catalog.skills:
                signals.append(
                    RawSignal(
                        turn_index=turn_index,
                        timestamp=timestamp,
                        skill_name=match,
                        kind_hint="explicit",
                        source=source,
                    )
                )
    return signals


def extract_tool_signals(
    tool_name: str,
    tool_input: object,
    turn_index: int,
    timestamp: datetime | None,
    catalog: SkillCatalog,
) -> list[RawSignal]:
    if not tool_name:
        return []
    lowered = tool_name.strip().lower()
    args: dict[str, object]
    if isinstance(tool_input, dict):
        args = tool_input
    elif isinstance(tool_input, str):
        parsed_dict: dict[str, object] = {}
        if tool_input.strip().startswith("{"):
            try:
                loaded = json.loads(tool_input)
                if isinstance(loaded, dict):
                    parsed_dict = loaded
            except json.JSONDecodeError:
                pass
        if not parsed_dict and lowered in SHELL_TOOL_NAMES:
            parsed_dict = {"command": tool_input}
        args = parsed_dict
    else:
        return []

    signals: list[RawSignal] = []

    if lowered in SKILL_TOOL_NAMES:
        for key in ("skill", "name", "skill_name"):
            val = args.get(key)
            if isinstance(val, str):
                candidate = val.strip().lstrip("/$")
                if candidate in catalog.skills:
                    signals.append(
                        RawSignal(
                            turn_index=turn_index,
                            timestamp=timestamp,
                            skill_name=candidate,
                            kind_hint="model",
                            source="skill_tool",
                        )
                    )
                    break
        return signals

    if lowered in FILE_READ_TOOL_NAMES:
        for key in ("file_path", "path", "Path", "AbsolutePath", "filePath"):
            val = args.get(key)
            if isinstance(val, str):
                skill_name = extract_skill_from_path(val, catalog)
                if skill_name:
                    signals.append(
                        RawSignal(
                            turn_index=turn_index,
                            timestamp=timestamp,
                            skill_name=skill_name,
                            kind_hint="model",
                            source="file_read",
                        )
                    )
                    break
        return signals

    if lowered in SHELL_TOOL_NAMES:
        cmd_value = (
            args.get("command")
            or args.get("cmd")
            or args.get("CommandLine")
            or args.get("script")
        )
        if isinstance(cmd_value, str):
            for skill_name in extract_skills_from_shell_command(cmd_value, catalog):
                signals.append(
                    RawSignal(
                        turn_index=turn_index,
                        timestamp=timestamp,
                        skill_name=skill_name,
                        kind_hint="model",
                        source="shell_read",
                    )
                )
        return signals

    return signals


def _extract_text_blocks(content: object) -> list[str]:
    if isinstance(content, str):
        return [content] if content else []
    if not isinstance(content, list):
        return []
    texts: list[str] = []
    for item in content:
        if isinstance(item, str):
            if item:
                texts.append(item)
        elif isinstance(item, dict):
            item_type = item.get("type")
            if item_type in ("text", "input_text", None):
                text = item.get("text")
                if isinstance(text, str) and text:
                    texts.append(text)
    return texts


def _extract_claude_attachment_skills(
    attachment: dict[str, object], catalog: SkillCatalog
) -> list[str]:
    raw_items: object = (
        attachment.get("skills")
        or attachment.get("invokedSkills")
        or attachment.get("items")
    )
    names: list[str] = []
    if isinstance(raw_items, list):
        for item in raw_items:
            candidate: str | None = None
            if isinstance(item, str):
                candidate = item.strip()
            elif isinstance(item, dict):
                raw_name = item.get("name") or item.get("skill")
                if isinstance(raw_name, str):
                    candidate = raw_name.strip()
                elif isinstance(item.get("path"), str):
                    candidate = extract_skill_from_path(str(item["path"]), catalog)
            if candidate and candidate in catalog.skills:
                names.append(candidate)
    return names


def _scan_claude_file(
    path: Path, is_subagent: bool, catalog: SkillCatalog
) -> SessionRecord:
    session_id: str | None = None
    agent_id: str | None = None
    cwd: str | None = None
    first_ts: datetime | None = None
    last_ts: datetime | None = None
    turn_index = 0
    signals: list[RawSignal] = []

    with path.open("r", encoding="utf-8", errors="replace") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line:
                continue
            if (
                '"type":"api-request-blob"' in line
                or '"type":"api-request-shape"' in line
                or '"type": "api-request-blob"' in line
                or '"type": "api-request-shape"' in line
            ):
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(event, dict):
                continue

            if session_id is None and isinstance(event.get("sessionId"), str):
                session_id = event["sessionId"]
            if agent_id is None and isinstance(event.get("agentId"), str):
                agent_id = event["agentId"]
            if cwd is None and isinstance(event.get("cwd"), str) and event["cwd"]:
                cwd = event["cwd"]

            event_type = event.get("type")
            if event_type not in ("user", "assistant", "attachment"):
                continue

            ts = parse_timestamp(event.get("timestamp"))
            first_ts, last_ts = update_bounds(first_ts, last_ts, ts)

            if event_type == "user":
                if event.get("isMeta"):
                    continue
                message = event.get("message")
                content = message.get("content") if isinstance(message, dict) else None
                texts = _extract_text_blocks(content)
                if not texts:
                    continue
                turn_index += 1
                signals.extend(
                    extract_explicit_signals("\n".join(texts), turn_index, ts, catalog)
                )
            elif event_type == "assistant":
                message = event.get("message")
                content = message.get("content") if isinstance(message, dict) else None
                if not isinstance(content, list):
                    continue
                for block in content:
                    if not isinstance(block, dict) or block.get("type") != "tool_use":
                        continue
                    tool_name = block.get("name")
                    if isinstance(tool_name, str):
                        signals.extend(
                            extract_tool_signals(
                                tool_name, block.get("input"), turn_index, ts, catalog
                            )
                        )
            elif event_type == "attachment":
                attachment = event.get("attachment")
                if not isinstance(attachment, dict) or attachment.get("type") != "invoked_skills":
                    continue
                for skill_name in _extract_claude_attachment_skills(attachment, catalog):
                    signals.append(
                        RawSignal(
                            turn_index=turn_index,
                            timestamp=ts,
                            skill_name=skill_name,
                            kind_hint="fallback",
                            source="claude_attachment",
                        )
                    )

    if first_ts is None:
        mtime = file_mtime_utc(path)
        first_ts, last_ts = mtime, mtime

    base_id = session_id or (path.parent.parent.name if is_subagent else path.stem)
    if is_subagent:
        sub_id = agent_id or path.stem
        final_id = f"{base_id}:agent:{sub_id}"
        parent_id: str | None = base_id
        native_id: str | None = None
    else:
        final_id = base_id
        parent_id = None
        native_id = base_id

    return SessionRecord(
        harness="claude",
        session_id=final_id,
        native_id=native_id,
        parent_session_id=parent_id,
        is_subagent=is_subagent,
        cwd=cwd,
        first_activity=first_ts,
        last_activity=last_ts,
        signals=tuple(signals),
        source_path=str(path),
    )


def scan_claude(ctx: ScanContext) -> StoreScanResult:
    root = ctx.locations.claude_dir
    loc_tuple = (str(root),)
    if not root.is_dir():
        return StoreScanResult(
            status=StoreStatus("claude", "missing", loc_tuple, 0, 0, 0, 0, ()),
            sessions=(),
            native_ids=frozenset(),
        )

    main_files = sorted(p for p in root.glob("*/*.jsonl") if p.is_file())
    subagent_files = sorted(
        p for p in root.glob("*/*/subagents/agent-*.jsonl") if p.is_file()
    )
    all_files = [(p, False) for p in main_files] + [(p, True) for p in subagent_files]
    if not all_files:
        return StoreScanResult(
            status=StoreStatus(
                "claude", "empty", loc_tuple, 0, 0, 0, 0, ("no session jsonl files",)
            ),
            sessions=(),
            native_ids=frozenset(),
        )

    sessions: list[SessionRecord] = []
    native_ids: set[str] = set()
    skipped_files = 0
    notes: list[str] = []

    for path, is_subagent in all_files:
        try:
            record = _scan_claude_file(path, is_subagent, ctx.catalog)
        except OSError:
            skipped_files += 1
            continue
        if record.native_id is not None:
            native_ids.add(record.native_id)
        sessions.append(record)

    if skipped_files:
        notes.append(f"skipped {skipped_files} unreadable jsonl files")

    return StoreScanResult(
        status=StoreStatus(
            "claude",
            "ok",
            loc_tuple,
            len(sessions),
            0,
            0,
            skipped_files,
            tuple(notes),
        ),
        sessions=tuple(sessions),
        native_ids=frozenset(native_ids),
    )


def _extract_codex_subagent_info(payload: dict[str, object]) -> tuple[bool, str | None]:
    parent_id = payload.get("parent_thread_id")
    if isinstance(parent_id, str) and parent_id:
        return True, parent_id
    source = payload.get("source")
    if isinstance(source, dict) and "subagent" in source:
        sub = source.get("subagent")
        if isinstance(sub, dict):
            for key in ("parent_thread_id", "parent_session_id"):
                val = sub.get(key)
                if isinstance(val, str) and val:
                    return True, val
            spawn = sub.get("thread_spawn")
            if isinstance(spawn, dict):
                val = spawn.get("parent_thread_id")
                if isinstance(val, str) and val:
                    return True, val
        return True, None
    return False, None


def _is_pure_codex_skill_injection(text: str) -> bool:
    stripped = text.strip()
    return (
        stripped.startswith("<skill>")
        and stripped.endswith("</skill>")
        and "<name>" in stripped
    )


def _extract_codex_response_item_signals(
    payload: dict[str, object],
    turn_index: int,
    ts: datetime | None,
    catalog: SkillCatalog,
) -> tuple[int, list[RawSignal]]:
    item_type = payload.get("type")
    if item_type == "message":
        if payload.get("role") != "user":
            return turn_index, []
        texts = _extract_text_blocks(payload.get("content"))
        if not texts:
            return turn_index, []
        combined = "\n".join(texts)
        if _is_pure_codex_skill_injection(combined):
            active_turn = turn_index if turn_index > 0 else 1
        else:
            turn_index += 1
            active_turn = turn_index
        return turn_index, extract_explicit_signals(combined, active_turn, ts, catalog)

    if item_type == "custom_tool_call":
        if payload.get("name") != "exec":
            return turn_index, []
        raw_input = payload.get("input")
        if not isinstance(raw_input, str):
            return turn_index, []
        signals: list[RawSignal] = []
        seen_call: set[str] = set()
        for cmd in extract_commands_from_exec_input(raw_input):
            for skill_name in extract_skills_from_shell_command(cmd, catalog):
                if skill_name in seen_call:
                    continue
                seen_call.add(skill_name)
                signals.append(
                    RawSignal(
                        turn_index=turn_index,
                        timestamp=ts,
                        skill_name=skill_name,
                        kind_hint="model",
                        source="shell_read",
                    )
                )
        return turn_index, signals

    if item_type == "function_call":
        fn_name = payload.get("name")
        if not isinstance(fn_name, str):
            return turn_index, []
        return turn_index, extract_tool_signals(
            fn_name, payload.get("arguments"), turn_index, ts, catalog
        )

    return turn_index, []


def _scan_codex_file(
    path: Path, zstd_mode: str | None, catalog: SkillCatalog
) -> SessionRecord:
    session_id: str | None = None
    parent_id: str | None = None
    is_subagent = False
    cwd: str | None = None
    first_ts: datetime | None = None
    last_ts: datetime | None = None
    turn_index = 0
    signals: list[RawSignal] = []

    with open_jsonl_lines(path, zstd_mode) as lines:
        for raw_line in lines:
            line = raw_line.strip()
            if not line:
                continue
            if (
                '"type":"function_call_output"' in line
                or '"type":"custom_tool_call_output"' in line
                or '"type":"reasoning"' in line
            ):
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(event, dict):
                continue

            ts = parse_timestamp(event.get("timestamp"))
            first_ts, last_ts = update_bounds(first_ts, last_ts, ts)

            event_type = event.get("type")
            payload = event.get("payload")
            if not isinstance(payload, dict):
                continue

            if event_type == "session_meta":
                if session_id is None:
                    raw_id = payload.get("id") or payload.get("session_id")
                    if isinstance(raw_id, str) and raw_id:
                        session_id = raw_id
                if cwd is None:
                    raw_cwd = payload.get("cwd")
                    if isinstance(raw_cwd, str) and raw_cwd:
                        cwd = raw_cwd
                meta_ts = parse_timestamp(payload.get("timestamp"))
                first_ts, last_ts = update_bounds(first_ts, last_ts, meta_ts)
                if not is_subagent and parent_id is None:
                    sub_flag, sub_parent = _extract_codex_subagent_info(payload)
                    if sub_flag:
                        is_subagent = True
                    if sub_parent:
                        parent_id = sub_parent
            elif event_type == "turn_context":
                if cwd is None and isinstance(payload.get("cwd"), str):
                    cwd = payload["cwd"]
            elif event_type == "response_item":
                turn_index, item_signals = _extract_codex_response_item_signals(
                    payload, turn_index, ts, catalog
                )
                signals.extend(item_signals)

    if first_ts is None:
        mtime = file_mtime_utc(path)
        first_ts, last_ts = mtime, mtime

    final_id = session_id or path.stem
    return SessionRecord(
        harness="codex",
        session_id=final_id,
        native_id=final_id,
        parent_session_id=parent_id,
        is_subagent=is_subagent,
        cwd=cwd,
        first_activity=first_ts,
        last_activity=last_ts,
        signals=tuple(signals),
        source_path=str(path),
    )


def scan_codex(ctx: ScanContext) -> StoreScanResult:
    root = ctx.locations.codex_dir
    loc_tuple = (str(root),)
    if not root.is_dir():
        return StoreScanResult(
            status=StoreStatus("codex", "missing", loc_tuple, 0, 0, 0, 0, ()),
            sessions=(),
            native_ids=frozenset(),
        )

    files: list[Path] = []
    for sub in ("sessions", "archived_sessions"):
        sub_dir = root / sub
        if not sub_dir.is_dir():
            continue
        sub_files = [p for p in sub_dir.rglob("*.jsonl") if p.is_file()]
        sub_files.extend(p for p in sub_dir.rglob("*.jsonl.zst") if p.is_file())
        sub_files.sort()
        files.extend(sub_files)

    if not files:
        return StoreScanResult(
            status=StoreStatus(
                "codex", "empty", loc_tuple, 0, 0, 0, 0, ("no session files found",)
            ),
            sessions=(),
            native_ids=frozenset(),
        )

    zstd_mode = _has_zstd_support()
    sessions: list[SessionRecord] = []
    native_ids: set[str] = set()
    seen_session_ids: set[str] = set()
    skipped_files = 0
    skipped_zst = 0

    for path in files:
        if path.suffix == ".zst" and zstd_mode is None:
            skipped_files += 1
            skipped_zst += 1
            continue
        try:
            record = _scan_codex_file(path, zstd_mode, ctx.catalog)
        except (OSError, RuntimeError):
            skipped_files += 1
            continue
        if record.session_id in seen_session_ids:
            continue
        seen_session_ids.add(record.session_id)
        native_ids.add(record.session_id)
        sessions.append(record)

    notes: list[str] = []
    if skipped_zst:
        notes.append(
            f"skipped {skipped_zst} .jsonl.zst archives (no compression.zstd or zstd binary)"
        )
    other_skipped = skipped_files - skipped_zst
    if other_skipped:
        notes.append(f"skipped {other_skipped} unreadable session files")

    return StoreScanResult(
        status=StoreStatus(
            "codex",
            "ok",
            loc_tuple,
            len(sessions),
            0,
            0,
            skipped_files,
            tuple(notes),
        ),
        sessions=tuple(sessions),
        native_ids=frozenset(native_ids),
    )


def _scan_pi_session_file(
    path: Path, root: Path, is_subagent: bool, catalog: SkillCatalog
) -> tuple[SessionRecord, str]:
    session_id: str | None = None
    parent_ref: str | None = None
    cwd: str | None = None
    first_ts: datetime | None = None
    last_ts: datetime | None = None
    turn_index = 0
    signals: list[RawSignal] = []

    with path.open("r", encoding="utf-8", errors="replace") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line:
                continue
            if (
                '"role":"toolResult"' in line
                or '"role": "toolResult"' in line
            ) and '"role":"user"' not in line and '"role":"assistant"' not in line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(event, dict):
                continue

            ts = parse_timestamp(event.get("timestamp"))
            first_ts, last_ts = update_bounds(first_ts, last_ts, ts)
            event_type = event.get("type")

            if event_type == "session":
                if isinstance(event.get("id"), str) and event["id"]:
                    session_id = event["id"]
                if isinstance(event.get("cwd"), str) and event["cwd"]:
                    cwd = event["cwd"]
                if isinstance(event.get("parentSession"), str) and event["parentSession"]:
                    parent_ref = event["parentSession"]
                continue

            if event_type != "message":
                continue
            msg = event.get("message")
            if not isinstance(msg, dict):
                continue
            msg_ts = parse_timestamp(msg.get("timestamp")) or ts
            first_ts, last_ts = update_bounds(first_ts, last_ts, msg_ts)
            role = msg.get("role")
            if role == "user":
                texts = _extract_text_blocks(msg.get("content"))
                if not texts:
                    continue
                turn_index += 1
                signals.extend(
                    extract_explicit_signals("\n".join(texts), turn_index, msg_ts, catalog)
                )
            elif role == "assistant":
                content = msg.get("content")
                if not isinstance(content, list):
                    continue
                for block in content:
                    if not isinstance(block, dict):
                        continue
                    if block.get("type") not in ("toolCall", "tool_use"):
                        continue
                    tool_name = block.get("name")
                    if not isinstance(tool_name, str):
                        continue
                    tool_args = block.get("arguments")
                    if tool_args is None:
                        tool_args = block.get("input")
                    signals.extend(
                        extract_tool_signals(
                            tool_name, tool_args, turn_index, msg_ts, catalog
                        )
                    )

    if first_ts is None:
        mtime = file_mtime_utc(path)
        first_ts, last_ts = mtime, mtime

    resolved = str(path.resolve())
    if session_id:
        final_id = session_id
    elif is_subagent or path.stem == "session":
        try:
            final_id = path.relative_to(root).as_posix()
        except ValueError:
            final_id = resolved
    else:
        final_id = path.stem

    record = SessionRecord(
        harness="pi",
        session_id=final_id,
        native_id=resolved,
        parent_session_id=parent_ref,
        is_subagent=is_subagent or bool(parent_ref),
        cwd=cwd,
        first_activity=first_ts,
        last_activity=last_ts,
        signals=tuple(signals),
        source_path=str(path),
    )
    return record, resolved


def _scan_pi_delegate_file(path: Path, catalog: SkillCatalog) -> tuple[SessionRecord, str]:
    run_id: str | None = None
    cwd: str | None = None
    first_ts: datetime | None = None
    last_ts: datetime | None = None
    turn_index = 0
    signals: list[RawSignal] = []

    with path.open("r", encoding="utf-8", errors="replace") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(rec, dict):
                continue
            if run_id is None and isinstance(rec.get("runId"), str):
                run_id = rec["runId"]
            if cwd is None and isinstance(rec.get("cwd"), str) and rec["cwd"]:
                cwd = rec["cwd"]
            ts = parse_timestamp(rec.get("ts") or rec.get("timestamp"))
            first_ts, last_ts = update_bounds(first_ts, last_ts, ts)

            record_type = str(rec.get("recordType") or "").lower()
            role = str(rec.get("role") or "").lower()
            if role == "user" and not any(
                tok in record_type for tok in ("tool", "result", "output")
            ):
                text = rec.get("text")
                if isinstance(text, str) and text:
                    turn_index += 1
                    signals.extend(
                        extract_explicit_signals(text, turn_index, ts, catalog)
                    )
            elif (
                "tool" in record_type
                and "result" not in record_type
                and "output" not in record_type
            ):
                tool_name = rec.get("toolName") or rec.get("name")
                tool_args = (
                    rec.get("arguments") or rec.get("args") or rec.get("input")
                )
                if isinstance(tool_name, str):
                    signals.extend(
                        extract_tool_signals(
                            tool_name, tool_args, turn_index, ts, catalog
                        )
                    )

    if first_ts is None:
        mtime = file_mtime_utc(path)
        first_ts, last_ts = mtime, mtime

    resolved = str(path.resolve())
    final_id = f"delegate:{run_id or path.stem}"
    record = SessionRecord(
        harness="pi",
        session_id=final_id,
        native_id=resolved,
        parent_session_id=None,
        is_subagent=True,
        cwd=cwd,
        first_activity=first_ts,
        last_activity=last_ts,
        signals=tuple(signals),
        source_path=str(path),
    )
    return record, resolved


def scan_pi(ctx: ScanContext) -> StoreScanResult:
    root = ctx.locations.pi_dir
    loc_tuple = (str(root),)
    if not root.is_dir():
        return StoreScanResult(
            status=StoreStatus("pi", "missing", loc_tuple, 0, 0, 0, 0, ()),
            sessions=(),
            native_ids=frozenset(),
        )

    standard_main: list[Path] = []
    standard_sub: list[Path] = []
    delegate_files: list[Path] = []

    for child in sorted(root.iterdir()):
        if not child.is_dir():
            continue
        standard_main.extend(p for p in sorted(child.glob("*.jsonl")) if p.is_file())
        artifacts_dir = child / "subagent-artifacts"
        if artifacts_dir.is_dir():
            delegate_files.extend(
                p
                for p in sorted(artifacts_dir.glob("*_delegate_transcript.jsonl"))
                if p.is_file()
            )
        for sub_session in sorted(child.rglob("session.jsonl")):
            if (
                sub_session.is_file()
                and sub_session.parent.name.startswith("run-")
                and "subagent-artifacts" not in sub_session.parts
            ):
                standard_sub.append(sub_session)

    if not standard_main and not standard_sub and not delegate_files:
        return StoreScanResult(
            status=StoreStatus(
                "pi", "empty", loc_tuple, 0, 0, 0, 0, ("no session files found",)
            ),
            sessions=(),
            native_ids=frozenset(),
        )

    sessions: list[SessionRecord] = []
    native_ids: set[str] = set()
    path_to_session_id: dict[str, str] = {}
    skipped_files = 0

    for path, is_subagent in [(p, False) for p in standard_main] + [
        (p, True) for p in standard_sub
    ]:
        try:
            record, resolved = _scan_pi_session_file(path, root, is_subagent, ctx.catalog)
        except OSError:
            skipped_files += 1
            continue
        path_to_session_id[resolved] = record.session_id
        native_ids.add(resolved)
        native_ids.add(record.session_id)
        sessions.append(record)

    for path in delegate_files:
        try:
            record, resolved = _scan_pi_delegate_file(path, ctx.catalog)
        except OSError:
            skipped_files += 1
            continue
        native_ids.add(resolved)
        sessions.append(record)

    normalized_sessions: list[SessionRecord] = []
    for session in sessions:
        parent_id = session.parent_session_id
        if parent_id and parent_id in path_to_session_id:
            parent_id = path_to_session_id[parent_id]
        elif parent_id:
            try:
                resolved_parent = str(Path(parent_id).resolve())
                if resolved_parent in path_to_session_id:
                    parent_id = path_to_session_id[resolved_parent]
            except OSError:
                pass
        if parent_id != session.parent_session_id:
            normalized_sessions.append(replace(session, parent_session_id=parent_id))
        else:
            normalized_sessions.append(session)

    notes = (f"skipped {skipped_files} unreadable files",) if skipped_files else ()
    return StoreScanResult(
        status=StoreStatus(
            "pi",
            "ok",
            loc_tuple,
            len(normalized_sessions),
            0,
            0,
            skipped_files,
            notes,
        ),
        sessions=tuple(normalized_sessions),
        native_ids=frozenset(native_ids),
    )


def _sqlite_tables(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'"
    ).fetchall()
    return {str(row[0]) for row in rows}


def _sqlite_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    rows = conn.execute(f'PRAGMA table_info("{table}")').fetchall()
    return {str(row[1]) for row in rows}


def scan_opencode(ctx: ScanContext) -> StoreScanResult:
    db_path = ctx.locations.opencode_db
    loc_tuple = (str(db_path),)
    if not db_path.is_file():
        return StoreScanResult(
            status=StoreStatus("opencode", "missing", loc_tuple, 0, 0, 0, 0, ()),
            sessions=(),
            native_ids=frozenset(),
        )

    wal_note = _sqlite_wal_note(db_path)
    base_notes = (wal_note,) if wal_note else ()

    try:
        with closing(open_sqlite_readonly(db_path)) as conn:
            tables = _sqlite_tables(conn)
            if {"session_v2", "session_message", "session_part"} <= tables:
                session_tbl, msg_tbl, part_tbl = (
                    "session_v2",
                    "session_message",
                    "session_part",
                )
            elif {"session", "message", "part"} <= tables:
                session_tbl, msg_tbl, part_tbl = "session", "message", "part"
            else:
                return StoreScanResult(
                    status=StoreStatus(
                        "opencode",
                        "unsupported",
                        loc_tuple,
                        0,
                        0,
                        0,
                        0,
                        ("missing expected session/message/part tables",),
                    ),
                    sessions=(),
                    native_ids=frozenset(),
                )

            project_worktrees: dict[str, str] = {}
            if "project" in tables:
                proj_cols = _sqlite_columns(conn, "project")
                if {"id", "worktree"} <= proj_cols:
                    for row in conn.execute("SELECT id, worktree FROM project"):
                        if row["id"] and row["worktree"]:
                            project_worktrees[str(row["id"])] = str(row["worktree"])

            s_cols = _sqlite_columns(conn, session_tbl)
            if "id" not in s_cols:
                return StoreScanResult(
                    status=StoreStatus(
                        "opencode",
                        "unsupported",
                        loc_tuple,
                        0,
                        0,
                        0,
                        0,
                        (f"{session_tbl} table missing id column",),
                    ),
                    sessions=(),
                    native_ids=frozenset(),
                )

            select_cols = [
                col
                for col in (
                    "id",
                    "project_id",
                    "parent_id",
                    "directory",
                    "time_created",
                    "time_updated",
                )
                if col in s_cols
            ]
            session_rows = conn.execute(
                f'SELECT {", ".join(select_cols)} FROM "{session_tbl}"'
            ).fetchall()
            if not session_rows:
                return StoreScanResult(
                    status=StoreStatus(
                        "opencode",
                        "empty",
                        loc_tuple,
                        0,
                        0,
                        0,
                        0,
                        ("database has 0 session rows",) + base_notes,
                    ),
                    sessions=(),
                    native_ids=frozenset(),
                )

            m_cols = _sqlite_columns(conn, msg_tbl)
            p_cols = _sqlite_columns(conn, part_tbl)

            msg_order_cols = [c for c in ("seq", "time_created") if c in m_cols]
            if not msg_order_cols and "id" in m_cols:
                msg_order_cols = ["id"]
            msg_order_sql = (
                f" ORDER BY {', '.join(f'{c} ASC' for c in msg_order_cols)}"
                if msg_order_cols
                else ""
            )

            part_order_candidates = (
                ("time_created", "ordinal")
                if "ordinal" in p_cols
                else ("time_created", "id")
            )
            part_order_cols = [c for c in part_order_candidates if c in p_cols]
            part_order_sql = (
                f" ORDER BY {', '.join(f'{c} ASC' for c in part_order_cols)}"
                if part_order_cols
                else ""
            )

            msg_select = [c for c in ("id", "type", "role", "data") if c in m_cols]
            part_select = [
                c
                for c in ("message_id", "type", "time_created", "data")
                if c in p_cols
            ]

            sessions: list[SessionRecord] = []
            native_ids: set[str] = set()

            for srow in session_rows:
                sid = str(srow["id"])
                native_ids.add(sid)
                parent_id = (
                    str(srow["parent_id"])
                    if "parent_id" in s_cols and srow["parent_id"]
                    else None
                )
                directory = (
                    str(srow["directory"])
                    if "directory" in s_cols and srow["directory"]
                    else None
                )
                if not directory and "project_id" in s_cols and srow["project_id"]:
                    directory = project_worktrees.get(str(srow["project_id"]))

                first_ts: datetime | None = None
                last_ts: datetime | None = None
                if "time_created" in s_cols:
                    first_ts, last_ts = update_bounds(
                        first_ts, last_ts, parse_timestamp(srow["time_created"])
                    )
                if "time_updated" in s_cols:
                    first_ts, last_ts = update_bounds(
                        first_ts, last_ts, parse_timestamp(srow["time_updated"])
                    )

                msg_roles: dict[str, str] = {}
                msg_turns: dict[str, int] = {}
                turn_index = 0
                if "session_id" in m_cols and "id" in m_cols and msg_select:
                    messages = conn.execute(
                        f'SELECT {", ".join(msg_select)} FROM "{msg_tbl}" '
                        f"WHERE session_id = ?{msg_order_sql}",
                        (sid,),
                    ).fetchall()
                    for mrow in messages:
                        mid = str(mrow["id"])
                        role = ""
                        if "role" in m_cols and mrow["role"]:
                            role = str(mrow["role"]).lower()
                        elif "type" in m_cols and mrow["type"]:
                            role = str(mrow["type"]).lower()
                        elif "data" in m_cols and mrow["data"]:
                            try:
                                mdata = json.loads(mrow["data"])
                                if isinstance(mdata, dict):
                                    role = str(
                                        mdata.get("role") or mdata.get("type") or ""
                                    ).lower()
                            except json.JSONDecodeError:
                                pass
                        msg_roles[mid] = role
                        if role == "user":
                            turn_index += 1
                        msg_turns[mid] = turn_index

                signals: list[RawSignal] = []
                if "session_id" in p_cols and part_select:
                    parts = conn.execute(
                        f'SELECT {", ".join(part_select)} FROM "{part_tbl}" '
                        f"WHERE session_id = ?{part_order_sql}",
                        (sid,),
                    ).fetchall()
                    for prow in parts:
                        mid = str(prow["message_id"]) if "message_id" in p_cols else ""
                        role = msg_roles.get(mid, "")
                        p_turn = msg_turns.get(mid, 0)
                        p_ts = (
                            parse_timestamp(prow["time_created"])
                            if "time_created" in p_cols
                            else None
                        )
                        first_ts, last_ts = update_bounds(first_ts, last_ts, p_ts)

                        pdata: dict[str, object] = {}
                        if "data" in p_cols and prow["data"]:
                            try:
                                loaded = json.loads(prow["data"])
                                if isinstance(loaded, dict):
                                    pdata = loaded
                            except json.JSONDecodeError:
                                pass

                        ptype = (
                            str(prow["type"]).lower()
                            if "type" in p_cols and prow["type"]
                            else str(pdata.get("type") or "").lower()
                        )

                        if ptype == "text" and role == "user":
                            text = pdata.get("text")
                            if isinstance(text, str) and text:
                                signals.extend(
                                    extract_explicit_signals(
                                        text, p_turn, p_ts, ctx.catalog
                                    )
                                )
                        elif ptype == "tool":
                            tool_name = pdata.get("tool") or pdata.get("name")
                            state = pdata.get("state")
                            tool_input: object = None
                            if isinstance(state, dict) and "input" in state:
                                tool_input = state.get("input")
                            elif "input" in pdata:
                                tool_input = pdata.get("input")
                            if isinstance(tool_name, str):
                                signals.extend(
                                    extract_tool_signals(
                                        tool_name,
                                        tool_input,
                                        p_turn,
                                        p_ts,
                                        ctx.catalog,
                                    )
                                )

                sessions.append(
                    SessionRecord(
                        harness="opencode",
                        session_id=sid,
                        native_id=sid,
                        parent_session_id=parent_id,
                        is_subagent=bool(parent_id),
                        cwd=directory,
                        first_activity=first_ts,
                        last_activity=last_ts,
                        signals=tuple(signals),
                        source_path=str(db_path),
                    )
                )
    except sqlite3.Error as exc:
        return StoreScanResult(
            status=StoreStatus(
                "opencode",
                "error",
                loc_tuple,
                0,
                0,
                0,
                0,
                (f"sqlite read error: {exc}",),
            ),
            sessions=(),
            native_ids=frozenset(),
        )

    return StoreScanResult(
        status=StoreStatus(
            "opencode", "ok", loc_tuple, len(sessions), 0, 0, 0, base_notes
        ),
        sessions=tuple(sessions),
        native_ids=frozenset(native_ids),
    )


def _discover_antigravity_profiles(roots: Sequence[Path]) -> list[Path]:
    found: list[Path] = []
    seen: set[Path] = set()
    for root in roots:
        if not root.is_dir():
            continue
        candidates: list[Path] = []
        if (root / "brain").is_dir():
            candidates.append(root)
        for acp_brain in sorted(root.glob("*/antigravity-acp/brain")):
            if acp_brain.is_dir():
                candidates.append(acp_brain.parent)
        for candidate in candidates:
            resolved = candidate.resolve()
            if resolved not in seen:
                seen.add(resolved)
                found.append(resolved)
    return found


def _parse_workspace_uri_cwd(raw_uris: object) -> str | None:
    uris: list[str] = []
    if isinstance(raw_uris, str):
        text = raw_uris.strip()
        if text.startswith("["):
            try:
                parsed = json.loads(text)
                if isinstance(parsed, list):
                    uris = [u for u in parsed if isinstance(u, str)]
            except json.JSONDecodeError:
                pass
        elif text:
            uris = [text]
    for uri in uris:
        parsed_url = urlsplit(uri)
        path_str = unquote(parsed_url.path) if parsed_url.scheme == "file" else uri
        normalized = path_str.rstrip("/")
        if normalized and not normalized.endswith("/attachments"):
            return normalized
    return None


def _load_antigravity_summaries(
    profile_root: Path,
) -> tuple[dict[str, tuple[str | None, str | None, int, datetime | None]], list[str]]:
    db_path = profile_root / "conversation_summaries.db"
    if not db_path.is_file():
        return {}, []
    notes: list[str] = []
    wal_note = _sqlite_wal_note(db_path)
    if wal_note:
        notes.append(wal_note)
    result: dict[str, tuple[str | None, str | None, int, datetime | None]] = {}
    try:
        with closing(open_sqlite_readonly(db_path)) as conn:
            tables = _sqlite_tables(conn)
            if "conversation_summaries" not in tables:
                return {}, notes
            cols = _sqlite_columns(conn, "conversation_summaries")
            if "conversation_id" not in cols:
                return {}, notes
            select_cols = [
                c
                for c in (
                    "conversation_id",
                    "workspace_uris",
                    "parent_conversation_id",
                    "nesting_depth",
                    "last_modified_time",
                )
                if c in cols
            ]
            for row in conn.execute(
                f'SELECT {", ".join(select_cols)} FROM conversation_summaries'
            ):
                cid = str(row["conversation_id"])
                cwd = (
                    _parse_workspace_uri_cwd(row["workspace_uris"])
                    if "workspace_uris" in cols
                    else None
                )
                parent_id = (
                    str(row["parent_conversation_id"]).strip() or None
                    if "parent_conversation_id" in cols
                    and row["parent_conversation_id"]
                    else None
                )
                depth = (
                    int(row["nesting_depth"])
                    if "nesting_depth" in cols and row["nesting_depth"] is not None
                    else 0
                )
                mod_ts = (
                    parse_timestamp(row["last_modified_time"])
                    if "last_modified_time" in cols
                    else None
                )
                result[cid] = (cwd, parent_id, depth, mod_ts)
    except sqlite3.Error:
        notes.append(
            "failed to read conversation_summaries.db; workspace and parent metadata unavailable"
        )
        return {}, notes
    return result, notes


def _unquote_compact_args(args: object) -> object:
    if not isinstance(args, dict):
        return args
    cleaned: dict[str, object] = {}
    for key, value in args.items():
        if isinstance(value, str) and len(value) >= 2 and value[0] == '"' and value[-1] == '"':
            try:
                cleaned[key] = json.loads(value)
                continue
            except json.JSONDecodeError:
                pass
        cleaned[key] = value
    return cleaned


def _scan_antigravity_transcript(
    log_path: Path, is_compact: bool, catalog: SkillCatalog
) -> tuple[datetime | None, datetime | None, list[RawSignal]]:
    first_ts: datetime | None = None
    last_ts: datetime | None = None
    turn_index = 0
    signals: list[RawSignal] = []

    with log_path.open("r", encoding="utf-8", errors="replace") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(event, dict):
                continue

            ts = parse_timestamp(event.get("created_at"))
            first_ts, last_ts = update_bounds(first_ts, last_ts, ts)

            event_type = event.get("type")
            if event_type == "USER_INPUT":
                content = event.get("content")
                if isinstance(content, str) and content:
                    turn_index += 1
                    signals.extend(
                        extract_explicit_signals(content, turn_index, ts, catalog)
                    )
            elif event_type == "PLANNER_RESPONSE":
                tool_calls = event.get("tool_calls")
                if not isinstance(tool_calls, list):
                    continue
                for tc in tool_calls:
                    if not isinstance(tc, dict):
                        continue
                    tool_name = tc.get("name")
                    if not isinstance(tool_name, str):
                        continue
                    tool_args = tc.get("args")
                    if is_compact:
                        tool_args = _unquote_compact_args(tool_args)
                    signals.extend(
                        extract_tool_signals(
                            tool_name, tool_args, turn_index, ts, catalog
                        )
                    )

    return first_ts, last_ts, signals


def scan_antigravity(ctx: ScanContext) -> StoreScanResult:
    profiles = _discover_antigravity_profiles(ctx.locations.antigravity_dirs)
    if not profiles:
        return StoreScanResult(
            status=StoreStatus(
                "antigravity",
                "missing",
                tuple(str(p) for p in ctx.locations.antigravity_dirs),
                0,
                0,
                0,
                0,
                (),
            ),
            sessions=(),
            native_ids=frozenset(),
        )

    loc_tuple = tuple(str(p) for p in profiles)
    sessions: list[SessionRecord] = []
    native_ids: set[str] = set()
    skipped_files = 0
    seen_convs: set[str] = set()
    notes: list[str] = []

    for profile in profiles:
        summaries, summary_notes = _load_antigravity_summaries(profile)
        notes.extend(summary_notes)
        brain_dir = profile / "brain"
        for conv_dir in sorted(brain_dir.iterdir()):
            if not conv_dir.is_dir():
                continue
            conv_id = conv_dir.name
            if conv_id in seen_convs:
                continue
            logs_dir = conv_dir / ".system_generated" / "logs"
            full_log = logs_dir / "transcript_full.jsonl"
            compact_log = logs_dir / "transcript.jsonl"
            if full_log.is_file():
                log_path = full_log
                is_compact = False
            elif compact_log.is_file():
                log_path = compact_log
                is_compact = True
            else:
                continue

            seen_convs.add(conv_id)
            summary_cwd, parent_id, depth, summary_ts = summaries.get(
                conv_id, (None, None, 0, None)
            )
            try:
                first_ts, last_ts, signals = _scan_antigravity_transcript(
                    log_path, is_compact, ctx.catalog
                )
            except OSError:
                skipped_files += 1
                continue

            if first_ts is None:
                fallback_ts = summary_ts or file_mtime_utc(log_path)
                first_ts, last_ts = fallback_ts, fallback_ts

            native_ids.add(conv_id)
            sessions.append(
                SessionRecord(
                    harness="antigravity",
                    session_id=conv_id,
                    native_id=conv_id,
                    parent_session_id=parent_id,
                    is_subagent=bool(parent_id) or depth > 0,
                    cwd=summary_cwd,
                    first_activity=first_ts,
                    last_activity=last_ts,
                    signals=tuple(signals),
                    source_path=str(log_path),
                )
            )

    if skipped_files:
        notes.append(f"skipped {skipped_files} unreadable transcripts")

    if not sessions:
        if skipped_files > 0:
            return StoreScanResult(
                status=StoreStatus(
                    "antigravity",
                    "error",
                    loc_tuple,
                    0,
                    0,
                    0,
                    skipped_files,
                    tuple(dict.fromkeys(notes)),
                ),
                sessions=(),
                native_ids=frozenset(),
            )
        notes.insert(0, "no transcript logs found under brain/")
        return StoreScanResult(
            status=StoreStatus(
                "antigravity",
                "empty",
                loc_tuple,
                0,
                0,
                0,
                0,
                tuple(dict.fromkeys(notes)),
            ),
            sessions=(),
            native_ids=frozenset(),
        )

    return StoreScanResult(
        status=StoreStatus(
            "antigravity",
            "ok",
            loc_tuple,
            len(sessions),
            0,
            0,
            skipped_files,
            tuple(dict.fromkeys(notes)),
        ),
        sessions=tuple(sessions),
        native_ids=frozenset(native_ids),
    )


def _canonical_t3_provider(raw: object) -> str:
    if not isinstance(raw, str):
        return ""
    return T3_PROVIDER_MAP.get(raw.strip().lower(), raw.strip().lower())


def matches_project(cwd: str | None, patterns: Sequence[str]) -> bool:
    if not patterns:
        return True
    if not cwd:
        return False
    norm_cwd = cwd.replace("\\", "/").rstrip("/").lower()
    for pat in patterns:
        norm_pat = pat.replace("\\", "/").rstrip("/").lower()
        if not norm_pat:
            continue
        if norm_pat in norm_cwd:
            return True
    return False


def matches_time_window(
    first_activity: datetime | None,
    last_activity: datetime | None,
    filters: AuditFilters,
) -> bool:
    start = first_activity or last_activity
    end = last_activity or first_activity
    if filters.since is not None and (end is None or end < filters.since):
        return False
    if filters.until is not None and (start is None or start > filters.until):
        return False
    return True


def _resolve_t3_ancestor_context(
    tid: str,
    cwd: str | None,
    parent_id: str | None,
    thread_meta: dict[
        str, tuple[str | None, str | None, bool, datetime | None, datetime | None]
    ],
    dedup_aliases: dict[str, tuple[str, ...]],
    dedup_cwds: dict[str, str | None],
    subagent_parents: dict[str, str],
) -> tuple[str | None, bool]:
    effective_cwd = cwd
    has_dedup_ancestor = False
    cur = parent_id
    visited: set[str] = {tid}
    while cur and cur not in visited:
        visited.add(cur)
        if cur in thread_meta:
            anc_cwd, anc_parent, _, _, _ = thread_meta[cur]
            if effective_cwd is None and anc_cwd:
                effective_cwd = anc_cwd
            cur = anc_parent
        elif cur in dedup_aliases:
            has_dedup_ancestor = True
            if effective_cwd is None and dedup_cwds.get(cur):
                effective_cwd = dedup_cwds[cur]
            cur = subagent_parents.get(cur)
        else:
            break
    return effective_cwd, has_dedup_ancestor


def _extract_t3_turn_item_signals(
    itype: str,
    payload: dict[str, object],
    turn_index: int,
    its: datetime | None,
    catalog: SkillCatalog,
) -> tuple[int, list[RawSignal]]:
    if itype == "user_message":
        raw_text = payload.get("text")
        if raw_text is None:
            raw_text = payload.get("content")
        texts = _extract_text_blocks(raw_text)
        if not texts:
            return turn_index, []
        turn_index += 1
        return turn_index, extract_explicit_signals(
            "\n".join(texts), turn_index, its, catalog
        )
    if itype == "dynamic_tool":
        tool_name = payload.get("toolName") or payload.get("name")
        if not isinstance(tool_name, str):
            return turn_index, []
        return turn_index, extract_tool_signals(
            tool_name, payload.get("input"), turn_index, its, catalog
        )
    if itype == "command_execution":
        raw_input = payload.get("input")
        tool_input = raw_input if raw_input else payload
        return turn_index, extract_tool_signals(
            "bash", tool_input, turn_index, its, catalog
        )
    return turn_index, []


def scan_t3(ctx: ScanContext) -> StoreScanResult:
    db_path = ctx.locations.t3_db
    loc_tuple = (str(db_path),)
    if not db_path.is_file():
        return StoreScanResult(
            status=StoreStatus("t3", "missing", loc_tuple, 0, 0, 0, 0, ()),
            sessions=(),
            native_ids=frozenset(),
        )

    wal_note = _sqlite_wal_note(db_path)
    required_tables = {
        "orchestration_v2_projection_threads",
        "orchestration_v2_projection_provider_threads",
        "orchestration_v2_projection_turn_items",
    }

    try:
        with closing(open_sqlite_readonly(db_path)) as conn:
            tables = _sqlite_tables(conn)
            if not required_tables <= tables:
                return StoreScanResult(
                    status=StoreStatus(
                        "t3",
                        "unsupported",
                        loc_tuple,
                        0,
                        0,
                        0,
                        0,
                        ("missing required orchestration_v2_projection_* tables",),
                    ),
                    sessions=(),
                    native_ids=frozenset(),
                )

            t_cols = _sqlite_columns(conn, "orchestration_v2_projection_threads")
            ti_cols = _sqlite_columns(conn, "orchestration_v2_projection_turn_items")
            if "thread_id" not in t_cols or not (
                {"thread_id", "type", "payload_json"} <= ti_cols
            ):
                return StoreScanResult(
                    status=StoreStatus(
                        "t3",
                        "unsupported",
                        loc_tuple,
                        0,
                        0,
                        0,
                        0,
                        ("orchestration_v2_projection_* tables missing required columns",),
                    ),
                    sessions=(),
                    native_ids=frozenset(),
                )

            project_roots: dict[str, str] = {}
            if "projection_projects" in tables:
                pcols = _sqlite_columns(conn, "projection_projects")
                if {"project_id", "workspace_root"} <= pcols:
                    for row in conn.execute(
                        "SELECT project_id, workspace_root FROM projection_projects"
                    ):
                        if row["project_id"] and row["workspace_root"]:
                            project_roots[str(row["project_id"])] = str(
                                row["workspace_root"]
                            )

            subagent_parents: dict[str, str] = {}
            if "orchestration_v2_projection_subagents" in tables:
                scols = _sqlite_columns(conn, "orchestration_v2_projection_subagents")
                if {"child_thread_id", "thread_id"} <= scols:
                    for row in conn.execute(
                        "SELECT child_thread_id, thread_id "
                        "FROM orchestration_v2_projection_subagents "
                        "WHERE child_thread_id IS NOT NULL AND child_thread_id != ''"
                    ):
                        subagent_parents[str(row["child_thread_id"])] = str(
                            row["thread_id"]
                        )

            pt_cols = _sqlite_columns(
                conn, "orchestration_v2_projection_provider_threads"
            )
            pt_select = [
                c
                for c in (
                    "thread_id",
                    "provider",
                    "driver",
                    "provider_session_id",
                    "payload_json",
                )
                if c in pt_cols
            ]
            thread_native_refs: dict[str, list[tuple[str, str]]] = defaultdict(list)
            if "thread_id" in pt_cols and pt_select:
                for row in conn.execute(
                    f"SELECT {', '.join(pt_select)} "
                    "FROM orchestration_v2_projection_provider_threads"
                ):
                    tid = str(row["thread_id"])
                    prov = _canonical_t3_provider(
                        row["provider"] if "provider" in pt_cols else None
                    ) or _canonical_t3_provider(
                        row["driver"] if "driver" in pt_cols else None
                    )
                    if (
                        "provider_session_id" in pt_cols
                        and row["provider_session_id"]
                    ):
                        thread_native_refs[tid].append(
                            (prov, str(row["provider_session_id"]))
                        )
                    if "payload_json" not in pt_cols or not row["payload_json"]:
                        continue
                    try:
                        pdata = json.loads(row["payload_json"])
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(pdata, dict):
                        continue
                    ref = pdata.get("nativeThreadRef")
                    if not isinstance(ref, dict):
                        continue
                    ref_prov = _canonical_t3_provider(ref.get("driver")) or prov
                    nid = ref.get("nativeId")
                    if isinstance(nid, str) and nid:
                        thread_native_refs[tid].append((ref_prov, nid))

            t_select = [
                c
                for c in (
                    "thread_id",
                    "project_id",
                    "created_at",
                    "updated_at",
                    "payload_json",
                )
                if c in t_cols
            ]
            t_rows = conn.execute(
                f"SELECT {', '.join(t_select)} FROM orchestration_v2_projection_threads"
            ).fetchall()

            if not t_rows:
                empty_notes = ("database has 0 threads",) + (
                    (wal_note,) if wal_note else ()
                )
                return StoreScanResult(
                    status=StoreStatus(
                        "t3",
                        "empty",
                        loc_tuple,
                        0,
                        0,
                        0,
                        0,
                        empty_notes,
                    ),
                    sessions=(),
                    native_ids=frozenset(),
                )

            thread_meta: dict[
                str,
                tuple[str | None, str | None, bool, datetime | None, datetime | None],
            ] = {}
            dedup_aliases: dict[str, tuple[str, ...]] = {}
            dedup_cwds: dict[str, str | None] = {}
            deduplicated = 0

            for row in t_rows:
                tid = str(row["thread_id"])
                cwd: str | None = None
                if "payload_json" in t_cols and row["payload_json"]:
                    try:
                        tdata = json.loads(row["payload_json"])
                        if isinstance(tdata, dict):
                            wt = tdata.get("worktreePath")
                            if isinstance(wt, str) and wt:
                                cwd = wt
                    except json.JSONDecodeError:
                        pass
                if not cwd and "project_id" in t_cols and row["project_id"]:
                    cwd = project_roots.get(str(row["project_id"]))

                refs = thread_native_refs.get(tid, ())
                matched_nids = tuple(
                    dict.fromkeys(
                        nid
                        for prov, nid in refs
                        if (prov in ctx.scanned_native_harnesses or not prov)
                        and nid in ctx.native_seen_ids
                    )
                )
                if matched_nids:
                    deduplicated += 1
                    dedup_aliases[tid] = matched_nids
                    dedup_cwds[tid] = cwd
                    continue

                parent_id = subagent_parents.get(tid)
                is_subagent = parent_id is not None
                first_ts: datetime | None = None
                last_ts: datetime | None = None
                if "created_at" in t_cols:
                    first_ts, last_ts = update_bounds(
                        first_ts, last_ts, parse_timestamp(row["created_at"])
                    )
                if "updated_at" in t_cols:
                    first_ts, last_ts = update_bounds(
                        first_ts, last_ts, parse_timestamp(row["updated_at"])
                    )
                thread_meta[tid] = (cwd, parent_id, is_subagent, first_ts, last_ts)

            non_dup_count = len(thread_meta)
            query_tids: set[str] = set()
            for tid, (cwd, parent_id, is_subagent, first_ts, last_ts) in thread_meta.items():
                if not ctx.filters.include_subagents and is_subagent:
                    continue
                if not matches_time_window(first_ts, last_ts, ctx.filters):
                    continue
                effective_cwd, has_dedup_ancestor = _resolve_t3_ancestor_context(
                    tid,
                    cwd,
                    parent_id,
                    thread_meta,
                    dedup_aliases,
                    dedup_cwds,
                    subagent_parents,
                )
                if effective_cwd is not None or not has_dedup_ancestor:
                    if not matches_project(effective_cwd, ctx.filters.projects):
                        continue
                query_tids.add(tid)

            ancestors_needed: set[str] = set()
            for tid in list(query_tids):
                cur = thread_meta[tid][1]
                seen_walk: set[str] = {tid}
                while cur and cur in thread_meta and cur not in seen_walk:
                    seen_walk.add(cur)
                    ancestors_needed.add(cur)
                    cur = thread_meta[cur][1]

            ti_select = [
                c for c in ("type", "updated_at", "payload_json") if c in ti_cols
            ]
            ti_order_sql = " ORDER BY ordinal ASC" if "ordinal" in ti_cols else ""

            sessions: list[SessionRecord] = []
            for tid in sorted(query_tids | ancestors_needed):
                cwd, parent_id, is_subagent, first_ts, last_ts = thread_meta[tid]
                turn_index = 0
                signals: list[RawSignal] = []

                item_rows = conn.execute(
                    f"SELECT {', '.join(ti_select)} "
                    "FROM orchestration_v2_projection_turn_items "
                    "WHERE thread_id = ? "
                    "AND type IN ('user_message', 'dynamic_tool', 'command_execution')"
                    f"{ti_order_sql}",
                    (tid,),
                ).fetchall()

                for irow in item_rows:
                    itype = str(irow["type"])
                    its = (
                        parse_timestamp(irow["updated_at"])
                        if "updated_at" in ti_cols
                        else None
                    )
                    payload_raw = irow["payload_json"]
                    if not payload_raw:
                        continue
                    try:
                        payload = json.loads(payload_raw)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(payload, dict):
                        continue
                    turn_index, item_signals = _extract_t3_turn_item_signals(
                        itype, payload, turn_index, its, ctx.catalog
                    )
                    signals.extend(item_signals)

                sessions.append(
                    SessionRecord(
                        harness="t3",
                        session_id=tid,
                        native_id=tid,
                        parent_session_id=parent_id,
                        is_subagent=is_subagent,
                        cwd=cwd,
                        first_activity=first_ts,
                        last_activity=last_ts,
                        signals=tuple(signals),
                        source_path=str(db_path),
                    )
                )
    except sqlite3.Error as exc:
        return StoreScanResult(
            status=StoreStatus(
                "t3",
                "error",
                loc_tuple,
                0,
                0,
                0,
                0,
                (f"sqlite read error: {exc}",),
            ),
            sessions=(),
            native_ids=frozenset(),
        )

    notes: list[str] = []
    if wal_note:
        notes.append(wal_note)
    if deduplicated:
        notes.append(
            f"deduplicated {deduplicated} threads already covered by native stores"
        )

    return StoreScanResult(
        status=StoreStatus(
            "t3",
            "ok",
            loc_tuple,
            non_dup_count,
            0,
            deduplicated,
            0,
            tuple(notes),
        ),
        sessions=tuple(sessions),
        native_ids=frozenset(),
        dedup_parent_aliases=dedup_aliases,
    )


StoreScanner = Callable[[ScanContext], StoreScanResult]

STORE_ADAPTERS: dict[str, StoreScanner] = {
    "claude": scan_claude,
    "codex": scan_codex,
    "pi": scan_pi,
    "opencode": scan_opencode,
    "antigravity": scan_antigravity,
    "t3": scan_t3,
}


def _topological_order(sessions: Sequence[SessionRecord]) -> list[SessionRecord]:
    indices_by_key: dict[tuple[str, str], list[int]] = defaultdict(list)
    for idx, session in enumerate(sessions):
        indices_by_key[(session.harness, session.session_id)].append(idx)

    ordered: list[SessionRecord] = []
    state: list[int] = [0] * len(sessions)

    def visit(idx: int) -> None:
        if state[idx] != 0:
            return
        state[idx] = 1
        session = sessions[idx]
        if session.parent_session_id:
            parent_key = (session.harness, session.parent_session_id)
            for parent_idx in indices_by_key.get(parent_key, ()):
                visit(parent_idx)
        state[idx] = 2
        ordered.append(session)

    for idx in range(len(sessions)):
        visit(idx)
    return ordered


def _find_parent_dependency(
    skill_name: str,
    active_skills: Sequence[str],
    catalog: SkillCatalog,
    parent_active_skills: frozenset[str] = frozenset(),
) -> str | None:
    if skill_name in parent_active_skills:
        return skill_name
    for candidate in reversed(active_skills):
        if skill_name in catalog.transitive_deps.get(candidate, ()):
            return candidate
    return None


def classify_session(
    session: SessionRecord,
    catalog: SkillCatalog,
    parent_active_skills: Sequence[str],
) -> tuple[list[SkillInvocation], list[str]]:
    active_skills: list[str] = list(parent_active_skills)
    parent_skill_set = frozenset(parent_active_skills)
    explicit_in_turn: set[tuple[int, str]] = set()
    seen_in_session: set[str] = set()
    invocations: list[SkillInvocation] = []

    turns: dict[int, list[RawSignal]] = defaultdict(list)
    fallbacks: list[RawSignal] = []
    for sig in session.signals:
        if sig.kind_hint == "fallback":
            fallbacks.append(sig)
        else:
            turns[sig.turn_index].append(sig)

    for turn_index in sorted(turns):
        turn_signals = turns[turn_index]
        for sig in turn_signals:
            if sig.kind_hint != "explicit":
                continue
            key = (turn_index, sig.skill_name)
            if key in explicit_in_turn:
                continue
            explicit_in_turn.add(key)
            seen_in_session.add(sig.skill_name)
            active_skills.append(sig.skill_name)
            invocations.append(
                SkillInvocation(
                    harness=session.harness,
                    session_id=session.session_id,
                    skill_name=sig.skill_name,
                    kind="explicit",
                    parent_skill=None,
                    turn_index=turn_index,
                    timestamp=sig.timestamp,
                    source=sig.source,
                )
            )

        for sig in turn_signals:
            if sig.kind_hint != "model":
                continue
            if (turn_index, sig.skill_name) in explicit_in_turn:
                continue
            if sig.skill_name in seen_in_session:
                continue
            parent_skill = _find_parent_dependency(
                sig.skill_name, active_skills, catalog, parent_skill_set
            )
            kind = "dependency" if parent_skill is not None else "implicit"
            seen_in_session.add(sig.skill_name)
            active_skills.append(sig.skill_name)
            invocations.append(
                SkillInvocation(
                    harness=session.harness,
                    session_id=session.session_id,
                    skill_name=sig.skill_name,
                    kind=kind,
                    parent_skill=parent_skill,
                    turn_index=turn_index,
                    timestamp=sig.timestamp,
                    source=sig.source,
                )
            )

    for sig in fallbacks:
        if sig.skill_name in seen_in_session:
            continue
        parent_skill = _find_parent_dependency(
            sig.skill_name, active_skills, catalog, parent_skill_set
        )
        kind = "dependency" if parent_skill is not None else "implicit"
        seen_in_session.add(sig.skill_name)
        active_skills.append(sig.skill_name)
        invocations.append(
            SkillInvocation(
                harness=session.harness,
                session_id=session.session_id,
                skill_name=sig.skill_name,
                kind=kind,
                parent_skill=parent_skill,
                turn_index=sig.turn_index,
                timestamp=sig.timestamp,
                source=sig.source,
            )
        )

    return invocations, active_skills


def _invocation_in_window(
    inv: SkillInvocation,
    session: SessionRecord,
    filters: AuditFilters,
) -> bool:
    ts = inv.timestamp or session.last_activity or session.first_activity
    if filters.since is not None and (ts is None or ts < filters.since):
        return False
    if filters.until is not None and (ts is None or ts > filters.until):
        return False
    return True


def run_audit(
    catalog: SkillCatalog,
    locations: StoreLocations,
    filters: AuditFilters,
) -> AuditReport:
    ordered_harnesses = [h for h in VALID_HARNESSES if h in filters.harnesses]
    native_seen_ids: set[str] = set()
    scanned_native_harnesses: set[str] = set()
    raw_statuses: dict[str, StoreStatus] = {}
    all_sessions: list[SessionRecord] = []
    dedup_parent_aliases: dict[str, tuple[str, ...]] = {}

    for harness in ordered_harnesses:
        scanner = STORE_ADAPTERS[harness]
        ctx = ScanContext(
            locations=locations,
            catalog=catalog,
            filters=filters,
            native_seen_ids=frozenset(native_seen_ids),
            scanned_native_harnesses=frozenset(scanned_native_harnesses),
        )
        result = scanner(ctx)
        raw_statuses[harness] = result.status
        all_sessions.extend(result.sessions)
        if result.dedup_parent_aliases:
            dedup_parent_aliases.update(result.dedup_parent_aliases)
        if harness != "t3":
            scanned_native_harnesses.add(harness)
            native_seen_ids.update(result.native_ids)

    native_sessions = [s for s in all_sessions if s.harness != "t3"]
    t3_sessions = [s for s in all_sessions if s.harness == "t3"]
    ordered_sessions = _topological_order(native_sessions) + _topological_order(
        t3_sessions
    )
    effective_cwds: dict[tuple[str, str], str | None] = {}
    active_by_session: dict[tuple[str, str], list[str]] = {}
    cwd_by_native_id: dict[str, str | None] = {}
    active_by_native_id: dict[str, list[str]] = {}
    matched_per_harness: Counter[str] = Counter()
    sessions_with_skills_per_harness: dict[str, set[str]] = defaultdict(set)
    matched_invocations: list[SkillInvocation] = []

    for session in ordered_sessions:
        key = (session.harness, session.session_id)
        parent_key = (
            (session.harness, session.parent_session_id)
            if session.parent_session_id
            else None
        )
        effective_cwd = session.cwd
        parent_active: list[str] = []

        if parent_key is not None:
            if parent_key in active_by_session:
                parent_active = active_by_session[parent_key]
                if not effective_cwd:
                    effective_cwd = effective_cwds.get(parent_key)
            elif (
                session.harness == "t3"
                and session.parent_session_id in dedup_parent_aliases
            ):
                for nid in dedup_parent_aliases[session.parent_session_id]:
                    if nid in active_by_native_id:
                        parent_active = active_by_native_id[nid]
                        if not effective_cwd:
                            effective_cwd = cwd_by_native_id.get(nid)
                        break

        effective_cwds[key] = effective_cwd
        session_invocations, active_skills = classify_session(
            session, catalog, parent_active
        )
        active_by_session[key] = active_skills
        if session.harness != "t3" and session.native_id:
            active_by_native_id[session.native_id] = active_skills
            cwd_by_native_id[session.native_id] = effective_cwd
            if session.session_id != session.native_id:
                active_by_native_id.setdefault(session.session_id, active_skills)
                cwd_by_native_id.setdefault(session.session_id, effective_cwd)

        if not filters.include_subagents and session.is_subagent:
            continue
        if not matches_time_window(
            session.first_activity, session.last_activity, filters
        ):
            continue
        if not matches_project(effective_cwd, filters.projects):
            continue

        matched_per_harness[session.harness] += 1
        kept = [
            inv
            for inv in session_invocations
            if _invocation_in_window(inv, session, filters)
        ]
        if kept:
            sessions_with_skills_per_harness[session.harness].add(session.session_id)
            matched_invocations.extend(kept)

    final_stores: list[StoreStatus] = [
        replace(raw_statuses[harness], sessions_matched=matched_per_harness[harness])
        for harness in ordered_harnesses
    ]

    sessions_scanned = sum(s.sessions_scanned for s in final_stores)
    sessions_matched = sum(s.sessions_matched for s in final_stores)
    sessions_with_skills = sum(
        len(sids) for sids in sessions_with_skills_per_harness.values()
    )

    skill_sessions: dict[str, set[tuple[str, str]]] = defaultdict(set)
    skill_kind_counts: dict[str, Counter[str]] = defaultdict(Counter)
    skill_harness_counts: dict[str, Counter[str]] = defaultdict(Counter)
    skill_last_used: dict[str, datetime | None] = {}

    harness_kind_counts: dict[str, Counter[str]] = defaultdict(Counter)
    harness_unique_skills: dict[str, set[str]] = defaultdict(set)

    for inv in matched_invocations:
        skill_sessions[inv.skill_name].add((inv.harness, inv.session_id))
        skill_kind_counts[inv.skill_name][inv.kind] += 1
        skill_harness_counts[inv.skill_name][inv.harness] += 1
        prev_last = skill_last_used.get(inv.skill_name)
        if inv.timestamp is not None and (
            prev_last is None or inv.timestamp > prev_last
        ):
            skill_last_used[inv.skill_name] = inv.timestamp

        harness_kind_counts[inv.harness][inv.kind] += 1
        harness_unique_skills[inv.harness].add(inv.skill_name)

    skill_metrics_list: list[SkillMetrics] = []
    metrics_by_name: dict[str, SkillMetrics] = {}
    for name, spec in catalog.skills.items():
        counts = skill_kind_counts.get(name)
        if not counts:
            continue
        explicit_c = counts["explicit"]
        implicit_c = counts["implicit"]
        dep_c = counts["dependency"]
        total_c = explicit_c + implicit_c + dep_c
        metric = SkillMetrics(
            name=name,
            policy="explicit-only" if spec.explicit_only else "model-invocable",
            sessions=len(skill_sessions[name]),
            total=total_c,
            explicit=explicit_c,
            implicit=implicit_c,
            dependency=dep_c,
            harnesses=dict(sorted(skill_harness_counts[name].items())),
            last_used=skill_last_used.get(name),
        )
        skill_metrics_list.append(metric)
        metrics_by_name[name] = metric

    skill_metrics_list.sort(key=lambda m: (-m.sessions, -m.total, m.name))

    harness_metrics_list: list[HarnessMetrics] = []
    for st in final_stores:
        h = st.harness
        hc = harness_kind_counts[h]
        explicit_c = hc["explicit"]
        implicit_c = hc["implicit"]
        dep_c = hc["dependency"]
        harness_metrics_list.append(
            HarnessMetrics(
                harness=h,
                state=st.state,
                sessions_scanned=st.sessions_scanned,
                sessions_matched=st.sessions_matched,
                sessions_with_skills=len(sessions_with_skills_per_harness[h]),
                total_invocations=explicit_c + implicit_c + dep_c,
                explicit=explicit_c,
                implicit=implicit_c,
                dependency=dep_c,
                unique_skills=len(harness_unique_skills[h]),
            )
        )

    health_list: list[ModelInvocableHealth] = []
    for name in catalog.model_invocable_names:
        m = metrics_by_name.get(name)
        sess_count = m.sessions if m else 0
        rate = (
            round(sess_count / sessions_matched, 4) if sessions_matched > 0 else 0.0
        )
        explicit_c = m.explicit if m else 0
        implicit_c = m.implicit if m else 0
        dep_c = m.dependency if m else 0
        total_c = m.total if m else 0
        if sess_count == 0:
            status = "unused"
        elif implicit_c >= 3 and rate >= 0.5:
            status = "noisy"
        else:
            status = "active"
        health_list.append(
            ModelInvocableHealth(
                name=name,
                sessions=sess_count,
                session_rate=rate,
                total=total_c,
                explicit=explicit_c,
                implicit=implicit_c,
                dependency=dep_c,
                status=status,
            )
        )
    health_list.sort(key=lambda h: (-h.sessions, -h.implicit, h.name))

    zero_model = tuple(
        name for name in catalog.model_invocable_names if name not in metrics_by_name
    )
    zero_explicit = tuple(
        name for name in catalog.explicit_only_names if name not in metrics_by_name
    )

    unexpected = sorted(
        (
            m
            for m in skill_metrics_list
            if m.policy == "explicit-only" and m.implicit > 0
        ),
        key=lambda m: (-m.implicit, -m.sessions, m.name),
    )

    return AuditReport(
        generated_at=filters.now,
        filters=filters,
        catalog=catalog,
        stores=tuple(final_stores),
        sessions_scanned=sessions_scanned,
        sessions_matched=sessions_matched,
        sessions_with_skills=sessions_with_skills,
        invocations=tuple(matched_invocations),
        skill_metrics=tuple(skill_metrics_list),
        harness_metrics=tuple(harness_metrics_list),
        model_invocable_health=tuple(health_list),
        zero_usage_model_invocable=zero_model,
        zero_usage_explicit_only=zero_explicit,
        unexpected_implicit=tuple(unexpected),
    )


def format_path(raw: str, *, redact_paths: bool) -> str:
    replacement = "<HOME>" if redact_paths else "~"
    home_path = Path.home()
    candidates = {str(home_path)}
    try:
        candidates.add(str(home_path.resolve()))
    except OSError:
        pass
    for home in sorted(candidates, key=len, reverse=True):
        if not home or home == "/":
            continue
        if raw == home:
            return replacement
        if raw.startswith(home + os.sep) or raw.startswith(home + "/"):
            return replacement + raw[len(home) :]
    if redact_paths and (raw == "~" or raw.startswith("~/")):
        return "<HOME>" + raw[1:]
    return raw


def _md_cell(text: str) -> str:
    return (
        text.replace("|", "\\|")
        .replace("\r\n", " ")
        .replace("\n", " ")
        .replace("\r", " ")
    )


def format_iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def report_to_dict(report: AuditReport) -> dict[str, object]:
    redact = report.filters.redact_paths
    explicit_inv = sum(1 for i in report.invocations if i.kind == "explicit")
    implicit_inv = sum(1 for i in report.invocations if i.kind == "implicit")
    dep_inv = sum(1 for i in report.invocations if i.kind == "dependency")
    zero_count = len(report.zero_usage_model_invocable) + len(
        report.zero_usage_explicit_only
    )

    return {
        "generated_at": format_iso(report.generated_at),
        "filters": {
            "harnesses": list(report.filters.harnesses),
            "include_subagents": report.filters.include_subagents,
            "projects": [
                format_path(p, redact_paths=redact) for p in report.filters.projects
            ],
            "redact_paths": redact,
            "since": format_iso(report.filters.since),
            "top": report.filters.top,
            "until": format_iso(report.filters.until),
        },
        "catalog": {
            "explicit_only_count": len(report.catalog.explicit_only_names),
            "model_invocable_count": len(report.catalog.model_invocable_names),
            "total_skills": len(report.catalog.skills),
        },
        "summary": {
            "dependency_invocations": dep_inv,
            "explicit_invocations": explicit_inv,
            "implicit_invocations": implicit_inv,
            "sessions_matched": report.sessions_matched,
            "sessions_scanned": report.sessions_scanned,
            "sessions_with_skills": report.sessions_with_skills,
            "total_invocations": len(report.invocations),
            "used_skills_count": len(report.skill_metrics),
            "zero_usage_skills_count": zero_count,
        },
        "stores": [
            {
                "harness": s.harness,
                "locations": [
                    format_path(loc, redact_paths=redact) for loc in s.locations
                ],
                "notes": list(s.notes),
                "sessions_deduplicated": s.sessions_deduplicated,
                "sessions_matched": s.sessions_matched,
                "sessions_scanned": s.sessions_scanned,
                "skipped_files": s.skipped_files,
                "state": s.state,
            }
            for s in report.stores
        ],
        "skills": [
            {
                "dependency": m.dependency,
                "explicit": m.explicit,
                "harnesses": m.harnesses,
                "implicit": m.implicit,
                "last_used": format_iso(m.last_used),
                "name": m.name,
                "policy": m.policy,
                "sessions": m.sessions,
                "total": m.total,
            }
            for m in report.skill_metrics
        ],
        "harnesses": [
            {
                "dependency": h.dependency,
                "explicit": h.explicit,
                "harness": h.harness,
                "implicit": h.implicit,
                "sessions_matched": h.sessions_matched,
                "sessions_scanned": h.sessions_scanned,
                "sessions_with_skills": h.sessions_with_skills,
                "state": h.state,
                "total_invocations": h.total_invocations,
                "unique_skills": h.unique_skills,
            }
            for h in report.harness_metrics
        ],
        "model_invocable_health": [
            {
                "dependency": h.dependency,
                "explicit": h.explicit,
                "implicit": h.implicit,
                "name": h.name,
                "session_rate": h.session_rate,
                "sessions": h.sessions,
                "status": h.status,
                "total": h.total,
            }
            for h in report.model_invocable_health
        ],
        "zero_usage": {
            "explicit_only": list(report.zero_usage_explicit_only),
            "model_invocable": list(report.zero_usage_model_invocable),
        },
        "unexpected_implicit": [
            {
                "dependency": m.dependency,
                "explicit": m.explicit,
                "harnesses": m.harnesses,
                "implicit": m.implicit,
                "name": m.name,
                "sessions": m.sessions,
                "total": m.total,
            }
            for m in report.unexpected_implicit
        ],
    }


def render_json(report: AuditReport) -> str:
    return json.dumps(report_to_dict(report), indent=2, sort_keys=True) + "\n"


def render_markdown(report: AuditReport) -> str:
    redact = report.filters.redact_paths
    explicit_inv = sum(1 for i in report.invocations if i.kind == "explicit")
    implicit_inv = sum(1 for i in report.invocations if i.kind == "implicit")
    dep_inv = sum(1 for i in report.invocations if i.kind == "dependency")
    zero_count = len(report.zero_usage_model_invocable) + len(
        report.zero_usage_explicit_only
    )

    lines: list[str] = ["# Skill Usage Audit", ""]

    window_parts: list[str] = []
    if report.filters.since:
        window_parts.append(f"since {format_iso(report.filters.since)}")
    if report.filters.until:
        window_parts.append(f"until {format_iso(report.filters.until)}")
    window_desc = ", ".join(window_parts) if window_parts else "all time"

    lines.append("## Summary")
    lines.append("")
    lines.append(f"- Generated at: {format_iso(report.generated_at)}")
    lines.append(f"- Window: {window_desc}")
    if report.filters.projects:
        shown_projects = ", ".join(
            format_path(p, redact_paths=redact) for p in report.filters.projects
        )
        lines.append(f"- Project filter: {shown_projects}")
    lines.append(
        f"- Catalog: {len(report.catalog.skills)} skills "
        f"({len(report.catalog.model_invocable_names)} model-invocable, "
        f"{len(report.catalog.explicit_only_names)} explicit-only)"
    )
    lines.append(
        f"- Sessions: {report.sessions_scanned} scanned, "
        f"{report.sessions_matched} matched, "
        f"{report.sessions_with_skills} with skill invocations"
    )
    lines.append(
        f"- Invocations: {len(report.invocations)} total "
        f"({explicit_inv} explicit, {implicit_inv} implicit, {dep_inv} dependency)"
    )
    lines.append(
        f"- Coverage: {len(report.skill_metrics)} used skills, "
        f"{zero_count} zero-usage skills"
    )
    lines.append("")

    lines.append("## Store Coverage and Gaps")
    lines.append("")
    lines.append(
        "| Harness | State | Locations | Scanned | Matched | Deduplicated | Skipped | Notes |"
    )
    lines.append("| --- | --- | --- | ---: | ---: | ---: | ---: | --- |")
    for store in report.stores:
        locs = ", ".join(
            f"`{format_path(loc, redact_paths=redact)}`" for loc in store.locations
        )
        note_str = "; ".join(store.notes) if store.notes else "-"
        lines.append(
            f"| {_md_cell(store.harness)} | {_md_cell(store.state)} | {_md_cell(locs)} | "
            f"{store.sessions_scanned} | {store.sessions_matched} | "
            f"{store.sessions_deduplicated} | {store.skipped_files} | {_md_cell(note_str)} |"
        )
    lines.append("")

    lines.append("## Top Skills")
    lines.append("")
    if not report.skill_metrics:
        lines.append("No skill invocations matched the current filters.")
        lines.append("")
    else:
        shown = (
            report.skill_metrics
            if report.filters.top <= 0
            else report.skill_metrics[: report.filters.top]
        )
        lines.append(
            "| Skill | Policy | Sessions | Total | Explicit | Implicit | Dependency | Harnesses | Last Used |"
        )
        lines.append("| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | --- |")
        for m in shown:
            h_summary = ", ".join(f"{k}:{v}" for k, v in m.harnesses.items())
            last_used = (
                format_iso(m.last_used)[:10] if m.last_used is not None else "-"
            )
            lines.append(
                f"| `{m.name}` | {m.policy} | {m.sessions} | {m.total} | "
                f"{m.explicit} | {m.implicit} | {m.dependency} | {_md_cell(h_summary)} | {last_used} |"
            )
        if len(shown) < len(report.skill_metrics):
            lines.append("")
            lines.append(
                f"Showing top {len(shown)} of {len(report.skill_metrics)} used skills."
            )
        lines.append("")

    lines.append("## Per-Harness Breakdown")
    lines.append("")
    lines.append(
        "| Harness | State | Matched Sessions | Sessions with Skills | Total | Explicit | Implicit | Dependency | Unique Skills |"
    )
    lines.append("| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for hm in report.harness_metrics:
        lines.append(
            f"| {hm.harness} | {hm.state} | {hm.sessions_matched} | "
            f"{hm.sessions_with_skills} | {hm.total_invocations} | "
            f"{hm.explicit} | {hm.implicit} | {hm.dependency} | {hm.unique_skills} |"
        )
    lines.append("")

    lines.append("## Model-Invocable Skill Health")
    lines.append("")
    if not report.model_invocable_health:
        lines.append("No model-invocable skills found in the catalog.")
        lines.append("")
    else:
        lines.append(
            "| Skill | Status | Sessions | Session Rate | Explicit | Implicit | Dependency |"
        )
        lines.append("| --- | --- | ---: | ---: | ---: | ---: | ---: |")
        for health in report.model_invocable_health:
            pct = f"{health.session_rate * 100:.1f}%"
            lines.append(
                f"| `{health.name}` | {health.status} | {health.sessions} | "
                f"{pct} | {health.explicit} | {health.implicit} | {health.dependency} |"
            )
        lines.append("")

    lines.append("## Zero-Usage Skills")
    lines.append("")
    lines.append(f"### Model-Invocable ({len(report.zero_usage_model_invocable)})")
    lines.append("")
    if report.zero_usage_model_invocable:
        lines.append(
            ", ".join(f"`{name}`" for name in report.zero_usage_model_invocable)
        )
    else:
        lines.append("None.")
    lines.append("")
    lines.append(f"### Explicit-Only ({len(report.zero_usage_explicit_only)})")
    lines.append("")
    if report.zero_usage_explicit_only:
        lines.append(
            ", ".join(f"`{name}`" for name in report.zero_usage_explicit_only)
        )
    else:
        lines.append("None.")
    lines.append("")

    if report.unexpected_implicit:
        lines.append("## Unexpected Implicit Usage")
        lines.append("")
        lines.append(
            "Explicit-only skills loaded without a matching user invocation or active parent skill:"
        )
        lines.append("")
        lines.append(
            "| Skill | Sessions | Implicit | Explicit | Dependency | Harnesses |"
        )
        lines.append("| --- | ---: | ---: | ---: | ---: | --- |")
        for m in report.unexpected_implicit:
            h_summary = ", ".join(f"{k}:{v}" for k, v in m.harnesses.items())
            lines.append(
                f"| `{m.name}` | {m.sessions} | {m.implicit} | "
                f"{m.explicit} | {m.dependency} | {_md_cell(h_summary)} |"
            )
        lines.append("")

    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    default_skills = Path(__file__).resolve().parents[1] / "skills"
    home = Path.home()
    parser = argparse.ArgumentParser(
        prog="audit_skill_usage.py",
        description=(
            "Audit skill invocations across local Claude, Codex, Pi, OpenCode, "
            "Antigravity, and T3 transcripts without modifying any files."
        ),
    )
    parser.add_argument(
        "--skills-dir",
        type=Path,
        default=default_skills,
        help="Path to the skills catalog directory (default: repo skills/).",
    )
    parser.add_argument(
        "--format",
        choices=("markdown", "json"),
        default="markdown",
        help="Output format (default: markdown).",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=None,
        help="Include sessions active in the last N days.",
    )
    parser.add_argument(
        "--since",
        type=str,
        default=None,
        help="Include activity on or after DATE (YYYY-MM-DD or ISO-8601).",
    )
    parser.add_argument(
        "--until",
        type=str,
        default=None,
        help="Include activity on or before DATE (YYYY-MM-DD or ISO-8601).",
    )
    parser.add_argument(
        "--now",
        type=str,
        default=None,
        help="Override current UTC timestamp (ISO-8601) for deterministic runs.",
    )
    parser.add_argument(
        "--project",
        "--cwd",
        dest="projects",
        action="append",
        default=[],
        help="Filter sessions by project or working directory substring (repeatable).",
    )
    parser.add_argument(
        "--harness",
        action="append",
        default=[],
        help=(
            "Limit audit to specific harnesses (repeatable or comma-separated). "
            f"Valid values: {', '.join(VALID_HARNESSES)}."
        ),
    )
    parser.add_argument(
        "--exclude-subagents",
        "--no-subagents",
        dest="exclude_subagents",
        action="store_true",
        help="Exclude subagent sessions from matched counts and metrics.",
    )
    parser.add_argument(
        "--top",
        type=int,
        default=20,
        help="Maximum rows in the Top Skills markdown table; 0 shows all (default: 20).",
    )
    parser.add_argument(
        "--redact-paths",
        action="store_true",
        help="Replace the home directory prefix with <HOME> in output paths.",
    )
    parser.add_argument(
        "--claude-dir",
        type=Path,
        default=home / ".claude" / "projects",
        help="Override Claude Code projects directory.",
    )
    parser.add_argument(
        "--codex-dir",
        type=Path,
        default=home / ".codex",
        help="Override Codex home directory.",
    )
    parser.add_argument(
        "--pi-dir",
        type=Path,
        default=home / ".pi" / "agent" / "sessions",
        help="Override Pi sessions directory.",
    )
    parser.add_argument(
        "--opencode-db",
        type=Path,
        default=home / ".local" / "share" / "opencode" / "opencode.db",
        help="Override OpenCode SQLite database path.",
    )
    parser.add_argument(
        "--antigravity-dir",
        action="append",
        type=Path,
        default=[],
        help="Override Antigravity root directory (repeatable).",
    )
    parser.add_argument(
        "--t3-db",
        type=Path,
        default=home / ".t3" / "userdata" / "statev2.sqlite",
        help="Override T3 SQLite database path.",
    )
    return parser


def parse_harnesses(
    raw_values: Sequence[str], parser: argparse.ArgumentParser
) -> tuple[str, ...]:
    if not raw_values:
        return VALID_HARNESSES
    seen: set[str] = set()
    for entry in raw_values:
        for item in entry.split(","):
            name = item.strip().lower()
            if not name:
                continue
            if name not in VALID_HARNESSES:
                parser.error(
                    f"invalid --harness value {name!r}; choose from {', '.join(VALID_HARNESSES)}"
                )
            seen.add(name)
    if not seen:
        return VALID_HARNESSES
    return tuple(h for h in VALID_HARNESSES if h in seen)


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.now is not None:
        now = parse_timestamp(args.now)
        if now is None:
            parser.error(f"invalid --now timestamp: {args.now!r}")
    else:
        now = datetime.now(timezone.utc)

    if args.days is not None and args.days <= 0:
        parser.error("--days must be a positive integer")
    if args.days is not None and args.since is not None:
        parser.error("--days cannot be combined with --since")
    if args.top < 0:
        parser.error("--top must be 0 or greater")

    try:
        since = (
            now - timedelta(days=args.days)
            if args.days is not None
            else (
                parse_cli_date(args.since, end_of_day=False)
                if args.since is not None
                else None
            )
        )
        until = (
            parse_cli_date(args.until, end_of_day=True)
            if args.until is not None
            else None
        )
    except ValueError as exc:
        parser.error(str(exc))

    if since is not None and until is not None and since > until:
        parser.error("--since cannot be later than --until")

    harnesses = parse_harnesses(args.harness, parser)

    try:
        catalog = load_skill_catalog(args.skills_dir)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    home = Path.home()
    antigravity_dirs = (
        tuple(args.antigravity_dir)
        if args.antigravity_dir
        else (
            home / ".t3" / "userdata" / "providers" / "antigravity",
            home / ".gemini" / "antigravity-cli",
        )
    )
    locations = StoreLocations(
        claude_dir=args.claude_dir,
        codex_dir=args.codex_dir,
        pi_dir=args.pi_dir,
        opencode_db=args.opencode_db,
        antigravity_dirs=antigravity_dirs,
        t3_db=args.t3_db,
    )
    filters = AuditFilters(
        since=since,
        until=until,
        projects=tuple(args.projects),
        harnesses=harnesses,
        include_subagents=not args.exclude_subagents,
        top=args.top,
        redact_paths=args.redact_paths,
        now=now,
    )

    report = run_audit(catalog, locations, filters)
    output = (
        render_json(report)
        if args.format == "json"
        else render_markdown(report)
    )
    sys.stdout.write(output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
