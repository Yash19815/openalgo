"""Discord starts with what happens next: history and stale messages are never sent."""

from datetime import timedelta
from unittest.mock import Mock

import pytest
from sqlalchemy import delete, select

from database.nifty_algo_db import (
    NiftyEvent,
    NiftyNotificationCursor,
    NiftyNotificationDelivery,
    NiftyOpportunity,
    NiftyReport,
    NiftySafetyIncident,
    NiftyShadowEvent,
    NiftyStore,
)
from services.nifty_algo.notification_worker import NotificationWorker
from test.test_nifty_algo_discord import configuration, configured
from test.test_nifty_algo_paper_executor import NOW, USER
from test.test_nifty_algo_safety_center import store as store

HOUR = timedelta(hours=1)
SECOND = timedelta(seconds=1)


def shadow(store, kind="SHADOW_OPENED", at=NOW):
    with store.sessions.begin() as db:
        row = NiftyShadowEvent(user_id=USER, shadow_id=1, kind=kind, payload={}, created_at=at)
        db.add(row)
        db.flush()
        return row.id


def opportunity(store, name, at=NOW):
    with store.sessions.begin() as db:
        db.add(
            NiftyOpportunity(
                user_id=USER,
                opportunity_id=name,
                candle_end=at,
                direction="CE",
                configuration_id="c",
                status="CLOSED",
                outcome="WINDOW_45M",
                deadline=at,
                payload={},
                created_at=at,
                updated_at=at,
                closed_at=at,
            )
        )


def happen(store, name, at=NOW):
    """One event of every kind the projectors read."""
    store.record_event(USER, "pause", {"source": "user"}, at)
    store.record_event(USER, "trailing_stop_updated", {"token": "9", "stop_price": "1"}, at)
    store.record_event(USER, "report_generated", {"report_id": 1, "kind": "DAILY"}, at)
    shadow(store, at=at)
    opportunity(store, name, at)


def project(store, at=NOW):
    store.project_discord_notifications(USER, at)
    store.project_shadow_notifications(USER, at)
    store.project_routine_digests(USER, at)
    return sorted(row["envelope"]["kind"] for row in store.notifications(USER))


def switch(store, enabled, at=NOW):
    revision = store.discord_configuration(USER)["revision"]
    store.save_discord_configuration(USER, revision, configuration(enabled=enabled), None, at)


def raised(store, key, *, severity="CRITICAL", at=NOW, mode="PAPER"):
    return store.raise_safety_incident(
        USER, key, mode=mode, code="STALE_DATA", severity=severity, now=at
    )


def queue(store, kind="pause", *, at, severity="STATUS", event_id=900, created=NOW, **detail):
    with store.sessions.begin() as db:
        row = NiftyNotificationDelivery(
            user_id=USER,
            event_id=event_id,
            destination=detail.pop("destination", "bot-status"),
            envelope={
                "schema_version": 1,
                "event_id": event_id,
                "kind": kind,
                "mode": "PAPER",
                "severity": severity,
                **({"occurred_at": at.isoformat()} if at else {}),
                **detail,
            },
            status="PENDING",
            attempts=0,
            next_at=created,
            created_at=created,
            updated_at=created,
        )
        db.add(row)
        db.flush()
        return row.id


def status(store, delivery_id):
    with store.sessions() as db:
        return db.get(NiftyNotificationDelivery, delivery_id).status


EVERYTHING = ["pause", "report_generated", "research_digest", "shadow_digest", "trail_digest"]


# Turning Discord on ----------------------------------------------------------


def test_the_first_enable_starts_after_everything_recorded_so_far(store):
    happen(store, "before")
    raised(store, "before")
    configured(store)
    assert project(store) == []
    happen(store, "after", NOW + SECOND)
    assert project(store, NOW + 2 * SECOND) == EVERYTHING


def test_saving_switched_off_first_does_not_change_that(store):
    store.save_discord_configuration(
        USER, 0, configuration(enabled=False), "test-only-bot-token", NOW
    )
    happen(store, "before")
    switch(store, True)
    assert project(store) == []
    happen(store, "after")
    assert project(store) == EVERYTHING


def test_enabling_again_skips_what_happened_while_it_was_off(store):
    configured(store)
    happen(store, "sent")
    assert project(store) == EVERYTHING
    switch(store, False)
    happen(store, "while-off", NOW + SECOND)
    switch(store, True, NOW + 2 * SECOND)
    later = NOW + timedelta(minutes=2)
    assert project(store, later) == EVERYTHING
    happen(store, "after", later)
    assert project(store, later) == sorted(EVERYTHING * 2)


