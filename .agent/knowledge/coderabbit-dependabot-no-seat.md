# CodeRabbit can't review Dependabot pull requests here

Dependabot has no CodeRabbit review seat on this repository, so the gate's review request on a
Dependabot pull request is refused. A bump we mean to land therefore goes the supersede route; one
that is red locally can still be fixed on a new branch or closed with a reason
(`.agent/oss/topics/external-prs.md#dependabot`).

Be careful reading the first skip comment. When Dependabot opens the pull request, CodeRabbit's
summary comment says "Review skipped: auto reviews are disabled", which is our `.coderabbit.yaml`
(`auto_review: false`). The seat refusal ("authored by a bot without an assigned CodeRabbit review
seat") replaces that text in the same comment only after the gate sends its request, and the reply
to the request just says "Review skipped." Read the edited summary comment, not the reply.

Source: #30 (refused 2026-12-18), superseded by #31.
