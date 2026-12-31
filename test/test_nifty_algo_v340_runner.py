"""Scheduled PCR in the runner, the API, recordings, replay and research."""

import threading
from datetime import timedelta
from unittest.mock import Mock

import pytest
from flask import Flask

import services.nifty_algo.assessment as assessment
from blueprints.nifty_algo import nifty_algo_bp
from database.nifty_algo_db import NiftyPosition, NiftyState
from services.nifty_algo import execution_replay as replay
from services.nifty_algo import research
from services.nifty_algo.config import StrategyConfig
from services.nifty_algo.models import PCR
from services.nifty_algo.pcr_schedule import ScheduledPCR
from services.nifty_algo.runner import NiftyRunner, attach_runner, restore_runners
from test import test_nifty_algo_v340_pcr as pcr_tests
from test.nifty_v340_fixtures import SIGNAL_AT, TOKEN, signal_bars
from test.test_nifty_algo_execution_completion import confirmed_frame, splits, tape
from test.test_nifty_algo_paper_executor import NOW, USER, instrument
from test.test_nifty_algo_pipeline import minute_rows
from test.test_nifty_algo_v340_pcr import CONFIG, build, ist, readings

# The same fixtures, without importing names that every test argument would shadow.
feature_store, store = pcr_tests.feature_store, pcr_tests.store


def runner_at(store, at, **changes):
    schedule, clock, quotes = build(store, at, **changes)
    executor = Mock()
    executor.reconcile.return_value = {"reasons": []}
    executor.process.return_value = []
    runner = NiftyRunner(
        store, USER, native=schedule.native, executor=executor, clock=clock, publish=Mock()
    )
    runner.pcr.quotes, runner.pcr.auth = schedule.quotes, schedule.auth
    return runner, clock, quotes


def history(monkeypatch, runner):
    """The native history call and websocket feed, replaced by fixtures."""
    monkeypatch.setattr(runner, "_native_feed", lambda config, now: "key")
    monkeypatch.setattr(
        assessment,
        "_history",
        lambda **k: (True, {"status": "success", "data": minute_rows()}, 200),
    )


def pcr_state(decision):
    return next(c["state"] for c in decision["checks"] if c["rule"] == "R-PCR")


def attached(store, scheduler):
    app = Flask(__name__)
    app.extensions["nifty_algo_store"] = store
    return app, attach_runner(app, scheduler, USER)


# Scheduler ------------------------------------------------------------------


def test_the_reading_runs_in_its_own_single_job(store, monkeypatch):
    from flask import has_app_context

    seen = []
    monkeypatch.setattr(NiftyRunner, "refresh_pcr", lambda self: seen.append(has_app_context()))
    scheduler = Mock()
    attached(store, scheduler)
    jobs = {c.kwargs["id"].rsplit(":", 1)[1]: c for c in scheduler.add_job.call_args_list}
    assert set(jobs) == {"protect", "entries", "reports", "capture", "pcr"}
    job = jobs["pcr"]
    assert job.kwargs["seconds"] == 5
    assert job.kwargs["max_instances"] == 1 and job.kwargs["coalesce"]
    job.args[0]()
    assert seen == [True]


def test_a_failed_attachment_removes_every_job_registered_before_it(store):
    scheduler = Mock()
    scheduler.add_job.side_effect = [None] * 4 + [RuntimeError("scheduler unavailable")]
    with pytest.raises(RuntimeError):
        attached(store, scheduler)
    assert [c.args[0].rsplit(":", 1)[1] for c in scheduler.remove_job.call_args_list] == [
        "capture",
        "reports",
        "entries",
        "protect",
    ]


def test_shutdown_removes_the_reading_job(store, monkeypatch):
    import utils.shutdown as shutdown

    app = Flask(__name__)
    app.extensions["nifty_algo_store"] = store
    hook, scheduler = Mock(), Mock()
    monkeypatch.setattr(shutdown, "register_shutdown_hook", hook)
    restore_runners(app, scheduler)
    hook.call_args.args[0]()
    assert any(c.args[0].endswith(":pcr") for c in scheduler.remove_job.call_args_list)


def test_a_slow_reading_never_delays_protection_or_entries(store, monkeypatch):
    runner, clock, quotes = runner_at(store, ist(10, 30))
    history(monkeypatch, runner)
    entered, release = threading.Event(), threading.Event()

    def slow(results):
        entered.set()
        assert release.wait(20)
        return results

    quotes.edit = slow
    fetch = threading.Thread(target=runner.refresh_pcr)
    fetch.start()
    done = []

    def others():
        runner.protect(clock.at)
        done.append("protect")
        done.append(runner.evaluate(clock.at))

    worker = threading.Thread(target=others)
    try:
        assert entered.wait(10)
        worker.start()
        worker.join(15)
        assert not worker.is_alive() and fetch.is_alive()
        assert done[0] == "protect" and pcr_state(done[1]) == "UNAVAILABLE"
        runner.executor.monitor_exits.assert_called()
    finally:
        release.set()
        fetch.join(10)
    assert len(readings(store)) == 1


# Runner ---------------------------------------------------------------------


