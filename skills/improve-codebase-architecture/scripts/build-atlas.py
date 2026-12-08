#!/usr/bin/env python3
"""Build a compact, read-only structural atlas for architecture smell discovery.

Zero external dependencies (Python 3 standard library only). Uses optional
tree-sitter grammars automatically when installed and falls back cleanly to
fast stdlib parsing. Writes nothing to the target repository; optional caching
uses a user-local cache directory keyed by repo path, scope, and git HEAD.
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import importlib
import itertools
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import NamedTuple

try:
    import tomllib
except ImportError:
    tomllib = None


class RepoFiles(NamedTuple):
    sources: list[Path]
    csprojs: list[Path]
    props_files: list[Path]
    tsconfigs: list[Path]
    guardrails: list[Path]
    manifests: list[Path]


class CSharpFacts(NamedTuple):
    namespaces: list[str]
    usings: list[str]
    classes: list[str]
    max_ctor_params: int
    max_bool_params: int


class JsFacts(NamedTuple):
    specifiers: list[str]
    bool_option_count: int


class TsConfigResolver(NamedTuple):
    config_dir: Path
    base_dir: Path
    paths_map: dict[str, list[str]]

IGNORED_DIRS = {
    ".git",
    ".hg",
    ".svn",
    ".vs",
    ".vscode",
    ".idea",
    "node_modules",
    "bin",
    "obj",
    "dist",
    "build",
    "out",
    "coverage",
    ".next",
    ".nuxt",
    ".turbo",
    ".cache",
    "__pycache__",
    ".venv",
    "venv",
    "target",
    "vendor",
    "packages",
    "TestResults",
    "Migrations",
    "migrations",
}

GENERATED_SUFFIXES = (
    ".g.cs",
    ".g.i.cs",
    ".designer.cs",
    ".generated.cs",
    ".razor.g.cs",
    ".d.ts",
    ".min.js",
    ".min.css",
    ".bundle.js",
)

SOURCE_LANGS = {
    ".cs": "csharp",
    ".razor": "blazor",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".mts": "typescript",
    ".cts": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".py": "python",
    ".go": "go",
    ".rs": "rust",
}

HACK_RE = re.compile(r"\b(?:HACK|FIXME|WORKAROUND|XXX)\b", re.IGNORECASE)
ESCAPE_PATTERNS = {
    "csharp": re.compile(
        r"#pragma\s+warning\s+disable|\[SuppressMessage\b|\bnull!|\bdefault!|\bdynamic\s+\w+"
    ),
    "blazor": re.compile(
        r"#pragma\s+warning\s+disable|\[SuppressMessage\b|\bnull!|\bdefault!"
    ),
    "typescript": re.compile(
        r"\bas\s+any\b|@ts-expect-error|@ts-ignore|eslint-disable|biome-ignore"
    ),
    "javascript": re.compile(r"eslint-disable|biome-ignore|@ts-ignore"),
    "python": re.compile(r"#\s*type:\s*ignore|#\s*noqa\b"),
    "go": re.compile(r"//nolint\b"),
    "rust": re.compile(r"#\[allow\("),
}

C_LINE_COMMENT_RE = re.compile(r"//[^\n]*")
C_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)

CS_NAMESPACE_RE = re.compile(r"^\s*namespace\s+([A-Za-z_][A-Za-z0-9_.]*)", re.MULTILINE)
CS_USING_RE = re.compile(
    r"^\s*(?:global\s+)?using\s+(?:static\s+)?(?:[A-Za-z_][A-Za-z0-9_]*\s*=\s*)?([A-Za-z_][A-Za-z0-9_.]*)\s*;",
    re.MULTILINE,
)
RAZOR_USING_RE = re.compile(r"^\s*@using\s+([A-Za-z_][A-Za-z0-9_.]*)", re.MULTILINE)
RAZOR_INJECT_RE = re.compile(r"^\s*@inject\s+([^\s]+)\s+\w+", re.MULTILINE)
CS_CTOR_RE = re.compile(
    r"(?:public|internal|protected)\s+(?:[A-Za-z_][A-Za-z0-9_]*)\s*\(([^)]+)\)\s*(?::\s*(?:base|this)\b|\{|=>)",
    re.MULTILINE | re.DOTALL,
)
CS_PRIMARY_CTOR_RE = re.compile(
    r"\b(?:class|record|struct)\s+[A-Za-z_][A-Za-z0-9_]*(?:<[^>]+>)?\s*\(([^)]+)\)\s*(?::|\{|;)",
    re.MULTILINE | re.DOTALL,
)
CS_METHOD_SIG_RE = re.compile(
    r"(?:public|internal|protected|private)\s+(?:static\s+|async\s+|virtual\s+|override\s+)*"
    r"[A-Za-z0-9_<>,?.\[\]\s]+\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(([^)]+)\)",
    re.MULTILINE | re.DOTALL,
)
CS_BOOL_PARAM_RE = re.compile(r"\bbool\??\s+\w+")
CS_CLASS_RE = re.compile(r"\b(?:class|record|struct)\s+([A-Za-z_][A-Za-z0-9_]*)")
TS_BOOL_OPT_RE = re.compile(r"\b[A-Za-z_]\w*\?\s*:\s*boolean\b")

JS_IMPORT_RE = re.compile(
    r"""(?:import|export)\s+(?:[^'"]*?\s+from\s+)?['"]([^'"]+)['"]|require\(\s*['"]([^'"]+)['"]\s*\)"""
)
PY_IMPORT_RE = re.compile(
    r"^\s*(?:from\s+([A-Za-z0-9_.]+)\s+import|import\s+([A-Za-z0-9_.]+))",
    re.MULTILINE,
)
GO_IMPORT_SINGLE_RE = re.compile(r'^\s*import\s+(?:[A-Za-z_.]+\s+)?"([^"]+)"', re.MULTILINE)
GO_IMPORT_BLOCK_RE = re.compile(r"import\s*\((.*?)\)", re.DOTALL)
GO_IMPORT_LINE_RE = re.compile(r'"([^"]+)"')
RS_USE_RE = re.compile(r"^\s*(?:pub\s+)?use\s+([A-Za-z0-9_:]+)", re.MULTILINE)

FIX_COMMIT_RE = re.compile(
    r"\b(?:fix|fixes|fixed|bugfix|hotfix|revert|reverts|workaround|patch|regression)\b",
    re.IGNORECASE,
)

ANALYZER_KEYWORDS = (
    "analyzer",
    "stylecop",
    "sonar",
    "bannedapi",
    "roslynator",
    "meziantou",
    "netanalyzers",
    "archunit",
    "netarchtest",
)

EXTERNAL_CS_PREFIXES = (
    "System",
    "Microsoft",
    "Newtonsoft",
    "Serilog",
    "AutoMapper",
    "FluentValidation",
    "MediatR",
    "Polly",
    "Dapper",
    "Npgsql",
    "StackExchange",
    "Grpc",
    "Google",
    "Azure",
    "Amazon",
    "Xunit",
    "NUnit",
    "Moq",
    "NSubstitute",
    "Bogus",
    "MudBlazor",
    "Radzen",
    "Syncfusion",
    "Telerik",
)

GUARDRAIL_FILENAMES = {
    ".editorconfig": "EditorConfig / Roslyn analyzer severities",
    "Directory.Build.props": ".NET shared build properties and analyzers",
    "Directory.Packages.props": ".NET central package management",
    "stylecop.json": "StyleCop analyzer configuration",
    "BannedSymbols.txt": "Roslyn BannedApiAnalyzers symbol ban list",
    "tsconfig.json": "TypeScript compiler configuration",
    "biome.json": "Biome linter and formatter",
    "biome.jsonc": "Biome linter and formatter",
    "knip.json": "Knip unused export and dependency analyzer",
    "knip.jsonc": "Knip unused export and dependency analyzer",
    "knip.ts": "Knip unused export and dependency analyzer",
    ".dependency-cruiser.js": "dependency-cruiser architecture seam rules",
    ".dependency-cruiser.cjs": "dependency-cruiser architecture seam rules",
    ".dependency-cruiser.mjs": "dependency-cruiser architecture seam rules",
    "ruff.toml": "Ruff Python linter",
    "pyproject.toml": "Python project and linter configuration",
    ".golangci.yml": "golangci-lint Go linter",
    ".golangci.yaml": "golangci-lint Go linter",
    "clippy.toml": "Rust Clippy linter",
    "sgconfig.yml": "ast-grep structural lint rules",
    "sgconfig.yaml": "ast-grep structural lint rules",
    ".semgrep.yml": "Semgrep static rules",
    ".semgrep.yaml": "Semgrep static rules",
    "azure-pipelines.yml": "Azure Pipelines CI",
}

ESLINT_PREFIXES = ("eslint.config.", ".eslintrc")

MANIFEST_FILENAMES = {
    "directory.packages.props",
    "package.json",
    "pyproject.toml",
    "go.mod",
    "cargo.toml",
}

