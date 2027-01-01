"""Dedicated Discord REST bot policy. No trading or strategy mutation imports.

HTTP interactions use Ed25519 signatures; no gateway, privileged intent, asyncio
loop or webhook-per-channel is required. Transport is called only by the
separate notification worker or explicit authenticated setup controls.
"""

import math
from datetime import UTC, datetime
from json import dumps
from re import fullmatch, split
from urllib.parse import quote as quote_path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from pydantic import ConfigDict, Field, field_validator, model_validator

from utils.logging import get_logger
from utils.version import VERSION

from .calendar import nifty_session
from .config import StrategyConfig
from .discord_messages import (
    AUTO_MODE_HOLDS,
    clock,
    position_reply,
    render,
    results_reply,
    status_reply,
)
from .models import Model
from .safe_logging import log_failure
from .session_policy import entry_cutoff

logger = get_logger(__name__)

CHANNELS = (
    "critical-alerts",
    "system-warnings",
    "bot-status",
    "live-trades",
    "paper-trades",
    "shadow-trades",
    "risk-management",
    "daily-summary",
    "monthly-summary",
    "research-insights",
)
CATEGORIES = ("CRITICAL", "WARNING", "TRADE", "RISK", "STATUS", "REPORT", "RESEARCH")
COMMANDS = ("status", "position", "today", "month", "health", "report", "ack")
NO_MENTIONS = {"parse": [], "users": [], "roles": [], "replied_user": False}


def snowflake(value):
    return isinstance(value, str) and fullmatch(r"[1-9][0-9]{16,19}", value) is not None


def valid_interaction_token(value):
    """Discord defines an opaque string, not a fixed alphabet; bound and encode it."""
    return (
        isinstance(value, str)
        and 1 <= len(value) <= 512
        and all(not char.isspace() and ord(char) >= 32 and ord(char) != 127 for char in value)
    )


class DiscordSettings(Model):
    model_config = ConfigDict(strict=True)
    enabled: bool = False
    application_id: str
    guild_id: str
    public_key: str
    channels: dict[str, str]
    authorized_users: list[str] = Field(default_factory=list, max_length=100)
    authorized_roles: list[str] = Field(default_factory=list, max_length=100)
    critical_role: str | None = None
    preferences: dict[str, bool] = Field(default_factory=dict)
    reminder_interval_seconds: int = Field(default=900, ge=900, le=86400)

    @field_validator("application_id", "guild_id", "critical_role")
    @classmethod
    def valid_id(cls, value):
        if value is not None and not snowflake(value):
            raise ValueError("Discord IDs must be decimal snowflakes")
        return value

    @field_validator("public_key")
    @classmethod
    def valid_public_key(cls, value):
        if fullmatch(r"[a-fA-F0-9]{64}", value) is None:
            raise ValueError("Ed25519 public key required")
        return value.lower()

    @model_validator(mode="after")
    def valid_mapping(self):
        if set(self.channels) != set(CHANNELS) or not all(
            snowflake(v) for v in self.channels.values()
        ):
            raise ValueError("All ten channel ID mappings are required")
        if any(not snowflake(v) for v in self.authorized_users + self.authorized_roles):
            raise ValueError("Invalid authorized identity")
        if not self.authorized_users and not self.authorized_roles:
            raise ValueError("At least one authorized user or role is required")
        if set(self.preferences) - set(CATEGORIES) or self.preferences.get("CRITICAL") is False:
            raise ValueError("Critical alerts cannot be disabled")
        return self


def verify_interaction(public_key, timestamp, signature, raw, now):
    """Verify exact raw bytes before parsing. Reject stale/replayed timestamps."""
    try:
        if not isinstance(timestamp, str) or not timestamp.isdecimal() or len(timestamp) > 12:
            return False
        if abs(now.timestamp() - int(timestamp)) > 300 or len(raw) > 65536:
            return False
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_key)).verify(
            bytes.fromhex(signature), timestamp.encode() + raw
        )
        return True
    except (InvalidSignature, ValueError, TypeError):
        return False


def auto_mode_holds(payload):
    """The recorded refusal reasons that a trader is told about; the rest is waiting."""
    reasons = payload.get("reasons")
    return [code for code in AUTO_MODE_HOLDS if isinstance(reasons, list) and code in reasons]


