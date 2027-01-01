"""Which CI jobs a pull request runs, from the files it changes.

``scripts/ci_changes.py`` turns changed paths into flags and the job conditions
in ``.github/workflows/ci.yml`` read those flags. The job tests here go through
both, so a rule and a condition that disagree fail together.
"""

from __future__ import annotations

import importlib.util
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "ci_changes.py"
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"

NIFTY = {"backend-lint", "backend-test", "security-scan", "gthread-gates"}
PYTHON = NIFTY | {"gunicorn-boot", "eventlet-fallback", "gthread-migration", "gthread-platforms"}
FRONTEND = {
    "frontend-lint",
    "frontend-build",
    "frontend-test",
    "frontend-e2e",
    "chart-indicator-skill",
    "openscript-skill",
}
DOCKER = {"docker-build", "gunicorn-boot"}
EVERY = PYTHON | FRONTEND | DOCKER
FLAGS = {"backend", "nifty", "gthread", "frontend", "docker", "full"}
MAIN_ONLY = {"commit-dist", "docker-publish", "docker-manifest"}


@pytest.fixture(scope="module")
def ci():
    spec = importlib.util.spec_from_file_location("ci_changes_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def workflow():
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


@pytest.fixture
def jobs_for(ci, workflow):
    """The jobs a pull request changing these paths runs."""

    def run(*paths):
        flags = ci.flags_for("pull_request", list(paths))
        selected = set()
        for name, job in workflow["jobs"].items():
            read = re.findall(r"needs\.changes\.outputs\.(\w+) != 'false'", str(job.get("if")))
            assert set(read) <= set(flags), name
            if any(flags[flag] for flag in read):
                selected.add(name)
        return selected

    return run


# --- sections -----------------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        "services/nifty_algo/runner.py",
        "blueprints/nifty_algo.py",
        "test/test_nifty_algo_runner.py",
    ],
)
def test_nifty_only_skips_the_web_server_frontend_and_docker_jobs(jobs_for, path):
    assert jobs_for(path) == NIFTY


@pytest.mark.parametrize(
    "path",
    [
        "services/place_order_service.py",
        "blueprints/nifty_discord.py",
        "broker/zerodha/database/master_contract_db.py",
        "broker/zerodha/plugin.json",
        "test/conftest.py",
        "test/sandbox/charges_reference.json",
        "data/qtyfreeze.csv",
        "collections/openalgo/IN_stock/quotes.bru",
        "scripts/gthread_sleep_reviewed.txt",
        "docs/audit/qa_audit/broker/qa_common.py",
        ".sample.env",
    ],
)
def test_other_python_and_what_its_tests_read_runs_every_python_job(jobs_for, path):
    assert jobs_for(path) == PYTHON


@pytest.mark.parametrize("path", ["frontend/src/App.tsx", "frontend/e2e/home.spec.ts"])
def test_frontend_only_runs_only_the_frontend_jobs(jobs_for, path):
    assert jobs_for(path) == FRONTEND


def test_frontend_files_other_jobs_read_run_those_jobs_too(jobs_for):
    # A Python test compares the report labels with this file.
    labels = "frontend/src/features/nifty-algo/labels.ts"
    assert jobs_for(labels) == FRONTEND | NIFTY
    # The image installs and builds from these, and the boot smoke serves dist.
    for path in (
        "frontend/package-lock.json",
        "frontend/vite.config.ts",
        "frontend/tsconfig.app.json",
        "frontend/dist/index.html",
    ):
        assert jobs_for(path) == FRONTEND | DOCKER, path


@pytest.mark.parametrize("skill", ["chart-indicator", "openscript"])
def test_the_checked_skills_run_the_skill_jobs(jobs_for, skill):
    assert jobs_for(f".claude/skills/{skill}/SKILL.md") == FRONTEND


