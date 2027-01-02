"""OpenAlgo starts, watches and stops its own notification worker, with real processes.

The child processes here cannot reach Discord: their proxy is a closed local port.
Nothing in this file needs POSIX, and CI runs all of it on Windows too.
"""

import contextlib
import logging
import os
import shutil
import signal
import socket
import socketserver
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import warnings
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import psutil
import pytest

from database.engine_factory import create_db_engine
from database.nifty_algo_db import NiftyNotificationDelivery, NiftyStore
from services.nifty_algo import notification_process
from services.nifty_algo.notification_process import (
    RESTART_DELAYS,
    WorkerSupervisor,
    start_notification_worker,
    worker_reason,
)
from test.test_nifty_algo_discord import APP, configuration
from test.test_nifty_algo_paper_executor import USER
from test.test_nifty_algo_safety_center import client as client
from test.test_nifty_algo_safety_center import login

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = sys.platform == "win32"
TOKEN = "test-only-bot-token"
MODULE = "services.nifty_algo.notification_worker"
SETTING = notification_process.AUTOSTART_ENV

#: A stand-in worker that ends when its input closes, as the real one does.
WAITS = [sys.executable, "-c", "import sys; sys.stdin.read()"]
CRASHES = [sys.executable, "-c", "raise SystemExit(3)"]

OPENALGO = """
import os, time
from types import SimpleNamespace
from database.engine_factory import create_db_engine
from database.nifty_algo_db import NiftyStore
from services.nifty_algo.notification_process import start_notification_worker
from utils.shutdown import install_signal_handlers

store = NiftyStore(create_db_engine(os.environ["DATABASE_URL"]))
start_notification_worker(SimpleNamespace(extensions={"nifty_algo_store": store}))
install_signal_handlers()
while True:
    time.sleep(0.2)
"""


#: The same under the Flask reloader, which runs all of it twice: in the process
#: that watches the files and in the one that serves.
RELOADED = (
    OPENALGO.replace("while True:\n    time.sleep(0.2)\n", "")
    + """
from werkzeug._reloader import run_with_reloader
run_with_reloader(
    lambda: time.sleep(600),
    extra_files=[os.environ["WATCHED"]],
    exclude_patterns=["*.py", "*.pyc"],
    interval=0.2,
    reloader_type="stat",
)
"""
)


@pytest.fixture
def store(tmp_path):
    engine = create_db_engine(f"sqlite:///{(tmp_path / 'worker.db').as_posix()}")
    value = NiftyStore(engine)
    value.initialize()
    value.ensure_user(USER)
    yield value
    engine.dispose()


def turn(store, enabled):
    """Save Discord on or off, verified, so no worker has a reason to ask Discord."""
    current = store.discord_configuration(USER)
    now = datetime.now(UTC)
    saved = store.save_discord_configuration(
        USER,
        current["revision"] if current else 0,
        configuration(enabled=enabled),
        None if current else TOKEN,
        now,
    )
    store.verify_discord_configuration(
        USER, saved["revision"], {"ready": True, "errors": [], "bot_id": APP}, now
    )


def waiting_email(store, **values):
    """A critical alert that Discord refused: its email is queued. Returns its id."""
    now = datetime.now(UTC)
    with store.sessions.begin() as db:
        row = NiftyNotificationDelivery(
            user_id=USER,
            event_id=900,
            destination="email_fallback",
            envelope={"schema_version": 1, "severity": "CRITICAL", "code": "STALE_DATA"},
            **{"status": "PENDING", "attempts": 0, "next_at": now, **values},
            created_at=now,
            updated_at=now,
        )
        db.add(row)
        db.flush()
        return row.id


def change(store, delivery_id, **values):
    with store.sessions.begin() as db:
        db.query(NiftyNotificationDelivery).filter_by(id=delivery_id).update(values)


def delivery(store):
    (row,) = store.notifications(USER)
    return row["status"], row["attempts"]


def until(condition, seconds=40):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        found = condition()
        if found:
            return found
        time.sleep(0.1)
    raise AssertionError("nothing happened in time")