def event_projection(event, incident=None, facts=None):
    """Small allowlisted projection; arbitrary event payloads never leave OpenAlgo.

    ``facts`` are what the store looked up in the records the event names.
    """
    kind, data, facts = event.kind, event.payload, facts or {}
    if not isinstance(data, dict):
        return None
    mode, category, route = "PAPER", "STATUS", "bot-status"
    detail = {}
    if kind in ("safety_incident", "safety_acknowledged", "safety_resolved"):
        if incident is None or incident.user_id != event.user_id:
            raise ValueError("Invalid incident projection")
        mode = incident.mode
        category = "CRITICAL" if incident.severity == "CRITICAL" else "WARNING"
        route = "critical-alerts" if category == "CRITICAL" else "system-warnings"
        detail = {
            "incident_id": incident.id,
            "code": incident.code,
            "status": data.get("status", incident.status),
            "auto_mode_held": facts.get("auto_mode_held"),
        }
    elif kind == "paper_fill_verified":
        category, route = "TRADE", "paper-trades"
        detail = {key: data.get(key) for key in ("order_id", "side", "quantity", "price", "fees")}
        detail |= {key: facts.get(key) for key in ("contract", "total", "net", "exit_reason")}
    elif kind == "shadow_activity":
        mode, category, route = "SHADOW", "TRADE", "shadow-trades"
        detail = {key: data.get(key) for key in ("shadow_id", "activity", "additive", "net")}
    elif kind == "report_generated":
        category = "REPORT"
        route = (
            "monthly-summary" if data.get("kind") in ("MONTH_END", "MILESTONE") else "daily-summary"
        )
        detail = {
            "report_id": data.get("report_id"),
            "report_kind": data.get("kind"),
            "period_key": data.get("period_key"),
        }
    elif kind in (
        "PROFIT_LOCK_ACTIVATED",
        "PROFIT_FLOOR_ACTIVATED",
        "profit_lock_activated",
        "MONTHLY_LOSS_LOCKED",
        "MONTHLY_PROFIT_LOCKED",
        "COOLDOWN_SCHEDULED",
        "trailing_stop_updated",
        "TRAILING_STOP_UPDATED",
        "PROFIT_FLOOR_UNREPRESENTABLE",
    ):
        category, route = "RISK", "risk-management"
        detail = {
            key: data.get(key)
            for key in (
                "token",
                "stop_price",
                "month",
                "realized_net",
                "stop_before",
                "stop_after",
                "estimated_net",
                "floor_net",
                "activation_net",
                "bid",
                "bid_size",
                "source_time",
            )
        }
        detail["contract"] = facts.get("contract")
    elif kind == "discord_test":
        detail = {"code": "OPERATOR_TEST"}
    elif kind in ("start", "pause", "stop", "kill-switch", "configuration", "mode_changed"):
        source = data.get("source")
        detail = {
            "revision": data.get("revision"),
            "control": kind,
            "source": source if source in ("user", "auto") else None,
            "auto_mode_held": facts.get("auto_mode_held"),
        }
    elif kind == "auto_mode" and data.get("enabled") is False and data.get("source") == "system":
        # The trader's own switch needs no message; OpenAlgo turning it off does.
        category, route = "WARNING", "system-warnings"
        detail = {"reason": data.get("reason")}
    elif kind == "auto_start_refused" and auto_mode_holds(data):
        category, route = "WARNING", "system-warnings"
        detail = {"reasons": auto_mode_holds(data)}
    elif kind in (
        "data_blocked",
        "reconciliation_blocked",
        "configuration_incompatible",
        "notification_worker_outage",
    ):
        category, route = "WARNING", "system-warnings"
        # Provider exception text and configuration values are never projected.
        detail = {"code": kind.upper()}
    else:
        return None
    occurred = (
        event.created_at.replace(tzinfo=UTC)
        if event.created_at.tzinfo is None
        else event.created_at
    )
    return route, {
        "schema_version": 1,
        "event_id": event.id,
        "kind": kind,
        "mode": mode,
        "severity": category,
        "occurred_at": occurred.isoformat(),
        **detail,
    }


def message_payload(envelope, settings, delivery_id):
    critical = envelope.get("severity") == "CRITICAL"
    ping = critical and envelope.get("kind") in ("safety_incident", "incident_reminder")
    role = settings.critical_role if ping else None
    mentions = {**NO_MENTIONS, "roles": [role] if role else []}
    return {
        "content": f"<@&{role}>" if role else "",
        "allowed_mentions": mentions,
        "nonce": str(delivery_id),
        "enforce_nonce": True,
        "embeds": [render(envelope)],
    }