def test_enabling_again_sends_the_safety_incidents_that_are_still_open(store):
    configured(store)
    raised(store, "known")
    assert project(store) == ["safety_incident"]
    switch(store, False)
    raised(store, "resolved")
    acknowledged = raised(store, "acknowledged")
    still_open = raised(store, "open")
    warning = raised(store, "warning", severity="WARNING")
    with store.sessions.begin() as db:
        db.get(NiftySafetyIncident, still_open["id"] - 2).status = "RESOLVED"
    store.acknowledge_safety_incident(USER, acknowledged["id"], 1, actor=USER, now=NOW)
    back = NOW + timedelta(days=3)
    switch(store, True, back)
    project(store, back)
    rows = {r["envelope"]["incident_id"]: r for r in store.notifications(USER)}
    assert set(rows) == {1, acknowledged["id"], still_open["id"], warning["id"]}
    assert len(store.notifications(USER)) == 4
    assert rows[acknowledged["id"]]["envelope"]["status"] == "ACKNOWLEDGED"
    assert rows[still_open["id"]]["envelope"]["occurred_at"] == NOW.isoformat()
    assert rows[warning["id"]]["destination"] == "system-warnings"
    # An open incident is never old news, whatever its severity.
    claims = [store.claim_notification(USER, now=back) for _ in range(5)]
    assert {c["envelope"]["incident_id"] for c in claims if c} == set(rows)


def test_an_open_warning_still_follows_the_category_preference(store):
    configured(store)
    switch(store, False)
    raised(store, "warning", severity="WARNING")
    settings = configuration(preferences={"WARNING": False})
    store.save_discord_configuration(USER, 2, settings, None, NOW)
    assert project(store) == []


def test_saving_other_settings_while_it_is_on_loses_nothing(store):
    configured(store)
    happen(store, "waiting")
    switch(store, True)
    assert project(store) == EVERYTHING


def test_a_worker_that_never_ran_before_the_upgrade_does_not_send_the_history(store):
    configured(store)
    with store.sessions.begin() as db:
        db.execute(delete(NiftyNotificationCursor))
    store.record_event(USER, "report_generated", {"report_id": 1, "kind": "DAILY"}, NOW - 30 * HOUR)
    assert store.project_discord_notifications(USER, NOW) == 0
    store.record_event(USER, "pause", {}, NOW)
    assert store.project_discord_notifications(USER, NOW) == 1


def test_a_refused_save_moves_no_checkpoint(store):
    configured(store)
    switch(store, False)
    happen(store, "while-off")
    with store.sessions() as db:
        before = db.get(NiftyNotificationCursor, USER).event_id
    with pytest.raises(ValueError):
        store.save_discord_configuration(USER, 99, configuration(), None, NOW)
    with store.sessions() as db:
        assert db.get(NiftyNotificationCursor, USER).event_id == before


# Messages that waited too long -----------------------------------------------


def test_a_message_older_than_an_hour_expires_and_a_fresh_one_is_sent(store):
    configured(store)
    old = queue(store, at=NOW - HOUR - SECOND)
    edge = queue(store, at=NOW - HOUR, event_id=901)
    claim = store.claim_notification(USER, now=NOW)
    assert claim["id"] == edge and status(store, old) == "EXPIRED"
    assert store.claim_notification(USER, now=NOW) is None


@pytest.mark.parametrize("state", ["PENDING", "RETRY"])
def test_an_expired_message_is_final_and_is_not_a_failure(store, state):
    configured(store)
    row = queue(store, at=NOW - 2 * HOUR)
    with store.sessions.begin() as db:
        db.get(NiftyNotificationDelivery, row).status = state
    assert store.claim_notification(USER, now=NOW) is None
    for days in range(1, 4):
        later = NiftyStore(store.engine)
        assert later.claim_notification(USER, now=NOW + timedelta(days=days)) is None
    assert store.notification_failures(USER)["items"] == []
    assert store.notification_health(USER, NOW)["counts"] == {"EXPIRED": 1}
    assert store.notification_health(USER, NOW)["attempts"] == []
    with pytest.raises(ValueError):
        store.replay_dead_notification(USER, row, 0, NOW)


@pytest.mark.parametrize(
    ("kind", "severity"),
    [
        ("safety_incident", "CRITICAL"),
        ("incident_reminder", "CRITICAL"),
        ("report_generated", "REPORT"),
    ],
)
def test_critical_alerts_and_reports_are_sent_whatever_their_age(store, kind, severity):
    configured(store)
    row = queue(store, kind, at=NOW - 50 * HOUR, severity=severity)
    assert store.claim_notification(USER, now=NOW)["id"] == row


def test_a_resolved_warning_from_hours_ago_expires(store):
    configured(store)
    incident = raised(store, "warning", severity="WARNING", at=NOW - 2 * HOUR)
    assert store.project_discord_notifications(USER, NOW) == 1
    with store.sessions.begin() as db:
        db.get(NiftySafetyIncident, incident["id"]).status = "RESOLVED"
    assert store.claim_notification(USER, now=NOW) is None
    assert store.notifications(USER)[0]["status"] == "EXPIRED"


