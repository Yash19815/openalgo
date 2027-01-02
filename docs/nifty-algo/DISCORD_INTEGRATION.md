# Discord Notification and Monitoring Center

This is a dedicated bot using Discord API v10 and signed HTTP interactions,
not per-channel webhooks. It uses the existing HTTPX client, cryptography,
NIFTY outbox and SMTP integration. No new package or environment variable is
required. Credentials use the existing auth Fernet encryption.

## Setup

1. Create an application and bot in the Discord Developer Portal. Retain its
   application ID, public Ed25519 key and bot token server-side.
2. Invite the bot to a private server with `bot` and `applications.commands`
   scopes. Grant View Channel, Send Messages, Embed Links and Attach Files in
   each destination. No privileged gateway intent or trading permission is used.
3. Create ten private destinations: `critical-alerts`, `system-warnings`,
   `bot-status`, `live-trades`, `paper-trades`, `shadow-trades`, `risk-management`,
   `daily-summary`, `monthly-summary`, `research-insights`.
4. In NIFTY Connections & Setup, open Discord Notification Center. Enter IDs,
   not channel names; configure all ten mappings, authorized user/role IDs and
   optional critical-alert role. Make that role mentionable in the critical
   destination. Arbitrary users, roles, everyone and here are not allowed mentions.
5. Turn on "Send notifications to Discord" and save. OpenAlgo then checks the bot's
   membership and channel permissions by itself, and the page shows the result or a
   list of what to fix. Renames do not affect ID routing.
6. Configure the application's HTTPS interactions URL as
   `/api/nifty-algo/discord/interactions/APPLICATION_ID` on your OpenAlgo origin.
   Only this route is CSRF exempt; every request, including PING, needs a valid
   Ed25519 signature over the timestamp and exact body. Keep server time synced.
7. Register read-only commands from the authenticated dashboard. Discord server
   integration permissions must also allow the intended users/roles to invoke
   commands; server-side OpenAlgo authorization is still required.
8. Nothing has to be started by hand. See "The message service" below.
9. Queue a dashboard test message. Inspect durable attempt status; enqueue
   acceptance alone is not delivery. Test critical Discord failure and Gmail
   fallback in a controlled environment before operational acceptance.

The worker reads the existing DATABASE_URL and auth-encryption environment.
Preserve API_KEY_PEPPER and FERNET_SALT with backups. Rotation uses a replacement
token submitted through the authenticated application. Tokens never return to
the browser, events, reports or provider-error payloads.

## The message service

Messages are sent by a process of their own, `services/nifty_algo/notification_worker.py`.
OpenAlgo starts it while Discord is turned on and stops it when you turn Discord off or
stop OpenAlgo. Critical alert emails that are still waiting are finished first, as
described under "When Discord is turned off". This works with `uv run app.py` on Windows and with gunicorn and Docker on
Linux. It never delays startup or trading.

- **If it stops unexpectedly**, OpenAlgo starts it again after 2 seconds, then 10, 30 and
  120 seconds, then every 5 minutes. `log/errors.jsonl` records the exit code.
- **If OpenAlgo is killed**, the service notices and ends by itself.
- **The Discord page shows** whether it is running, who started it, when it was last seen,
  and the reason when it is not running.
- **Its errors** go to `log/errors.jsonl`. It does not write to the daily log file that
  `LOG_TO_FILE` turns on.

**To start it yourself**, set `NIFTY_DISCORD_WORKER_AUTOSTART = 'FALSE'` in `.env`, restart
OpenAlgo and run:

```bash
uv run --no-sync python -m services.nifty_algo.notification_worker --user YOUR_USERNAME
```

`--once` runs one cycle. OpenAlgo never stops a service it did not start: one that you
started by hand keeps running when Discord is turned off. It then sends waiting critical
alert emails and nothing to Discord until it is turned on again. While it runs, OpenAlgo starts no second one.

**Only one service sends at a time.** The active one holds a lease in its heartbeat row,
renews it every cycle and loses it 30 seconds after it stops renewing. Any other one waits.
The lease is checked again inside the transaction that claims a message. The lease does not
prove that a message was not sent: the claim does, as described under "Delivery and
escalation". A message whose outcome is unknown after a takeover is held and never sent
again by itself.

## When Discord is turned off