def test_an_entry_assessment_uses_the_stored_reading_and_not_the_websocket(store, monkeypatch):
    runner, clock, quotes = runner_at(store, ist(10, 20))
    history(monkeypatch, runner)
    runner.native.get_pcr = Mock(side_effect=AssertionError("websocket PCR used"))
    runner.refresh_pcr()
    clock.at = ist(10, 30)
    decision = runner.evaluate(clock.at)
    assert pcr_state(decision) != "UNAVAILABLE" and decision["pcr"]["value"] == 1.5
    assert decision["pcr_readiness"]["slot"] == "2026-11-19T10:20:00+05:30"
    assert len(quotes.calls) == 1


def held_legacy(store):
    config = StrategyConfig(strategy_version="3.3.0")
    store.ensure_user(USER)
    with store.sessions.begin() as db:
        row = db.get(NiftyState, USER)
        row.configuration, row.configuration_id = config.model_dump(mode="json"), config.version_id
        db.add(
            NiftyPosition(
                user_id=USER,
                token="held",
                symbol="HELD",
                instrument=instrument().model_dump(mode="json"),
                quantity=25,
                entry_price=100,
                entry_order_id="entry",
                highest=100,
                opened_at=NOW - timedelta(minutes=5),
            )
        )
    return config


def test_a_held_3_3_0_position_keeps_the_websocket_pcr_and_starts_no_reading(store, monkeypatch):
    config = held_legacy(store)
    runner, clock, quotes = runner_at(store, NOW)
    history(monkeypatch, runner)
    websocket = PCR(value=2, kind="OI", scope="W", source_time=NOW, coverage=1, verified=True)
    runner.native.get_pcr = Mock(return_value={"pcr": websocket, "reason": None})
    assert runner.refresh_pcr() is None and quotes.calls == []
    decision = runner.evaluate(NOW)
    assert decision["config_id"] == config.version_id
    assert decision["pcr"]["value"] == 2 and "slot" not in decision["pcr"]
    assert not runner.ready  # A legacy version protects but never enters.


def test_a_closed_or_superseded_runner_starts_no_reading(store):
    runner, _, quotes = runner_at(store, ist(10, 30))
    other, _, _ = runner_at(store, ist(10, 30))
    assert other._lease(ist(10, 30))
    assert runner.refresh_pcr() is None
    other.close()
    runner.close()
    assert runner.refresh_pcr() is None and quotes.calls == []


# API ------------------------------------------------------------------------


@pytest.fixture
def client(store, monkeypatch):
    import utils.session as access

    monkeypatch.setattr(access, "is_session_valid", lambda: True)
    app = Flask(__name__)
    app.secret_key = "offline"
    app.extensions["nifty_algo_store"] = store
    app.register_blueprint(nifty_algo_bp)
    client = app.test_client()
    with client.session_transaction() as session:
        session.update(user=USER, logged_in=True, broker="angel")
    return client


def freeze(monkeypatch, at):
    import blueprints.nifty_algo as blueprint

    class Frozen(blueprint.datetime):
        @classmethod
        def now(cls, tz=None):
            return at.astimezone(tz)

    monkeypatch.setattr(blueprint, "datetime", Frozen)
    monkeypatch.setattr(assessment, "datetime", Frozen)


def test_assess_native_history_reads_the_stored_reading_and_never_fetches(
    store, client, monkeypatch
):
    import database.auth_db as auth
    import services.quotes_service as service

    runner, _, _ = runner_at(store, ist(10, 30))
    runner.refresh_pcr()
    freeze(monkeypatch, ist(10, 31))
    fetch = Mock(side_effect=AssertionError("fetch started"))
    monkeypatch.setattr(service, "get_multiquotes", fetch)
    monkeypatch.setattr(auth, "get_api_key_for_tradingview", lambda user: "key")
    monkeypatch.setattr(assessment, "NativeDataAdapter", lambda **kwargs: runner.native)
    monkeypatch.setattr(
        assessment,
        "_history",
        lambda **k: (True, {"status": "success", "data": minute_rows()}, 200),
    )
    response = client.post("/api/nifty-algo/assessment", json={})
    assert response.status_code == 200, response.json
    assert response.json["data"]["pcr"]["value"] == 1.5
    assert not fetch.called


def test_the_page_reads_the_pcr_state(store, client, monkeypatch):
    freeze(monkeypatch, ist(10, 31))
    before = client.get("/api/nifty-algo/pcr").json["data"]
    assert before["value"] is None and before["reason"] == "PCR_MONITOR_DISCONNECTED"
    runner_at(store, ist(10, 30))[0].refresh_pcr()
    assert client.get("/api/nifty-algo/pcr").json["data"] == {
        "value": 1.5,
        "taken_at": ist(10, 30, 4).isoformat(),
        "next_reading_at": "2026-11-19T10:40:00+05:30",
        "reason": None,
        "strikes": 9,
        "chain_value": 1.5,
    }


# Recording, replay and research ----------------------------------------------


