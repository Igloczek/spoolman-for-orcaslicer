"""Check a release tag and write its notes, for .github/workflows/release.yml and scripts/release-check.

- vX.Y.Z: a stable release. The tagged commit is on main, X.Y.Z is the version in pyproject.toml
  and after every earlier release, and the notes are its CHANGELOG.md section.
- vX.Y.Z-alpha.<issue>.<n>: a test build for one reported issue, from the fix's unmerged branch.
  <n> counts that issue's alphas from 1 and never restarts: obsolete alphas are deleted (scripts/prune.py),
  so the next <n> comes after every number still tagged and every number the issue's marked agent
  comments name.
- vX.Y.Z-beta.<n>: a preview of main. <n> counts the betas of X.Y.Z from 1. Betas are deleted only once
  X.Y.Z or later is released, and no beta of a released version can be cut, so the tags are enough.

For an alpha or beta, X.Y.Z is the next patch or minor after the latest release, whose tag must be
in the tagged commit's history, and the notes are generated. No file changes for them: the build
takes the version from the tag (SPOOLMAN_PLUGIN_VERSION), so nothing has to be undone on merge.
An alpha's release tooling (TOOLING) must be identical to main's: the workflow runs from the tagged
commit, and only main's tooling may decide what is published and what becomes Latest.

Usage: python3 scripts/release.py <tag> <notes file>
Writes version=, prerelease= and issue= to $GITHUB_OUTPUT when it is set, and prints them otherwise.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SLUG = "Igloczek/spoolman-for-orcaslicer"
REPO = f"https://github.com/{SLUG}"
LATEST = f"{REPO}/releases/latest/download/spoolman_for_orcaslicer.py"
ASSET = "spoolman_for_orcaslicer.py"
NUM = r"(?:0|[1-9]\d*)"
POS = r"[1-9]\d*"
TAG = re.compile(
    rf"v(?P<base>{NUM}\.{NUM}\.{NUM})"
    rf"(?:-alpha\.(?P<issue>{POS})\.(?P<build>{POS})|-beta\.(?P<beta>{POS}))?"
)
STABLE = re.compile(rf"v({NUM}\.{NUM}\.{NUM})")
MARKER = "<!-- triage-agent -->"  # starts every agent comment (AGENTS.md, "GitHub communication")
TRUSTED = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})
TOOLING = (".github", "scripts/release.py", "scripts/release-check", "scripts/verify")


class ReleaseError(Exception):
    pass


@dataclass(frozen=True)
class Facts:
    """What git knows about the tagged commit (HEAD)."""

    on_main: bool  # HEAD is in origin/main's history
    releases: tuple[str, ...]  # versions of the stable tags, this one excluded
    has_latest: bool  # the newest of them is in HEAD's history
    builds: tuple[int, ...] = ()  # <n> of the other alphas for this issue, or betas of this X.Y.Z
    named: tuple[int, ...] = ()  # <n> its issue's marked agent comments name, deleted tags included
    tooling: tuple[str, ...] = field(default=())  # TOOLING files that differ from main's tip


@dataclass(frozen=True)
class Release:
    version: str
    prerelease: bool
    notes: str
    issue: str


def numbers(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def changelog_section(changelog: str, version: str) -> str:
    match = re.search(rf"^## {re.escape(version)}(?: [^\n]*)?\n(.*?)(?=^## |\Z)", changelog, re.M | re.S)
    return match.group(1).strip() if match else ""


def plan(tag: str, project: str, changelog: str, facts: Facts) -> Release:
    """What to publish for `tag`, given pyproject.toml's version, CHANGELOG.md and the repository."""
    match = TAG.fullmatch(tag)
    if not match:
        raise ReleaseError(f"{tag!r} is not vX.Y.Z, vX.Y.Z-alpha.<issue>.<n> or vX.Y.Z-beta.<n>")
    base, version = match["base"], tag[1:]
    latest = max(facts.releases, key=numbers, default=None)

    if not match["issue"] and not match["beta"]:
        if not facts.on_main:
            raise ReleaseError(f"{tag} is not on main: a release is tagged on the merged Release PR")
        if base != project:
            raise ReleaseError(f"{tag} does not match pyproject.toml's version {project}")
        if latest and numbers(base) <= numbers(latest):
            raise ReleaseError(f"{tag} must come after the latest release v{latest}")
        notes = changelog_section(changelog, base)
        if not notes:
            raise ReleaseError(f"CHANGELOG.md has no section for {base}")
        return Release(version, False, notes + "\n", "")

    if not latest:
        raise ReleaseError("there is no release yet to build an alpha or beta on")
    major, minor, patch = numbers(latest)
    allowed = (f"{major}.{minor}.{patch + 1}", f"{major}.{minor + 1}.0")
    if base not in allowed:
        raise ReleaseError(f"{tag} must be for {' or '.join(allowed)}, the next patch or minor after v{latest}")
    if not facts.has_latest:
        raise ReleaseError(f"{tag} lacks the latest release v{latest}: bring its branch up to date with main")
    install = (
        f"**Install:** download `{ASSET}` below and install it in OrcaSlicer under **Plugins**, replacing the one "
        f"you have. The file must be named exactly `{ASSET}` (not `{ASSET[:-3]} (1).py`), or OrcaSlicer installs it "
        "as a second plugin. Your settings and presets stay.\n\n"
        f"**Going back:** install the [latest release]({LATEST}) the same way. "
        "The next release that includes this change replaces this build too.\n"
    )

    build = int(match["build"] or match["beta"])
    expected = max((*facts.builds, *facts.named), default=0) + 1
    if build != expected:
        kind = f"alpha for #{match['issue']}" if match["issue"] else f"beta of {base}"
        raise ReleaseError(f"{tag}: the next {kind} is number {expected}")

    if match["beta"]:
        if not facts.on_main:
            raise ReleaseError(f"{tag} is not on main: a beta is built from main only")
        notes = (
            f"A preview of {base}, built from `main`: everything in it is merged, but it is not released yet.\n\n"
            + install
            + f"\n**Changes since v{latest}:** {REPO}/compare/v{latest}...{tag}\n"
        )
        return Release(version, True, notes, "")

    issue = match["issue"]
    if facts.on_main:
        raise ReleaseError(f"{tag} is on main: an alpha is built from the fix's unmerged branch; main gets a beta")
    if facts.tooling:
        raise ReleaseError(
            f"{tag}: release tooling differs from main ({', '.join(facts.tooling)}); "
            "bring the branch up to date with main, and merge tooling changes to main first"
        )
    notes = (
        f"A test build for #{issue}, not a release: it should fix the problem there, "
        "but nobody has confirmed it on a real setup yet.\n\n"
        + install
        + f"\n**Please report back on #{issue}** whether it works for you. The fix is released once it does.\n"
    )
    return Release(version, True, notes, issue)


