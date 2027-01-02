"""Prepare one CLI release from changes on main since the current version landed."""

import re
import subprocess
import tomllib
from pathlib import Path


def changes(history):
    for entry in history.strip("\0\n").split("\0"):
        subject, _, body = entry.strip().partition("\n")
        merge = re.match(r"Merge pull request #(\d+) from ", subject)
        title = body.strip().split("\n", 1)[0] if merge else subject
        match = re.fullmatch(r"([a-z]+)(?:\([^)]+\))?(!)?: (.+)", title)
        breaking = re.search(r"^BREAKING[ -]CHANGE: ", body, re.M)
        if not match and not breaking:
            continue
        if breaking or match[2]:
            kind = "breaking"
        elif match[1] in {"feat", "fix", "perf"}:
            kind = match[1]
        else:
            continue
        summary = match[3] if match else title
        if merge:
            summary += f" (#{merge[1]})"
        yield kind, summary


def plan(version, history):
    major, minor, patch = map(int, version.split("."))
    items = list(changes(history))
    kinds = {kind for kind, _ in items}
    if not kinds:
        return None
    if major and "breaking" in kinds:
        target = f"{major + 1}.0.0"
    elif kinds & {"feat", "breaking"}:
        target = f"{major}.{minor + 1}.0"
    else:
        target = f"{major}.{minor}.{patch + 1}"
    labels = {"breaking": "Breaking change", "feat": "Feature", "fix": "Fix", "perf": "Performance"}
    notes = "\n".join(f"- {labels[kind]}: {summary}" for kind, summary in items)
    return target, notes


def git(*args):
    return subprocess.check_output(["git", *args], encoding="utf-8").strip()


def prepare():
    current = tomllib.loads(Path("pyproject.toml").read_text())["project"]["version"]
    if not re.fullmatch(r"\d+\.\d+\.\d+", current):
        return  # Prereleases are managed manually.
    # The tag may still be waiting on the main build. Start at the version change.
    base = git("log", "--first-parent", "-1", "--format=%H", f'-Sversion = "{current}"',
               "--", "pyproject.toml")
    if not base:
        raise ValueError("Cannot find version change in main history")
    history = git("log", "--first-parent", "--reverse", "--format=%B%x00", f"{base}..HEAD")
    result = plan(current, history)
    if not result:
        return
    target, notes = result
    path = Path("CHANGELOG.md")
    preface, heading, rest = path.read_text().partition(f"## cli-v{current}\n")
    if not heading or f"## cli-v{target}\n" in preface:
        raise ValueError("Check the release headings in CHANGELOG.md")
    subprocess.run(["uv", "version", "--no-sync", target], check=True)
    path.write_text(f"{preface}## cli-v{target}\n\n{notes}\n\n{heading}{rest}")
    return target


if __name__ == "__main__":
    import os

    version = prepare()
    if version:
        with open(os.environ["GITHUB_OUTPUT"], "a") as output:
            print(f"version={version}", file=output)
