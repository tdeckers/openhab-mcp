"""Validate the release declaration in a PR merge tree or a push to main."""

import argparse
import re
import subprocess
import tomllib
from pathlib import Path


def version(value):
    if not re.fullmatch(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", value):
        raise ValueError(f"Expected a major.minor.patch version, got {value!r}")
    return tuple(map(int, value.split(".")))


def release_tag(previous, current, previous_notes, notes, feature):
    old = version(previous)
    new = version(current)
    if new == old:
        if feature or notes != previous_notes:
            raise ValueError("A feature or release note change requires a version bump")
        return ""
    major, minor, patch = old
    next_versions = {(major, minor + 1, 0), (major + 1, 0, 0)}
    if not feature:
        next_versions.add((major, minor, patch + 1))
    if new not in next_versions:
        raise ValueError(f"Invalid next version {current} after {previous}")
    if not notes.strip() or notes == previous_notes:
        raise ValueError(
            "Replace RELEASE.md with the user-facing notes for this version"
        )
    return f"v{current}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base")
    parser.add_argument("--title", help="PR title to classify (omit for pushes)")
    args = parser.parse_args()
    base = args.base

    def read_at_base(path):
        return subprocess.check_output(["git", "show", f"{base}:{path}"], text=True)

    previous = tomllib.loads(read_at_base("pyproject.toml"))["project"]["version"]
    current = tomllib.loads(Path("pyproject.toml").read_text())["project"]["version"]
    notes = Path("RELEASE.md").read_text()
    # The five historical tags predate RELEASE.md and still package as 0.1.0.
    if subprocess.check_output(["git", "ls-tree", base, "--", "RELEASE.md"]):
        previous_notes = read_at_base("RELEASE.md")
    else:
        historical = subprocess.check_output(
            ["git", "rev-parse", "v0.5.0^{commit}"], text=True
        ).strip()
        subprocess.run(
            ["git", "merge-base", "--is-ancestor", historical, base], check=True
        )
        previous = "0.5.0"
        previous_notes = notes if current == previous else ""
    feature = False
    if args.title is not None:
        kind = re.match(
            r"^(feat|fix|docs|chore|test|ci|build|refactor|perf|style|revert)"
            r"(?:\([^)]+\))?!?:\s+\S",
            args.title,
        )
        if not kind:
            parser.error(
                "Use a PR title such as 'feat: add history' or 'ci: update build'"
            )
        feature = kind[1] == "feat"
    print(release_tag(previous, current, previous_notes, notes, feature))


if __name__ == "__main__":
    main()