def git(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)


def gh_api(path: str) -> list:
    """Every item of a GitHub API resource, or the one object it is, through gh. Fails closed."""
    done = subprocess.run(
        ["gh", "api", "--paginate", f"repos/{SLUG}/{path}", "--jq", 'if type == "array" then .[] else . end | @json'],
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        raise ReleaseError(f"gh api {path} failed: {done.stderr.strip()}")
    try:
        return [json.loads(line) for line in done.stdout.splitlines() if line.strip()]
    except ValueError as exc:
        raise ReleaseError(f"gh api {path} returned something that is not JSON: {exc}") from exc


def is_agent(comment: dict) -> bool:
    """A marked agent comment by someone with write access: never edited or deleted, unlike the rest."""
    return comment.get("author_association") in TRUSTED and MARKER in (comment.get("body") or "")


def thread_text(issue: str) -> str:
    """The marked agent comments of an issue or pull request, which name every alpha cut for it.

    Other comments don't count: anyone could make the numbers skip ahead with them."""
    (item,) = gh_api(f"issues/{issue}")
    comments = [item, *gh_api(f"issues/{issue}/comments")]
    return "\n".join(c.get("body") or "" for c in comments if is_agent(c))


def named_alphas(text: str, issue: str) -> tuple[int, ...]:
    """The <n> of every `alpha.<issue>.<n>` that `text` names."""
    found = re.findall(rf"(?<![A-Za-z0-9])alpha\.{re.escape(issue)}\.({POS})(?![0-9])", text)
    return tuple(sorted({int(n) for n in found}))


def repo_facts(tag: str, cwd: Path = ROOT, thread=thread_text) -> Facts:
    """Facts about HEAD, which is the tagged commit in the workflow and the commit to tag in release-check.

    `thread(issue)` returns an issue's text, for the alpha numbers it names (deleted tags included)."""
    if git(cwd, "rev-parse", "--verify", "--quiet", "origin/main^{commit}").returncode != 0:
        raise ReleaseError("origin/main is missing: fetch it (git fetch origin main)")
    listed = git(cwd, "tag", "--list", "v*")
    if listed.returncode != 0:
        raise ReleaseError(f"git tag failed: {listed.stderr.strip()}")
    tags = listed.stdout.split()
    releases = tuple(m.group(1) for t in tags if t != tag and (m := STABLE.fullmatch(t)))
    latest = max(releases, key=numbers, default=None)
    builds: tuple[int, ...] = ()
    named: tuple[int, ...] = ()
    if match := TAG.fullmatch(tag):
        if match["issue"]:
            same = re.compile(rf"v{NUM}\.{NUM}\.{NUM}-alpha\.{match['issue']}\.({POS})")
            named = named_alphas(thread(match["issue"]), match["issue"])
        else:
            same = re.compile(rf"v{re.escape(match['base'])}-beta\.({POS})")
        builds = tuple(int(m.group(1)) for t in tags if t != tag and (m := same.fullmatch(t)))
    tooling = git(cwd, "diff", "--name-only", "origin/main", "HEAD", "--", *TOOLING)
    if tooling.returncode != 0:
        raise ReleaseError(f"git diff failed: {tooling.stderr.strip()}")
    return Facts(
        on_main=is_ancestor(cwd, "HEAD", "origin/main"),
        releases=releases,
        has_latest=bool(latest) and is_ancestor(cwd, f"v{latest}", "HEAD"),
        builds=builds,
        named=named,
        tooling=tuple(tooling.stdout.split()),
    )


def is_ancestor(cwd: Path, ancestor: str, commit: str) -> bool:
    done = git(cwd, "merge-base", "--is-ancestor", ancestor, commit)
    if done.returncode not in (0, 1):
        raise ReleaseError(f"git merge-base failed: {done.stderr.strip()}")
    return done.returncode == 0


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    tag, notes_path = argv[1], Path(argv[2])
    project = re.search(r'^version = "([^"]+)"$', (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.M)
    try:
        if not project:
            raise ReleaseError("pyproject.toml has no version")
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        out = plan(tag, project.group(1), changelog, repo_facts(tag))
    except ReleaseError as exc:
        print(f"::error::{exc}")
        return 1
    notes_path.write_text(out.notes, encoding="utf-8")
    lines = f"version={out.version}\nprerelease={str(out.prerelease).lower()}\nissue={out.issue}\n"
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as outputs:
            outputs.write(lines)
    else:
        print(lines, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