def health(store):
    return store.notification_worker_health(USER, datetime.now(UTC))


def environment(tmp_path, **extra):
    closed = "http://127.0.0.1:9"
    # A proxy set in lower case would win over the closed one.
    inherited = {k: v for k, v in os.environ.items() if not k.lower().endswith("_proxy")}
    return {
        **inherited,
        "DATABASE_URL": f"sqlite:///{(tmp_path / 'worker.db').as_posix()}",
        "LOG_DIR": str(tmp_path / "log"),
        "HTTP_PROXY": closed,
        "HTTPS_PROXY": closed,
        "ALL_PROXY": closed,
        "NO_PROXY": "127.0.0.1,localhost",
        **extra,
    }


@pytest.fixture
def processes(tmp_path):
    """Start real processes, and leave none of them or their children behind."""
    started = []

    def start(*arguments, cwd=ROOT, **extra):
        with open(tmp_path / f"process-{len(started)}.log", "wb") as log:
            process = subprocess.Popen(
                [sys.executable, *arguments],
                cwd=cwd,
                env=environment(tmp_path, **extra),
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if WINDOWS else 0,
            )
        started.append(process)
        return process

    yield start
    for process in started:
        family = []
        if process.poll() is None:
            family = psutil.Process(process.pid).children(recursive=True)
            process.kill()
        process.wait(10)
        for child in family:
            if child.is_running():
                child.kill()


def workers_of(process):
    """The notification workers below a process OpenAlgo runs in."""
    try:
        family = psutil.Process(process.pid).children(recursive=True)
    except psutil.NoSuchProcess:
        return []
    found = []
    for child in family:
        try:
            if MODULE in child.cmdline():
                found.append(child)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return found


def ended(children):
    return not any(c.is_running() and c.status() != psutil.STATUS_ZOMBIE for c in children)


def ctrl_c(process):
    """What the console sends; a Windows process group can only be sent Ctrl+Break."""
    process.send_signal(signal.CTRL_BREAK_EVENT if WINDOWS else signal.SIGINT)


# --- one pass of the supervisor, with stand-in processes -----------------------


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def supervisor(store, monkeypatch):
    monkeypatch.setattr(notification_process, "COMMAND", WAITS)
    value = WorkerSupervisor(store, clock=Clock())
    yield value
    value.stop()


def proc(supervisor):
    child = supervisor.children.get(USER)
    return child and child.proc


def test_no_worker_without_saved_and_enabled_settings(store, supervisor):
    supervisor.reconcile()
    assert proc(supervisor) is None
    turn(store, False)
    supervisor.reconcile()
    assert proc(supervisor) is None


def test_turning_discord_on_starts_one_worker_and_turning_it_off_stops_it(store, supervisor):
    turn(store, True)
    supervisor.reconcile()
    started = proc(supervisor)
    supervisor.reconcile()
    assert proc(supervisor) is started and started.poll() is None
    turn(store, False)
    supervisor.reconcile()
    until(lambda: started.poll() is not None)
    supervisor.reconcile()
    assert proc(supervisor) is None
    turn(store, True)
    supervisor.reconcile()
    assert proc(supervisor) not in (None, started)


def test_turning_discord_off_keeps_the_worker_until_the_critical_emails_are_done(store, supervisor):
    """One worker through every retry: it is neither stopped nor started meanwhile."""
    turn(store, True)
    supervisor.reconcile()
    started = proc(supervisor)
    email = waiting_email(store)
    turn(store, False)
    now = datetime.now(UTC)
    for state in (
        {"status": "PENDING"},
        {"status": "DISPATCHING", "claimed_until": now + timedelta(seconds=60)},
        {"status": "RETRY", "next_at": now + timedelta(hours=1)},
        {"status": "DISPATCHING", "claimed_until": now - timedelta(seconds=60)},
    ):
        change(store, email, **state)
        for _ in range(3):
            supervisor.clock.now += 20
            supervisor.reconcile()
            assert proc(supervisor) is started and started.poll() is None
    change(store, email, status="DELIVERED")
    supervisor.reconcile()
    until(lambda: started.poll() is not None)
    for _ in range(3):
        supervisor.clock.now += 20
        supervisor.reconcile()
        assert proc(supervisor) is None