- **Nothing new goes to Discord.** Queued messages stay where they are, the permissions are
  not checked, and a report someone asked for in Discord is not answered. Such a request
  ends after 14 minutes, or is answered if you turn Discord on again before that.
- **Critical alert emails that are already waiting are still sent.** They depend neither on
  Discord being on or verified, nor on the saved Discord settings being valid. OpenAlgo
  keeps the service running through every scheduled retry, also after a restart, and stops
  it once no such email is left. The page then says "Running for emails only".
- **An email stops waiting** when the mail server took it, when it failed five times, or
  when its result is unknown, as described under "When a critical alert email fails".
- **A critical message that was being sent to Discord when its worker died** keeps the
  service running too. Its claim ends after 60 seconds and becomes one email, as before.
- **No other email is added.** A critical alert that never reached a Discord attempt is not
  emailed, and waits until Discord is on again.
- With automatic start turned off, or a service started by hand, nothing above is started or
  stopped by OpenAlgo.

## When a critical alert email fails

- **It counts as sent only when the mail server said it accepted it.** That does not show
  that it arrived or that anyone read it, and it acknowledges no incident.
- **It is tried again when it was definitely not sent**: the mail server could not be
  reached, or it refused the sign-in, the sender, the recipient or the message. There are
  five attempts, with pauses of 1, 2, 4 and 8 minutes, the same as for report emails. A
  restart or a takeover keeps the count and the pause. Missing mail settings or a missing
  account email address are tried every minute, also five times.
- **It is held when nobody can know whether it was sent**: the connection broke after the
  message went out, or the result made no sense. It is never sent again by itself. Check
  your inbox, and the incident on the page.
- **The page says why.** "Recent notification attempts" shows each attempt with what to do,
  such as checking the SMTP password in Profile. "Failed and unconfirmed messages" lists an
  email that was given up or is held.
- **An email that was given up is not sent again**, also not after you correct the mail
  settings, and the page has no button for it. Corrected settings count from the next
  attempt on, without a restart. Look at the incident on the page instead.
- The stored result and the log hold only a fixed reason. They never hold the address, the
  password or the words of the mail server.

## When settings change while messages are being sent

- **A message is claimed only with the current settings.** The worker names the settings
  revision it read. The transaction that claims a message compares it with the saved one
  and reads there whether Discord is on and verified. If the settings changed or are gone,
  nothing is claimed and the message stays as it was. The worker reads the new settings on
  its next cycle, about a second later. Private report requests are claimed the same way,
  so the new settings decide who may receive a report.
- **Critical alerts** are sent once the new settings are verified. A Gmail fallback that is
  already queued does not wait for that and goes out on the next cycle.
- **A category you turn off** is no longer queued for new events. Messages of that category
  that are already queued are still sent, once the new settings are verified. Critical
  alerts cannot be turned off.
- **Limit: a message that was already claimed cannot be recalled.** It is sent with the
  settings it was claimed with, even if you save new ones a moment later. Its result is
  recorded as usual. If the result is uncertain, it is held and not tried again with the new
  settings. Only a message that Discord definitely refused for now is tried again, with the
  settings current at that time.

## When the bot permissions are checked

- **After every save with Discord turned on.** Saving makes no Discord request. The message
  service checks the saved settings on its next cycle, and no message is sent until they are
  verified.
- **A critical alert raised while the permissions are not verified waits too, and is not
  emailed.** The Gmail fallback starts only after a Discord attempt failed or its result is
  unknown. Fix a problem shown on the page soon.
- **Again by itself when Discord could not be reached**, after 30 seconds, then 1, 2 and 5
  minutes, then every 15 minutes.
- **Not again when Discord answered with a problem.** The page says what to do. Fix it, then
  press "Verify bot permissions".
- **Not after a restart or an update.** The result belongs to the saved settings. A result
  for older settings never counts for newer ones.
- **Only the active service stores what its own check found.** The lease, its expiry and the
  settings revision are checked inside the transaction that stores the result. A service
  that was replaced or stopped, or whose lease ran out during the check, stores nothing: not
  a success, a problem or a failed attempt. The active one checks again. "Verify bot
  permissions" needs no lease, and an automatic check never replaces its result.

Without a running message service nothing is checked automatically. The page says so, and
"Verify bot permissions" works without it.

## What a message looks like

Every message has a short title, a few plain lines and a footer. For example:

