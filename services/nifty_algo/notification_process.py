"""Runs the NIFTY notification worker as a child process of OpenAlgo.

One thread of its own looks every two seconds at who has Discord turned on, or has
a critical email still to be sent after Discord was turned off. It shares nothing
with the trading scheduler, the thread pools or the protection jobs, and nothing
waits for it.

Only a child this process started is ever stopped, and only through its handle.
Which of several workers sends is decided by the lease in the database, so a
worker started by hand or by another OpenAlgo process is left alone.

The child holds the other end of a pipe on its standard input. Closing the pipe
asks it to stop, on Windows too, where a process cannot be asked with a signal.
The system closes the pipe when OpenAlgo is killed, so no child outlives it.
"""

import atexit
import os
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from utils import stream_registry
from utils.logging import get_logger

from .safe_logging import log_failure

logger = get_logger(__name__)

AUTOSTART_ENV = "NIFTY_DISCORD_WORKER_AUTOSTART"
EXTENSION = "nifty_notification_supervisor"

#: How the worker is started. A list so tests can substitute a stand-in.
COMMAND = [sys.executable, "-m", "services.nifty_algo.notification_worker"]

POLL_SECONDS = 2.0
RESTART_DELAYS = (2, 10, 30, 120, 300)
#: A worker that ran this long was not failing; its next restart is quick again.
STABLE_SECONDS = 300
#: What a worker gets to finish its request and record STOPPED.
STOP_SECONDS = 6
#: A new worker that has not reported after this long is not just starting.
START_SECONDS = 60


def autostart_enabled():
    value = os.environ.get(AUTOSTART_ENV, "").strip().strip("'\"").lower()
    return value not in ("false", "0", "no", "off")


@dataclass
class Child:
    proc: subprocess.Popen | None = None
    started_at: float = 0.0
    failures: int = 0
    retry_at: float = 0.0
    kill_at: float | None = None


class WorkerSupervisor:
    def __init__(self, store, clock=time.monotonic):
        self.store, self.clock = store, clock
        self.children = {}
        self.stopping = False

    def run(self):
        failing = False
        # A server that is draining told its whole group to stop, this worker included.
        while not (self.stopping or stream_registry.should_stop()):
            try:
                self.reconcile()
                failing = False
            except Exception as error:
                # Once, not every two seconds; a running worker goes on meanwhile.
                if not failing:
                    log_failure(logger, "NIFTY message service supervision", error)
                failing = True
            time.sleep(POLL_SECONDS)

    def reconcile(self):
        """One look: start, restart or stop this process's own children as needed."""
        targets = self.store.notification_worker_targets(datetime.now(UTC))
        for user in {*targets, *self.children}:
            child = self.children.setdefault(user, Child())
            if child.proc is not None:
                self._watch(child, user in targets)
            elif user not in targets:
                del self.children[user]
            elif not targets[user] and self.clock() >= child.retry_at:
                # Nobody holds the lease. Two processes that start one at the same
                # moment still have one sender: the other worker waits for the lease.
                self._launch(user, child)

    def _watch(self, child, wanted):
        code = child.proc.poll()
        if code is None:
            if child.kill_at is not None:
                if self.clock() >= child.kill_at:
                    child.proc.kill()
            elif not wanted:
                _ask_to_stop(child.proc)
                child.kill_at = self.clock() + STOP_SECONDS
            return
        _ask_to_stop(child.proc)  # Nobody reads it any more: release our end.
        child.proc = None
        if child.kill_at is not None:
            child.kill_at, child.failures, child.retry_at = None, 0, 0.0
            return
        if self.clock() - child.started_at >= STABLE_SECONDS:
            child.failures = 0
        self._failed(child, f"stopped unexpectedly (exit code {code})")

    def _launch(self, user, child):
        windows = sys.platform == "win32"
        child.started_at = self.clock()
        try:
            child.proc = subprocess.Popen(
                [*COMMAND, f"--user={user}", "--with-openalgo"],
                cwd=Path(__file__).resolve().parents[2],
                # The daily log file stays OpenAlgo's alone: Windows cannot rename it
                # at midnight while a second process holds it open. Errors still go to
                # errors.jsonl.
                env={**os.environ, "LOG_TO_FILE": "False"},
                stdin=subprocess.PIPE,
                # Without a console window of its own it has nowhere to print on Windows.
                stdout=subprocess.DEVNULL if windows else None,
                stderr=subprocess.DEVNULL if windows else None,
                creationflags=subprocess.CREATE_NO_WINDOW if windows else 0,
            )
        except Exception as error:
            log_failure(logger, "NIFTY message service start", error)
            self._failed(child, "could not be started")
            return
        if self.stopping:
            _ask_to_stop(child.proc)

    def _failed(self, child, what):
        child.failures += 1
        delay = RESTART_DELAYS[min(child.failures, len(RESTART_DELAYS)) - 1]
        child.retry_at = self.clock() + delay
        logger.error(
            f"The NIFTY message service {what}. Discord messages wait; OpenAlgo "
            f"starts it again in {delay} seconds or more."
        )

    def stop(self):
        """Ask every own child to stop, and end the ones that do not in time."""
        from websocket_proxy.app_integration import _wait_for_exit

        self.stopping = True
        # The watching thread may drop a handle meanwhile, so each is read once.
        handles = [child.proc for child in list(self.children.values())]
        running = [proc for proc in handles if proc is not None]
        for proc in running:
            _ask_to_stop(proc)
        deadline = time.monotonic() + STOP_SECONDS
        for proc in running:
            if not _wait_for_exit(proc, max(0.0, deadline - time.monotonic())):
                logger.warning("The NIFTY message service did not stop in time and was ended")
                proc.kill()
                _wait_for_exit(proc, 2)