INFRA_CAPABILITIES: dict[str, tuple[str, ...]] = {
    "persistence_orm": (
        "entityframeworkcore",
        "dapper",
        "npgsql",
        "prisma",
        "drizzle-orm",
        "typeorm",
        "sequelize",
        "mongoose",
        "sqlalchemy",
        "django",
        "gorm",
        "sqlx",
        "diesel",
        "pg",
        "psycopg",
        "psycopg2",
    ),
    "messaging_or_events": (
        "masstransit",
        "wolverine",
        "wolverinefx",
        "nservicebus",
        "rebus",
        "dotnetcore.cap",
        "mediatr",
        "azure.messaging.servicebus",
        "rabbitmq",
        "kafka",
        "bullmq",
        "amqplib",
        "kafkajs",
        "@aws-sdk/client-sqs",
        "nats",
        "celery",
        "kombu",
        "pika",
        "sarama",
        "rdkafka",
    ),
    "background_jobs_or_workflows": (
        "hangfire",
        "quartz",
        "coravel",
        "temporal",
        "temporalio",
        "bull",
        "bullmq",
        "agenda",
        "inngest",
        "@trigger.dev",
        "node-cron",
        "apscheduler",
        "dramatiq",
        "rq",
        "asynq",
        "riverqueue",
    ),
    "resilience": (
        "polly",
        "microsoft.extensions.http.resilience",
        "cockatiel",
        "p-retry",
        "async-retry",
        "tenacity",
        "backoff",
        "opossum",
    ),
    "validation": (
        "fluentvalidation",
        "zod",
        "valibot",
        "yup",
        "joi",
        "pydantic",
        "class-validator",
    ),
    "caching": (
        "stackexchange.redis",
        "microsoft.extensions.caching",
        "fusioncache",
        "ziggycreatures.caching.fusion",
        "ioredis",
        "redis",
        "lru-cache",
    ),
}

INFRA_CAPABILITY_REGEXES: dict[str, tuple[re.Pattern[str], ...]] = {
    bucket: tuple(
        re.compile(r"(?:^|[@./_-])" + re.escape(pat) + r"(?:$|[./_-])")
        for pat in patterns
    )
    for bucket, patterns in INFRA_CAPABILITIES.items()
}

PEP508_NAME_RE = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")
GOMOD_REQUIRE_BLOCK_RE = re.compile(r"\brequire\s*\((.*?)\)", re.DOTALL)
GOMOD_REQUIRE_LINE_RE = re.compile(r'^\s*"?([^\s"()]+)"?\s+v[^\s]*', re.MULTILINE)
GOMOD_REQUIRE_SINGLE_RE = re.compile(r'^\s*require\s+"?([^\s"()]+)"?\s+v[^\s]*', re.MULTILINE)
TOML_SECTION_RE = re.compile(r"^\s*\[([^\]]+)\]\s*$")
TOML_KEY_RE = re.compile(r'^\s*"?([A-Za-z0-9][A-Za-z0-9._-]*)"?\s*=')
PYPROJECT_DEPS_BLOCK_RE = re.compile(r"\bdependencies\s*=\s*\[(.*?)\]", re.DOTALL)
QUOTED_STR_RE = re.compile(r"""['"]([^'"]+)['"]""")

STRIP_CS_GO_RS_RE = re.compile(
    r'"(?:\\.|[^"\\\n])*"|/\*.*?\*/|//[^\n]*',
    re.DOTALL,
)
STRIP_JS_TS_RE = re.compile(
    r'"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'|`(?:\\.|[^`\\])*`|/\*.*?\*/|//[^\n]*',
    re.DOTALL,
)
STRIP_BLAZOR_RE = re.compile(
    r'"(?:\\.|[^"\\\n])*"|@\*.*?\*@|<!--.*?-->|/\*.*?\*/|//[^\n]*',
    re.DOTALL,
)
STRIP_PY_RE = re.compile(
    r'"""(?:\\.|[^\\])*?"""|\'\'\'(?:\\.|[^\\])*?\'\'\'|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'|#[^\n]*',
    re.DOTALL,
)

ENTRY_POINT_CATEGORIES = (
    "http_api",
    "background_worker",
    "ui_page",
    "message_consumer",
)

HTTP_API_PATTERNS: dict[str, re.Pattern[str]] = {
    "csharp": re.compile(
        r"\[ApiController\]|\bControllerBase\b|\bMap(?:Get|Post|Put|Delete|Patch)\s*\("
    ),
    "typescript": re.compile(r"\b(?:app|router)\.(?:get|post|put|patch|delete)\s*\("),
    "javascript": re.compile(r"\b(?:app|router)\.(?:get|post|put|patch|delete)\s*\("),
    "python": re.compile(
        r"@(?:app|router)\.(?:route|get|post|put|patch|delete)\s*\(|\bAPIView\b"
    ),
    "go": re.compile(r"\bhttp\.HandleFunc\s*\(|\.(?:GET|POST|PUT|DELETE|PATCH)\s*\("),
    "rust": re.compile(r"#\[(?:get|post|put|delete|patch)\s*\(|\.route\s*\("),
}
HTTP_ROUTE_FILENAMES = {"route.ts", "route.js"}
UI_PAGE_FILENAMES = {"page.tsx", "page.jsx", "+page.svelte"}
BLAZOR_PAGE_RE = re.compile(r"(?m)^\s*@page\b")
BACKGROUND_WORKER_RE = re.compile(
    r"\bBackgroundService\b|\bIHostedService\b|\bIJob\b|\bcron\.schedule\s*\(|@celery\b|@shared_task\b|\bnew\s+Worker\s*\("
)
MESSAGE_CONSUMER_RE = re.compile(
    r"\b(?:IConsumer|IRequestHandler|INotificationHandler|IMessageHandler)\s*<|\.(?:subscribe|consume)\s*\("
)

PERSISTENCE_WRITE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("SaveChanges", re.compile(r"\bSaveChanges\w*")),
    ("ExecuteAsync", re.compile(r"\bExecuteAsync\b")),
    ("ExecuteNonQuery", re.compile(r"\bExecuteNonQuery\w*")),
    ("BeginTransaction", re.compile(r"\bBeginTransaction\w*")),
    ("$transaction", re.compile(r"\$transaction\b")),
    ("INSERT INTO", re.compile(r"\bINSERT\s+INTO\b", re.IGNORECASE)),
    ("UPDATE ... SET", re.compile(r"\bUPDATE\s+\w+\s+SET\b", re.IGNORECASE)),
)
PERSISTENCE_ORM_WRITE_RE = re.compile(
    r"\b(?:db|tx|trx|prisma|drizzle|knex|repo\w*|store|session|context|em|entityManager|collection|model|table)"
    r"(?:\.\w+){0,2}\.(insert|update|delete|create|upsert)\s*\(",
    re.IGNORECASE,
)

EXTERNAL_IO_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("HttpClient", re.compile(r"\bHttpClient\b")),
    ("PostAsJsonAsync", re.compile(r"\bPostAsJsonAsync\b")),
    ("SendEmail", re.compile(r"\bSendEmail\w*")),
    ("SmtpClient", re.compile(r"\bSmtpClient\b")),
    ("PublishAsync", re.compile(r"\bPublishAsync\b")),
    (".Publish(", re.compile(r"\.Publish\s*\(")),
    ("fetch(", re.compile(r"\bfetch\s*\(")),
    ("axios.", re.compile(r"\baxios\.")),
    ("SendMessage", re.compile(r"\bSendMessage\w*")),
    ("webhook", re.compile(r"webhook", re.IGNORECASE)),
    ("SendGrid", re.compile(r"SendGrid|(?<![a-z])sendgrid(?![a-z])")),
    ("Twilio", re.compile(r"Twilio|(?<![a-z])twilio(?![a-z])")),
    ("Stripe", re.compile(r"Stripe|(?<![a-z])stripe(?![a-z])")),
    ("Slack", re.compile(r"Slack|(?<![a-z])slack(?![a-z])")),
)

FIRE_AND_FORGET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Task.Run(", re.compile(r"\bTask\.Run\s*\(")),
    ("ThreadPool.QueueUserWorkItem", re.compile(r"\bThreadPool\.QueueUserWorkItem\b")),
    ("Task.Delay(", re.compile(r"\bTask\.Delay\s*\(")),
    ("Thread.Sleep(", re.compile(r"\bThread\.Sleep\s*\(")),
    ("setTimeout(", re.compile(r"\bsetTimeout\s*\(")),
    ("setInterval(", re.compile(r"\bsetInterval\s*\(")),
    ("threading.Thread(", re.compile(r"\bthreading\.Thread\s*\(")),
    ("asyncio.create_task(", re.compile(r"\basyncio\.create_task\s*\(")),
    ("time.sleep(", re.compile(r"\btime\.sleep\s*\(")),
    ("go func(", re.compile(r"\bgo\s+func\s*\(")),
)

CROSS_CUTTING_CEREMONY_PATTERNS: dict[str, re.Pattern[str]] = {
    "manual_transactions": re.compile(
        r"\bBeginTransaction\w*|\bCommitAsync\b|\$transaction\b|(?i:\bSTART\s+TRANSACTION\b)|\btx\.Commit\b"
    ),
    "manual_auth_checks": re.compile(
        r"\b(?:IsInRole|HasClaim|AuthorizeAsync|checkPermission|requireAuth|hasPermission)\b"
    ),
    "manual_cache_invalidation": re.compile(
        r"Cache\.Remove\b|\binvalidateQueries\b|\bredis\.del\b|\bcache\.delete\b|\bInvalidateCache\w*"
    ),
    "manual_locking": re.compile(
        r"\block\s*\(|\bSemaphoreSlim\b|\bMutex\b|\bthreading\.Lock\b|\bsync\.Mutex\b"
    ),
}


def load_optional_treesitter() -> dict[str, object]:
    parsers: dict[str, object] = {}
    try:
        ts = importlib.import_module("tree_sitter")
    except Exception:
        return parsers

    grammars = (
        ("csharp", "tree_sitter_c_sharp", "language"),
        ("typescript", "tree_sitter_typescript", "language_typescript"),
        ("tsx", "tree_sitter_typescript", "language_tsx"),
        ("javascript", "tree_sitter_javascript", "language"),
        ("python", "tree_sitter_python", "language"),
        ("go", "tree_sitter_go", "language"),
        ("rust", "tree_sitter_rust", "language"),
    )
    for key, mod_name, fn_name in grammars:
        try:
            gram = importlib.import_module(mod_name)
            language = ts.Language(getattr(gram, fn_name)())
            parsers[key] = ts.Parser(language)
        except Exception:
            continue
    return parsers


def strip_c_comments(text: str) -> str:
    return strip_comments(text, "csharp")


def strip_comments(text: str, lang: str) -> str:
    if lang == "python":
        return STRIP_PY_RE.sub(lambda m: "" if m.group(0).startswith("#") else m.group(0), text)
    if lang == "blazor":
        return STRIP_BLAZOR_RE.sub(
            lambda m: m.group(0) if m.group(0).startswith('"') else " ",
            text,
        )
    if lang in ("typescript", "javascript"):
        return STRIP_JS_TS_RE.sub(
            lambda m: m.group(0) if m.group(0)[0] in ('"', "'", "`") else " ",
            text,
        )
    return STRIP_CS_GO_RS_RE.sub(
        lambda m: m.group(0) if m.group(0).startswith('"') else " ",
        text,
    )