def command_definitions():
    definitions = [
        {
            "name": name,
            "description": f"Read NIFTY {name}",
            "type": 1,
            "default_member_permissions": "0",
            "dm_permission": False,
        }
        for name in COMMANDS
    ]
    for item in definitions:
        if item["name"] == "report":
            item["options"] = [
                {"type": 1, "name": period, "description": f"Latest {period} report"}
                for period in ("daily", "monthly")
            ]
        if item["name"] == "ack":
            item["description"] = "Acknowledge an incident; never resolves it or changes trading"
            item["options"] = [
                {
                    "type": 3,
                    "name": "incident-id",
                    "description": "Incident ID",
                    "required": True,
                    "min_length": 1,
                    "max_length": 10,
                }
            ]
    return definitions


class _Refused(Exception):
    """Discord answered that the bot may not look: a problem to fix, not an outage."""


class DiscordREST:
    """Fixed official API origin. All requests have a deadline and refuse redirects."""

    def __init__(self, token, client=None):
        if not token or len(token) > 256 or any(c.isspace() for c in token):
            raise ValueError("Discord token unavailable")
        if client is None:
            from utils.httpx_client import get_httpx_client

            client = get_httpx_client()
        self.client, self.token = client, token

    def request(self, method, path, **kwargs):
        return self.client.request(
            method,
            "https://discord.com/api/v10" + path,
            headers={
                "Authorization": "Bot " + self.token,
                "User-Agent": f"DiscordBot (https://github.com/marketcalls/openalgo, {VERSION})",
            },
            timeout=5,
            follow_redirects=False,
            **kwargs,
        )

    def validate(self, settings):
        """Verify bot membership and effective permissions, including overwrites.

        A refusal by Discord is a problem to fix and is returned. Anything else that
        is not an answer raises, and can be asked again.
        """

        def get(path):
            response = self.request("GET", path)
            if response.status_code == 401:
                raise _Refused("TOKEN_REFUSED")
            if response.status_code in (403, 404) and path.startswith("/guilds/"):
                raise _Refused("BOT_NOT_IN_SERVER")
            if response.status_code != 200 or len(response.content) > 1048576:
                raise ValueError("Discord configuration verification unavailable")
            return response.json()

        try:
            me = get("/users/@me")
            member = get(f"/guilds/{settings.guild_id}/members/{me['id']}")
            roles = get(f"/guilds/{settings.guild_id}/roles")
            channels = get(f"/guilds/{settings.guild_id}/channels")
        except _Refused as refusal:
            return {"ready": False, "errors": [str(refusal)], "bot_id": None}
        role_ids = {settings.guild_id, *member.get("roles", [])}
        base = 0
        for role in roles:
            if role["id"] in role_ids:
                base |= int(role["permissions"])
        required = (1 << 10) | (1 << 11) | (1 << 14) | (1 << 15)
        errors, critical_permissions = [], 0
        for logical, channel_id in settings.channels.items():
            channel = next((c for c in channels if c["id"] == channel_id), None)
            if channel is None or channel.get("type") not in (0, 5):
                errors.append(logical + ":INVALID_CHANNEL")
                continue
            permissions = base
            overwrites = channel.get("permission_overwrites", [])
            if not base & (1 << 3):
                everyone = next((o for o in overwrites if o["id"] == settings.guild_id), {})
                permissions = (permissions & ~int(everyone.get("deny", 0))) | int(
                    everyone.get("allow", 0)
                )
                deny, allow = 0, 0
                for overwrite in overwrites:
                    if overwrite["type"] == 0 and overwrite["id"] in role_ids - {settings.guild_id}:
                        deny |= int(overwrite["deny"])
                        allow |= int(overwrite["allow"])
                permissions = (permissions & ~deny) | allow
                specific = next(
                    (o for o in overwrites if o["type"] == 1 and o["id"] == me["id"]), {}
                )
                permissions = (permissions & ~int(specific.get("deny", 0))) | int(
                    specific.get("allow", 0)
                )
            if not base & (1 << 3) and permissions & required != required:
                errors.append(logical + ":MISSING_PERMISSIONS")
            if logical == "critical-alerts":
                critical_permissions = permissions
        if settings.critical_role:
            role = next((r for r in roles if r["id"] == settings.critical_role), None)
            if role is None or (
                not role.get("mentionable") and not critical_permissions & ((1 << 3) | (1 << 17))
            ):
                errors.append("CRITICAL_ROLE_UNMENTIONABLE")
        return {"ready": not errors, "errors": errors, "bot_id": me["id"]}

    def send(self, channel, payload, *, attachment=None):
        if not snowflake(channel):
            return {"outcome": "DEAD", "code": "INVALID_CHANNEL"}
        try:
            arguments = (
                {"json": payload}
                if attachment is None
                else {"data": {"payload_json": dumps(payload)}, "files": {"files[0]": attachment}}
            )
            response = self.request("POST", f"/channels/{channel}/messages", **arguments)
            bucket = self._bucket_evidence(response)
            if len(response.content) > 1048576:
                return {"outcome": "AMBIGUOUS", "code": "OVERSIZED_RESPONSE"}
            if response.status_code == 429:
                seconds = float(response.json().get("retry_after", 30))
                if not math.isfinite(seconds) or seconds <= 0:
                    seconds = 30
                return {
                    "outcome": "RETRY",
                    "code": "HTTP_429",
                    "retry_after": min(86400, max(1, math.ceil(seconds))),
                    "global": bool(response.json().get("global", False)),
                    "bucket_retry_after": min(86400, max(1, math.ceil(seconds))),
                    "bucket": bucket.get("bucket", "UNIDENTIFIED_ROUTE"),
                }
            if response.status_code in (200, 201):
                message_id = response.json().get("id")
                if snowflake(message_id):
                    return {
                        "outcome": "DELIVERED",
                        "code": "HTTP_ACCEPTED",
                        "message_id": message_id,
                        **bucket,
                    }
            if 400 <= response.status_code < 500:
                return {"outcome": "DEAD", "code": "HTTP_" + str(response.status_code)}
            # An HTTP 5xx or lost response may follow remote acceptance.
            return {"outcome": "AMBIGUOUS", "code": "REMOTE_OUTCOME_UNKNOWN"}
        except Exception as error:
            log_failure(logger, "NIFTY Discord delivery", error)
            return {"outcome": "AMBIGUOUS", "code": "TRANSPORT_OUTCOME_UNKNOWN"}

    @staticmethod
    def _bucket_evidence(response):
        bucket = response.headers.get("X-RateLimit-Bucket")
        if not isinstance(bucket, str) or fullmatch(r"[A-Za-z0-9_.:-]{1,128}", bucket) is None:
            return {}
        try:
            remaining = int(response.headers.get("X-RateLimit-Remaining", "1"))
            delay = float(response.headers.get("X-RateLimit-Reset-After", "0"))
            if remaining == 0 and math.isfinite(delay) and delay > 0:
                return {
                    "bucket": bucket,
                    "bucket_retry_after": min(86400, max(1, math.ceil(delay))),
                }
        except (ValueError, TypeError):
            pass
        return {"bucket": bucket}

    def edit_private_report(self, application_id, token, payload, attachment=None):
        """Edit the already-ephemeral original; never create a public follow-up."""
        if not snowflake(application_id) or not valid_interaction_token(token):
            return {"outcome": "DEAD", "code": "INVALID_INTERACTION"}
        try:
            arguments = (
                {"json": payload}
                if attachment is None
                else {
                    "data": {
                        "payload_json": dumps(
                            {**payload, "attachments": [{"id": 0, "filename": attachment[0]}]}
                        )
                    },
                    "files": {"files[0]": attachment},
                }
            )
            response = self.request(
                "PATCH",
                f"/webhooks/{application_id}/{quote_path(token, safe='')}/messages/@original",
                **arguments,
            )
            # Editing the original response is documented to answer 200 with the
            # message; any other success code is not an acknowledgement we can rely on.
            if response.status_code == 200:
                return {"outcome": "DELIVERED", "code": "PRIVATE_REPORT_ACCEPTED"}
            if response.status_code == 429:
                seconds = float(response.json().get("retry_after", 30))
                return {
                    "outcome": "RETRY",
                    "code": "HTTP_429",
                    "retry_after": min(86400, max(1, math.ceil(seconds))),
                }
            if 400 <= response.status_code < 500:
                return {"outcome": "DEAD", "code": "HTTP_" + str(response.status_code)}
            return {"outcome": "AMBIGUOUS", "code": "PRIVATE_REPORT_UNKNOWN"}
        except Exception as error:
            log_failure(logger, "NIFTY Discord private report delivery", error)
            return {"outcome": "AMBIGUOUS", "code": "PRIVATE_REPORT_UNKNOWN"}