def _ask_to_stop(proc):
    try:
        proc.stdin.close()
    except OSError:
        pass


def start_notification_worker(app):
    """Watch the saved Discord settings from now on. Returns at once and never raises."""
    from websocket_proxy.app_integration import should_start_websocket

    try:
        # The Flask reloader's parent process only watches files.
        if not autostart_enabled() or not should_start_websocket():
            return
        supervisor = WorkerSupervisor(app.extensions["nifty_algo_store"])
        thread = threading.Thread(
            target=supervisor.run, name="nifty-notification-supervisor", daemon=True
        )
        thread.start()
        app.extensions[EXTENSION] = supervisor

        from utils.shutdown import register_shutdown_hook

        register_shutdown_hook(
            supervisor.stop, name="nifty-notification-worker", budget_s=STOP_SECONDS + 3
        )
        # The default web server ends without the shutdown hooks.
        atexit.register(supervisor.stop)
    except Exception as error:
        log_failure(logger, "NIFTY message service start", error)


def worker_reason(supervisor, user_id, settings, health):
    """Why no worker is sending to Discord for ``user_id``; None while one is."""
    emails_only = (
        settings is not None
        and not settings["configuration"]["enabled"]
        and health["emails_waiting"]
    )
    if health["operational"]:
        return "EMAILS_ONLY" if emails_only else None
    if settings is None:
        return "NOT_CONFIGURED"
    if not settings["configuration"]["enabled"] and not emails_only:
        return "DISCORD_OFF"
    if health.get("heartbeat_current"):
        return "LAST_CYCLE_FAILED"
    if not autostart_enabled():
        return "AUTOMATIC_START_OFF"
    if supervisor is None:
        return "COULD_NOT_START"
    child = supervisor.children.get(user_id)
    if child is None or (child.proc is None and not child.failures):
        return "STARTING"
    if child.proc is None:
        return "RESTARTING"
    started = supervisor.clock() - child.started_at
    return "STARTING" if started < START_SECONDS else "NOT_RESPONDING"
