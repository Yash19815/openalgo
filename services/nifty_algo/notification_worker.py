"""Bounded outbox dispatcher, run as a separate process from trading protection.

OpenAlgo starts it (see ``notification_process``), or a person does by hand.
No scheduler job, thread pool or bot gateway shares protection capacity.
Tests inject both providers; this module never sends at import time.
"""

import threading
from datetime import UTC, datetime
from uuid import uuid4

from database.nifty_notification_ops import LEASE, OPENALGO_OWNER
from utils.logging import get_logger

from .discord_bot import DiscordREST, DiscordSettings, message_payload
from .discord_messages import REPORTS, card
from .safe_logging import log_failure

logger = get_logger(__name__)

#: Why an email was not sent, by the exception type that ``send_email`` names. The
#: page words each code. No text of the mail server is ever stored.
EMAIL_REASONS = {
    "SMTPAuthenticationError": "SMTP_SIGN_IN_REFUSED",
    "SMTPSenderRefused": "SMTP_SENDER_REFUSED",
    "SMTPRecipientsRefused": "SMTP_RECIPIENT_REFUSED",
    "SMTPDataError": "SMTP_MESSAGE_REFUSED",
    "SSLCertVerificationError": "SMTP_CERTIFICATE_UNVERIFIED",
    **dict.fromkeys(
        (
            "SMTPConnectError",
            "SMTPServerDisconnected",
            "TimeoutError",
            "ConnectionRefusedError",
            "ConnectionResetError",
            "ConnectionAbortedError",
            "OSError",
            "SSLError",
            "gaierror",
        ),
        "SMTP_UNREACHABLE",
    ),
}


def email_result(sent, attempts):
    """The outcome of one ``send_email`` answer.

    Only an explicit acceptance is DELIVERED, and it says nothing about receipt. Only
    a failure that is explicitly safe to repeat is tried again. Anything else may have
    been sent and is held.
    """
    from .reports import backoff

    sent = sent if isinstance(sent, dict) else {}
    success, retry_safe = sent.get("success"), sent.get("retry_safe")
    if success is True and retry_safe is None:
        return {"outcome": "DELIVERED", "code": "SMTP_ACCEPTED"}
    if success is False and retry_safe is True:
        return {
            "outcome": "RETRY",
            "code": EMAIL_REASONS.get(str(sent.get("error_type")), "SMTP_SEND_FAILED"),
            "retry_after": int(backoff(attempts).total_seconds()),
        }
    return {"outcome": "AMBIGUOUS", "code": "SMTP_UNKNOWN"}


class PermissionCheck:
    """One permission check of one saved revision, on a thread of its own.

    The worker's cycle goes on meanwhile, so a slow Discord holds up neither the
    lease nor an alert. ``answer`` stays None when Discord gave none.
    """

    def __init__(self, transport, settings, revision):
        self.revision, self.answer = revision, None
        self._ask = lambda: transport.validate(settings)
        self.thread = threading.Thread(target=self._run, name="discord-check", daemon=True)
        self.thread.start()

    def _run(self):
        try:
            answer = self._ask()
            self.answer = {**answer, "errors": list(answer["errors"])}
        except Exception as error:
            log_failure(logger, "NIFTY Discord permission check", error)