```text
Trade closed
Sold NIFTY 5 Jan 25150 CE.
Quantity: 65
Price: ₹182.50
Total: ₹11,862.50
Charges: ₹62.10
Net profit after all charges: ₹412.35
Reason: Target reached
Sandbox | 1 Jan, 9:35 AM
```

- The footer names the account and the time of the event in IST. Research trades say
  "Research only, no trade placed".
- Trade facts come from the recorded order and trade. A value that was not recorded is
  left out. Only the total is worked out: recorded price times recorded quantity.
- Start, pause, stop, kill switch and settings messages say whether you or Auto mode did
  it. They say nothing about it when that was not recorded.
- Green is a trade closed in profit. Red is a losing trade or a critical alert. Amber is
  a warning. Everything else is blue. The words say the same without the colour.
- Safety alerts show the incident number for `/ack`. No other internal number, code,
  settings value or UTC time is shown.
- OpenAlgo also tells you when Auto mode turns itself off, and when it cannot start
  because of the kill switch, the daily loss lock or an open safety alert. The same cause
  is told once until the strategy starts. Ordinary waiting sends nothing.

`services/nifty_algo/discord_messages.py` holds all the wording. Messages queued in the
older format use it too.

## New entries in `/status` and `/health`

- **On. Next check after the current 5-minute candle closes.** The strategy is running and
  nothing is wrong. OpenAlgo checks for a trade once per 5-minute candle.
- **On.** The same, just after a check passed.
- **Open from** a time, or **Closed for today.** The strategy is running, but the time is
  outside the saved entry window. An early market close is counted.
- **Blocked**, with the reason. The strategy is paused or stopped, a limit or safety alert
  holds entries, the day's entry is already made, the market is closed for the day, the
  monitor is not connected, or market data, history or the put-call ratio is missing.

These replies only describe. Whether a trade may open is decided by the strategy as before.

## Which events are sent

- **Discord turned on for the first time:** messages begin with the next event. Earlier
  events, research trades and research results are not sent. A critical incident that is
  still open keeps its normal reminders.
- **Discord turned on again:** what happened while it was off is not sent, except safety
  incidents that are still open.
- **More than one hour old:** a waiting message gets the final status `EXPIRED`. It is
  not sent, retried or listed as a failure. Critical alerts, reports and safety incidents
  that are still open are exempt, and so is a message you send again yourself. The worker
  applies this before each send, also while Discord is off or not verified, so it clears
  old messages from before this rule.

## Commands and authorization

`/status`, `/position`, `/today`, `/month`, `/health`, `/report daily`,
`/report monthly` and `/ack incident-id` form the entire allowlist. Guild,
application, channel and authorized user or role are checked server-side.
Financial replies are ephemeral. Read-only commands issue SELECTs only. `/ack`
is idempotent by interaction identity and changes only incident acknowledgement.
It cannot resolve, trade, resume, switch mode, change settings or modify stops.
Report commands defer with an ephemeral response (`type=5`, `flags=64`). The
separate worker edits only that original private response; it never creates a
public follow-up. It rechecks owner, guild, channel and current user/role approval,
then verifies the owned archived PDF hash. Attachments require Attach Files and
fit both the signed interaction allowance and the worker's 8 MiB bound. Missing,
oversized or corrupt reports produce a private authenticated-application fallback.
Continuation tokens are encrypted, expire after 14 minutes and are scrubbed on
terminal outcomes. An abandoned in-flight edit becomes ambiguous and is not replayed.
Tokens remain opaque strings and are percent-encoded as one URL path segment;
their alphabet is not assumed and their raw values are never logged.
Initial handling performs no provider call or PDF read. SQLite lock retries share
a one-second context-local deadline across signature-settings reads and command
handling. The normal short C timeout and cooperative polling remain in place;
other ledger writers retain their normal 15-second retry budget. PostgreSQL report
queue locking retains its server-side 500 ms timeout. The public interaction
route applies deployment-wide limits of 20 requests/second and 120/minute before
owner lookup or signature work. A constant limiter key bounds storage even when
callers vary application IDs. PING still requires a valid signature.
Real deployment must still demonstrate Discord's three-second
acknowledgement deadline and 15-minute continuation lifetime.

