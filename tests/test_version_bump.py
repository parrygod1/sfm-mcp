# -*- coding: utf-8 -*-
"""Tests for dev/bump_version.py (manual release version bumps).

    py -3 -m unittest tests.test_version_bump -v
"""

import contextlib
import importlib.util
import io
import os
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(REPO, "dev", "bump_version.py")

SAMPLE_CHANGELOG = """# Changelog

## [Unreleased]

## 0.7.9 - 2026-12-06

### Added

- old thing
"""


def load_script():
    spec = importlib.util.spec_from_file_location("bump_version", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class BumpVersionTest(unittest.TestCase):
    def setUp(self):
        self.tool = load_script()
        self.temp = tempfile.mkdtemp(
            prefix=".bump-test-", dir=os.path.join(REPO, "tests"))
        self.addCleanup(self._remove, self.temp)
        self.version_file = os.path.join(self.temp, "VERSION")
        self.changelog = os.path.join(self.temp, "CHANGELOG.md")
        self._write("0.7.9")
        with open(self.changelog, "w", encoding="utf-8") as handle:
            handle.write(SAMPLE_CHANGELOG)

    @staticmethod
    def _remove(path):
        import shutil
        shutil.rmtree(path, ignore_errors=True)

    def _write(self, version):
        with open(self.version_file, "w", encoding="utf-8", newline="") as handle:
            handle.write(version)

    def _run(self, message="", bump=None, notes=None, dry_run=False):
        stdout = io.StringIO()
        argv = ["--version-file", self.version_file,
                "--changelog", self.changelog,
                "--date", "2026-12-07"]
        if bump:
            argv += ["--bump", bump]
        if message:
            argv += ["--message", message]
        if notes:
            argv += ["--notes", notes]
        if dry_run:
            argv.append("--dry-run")
        with contextlib.redirect_stdout(stdout):
            code = self.tool.main(argv)
        return code, stdout.getvalue().strip()

    def test_prefixes_map_to_components(self):
        self.assertEqual(self.tool.parse("major: break thing"),
                         ("major", "break thing"))
        self.assertEqual(self.tool.parse("minor: add thing"),
                         ("minor", "add thing"))
        self.assertEqual(self.tool.parse("patch: fix thing"),
                         ("patch", "fix thing"))
        self.assertEqual(self.tool.parse("Patch: caps"), ("patch", "caps"))

    def test_old_and_other_prefixes_are_ignored(self):
        for message in ("release: x", "fix: y", "chore: tidy", "docs: note",
                        "patch:", "", "feature: x"):
            self.assertIsNone(self.tool.parse(message), message)

    def test_only_the_first_line_is_used(self):
        self.assertEqual(self.tool.parse("patch: one\n\nlong body"),
                         ("patch", "one"))

    def test_next_version_resets_lower_components(self):
        self.assertEqual(self.tool.next_version("0.7.9", "patch"), "0.7.10")
        self.assertEqual(self.tool.next_version("0.7.9", "minor"), "0.8.0")
        self.assertEqual(self.tool.next_version("0.7.9", "major"), "1.0.0")
        self.assertEqual(self.tool.next_version("1.2.3", "minor"), "1.3.0")

    def test_dry_run_writes_nothing(self):
        code, output = self._run("patch: fix x", dry_run=True)
        self.assertEqual(code, 0)
        self.assertEqual(output, "0.7.10")
        with open(self.version_file, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "0.7.9")
        with open(self.changelog, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), SAMPLE_CHANGELOG)

    def test_auto_uses_the_prefixed_message(self):
        code, output = self._run("patch: repair uninstall message")
        self.assertEqual(code, 0)
        self.assertEqual(output, "0.7.10")
        with open(self.version_file, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "0.7.10")
        with open(self.changelog, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("## 0.7.10 - 2026-12-07", text)
        self.assertIn("### Fixed", text)
        self.assertIn("- repair uninstall message", text)
        self.assertLess(text.index("## 0.7.10"), text.index("## 0.7.9"))
        self.assertLess(text.index("## [Unreleased]"), text.index("## 0.7.10"))

    def test_auto_without_prefix_changes_nothing(self):
        code, output = self._run("chore: tidy")
        self.assertEqual(code, 0)
        self.assertEqual(output, "")
        with open(self.version_file, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "0.7.9")

    def test_explicit_bump_ignores_the_message_prefix(self):
        code, output = self._run("chore: tidy", bump="minor")
        self.assertEqual(code, 0)
        self.assertEqual(output, "0.8.0")
        with open(self.version_file, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "0.8.0")
        with open(self.changelog, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("## 0.8.0 - 2026-12-07", text)
        self.assertIn("- Release 0.8.0", text)

    def test_notes_override_the_changelog_line(self):
        self._run("chore: tidy", bump="patch", notes="Hand-written note")
        with open(self.changelog, encoding="utf-8") as handle:
            self.assertIn("- Hand-written note", handle.read())

    def test_preserves_unreleased_notes(self):
        text = ("# Changelog\n\n## [Unreleased]\n\n- pending item\n\n"
                "## 0.7.9 - 2026-12-06\n\n### Added\n\n- old\n")
        result = self.tool.add_changelog_entry(
            text, "0.7.10", "2026-12-07", "patch", "new fix")
        self.assertIn("- pending item", result)
        self.assertLess(result.index("- pending item"),
                        result.index("## 0.7.10"))
        self.assertLess(result.index("## 0.7.10"),
                        result.index("## 0.7.9"))
        self.assertIn("## 0.7.10 - 2026-12-07", result)
        self.assertNotIn("\n\n\n", result)

    def test_missing_unreleased_heading_is_an_error(self):
        with open(self.changelog, "w", encoding="utf-8") as handle:
            handle.write("# Changelog\n\n## 0.7.9 - 2026-12-06\n")
        with self.assertRaises(SystemExit) as raised:
            self._run("patch: x")
        self.assertIn("Unreleased", str(raised.exception))

    def test_repository_version_is_parseable(self):
        with open(os.path.join(REPO, "VERSION"), encoding="utf-8") as handle:
            version = handle.read().strip()
        parts = [int(part) for part in version.split(".")]
        self.assertEqual(self.tool.next_version(version, "patch"),
                         "%d.%d.%d" % (parts[0], parts[1], parts[2] + 1))


if __name__ == "__main__":
    unittest.main()
