#!/usr/bin/env python3
"""Preview or install the skill bundle for pi, Codex, OpenCode 2, Claude Code, and Antigravity."""

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from yaml import YAMLError

from validate_skills import frontmatter, skill_files, validate


class InstallError(Exception):
    pass


def tree_state(root):
    """Record contents and permissions, rejecting links in generated copies."""
    state = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise InstallError(f"unexpected link in generated copy: {path}")
        key = path.relative_to(root).as_posix()
        if path.is_dir():
            state[key] = {"directory": True}
        elif path.is_file():
            state[key] = {"sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                          "mode": path.stat().st_mode & 0o777}
        else:
            raise InstallError(f"unsupported file in generated copy: {path}")
    return state


def check_adapter_source(source):
    for path in source.rglob("*"):
        if {".artifacts", "__pycache__"}.intersection(path.relative_to(source).parts):
            continue
        if path.is_symlink():
            raise InstallError(f"Claude adapter source contains a symlink: {path}")


def adapter_state(root, source):
    if not os.path.lexists(root):
        return None
    if root.is_symlink() or not root.is_dir():
        raise InstallError(f"refusing to replace Claude adapter: {root}")
    manifest = root / "manifest.json"
    try:
        data = json.loads(manifest.read_text())
    except (OSError, ValueError) as error:
        raise InstallError(f"unrecognized Claude adapter: {root}") from error
    actual = tree_state(root)
    actual.pop("manifest.json", None)
    if not isinstance(data, dict) or data.get("source") != str(source) or data.get("files") != actual:
        raise InstallError(f"Claude adapter has local changes or another owner: {root}")
    return tree_state(root)


def stage_skills(source, staged):
    """Copy skills so dependencies are model-loadable while Mako and jj stay explicit-only."""
    for entry in skill_files(source):
        shutil.copytree(entry.parent, staged / entry.parent.name,
                        ignore=shutil.ignore_patterns(".artifacts", "__pycache__"))
    for entry in staged.glob("*/SKILL.md"):
        if entry.parent.name in {"mako", "jj"}:
            continue
        text = entry.read_text(encoding="utf-8")
        header, body = text[4:].split("\n---\n", 1)
        header = re.sub(r"(?m)^disable-model-invocation:[^\n]*\n?", "", header)
        entry.write_text("---\n" + header.rstrip("\n") + "\n---\n" + body, encoding="utf-8")


@dataclass
class ClaudeAdapter:
    root: Path
    source: Path
    expected: dict | None

    def install(self):
        check_adapter_source(self.source)
        if adapter_state(self.root, self.source) != self.expected:
            raise InstallError(f"Claude adapter changed after preflight: {self.root}")
        self.root.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".reese-stage-", dir=self.root.parent) as temp:
            staged = Path(temp) / "adapter"
            stage_skills(self.source, staged / "skills")
            for name in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
                notice = self.source.parent / name
                if notice.is_file():
                    shutil.copy2(notice, staged / name)
            manifest = {"source": str(self.source), "files": tree_state(staged)}
            (staged / "manifest.json").write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")
            if tree_state(staged) == self.expected:
                return
            if adapter_state(self.root, self.source) != self.expected:
                raise InstallError(f"Claude adapter changed during generation: {self.root}")
            backup = Path(temp) / "previous"
            if self.expected is not None:
                self.root.rename(backup)
            try:
                staged.rename(self.root)
            except OSError:
                if backup.exists():
                    backup.rename(self.root)
                raise


ANTIGRAVITY_MANIFEST = ".reese-skills.json"


def antigravity_copies_state(root, source):
    """Return recorded copies, refusing a foreign manifest or locally changed copies."""
    manifest = root / ANTIGRAVITY_MANIFEST
    if not os.path.lexists(manifest):
        return {}
    try:
        data = json.loads(manifest.read_text())
    except (OSError, ValueError) as error:
        raise InstallError(f"unrecognized Antigravity manifest: {manifest}") from error
    if not isinstance(data, dict) or data.get("source") != str(source) or not isinstance(data.get("skills"), dict):
        raise InstallError(f"Antigravity manifest belongs to another owner: {manifest}")
    for name, state in data["skills"].items():
        directory = root / name
        if not os.path.lexists(directory):
            continue
        if directory.is_symlink() or not directory.is_dir() or tree_state(directory) != state:
            raise InstallError(f"Antigravity copy has local changes: {directory}")
    return data["skills"]