class NotificationWorker:
    def __init__(
        self, store, user_id, *, transport=None, email=None, clock=None, with_openalgo=False
    ):
        self.store, self.user_id = store, user_id
        self.transport, self.email = transport, email
        self.clock = clock or (lambda: datetime.now(UTC))
        self.owner = ((OPENALGO_OWNER if with_openalgo else "") + uuid4().hex)[:32]
        self.check = None
        self.renewed_at = datetime.min.replace(tzinfo=UTC)

    def _renew(self, status="RUNNING"):
        """Take or renew the lease. False while another worker holds it."""
        now = self.clock()
        held = self.store.heartbeat_notification_worker(self.user_id, self.owner, now, status)
        if not held or now - self.renewed_at >= LEASE:
            # A check begun under a lease that was lost since does not count.
            self.check = None
        self.renewed_at = now
        return held

    def tick(self):
        if not self._renew():
            return {"status": "STANDBY"}
        try:
            self._check_permissions(self.clock())
            result = self._dispatch()
            self._report_due()
            self._renew("IDLE" if result["status"] == "IDLE" else "RUNNING")
            return result
        except Exception:
            self._renew("ERROR")
            raise

    def finish_check(self):
        """Wait for a check that no later cycle collects, and keep the lease meanwhile."""
        for _ in range(12):
            if self.check is None:
                return
            self.check.thread.join(5)
            if self._renew():
                self._check_permissions(self.clock())

    def close(self):
        self.store.heartbeat_notification_worker(self.user_id, self.owner, self.clock(), "STOPPED")

    def _check_permissions(self, now):
        """Collect a finished permission check, or begin the one that is due."""
        if self.check is not None:
            if not self.check.thread.is_alive():
                self.store.record_discord_check(
                    self.user_id, self.check.revision, self.check.answer, now, owner=self.owner
                )
                self.check = None
            return
        # One read: the token, the revision and whether Discord is on belong together.
        configuration = self.store.discord_configuration(self.user_id, secrets=True)
        if configuration is None or configuration["check"] not in ("WAITING", "UNREACHABLE"):
            return
        retry_at = (configuration["verification"] or {}).get("retry_at")
        if retry_at and now < datetime.fromisoformat(retry_at):
            return
        if not configuration["token"]:
            # The encryption keys changed. Raising here would hold up the email fallback.
            unreadable = {"ready": False, "errors": ["TOKEN_UNREADABLE"]}
            self.store.record_discord_check(
                self.user_id, configuration["revision"], unreadable, now, owner=self.owner
            )
            return
        self.check = PermissionCheck(
            self.transport or DiscordREST(configuration["token"]),
            DiscordSettings.model_validate(configuration["configuration"]),
            configuration["revision"],
        )

    def _dispatch(self):
        now = self.clock()
        configuration = self.store.discord_configuration(self.user_id, secrets=True)
        if configuration is None:
            return {"status": "NOT_CONFIGURED"}
        invalid = configuration["invalid"]
        if not invalid:
            settings = DiscordSettings.model_validate(configuration["configuration"])
            self.store.project_discord_notifications(self.user_id, now)
            self.store.project_shadow_notifications(self.user_id, now)
            self.store.project_routine_digests(self.user_id, now)
            self.store.schedule_incident_reminders(self.user_id, now)
        claim = self.store.claim_notification(
            self.user_id,
            now=self.clock(),
            owner=self.owner,
            revision=configuration["revision"],
            # Revoked or corrupt stored settings: nothing goes to Discord, and its
            # messages stay durable. A critical email does not depend on them.
            email_only=invalid,
        )
        if claim is None:
            if invalid:
                return {"status": "CONFIGURATION_INVALID"}
            discord_ready = settings.enabled and configuration["verified"]
            return {"status": "IDLE" if discord_ready else "CONFIGURATION_NOT_VERIFIED"}
        if claim["destination"] == "email_fallback":
            result = self.email(claim) if self.email else self._email(claim)
        else:
            transport = self.transport or DiscordREST(configuration["token"])
            channel = settings.channels.get(claim["destination"])
            payload = message_payload(claim["envelope"], settings, claim["id"])
            # An older version queued reports under the report's own kind.
            if claim["envelope"].get("severity") == "REPORT":
                try:
                    attachment = self._attachment(claim["envelope"].get("report_id"))
                    result = transport.send(channel, payload, attachment=attachment)
                except (OSError, ValueError, LookupError):
                    result = {"outcome": "DEAD", "code": "REPORT_ATTACHMENT_UNVERIFIED"}
            else:
                result = transport.send(channel, payload)
        self.store.notification_result(self.user_id, claim, result, self.clock())
        return {"status": result["outcome"], "delivery_id": claim["id"]}

    def _report_due(self):
        from .discord_bot import NO_MENTIONS

        config = self.store.discord_configuration(self.user_id, secrets=True)
        if config is None:
            return
        claim = self.store.claim_discord_report(
            self.user_id, self.clock(), owner=self.owner, revision=config["revision"]
        )
        if claim is None:
            return
        settings = (
            DiscordSettings.model_construct(**config["configuration"])
            if config.get("invalid")
            else DiscordSettings.model_validate(config["configuration"])
        )
        request = claim["payload"]
        authorized = (
            settings.enabled
            and claim["application_id"] == settings.application_id
            and request["guild_id"] == settings.guild_id
            and request["channel_id"] in settings.channels.values()
            and (
                request["actor"] in settings.authorized_users
                or set(request["roles"]) & set(settings.authorized_roles)
            )
        )
        title, text, attachment = "Report not attached", None, None
        if not authorized:
            title, text = (
                "Report not available",
                "You are no longer allowed to use this command here.",
            )
        elif request.get("report_id") is None:
            title, text = "Report not available", f"There is no report to send yet. {REPORTS}"
        elif request["limit"] <= 0:
            text = f"The bot may not attach files here. {REPORTS}"
        else:
            try:
                attachment = self._attachment(request["report_id"])
                if len(attachment[1]) > request["limit"]:
                    attachment = None
                    text = f"The report is too large to attach here. {REPORTS}"
                else:
                    title, text = "Report ready", "The report is attached."
            except (OSError, ValueError, LookupError):
                text = f"The report file could not be checked. {REPORTS}"
        payload = {
            "content": "",
            "embeds": [card(title, [text], self.clock())],
            "allowed_mentions": NO_MENTIONS,
            "attachments": [],
        }
        transport = self.transport or DiscordREST(config["token"])
        result = transport.edit_private_report(
            claim["application_id"], claim["token"], payload, attachment
        )
        self.store.finish_discord_report(self.user_id, claim, result, self.clock())

    def _attachment(self, report_id):
        from hashlib import sha256

        from .reports import resolve_report_path

        row = self.store.report(self.user_id, report_id)
        if row is None or row["generation_status"] != "GENERATED" or not row["path"]:
            raise LookupError("Report unavailable")
        path = resolve_report_path(self.store.report_dir, row["path"])
        if path.stat().st_size > 8 * 1024 * 1024:
            raise ValueError("Report exceeds attachment bound")
        with path.open("rb") as stream:
            data = stream.read(8 * 1024 * 1024 + 1)
        if len(data) > 8 * 1024 * 1024 or sha256(data).hexdigest() != row["sha256"]:
            raise ValueError("Report verification failed")
        return (row["filename"], data, "application/pdf")

    def _email(self, claim):
        from utils.db_sessions import session_cleanup

        from .reports import _default_recipient, _default_send, _default_smtp_settings, smtp_ready

        try:
            with session_cleanup():
                settings = _default_smtp_settings()
                recipient = _default_recipient(self.user_id)
        except Exception as error:
            log_failure(logger, "NIFTY SMTP settings", error)
            return {"outcome": "RETRY", "code": "SMTP_SETTINGS_UNREADABLE", "retry_after": 60}
        if not smtp_ready(settings):
            return {"outcome": "RETRY", "code": "SMTP_NOT_CONFIGURED", "retry_after": 60}
        if not recipient:
            return {"outcome": "RETRY", "code": "RECIPIENT_UNAVAILABLE", "retry_after": 60}
        try:
            envelope = claim["envelope"]
            sent = _default_send(
                recipient,
                "NIFTY critical safety incident",
                "\n".join(f"{key}: {value}" for key, value in envelope.items()),
                smtp_settings=settings,
                timeout=5,
                redact=True,
                skip_name_lookup=True,
            )
            return email_result(sent, claim["attempts"])
        except Exception as error:
            log_failure(logger, "NIFTY SMTP fallback", error)
            return {"outcome": "AMBIGUOUS", "code": "SMTP_UNKNOWN"}