def private_response(content):
    return {
        "type": 4,
        "data": {"flags": 64, "content": content[:1900], "allowed_mentions": NO_MENTIONS},
    }


def private_card(embed):
    return {
        "type": 4,
        "data": {"flags": 64, "content": "", "embeds": [embed], "allowed_mentions": NO_MENTIONS},
    }


def entry_status(store, user_id, state, runner, now):
    """What /status and /health say about new entries, and the codes of what blocks them.

    This only describes. Whether an entry may be made is decided at admission.
    """
    holds = ["SAFETY_INTERLOCK"] if store.safety_status(user_id)["entry_blocked"] else []
    holds += state["holds"]
    reason = runner.get("reason")
    if not runner.get("operational"):
        # An expired lease still holds the last thing its monitor was doing.
        holds.append(
            reason if str(reason).startswith("RUNNER_") else "RUNNER_LEASE_LOST",
        )
    if holds:
        return "Blocked", holds
    try:
        config = StrategyConfig.model_validate(state["configuration"])
    except ValueError:
        return "Blocked", ["CONFIGURATION_INCOMPATIBLE"]
    session = nifty_session(user_id, now, store=store)
    if session["status"] != "TRADING":
        return "Blocked", [session["status"]]
    opens, closes = session["window"]
    opens = max(opens, datetime.combine(opens.date(), config.entry_after, opens.tzinfo))
    cutoff = entry_cutoff(now, config, closes)
    if now >= cutoff or opens >= cutoff:
        return "Closed for today", []
    if now < opens:
        return f"Open from {clock(opens)}", []
    if state["entries_today"] >= config.max_daily_entries:
        return "Blocked", ["DAILY_ENTRY_LIMIT"]
    if runner.get("entries_ready"):
        return "On", []
    # The monitor's own reason moves on to waiting for a candle while a problem lasts.
    problem = runner.get("waiting_for") or reason or "NOT_ASSESSED"
    if problem == "AWAITING_NEXT_COMPLETED_ENTRY_BAR":
        return "On. Next check after the current 5-minute candle closes.", []
    return "Blocked", split(r"[,;] ", str(problem))