@pytest.mark.parametrize("status", ["DELIVERED", "AMBIGUOUS", "DEAD"])
def test_a_finished_email_starts_no_worker_while_discord_is_off(store, supervisor, status):
    turn(store, False)
    waiting_email(store, status=status)
    supervisor.reconcile()
    assert proc(supervisor) is None


def test_openalgo_started_with_discord_off_and_a_waiting_email_starts_one(store, supervisor):
    turn(store, False)
    waiting_email(store, status="RETRY", next_at=datetime.now(UTC) + timedelta(hours=1))
    supervisor.reconcile()
    assert proc(supervisor) is not None


def test_a_worker_started_by_hand_sends_the_waiting_emails_alone(store, supervisor):
    turn(store, False)
    waiting_email(store)
    store.heartbeat_notification_worker(USER, "manual", datetime.now(UTC))
    supervisor.reconcile()
    assert proc(supervisor) is None


def test_a_worker_that_ignores_the_request_is_killed_after_the_limit(
    store, supervisor, monkeypatch
):
    monkeypatch.setattr(
        notification_process, "COMMAND", [sys.executable, "-c", "import time; time.sleep(600)"]
    )
    turn(store, True)
    supervisor.reconcile()
    started = proc(supervisor)
    turn(store, False)
    supervisor.reconcile()
    time.sleep(0.5)
    assert started.poll() is None
    supervisor.clock.now += notification_process.STOP_SECONDS
    supervisor.reconcile()
    until(lambda: started.poll() is not None)


def test_a_crash_is_recorded_and_restarted_with_growing_delays(
    store, supervisor, monkeypatch, caplog
):
    monkeypatch.setattr(notification_process, "COMMAND", CRASHES)
    turn(store, True)
    clock, waits = supervisor.clock, []
    for _ in range(len(RESTART_DELAYS) + 1):
        supervisor.reconcile()
        started = proc(supervisor)
        until(lambda: started.poll() is not None)  # noqa: B023 - read in the same turn
        supervisor.reconcile()
        assert proc(supervisor) is None
        begun = clock.now
        while proc(supervisor) is None:
            clock.now += 1
            supervisor.reconcile()
        waits.append(clock.now - begun)
    assert waits == sorted(waits) and waits[-1] == waits[-2] == 300
    assert waits[0] < 10
    assert "exit code 3" in caplog.text and TOKEN not in caplog.text


def test_a_long_run_forgets_the_earlier_crashes(store, supervisor, monkeypatch):
    turn(store, True)
    supervisor.reconcile()
    child = supervisor.children[USER]
    child.failures = 4
    supervisor.clock.now += 301
    child.proc.kill()
    until(lambda: child.proc.poll() is not None)
    supervisor.reconcile()
    assert child.failures == 1


def test_no_second_worker_is_started_while_another_holds_the_lease(store, supervisor):
    turn(store, True)
    store.heartbeat_notification_worker(USER, "manual", datetime.now(UTC))
    supervisor.reconcile()
    assert proc(supervisor) is None
    store.heartbeat_notification_worker(USER, "manual", datetime.now(UTC), "STOPPED")
    supervisor.reconcile()
    assert proc(supervisor) is not None


def test_a_worker_that_cannot_be_launched_is_tried_again_later(
    store, supervisor, monkeypatch, caplog
):
    monkeypatch.setattr(notification_process, "COMMAND", [str(ROOT / "no-such-python")])
    turn(store, True)
    supervisor.reconcile()
    assert proc(supervisor) is None
    assert supervisor.children[USER].failures == 1
    assert caplog.records and TOKEN not in caplog.text


def test_startup_goes_on_when_the_worker_cannot_start(monkeypatch, caplog):
    def refuse(*_args, **_kwargs):
        raise RuntimeError(TOKEN)

    monkeypatch.delenv(SETTING, raising=False)
    monkeypatch.setattr(notification_process.threading, "Thread", refuse)
    start_notification_worker(SimpleNamespace(extensions={"nifty_algo_store": object()}))
    start_notification_worker(SimpleNamespace(extensions={}))
    assert TOKEN not in caplog.text