def openalgo_is_gone():
    """OpenAlgo holds the other end of this process's standard input and sends nothing.

    A closed pipe means it asked this worker to stop, or that it was killed.
    """
    import sys

    if sys.platform == "win32":
        import _winapi
        import msvcrt

        try:
            _winapi.PeekNamedPipe(msvcrt.get_osfhandle(0), 0)
        except OSError:
            return True
        return False
    import select

    return bool(select.select([0], [], [], 0)[0])


def main():
    import argparse
    import os
    import signal
    import time

    from dotenv import load_dotenv

    from database.engine_factory import create_db_engine
    from database.nifty_algo_db import NiftyStore

    parser = argparse.ArgumentParser(
        description="Separate NIFTY notification dispatcher; never places orders"
    )
    parser.add_argument("--user", required=True, help="Existing OpenAlgo username")
    parser.add_argument("--once", action="store_true")
    parser.add_argument(
        "--with-openalgo", action="store_true", help="Used by OpenAlgo itself: stop when it stops"
    )
    args = parser.parse_args()
    load_dotenv()
    engine = create_db_engine(os.environ["DATABASE_URL"])
    store = NiftyStore(engine)
    store.initialize()
    worker = NotificationWorker(store, args.user, with_openalgo=args.with_openalgo)
    stopping = False

    def stop(_signal, _frame):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    def told_to_stop():
        return stopping or (args.with_openalgo and openalgo_is_gone())

    try:
        while not told_to_stop():
            try:
                worker.tick()
                if args.once:
                    worker.finish_check()
            except Exception as error:
                # Provider errors cannot print credentials or untrusted response bodies.
                log_failure(logger, "NIFTY notification cycle; durable records retained", error)
            if args.once:
                break
            for _ in range(5):
                if not told_to_stop():
                    time.sleep(0.2)
    finally:
        from utils.httpx_client import cleanup_httpx_client

        try:
            worker.close()
        finally:
            cleanup_httpx_client()
            engine.dispose()


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        # A traceback on the console could show settings or provider text.
        log_failure(logger, "NIFTY notification worker", error)
        raise SystemExit(1) from None
