"""Auto mode reaches an existing install switched off, without touching what it holds.

The fixture is a dump of a database that the release before Auto mode wrote with
its own store: a trader's saved settings, a start and a pause.
"""

import os
import sqlite3
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import inspect

from database.engine_factory import create_db_engine
from database.nifty_algo_db import NiftyStore
from services.nifty_algo.config import StrategyConfig
from upgrade import migrate_all

ROOT = Path(__file__).resolve().parents[1]
DUMP = Path(__file__).parent / "fixtures" / "nifty_algo_before_auto_mode.sql"
SCRIPT = "migrate_nifty_auto_mode.py"
TABLE = "nifty_algo_auto_mode"
USER = "trader"


@pytest.fixture
def old(tmp_path):
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as db:
        db.executescript(DUMP.read_text(encoding="utf-8"))
    db.close()
    return path


def migrate(path, *arguments):
    return subprocess.run(
        [sys.executable, str(ROOT / "upgrade" / SCRIPT), *arguments],
        cwd=ROOT / "upgrade",
        env={
            **os.environ,
            "DATABASE_URL": f"sqlite:///{path}",
            "LOG_DIR": str(path.parent / "log"),
        },
        capture_output=True,
        text=True,
        timeout=60,
    )


def contents(path):
    """Every table's columns and rows."""
    db = sqlite3.connect(path)
    try:
        names = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        return {
            name: (
                db.execute(f"PRAGMA table_info({name})").fetchall(),
                db.execute(f"SELECT * FROM {name}").fetchall(),
            )
            for name in names
        }
    finally:
        db.close()


def test_status_reports_the_missing_table_and_changes_nothing(old):
    before = contents(old)
    assert TABLE not in before
    result = migrate(old, "--status")
    assert result.returncode == 0 and "missing" in result.stdout
    assert contents(old) == before


def test_it_adds_one_empty_table_and_a_second_run_changes_nothing(old):
    before = contents(old)
    first = migrate(old)
    assert first.returncode == 0, first.stdout + first.stderr
    after = contents(old)
    assert after.pop(TABLE)[1] == []
    assert after == before
    migrated = contents(old)
    second = migrate(old)
    assert second.returncode == 0 and "SKIP" in second.stdout
    assert contents(old) == migrated
    assert "present" in migrate(old, "--status").stdout


def test_a_second_run_keeps_a_switch_the_trader_turned_on(old):
    migrate(old)
    engine = create_db_engine(f"sqlite:///{old}")
    NiftyStore(engine).set_auto_mode(USER, 1, True)
    engine.dispose()
    kept = contents(old)
    assert migrate(old).returncode == 0
    assert contents(old) == kept


def test_the_script_and_the_startup_hook_make_the_same_table(old, tmp_path):
    migrate(old)
    engine = create_db_engine(f"sqlite:///{tmp_path / 'fresh.db'}")
    NiftyStore(engine).initialize()
    assert TABLE in inspect(engine).get_table_names()
    engine.dispose()
    assert contents(old)[TABLE][0] == contents(tmp_path / "fresh.db")[TABLE][0]


def test_an_upgraded_trader_keeps_everything_and_has_auto_mode_off(old):
    before = contents(old)["nifty_algo_state"][1]
    assert migrate(old).returncode == 0
    engine = create_db_engine(f"sqlite:///{old}")
    store = NiftyStore(engine)
    store.initialize()
    state = store.read(USER)
    assert not store.auto_mode(USER)["enabled"] and not store.auto_mode("second-user")["enabled"]
    assert state["state"] == "PAUSED" and state["configuration"]["max_planned_loss"] == "900"
    saved = StrategyConfig.model_validate(state["configuration"])
    assert saved.version_id == state["configuration_id"]
    assert contents(old)["nifty_algo_state"][1] == before
    # The fixture's pause, at 15:28 IST, names no source: it was the trader's own.
    paused = datetime(2026, 12, 31, 9, 59, tzinfo=UTC)
    assert store.auto_mode_block(USER, paused) == "USER_PAUSED"
    assert store.auto_mode_block(USER, paused + timedelta(days=1)) is None
    engine.dispose()


def test_an_install_without_a_database_is_left_for_the_first_start(tmp_path):
    path = tmp_path / "none.db"
    assert migrate(path).returncode == 0
    assert not path.exists()


def test_the_master_migration_runs_it_and_reports_its_failure():
    assert [name for name, _ in migrate_all.MIGRATIONS].count(SCRIPT) == 1
    assert SCRIPT in migrate_all.REQUIRED_MIGRATIONS
