#!/usr/bin/env python3
"""Print one version's section from CHANGELOG.md.

Used by the release workflow to fill the GitHub release body:

    py -3 dev/changelog_notes.py 0.7.9 > release-notes.md

With no argument the version is read from ``VERSION``. If the changelog has
no section for that version, a one-line fallback is printed instead of
failing the release.
"""

import os
import re
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHANGELOG = os.path.join(REPO, "CHANGELOG.md")
VERSION_FILE = os.path.join(REPO, "VERSION")


def read_version():
    with open(VERSION_FILE, "r", encoding="utf-8") as handle:
        return handle.read().strip()


def extract_version(text, version):
    """Return the body under ``## <version>`` (without the heading)."""
    heading = re.compile(
        r"^##\s+\[?v?%s\]?[^\n]*$" % re.escape(version), re.MULTILINE)
    match = heading.search(text)
    if not match:
        return ""
    rest = text[match.end():]
    following = re.search(r"^##\s+", rest, re.MULTILINE)
    body = rest[:following.start()] if following else rest
    return body.strip()


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    version = argv[0].strip() if argv else read_version()
    if not version:
        raise SystemExit("no version given and VERSION is empty")
    try:
        with open(CHANGELOG, "r", encoding="utf-8") as handle:
            text = handle.read()
    except OSError:
        text = ""
    body = extract_version(text, version)
    if not body:
        body = "Changes in %s. See CHANGELOG.md." % version
    sys.stdout.write(body + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
