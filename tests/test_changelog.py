# -*- coding: utf-8 -*-
"""Tests for the changelog release-notes helper and version metadata.

    py -3 -m unittest tests.test_changelog -v
"""

import contextlib
import importlib.util
import io
import os
import re
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(REPO, "dev", "changelog_notes.py")

SAMPLE = """# Changelog

## [Unreleased]

Nothing yet.

## 0.7.9 - 2026-12-06

### Added

- thing one
- thing two

## 0.7.8 - 2026-12-06

### Fixed

- old fix
"""


def load_script():
    spec = importlib.util.spec_from_file_location("changelog_notes", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ChangelogTest(unittest.TestCase):
    def setUp(self):
        self.tool = load_script()

    def test_extracts_one_version_section(self):
        body = self.tool.extract_version(SAMPLE, "0.7.9")
        self.assertEqual(body, "### Added\n\n- thing one\n- thing two")

    def test_does_not_leak_into_the_next_version(self):
        body = self.tool.extract_version(SAMPLE, "0.7.8")
        self.assertIn("old fix", body)
        self.assertNotIn("thing one", body)

    def test_missing_version_is_empty(self):
        self.assertEqual(self.tool.extract_version(SAMPLE, "9.9.9"), "")

    def test_main_falls_back_when_section_is_missing(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.tool.main(["9.9.9"])
        self.assertEqual(out.getvalue().strip(),
                         "Changes in 9.9.9. See CHANGELOG.md.")

    def test_repo_changelog_covers_the_version_file(self):
        with open(os.path.join(REPO, "VERSION"), encoding="utf-8") as handle:
            version = handle.read().strip()
        with open(os.path.join(REPO, "CHANGELOG.md"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertRegex(version, r"^\d+\.\d+\.\d+$")
        self.assertIn("## %s - " % version, text,
                      "CHANGELOG.md needs a section for VERSION %s" % version)
        self.assertTrue(self.tool.extract_version(text, version),
                        "changelog section for %s is empty" % version)

    def test_workflows_exist(self):
        for name in ("tests.yml", "release.yml", "version.yml"):
            path = os.path.join(REPO, ".github", "workflows", name)
            self.assertTrue(os.path.isfile(path), path)
        with open(os.path.join(REPO, ".github", "workflows",
                               "tests.yml"), encoding="utf-8") as handle:
            tests_workflow = handle.read()
        self.assertIn("requirements.txt", tests_workflow,
                      "CI must install requirements.txt before the tests")
        with open(os.path.join(REPO, ".github", "workflows",
                               "release.yml"), encoding="utf-8") as handle:
            workflow = handle.read()
        for required in ("tags:", '"v*"', "VERSION", "package_workshop.py",
                         "sfm-mcp-$version.zip", "gh release create",
                         "workflow_dispatch", "inputs.tag"):
            self.assertIn(required, workflow)
        self.assertTrue(re.search(r"Compress-Archive", workflow))
        # A called workflow keeps the caller's github context, so
        # github.event_name is "push" there; inputs.tag must win.
        self.assertNotIn("event_name", workflow)
        with open(os.path.join(REPO, ".github", "workflows",
                               "version.yml"), encoding="utf-8") as handle:
            version_workflow = handle.read()
        for required in ("bump_version.py", "chore(release):",
                         "git tag", "git push origin", "release.yml",
                         "exit 0"):
            self.assertIn(required, version_workflow)
        # git rev-parse exits 1 when the tag is missing; the step must not
        # end on that stale code (pwsh propagates $LASTEXITCODE).
        self.assertIn("*> $null", version_workflow)


if __name__ == "__main__":
    unittest.main()