@dataclass
class AntigravityCopies:
    """Real per-skill directories: Antigravity refuses model reads through links out of its profile."""
    root: Path
    source: Path
    recorded: dict
    links: dict

    def current_links(self):
        return {name: link.resolve() for name in self.links
                if (link := self.root / name).is_symlink()}

    def install(self):
        check_adapter_source(self.source)
        if antigravity_copies_state(self.root, self.source) != self.recorded or self.current_links() != self.links:
            raise InstallError(f"Antigravity skills changed after preflight: {self.root}")
        self.root.mkdir(parents=True, exist_ok=True)
        recorded = dict(self.recorded)
        with tempfile.TemporaryDirectory(prefix=".reese-stage-", dir=self.root.parent) as temp:
            staged = Path(temp) / "skills"
            retired = Path(temp) / "retired"
            retired.mkdir()
            stage_skills(self.source, staged)
            names = {p.name for p in staged.iterdir()}
            for name in sorted(names | set(recorded)):
                target = self.root / name
                state = tree_state(staged / name) if name in names else None
                if state is not None and recorded.get(name) == state and target.is_dir() and not target.is_symlink():
                    continue
                if os.path.lexists(target) and name not in recorded and name not in self.links:
                    raise InstallError(f"Antigravity skill appeared after preflight; left untouched: {target}")
                if target.is_symlink():
                    target.unlink()
                elif os.path.lexists(target):
                    target.rename(retired / name)
                if state is None:
                    recorded.pop(name)
                else:
                    (staged / name).rename(target)
                    recorded[name] = state
                self.write_manifest(recorded)

    def write_manifest(self, recorded):
        manifest = self.root / ANTIGRAVITY_MANIFEST
        temporary = manifest.with_name(manifest.name + ".tmp")
        temporary.write_text(json.dumps({"source": str(self.source), "skills": recorded},
                                        sort_keys=True, indent=2) + "\n")
        temporary.replace(manifest)


def installed_skills(root, ignored):
    pending = [root]
    visited = set()
    while pending:
        path = pending.pop()
        if path in ignored:
            continue
        if path.is_file() and path.parent == root and path.suffix == ".md":
            yield path
            continue
        if not path.is_dir():
            continue
        resolved = path.resolve()
        if resolved in visited:
            continue
        visited.add(resolved)
        entry = path / "SKILL.md"
        if entry.is_file():
            yield entry
            continue
        pending.extend(p for p in path.iterdir() if not p.name.startswith(".") and p.name != "node_modules")


def previous_source(repo, name):
    """Recognize this checkout's pre-flattening targets, including dangling links."""
    category = {
        "refine-ui": "design", "jj": "version-control",
        "writing": "writing", "simple-technical-english": "writing", "unslop": "writing",
    }.get(name, "engineering-principles" if name.startswith("principle-") else "engineering")
    return repo / "skills" / category / name


def antigravity_roots(home):
    profiles = [home / ".gemini", *sorted((home / ".t3/userdata/providers/antigravity").glob("*"))]
    unique = {}
    for profile in profiles:
        if (profile / "config").is_dir():
            root = profile / "config/skills"
            unique.setdefault(root.resolve(), root)
    return list(unique.values())


def plan(repo, home, destination, migrate, claude=None, antigravity=()):
    repo = repo.resolve()
    source = repo / "skills"
    errors = validate(source)
    if errors:
        raise InstallError("\n".join(errors))
    if destination.resolve().is_relative_to(repo):
        raise InstallError(f"destination resolves inside this repository: {destination}")
    if os.path.lexists(destination) and not destination.is_dir():
        raise InstallError(f"destination is not a directory: {destination}")
    bundle = destination / "reese"
    if os.path.lexists(bundle) and not (bundle.is_symlink() and bundle.resolve() == source):
        raise InstallError(f"refusing to replace existing path: {bundle}")

    sources = {frontmatter(p)["name"]: p.parent.resolve() for p in skill_files(source)}
    roots = {destination, home / ".pi/agent/skills", home / ".agents/skills", home / ".codex/skills",
             home / ".config/opencode/skills"}
    legacy_roots = roots | ({home / ".claude/skills"} if claude is None else set())
    removals = []
    links = []
    adapter = None
    if claude is not None:
        if claude.resolve().is_relative_to(repo):
            raise InstallError(f"Claude destination resolves inside this repository: {claude}")
        if os.path.lexists(claude) and not claude.is_dir():
            raise InstallError(f"Claude destination is not a directory: {claude}")
        check_adapter_source(source)
        generated = claude / ".reese-adapter"
        adapter = ClaudeAdapter(generated, source, adapter_state(generated, source))
    for root in sorted(legacy_roots):
        for name, directory in sources.items():
            candidate = root / name
            if candidate.is_symlink():
                target = candidate.resolve()
                if target in {directory, previous_source(repo, name)}:
                    removals.append((candidate, target))
    owned = set()
    blocked = []
    if claude is not None:
        for name, directory in sources.items():
            link = claude / name
            target = adapter.root / "skills" / name
            if link.is_symlink() and link.resolve() == target.resolve():
                owned.add(link)
                continue
            if link.is_symlink() and link.resolve() == directory:
                links.append((link, target, directory))
                owned.add(link)
                continue
            if link.is_symlink() and link.resolve() == previous_source(repo, name):
                removals.append((link, link.resolve()))
            elif os.path.lexists(link) and not link.exists():
                blocked.append(f"{name}: {link}")
                continue
            elif os.path.lexists(link):
                continue
            links.append((link, target, None))
    copies = []
    if antigravity:
        check_adapter_source(source)
    other_roots = {root.resolve() for root in roots | ({claude} if claude is not None else set())}
    for root in antigravity:
        if root.resolve() in other_roots:
            raise InstallError(f"Antigravity destination is another harness's skill directory: {root}; "
                               "use a separate directory or --no-antigravity")
        if root.resolve().is_relative_to(repo):
            raise InstallError(f"Antigravity destination resolves inside this repository: {root}")
        if os.path.lexists(root) and not root.is_dir():
            raise InstallError(f"Antigravity destination is not a directory: {root}")
        recorded = antigravity_copies_state(root, source)
        previous_links = {}
        for name, directory in sources.items():
            path = root / name
            if path.is_symlink() and path.resolve() == directory:
                previous_links[name] = path.resolve()
                owned.add(path)
            elif name in recorded:
                owned.add(path)
            elif os.path.lexists(path):
                blocked.append(f"{name}: {path}")
        owned.update(root / name for name in recorded)
        copies.append(AntigravityCopies(root, source, recorded, previous_links))
    if removals and not migrate:
        paths = "\n".join(str(p) for p, _ in removals)
        raise InstallError(f"repo-owned flat links require --migrate-owned-flat:\n{paths}")

    ignored = {p for p, _ in removals} | owned
    for root in roots:
        installed_bundle = root / "reese"
        if installed_bundle.is_symlink() and installed_bundle.resolve() == source:
            ignored.add(installed_bundle)
    collisions = list(blocked)
    scanned = sorted(roots | set(antigravity) | ({claude} if claude is not None else set()))
    for root in scanned:
        for entry in installed_skills(root, ignored):
            try:
                name = frontmatter(entry).get("name")
            except (ValueError, YAMLError) as error:
                if entry.name != "SKILL.md":
                    continue
                raise InstallError(f"cannot inspect {entry}: {error}") from error
            if not isinstance(name, str) or not name:
                name = entry.parent.name if entry.name == "SKILL.md" else entry.stem
            if name in sources:
                collisions.append(f"{name}: {entry}")
    if collisions:
        raise InstallError("existing skills collide; no copies or foreign links will be replaced:\n" + "\n".join(collisions))
    return source, bundle, removals, links, adapter, copies