def extract_pep508_name(spec: str) -> str | None:
    m = PEP508_NAME_RE.match(spec)
    return m.group(1) if m else None


def collect_pep508_list(items: object, out: list[str]) -> None:
    if not isinstance(items, list):
        return
    for item in items:
        if isinstance(item, str):
            name = extract_pep508_name(item)
            if name:
                out.append(name)


def parse_pyproject_packages(path: Path) -> list[str]:
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return []
    if tomllib is not None:
        try:
            data = tomllib.loads(text)
        except Exception:
            data = None
        if isinstance(data, dict):
            pkgs: list[str] = []
            project = data.get("project")
            if isinstance(project, dict):
                collect_pep508_list(project.get("dependencies"), pkgs)
                opt_deps = project.get("optional-dependencies")
                if isinstance(opt_deps, dict):
                    for group_deps in opt_deps.values():
                        collect_pep508_list(group_deps, pkgs)
            dep_groups = data.get("dependency-groups")
            if isinstance(dep_groups, dict):
                for group_deps in dep_groups.values():
                    collect_pep508_list(group_deps, pkgs)
            tool = data.get("tool")
            poetry = tool.get("poetry") if isinstance(tool, dict) else None
            if isinstance(poetry, dict):
                for key in ("dependencies", "dev-dependencies"):
                    sec = poetry.get(key)
                    if isinstance(sec, dict):
                        pkgs.extend(k for k in sec if isinstance(k, str) and k.lower() != "python")
                groups = poetry.get("group")
                if isinstance(groups, dict):
                    for grp in groups.values():
                        if isinstance(grp, dict) and isinstance(grp.get("dependencies"), dict):
                            pkgs.extend(
                                k for k in grp["dependencies"] if isinstance(k, str) and k.lower() != "python"
                            )
            return pkgs

    pkgs = []
    for block in PYPROJECT_DEPS_BLOCK_RE.findall(text):
        for raw in QUOTED_STR_RE.findall(block):
            name = extract_pep508_name(raw)
            if name:
                pkgs.append(name)
    in_poetry_deps = False
    for line in text.splitlines():
        sec_m = TOML_SECTION_RE.match(line)
        if sec_m:
            sec_name = sec_m.group(1).strip().lower()
            in_poetry_deps = sec_name.startswith("tool.poetry") and sec_name.endswith("dependencies")
            continue
        if in_poetry_deps:
            key_m = TOML_KEY_RE.match(line)
            if key_m and key_m.group(1).lower() != "python":
                pkgs.append(key_m.group(1))
    return pkgs


def parse_cargo_packages(path: Path) -> list[str]:
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return []
    if tomllib is not None:
        try:
            data = tomllib.loads(text)
        except Exception:
            data = None
        if isinstance(data, dict):
            pkgs: list[str] = []

            def collect_table(table: object) -> None:
                if not isinstance(table, dict):
                    return
                for k, v in table.items():
                    if isinstance(k, str):
                        pkgs.append(k)
                    if isinstance(v, dict) and isinstance(v.get("package"), str):
                        pkgs.append(v["package"])

            for key in ("dependencies", "dev-dependencies", "build-dependencies"):
                collect_table(data.get(key))
            workspace = data.get("workspace")
            if isinstance(workspace, dict):
                collect_table(workspace.get("dependencies"))
            targets = data.get("target")
            if isinstance(targets, dict):
                for target_cfg in targets.values():
                    if isinstance(target_cfg, dict):
                        for key in ("dependencies", "dev-dependencies", "build-dependencies"):
                            collect_table(target_cfg.get(key))
            return pkgs

    pkgs = []
    in_deps = False
    for line in text.splitlines():
        sec_m = TOML_SECTION_RE.match(line)
        if sec_m:
            sec_name = sec_m.group(1).strip().lower()
            in_deps = sec_name.endswith("dependencies")
            continue
        if in_deps:
            key_m = TOML_KEY_RE.match(line)
            if key_m:
                pkgs.append(key_m.group(1))
    return pkgs


def parse_gomod_packages(path: Path) -> list[str]:
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return []
    cleaned = C_LINE_COMMENT_RE.sub("", text)
    pkgs: list[str] = []
    for block in GOMOD_REQUIRE_BLOCK_RE.findall(cleaned):
        pkgs.extend(GOMOD_REQUIRE_LINE_RE.findall(block))
    pkgs.extend(GOMOD_REQUIRE_SINGLE_RE.findall(cleaned))
    return pkgs


def parse_xml_packages(path: Path) -> list[str]:
    try:
        xml_root = ET.parse(path).getroot()
    except Exception:
        return []
    pkgs: list[str] = []
    for elem in xml_root.iter():
        tag = elem.tag.split("}")[-1]
        if tag in ("PackageReference", "PackageVersion"):
            pkg = (elem.attrib.get("Include") or elem.attrib.get("Update") or "").strip()
            if pkg:
                pkgs.append(pkg)
    return pkgs


def parse_package_json_packages(path: Path) -> list[str]:
    data = parse_jsonc(path)
    if not data:
        return []
    pkgs: list[str] = []
    for key in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
        sec = data.get(key)
        if isinstance(sec, dict):
            pkgs.extend(k for k in sec if isinstance(k, str))
    return pkgs


def extract_manifest_packages(path: Path) -> list[str]:
    lower = path.name.lower()
    if lower.endswith(".csproj") or lower == "directory.packages.props":
        return parse_xml_packages(path)
    if lower == "package.json":
        return parse_package_json_packages(path)
    if lower == "pyproject.toml":
        return parse_pyproject_packages(path)
    if lower == "cargo.toml":
        return parse_cargo_packages(path)
    if lower == "go.mod":
        return parse_gomod_packages(path)
    return []


def analyze_infrastructure(manifests: list[Path]) -> dict:
    matched: dict[str, dict[str, str]] = {bucket: {} for bucket in INFRA_CAPABILITIES}
    for manifest in manifests:
        for pkg in extract_manifest_packages(manifest):
            pkg_norm = pkg.strip().lower()
            if not pkg_norm:
                continue
            for bucket, regexes in INFRA_CAPABILITY_REGEXES.items():
                if any(rx.search(pkg_norm) for rx in regexes):
                    matched[bucket].setdefault(pkg_norm, pkg.strip())

    capabilities = {
        bucket: sorted(pkgs.values(), key=lambda s: (s.lower(), s))
        for bucket, pkgs in matched.items()
    }
    manifests_scanned = len(manifests)
    absent = (
        [bucket for bucket, pkgs in capabilities.items() if not pkgs]
        if manifests_scanned > 0
        else []
    )
    return {
        "manifests_scanned": manifests_scanned,
        "capabilities": capabilities,
        "absent_capabilities": absent,
    }


def classify_entry_points(src: Path, lang: str, stripped: str) -> list[str]:
    cats: list[str] = []
    lower_name = src.name.lower()

    http_rx = HTTP_API_PATTERNS.get(lang)
    if (http_rx and http_rx.search(stripped)) or (
        lang in ("typescript", "javascript") and lower_name in HTTP_ROUTE_FILENAMES
    ):
        cats.append("http_api")

    if BACKGROUND_WORKER_RE.search(stripped):
        cats.append("background_worker")

    if (lang == "blazor" and BLAZOR_PAGE_RE.search(stripped)) or lower_name in UI_PAGE_FILENAMES:
        cats.append("ui_page")

    if MESSAGE_CONSUMER_RE.search(stripped):
        cats.append("message_consumer")

    return cats


def strip_jsonc(text: str) -> str:
    out: list[str] = []
    i = 0
    n = len(text)
    in_str = False
    escape = False
    while i < n:
        ch = text[i]
        if in_str:
            out.append(ch)
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            out.append(ch)
            i += 1
        elif ch == "/" and i + 1 < n and text[i + 1] == "/":
            i += 2
            while i < n and text[i] != "\n":
                i += 1
        elif ch == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2
        else:
            out.append(ch)
            i += 1
    cleaned = "".join(out)
    return re.sub(r",(\s*[}\]])", r"\1", cleaned)


def parse_jsonc(path: Path) -> dict | None:
    try:
        data = json.loads(strip_jsonc(path.read_text(encoding="utf-8", errors="ignore")))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def is_generated(name: str) -> bool:
    lower = name.lower()
    return any(lower.endswith(suffix) for suffix in GENERATED_SUFFIXES)


