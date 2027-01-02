#!/usr/bin/env python3
"""Decide which CI jobs a pull request needs, from the files it changes.

The ``changes`` job in ``.github/workflows/ci.yml`` runs this first, and every
other job reads the flags it writes:

* ``backend``  - lint, tests, security scan, gunicorn boot, eventlet, gthread
  gates and gthread platforms
* ``nifty``    - lint, tests, security scan and gthread gates
* ``gthread``  - the gthread migration suite
* ``frontend`` - every frontend job and the two skill checks
* ``docker``   - the image build and gunicorn boot
* ``full``     - every flag is on

A push, a path no rule knows, an empty list and a comparison git cannot make
all mean ``full``. The first rule that matches a path wins, so a file that
another section's job also reads sits above its own section. When a job starts
reading a new file, add that file here.

Standard library only: it runs before anything is installed.
"""

from __future__ import annotations

import os
import subprocess
from fnmatch import fnmatchcase

FLAGS = ("backend", "nifty", "gthread", "frontend", "docker", "full")
PYTHON = {"backend", "gthread"}

# fnmatch's * also matches "/", so "docs/*" covers the whole tree.
RULES: tuple[tuple[tuple[str, ...], set[str]], ...] = (
    (
        (
            ".github/workflows/*",
            "scripts/ci_changes.py",
            "pyproject.toml",
            "uv.lock",
            "requirements*.txt",
            ".python-version",
            "app.py",
            "extensions.py",
            "database/*",
            "utils/*",
        ),
        {"full"},
    ),
    # The message service is a child process, which the web server jobs start for real.
    (
        (
            "services/nifty_algo/notification_process.py",
            "services/nifty_algo/notification_worker.py",
            "test/nifty_mail_server.py",
            "test/test_nifty_algo_notification_email.py",
            "test/test_nifty_algo_notification_lease.py",
            "test/test_nifty_algo_notification_process.py",
            "test/test_nifty_algo_notification_settings_race.py",
        ),
        {"nifty", *PYTHON},
    ),
    (("services/nifty_algo/*", "blueprints/nifty_algo.py", "test/test_nifty*"), {"nifty"}),
    # test_nifty_algo_report_labels.py compares the Python labels with this file.
    (("frontend/src/features/nifty-algo/labels.ts",), {"frontend", "nifty"}),
    # The image runs npm ci and the build from these; the boot smoke serves dist.
    (
        (
            "frontend/package.json",
            "frontend/package-lock.json",
            "frontend/vite.config.ts",
            "frontend/tsconfig*.json",
            "frontend/dist/*",
        ),
        {"frontend", "docker"},
    ),
    (("frontend/*",), {"frontend"}),
    # The two skills the skill jobs check.
    ((".claude/skills/chart-indicator/*", ".claude/skills/openscript/*"), {"frontend"}),
    # Docs that tests read.
    (("docs/gthread/README.md",), {"gthread"}),
    (("docs/prompt/openui-lang.md",), {"frontend", "gthread"}),
    (("docs/prompt/indicators/chart-indicators.md",), {"frontend"}),
    (("*.md",), set()),
    # Docker files and start scripts. test_broker_keys.py, the eventlet tests
    # and the gthread deploy tests read many of them.
    (
        (
            "start.sh",
            "docker-compose.yaml",
            "install/install-docker*.sh",
            "install/openalgo-gunicorn.sh",
            "install/lib/*",
        ),
        {"docker", *PYTHON},
    ),
    (("Dockerfile", "install/*"), {"docker", "gthread"}),
    ((".dockerignore", "docker-build.*", "start-app.bat"), {"docker"}),
    # Python, and the data its tests and the running app read.
    (
        (
            "*.py",
            "*.ipynb",
            ".sample.env",
            "broker/*",
            "collections/*",
            "data/*",
            "scripts/*",
            "test/*",
        ),
        PYTHON,
    ),
    (("docs/*",), set()),
)


def classify(path: str) -> set[str]:
    """The flags one changed file turns on. An unknown file means full CI."""
    for patterns, flags in RULES:
        if any(fnmatchcase(path, pattern) for pattern in patterns):
            return flags
    return {"full"}


def flags_for(event: str, files: list[str]) -> dict[str, bool]:
    """Every flag for this event. Only a pull request can turn one off."""
    if event != "pull_request" or not files:
        on = {"full"}
    else:
        on = set().union(*(classify(path) for path in files))
    return {flag: "full" in on or flag in on for flag in FLAGS}


def changed_files(base: str, head: str) -> list[str]:
    """Files changed from the merge base of ``base`` and ``head`` to ``head``."""

    def git(*args: str) -> str:
        done = subprocess.run(["git", *args], check=True, stdout=subprocess.PIPE)
        return done.stdout.decode("utf-8", errors="replace")

    merge_base = git("merge-base", base, head).strip()
    # --no-renames lists a moved file under its old and its new path.
    names = git("diff", "--name-only", "--no-renames", "-z", merge_base, head)
    return [name for name in names.split("\0") if name]


def report(event: str, files: list[str], flags: dict[str, bool]) -> str:
    lines = [f"Event: {event}", f"Changed files: {len(files)}"]
    for path in files:
        # One line per file, so a file name cannot start a workflow command.
        name = "".join(char if char.isprintable() else "?" for char in path)
        lines.append(f"  {name} -> {', '.join(sorted(classify(path))) or 'no jobs'}")
    lines.append("Flags:")
    lines += [f"  {line}" for line in output_lines(flags)]
    return "\n".join(lines)


def output_lines(flags: dict[str, bool]) -> list[str]:
    return [f"{flag}={str(on).lower()}" for flag, on in flags.items()]


def main() -> None:
    event = os.environ["GITHUB_EVENT_NAME"]
    files: list[str] = []
    if event == "pull_request":
        try:
            files = changed_files(os.environ["BASE_REF"], os.environ["HEAD_SHA"])
        except (OSError, subprocess.CalledProcessError) as error:
            print(f"Cannot list the changed files, so every job runs: {error}")
    flags = flags_for(event, files)
    text = report(event, files, flags)
    print(text)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
        summary.write(f"### Changed sections\n\n````text\n{text}\n````\n")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        output.write("\n".join(output_lines(flags)) + "\n")


if __name__ == "__main__":
    main()