@pytest.mark.parametrize(
    ("path", "jobs"),
    [
        ("Dockerfile", DOCKER | {"gthread-migration"}),
        (".dockerignore", DOCKER),
        ("docker-build.sh", DOCKER),
        ("start-app.bat", DOCKER),
        ("install/install.sh", DOCKER | {"gthread-migration"}),
        ("start.sh", DOCKER | PYTHON),
        ("docker-compose.yaml", DOCKER | PYTHON),
        ("install/install-docker.sh", DOCKER | PYTHON),
        ("install/lib/gunicorn_hooks.py", DOCKER | PYTHON),
        ("install/openalgo-gunicorn.sh", DOCKER | PYTHON),
    ],
)
def test_docker_files_and_start_scripts(jobs_for, path, jobs):
    assert jobs_for(path) == jobs


@pytest.mark.parametrize(
    "path",
    [
        "README.md",
        "docs/CHANGELOG.md",
        "docs/bdd/login.feature",
        "install/README.md",
        "test/sandbox/README.md",
        ".claude/skills/verify/SKILL.md",
    ],
)
def test_docs_only_runs_no_heavy_job(jobs_for, path):
    assert jobs_for(path) == set()


def test_docs_a_test_reads_run_that_test(jobs_for):
    assert jobs_for("docs/gthread/README.md") == {"gthread-migration"}
    assert jobs_for("docs/prompt/openui-lang.md") == FRONTEND | {"gthread-migration"}
    assert jobs_for("docs/prompt/indicators/chart-indicators.md") == FRONTEND


def test_a_mixed_change_runs_the_union(jobs_for):
    mixed = jobs_for("services/nifty_algo/runner.py", "frontend/src/App.tsx", "README.md")
    assert mixed == NIFTY | FRONTEND


@pytest.mark.parametrize(
    "path",
    [
        "services/nifty_algo/notification_process.py",
        "services/nifty_algo/notification_worker.py",
        "test/test_nifty_algo_notification_lease.py",
        "test/test_nifty_algo_notification_process.py",
        "test/test_nifty_algo_notification_settings_race.py",
    ],
)
def test_the_message_service_is_also_tested_on_windows(jobs_for, path):
    jobs = jobs_for(path)
    assert NIFTY <= jobs and {"gthread-platforms", "gthread-migration"} <= jobs


# --- full CI ------------------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        ".github/workflows/ci.yml",
        ".github/workflows/security.yml",
        "scripts/ci_changes.py",
        "pyproject.toml",
        "uv.lock",
        "requirements.txt",
        "requirements-nginx.txt",
        ".python-version",
        "app.py",
        "extensions.py",
        "database/auth_db.py",
        "database/nifty_algo_db.py",
        "utils/README.md",
        "some/new/thing.xyz",
        "Caddyfile",
    ],
)
def test_shared_and_unknown_paths_run_everything(ci, jobs_for, path):
    assert jobs_for(path) == EVERY
    # One such file is enough, whatever else the pull request changes.
    flags = ci.flags_for("pull_request", ["README.md", path])
    assert flags == dict.fromkeys(FLAGS, True)


def test_an_empty_list_runs_everything(ci, jobs_for):
    assert jobs_for() == EVERY
    assert ci.flags_for("pull_request", [])["full"] is True


def test_a_push_to_main_runs_everything_whatever_changed(ci):
    assert ci.flags_for("push", ["README.md"]) == dict.fromkeys(FLAGS, True)


def test_a_partial_run_does_not_claim_to_be_full(ci):
    flags = ci.flags_for("pull_request", ["frontend/src/App.tsx"])
    assert {name for name, on in flags.items() if on} == {"frontend"}
    assert set(flags) == FLAGS


# --- the script as the workflow runs it ----------------------------------------


def git(repo, *args):
    done = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )
    return done.stdout.strip()


@pytest.fixture
def repo(tmp_path):
    """main moved on after the branch was cut: its commit is not the PR's change."""
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    (root / "services").mkdir()
    (root / "services" / "old name.py").write_text("x = 1\n" * 50, encoding="utf-8")
    git(root, "add", ".")
    git(root, "commit", "-qm", "base")
    git(root, "checkout", "-qb", "topic")
    git(root, "checkout", "-q", "main")
    (root / "uv.lock").write_text("moved on\n", encoding="utf-8")
    git(root, "add", ".")
    git(root, "commit", "-qm", "main moves on")
    git(root, "update-ref", "refs/remotes/origin/main", "main")
    git(root, "checkout", "-q", "topic")
    return root