def walk_repo(root: Path, scope: Path) -> RepoFiles:
    sources: list[Path] = []
    csprojs: list[Path] = []
    props_files: list[Path] = []
    tsconfigs: list[Path] = []
    guardrails: list[Path] = []
    manifests: list[Path] = []

    for dirpath, dirnames, filenames in os.walk(scope):
        dirnames[:] = sorted(
            d for d in dirnames if d not in IGNORED_DIRS and not d.startswith(".git")
        )
        current = Path(dirpath)
        rel_dir = current.relative_to(root)
        parts = rel_dir.parts
        if any(parts[i] == "wwwroot" and parts[i + 1] == "lib" for i in range(len(parts) - 1)):
            dirnames[:] = []
            continue

        for fname in sorted(filenames):
            fpath = current / fname
            lower = fname.lower()
            if fname in GUARDRAIL_FILENAMES or any(lower.startswith(p) for p in ESLINT_PREFIXES):
                guardrails.append(fpath)
            if lower.endswith(".csproj"):
                csprojs.append(fpath)
            if lower.endswith(".csproj") or lower in MANIFEST_FILENAMES:
                manifests.append(fpath)
            if fname in ("Directory.Build.props", "Directory.Packages.props"):
                props_files.append(fpath)
            if lower == "tsconfig.json":
                tsconfigs.append(fpath)
            ext = fpath.suffix.lower()
            if ext in SOURCE_LANGS and not is_generated(fname):
                sources.append(fpath)

    if scope != root:
        for fname in sorted(GUARDRAIL_FILENAMES):
            candidate = root / fname
            if candidate.is_file():
                if candidate not in guardrails:
                    guardrails.append(candidate)
                if fname in ("Directory.Build.props", "Directory.Packages.props") and candidate not in props_files:
                    props_files.append(candidate)
        if csprojs:
            root_pkg_props = root / "Directory.Packages.props"
            if root_pkg_props.is_file() and root_pkg_props not in manifests:
                manifests.append(root_pkg_props)
    workflows = root / ".github" / "workflows"
    if workflows.is_dir():
        for wf in sorted(workflows.glob("*.y*ml")):
            guardrails.append(wf)

    return RepoFiles(
        sources=sources,
        csprojs=csprojs,
        props_files=props_files,
        tsconfigs=tsconfigs,
        guardrails=guardrails,
        manifests=manifests,
    )


def parse_msbuild_xml(xml_path: Path, root: Path) -> dict:
    info = {
        "name": xml_path.stem,
        "path": xml_path.relative_to(root).as_posix(),
        "dir": xml_path.parent.relative_to(root).as_posix(),
        "root_namespace": xml_path.stem,
        "references": [],
        "analyzers": [],
        "treat_warnings_as_errors": False,
    }
    try:
        tree = ET.parse(xml_path)
        xml_root = tree.getroot()
    except Exception:
        return info

    for elem in xml_root.iter():
        tag = elem.tag.split("}")[-1]
        if tag == "RootNamespace" and elem.text and elem.text.strip():
            info["root_namespace"] = elem.text.strip()
        elif tag == "TreatWarningsAsErrors" and elem.text and elem.text.strip().lower() == "true":
            info["treat_warnings_as_errors"] = True
        elif tag == "ProjectReference":
            inc = elem.attrib.get("Include", "").replace("\\", "/")
            if inc:
                target = (xml_path.parent / inc).resolve()
                info["references"].append(target.stem)
        elif tag in ("PackageReference", "PackageVersion"):
            pkg = elem.attrib.get("Include", "")
            if any(k in pkg.lower() for k in ANALYZER_KEYWORDS):
                info["analyzers"].append(pkg)
    return info


def extract_csharp_facts(text: str, parser: object) -> CSharpFacts:
    tree = parser.parse(text.encode("utf-8", errors="ignore"))
    raw = text.encode("utf-8", errors="ignore")
    namespaces: list[str] = []
    usings: list[str] = []
    classes: list[str] = []
    max_ctor_params = 0
    max_bool_params = 0

    stack = [tree.root_node]
    while stack:
        node = stack.pop()
        ntype = node.type
        if ntype in ("namespace_declaration", "file_scoped_namespace_declaration"):
            name_node = node.child_by_field_name("name")
            if name_node is not None:
                namespaces.append(raw[name_node.start_byte : name_node.end_byte].decode("utf-8", errors="ignore"))
        elif ntype == "using_directive":
            snippet = raw[node.start_byte : node.end_byte].decode("utf-8", errors="ignore")
            m = CS_USING_RE.search(snippet)
            if m:
                usings.append(m.group(1))
        elif ntype in ("class_declaration", "record_declaration", "struct_declaration"):
            name_node = node.child_by_field_name("name")
            if name_node is not None:
                classes.append(raw[name_node.start_byte : name_node.end_byte].decode("utf-8", errors="ignore"))
            plist = node.child_by_field_name("parameters")
            if plist is None:
                plist = next((c for c in node.children if c.type == "parameter_list"), None)
            if plist is not None:
                params = [c for c in plist.children if c.type == "parameter"]
                max_ctor_params = max(max_ctor_params, len(params))
        elif ntype in ("constructor_declaration", "method_declaration"):
            plist = node.child_by_field_name("parameters")
            if plist is not None:
                params = [c for c in plist.children if c.type == "parameter"]
                if ntype == "constructor_declaration":
                    max_ctor_params = max(max_ctor_params, len(params))
                bools = sum(
                    1
                    for p in params
                    if CS_BOOL_PARAM_RE.search(raw[p.start_byte : p.end_byte].decode("utf-8", errors="ignore"))
                )
                max_bool_params = max(max_bool_params, bools)
        stack.extend(node.children)

    return CSharpFacts(
        namespaces=namespaces,
        usings=usings,
        classes=classes,
        max_ctor_params=max_ctor_params,
        max_bool_params=max_bool_params,
    )


def extract_js_facts(text: str, parser: object) -> JsFacts:
    raw = text.encode("utf-8", errors="ignore")
    tree = parser.parse(raw)
    specs: list[str] = []
    bool_opts = 0
    stack = [tree.root_node]
    while stack:
        node = stack.pop()
        ntype = node.type
        if ntype in ("import_statement", "export_statement"):
            src = node.child_by_field_name("source")
            if src is not None:
                val = raw[src.start_byte : src.end_byte].decode("utf-8", errors="ignore").strip("'\"")
                if val:
                    specs.append(val)
        elif ntype == "call_expression":
            fn = node.child_by_field_name("function")
            args = node.child_by_field_name("arguments")
            if fn is not None and args is not None:
                fn_name = raw[fn.start_byte : fn.end_byte].decode("utf-8", errors="ignore")
                if fn_name in ("require", "import"):
                    for child in args.children:
                        if child.type == "string":
                            val = raw[child.start_byte : child.end_byte].decode("utf-8", errors="ignore").strip("'\"")
                            if val:
                                specs.append(val)
        elif ntype == "property_signature":
            snippet = raw[node.start_byte : node.end_byte].decode("utf-8", errors="ignore")
            if TS_BOOL_OPT_RE.search(snippet):
                bool_opts += 1
        stack.extend(node.children)
    return JsFacts(specifiers=specs, bool_option_count=bool_opts)


def extract_py_imports(text: str, parser: object) -> list[str]:
    raw = text.encode("utf-8", errors="ignore")
    tree = parser.parse(raw)
    mods: list[str] = []
    stack = [tree.root_node]
    while stack:
        node = stack.pop()
        if node.type in ("import_statement", "import_from_statement"):
            snippet = raw[node.start_byte : node.end_byte].decode("utf-8", errors="ignore")
            for m in PY_IMPORT_RE.finditer(snippet):
                mod_name = m.group(1) or m.group(2)
                if mod_name:
                    mods.append(mod_name)
        stack.extend(node.children)
    return mods


def extract_go_imports(text: str, parser: object) -> list[str]:
    raw = text.encode("utf-8", errors="ignore")
    tree = parser.parse(raw)
    specs: list[str] = []
    stack = [tree.root_node]
    while stack:
        node = stack.pop()
        if node.type == "import_spec":
            path_node = node.child_by_field_name("path")
            if path_node is not None:
                val = raw[path_node.start_byte : path_node.end_byte].decode("utf-8", errors="ignore").strip('"')
                if val:
                    specs.append(val)
        stack.extend(node.children)
    return specs


def extract_rust_uses(text: str, parser: object) -> list[str]:
    raw = text.encode("utf-8", errors="ignore")
    tree = parser.parse(raw)
    uses: list[str] = []
    stack = [tree.root_node]
    while stack:
        node = stack.pop()
        if node.type == "use_declaration":
            snippet = raw[node.start_byte : node.end_byte].decode("utf-8", errors="ignore")
            uses.extend(RS_USE_RE.findall(snippet))
        stack.extend(node.children)
    return uses


def load_ts_resolvers(root: Path, tsconfigs: list[Path]) -> list[TsConfigResolver]:
    resolvers: list[TsConfigResolver] = []
    for cfg in tsconfigs:
        data = parse_jsonc(cfg)
        if not data:
            continue
        co = data.get("compilerOptions")
        if not isinstance(co, dict):
            continue
        base_url = co.get("baseUrl", ".")
        base_dir = (cfg.parent / base_url).resolve() if isinstance(base_url, str) else cfg.parent.resolve()
        raw_paths = co.get("paths")
        paths_map: dict[str, list[str]] = {}
        if isinstance(raw_paths, dict):
            for k, v in raw_paths.items():
                if isinstance(k, str) and isinstance(v, list):
                    paths_map[k] = [p for p in v if isinstance(p, str)]
        if paths_map or base_url != ".":
            resolvers.append(
                TsConfigResolver(
                    config_dir=cfg.parent.resolve(),
                    base_dir=base_dir,
                    paths_map=paths_map,
                )
            )
    resolvers.sort(key=lambda item: len(item.config_dir.parts), reverse=True)
    return resolvers


def load_workspace_packages(root: Path) -> dict[str, Path]:
    packages: dict[str, Path] = {}
    for pkg_json in root.rglob("package.json"):
        if any(part in IGNORED_DIRS for part in pkg_json.relative_to(root).parts):
            continue
        data = parse_jsonc(pkg_json)
        if data and isinstance(data.get("name"), str):
            packages[data["name"]] = pkg_json.parent.resolve()
    return packages


