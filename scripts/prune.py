"""Delete obsolete alpha pre-releases, and leftover beta pre-releases, with their tags (AGENTS.md, "Releases").

- An alpha (vX.Y.Z-alpha.<issue>.<n>) goes when its issue or PR is closed and no fix PR is open, or merged
  but not in the latest stable release (a closed issue is not always a resolved one); or when the fix is in
  the latest stable release. Fix PRs are the alpha's own number when that is a PR, those holding an alpha's
  commit and those that cross-reference the issue (`Refs #N`): GitHub ties an alpha's commit to no PR after
  a rebase, nor to a fork's PR before the merge. Any of them keeps the alphas while it is pending, but only
  the alpha's own PR or one holding the newest alpha's commit proves the fix released: a PR that just
  references the issue may be docs or a part of the fix, and an older alpha's PR lacks the newer work.
  A closed issue with no PR found at all keeps its newest alpha for a human to check. On an open issue
  an older alpha goes once a marked comment announced a newer one, unless a reply after that announcement shows the
  reporter is still on it. The newest alpha of an open issue stays.
- A beta (vX.Y.Z-beta.<n>) is a leftover: main is released as stable only and no beta is cut any more.
  It goes once X.Y.Z or a later version has a stable release.
- An alpha stays while no marked agent comment on its issue names a number at or above its own:
  release.py takes the next <n> from the tags and the thread, so deleting a number's last record could
  let it be cut again. Only marked comments by someone with write access count here: others can be
  edited or deleted by their authors.
- Stable tags and releases are never candidates, and delete() refuses them.

Everything is read first and nothing is deleted when GitHub can't answer. A dry run by default.

Usage: python3 scripts/prune.py [--delete]
"""

from __future__ import annotations

import re
import subprocess
import sys
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field

from release import BETA, SLUG, STABLE, TAG, ReleaseError, gh_api, is_agent, named_alphas, numbers


@dataclass(frozen=True)
class Comment:
    created: str
    body: str
    agent: bool  # a marked comment by someone with write access: an agent's announcement


@dataclass(frozen=True)
class Thread:
    open: bool
    comments: tuple[Comment, ...]  # the body first, then every comment, oldest first
    fix_released: str = ""  # the stable version that has the merged PR of its newest alpha
    fix_pending: bool = False  # a PR found for it is open, or merged and not released yet
    prs_found: bool = True  # it is a PR, or one was found by an alpha's commit or a cross-reference


@dataclass(frozen=True)
class Facts:
    tags: tuple[str, ...]
    releases: Mapping[str, dict]  # tag -> release, drafts included
    stables: tuple[str, ...]  # versions with a published stable release
    threads: Mapping[str, Thread] = field(default_factory=dict)  # issue -> thread, for every alpha's issue
    latest: str = ""  # the tag GitHub marks Latest


@dataclass(frozen=True)
class Verdict:
    tag: str
    delete: bool
    reason: str


def plan(tags: Iterable[str], stables: Iterable[str], threads: Mapping[str, Thread]) -> list[Verdict]:
    """What to delete and keep, and why, for every alpha and leftover beta tag. Stable tags are not listed."""
    released = max(stables, key=numbers, default=None)
    alphas: dict[str, dict[int, str]] = {}
    out = []
    for tag in sorted(tags):
        if (match := TAG.fullmatch(tag)) and match["issue"]:
            alphas.setdefault(match["issue"], {})[int(match["build"])] = tag
        elif match := BETA.fullmatch(tag):
            if released and numbers(match["base"]) <= numbers(released):
                out.append(Verdict(tag, True, f"v{released} is released"))
            else:
                out.append(Verdict(tag, False, f"a preview of {match['base']}, not released yet"))
    for issue, builds in alphas.items():
        thread = threads.get(issue)
        for n, tag in sorted(builds.items()):
            out.append(alpha(issue, n, tag, max(builds), thread))
    return out


def alpha(issue: str, n: int, tag: str, newest: int, thread: Thread | None) -> Verdict:
    if thread is None:
        return Verdict(tag, False, f"#{issue} could not be read")
    named = named_alphas("\n".join(c.body for c in thread.comments if c.agent), issue)
    if n > max(named, default=0):
        return Verdict(tag, False, f"no marked comment on #{issue} names it: the number must stay on record")
    if not thread.fix_pending:
        if not thread.open and not thread.prs_found and n == newest:
            return Verdict(tag, False, f"#{issue} is closed but no PR was found for it: check it by hand")
        if not thread.open:
            return Verdict(tag, True, f"#{issue} is closed")
        if thread.fix_released:
            return Verdict(tag, True, f"its fix is in v{thread.fix_released}")
    if n == newest:
        why = "open" if thread.open else "closed, but its fix PR is open or merged and not released"
        return Verdict(tag, False, f"the newest alpha for #{issue} ({why})")
    announced = next(
        (i for i, c in enumerate(thread.comments) if c.agent and any(m > n for m in named_alphas(c.body, issue))),
        None,
    )
    if announced is None:
        return Verdict(tag, False, f"no marked comment on #{issue} announces a newer alpha yet")
    later = [named_alphas(c.body, issue) for c in thread.comments[announced + 1 :] if not c.agent]
    last = next((names for names in reversed(later) if names), ())
    if n in last and max(last) == n:
        return Verdict(tag, False, f"the reporter is still on it on #{issue}")
    newer = min(m for m in named if m > n)
    return Verdict(tag, True, f"superseded by alpha.{issue}.{newer}")