Both `nifty_algo_discord_settings.token_encrypted` and
`nifty_algo_discord_report_request.token_encrypted` use auth Fernet and participate
in SQLite salt and pepper migrations. Report requests have the composite key
`(user_id, interaction_id)`; settings use string `user_id`. Neither migration
promotes unknown NIFTY ciphertext to plaintext. Stop the app, proxy and optional
workers and retain matched database/.env backups before rotating keys. Caught
salt-migration failures restore the previous settings file and roll back the DB,
and the app then starts on the legacy salt the two still agree on and retries
the migration on the next start. Startup stops only if that restore itself
fails. A process or host crash between the two commits still requires backup
recovery.
Automatic salt migration remains SQLite-only; other backends require an explicit
operator migration. No production credential rotation is part of verification.

## Delivery and escalation

Committed safety/fill/risk/report/shadow events project into the existing durable
outbox. Only allowlisted fields are projected. Critical incident creation and
scheduled reminders mention only the configured critical role. Acknowledgements
and resolutions do not create additional role pings.

Shadow events keep a separate durable checkpoint and produce a bounded
60-second digest. Mirror activity is explicitly non-additive. The projector
does not change primary event counts, positions or P&L.

Routine trailing-stop changes and closed research opportunities also use durable
60-second digests, at most 50 source events and ten displayed details per cycle.
Research messages say that the studies follow the NIFTY price and do not show
option profit or loss. Previously queued trailing events are excluded, and so are
changes more than one hour old. No new event is written to the PAPER ledger
to notify independent research activity.

Unresolved incidents produce reminders at 2, 5 and 15 minutes, then the configured
bounded interval. Acknowledged incidents remain visibly unresolved and retain
safety escalation. Reminder identity is durable across restarts. Backlog
backpressure pauses projection/reminders without discarding source events.

An attempt is claimed before transport and recorded independently of provider
acceptance. Discord bucket headers schedule durable per-channel cooldowns;
destinations sharing a provider channel share its cooldown. Only a global 429
blocks all Discord channels. SMTP fallback retries do not block Discord.
Definite 4xx refusals become
dead letters; lost replies and 5xx become AMBIGUOUS, not assumed rejection.
Unknown sends are not blindly replayed. Reminders can still send new incident
updates. Critical failure also queues an independent Gmail fallback. SMTP and
Discord results never imply human acknowledgement or position recovery.

Worker heartbeats persist with a 30-second expiry, status and owner. The dashboard
reports stopped, error, missing and expired workers as not operational. A restart
after an expired heartbeat projects an outage warning once. This measures worker
availability, not trading safety or guaranteed remote delivery. Shutdown marks
the current worker stopped and releases the shared HTTP client and DB engine.

Authenticated, CSRF-protected operators may replay only owned DEAD deliveries
with a matching attempt count and definitive failed receipt. AMBIGUOUS deliveries
remain held. Attempts retain their original sequence; replay requests are audited.
Private report counts and durable normal attempt receipts remain inspectable.
`GET /api/nifty-algo/discord/failures` seeks through owned DEAD/AMBIGUOUS rows,
fifty per page, with optional exclusive `before` delivery ID and `next_before`.
The dashboard can inspect older failures even when newer deliveries fill the
recent-history list. No query can select another account. Replay uses POST
`/api/nifty-algo/discord/deliveries/<id>/replay` with matching `expected_attempts`
and `confirm=REPLAY_DEFINITELY_FAILED`, session and CSRF.

Existing Gmail PDF generation, archive, delivery claims and resend behavior are
preserved. The new worker releases scoped settings/user sessions before SMTP
and bounds network calls. HTTP clients are shared rather than created per send.

## External acceptance

The developer tests reach neither Discord nor Gmail. The critical alert email is tested
against a scripted mail server on the same computer. The owner reported one local run on
Windows with a real Discord server: start, permission check, message delivery, turning
Discord off and on, restart and Ctrl+C. The critical alert email has not been tried there.
The HTTP command response deadline, real permissions, provider delivery, fallback,
deployment supervision and operator receipt still need genuine validation.
Mocked acknowledgements cannot establish exactly-once remote delivery. This is
not a claim of Discord production acceptance or Live readiness.

Protocol references: [Discord interactions](https://docs.discord.com/developers/interactions/receiving-and-responding),
[message API](https://docs.discord.com/developers/resources/message),
[rate limits](https://docs.discord.com/developers/topics/rate-limits).