def assign_module(rel_path: Path, csproj_dirs: list[tuple[str, str]]) -> str:
    posix = rel_path.as_posix()
    for proj_dir, proj_name in csproj_dirs:
        if proj_dir == ".":
            parts = rel_path.parts
            return f"{proj_name}/{parts[0]}" if len(parts) > 1 else proj_name
        prefix = proj_dir + "/"
        if posix.startswith(prefix):
            sub = posix[len(prefix) :].split("/")
            if len(sub) > 1:
                return f"{proj_name}/{sub[0]}"
            return proj_name
    parts = rel_path.parts
    if len(parts) >= 4 and parts[1] in ("src", "app", "lib"):
        return f"{parts[0]}/{parts[1]}/{parts[2]}"
    if len(parts) >= 3 and parts[0] in ("src", "app", "apps", "packages", "libs", "services", "modules"):
        return f"{parts[0]}/{parts[1]}"
    if len(parts) >= 2:
        return f"{parts[0]}/{parts[1]}" if len(parts) >= 3 else parts[0]
    return "(root)"


def resolve_js_import(
    spec: str,
    src_file: Path,
    root: Path,
    all_files: set[Path],
    ts_resolvers: list[TsConfigResolver],
    workspace_pkgs: dict[str, Path],
) -> Path | None:
    candidates: list[Path] = []
    if spec.startswith("."):
        candidates.append((src_file.parent / spec).resolve())
    else:
        src_resolved = src_file.resolve()
        matching_resolvers = sorted(
            ts_resolvers, key=lambda r: len(r.config_dir.parts), reverse=True
        )
        for resolver in matching_resolvers:
            try:
                src_resolved.relative_to(resolver.config_dir)
            except ValueError:
                continue
            for pattern, targets in resolver.paths_map.items():
                if "*" in pattern:
                    prefix, suffix = pattern.split("*", 1)
                    if spec.startswith(prefix) and spec.endswith(suffix):
                        mid = spec[len(prefix) : len(spec) - len(suffix) if suffix else None]
                        for tgt in targets:
                            candidates.append((resolver.base_dir / tgt.replace("*", mid)).resolve())
                elif spec == pattern:
                    for tgt in targets:
                        candidates.append((resolver.base_dir / tgt).resolve())
            candidates.append((resolver.base_dir / spec).resolve())
            break
        for pkg_name, pkg_dir in workspace_pkgs.items():
            if spec == pkg_name:
                candidates.append(pkg_dir / "src" / "index")
                candidates.append(pkg_dir / "index")
            elif spec.startswith(pkg_name + "/"):
                rest = spec[len(pkg_name) + 1 :]
                candidates.append((pkg_dir / rest).resolve())
                candidates.append((pkg_dir / "src" / rest).resolve())

    exts = ("", ".ts", ".tsx", ".js", ".jsx", ".mts", ".mjs", ".cjs")
    for cand in candidates:
        stems = [cand]
        if cand.suffix in (".js", ".mjs", ".cjs"):
            stems.append(cand.with_suffix(""))
        for base in stems:
            for ext in exts:
                probe = Path(str(base) + ext)
                if probe in all_files:
                    return probe
            for idx in ("index.ts", "index.tsx", "index.js", "index.jsx"):
                probe = base / idx
                if probe in all_files:
                    return probe
    return None


def tarjan_scc(nodes: set[str], edges: dict[str, set[str]]) -> list[list[str]]:
    index = 0
    stack: list[str] = []
    on_stack: set[str] = set()
    indices: dict[str, int] = {}
    lowlink: dict[str, int] = {}
    sccs: list[list[str]] = []

    def strongconnect(v: str) -> None:
        nonlocal index
        indices[v] = index
        lowlink[v] = index
        index += 1
        stack.append(v)
        on_stack.add(v)
        for w in sorted(edges.get(v, ())):
            if w not in nodes:
                continue
            if w not in indices:
                strongconnect(w)
                lowlink[v] = min(lowlink[v], lowlink[w])
            elif w in on_stack:
                lowlink[v] = min(lowlink[v], indices[w])
        if lowlink[v] == indices[v]:
            comp: list[str] = []
            while True:
                w = stack.pop()
                on_stack.remove(w)
                comp.append(w)
                if w == v:
                    break
            if len(comp) > 1:
                sccs.append(sorted(comp))

    sys.setrecursionlimit(max(sys.getrecursionlimit(), len(nodes) * 2 + 1000))
    for node in sorted(nodes):
        if node not in indices:
            strongconnect(node)
    sccs.sort(key=lambda c: (-len(c), c[0]))
    return sccs


def git_head_sha(root: Path) -> str | None:
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()
    except Exception:
        pass
    return None


