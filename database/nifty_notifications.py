"""Notification operations on NiftyStore's existing transactions and outbox.

No transport is called while a database connection or owner lock is held.
New tables are additive; old notification claims retain their conservative
uncertain-outcome behavior.
"""

from datetime import UTC, timedelta
from decimal import Decimal

from pydantic import ValidationError
from sqlalchemy import and_, func, insert, literal, or_, select, update

from database.nifty_notification_ops import CHECK_DELAYS, NotificationOperations
from services.nifty_algo.discord_bot import (
    DiscordSettings,
    auto_mode_holds,
    event_projection,
    private_card,
    private_response,
    snowflake,
)
from services.nifty_algo.discord_messages import acknowledgement_reply, moment

#: A queued message about an older event is not sent, except a critical alert,
#: a report or a safety incident that is still open.
STALE_AFTER = timedelta(hours=1)


class NotificationStore(NotificationOperations):
    def project_shadow_notifications(self, user_id, now):
        from database.nifty_algo_db import (
            NiftyDiscordSettings,
            NiftyNotificationDelivery,
            NiftyShadowEvent,
            NiftyShadowNotificationCursor,
            _instant,
        )

        now = self._notification_time(now)
        with self.sessions.begin() as db:
            self._lock(db, user_id)
            config = db.get(NiftyDiscordSettings, user_id)
            if config is None or not config.configuration.get("enabled"):
                return 0
            cursor = db.get(NiftyShadowNotificationCursor, user_id)
            if cursor is not None and now < self._notification_time(
                cursor.next_at.replace(tzinfo=UTC)
            ):
                return 0
            backlog = db.scalar(
                select(func.count())
                .select_from(NiftyNotificationDelivery)
                .where(
                    NiftyNotificationDelivery.user_id == user_id,
                    NiftyNotificationDelivery.status.in_(("PENDING", "RETRY", "DISPATCHING")),
                )
            )
            if backlog >= 5000:
                return 0
            events = db.scalars(
                select(NiftyShadowEvent)
                .where(
                    NiftyShadowEvent.user_id == user_id,
                    NiftyShadowEvent.id > (cursor.event_id if cursor else 0),
                    NiftyShadowEvent.created_at >= now - STALE_AFTER,
                )
                .order_by(NiftyShadowEvent.id)
                .limit(50)
            ).all()
            if not events:
                return 0
            if cursor is None:
                cursor = NiftyShadowNotificationCursor(user_id=user_id, event_id=0, next_at=now)
                db.add(cursor)
            cursor.event_id, cursor.next_at = events[-1].id, now + timedelta(seconds=60)
            if config.configuration.get("preferences", {}).get("TRADE", True):
                envelope = {
                    # Version 2: the time is that of the newest event in the digest.
                    "schema_version": 2,
                    "event_id": -events[-1].id,
                    "kind": "shadow_digest",
                    "severity": "TRADE",
                    "mode": "SHADOW",
                    "occurred_at": _instant(events[-1].created_at),
                    "events": len(events),
                    "mirror_events_non_additive": sum("MIRROR" in e.kind for e in events),
                    "activity": [{"shadow_id": e.shadow_id, "kind": e.kind} for e in events[:10]],
                    "omitted_details": max(0, len(events) - 10),
                }
                db.add(
                    NiftyNotificationDelivery(
                        user_id=user_id,
                        event_id=-events[-1].id,
                        destination="shadow-trades",
                        envelope=envelope,
                        status="PENDING",
                        attempts=0,
                        next_at=now,
                        created_at=now,
                        updated_at=now,
                    )
                )
                return 1
            return 0

    def discord_status_snapshot(self, user_id, now):
        from zoneinfo import ZoneInfo

        from database.nifty_algo_db import NiftyAccount, NiftyMonth, NiftyState, _month_key

        today = now.astimezone(ZoneInfo("Asia/Kolkata")).date().isoformat()
        with self.sessions() as db:
            state = db.get(NiftyState, user_id)
            month = db.get(NiftyMonth, (user_id, _month_key(now)))
            account = db.get(NiftyAccount, user_id)
            locks = {
                "loss_locked": month is not None and month.loss_locked_at is not None,
                "profit_locked": month is not None and month.profit_locked_at is not None,
            }
            holds = [
                ("STRATEGY_NOT_SET_UP", state is None),
                ("KILL_SWITCH", state is not None and (state.killed or state.state == "KILLED")),
                ("DAILY_LOCKOUT", state is not None and state.daily_locked),
                ("MONTHLY_LOSS_LOCK", locks["loss_locked"]),
                ("MONTHLY_PROFIT_LOCK", locks["profit_locked"]),
                *((code, True) for code in self._cooldown_reasons(db, user_id, today)),
                ("RECONCILIATION_REQUIRED", account is None or not account.reconciled),
                ("STRATEGY_STOPPED", state is not None and state.state == "STOPPED"),
                (
                    "ENTRIES_PAUSED",
                    state is not None and state.state not in ("RUNNING", "STOPPED", "KILLED"),
                ),
            ]
            return {
                "state": state.state if state is not None else "UNAVAILABLE",
                # What blocks entries whatever the time and the market data.
                "holds": [code for code, held in holds if held],
                # Read here only: neither leaves through Discord.
                "configuration": state.configuration if state is not None else None,
                "entries_today": (
                    account.daily_entries if account is not None and account.day == today else 0
                ),
                "month": locks,
            }

    def discord_configuration(self, user_id, *, secrets=False):
        from database.nifty_algo_db import NiftyDiscordSettings, _instant

        with self.sessions() as db:
            row = db.get(NiftyDiscordSettings, user_id)
            if row is None:
                return None
            try:
                settings = DiscordSettings.model_validate(row.configuration)
                invalid = False
            except ValidationError:
                # A stored row that no longer validates (for example every
                # authorization removed) must not crash readers or the worker.
                # It is reported invalid and never treated as verified.
                settings = DiscordSettings.model_construct(**dict(row.configuration or {}))
                invalid = True
            result = {
                "revision": row.revision,
                "invalid": invalid,
                "check": None if invalid else self._check_state(row),
                "configuration": settings.model_dump(mode="json"),
                "token_configured": bool(row.token_encrypted),
                "verified": not invalid
                and row.verified_revision == row.revision
                and bool((row.verification or {}).get("ready")),
                "verification": row.verification,
                "updated_at": _instant(row.updated_at),
                "rate_limit_until": _instant(row.rate_limit_until)
                if row.rate_limit_until
                else None,
            }
            if secrets:
                from database.auth_db import decrypt_token

                result["token"] = decrypt_token(row.token_encrypted)
            return result

    @staticmethod
    def _check_state(row):
        """Where the permission check of the saved revision stands.

        ``None`` is Discord turned off and never checked.
        """
        verification = row.verification or {}
        if row.verified_revision == row.revision:
            return "VERIFIED" if verification.get("ready") else "PROBLEMS"
        if not row.configuration.get("enabled"):
            return None
        return "UNREACHABLE" if verification.get("retry_at") else "WAITING"

    def save_discord_configuration(self, user_id, revision, configuration, token, now):
        from database.auth_db import encrypt_token
        from database.nifty_algo_db import (
            NiftyDiscordSettings,
            NiftyEvent,
            NiftyState,
            StateConflict,
        )

        settings = DiscordSettings.model_validate(configuration)
        if type(revision) is not int or revision < 0:
            raise ValueError("Invalid configuration revision")
        if token is not None and (
            not isinstance(token, str)
            or not 10 <= len(token) <= 256
            or any(c.isspace() for c in token)
        ):
            raise ValueError("Invalid token")
        now = self._notification_time(now)
        encrypted = encrypt_token(token) if token is not None else None
        # Existing NIFTY ownership must exist; configuration cannot create an account.
        with self.sessions.begin() as db:
            self._lock(db, user_id)
            if db.get(NiftyState, user_id) is None:
                raise ValueError("Existing NIFTY owner required")
            row = db.get(NiftyDiscordSettings, user_id)
            if (row.revision if row else 0) != revision:
                raise StateConflict("Discord settings changed. Reload before saving.")
            if row is None:
                if encrypted is None:
                    raise ValueError("Token required for initial setup")
                row = NiftyDiscordSettings(user_id=user_id, revision=0, token_encrypted=encrypted)
                db.add(row)
            turned_on = settings.enabled and not (row.configuration or {}).get("enabled")
            row.configuration = settings.model_dump(mode="json")
            row.application_id = settings.application_id
            row.revision += 1
            row.verified_revision, row.verification = None, None
            if encrypted is not None:
                row.token_encrypted = encrypted
            row.updated_at = now
            self._cancel_turned_off(db, user_id, row.configuration, now)
            if turned_on:
                self._start_discord_now(db, user_id, settings, now)
            db.add(
                NiftyEvent(
                    user_id=user_id,
                    kind="discord_settings_changed",
                    payload={"revision": row.revision, "token_rotated": encrypted is not None},
                    created_at=now,
                )
            )
        return self.discord_configuration(user_id)

    def _start_discord_now(self, db, user_id, settings, now):
        """Discord was just turned on: pass over everything recorded until now.

        Only after it was on before, the safety incidents that were raised
        meanwhile and are still open are queued, as they stand now.
        """
        from database.nifty_algo_db import (
            NiftyEvent,
            NiftyNotificationCursor,
            NiftyNotificationDigest,
            NiftyOpportunity,
            NiftyResearchNotificationSeen,
            NiftySafetyIncident,
            NiftyShadowEvent,
            NiftyShadowNotificationCursor,
        )

        def newest(model):
            return db.scalar(select(func.max(model.id)).where(model.user_id == user_id)) or 0

        last = newest(NiftyEvent)
        cursor = db.get(NiftyNotificationCursor, user_id)
        if cursor is None:
            db.add(NiftyNotificationCursor(user_id=user_id, event_id=last))
        else:
            for event in db.scalars(
                select(NiftyEvent)
                .where(
                    NiftyEvent.user_id == user_id,
                    NiftyEvent.kind == "safety_incident",
                    NiftyEvent.id > cursor.event_id,
                )
                .order_by(NiftyEvent.id)
            ).all():
                incident = db.get(NiftySafetyIncident, event.payload["id"])
                if incident is not None and incident.status != "RESOLVED":
                    self._queue_event(
                        db, user_id, event, settings, now, {"status": incident.status}
                    )
            cursor.event_id = last
        shadow = db.get(NiftyShadowNotificationCursor, user_id)
        if shadow is None:
            shadow = NiftyShadowNotificationCursor(user_id=user_id, event_id=0, next_at=now)
            db.add(shadow)
        shadow.event_id = newest(NiftyShadowEvent)
        trail = db.get(NiftyNotificationDigest, (user_id, "TRAIL"))
        if trail is None:
            trail = NiftyNotificationDigest(user_id=user_id, kind="TRAIL", cursor=0, next_at=now)
            db.add(trail)
        trail.cursor = last
        seen = select(NiftyResearchNotificationSeen.opportunity_id).where(
            NiftyResearchNotificationSeen.user_id == user_id
        )
        db.execute(
            insert(NiftyResearchNotificationSeen).from_select(
                ["user_id", "opportunity_id"],
                select(literal(user_id), NiftyOpportunity.opportunity_id).where(
                    NiftyOpportunity.user_id == user_id,
                    NiftyOpportunity.status == "CLOSED",
                    NiftyOpportunity.opportunity_id.not_in(seen),
                ),
            )
        )

    def discord_owner(self, application_id):
        from database.nifty_algo_db import NiftyDiscordSettings

        if not snowflake(application_id):
            return None
        with self.sessions() as db:
            return db.scalar(
                select(NiftyDiscordSettings.user_id).where(
                    NiftyDiscordSettings.application_id == application_id
                )
            )

    def verify_discord_configuration(self, user_id, revision, result, now):
        from database.nifty_algo_db import NiftyDiscordSettings, StateConflict

        with self.sessions.begin() as db:
            self._lock(db, user_id)
            row = db.get(NiftyDiscordSettings, user_id)
            if row is None or row.revision != revision:
                raise StateConflict("Discord configuration changed during verification")
            self._answered(row, result, now)
        return self.discord_configuration(user_id)

    def _answered(self, row, result, now):
        row.verification = {
            "ready": result["ready"] is True,
            "errors": result["errors"][:11],
            "bot_id": result.get("bot_id"),
            "verified_at": self._notification_time(now).isoformat(),
        }
        row.verified_revision = row.revision

    def record_discord_check(self, user_id, revision, result, now):
        """What the worker's own check of ``revision`` found; None when Discord gave no answer.

        Dropped when the settings were saved again or checked by hand meanwhile.
        """
        from database.nifty_algo_db import NiftyDiscordSettings

        now = self._notification_time(now)
        with self.sessions.begin() as db:
            self._lock(db, user_id)
            row = db.get(NiftyDiscordSettings, user_id)
            if row is None or row.revision != revision or row.verified_revision == revision:
                return False
            if result is not None:
                self._answered(row, result, now)
                return True
            attempts = (row.verification or {}).get("attempts", 0) + 1
            delay = CHECK_DELAYS[min(attempts, len(CHECK_DELAYS)) - 1]
            row.verification = {
                "ready": False,
                "errors": [],
                "attempts": attempts,
                "retry_at": (now + timedelta(seconds=delay)).isoformat(),
            }
            return True

    def project_discord_notifications(self, user_id, now):
        from database.nifty_algo_db import (
            NiftyDiscordSettings,
            NiftyEvent,
            NiftyNotificationCursor,
            NiftyNotificationDelivery,
        )

        now = self._notification_time(now)
        with self.sessions.begin() as db:
            self._lock(db, user_id)
            row = db.get(NiftyDiscordSettings, user_id)
            if row is None:
                return 0
            settings = DiscordSettings.model_validate(row.configuration)
            # Critical incident creation is unconditional. Delivery opt-in is distinct.
            if not settings.enabled:
                return 0
            backlog = db.scalar(
                select(func.count())
                .select_from(NiftyNotificationDelivery)
                .where(
                    NiftyNotificationDelivery.user_id == user_id,
                    NiftyNotificationDelivery.status.in_(("PENDING", "RETRY", "DISPATCHING")),
                )
            )
            if backlog >= 5000:
                return 0  # Keep cursor in place; never discard critical or unsent records.
            cursor = db.get(NiftyNotificationCursor, user_id)
            if cursor is None:
                # Enabled before checkpoints began at the save, and never sent since.
                last = db.scalar(
                    select(func.max(NiftyEvent.id)).where(NiftyEvent.user_id == user_id)
                )
                db.add(NiftyNotificationCursor(user_id=user_id, event_id=last or 0))
                return 0
            events = db.scalars(
                select(NiftyEvent)
                .where(NiftyEvent.user_id == user_id, NiftyEvent.id > cursor.event_id)
                .order_by(NiftyEvent.id)
                .limit(min(50, 5000 - backlog))
            ).all()
            count = 0
            for event in events:
                if event.kind in ("trailing_stop_updated", "TRAILING_STOP_UPDATED"):
                    cursor.event_id = event.id
                    continue  # Routine changes use the independently checkpointed digest.
                if self._refusal_already_told(db, user_id, event):
                    cursor.event_id = event.id
                    continue
                count += self._queue_event(db, user_id, event, settings, now)
                cursor.event_id = event.id
            return count

    def _queue_event(self, db, user_id, event, settings, now, current=None):
        """Queue one committed event for its channel, unless its category is off."""
        from database.nifty_algo_db import NiftyNotificationDelivery, NiftySafetyIncident

        incident = (
            db.get(NiftySafetyIncident, event.payload.get("id"))
            if event.kind.startswith("safety_")
            and isinstance(event.payload, dict)
            and type(event.payload.get("id")) is int
            else None
        )
        projected = event_projection(
            event, incident, self._recorded_facts(db, user_id, event, incident, now)
        )
        if projected is None:
            return 0
        destination, envelope = projected
        if envelope["severity"] != "CRITICAL" and not settings.preferences.get(
            envelope["severity"], True
        ):
            return 0
        db.add(
            NiftyNotificationDelivery(
                user_id=user_id,
                event_id=event.id,
                destination=destination,
                envelope={**envelope, **(current or {})},
                status="PENDING",
                attempts=0,
                next_at=now,
                created_at=now,
                updated_at=now,
            )
        )
        return 1

    def _recorded_facts(self, db, user_id, event, incident, now):
        """What the ledger recorded about an event, for the fields its payload lacks."""
        from database.nifty_algo_db import NiftyAutoMode, NiftyOrder, NiftyTrade, _on_day
        from services.nifty_algo.session_policy import auto_mode_open

        payload = event.payload if isinstance(event.payload, dict) else {}
        if event.kind == "paper_fill_verified":
            order_id = payload.get("order_id")
            order = db.get(NiftyOrder, (user_id, order_id)) if isinstance(order_id, str) else None
            if order is None:
                return {}
            facts = {"contract": order.symbol}
            if order.price is not None:
                facts["total"] = str(Decimal(str(order.price)) * order.quantity)
            trade = (
                db.scalar(
                    select(NiftyTrade)
                    .where(NiftyTrade.user_id == user_id, NiftyTrade.exit_order_id == order_id)
                    .order_by(NiftyTrade.id.desc())
                    .limit(1)
                )
                if order.side == "SELL"
                else None
            )
            if trade is not None:
                facts |= {"net": str(trade.net), "exit_reason": trade.reason}
            return facts
        if "token" in payload:
            return {"contract": self._token_contract(db, user_id, payload["token"], event)}
        if event.kind == "kill-switch" or (
            event.kind == "safety_incident"
            and incident is not None
            and (incident.mode, incident.severity) == ("PAPER", "CRITICAL")
        ):
            at, auto = moment(event.created_at), db.get(NiftyAutoMode, user_id)
            held = auto is not None and auto.enabled and _on_day(at, now)
            return {"auto_mode_held": bool(held and at >= auto_mode_open(at))}
        return {}

    @staticmethod
    def _token_contract(db, user_id, token, event):
        """The contract of the last order recorded for a token when the event happened."""
        from database.nifty_algo_db import NiftyOrder

        if not isinstance(token, str):
            return None
        return db.scalar(
            select(NiftyOrder.symbol)
            .where(
                NiftyOrder.user_id == user_id,
                NiftyOrder.token == token,
                NiftyOrder.created_at <= event.created_at,
            )
            .order_by(NiftyOrder.created_at.desc())
            .limit(1)
        )

    @staticmethod
    def _refusal_already_told(db, user_id, event):
        """Auto mode was already refused for the same cause, and has not started since.

        The refusal is recorded again whenever any of its reasons changes, which
        is ordinary waiting when the cause a trader is told about stays.
        """
        from database.nifty_algo_db import NiftyEvent

        if event.kind != "auto_start_refused":
            return False
        before = db.scalar(
            select(NiftyEvent)
            .where(
                NiftyEvent.user_id == user_id,
                NiftyEvent.id < event.id,
                NiftyEvent.kind.in_(("auto_start_refused", "start")),
            )
            .order_by(NiftyEvent.id.desc())
            .limit(1)
        )
        return (
            before is not None
            and before.kind == event.kind
            and auto_mode_holds(before.payload) == auto_mode_holds(event.payload)
        )

    def _expire_stale_notifications(self, db, user_id, now):
        """End queued messages whose event is over an hour old, as ``EXPIRED``.

        ``EXPIRED`` is final: it is not claimed, retried, replayed or listed as a
        failure. A message the trader sends again after a failure is left alone.
        """
        from database.nifty_algo_db import (
            NiftyEvent,
            NiftyNotificationDelivery,
            NiftyOpportunity,
            NiftySafetyIncident,
            NiftyShadowEvent,
        )

        row, field = NiftyNotificationDelivery, NiftyNotificationDelivery.envelope
        queued = db.execute(
            select(
                row.id,
                row.event_id,
                row.created_at,
                field["kind"].as_string(),
                field["occurred_at"].as_string(),
                field["schema_version"].as_integer(),
            ).where(
                row.user_id == user_id,
                row.status.in_(("PENDING", "RETRY")),
                or_(row.attempts == 0, row.status == "RETRY"),
                func.coalesce(field["severity"].as_string(), "").not_in(("CRITICAL", "REPORT")),
            )
        ).all()

        def detail(delivery_id):
            return db.scalar(select(field).where(row.id == delivery_id))

        stale = []
        for delivery_id, event_id, created_at, kind, occurred_at, version in queued:
            at = moment(occurred_at) or moment(created_at)
            if version == 1 and kind in ("trail_digest", "shadow_digest", "research_digest"):
                # Older digests carry the time they were made, not that of their events.
                if kind == "research_digest":
                    names = [
                        item.get("opportunity_id")
                        for item in detail(delivery_id).get("details") or []
                    ]
                    source = select(func.max(NiftyOpportunity.closed_at)).where(
                        NiftyOpportunity.user_id == user_id,
                        NiftyOpportunity.opportunity_id.in_(names),
                    )
                else:
                    model = NiftyEvent if kind == "trail_digest" else NiftyShadowEvent
                    source = select(model.created_at).where(model.id == abs(event_id))
                at = moment(db.scalar(source)) or at
            if now - at <= STALE_AFTER:
                continue
            if kind == "safety_incident":
                incident = db.get(NiftySafetyIncident, detail(delivery_id).get("incident_id") or 0)
                if incident is not None and incident.status != "RESOLVED":
                    continue
            stale.append(delivery_id)
        for start in range(0, len(stale), 500):
            db.execute(
                update(row)
                .where(row.id.in_(stale[start : start + 500]))
                .values(status="EXPIRED", updated_at=now)
                .execution_options(synchronize_session=False)
            )

    @staticmethod
    def _cancel_turned_off(db, user_id, configuration, now):
        """End queued messages of a category that is turned off, as ``CANCELLED``.

        ``CANCELLED`` is final like ``EXPIRED``, and not a failure. A request already
        started is left to finish. Critical alerts cannot be turned off.
        """
        from database.nifty_algo_db import NiftyNotificationDelivery

        preferences = (configuration or {}).get("preferences") or {}
        off = [name for name, on in preferences.items() if not on and name != "CRITICAL"]
        if not off:
            return
        row = NiftyNotificationDelivery
        db.execute(
            update(row)
            .where(
                row.user_id == user_id,
                row.status.in_(("PENDING", "RETRY")),
                row.envelope["severity"].as_string().in_(off),
            )
            .values(status="CANCELLED", updated_at=now)
            .execution_options(synchronize_session=False)
        )

    def schedule_incident_reminders(self, user_id, now):
        from database.nifty_algo_db import (
            NiftyDiscordSettings,
            NiftyEvent,
            NiftyIncidentReminder,
            NiftyNotificationDelivery,
            NiftySafetyIncident,
            _instant,
        )

        now = self._notification_time(now)
        with self.sessions.begin() as db:
            self._lock(db, user_id)
            config = db.get(NiftyDiscordSettings, user_id)
            if config is None or not config.configuration.get("enabled"):
                return 0
            backlog = db.scalar(
                select(func.count())
                .select_from(NiftyNotificationDelivery)
                .where(
                    NiftyNotificationDelivery.user_id == user_id,
                    NiftyNotificationDelivery.status.in_(("PENDING", "RETRY", "DISPATCHING")),
                )
            )
            if backlog >= 5000:
                return 0
            incidents = db.scalars(
                select(NiftySafetyIncident)
                .outerjoin(
                    NiftyIncidentReminder,
                    and_(
                        NiftyIncidentReminder.user_id == NiftySafetyIncident.user_id,
                        NiftyIncidentReminder.incident_id == NiftySafetyIncident.id,
                    ),
                )
                .where(
                    NiftySafetyIncident.user_id == user_id,
                    NiftySafetyIncident.severity == "CRITICAL",
                    NiftySafetyIncident.status.in_(("OPEN", "ACKNOWLEDGED")),
                    or_(
                        NiftyIncidentReminder.incident_id.is_(None),
                        NiftyIncidentReminder.next_at <= now,
                    ),
                )
                .order_by(NiftySafetyIncident.id)
                .limit(min(100, 5000 - backlog))
            ).all()
            count = 0
            for incident in incidents:
                reminder = db.get(NiftyIncidentReminder, (user_id, incident.id))
                if reminder is None:
                    reminder = NiftyIncidentReminder(
                        user_id=user_id,
                        incident_id=incident.id,
                        stage=0,
                        next_at=incident.created_at + timedelta(seconds=120),
                    )
                    db.add(reminder)
                if now < reminder.next_at.replace(tzinfo=UTC):
                    continue
                event = NiftyEvent(
                    user_id=user_id,
                    kind="incident_reminder",
                    created_at=now,
                    payload={
                        "id": incident.id,
                        "stage": reminder.stage,
                        "acknowledged": incident.status == "ACKNOWLEDGED",
                    },
                )
                db.add(event)
                db.flush()
                envelope = {
                    "schema_version": 1,
                    "event_id": event.id,
                    "kind": "incident_reminder",
                    "mode": incident.mode,
                    "severity": "CRITICAL",
                    "incident_id": incident.id,
                    "code": incident.code,
                    "status": incident.status,
                    "occurred_at": _instant(now),
                }
                db.add(
                    NiftyNotificationDelivery(
                        user_id=user_id,
                        event_id=event.id,
                        destination="critical-alerts",
                        envelope=envelope,
                        status="PENDING",
                        attempts=0,
                        next_at=now,
                        created_at=now,
                        updated_at=now,
                    )
                )
                # Acknowledgement changes the visible status, never claims safety or resolution.
                offsets = (300, 900)
                reminder.stage += 1
                reminder.next_at = (
                    incident.created_at + timedelta(seconds=offsets[reminder.stage - 1])
                    if reminder.stage <= 2
                    else now + timedelta(seconds=config.configuration["reminder_interval_seconds"])
                )
                if reminder.next_at.replace(tzinfo=UTC) <= now:
                    reminder.next_at = now + timedelta(
                        seconds=config.configuration["reminder_interval_seconds"]
                    )
                count += 1
            return count

    def notification_result(self, user_id, claim, result, now):
        """Persist sanitized attempt evidence, global cooldown and outcome atomically."""
        from database.nifty_algo_db import (
            NiftyDiscordSettings,
            NiftyNotificationAttempt,
            NiftyNotificationDelivery,
            _instant,
        )

        now = self._notification_time(now)
        safe = {
            key: result[key]
            for key in ("outcome", "code", "message_id", "retry_after")
            if key in result
        }
        with self.sessions.begin() as db:
            self._lock(db, user_id)
            row = db.get(NiftyNotificationDelivery, claim["id"])
            if (
                row is None
                or row.user_id != user_id
                or row.status != "DISPATCHING"
                or row.claim_token != claim["claim_token"]
            ):
                return False
            outcome = safe["outcome"]
            if now >= row.claimed_until.replace(tzinfo=UTC):
                outcome = "AMBIGUOUS"
            if outcome not in ("DELIVERED", "RETRY", "DEAD", "AMBIGUOUS"):
                raise ValueError("Invalid transport outcome")
            safe["outcome"] = outcome
            row.status = "DEAD" if outcome == "RETRY" and row.attempts >= 5 else outcome
            row.updated_at = now
            delay = min(86400, max(1, int(result.get("retry_after", min(3600, 2**row.attempts)))))
            # Bucket evidence is bounded and sanitized by the transport. Missing
            # scope on legacy/mock 429 results retains the conservative global hold.
            bucket = result.get("bucket")
            bucket_delay = result.get("bucket_retry_after")
            if isinstance(bucket, str) and bucket_delay:
                from database.nifty_algo_db import NiftyDiscordBucket

                until = now + timedelta(seconds=min(86400, max(1, int(bucket_delay))))
                settings = db.get(NiftyDiscordSettings, user_id)
                channels = settings.configuration.get("channels", {}) if settings else {}
                channel = channels.get(row.destination)
                destinations = {row.destination} | {
                    name
                    for name, value in channels.items()
                    if channel is not None and value == channel
                }
                for destination in destinations:
                    limited = db.get(NiftyDiscordBucket, (user_id, destination))
                    if limited is None:
                        db.add(
                            NiftyDiscordBucket(
                                user_id=user_id,
                                destination=destination,
                                bucket=bucket[:128],
                                blocked_until=until,
                            )
                        )
                    else:
                        limited.bucket = bucket[:128]
                        limited.blocked_until = max(
                            limited.blocked_until.replace(tzinfo=UTC), until
                        )
            if row.status == "RETRY":
                row.next_at = now + timedelta(seconds=delay)
                config = db.get(NiftyDiscordSettings, user_id)
                if (
                    config is not None
                    and row.destination != "email_fallback"
                    and result.get("global", True)
                ):
                    config.rate_limit_until = (
                        max(config.rate_limit_until.replace(tzinfo=UTC), row.next_at)
                        if config.rate_limit_until
                        else row.next_at
                    )
            db.add(
                NiftyNotificationAttempt(
                    user_id=user_id,
                    delivery_id=row.id,
                    attempt=row.attempts,
                    result=safe,
                    created_at=now,
                )
            )
            if row.status in ("DEAD", "AMBIGUOUS", "RETRY"):
                self._notification_fallback(db, row, now)
            return True

    def notification_health(self, user_id, now=None):
        from database.nifty_algo_db import (
            NiftyDiscordReportRequest,
            NiftyNotificationAttempt,
            NiftyNotificationDelivery,
            _instant,
        )

        with self.sessions() as db:
            counts = dict(
                db.execute(
                    select(NiftyNotificationDelivery.status, func.count())
                    .where(NiftyNotificationDelivery.user_id == user_id)
                    .group_by(NiftyNotificationDelivery.status)
                ).all()
            )
            attempts = db.scalars(
                select(NiftyNotificationAttempt)
                .where(NiftyNotificationAttempt.user_id == user_id)
                .order_by(NiftyNotificationAttempt.id.desc())
                .limit(50)
            ).all()
            from datetime import datetime

            return {
                "worker": self._notification_worker_health(db, user_id, now or datetime.now(UTC)),
                "private_report_counts": dict(
                    db.execute(
                        select(NiftyDiscordReportRequest.status, func.count())
                        .where(NiftyDiscordReportRequest.user_id == user_id)
                        .group_by(NiftyDiscordReportRequest.status)
                    ).all()
                ),
                "counts": counts,
                "attempts": [
                    {
                        "delivery_id": row.delivery_id,
                        "attempt": row.attempt,
                        "result": row.result,
                        "at": _instant(row.created_at),
                    }
                    for row in attempts
                ],
                "acceptance_is_acknowledgement": False,
            }

    def discord_acknowledge(self, user_id, incident_id, actor, interaction_id, now, *, roles=()):
        from database.nifty_algo_db import (
            NiftyDiscordInteraction,
            NiftyDiscordSettings,
            NiftyEvent,
            NiftySafetyIncident,
        )

        if not snowflake(actor) or not snowflake(interaction_id):
            raise ValueError("Invalid Discord identity")
        with self.sessions.begin() as db:
            self._lock(db, user_id)
            configuration = db.get(NiftyDiscordSettings, user_id)
            if configuration is None or not configuration.configuration.get("enabled"):
                return private_response("Discord messages are turned off in OpenAlgo.")
            settings = DiscordSettings.model_validate(configuration.configuration)
            if actor not in settings.authorized_users and not set(roles) & set(
                settings.authorized_roles
            ):
                return private_response("Not authorized, or this command is not available here.")
            existing = db.get(NiftyDiscordInteraction, (user_id, interaction_id))
            if existing is not None:
                return existing.response
            row = db.get(NiftySafetyIncident, incident_id)
            if row is None or row.user_id != user_id:
                return private_response(
                    "No safety alert has that incident number. Check the number and try again."
                )
            if row.status == "OPEN":
                row.status = "ACKNOWLEDGED"
                row.revision += 1
                row.acknowledged_at, row.acknowledged_by = now, "discord:" + actor
                db.add(
                    NiftyEvent(
                        user_id=user_id,
                        kind="safety_acknowledged",
                        payload={
                            "id": row.id,
                            "revision": row.revision,
                            "actor": "discord:" + actor,
                            "status": row.status,
                            "interaction_id": interaction_id,
                        },
                        created_at=now,
                    )
                )
            response = private_card(
                acknowledgement_reply(
                    {
                        "incident_id": row.id,
                        "code": row.code,
                        "severity": row.severity,
                        "mode": row.mode,
                        "status": row.status,
                    },
                    now,
                )
            )
            db.add(
                NiftyDiscordInteraction(
                    user_id=user_id,
                    interaction_id=interaction_id,
                    response=response,
                    created_at=now,
                )
            )
            return response