def scheduled(value, slot, completed, strikes="ATM_AND_4_STRIKES_EACH_SIDE"):
    return ScheduledPCR(
        value=value,
        kind="OI",
        scope=f"S:{strikes}",
        source_time=completed,
        slot=slot,
        coverage=1,
        verified=True,
    )


def recorded(pcr, *, available=None):
    frame = confirmed_frame()
    frame["payload"]["pcr"] = pcr.model_dump(mode="json")
    frame["payload"]["pcr_available_at"] = (available or pcr.source_time).isoformat()
    return frame


def replayed(frame, at=NOW):
    parsed = replay.MarketFrame.model_validate(replay.validate_frame(frame["payload"], at))
    return replay.decision_at(parsed, at, CONFIG)


def test_replay_applies_the_scheduled_validity_and_levels():
    pcr = scheduled(1.2, ist(10, 20), ist(10, 21))
    decision = replayed(recorded(pcr))
    assert decision["eligible"], decision["reasons"]
    assert decision["pcr"]["slot"] == "2026-11-19T10:20:00+05:30"
    events = [recorded(pcr), *tape()[1:]]
    document = CONFIG.model_dump(mode="json")
    result = replay.compare(events, document, document, splits())
    assert result["variants"][1]["splits"][0]["performance"]["trades"] == 1
    assert pcr_state(replayed(recorded(scheduled(0.9, ist(10, 20), ist(10, 21))))) == "FAIL"
    # Without a slot the websocket reading of an older recording is not usable.
    plain = PCR(value=2, kind="OI", scope="S", source_time=NOW, coverage=1, verified=True)
    assert pcr_state(replayed(recorded(plain))) == "UNAVAILABLE"


def test_replay_refuses_a_reading_recorded_before_it_was_available():
    pcr = scheduled(2, ist(10, 20), ist(10, 21))
    with pytest.raises(ValueError, match="PCR availability"):
        replayed(recorded(pcr, available=ist(10, 20, 30)))
    late = scheduled(2, ist(10, 30), NOW + timedelta(seconds=1))
    with pytest.raises(ValueError, match="PCR availability"):
        replayed(recorded(late))


def test_the_recorded_frame_states_when_the_reading_became_available(store, monkeypatch):
    runner, clock, _ = runner_at(store, NOW)
    clock.at = NOW + timedelta(seconds=5)
    pcr = scheduled(1.2, ist(9, 30), ist(9, 31))
    saved = []
    context = {"scope": {"instruments": [], "broker": "angel"}}
    runner.recording_feed = context
    monkeypatch.setattr(runner, "_recording_feed_current", lambda *args: True)
    manifest = {
        "id": "r",
        "status": "RECORDING",
        "capture": {},
        "starts_at": NOW.isoformat(),
        "ends_at": (NOW + timedelta(hours=1)).isoformat(),
        "count": 0,
    }
    monkeypatch.setattr(store, "recordings", lambda user: [manifest])
    monkeypatch.setattr(store, "freeze_recording_scope", lambda *a, **k: manifest)
    monkeypatch.setattr(store, "append_recording", lambda *a, **k: saved.extend(a[2]))
    monkeypatch.setattr(runner.native, "recording_spot", lambda now: (None, None))
    monkeypatch.setattr(replay, "validate_frame", lambda payload, at: payload)
    decision = {"analysis_instrument": {}, "config_id": CONFIG.version_id}
    runner._record_analysis_frame([], {}, pcr, decision, NOW)
    assert saved[0]["payload"]["pcr_available_at"] == ist(9, 31).isoformat()
    websocket = PCR(value=2, kind="OI", scope="S", source_time=NOW, coverage=1, verified=True)
    runner._record_analysis_frame([], {}, websocket, decision, NOW)
    assert saved[1]["payload"]["pcr_available_at"] == clock.at.isoformat()


@pytest.mark.parametrize(
    ("version", "states"),
    (("3.4.0", ["UNAVAILABLE", "PASS", "PASS"]), ("3.3.0", ["UNAVAILABLE"] * 3)),
)
def test_a_study_uses_a_reading_only_after_it_was_available(monkeypatch, version, states):
    """The 09:30 reading completes at 09:51, so only later candles may use it."""
    config = StrategyConfig(strategy_version=version)
    entries, _ = signal_bars(1)
    minutes = [bar for bar in entries if bar.start >= ist(9, 15)]
    pcr = scheduled(1.2, ist(9, 30), ist(9, 51), "ALL_LISTED_STRIKES")
    monkeypatch.setattr(
        research, "aggregate", lambda bars, size, end, session_open: minutes if size == 5 else []
    )
    study = research.signal_study(
        minutes,
        config,
        ist(9, 50),
        ist(10, 1),
        session_opens={SIGNAL_AT.date(): ist(9, 15)},
        pcr_observations=[{"pcr": pcr, "available_at": ist(9, 51)}],
    )
    assert [pcr_state(row) for row in study["decisions"]] == [
        state if version == "3.4.0" else "UNAVAILABLE" for state in states
    ]
    assert study["indicator_coverage"]["pcr_available"] == states.count("PASS")
    assert {row["analysis_token"] for row in study["decisions"]} == {TOKEN}
