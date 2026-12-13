# Obsolete alphas and betas are deleted, release and tag; their numbers are never reused

**Decision (maintainer, 2026-12-13):** no clutter. Alpha and beta pre-releases are deleted with their tags once obsolete: all of an issue's alphas once its fix is resolved (merged and released, or abandoned), an older alpha once a newer one is announced (unless the reporter is still testing it), and a beta once its version or a later one is released. Stable releases and tags are never deleted or moved. Replaces "old alphas stay published; their tags and releases are never deleted" from `2026-12-13-alpha-before-merge-for-user-reported-fixes.md`.

**Mechanism:** `scripts/prune.py` (a dry run by default, `--delete` to act) works out what is obsolete from GitHub and deletes it with `gh release delete --cleanup-tag`, or the bare tag when its release run failed. Agents run it: after each stable release, after an issue's fix is resolved, and in the daily sweep as a backstop. It is not in `.github/workflows/release.yml`, because that workflow's write job runs no repository code and a deletion can't be undone, so an agent reads the list first. Both release jobs skip tag-deletion events (`github.event.deleted`), so a prune never turns CI red.

**Numbers survive deletion:** `<n>` used to come from the tags alone, so once an issue's alphas were deleted (for example closed as abandoned, then reopened) `alpha.60.1` could have been cut again with different code. Now `scripts/release.py` takes the next `<n>` after every number still tagged *and* every `alpha.<issue>.<n>` named anywhere in the issue's thread, failing closed when it can't read it. The build job got `issues: read` and `pull-requests: read` for this. The prune deletes an alpha only once a marked agent comment (write access plus the `<!-- triage-agent -->` marker) names a number at or above its own. Other comments can be edited or deleted by their authors, but agents never edit or delete theirs, so the record holds. Betas need no such record: a beta is deleted only after its version is released, and no beta of a released version can be cut.

**Other guards:**
- A closed issue is not always a resolved one: the reporter may close it mid-test, or a merge may auto-close it before the release. So the prune keeps a closed issue's alphas while a PR holding one of their commits is open, or merged and not in the latest stable release. That also keeps the confirmed alpha's tag for the merge check `git diff <alpha tag> <PR head> -- src/`.
- Stable tags are never candidates. `delete()` refuses a non-pre-release, a draft (deleting its tag would leave the draft behind) and the release marked Latest.

**Rejected:**
- Keeping deleted numbers in hidden `refs/retired/*` refs: a tag in all but name, against the decision to delete.
- A committed ledger: it needs a `main` commit before every alpha.
