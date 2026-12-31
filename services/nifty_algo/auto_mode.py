"""When Auto mode may act, and what it says about today.

Auto mode presses the same Start and Stop the trader has. It holds no rule of
its own about whether entries are safe: ``NiftyStore.change`` decides that.
"""

from datetime import UTC, datetime

from .calendar import IST, nifty_session
from .config import StrategyConfig
from .session_policy import auto_mode_open, entry_cutoff

#: Refusals that last the day, so the page does not say it is waiting for them.
DAY_LONG = ("KILL_SWITCH", "DAILY_LOCKOUT")


def entry_phase(store, user_id, config, now):
    """OPEN while entries may start; BEFORE or CLOSED around that; else why there is no session."""
    session = nifty_session(user_id, now.astimezone(IST).date(), store=store)
    if session["status"] != "TRADING":
        return session["status"]
    if now >= entry_cutoff(now, config, session["window"][1]):
        return "CLOSED"
    return "OPEN" if now >= auto_mode_open(now) else "BEFORE"


def _day(value):
    return datetime.fromisoformat(value).astimezone(IST).date() if value else None


def auto_mode_status(store, user_id, runner, now=None):
    """Today in one code, with the reason or the time that goes with it.

    ``runner`` is the monitor's reported status. This only describes: the start
    and the stop are decided again under the lock that makes them.
    """

    def says(code, reason=None, at=None):
        return {"code": code, "reason": reason, "at": at}

    now = now or datetime.now(UTC)
    state = store.read(user_id)  # First: a pending version migration turns the switch off.
    auto = store.auto_mode(user_id)
    if not auto["enabled"]:
        return says("OFF", auto["change_reason"])
    if store.trading_mode(user_id)["mode"] != "PAPER":
        return says("NOT_TODAY", "PAPER_MODE_REQUIRED")
    if state["state"] == "RUNNING":
        started = store.events(user_id, kind="start", limit=1)
        return says("STARTED", at=started[0]["created_at"] if started else None)
    if _day(auto["stopped_at"]) == now.astimezone(IST).date():
        return says("STOPPED", at=auto["stopped_at"])
    refusals = store.start_refusals(user_id, now)
    for reason in DAY_LONG:
        if reason in refusals:
            return says("NOT_TODAY", reason)
    try:
        config = StrategyConfig.model_validate(state["configuration"])
    except ValueError:
        return says("WAITING_CHECKS", "CONFIGURATION_INCOMPATIBLE")
    phase = entry_phase(store, user_id, config, now)
    if phase not in ("BEFORE", "OPEN", "CLOSED"):
        return says("NOT_TODAY", phase)
    if blocked := store.auto_mode_block(user_id, now):
        return says("NOT_TODAY", blocked)
    if phase == "BEFORE":
        return says("WAITING_OPEN")
    if phase == "CLOSED":
        return says("NOT_TODAY", "ENTRY_CUTOFF")
    return says("WAITING_CHECKS", _waiting_for(auto, runner, refusals))


def _waiting_for(auto, runner, refusals):
    if not runner.get("operational"):
        return (
            runner["reason"]
            if runner.get("reason") in ("RUNNER_NOT_ATTACHED", "RUNNER_RESTORE_FAILED")
            else "RUNNER_LEASE_LOST"
        )
    lasting = [reason for reason in refusals if reason != "READINESS_EVIDENCE_STALE"]
    # The ledger is only checked by a start, so its refusal comes from the last one.
    lasting += [reason for reason in auto["refusal"] if reason == "RECONCILIATION_BLOCKED"]
    if lasting:
        return lasting[0]
    return runner.get("waiting_for") or "AWAITING_NEXT_COMPLETED_ENTRY_BAR"