def test_the_queue_left_by_the_old_version_is_cleared(store):
    """Includes old digests, which carried the time they were made and not of their events."""
    configured(store)
    month = NOW - timedelta(days=32)
    store.record_event(USER, "trailing_stop_updated", {"token": "9", "stop_price": "1"}, month)
    with store.sessions() as db:
        trail = db.scalar(select(NiftyEvent.id).where(NiftyEvent.kind == "trailing_stop_updated"))
    opportunity(store, "old", month)
    for index in range(600):
        queue(store, at=month, event_id=1000 + index)
    queue(store, "trail_digest", at=NOW, event_id=trail, severity="RISK")
    queue(store, "shadow_digest", at=NOW, event_id=-shadow(store, at=month), severity="TRADE")
    queue(
        store,
        "research_digest",
        at=NOW,
        event_id=-7000,
        severity="RESEARCH",
        details=[{"opportunity_id": "old"}],
    )
    queue(store, at=None, event_id=5000, created=month)
    fresh = queue(store, at=NOW, event_id=5001)
    transport = Mock()
    transport.send.return_value = {"outcome": "DELIVERED", "code": "HTTP_ACCEPTED"}
    worker = NotificationWorker(store, USER, transport=transport, clock=lambda: NOW)
    assert worker.tick() == {"status": "DELIVERED", "delivery_id": fresh}
    assert worker.tick()["status"] == "IDLE"
    assert transport.send.call_count == 1
    assert store.notification_health(USER, NOW)["counts"] == {"EXPIRED": 604, "DELIVERED": 1}


def test_a_queue_is_cleared_even_while_discord_is_off(store):
    configured(store)
    row = queue(store, at=NOW - 2 * HOUR)
    switch(store, False)
    worker = NotificationWorker(store, USER, transport=Mock(), clock=lambda: NOW)
    worker.tick()
    assert status(store, row) == "EXPIRED"


def test_a_digest_leaves_out_changes_older_than_an_hour(store):
    configured(store)
    happen(store, "stale", NOW - 2 * HOUR)
    assert store.project_shadow_notifications(USER, NOW) == 0
    assert store.project_routine_digests(USER, NOW) == 0
    happen(store, "fresh", NOW - timedelta(minutes=10))
    assert store.project_shadow_notifications(USER, NOW) == 1
    assert store.project_routine_digests(USER, NOW) == 2
    for row in store.notifications(USER):
        assert row["envelope"]["events"] == 1
        # The message carries the time of the change, not of the digest.
        assert row["envelope"]["occurred_at"] == (NOW - timedelta(minutes=10)).isoformat()


def test_a_failed_message_the_trader_sends_again_is_not_expired(store):
    configured(store)
    row = queue(store, at=NOW)
    claim = store.claim_notification(USER, now=NOW)
    store.notification_result(USER, claim, {"outcome": "DEAD", "code": "HTTP_403"}, NOW)
    later = NOW + 3 * HOUR
    store.replay_dead_notification(USER, row, 1, later)
    assert store.claim_notification(USER, now=later)["id"] == row


def test_a_report_row_is_untouched_by_all_this(store):
    """The saved events and reports themselves never change."""
    with store.sessions.begin() as db:
        db.add(
            NiftyReport(
                user_id=USER,
                kind="DAILY",
                period_key="2026-11-18",
                created_at=NOW,
                updated_at=NOW,
            )
        )
    happen(store, "before")
    with store.sessions() as db:
        before = [(e.id, e.kind, e.payload, e.created_at) for e in db.scalars(select(NiftyEvent))]
    configured(store)
    project(store)
    with store.sessions() as db:
        rows = list(
            db.scalars(select(NiftyEvent).where(NiftyEvent.kind != "discord_settings_changed"))
        )
        assert [(e.id, e.kind, e.payload, e.created_at) for e in rows] == before


@pytest.mark.parametrize("old_format", [False, True])
def test_a_daily_report_is_sent_with_its_file(store, tmp_path, monkeypatch, old_format):
    from hashlib import sha256

    configured(store)
    store.report_dir = tmp_path
    data = b"%PDF-1.4 isolated-test"
    (tmp_path / "daily.pdf").write_bytes(data)
    row = {
        "generation_status": "GENERATED",
        "path": "daily.pdf",
        "filename": "daily.pdf",
        "sha256": sha256(data).hexdigest(),
    }
    monkeypatch.setattr(store, "report", lambda owner, report_id: row if report_id == 7 else None)
    store.record_event(
        USER, "report_generated", {"report_id": 7, "kind": "DAILY", "period_key": "2026-12-31"}, NOW
    )
    store.project_discord_notifications(USER, NOW)
    if old_format:
        # The version before this one queued the report's own kind as the message kind.
        with store.sessions.begin() as db:
            delivery = db.scalar(
                select(NiftyNotificationDelivery).where(
                    NiftyNotificationDelivery.envelope["severity"].as_string() == "REPORT"
                )
            )
            envelope = dict(delivery.envelope)
            envelope["kind"] = envelope.pop("report_kind")
            delivery.envelope = envelope
    transport = Mock()
    transport.send.return_value = {"outcome": "DELIVERED", "code": "OK"}
    worker = NotificationWorker(store, USER, transport=transport, clock=lambda: NOW)
    store.heartbeat_notification_worker(USER, worker.owner, NOW)
    while worker._dispatch()["status"] == "DELIVERED":
        pass
    (sent,) = [
        call
        for call in transport.send.call_args_list
        if call.args[1]["embeds"][0]["title"] == "Daily report ready"
    ]
    assert sent.kwargs["attachment"] == ("daily.pdf", data, "application/pdf")