def gather(gh: Callable[[str], list] = gh_api) -> Facts:
    """Read every tag, release and alpha issue thread from GitHub. Raises ReleaseError on any failure."""
    tags = {t["name"]: t["commit"]["sha"] for t in gh("tags")}
    releases = {r["tag_name"]: r for r in gh("releases")}
    stables = tuple(
        m.group(1)
        for t, r in releases.items()
        if not r.get("prerelease") and not r.get("draft") and (m := STABLE.fullmatch(t))
    )
    latest = max(stables, key=numbers, default=None)
    by_issue: dict[str, list[str]] = {}
    for tag in tags:
        if (match := TAG.fullmatch(tag)) and match["issue"]:
            by_issue.setdefault(match["issue"], []).append(tag)
    threads = {}
    for issue, issue_tags in sorted(by_issue.items()):
        (item,) = gh(f"issues/{issue}")
        comments = [
            Comment(c.get("created_at") or "", c.get("body") or "", agent=is_agent(c))
            for c in [item, *gh(f"issues/{issue}/comments")]
        ]
        holding = {tag: gh(f"commits/{tags[tag]}/pulls") for tag in sorted(issue_tags)}
        pulls = {pull["number"]: pull for found in holding.values() for pull in found}
        newest = max(issue_tags, key=lambda tag: int(TAG.fullmatch(tag)["build"]))
        fixes = {pull["number"] for pull in holding[newest]}
        if "pull_request" in item:
            (own,) = gh(f"pulls/{issue}")
            pulls[own["number"]] = own
            fixes.add(own["number"])
        # A rebase after an alpha unties its commit from the PR: the PR's `Refs #N` still names the issue.
        names = re.compile(rf"(?i)\b(?:refs|fixes|closes|resolves)\b:?\s+#{issue}\b")
        for event in gh(f"issues/{issue}/timeline"):
            source = (event.get("source") or {}).get("issue") or {}
            if (
                event.get("event") == "cross-referenced"
                and "pull_request" in source
                and str((source.get("repository") or {}).get("full_name")).casefold() == SLUG.casefold()
                and names.search(f"{source.get('title') or ''}\n{source.get('body') or ''}")
                and source["number"] not in pulls
            ):
                (pulls[source["number"]],) = gh(f"pulls/{source['number']}")
        released, pending = fix_state(gh, list(pulls.values()), fixes, latest)
        threads[issue] = Thread(item.get("state") == "open", tuple(comments), released, pending, bool(pulls))
    marked = [r["tag_name"] for r in gh("releases/latest")] if stables else []
    return Facts(tuple(tags), releases, stables, threads, marked[0] if marked else "")


def fix_state(gh: Callable[[str], list], pulls: list[dict], fixes: set[int], latest: str | None) -> tuple[str, bool]:
    """The latest release if it has one of the PRs numbered in `fixes`, and whether any of these PRs is open,
    or merged and not released yet."""
    released, pending = "", False
    for pull in pulls:
        if pull.get("state") == "open":
            pending = True
        elif pull.get("merged_at"):
            if not latest or not pull.get("merge_commit_sha"):
                pending = True
                continue
            (compare,) = gh(f"compare/{pull['merge_commit_sha']}...v{latest}")
            if compare.get("status") not in ("ahead", "identical"):
                pending = True
            elif pull["number"] in fixes:
                released = latest
    return released, pending


def delete(tag: str, rel: dict | None, run: Callable[[list[str]], object], latest: str = "") -> None:
    """Delete a pre-release and its tag, or a pre-release tag without a release. Refuses anything else."""
    match = TAG.fullmatch(tag)
    if not (match and match["issue"]) and not BETA.fullmatch(tag):
        raise ReleaseError(f"{tag} is not an alpha or a leftover beta: stable tags are never deleted")
    if tag == latest:
        raise ReleaseError(f"{tag} is marked Latest: mark the newest stable release Latest first")
    if rel is not None and rel.get("draft"):
        raise ReleaseError(f"{tag} has a draft release: deleting its tag would leave the draft, delete it by hand")
    if rel is None:
        run(["gh", "api", "-X", "DELETE", f"repos/{SLUG}/git/refs/tags/{tag}"])
        return
    if rel.get("tag_name") != tag or rel.get("prerelease") is not True:
        raise ReleaseError(f"{tag}'s release is not a pre-release: it is never deleted")
    run(["gh", "release", "delete", tag, "-R", SLUG, "--cleanup-tag", "--yes"])


def execute(cmd: list[str]) -> None:
    done = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise ReleaseError(f"{' '.join(cmd)} failed: {done.stderr.strip()}")


def main(argv: list[str], gather: Callable[[], Facts] = gather, run: Callable[[list[str]], object] = execute) -> int:
    if argv[1:] not in ([], ["--delete"]):
        print(__doc__, file=sys.stderr)
        return 2
    really = argv[1:] == ["--delete"]
    try:
        facts = gather()
        verdicts = plan(facts.tags, facts.stables, facts.threads)
        if not verdicts:
            print("No alpha or beta tags: nothing to prune.")
            return 0
        for v in verdicts:
            if not v.delete:
                print(f"keep {v.tag}: {v.reason}")
        for v in verdicts:
            if v.delete:
                if really:
                    delete(v.tag, facts.releases.get(v.tag), run, facts.latest)
                print(f"{'deleted' if really else 'would delete'} {v.tag}: {v.reason}")
    except (ReleaseError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(f"error: {exc!r}" if not isinstance(exc, ReleaseError) else f"error: {exc}", file=sys.stderr)
        return 1
    if not really and any(v.delete for v in verdicts):
        print("\nDry run: run with --delete to delete these.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