def command_response(store, user_id, settings, interaction, now):
    """Signed guild interactions still require explicit server-side authorization."""
    member = interaction.get("member") or {}
    actor = (member.get("user") or {}).get("id")
    roles = member.get("roles") or []
    data = interaction.get("data") or {}
    name = data.get("name")
    if (
        interaction.get("application_id") != settings.application_id
        or interaction.get("guild_id") != settings.guild_id
        or interaction.get("channel_id") not in settings.channels.values()
        or not (actor in settings.authorized_users or set(roles) & set(settings.authorized_roles))
        or name not in COMMANDS
        or interaction.get("type") != 2
    ):
        return private_response("Not authorized, or this command is not available here.")
    if name == "ack":
        options = data.get("options") or []
        value = (
            options[0].get("value")
            if len(options) == 1 and options[0].get("name") == "incident-id"
            else None
        )
        if not isinstance(value, str) or fullmatch(r"[1-9][0-9]{0,9}", value) is None:
            return private_response(
                "Enter the incident number shown in the safety alert, for example 12."
            )
        return store.discord_acknowledge(
            user_id, int(value), actor, interaction["id"], now, roles=roles
        )
    if name in ("status", "health"):
        state = store.discord_status_snapshot(user_id, now)
        runner = store.runner_status(user_id, now)
        entries, reasons = entry_status(store, user_id, state, runner, now)
        # Of the runner, only these reasons and the last check time leave through Discord.
        return private_card(status_reply(name, state["state"], entries, reasons, runner, now))
    if name == "position":
        return private_card(position_reply(store.positions(user_id)[:5], now))
    if name in ("today", "month"):
        from datetime import time, timedelta
        from zoneinfo import ZoneInfo

        local = now.astimezone(ZoneInfo("Asia/Kolkata"))
        day = local.date().replace(day=1) if name == "month" else local.date()
        start = datetime.combine(day, time(), tzinfo=local.tzinfo)
        snapshot = store.analytics_snapshot(
            user_id, start, max(start + timedelta(microseconds=1), now), limit=1
        )
        month = store.discord_status_snapshot(user_id, now)["month"]
        return private_card(results_reply(name, snapshot["metrics"], month, now))
    options = data.get("options") or []
    period = options[0].get("name") if len(options) == 1 else None
    if period not in ("daily", "monthly"):
        return private_response("Choose the daily or the monthly report.")
    return store.defer_discord_report(user_id, settings, interaction, period, now)