def test_an_unreadable_database_neither_ends_the_watch_nor_stops_the_worker(
    store, supervisor, monkeypatch, caplog
):
    turn(store, True)
    supervisor.reconcile()
    passes = []

    def broken(_now):
        passes.append(True)
        if len(passes) == 3:
            supervisor.stopping = True
        raise OSError(TOKEN)

    monkeypatch.setattr(store, "notification_worker_targets", broken)
    monkeypatch.setattr(notification_process, "POLL_SECONDS", 0)
    supervisor.run()
    assert len(passes) == 3 and proc(supervisor).poll() is None
    assert [r.levelno for r in caplog.records].count(logging.ERROR) == 1
    assert TOKEN not in caplog.text


@pytest.mark.parametrize("value,on", [(None, True), ("TRUE", True), ("'FALSE'", False)])
def test_the_setting_turns_automatic_start_off(monkeypatch, value, on):
    if value is None:
        monkeypatch.delenv(SETTING, raising=False)
    else:
        monkeypatch.setenv(SETTING, value)
    assert notification_process.autostart_enabled() is on


def test_the_reloader_parent_starts_nothing(store, monkeypatch):
    monkeypatch.delenv(SETTING, raising=False)
    monkeypatch.setenv("FLASK_DEBUG", "True")
    monkeypatch.delenv("WERKZEUG_RUN_MAIN", raising=False)
    app = SimpleNamespace(extensions={"nifty_algo_store": store})
    start_notification_worker(app)
    assert notification_process.EXTENSION not in app.extensions


def test_the_reason_a_worker_is_not_running(store, supervisor, monkeypatch):
    monkeypatch.delenv(SETTING, raising=False)

    def reason(with_supervisor=supervisor):
        return worker_reason(
            with_supervisor, USER, store.discord_configuration(USER), health(store)
        )

    assert reason() == "NOT_CONFIGURED"
    turn(store, False)
    assert reason() == "DISCORD_OFF"
    email = waiting_email(store)
    assert reason() == "STARTING"
    store.heartbeat_notification_worker(USER, "other", datetime.now(UTC))
    assert reason() == "EMAILS_ONLY"
    change(store, email, status="DELIVERED")
    assert reason() is None
    change(store, email, status="RETRY")
    turn(store, True)
    assert reason() is None
    change(store, email, status="DELIVERED")
    store.heartbeat_notification_worker(USER, "other", datetime.now(UTC), "STOPPED")
    assert reason() == "STARTING"
    supervisor.reconcile()
    assert reason() == "STARTING"
    supervisor.clock.now += 120
    assert reason() == "NOT_RESPONDING"
    supervisor.children[USER].proc.kill()
    until(lambda: proc(supervisor).poll() is not None)
    supervisor.reconcile()
    assert reason() == "RESTARTING"
    assert reason(None) == "COULD_NOT_START"
    monkeypatch.setenv(SETTING, "FALSE")
    assert reason(None) == "AUTOMATIC_START_OFF"
    store.heartbeat_notification_worker(USER, "manual", datetime.now(UTC), "ERROR")
    assert reason(None) == "LAST_CYCLE_FAILED"
    store.heartbeat_notification_worker(USER, "manual", datetime.now(UTC))
    assert reason(None) is None


def test_the_page_is_told_the_reason(store, client):
    login(client)
    worker = client.get("/api/nifty-algo/discord").json["data"]["health"]["worker"]
    assert worker["reason"] == "NOT_CONFIGURED" and not worker["operational"]


def test_the_page_is_told_when_only_emails_are_sent(store, client):
    turn(store, False)
    waiting_email(store)
    store.heartbeat_notification_worker(USER, "manual", datetime.now(UTC))
    login(client)
    worker = client.get("/api/nifty-algo/discord").json["data"]["health"]["worker"]
    assert worker["operational"] and worker["reason"] == "EMAILS_ONLY"


# --- real OpenAlgo-side and worker processes -----------------------------------


