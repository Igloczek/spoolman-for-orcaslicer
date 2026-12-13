"""What scripts/release.py accepts as a release tag, and the notes it publishes."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build  # noqa: E402
import release  # noqa: E402

CHANGELOG = """# Changelog

## 0.3.0 - 2026-12-20

### Fixed

- **Something users notice.**

## 0.2.1 - 2026-12-11

### Fixed

- **Older fix.**
"""

BRANCH = release.Facts(on_main=False, releases=("0.1.0", "0.2.0", "0.2.1"), has_latest=True, changed=("src/x.py",))
MAIN = release.Facts(on_main=True, releases=("0.1.0", "0.2.0", "0.2.1"), has_latest=True)


def plan(tag: str, facts: release.Facts = BRANCH, project: str = "0.2.1") -> release.Release:
    return release.plan(tag, project, CHANGELOG, facts)


def with_(facts: release.Facts, **changes) -> release.Facts:
    return release.Facts(**{**facts.__dict__, **changes})


class StableTag(unittest.TestCase):
    def test_matches_the_project_version_takes_its_changelog_section_and_becomes_latest(self):
        out = plan("v0.3.0", MAIN, project="0.3.0")
        self.assertEqual(out.version, "0.3.0")
        self.assertFalse(out.prerelease)
        self.assertEqual(out.latest, "v0.3.0")
        self.assertIn("**Something users notice.**", out.notes)
        self.assertNotIn("Older fix", out.notes)

    def test_must_match_the_project_version(self):
        with self.assertRaisesRegex(release.ReleaseError, "pyproject"):
            plan("v0.3.0", MAIN, project="0.2.1")

    def test_needs_a_changelog_section(self):
        with self.assertRaisesRegex(release.ReleaseError, "CHANGELOG"):
            plan("v0.2.2", MAIN, project="0.2.2")

    def test_must_be_on_main(self):
        with self.assertRaisesRegex(release.ReleaseError, "main"):
            plan("v0.3.0", BRANCH, project="0.3.0")

    def test_must_come_after_the_latest_release(self):
        with self.assertRaisesRegex(release.ReleaseError, "after"):
            plan("v0.2.0", MAIN, project="0.2.0")


class AlphaTag(unittest.TestCase):
    def test_is_a_prerelease_for_the_issue_that_leaves_the_stable_release_latest(self):
        out = plan("v0.2.2-alpha.60.1")
        self.assertEqual(out.version, "0.2.2-alpha.60.1")
        self.assertTrue(out.prerelease)
        self.assertEqual(out.issue, "60")
        self.assertEqual(out.latest, "v0.2.1")
        self.assertIn("#60", out.notes)
        self.assertIn("named exactly `spoolman_for_orcaslicer.py`", out.notes)
        self.assertIn("releases/latest/download/spoolman_for_orcaslicer.py", out.notes)
        self.assertNotIn("Something users notice", out.notes)

    def test_is_for_the_next_patch_or_minor_only(self):
        self.assertEqual(plan("v0.3.0-alpha.60.1").version, "0.3.0-alpha.60.1")
        for tag in (
            "v0.2.1-alpha.60.1",
            "v0.2.3-alpha.60.1",
            "v0.4.0-alpha.60.1",
            "v0.30.0-alpha.60.1",
            "v1.0.0-alpha.60.1",
        ):
            with self.subTest(tag), self.assertRaisesRegex(release.ReleaseError, "next patch or minor"):
                plan(tag)

    def test_needs_the_latest_release_in_its_history(self):
        with self.assertRaisesRegex(release.ReleaseError, "latest release"):
            plan("v0.2.2-alpha.60.1", with_(BRANCH, has_latest=False))

    def test_is_never_built_from_main(self):
        with self.assertRaisesRegex(release.ReleaseError, "beta"):
            plan("v0.2.2-alpha.60.1", with_(BRANCH, on_main=True))

    def test_counts_the_issue_builds_on_without_gaps_or_repeats(self):
        facts = with_(BRANCH, alphas=(1, 2))
        self.assertEqual(plan("v0.3.0-alpha.60.3", facts).version, "0.3.0-alpha.60.3")
        for tag in ("v0.3.0-alpha.60.1", "v0.3.0-alpha.60.2", "v0.3.0-alpha.60.4"):
            with self.subTest(tag), self.assertRaisesRegex(release.ReleaseError, r"next alpha for #60 is \.60\.3"):
                plan(tag, facts)
        with self.assertRaisesRegex(release.ReleaseError, r"\.60\.1"):
            plan("v0.2.2-alpha.60.2")

    def test_refuses_a_branch_that_changes_release_tooling(self):
        for path in (".github/workflows/release.yml", "scripts/release.py", "scripts/build.py", "pyproject.toml"):
            with self.subTest(path), self.assertRaisesRegex(release.ReleaseError, "tooling"):
                plan("v0.2.2-alpha.60.1", with_(BRANCH, changed=("src/x.py", path)))
        self.assertTrue(
            plan("v0.2.2-alpha.60.1", with_(BRANCH, changed=("src/x.py", "tests/t.py", "README.md"))).prerelease
        )

    def test_needs_an_issue_and_a_build_number(self):
        for tag in ("v0.2.2-alpha.60", "v0.2.2-alpha", "v0.2.2-alpha.1.2.3", "v0.2.2-alpha.x.1"):
            with self.subTest(tag), self.assertRaises(release.ReleaseError):
                plan(tag)

    def test_numbers_have_no_leading_zeros_and_start_at_one(self):
        for tag in (
            "v0.2.2-alpha.060.1",
            "v0.2.2-alpha.60.01",
            "v0.2.2-alpha.0.1",
            "v0.2.2-alpha.60.0",
            "v00.2.2-alpha.60.1",
        ):
            with self.subTest(tag), self.assertRaises(release.ReleaseError):
                plan(tag)


class BetaTag(unittest.TestCase):
    def test_is_a_prerelease_from_main_that_leaves_the_stable_release_latest(self):
        out = plan("v0.2.2-beta.1", MAIN)
        self.assertEqual(out.version, "0.2.2-beta.1")
        self.assertTrue(out.prerelease)
        self.assertEqual(out.latest, "v0.2.1")
        self.assertIn("v0.2.1...v0.2.2-beta.1", out.notes)

    def test_is_never_built_from_a_branch(self):
        with self.assertRaisesRegex(release.ReleaseError, "main"):
            plan("v0.2.2-beta.1", BRANCH)

    def test_is_for_the_next_patch_or_minor_only(self):
        for tag in ("v0.2.1-beta.1", "v1.0.0-beta.1"):
            with self.subTest(tag), self.assertRaisesRegex(release.ReleaseError, "next patch or minor"):
                plan(tag, MAIN)


class OtherTags(unittest.TestCase):
    def test_are_refused(self):
        for tag in (
            "0.2.2",
            "v0.2",
            "v0.2.2-rc.1",
            "v0.2.2-alpha.60.1+build",
            "v0.2.2 ",
            "vv0.2.2",
            "v0.2.2-ALPHA.60.1",
        ):
            with self.subTest(tag), self.assertRaises(release.ReleaseError):
                plan(tag, MAIN)


def run(cwd: Path, *args: str) -> None:
    subprocess.run(args, cwd=cwd, check=True, capture_output=True)


class RepoFacts(unittest.TestCase):
    """repo_facts reads the tagged commit's place in a real git history."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        repo = cls.repo = Path(cls.tmp.name)
        env = (
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.com",
            "-c",
            "commit.gpgsign=false",
            "-c",
            "tag.gpgsign=false",
        )

        def commit(path: str) -> None:
            (repo / path).parent.mkdir(parents=True, exist_ok=True)
            (repo / path).write_text(path)
            run(repo, "git", "add", path)
            run(repo, "git", *env, "commit", "-qm", path)

        run(repo, "git", "init", "-q", "-b", "main")
        commit("a.txt")
        run(repo, "git", *env, "tag", "v0.2.0")
        run(repo, "git", "checkout", "-qb", "old-fix")
        commit("src/old.py")  # branched before v0.2.1
        run(repo, "git", "checkout", "-q", "main")
        commit("b.txt")
        run(repo, "git", *env, "tag", "v0.2.1")
        run(repo, "git", "update-ref", "refs/remotes/origin/main", "main")
        run(repo, "git", "checkout", "-qb", "fix")
        commit("src/fix.py")
        commit("scripts/x.sh")
        run(repo, "git", *env, "tag", "v0.2.2-alpha.60.1", "HEAD~1")
        run(repo, "git", *env, "tag", "v0.2.2-alpha.61.1", "HEAD~1")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def facts(self, ref: str, tag: str) -> release.Facts:
        run(self.repo, "git", "checkout", "-q", ref)
        return release.repo_facts(tag, self.repo)

    def test_a_fix_branch(self):
        facts = self.facts("fix", "v0.2.2-alpha.60.2")
        self.assertFalse(facts.on_main)
        self.assertTrue(facts.has_latest)
        self.assertEqual(sorted(facts.releases), ["0.2.0", "0.2.1"])
        self.assertEqual(facts.alphas, (1,))
        self.assertEqual(sorted(facts.changed), ["scripts/x.sh", "src/fix.py"])

    def test_the_tag_itself_is_not_counted(self):
        self.assertEqual(self.facts("fix", "v0.2.2-alpha.60.1").alphas, ())
        self.assertNotIn("0.2.1", self.facts("main", "v0.2.1").releases)

    def test_a_branch_from_before_the_latest_release(self):
        self.assertFalse(self.facts("old-fix", "v0.2.2-alpha.62.1").has_latest)

    def test_main(self):
        facts = self.facts("main", "v0.2.2-beta.1")
        self.assertTrue(facts.on_main)
        self.assertTrue(facts.has_latest)
        self.assertEqual(facts.changed, ())


class BuiltVersion(unittest.TestCase):
    """The build writes the release's version into the header; pyproject.toml keeps the stable one."""

    def test_build_takes_the_version_from_the_environment(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.dict(os.environ, {"SPOOLMAN_PLUGIN_VERSION": "0.2.2-alpha.60.1"}),
        ):
            text = build.build(Path(tmp) / "plugin.py").read_text(encoding="utf-8")
        self.assertIn('# version = "0.2.2-alpha.60.1"\n', text)

    def test_build_refuses_a_version_that_is_not_a_release(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.dict(os.environ, {"SPOOLMAN_PLUGIN_VERSION": '1" evil'}),
            self.assertRaises(build.BuildError),
        ):
            build.build(Path(tmp) / "plugin.py")

    def test_cli_fails_with_a_message(self):
        done = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "release.py"), "v0.2.2-rc.1", os.devnull],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(done.returncode, 1)
        self.assertIn("::error::", done.stdout)


if __name__ == "__main__":
    unittest.main()
