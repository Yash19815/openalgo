"""The NIFTY notification worker under a real gunicorn, with either web server worker.

Linux with gunicorn installed only (the production server); skipped elsewhere.
"""

import importlib.util
import os
import signal
import sys

import psutil
import pytest

from test.test_nifty_algo_notification_process import (
    ROOT,
    ended,
    environment,  # noqa: F401 - used by the processes fixture
    free_port,
    health,
    turn,
    until,
    workers_of,
)
from test.test_nifty_algo_notification_process import processes as processes
from test.test_nifty_algo_notification_process import store as store

HOOKS = ROOT / "install" / "lib" / "gunicorn_hooks.py"

pytestmark = pytest.mark.skipif(
    sys.platform == "win32" or importlib.util.find_spec("gunicorn") is None,
    reason="needs gunicorn on Linux (the production server)",
)

APP = """
import os
from types import SimpleNamespace
from database.engine_factory import create_db_engine
from database.nifty_algo_db import NiftyStore
from services.nifty_algo.notification_process import start_notification_worker

store = NiftyStore(create_db_engine(os.environ["DATABASE_URL"]))
start_notification_worker(SimpleNamespace(extensions={"nifty_algo_store": store}))

def app(environ, start_response):
    start_response("200 OK", [])
    return [b"ok"]
"""


@pytest.fixture(params=["eventlet", "gthread"])
def gunicorn(request, processes, tmp_path):
    if importlib.util.find_spec(request.param) is None and request.param == "eventlet":
        pytest.skip("eventlet is not installed")
    (tmp_path / "small_app.py").write_text(APP, encoding="utf-8")

    def start():
        options = ["-c", str(HOOKS)] if request.param == "gthread" else []
        return processes(
            *("-m", "gunicorn", *options, "--worker-class", request.param, "--workers", "1"),
            *("--bind", f"127.0.0.1:{free_port()}", "--graceful-timeout", "10"),
            "--no-control-socket",  # as the start scripts do: it breaks an eventlet stop
            *("--pythonpath", f"{ROOT},{tmp_path}", "small_app:app"),
        )

    return start


def test_a_graceful_stop_stops_the_worker_too(store, gunicorn):
    turn(store, True)
    server = gunicorn()
    until(lambda: health(store)["operational"])
    children = workers_of(server)
    assert len(children) == 1
    server.send_signal(signal.SIGTERM)
    server.wait(25)
    until(lambda: ended(children), 10)
    assert health(store)["status"] == "STOPPED"


def test_turning_discord_off_stops_the_worker_while_the_server_runs(store, gunicorn):
    turn(store, True)
    server = gunicorn()
    until(lambda: health(store)["operational"])
    children = workers_of(server)
    turn(store, False)
    # Recorded by the worker itself, so it was asked and not just ended.
    until(lambda: health(store)["status"] == "STOPPED", 5)
    until(lambda: ended(children), 5)
    assert server.poll() is None


def test_a_killed_web_process_takes_only_its_own_worker_along(store, gunicorn):
    turn(store, True)
    server, other = gunicorn(), None
    until(lambda: health(store)["operational"])
    (active,) = workers_of(server)
    other = gunicorn()
    web = active.parent()
    assert web.pid != server.pid
    os.kill(web.pid, signal.SIGKILL)
    until(lambda: ended([active]), 15)
    until(lambda: health(store)["operational"])
    senders = [w for s in (server, other) for w in workers_of(s) if w.is_running()]
    assert senders and active not in senders
    assert all(isinstance(w, psutil.Process) for w in senders)