def openalgo(processes, **extra):
    return processes("-c", OPENALGO, **extra)


def test_worker_starts_with_openalgo_and_ctrl_c_stops_both(store, processes, tmp_path):
    turn(store, True)
    app = openalgo(processes)
    until(lambda: health(store)["operational"])
    assert health(store)["started_by"] == "OPENALGO"
    children = workers_of(app)
    assert children
    for child in children:
        assert TOKEN not in " ".join(child.cmdline())
    ctrl_c(app)
    app.wait(20)
    until(lambda: ended(children), 5)
    assert health(store)["status"] == "STOPPED"
    written = b"".join(path.read_bytes() for path in tmp_path.rglob("*.log*"))
    assert TOKEN.encode() not in written


def test_the_worker_leaves_the_daily_log_file_to_openalgo(store, monkeypatch, tmp_path):
    """Windows cannot rename a file that a second process holds open, so OpenAlgo could
    not start a new daily log and would write no more to it."""
    logs = tmp_path / "log"
    for name, value in environment(tmp_path, LOG_TO_FILE="True").items():
        monkeypatch.setenv(name, value)
    turn(store, True)
    supervisor = WorkerSupervisor(store)
    try:
        supervisor.reconcile()
        until(lambda: health(store)["operational"])
        assert (logs / "errors.jsonl").exists()
        assert list(logs.glob("openalgo_*.log*")) == []
    finally:
        supervisor.stop()


def test_one_cycle_by_hand_finishes_the_permission_check(store, processes, tmp_path):
    """Its Discord is unreachable here, which is an answer the page can show."""
    store.save_discord_configuration(USER, 0, configuration(), TOKEN, datetime.now(UTC))
    assert processes("-m", MODULE, "--user", USER, "--once").wait(60) == 0
    assert store.discord_configuration(USER)["check"] == "UNREACHABLE"


def test_turning_discord_on_and_off_while_openalgo_runs(store, processes):
    app = openalgo(processes)
    time.sleep(3)
    assert workers_of(app) == []
    turn(store, True)
    until(lambda: health(store)["operational"])
    children = workers_of(app)
    turn(store, False)
    until(lambda: health(store)["status"] == "STOPPED")
    until(lambda: ended(children), 5)
    assert app.poll() is None


class MailServer(socketserver.ThreadingTCPServer):
    """Accepts any mail on a local port."""

    allow_reuse_address = daemon_threads = True

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            def say(text):
                self.wfile.write(text.encode() + b"\r\n")

            say("220 ready")
            for line in self.rfile:
                command = line.split(b" ")[0].strip().upper()
                if command == b"EHLO":
                    say("250-local")
                    say("250 AUTH PLAIN")
                elif command == b"AUTH":
                    say("235 accepted")
                elif command == b"DATA":
                    say("354 go on")
                    body = b"".join(iter(self.rfile.readline, b".\r\n"))
                    self.server.received.append(body.decode())
                    say("250 accepted")
                elif command == b"QUIT":
                    say("221 bye")
                    return
                else:
                    say("250 ok")

    def __init__(self):
        super().__init__(("127.0.0.1", 0), self.Handler)
        self.received = []


MAIL_SETUP = f"""
from database import settings_db, user_db
settings_db.init_db()
user_db.init_db()
user_db.add_user({USER!r}, "trader@example.com", "Test-only-1!", is_admin=True)
"""
MAIL_SETTINGS = """
import sys
from database.settings_db import set_smtp_settings
set_smtp_settings(
    "127.0.0.1", int(sys.argv[1]), "test-only", "test-only-password", False, "bot@example.com"
)
"""


