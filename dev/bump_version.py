#!/usr/bin/env python3
"""Bump VERSION and prepend a CHANGELOG entry from a commit message.

The first line of the commit message decides the bump:

    release: add workshop upload helper   0.7.9 -> 0.8.0   (middle number)
    fix: uninstall message                 0.7.9 -> 0.7.10  (last number)
    major: drop Python 3.9                 0.7.9 -> 1.0.0   (first number)

Lower numbers reset to zero. Any other prefix is ignored.

    py -3 dev/bump_version.py --message "fix: correct message"
    py -3 dev/bump_version.py --message "release: new feature" --dry-run

``--dry-run`` prints the new version and writes nothing. When the message
does not match, nothing is printed and nothing is written, so the release
workflow can tell the two cases apart.
"""

import argparse
import datetime
import os
import re
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VERSION_FILE = os.path.join(REPO, "VERSION")
CHANGELOG = os.path.join(REPO, "CHANGELOG.md")

PREFIXES = (
    ("major", "major"),
    ("release", "minor"),
    ("fix", "patch"),
)
SECTIONS = {"major": "Changed", "minor": "Changed", "patch": "Fixed"}
SUBJECT = re.compile(r"^(%s):\s*(.+)$" % "|".join(
    name for name, _kind in PREFIXES), re.IGNORECASE)


def parse(message):
    """Return ``(kind, text)`` for a bump prefix, otherwise ``None``."""
    first = (message or "").strip().splitlines()[0].strip() if message else ""
    match = SUBJECT.match(first)
    if not match:
        return None
    kind = dict(PREFIXES)[match.group(1).lower()]
    text = match.group(2).strip()
    if not text:
        return None
    return kind, text


def next_version(version, kind):
    parts = [int(part) for part in version.strip().split(".")]
    while len(parts) < 3:
        parts.append(0)
    major, minor, patch = parts[:3]
    if kind == "major":
        return "%d.0.0" % (major + 1)
    if kind == "minor":
        return "%d.%d.0" % (major, minor + 1)
    return "%d.%d.%d" % (major, minor, patch + 1)


def add_changelog_entry(text, version, date, kind, message):
    """Insert a version section below ``## [Unreleased]`` and its notes."""
    match = re.search(r"^##[ \t]+\[?Unreleased\]?[ \t]*$", text, re.MULTILINE)
    if not match:
        raise SystemExit("CHANGELOG.md has no '## [Unreleased]' heading")
    after = text[match.end():]
    following = re.search(r"^##\s+", after, re.MULTILINE)
    middle = (after[:following.start()] if following else after).rstrip()
    tail = after[following.start():] if following else ""
    entry = "\n\n## %s - %s\n\n### %s\n\n- %s\n\n" % (
        version, date, SECTIONS[kind], message)
    return text[:match.end()] + middle + entry + tail


def read_version(path):
    with open(path, "r", encoding="utf-8") as handle:
        return handle.read().strip()


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Bump VERSION and CHANGELOG.md from a commit message.")
    parser.add_argument("--message", required=True,
                        help="commit message (only the first line is used)")
    parser.add_argument("--dry-run", action="store_true",
                        help="print the new version without writing")
    parser.add_argument("--date", default=datetime.date.today().isoformat(),
                        help="changelog date (default: today)")
    parser.add_argument("--version-file", default=VERSION_FILE)
    parser.add_argument("--changelog", default=CHANGELOG)
    args = parser.parse_args(argv)

    parsed = parse(args.message)
    if not parsed:
        return 0
    kind, text = parsed

    version = next_version(read_version(args.version_file), kind)
    if args.dry_run:
        sys.stdout.write(version + "\n")
        return 0

    with open(args.version_file, "w", encoding="utf-8", newline="") as handle:
        handle.write(version)
    with open(args.changelog, "r", encoding="utf-8") as handle:
        changelog = handle.read()
    changelog = add_changelog_entry(changelog, version, args.date, kind, text)
    with open(args.changelog, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(changelog)

    sys.stdout.write(version + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