def apply(source, bundle, removals, links=(), adapter=None, copies=()):
    if adapter is not None:
        adapter.install()
    # Create the bundle before removing old aliases. A failed creation preserves
    # the old installation. Never overwrite a path created after preflight.
    bundle.parent.mkdir(parents=True, exist_ok=True)
    if not os.path.lexists(bundle):
        bundle.symlink_to(source, target_is_directory=True)
    elif not (bundle.is_symlink() and bundle.resolve() == source):
        raise InstallError(f"bundle changed after preflight: {bundle}")
    for path, expected in removals:
        if not path.is_symlink() or path.resolve() != expected:
            raise InstallError(f"flat link changed after preflight; left untouched: {path}")
        path.unlink()
    for link, target, previous in links:
        if previous is not None:
            if not link.is_symlink() or link.resolve() != previous:
                raise InstallError(f"skill link changed after preflight; left untouched: {link}")
            link.unlink()
        if os.path.lexists(link):
            raise InstallError(f"skill link changed after preflight; left untouched: {link}")
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(target, target_is_directory=True)
    for installation in copies:
        installation.install()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination", type=Path, help="skill discovery directory; default: ~/.agents/skills")
    parser.add_argument("--apply", action="store_true", help="perform the printed changes; default is preview only")
    parser.add_argument("--migrate-owned-flat", action="store_true", help="remove only flat symlinks pointing to this checkout's skills")
    parser.add_argument("--claude-destination", type=Path, help="Claude Code skills directory; default: ~/.claude/skills")
    parser.add_argument("--no-claude", action="store_true", help="skip per-skill links for Claude Code")
    parser.add_argument("--no-antigravity", action="store_true", help="skip per-skill copies for Antigravity")
    args = parser.parse_args()
    home = Path.home()
    destination = (args.destination or home / ".agents/skills").expanduser().absolute()
    claude = None if args.no_claude else (args.claude_destination or home / ".claude/skills").expanduser().absolute()
    antigravity = [] if args.no_antigravity else antigravity_roots(home)
    repo = Path(__file__).resolve().parents[1]
    try:
        source, bundle, removals, links, adapter, copies = plan(repo, home, destination, args.migrate_owned_flat, claude, antigravity)
        print(f"Bundle: {bundle} -> {source}")
        for path, expected in removals:
            print(f"Remove owned flat link: {path} -> {expected}")
        if adapter is not None:
            print(f"Claude adapter: {adapter.root} (dependencies callable; Mako explicit-only)")
        for link, target, previous in links:
            print(f"Skill link: {link} -> {target}")
        for installation in copies:
            print(f"Antigravity copies: {installation.root} (dependencies callable; Mako explicit-only)")
        if args.apply:
            apply(source, bundle, removals, links, adapter, copies)
            print("Installed. Reload your harness. No harness configuration files were changed.")
        else:
            print("Preview only. Add --apply to install. Project-local and custom skill paths are not audited.")
        return 0
    except (InstallError, OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