def test_waiting_emails_are_sent_after_a_restart_with_discord_off(store, processes, tmp_path):
    """The real worker and its real mail path, against a mail server on this computer."""
    # Python's mail library looks up this computer's own name before it sends. Some
    # macOS computers need over half a minute for that, and the worker waits as long.
    begun = time.monotonic()
    socket.getfqdn()
    lookup = time.monotonic() - begun
    if lookup > 5:
        warnings.warn(f"Looking up this computer's own name took {lookup:.0f} s", stacklevel=1)
    assert processes("-c", MAIL_SETUP).wait(60) == 0
    turn(store, False)
    email = waiting_email(store)
    first = openalgo(processes)
    until(lambda: delivery(store) == ("RETRY", 1))  # No mail settings are saved yet.
    children = workers_of(first)
    time.sleep(5)
    assert children and workers_of(first) == children and not ended(children)
    ctrl_c(first)
    first.wait(20)
    until(lambda: ended(children), 5)
    with MailServer() as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        assert processes("-c", MAIL_SETTINGS, str(server.server_address[1])).wait(60) == 0
        change(store, email, next_at=datetime.now(UTC))
        second = openalgo(processes)
        try:
            until(lambda: delivery(store) == ("DELIVERED", 2), 55)
        except AssertionError:
            print(f"Name lookup {lookup:.0f} s, delivery {delivery(store)}, {server.received}")
            print(max(tmp_path.glob("process-*.log")).read_text(errors="replace")[-3000:])
            raise
        until(lambda: health(store)["status"] == "STOPPED")
        until(lambda: workers_of(second) == [], 10)
        time.sleep(5)
        assert second.poll() is None and workers_of(second) == []
        server.shutdown()
    (message,) = server.received
    assert "trader@example.com" in message and "STALE_DATA" in message


def test_automatic_start_turned_off_starts_nothing(store, processes):
    turn(store, True)
    app = openalgo(processes, **{SETTING: "FALSE"})
    time.sleep(6)
    assert app.poll() is None and workers_of(app) == []
    assert health(store)["status"] == "NOT_STARTED"


def test_the_worker_ends_by_itself_when_openalgo_is_killed(store, processes):
    turn(store, True)
    app = openalgo(processes)
    until(lambda: health(store)["operational"])
    children = workers_of(app)
    app.kill()
    app.wait(10)
    until(lambda: ended(children), 15)
    assert health(store)["status"] == "STOPPED"


def test_a_worker_started_by_hand_is_left_alone(store, processes):
    """Shutdown, disabling Discord and a restart all leave it running and sending."""
    turn(store, True)
    manual = processes("-m", MODULE, "--user", USER)
    until(lambda: health(store)["operational"])
    for _ in range(2):
        app = openalgo(processes)
        time.sleep(5)
        assert workers_of(app) == []
        assert health(store)["started_by"] == "SEPARATELY"
        turn(store, False)
        time.sleep(3)
        assert manual.poll() is None
        turn(store, True)
        ctrl_c(app)
        app.wait(20)
        time.sleep(2)
        assert manual.poll() is None and health(store)["operational"]


def test_a_reload_replaces_the_one_worker(store, processes, tmp_path):
    turn(store, True)
    script, watched = tmp_path / "reloaded.py", tmp_path / "watched.txt"
    script.write_text(RELOADED, encoding="utf-8")
    watched.write_text("1", encoding="utf-8")
    python_path = os.pathsep.join(filter(None, (str(ROOT), os.environ.get("PYTHONPATH"))))
    app = processes(str(script), FLASK_DEBUG="True", WATCHED=str(watched), PYTHONPATH=python_path)
    until(lambda: health(store)["operational"])
    before = workers_of(app)
    assert before
    server = before[0].ppid()
    time.sleep(1)
    watched.write_text("2", encoding="utf-8")
    os.utime(watched, (time.time() + 5,) * 2)
    until(lambda: ended(before), 15)
    until(lambda: workers_of(app) and health(store)["operational"])
    after = workers_of(app)
    assert len(after) == len(before) and after[0].ppid() != server
    family = psutil.Process(app.pid).children(recursive=True)
    app.kill()
    # A killed reloader can leave the serving process behind, with or without a worker.
    for process in family:
        if process not in after:
            with contextlib.suppress(psutil.NoSuchProcess):
                process.kill()
    until(lambda: ended(after), 15)