def run_script(repo, tmp_path, monkeypatch, event="pull_request", head=None):
    output, summary = tmp_path / "output", tmp_path / "summary"
    output.touch()
    summary.touch()
    monkeypatch.setenv("GITHUB_EVENT_NAME", event)
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setenv("BASE_REF", "origin/main")
    monkeypatch.setenv("HEAD_SHA", head or git(repo, "rev-parse", "HEAD"))
    done = subprocess.run(
        [sys.executable, str(SCRIPT)], cwd=repo, capture_output=True, text=True, encoding="utf-8"
    )
    assert done.returncode == 0, done.stderr
    flags = dict(line.split("=") for line in output.read_text(encoding="utf-8").splitlines())
    assert set(flags) == FLAGS and set(flags.values()) <= {"true", "false"}
    return flags, done.stdout, summary.read_text(encoding="utf-8")


def test_only_the_branch_changes_are_listed_and_a_rename_counts_both_sections(
    repo, tmp_path, monkeypatch
):
    (repo / "docs").mkdir()
    git(repo, "mv", "services/old name.py", "docs/new.md")
    git(repo, "commit", "-qm", "move")
    flags, log, summary = run_script(repo, tmp_path, monkeypatch)
    # Listed as docs alone, the Python file that went away would run no Python job.
    assert flags["backend"] == flags["gthread"] == "true"
    # uv.lock changed on main, not on the branch.
    assert flags["full"] == "false"
    for text in (log, summary):
        assert "services/old name.py" in text and "docs/new.md" in text
        assert "uv.lock" not in text
        assert "backend=true" in text and "frontend=false" in text


def test_a_file_name_cannot_write_a_workflow_command(repo, tmp_path, monkeypatch):
    # -z keeps odd names whole; the name must stay on one line, never starting it.
    (repo / "a\n::error::forged.md").write_text("x", encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "odd name")
    _, log, _ = run_script(repo, tmp_path, monkeypatch)
    assert "forged" in log
    assert not [line for line in log.splitlines() if line.lstrip().startswith("::")]


def test_history_that_cannot_be_compared_runs_everything(repo, tmp_path, monkeypatch):
    flags, _, _ = run_script(repo, tmp_path, monkeypatch, head="0" * 40)
    assert set(flags.values()) == {"true"}


def test_a_push_sets_every_flag(repo, tmp_path, monkeypatch):
    flags, _, _ = run_script(repo, tmp_path, monkeypatch, event="push")
    assert set(flags.values()) == {"true"}


# --- the workflow --------------------------------------------------------------


def test_the_changes_job_is_first_read_only_and_uses_no_third_party_action(workflow):
    jobs = workflow["jobs"]
    changes = jobs["changes"]
    assert next(iter(jobs)) == "changes"
    assert changes["permissions"] == {"contents": "read"}
    assert set(changes["outputs"]) == FLAGS
    assert [step["uses"] for step in changes["steps"] if "uses" in step] == ["actions/checkout@v6"]
    # On main a fault here must not block the jobs that commit dist or publish.
    assert changes["continue-on-error"] == "${{ github.event_name == 'push' }}"


def test_every_job_runs_when_the_changes_job_fails_or_says_nothing(workflow):
    for name in EVERY:
        job = workflow["jobs"][name]
        assert job["needs"] == "changes", name
        # Only an explicit 'false' skips a job, and only from a job that passed.
        assert re.fullmatch(
            r"\$\{\{ !cancelled\(\) && \(needs\.changes\.result != 'success'"
            r"( \|\| needs\.changes\.outputs\.\w+ != 'false')+\) \}\}",
            job["if"],
        ), (name, job["if"])


def test_no_job_is_left_outside_the_sections(workflow):
    assert set(workflow["jobs"]) == EVERY | MAIN_ONLY | {"changes"}
    for name in MAIN_ONLY:
        assert "changes" not in workflow["jobs"][name]["needs"]