def mine_git(
    root: Path,
    scope: Path,
    max_commits: int,
    file_to_module: dict[str, str],
) -> dict:
    result = {
        "available": False,
        "commits_scanned": 0,
        "module_churn": collections.Counter(),
        "module_fixes": collections.Counter(),
        "file_fixes": collections.Counter(),
        "cochange_modules": collections.Counter(),
        "cochange_files": collections.Counter(),
    }
    if max_commits <= 0:
        return result
    rel_scope = "." if scope == root else scope.relative_to(root).as_posix()
    cmd = [
        "git",
        "-C",
        str(root),
        "log",
        f"-n{max_commits}",
        "--no-merges",
        "--name-only",
        "--pretty=format:===COMMIT===%H\t%s",
        "--",
        rel_scope,
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    except Exception:
        return result
    if proc.returncode != 0:
        return result

    result["available"] = True
    commits: list[tuple[str, str, list[str]]] = []
    cur_sha = ""
    cur_subj = ""
    cur_files: list[str] = []

    for line in proc.stdout.splitlines():
        if line.startswith("===COMMIT==="):
            if cur_sha:
                commits.append((cur_sha, cur_subj, cur_files))
            header = line[len("===COMMIT===") :]
            parts = header.split("\t", 1)
            cur_sha = parts[0]
            cur_subj = parts[1] if len(parts) > 1 else ""
            cur_files = []
        elif line.strip():
            cur_files.append(line.strip())
    if cur_sha:
        commits.append((cur_sha, cur_subj, cur_files))

    result["commits_scanned"] = len(commits)
    for _sha, subj, files in commits:
        tracked = [f for f in files if f in file_to_module]
        if not tracked:
            continue
        is_fix = bool(FIX_COMMIT_RE.search(subj))
        touched_mods = sorted({file_to_module[f] for f in tracked})
        for mod in touched_mods:
            result["module_churn"][mod] += 1
            if is_fix:
                result["module_fixes"][mod] += 1
        if is_fix:
            for f in tracked:
                result["file_fixes"][f] += 1
        if 2 <= len(tracked) <= 25:
            for a, b in itertools.combinations(sorted(set(tracked)), 2):
                if file_to_module[a] != file_to_module[b]:
                    result["cochange_files"][(a, b)] += 1
            for ma, mb in itertools.combinations(touched_mods, 2):
                result["cochange_modules"][(ma, mb)] += 1
    return result


def build_atlas(root: Path, scope: Path, max_commits: int, top_k: int) -> dict:
    repo_files = walk_repo(root, scope)
    sources = repo_files.sources
    csprojs = repo_files.csprojs
    props_files = repo_files.props_files
    tsconfigs = repo_files.tsconfigs
    guardrails = repo_files.guardrails
    infrastructure = analyze_infrastructure(repo_files.manifests)
    all_source_set = {p.resolve() for p in sources}
    ts_parsers = load_optional_treesitter()

    csproj_infos = [parse_msbuild_xml(c, root) for c in csprojs]
    props_infos = [parse_msbuild_xml(p, root) for p in props_files]
    csproj_dirs = sorted(
        [(info["dir"], info["name"]) for info in csproj_infos],
        key=lambda item: len(Path(item[0]).parts) if item[0] != "." else 0,
        reverse=True,
    )

    ts_resolvers = load_ts_resolvers(root, tsconfigs)
    workspace_pkgs = load_workspace_packages(root)

    lang_counts = collections.Counter()
    lang_loc = collections.Counter()
    module_files = collections.Counter()
    module_loc = collections.Counter()
    module_hacks = collections.Counter()
    module_escapes = collections.Counter()
    module_oversized = collections.Counter()

    file_to_module: dict[str, str] = {}
    file_loc: dict[str, int] = {}
    file_di_count: dict[str, int] = {}
    file_flag_bloat: dict[str, int] = {}
    file_cs_usings: dict[str, list[str]] = {}
    file_js_specs: dict[str, list[str]] = {}
    file_raw_data: list[tuple[Path, str, str, str]] = []

    ns_to_modules: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    symbol_to_file: dict[str, list[str]] = collections.defaultdict(list)

    entry_counts = collections.Counter({cat: 0 for cat in ENTRY_POINT_CATEGORIES})
    entry_mod_cats: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    dual_write_entries: list[dict] = []
    fire_and_forget_entries: list[dict] = []
    ceremony_file_counts = collections.Counter({cat: 0 for cat in CROSS_CUTTING_CEREMONY_PATTERNS})
    ceremony_mod_counts: dict[str, collections.Counter] = {
        cat: collections.Counter() for cat in CROSS_CUTTING_CEREMONY_PATTERNS
    }

    for src in sources:
        rel = src.relative_to(root)
        rel_posix = rel.as_posix()
        lang = SOURCE_LANGS[src.suffix.lower()]
        mod = assign_module(rel, csproj_dirs)
        file_to_module[rel_posix] = mod
        try:
            text = src.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue

        loc = text.count("\n") + (1 if text and not text.endswith("\n") else 0)
        file_loc[rel_posix] = loc
        lang_counts[lang] += 1
        lang_loc[lang] += loc
        module_files[mod] += 1
        module_loc[mod] += loc
        if loc >= 400:
            module_oversized[mod] += 1

        hacks = len(HACK_RE.findall(text))
        esc_re = ESCAPE_PATTERNS.get(lang)
        escapes = len(esc_re.findall(text)) if esc_re else 0
        if hacks:
            module_hacks[mod] += hacks
        if escapes:
            module_escapes[mod] += escapes

        if lang == "blazor":
            injects = len(RAZOR_INJECT_RE.findall(text))
            if injects >= 5:
                file_di_count[rel_posix] = injects
        elif lang == "csharp":
            if "csharp" in ts_parsers:
                cs_facts = extract_csharp_facts(text, ts_parsers["csharp"])
                namespaces = cs_facts.namespaces
                usings = cs_facts.usings
                classes = cs_facts.classes
                max_params = cs_facts.max_ctor_params
                max_bools = cs_facts.max_bool_params
            else:
                code_only = strip_c_comments(text)
                namespaces = CS_NAMESPACE_RE.findall(code_only)
                usings = CS_USING_RE.findall(code_only)
                classes = CS_CLASS_RE.findall(code_only)
                max_params = 0
                for pat in (CS_CTOR_RE, CS_PRIMARY_CTOR_RE):
                    for m in pat.finditer(code_only):
                        params = [p.strip() for p in m.group(1).split(",") if p.strip()]
                        max_params = max(max_params, len(params))
                max_bools = 0
                for m in CS_METHOD_SIG_RE.finditer(code_only):
                    max_bools = max(max_bools, len(CS_BOOL_PARAM_RE.findall(m.group(2))))

            if max_params >= 6:
                file_di_count[rel_posix] = max_params
            if max_bools >= 3:
                file_flag_bloat[rel_posix] = max_bools
            file_cs_usings[rel_posix] = usings
            for ns in namespaces:
                ns_to_modules[ns][mod] += 1
            for cls in classes:
                symbol_to_file[cls].append(rel_posix)
        elif lang in ("typescript", "javascript"):
            parser_key = "tsx" if src.suffix.lower() in (".tsx", ".jsx") else lang
            if parser_key in ts_parsers:
                js_facts = extract_js_facts(text, ts_parsers[parser_key])
                specs = js_facts.specifiers
                bool_opts = js_facts.bool_option_count
            else:
                code_only = strip_c_comments(text)
                specs = [m.group(1) or m.group(2) for m in JS_IMPORT_RE.finditer(code_only) if (m.group(1) or m.group(2))]
                bool_opts = len(TS_BOOL_OPT_RE.findall(code_only)) if lang == "typescript" else 0
            if bool_opts >= 4:
                file_flag_bloat[rel_posix] = bool_opts
            file_js_specs[rel_posix] = specs

        file_raw_data.append((src, rel_posix, lang, text))

        stripped = strip_comments(text, lang)

        for cat in classify_entry_points(src, lang, stripped):
            entry_counts[cat] += 1
            entry_mod_cats[mod][cat] += 1

        persist_sigs: set[str] = set()
        for label, pat in PERSISTENCE_WRITE_PATTERNS:
            if pat.search(stripped):
                persist_sigs.add(label)
        for m in PERSISTENCE_ORM_WRITE_RE.finditer(stripped):
            persist_sigs.add(f".{m.group(1)}(")

        if persist_sigs:
            ext_sigs: set[str] = set()
            for label, pat in EXTERNAL_IO_PATTERNS:
                if pat.search(stripped):
                    ext_sigs.add(label)
            if ext_sigs:
                dual_write_entries.append(
                    {
                        "file": rel_posix,
                        "module": mod,
                        "persistence_signals": sorted(persist_sigs),
                        "external_io_signals": sorted(ext_sigs),
                    }
                )

        ff_count = 0
        ff_sigs: list[str] = []
        for label, pat in FIRE_AND_FORGET_PATTERNS:
            hits = len(pat.findall(stripped))
            if hits:
                ff_count += hits
                ff_sigs.append(label)
        if ff_count > 0:
            fire_and_forget_entries.append(
                {
                    "file": rel_posix,
                    "module": mod,
                    "count": ff_count,
                    "signals": sorted(ff_sigs),
                }
            )

        for cat, pat in CROSS_CUTTING_CEREMONY_PATTERNS.items():
            if pat.search(stripped):
                ceremony_file_counts[cat] += 1
                ceremony_mod_counts[cat][mod] += 1

    ns_owner: dict[str, str] = {
        ns: counts.most_common(1)[0][0] for ns, counts in ns_to_modules.items()
    }
    sorted_namespaces = sorted(ns_owner.keys(), key=len, reverse=True)

    mod_edges: collections.Counter = collections.Counter()
    mod_adj: dict[str, set[str]] = collections.defaultdict(set)
    file_adj: dict[str, set[str]] = collections.defaultdict(set)
    file_fan_in = collections.Counter()
    file_mod_fan_out: dict[str, set[str]] = collections.defaultdict(set)
    ns_fan_in = collections.Counter()
    deep_internal_imports: list[tuple[str, str, str]] = []

    for src, rel_posix, lang, text in file_raw_data:
        src_mod = file_to_module[rel_posix]

        if lang in ("csharp", "blazor"):
            if lang == "csharp":
                usings = set(file_cs_usings.get(rel_posix, ()))
            else:
                code_only = strip_c_comments(text)
                usings = set(CS_USING_RE.findall(code_only)) | set(RAZOR_USING_RE.findall(code_only))
            for u in usings:
                top = u.split(".", 1)[0]
                if top in EXTERNAL_CS_PREFIXES:
                    continue
                target_mod = ns_owner.get(u)
                if target_mod is None:
                    for known_ns in sorted_namespaces:
                        if u.startswith(known_ns + "."):
                            target_mod = ns_owner[known_ns]
                            break
                if target_mod and target_mod != src_mod:
                    mod_edges[(src_mod, target_mod)] += 1
                    mod_adj[src_mod].add(target_mod)
                    file_mod_fan_out[rel_posix].add(target_mod)
                    ns_fan_in[u] += 1
            if lang == "blazor":
                for injected_type in RAZOR_INJECT_RE.findall(text):
                    base_type = injected_type.split("<", 1)[0].split(".")[-1]
                    for tgt in symbol_to_file.get(base_type, ()):
                        if tgt != rel_posix:
                            file_adj[rel_posix].add(tgt)
                            file_fan_in[tgt] += 1
                            tgt_mod = file_to_module[tgt]
                            if tgt_mod != src_mod:
                                file_mod_fan_out[rel_posix].add(tgt_mod)

        elif lang in ("typescript", "javascript"):
            for spec in file_js_specs.get(rel_posix, ()):
                tgt_path = resolve_js_import(
                    spec, src, root, all_source_set, ts_resolvers, workspace_pkgs
                )
                if tgt_path is None:
                    continue
                try:
                    tgt_posix = tgt_path.relative_to(root).as_posix()
                except ValueError:
                    continue
                if tgt_posix == rel_posix or tgt_posix not in file_to_module:
                    continue
                tgt_mod = file_to_module[tgt_posix]
                file_adj[rel_posix].add(tgt_posix)
                file_fan_in[tgt_posix] += 1
                if tgt_mod != src_mod:
                    mod_edges[(src_mod, tgt_mod)] += 1
                    mod_adj[src_mod].add(tgt_mod)
                    file_mod_fan_out[rel_posix].add(tgt_mod)
                    tgt_parts = Path(tgt_posix).parts
                    if len(tgt_parts) >= 4 and not tgt_posix.endswith(("index.ts", "index.tsx", "index.js")):
                        if len(deep_internal_imports) < top_k * 3:
                            deep_internal_imports.append((rel_posix, spec, tgt_posix))

        elif lang == "python":
            py_mods = (
                extract_py_imports(text, ts_parsers["python"])
                if "python" in ts_parsers
                else [m.group(1) or m.group(2) for m in PY_IMPORT_RE.finditer(text) if (m.group(1) or m.group(2))]
            )
            for mod_name in py_mods:
                if not mod_name or mod_name.startswith("."):
                    continue
                cand = (root / Path(*mod_name.split("."))).with_suffix(".py").resolve()
                if cand in all_source_set:
                    try:
                        tgt_posix = cand.relative_to(root).as_posix()
                    except ValueError:
                        continue
                    if tgt_posix == rel_posix or tgt_posix not in file_to_module:
                        continue
                    tgt_mod = file_to_module[tgt_posix]
                    file_adj[rel_posix].add(tgt_posix)
                    file_fan_in[tgt_posix] += 1
                    if tgt_mod != src_mod:
                        mod_edges[(src_mod, tgt_mod)] += 1
                        mod_adj[src_mod].add(tgt_mod)
                        file_mod_fan_out[rel_posix].add(tgt_mod)

        elif lang == "go":
            if "go" in ts_parsers:
                specs = extract_go_imports(text, ts_parsers["go"])
            else:
                code_only = strip_c_comments(text)
                specs = GO_IMPORT_SINGLE_RE.findall(code_only)
                for block in GO_IMPORT_BLOCK_RE.findall(code_only):
                    specs.extend(GO_IMPORT_LINE_RE.findall(block))
            for spec in specs:
                parts = spec.split("/")
                if len(parts) >= 2:
                    suffix = "/".join(parts[-2:])
                    if suffix in module_files and suffix != src_mod:
                        mod_edges[(src_mod, suffix)] += 1
                        mod_adj[src_mod].add(suffix)
                        file_mod_fan_out[rel_posix].add(suffix)

        elif lang == "rust":
            uses = (
                extract_rust_uses(text, ts_parsers["rust"])
                if "rust" in ts_parsers
                else RS_USE_RE.findall(strip_c_comments(text))
            )
            for use_path in uses:
                if use_path.startswith("crate::"):
                    seg = use_path.split("::")[1]
                    for m_name in module_files:
                        if m_name.endswith("/" + seg) or m_name == seg:
                            if m_name != src_mod:
                                mod_edges[(src_mod, m_name)] += 1
                                mod_adj[src_mod].add(m_name)
                                file_mod_fan_out[rel_posix].add(m_name)
                            break

    mod_cycles = tarjan_scc(set(module_files.keys()), mod_adj)
    file_cycles = tarjan_scc(set(file_to_module.keys()), file_adj)

    proj_nodes = {info["name"] for info in csproj_infos}
    proj_adj = {info["name"]: set(info["references"]) & proj_nodes for info in csproj_infos}
    proj_cycles = tarjan_scc(proj_nodes, proj_adj)

    git_data = mine_git(root, scope, max_commits, file_to_module)

    detected_guardrails = []
    for g in sorted(set(guardrails)):
        rel = g.relative_to(root).as_posix()
        lower_name = g.name.lower()
        is_ci = rel.startswith(".github/workflows/") or g.name == "azure-pipelines.yml"
        if g.name in GUARDRAIL_FILENAMES:
            label = GUARDRAIL_FILENAMES[g.name]
        elif any(lower_name.startswith(p) for p in ESLINT_PREFIXES):
            label = "ESLint linter configuration"
        elif rel.startswith(".github/workflows/"):
            label = "GitHub Actions CI workflow"
        else:
            label = "Guardrail configuration"
        detected_guardrails.append((1 if is_ci else 0, rel, label))
    detected_guardrails.sort(key=lambda item: (item[0], item[1]))
    detected_guardrails = [{"path": rel, "role": label} for _, rel, label in detected_guardrails]
    all_msbuild = csproj_infos + props_infos
    analyzers = sorted({a for info in all_msbuild for a in info["analyzers"]})
    werror_projs = sorted({info["path"] for info in all_msbuild if info["treat_warnings_as_errors"]})

    smell_modules = []
    for mod, loc in module_loc.items():
        hacks = module_hacks[mod]
        escapes = module_escapes[mod]
        total = hacks + escapes
        if total > 0:
            density = round((total / max(loc, 1)) * 1000.0, 2)
            smell_modules.append(
                {
                    "module": mod,
                    "hacks": hacks,
                    "escapes": escapes,
                    "total": total,
                    "per_kloc": density,
                    "loc": loc,
                }
            )
    smell_modules.sort(key=lambda r: (-r["total"], -r["per_kloc"], r["module"]))

    dual_write_entries.sort(
        key=lambda item: (
            -(len(item["persistence_signals"]) + len(item["external_io_signals"])),
            item["file"],
        )
    )
    fire_and_forget_entries.sort(key=lambda item: (-item["count"], item["file"]))

    entry_top_modules = sorted(
        (
            {
                "module": mod,
                "total": sum(cats.values()),
                "categories": {cat: cats[cat] for cat in ENTRY_POINT_CATEGORIES if cats[cat] > 0},
            }
            for mod, cats in entry_mod_cats.items()
            if sum(cats.values()) > 0
        ),
        key=lambda item: (-item["total"], item["module"]),
    )[:top_k]

    entry_points = {
        "total": sum(entry_counts.values()),
        "counts": {cat: entry_counts[cat] for cat in ENTRY_POINT_CATEGORIES},
        "top_modules": entry_top_modules,
    }

    mechanism_hotspots = {
        "dual_write_files": dual_write_entries[:top_k],
        "fire_and_forget_files": fire_and_forget_entries[:top_k],
        "cross_cutting_ceremony": {
            cat: {
                "file_count": ceremony_file_counts[cat],
                "top_modules": [
                    {"module": mod, "files": cnt}
                    for mod, cnt in sorted(
                        ceremony_mod_counts[cat].items(),
                        key=lambda item: (-item[1], item[0]),
                    )[:top_k]
                ],
            }
            for cat in CROSS_CUTTING_CEREMONY_PATTERNS
        },
    }

    return {
        "root": str(root),
        "scope": "." if scope == root else scope.relative_to(root).as_posix(),
        "parser_mode": "tree-sitter+" + ",".join(sorted(ts_parsers)) if ts_parsers else "stdlib-regex",
        "totals": {
            "files": len(file_loc),
            "loc": sum(file_loc.values()),
            "languages": dict(lang_counts.most_common()),
            "loc_by_language": dict(lang_loc.most_common()),
        },
        "modules": [
            {
                "module": mod,
                "files": module_files[mod],
                "loc": loc,
                "oversized_files": module_oversized[mod],
            }
            for mod, loc in module_loc.most_common(top_k * 2)
        ],
        "dotnet_projects": [
            {
                "name": info["name"],
                "path": info["path"],
                "references": sorted(set(info["references"])),
            }
            for info in sorted(csproj_infos, key=lambda i: i["name"])
        ],
        "dotnet_project_cycles": proj_cycles[:top_k],
        "module_edges": [
            {"from": a, "to": b, "weight": w}
            for (a, b), w in mod_edges.most_common(top_k * 2)
        ],
        "module_cycles": mod_cycles[:top_k],
        "file_cycles": file_cycles[:top_k],
        "top_fan_in_files": [
            {"file": f, "importers": c, "module": file_to_module[f]}
            for f, c in file_fan_in.most_common(top_k)
        ],
        "top_fan_in_namespaces": [
            {"namespace": ns, "importers": c, "owner": ns_owner.get(ns, "?")}
            for ns, c in ns_fan_in.most_common(top_k)
        ],
        "top_fan_out_files": [
            {"file": f, "distinct_target_modules": len(mods), "module": file_to_module[f]}
            for f, mods in sorted(
                file_mod_fan_out.items(), key=lambda item: (-len(item[1]), item[0])
            )[:top_k]
            if len(mods) >= 3
        ],
        "high_di_files": [
            {"file": f, "injected_count": c, "module": file_to_module[f]}
            for f, c in sorted(file_di_count.items(), key=lambda item: (-item[1], item[0]))[:top_k]
        ],
        "flag_bloat_files": [
            {"file": f, "bool_flag_count": c, "module": file_to_module[f]}
            for f, c in sorted(file_flag_bloat.items(), key=lambda item: (-item[1], item[0]))[:top_k]
        ],
        "deep_internal_imports": [
            {"from": src, "specifier": spec, "target": tgt}
            for src, spec, tgt in deep_internal_imports[:top_k]
        ],
        "largest_files": [
            {"file": f, "loc": loc, "module": file_to_module[f]}
            for f, loc in sorted(file_loc.items(), key=lambda item: (-item[1], item[0]))[:top_k]
        ],
        "smell_density": smell_modules[:top_k],
        "git": {
            "available": git_data["available"],
            "commits_scanned": git_data["commits_scanned"],
            "active_churn_modules": [
                {"module": m, "commits": c}
                for m, c in git_data["module_churn"].most_common(top_k)
            ],
            "hotfix_modules": [
                {"module": m, "fix_commits": c}
                for m, c in git_data["module_fixes"].most_common(top_k)
            ],
            "hotfix_files": [
                {"file": f, "fix_commits": c, "module": file_to_module[f]}
                for f, c in git_data["file_fixes"].most_common(top_k)
            ],
            "cochange_modules": [
                {"module_a": a, "module_b": b, "commits": c}
                for (a, b), c in git_data["cochange_modules"].most_common(top_k)
                if c >= 2
            ],
            "cochange_files": [
                {"file_a": a, "file_b": b, "commits": c}
                for (a, b), c in git_data["cochange_files"].most_common(top_k)
                if c >= 2
            ],
        },
        "guardrail_toolchain": {
            "configs": detected_guardrails[: top_k * 2],
            "dotnet_analyzers": analyzers,
            "dotnet_treat_warnings_as_errors": werror_projs,
        },
        "infrastructure": infrastructure,
        "entry_points": entry_points,
        "mechanism_hotspots": mechanism_hotspots,
    }


def render_markdown(atlas: dict) -> str:
    lines: list[str] = []
    t = atlas["totals"]
    lines.append(f"# Structural Atlas: {Path(atlas['root']).name} (scope: {atlas['scope']})")
    lines.append("")
    langs = ", ".join(
        f"{lang}: {t['languages'][lang]} files / {t['loc_by_language'][lang]:,} LOC"
        for lang in t["languages"]
    )
    lines.append(
        f"- Totals: {t['files']:,} source files, {t['loc']:,} LOC ({langs or 'none'}), parser: {atlas['parser_mode']}"
    )
    lines.append("")

    lines.append("## Subsystem Size Map")
    for m in atlas["modules"]:
        over = f", {m['oversized_files']} files >=400 LOC" if m["oversized_files"] else ""
        lines.append(f"- `{m['module']}`: {m['files']} files, {m['loc']:,} LOC{over}")
    lines.append("")

    if atlas["dotnet_projects"]:
        lines.append("## .NET Project Reference Graph")
        for p in atlas["dotnet_projects"]:
            refs = ", ".join(p["references"]) if p["references"] else "(none)"
            lines.append(f"- `{p['name']}` ({p['path']}) -> {refs}")
        if atlas["dotnet_project_cycles"]:
            lines.append(
                "- Project cycles: " + "; ".join(" <-> ".join(c) for c in atlas["dotnet_project_cycles"])
            )
        lines.append("")

    lines.append("## Module Dependency Graph & Cycles")
    if atlas["module_cycles"]:
        for cyc in atlas["module_cycles"]:
            lines.append(f"- Cycle ({len(cyc)} modules): {' -> '.join(cyc)}")
    else:
        lines.append("- Module cycles: none detected")
    if atlas["file_cycles"]:
        for cyc in atlas["file_cycles"]:
            lines.append(f"- File cycle ({len(cyc)} files): {' -> '.join(cyc[:6])}")
    for e in atlas["module_edges"]:
        lines.append(f"- `{e['from']}` -> `{e['to']}` ({e['weight']} refs)")
    lines.append("")

    lines.append("## Contagion Hubs & High-Coupling Files")
    if atlas["top_fan_in_files"]:
        lines.append("- Top fan-in files (highest copy and blast-radius hubs):")
        for item in atlas["top_fan_in_files"]:
            lines.append(f"  - `{item['file']}` ({item['importers']} importers, module `{item['module']}`)")
    if atlas["top_fan_in_namespaces"]:
        lines.append("- Top fan-in internal C# namespaces:")
        for item in atlas["top_fan_in_namespaces"]:
            lines.append(f"  - `{item['namespace']}` ({item['importers']} usings, owner `{item['owner']}`)")
    if atlas["top_fan_out_files"]:
        lines.append("- Top cross-module fan-out files (orchestrator / seam-leak suspects):")
        for item in atlas["top_fan_out_files"]:
            lines.append(
                f"  - `{item['file']}` (imports {item['distinct_target_modules']} other modules)"
            )
    if atlas["high_di_files"]:
        lines.append("- High constructor-parameter / Blazor @inject files:")
        for item in atlas["high_di_files"]:
            lines.append(f"  - `{item['file']}` ({item['injected_count']} dependencies)")
    if atlas["flag_bloat_files"]:
        lines.append("- Option-bag / boolean-flag bloat suspects:")
        for item in atlas["flag_bloat_files"]:
            lines.append(f"  - `{item['file']}` ({item['bool_flag_count']} boolean flags)")
    if atlas["deep_internal_imports"]:
        lines.append("- Deep cross-module internal imports:")
        for item in atlas["deep_internal_imports"]:
            lines.append(f"  - `{item['from']}` imports `{item['specifier']}` -> `{item['target']}`")
    lines.append("")

    lines.append("## Git Behavior Overlay")
    g = atlas["git"]
    if not g["available"]:
        lines.append("- Git history unavailable in this path.")
    else:
        lines.append(f"- Scanned last {g['commits_scanned']} non-merge commits.")
        if g["active_churn_modules"]:
            lines.append("- High-churn active modules (agent contagion zones):")
            for item in g["active_churn_modules"]:
                lines.append(f"  - `{item['module']}`: {item['commits']} commits")
        if g["hotfix_modules"]:
            lines.append("- Hotfix / revert hotspot modules:")
            for item in g["hotfix_modules"]:
                lines.append(f"  - `{item['module']}`: {item['fix_commits']} fix commits")
        if g["hotfix_files"]:
            lines.append("- Hotfix / revert hotspot files:")
            for item in g["hotfix_files"]:
                lines.append(f"  - `{item['file']}`: {item['fix_commits']} fix commits")
        if g["cochange_modules"]:
            lines.append("- Cross-module co-change pairs (hidden temporal coupling):")
            for item in g["cochange_modules"]:
                lines.append(
                    f"  - `{item['module_a']}` <-> `{item['module_b']}` ({item['commits']} commits)"
                )
        if g["cochange_files"]:
            lines.append("- Cross-module co-change file pairs:")
            for item in g["cochange_files"]:
                lines.append(f"  - `{item['file_a']}` <-> `{item['file_b']}` ({item['commits']} commits)")
    lines.append("")

    lines.append("## Smell Density & Largest Files")
    if atlas["smell_density"]:
        lines.append("- Hack markers and type/lint escapes by module:")
        for item in atlas["smell_density"]:
            lines.append(
                f"  - `{item['module']}`: {item['total']} total ({item['hacks']} hacks, {item['escapes']} escapes, {item['per_kloc']}/kLOC)"
            )
    else:
        lines.append("- No hack markers or escape hatches matched.")
    if atlas["largest_files"]:
        lines.append("- Largest source files:")
        for item in atlas["largest_files"]:
            lines.append(f"  - `{item['file']}`: {item['loc']:,} LOC (module `{item['module']}`)")
    lines.append("")

    lines.append("## Architectural Topology & Runtime Hotspots")
    infra = atlas["infrastructure"]
    if infra["manifests_scanned"] == 0:
        lines.append("- Infrastructure capabilities: no package manifests scanned in scope.")
    else:
        lines.append(f"- Infrastructure capabilities ({infra['manifests_scanned']} manifests scanned):")
        present_parts = [
            f"`{bucket}` ({', '.join(pkgs)})"
            for bucket, pkgs in infra["capabilities"].items()
            if pkgs
        ]
        if present_parts:
            lines.append("  - Present: " + "; ".join(present_parts))
        else:
            lines.append("  - Present: none matched")
        if infra["absent_capabilities"]:
            lines.append(
                "  - Absent: " + ", ".join(f"`{b}`" for b in infra["absent_capabilities"])
            )

    ep = atlas["entry_points"]
    if ep["total"] == 0:
        lines.append("- Entry points: none detected.")
    else:
        cat_summary = ", ".join(f"{cat}: {cnt}" for cat, cnt in ep["counts"].items() if cnt > 0)
        lines.append(f"- Entry points ({ep['total']} total: {cat_summary}):")
        for item in ep["top_modules"]:
            cats = ", ".join(f"{c}: {n}" for c, n in item["categories"].items())
            lines.append(f"  - `{item['module']}`: {item['total']} ({cats})")

    mh = atlas["mechanism_hotspots"]
    if mh["dual_write_files"]:
        lines.append("- Dual-write / outbox suspects (persistence write + external I/O):")
        for item in mh["dual_write_files"]:
            ps = ", ".join(item["persistence_signals"])
            es = ", ".join(item["external_io_signals"])
            lines.append(
                f"  - `{item['file']}` (`{item['module']}`): persistence [{ps}] + external I/O [{es}]"
            )
    if mh["fire_and_forget_files"]:
        lines.append("- Fire-and-forget / ad-hoc timing hotspots:")
        for item in mh["fire_and_forget_files"]:
            sigs = ", ".join(item["signals"])
            lines.append(
                f"  - `{item['file']}` (`{item['module']}`): {item['count']} matches ({sigs})"
            )
    ceremony_lines = []
    for cat, info in mh["cross_cutting_ceremony"].items():
        if info["file_count"] > 0:
            mods = ", ".join(f"`{m['module']}`: {m['files']}" for m in info["top_modules"])
            ceremony_lines.append(f"  - `{cat}`: {info['file_count']} files ({mods})")
    if ceremony_lines:
        lines.append("- Cross-cutting ceremony spread:")
        lines.extend(ceremony_lines)
    lines.append("")

    lines.append("## Detected Guardrail Toolchain")
    gt = atlas["guardrail_toolchain"]
    if gt["configs"]:
        for cfg in gt["configs"]:
            lines.append(f"- `{cfg['path']}`: {cfg['role']}")
    else:
        lines.append("- No standard lint, analyzer, or CI configuration files detected.")
    if gt["dotnet_analyzers"]:
        lines.append("- .NET analyzer packages: " + ", ".join(gt["dotnet_analyzers"]))
    if gt["dotnet_treat_warnings_as_errors"]:
        lines.append(
            "- TreatWarningsAsErrors enabled in: " + ", ".join(gt["dotnet_treat_warnings_as_errors"])
        )
    return "\n".join(lines) + "\n"


ATLAS_SCHEMA_VERSION = "2"


def resolve_cache_path(root: Path, scope: Path, fmt: str, max_commits: int, top_k: int) -> Path:
    base = Path(os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache"))
    cache_dir = base / "improve-codebase-architecture"
    head = git_head_sha(root) or "nogit"
    key = hashlib.sha256(
        f"{ATLAS_SCHEMA_VERSION}\0{root}\0{scope}\0{head}\0{fmt}\0{max_commits}\0{top_k}".encode("utf-8")
    ).hexdigest()[:16]
    ext = "json" if fmt == "json" else "md"
    return cache_dir / f"atlas-{root.name}-{head}-{key}.{ext}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build a compact read-only structural atlas for architecture smell discovery."
    )
    parser.add_argument("repo", nargs="?", default=".", help="Repository root path")
    parser.add_argument("--scope", default=None, help="Optional subdirectory relative to repo root")
    parser.add_argument("--commits", type=int, default=400, help="Max non-merge commits for git overlay")
    parser.add_argument("--top", type=int, default=12, help="Max entries per top-K section")
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown")
    parser.add_argument(
        "--cache",
        action="store_true",
        help="Reuse or write the atlas in a user-local cache directory outside the repository",
    )
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="Force regeneration when --cache is enabled",
    )
    args = parser.parse_args(argv)

    root = Path(args.repo).resolve()
    if not root.is_dir():
        print(f"error: repository path does not exist: {root}", file=sys.stderr)
        return 2
    scope = (root / args.scope).resolve() if args.scope else root
    try:
        scope.relative_to(root)
    except ValueError:
        print(f"error: scope must be inside repo root: {scope}", file=sys.stderr)
        return 2
    if not scope.is_dir():
        print(f"error: scope path does not exist: {scope}", file=sys.stderr)
        return 2

    cache_path = (
        resolve_cache_path(root, scope, args.format, max(0, args.commits), max(1, args.top))
        if args.cache
        else None
    )
    if cache_path and cache_path.is_file() and not args.refresh:
        sys.stdout.write(cache_path.read_text(encoding="utf-8"))
        return 0

    atlas = build_atlas(root, scope, max(0, args.commits), max(1, args.top))
    rendered = json.dumps(atlas, indent=2) + "\n" if args.format == "json" else render_markdown(atlas)
    if cache_path:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(rendered, encoding="utf-8")
    sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