def test_two_openalgo_processes_share_one_sender(store, processes):
    """One ends without touching the other's worker; the last one takes over."""
    turn(store, True)
    first = openalgo(processes)
    until(lambda: health(store)["operational"])
    active = workers_of(first)
    second = openalgo(processes)
    time.sleep(5)
    assert workers_of(second) == []
    ctrl_c(second)
    second.wait(20)
    assert not ended(active) and health(store)["operational"]
    third = openalgo(processes)
    time.sleep(3)
    first.kill()
    first.wait(10)
    until(lambda: ended(active), 15)
    until(lambda: workers_of(third) and health(store)["operational"])


# --- the real application --------------------------------------------------------


def free_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


PREPARE = f"""
import sys
from dotenv import load_dotenv
from utils.env_check import create_env_from_sample
ports = sys.argv[1:4]
create_env_from_sample(".env", ".sample.env")
text = open(".env", encoding="utf-8").read()
for name, port in zip(("FLASK_PORT", "WEBSOCKET_PORT", "ZMQ_PORT"), ports):
    lines = [line for line in text.splitlines() if not line.startswith(name + " ")]
    text = "\\n".join([*lines, f"{{name}} = '{{port}}'", ""])
open(".env", "w", encoding="utf-8").write(text)
load_dotenv()
from datetime import UTC, datetime
from database.engine_factory import create_db_engine
from database.nifty_algo_db import NiftyStore
import os
store = NiftyStore(create_db_engine(os.environ["DATABASE_URL"]))
store.initialize()
store.ensure_user({USER!r})
now = datetime.now(UTC)
saved = store.save_discord_configuration({USER!r}, 0, {configuration()!r}, {TOKEN!r}, now)
ready = {{"ready": True, "errors": [], "bot_id": {APP!r}}}
store.verify_discord_configuration({USER!r}, saved["revision"], ready, now)
"""


def test_the_real_app_starts_the_worker_and_ctrl_c_stops_both(processes, tmp_path):
    """`python app.py` in a copy of the project, with an .env and database of its own."""
    project = tmp_path / "openalgo"
    names = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT,
        check=True,
        stdout=subprocess.PIPE,
    ).stdout.decode()
    for name in filter(None, names.split("\0")):
        source = ROOT / name
        if name.split("/")[0] in ("frontend", "docs", "test") or not source.is_file():
            continue
        (project / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, project / name)
    port, *others = free_port(), free_port(), free_port()
    environ = environment(tmp_path)
    # What conftest set for the suite; this copy reads its own .env instead.
    for name in list(environ):
        if name.endswith("DATABASE_URL") or name in ("API_KEY_PEPPER", "APP_KEY", "LOG_DIR"):
            del environ[name]
    subprocess.run(
        [sys.executable, "-c", PREPARE, *map(str, (port, *others))],
        cwd=project,
        env=environ,
        check=True,
        timeout=60,
    )
    # The development server starts only from a terminal. Windows counts NUL as one.
    terminal = () if WINDOWS else os.openpty()
    with open(tmp_path / "app.log", "wb") as log:
        app = subprocess.Popen(
            [sys.executable, "app.py"],
            cwd=project,
            env=environ,
            stdin=terminal[1] if terminal else subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if WINDOWS else 0,
        )
    engine = create_db_engine(f"sqlite:///{(project / 'db' / 'openalgo.db').as_posix()}")
    store = NiftyStore(engine)

    def answers():
        assert app.poll() is None, (tmp_path / "app.log").read_text(errors="replace")[-3000:]
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/auth/check-setup", timeout=5):
                return True
        except urllib.error.HTTPError:
            return True
        except OSError:
            return False

    try:
        until(answers, 90)
        until(lambda: health(store)["operational"])
        assert health(store)["started_by"] == "OPENALGO"
        children = workers_of(app)
        assert children
        ctrl_c(app)
        app.wait(40)
        until(lambda: ended(children), 5)
        assert health(store)["status"] == "STOPPED"
        for path in (project / "log").rglob("*"):
            assert path.is_dir() or TOKEN.encode() not in path.read_bytes()
        assert TOKEN.encode() not in (tmp_path / "app.log").read_bytes()
    finally:
        engine.dispose()
        for end in terminal:
            os.close(end)
        if app.poll() is None:
            app.kill()
            app.wait(10)
