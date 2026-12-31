# NIFTY ALGO setup and operation

Use the existing OpenAlgo installation and `/nifty-algo` route. No second
frontend, database server, broker account or Analyzer setting is needed.

## Paper-mode startup (the only supported mode)

Prerequisites before the first session:

- **Approved NSE calendar.** Upload the year's NSE trading-holiday PDF through
  the workspace calendar panel (`POST /api/nifty-algo/calendar/upload`, then
  review and `.../approve`). Entries refuse `CALENDAR_UNAPPROVED` until a
  version is approved; uploads are never auto-approved.
- **SMTP settings (reports only).** Configure SMTP under OpenAlgo settings
  (`settings_db`) and a user email for daily/milestone/month-end PDF delivery.
  Without it reports still generate and are listed, marked `SKIPPED_NO_SMTP`;
  `POST /api/nifty-algo/reports/<id>/resend` retries after SMTP is fixed.
  `DELIVERY_OUTCOME_UNKNOWN` means an acknowledgement was lost or a delivery
  claim expired after interruption. Automatic retry stops because the message
  may already be in the mailbox. Check the mailbox before requesting a manual
  resend. An SMTP acceptance followed by a failed `QUIT` remains `SENT`.
- **Native scheduler and market data.** The Python strategy host's APScheduler
  must be running (normal app startup) and the native Angel market-data
  connection authenticated with today's full NFO master downloaded.
- **Trading mode.** Default is PAPER. `GET /api/nifty-algo/mode` shows the
  mode, revision and masked Live readiness; LIVE stays `LIVE_NOT_READY` —
  the workspace cannot enable it.

Then:

1. Back up the existing main database through the normal OpenAlgo procedure.
2. Build production assets with the existing `npm run build --prefix frontend` command, then start the existing application with its declared Python/frontend environment.
3. Configure the native Angel market-data connection and download today's full NFO master.
4. Verify the OpenAlgo NFO calendar, source timestamps, genuine futures volume, and complete CE/PE expiry subscriptions.
5. Open the NIFTY workspace and review the migrated v2 configuration. Migration preserves history and pauses entries.
6. On the **Overview** section, select **Connect monitor**. This calls the authenticated, CSRF-protected `POST /api/nifty-algo/runner` endpoint and attaches four named jobs per user on the native scheduler: `:protect` every second, `:entries` and `:capture` every five seconds, `:reports` every minute.
7. Review readiness, five indicator states, PCR scope and rejection reasons. Start remains disabled until the backend's current readiness passes.
8. Start during the allowed session/window (entries 10:30–14:45 IST, flat by 15:10). New entries still require a newly completed qualifying bar and final atomic risk approval — at most one primary BUY per session, within the saved planned-loss limit (₹400 by default).

## Auto mode

Auto mode does step 8 for you on each trading day and stops the strategy afterwards.
It is off until you turn it on with the **Auto mode** switch beside the strategy
buttons on the **Overview** section. It runs on the server, so no page has to be open.

What it needs each day:

- OpenAlgo is running. If it starts late, entries start at the first assessment that
  passes every check.
- The broker is logged in. Auto mode does not log in for you.
- This year's NSE calendar is approved, and today's contract list is downloaded.

What it does:

- **Starts** entries between 09:15 IST and your last entry time (`entry_before`), once
  every startup check is ready. The entry window and every entry rule still apply.
- **Stops** the strategy after the last entry time, once no position and no order is
  open. It never closes a position. Stops, targets and the 15:10 exit work as before.

The line under the switch says what is happening today:

| Line | Meaning |
| --- | --- |
| Off | Nothing happens by itself. A reason is shown if a new strategy version turned it off. |
| Waiting for 09:15 | Today is a trading day and it has not opened yet. |
| Waiting for checks | A startup check is not ready. The reason follows, and it is tried again at each assessment. |
| Started at | Entries are on since that time. |
| Stopped at | Today's trading is over and Auto mode stopped the strategy. |
| Not starting today | The reason follows, such as a holiday or something you did. |

It does not start again on the same day after you pause, stop or save settings, or after
a safety incident or the daily loss lock. You can still press **Start entries**. The next
trading day starts normally. The kill switch, locks, cooldowns and incidents are never
cleared by Auto mode, so a kill switch blocks it until you deal with it.

Turning Auto mode off stops only future automatic starts and stops. It does not pause a
running strategy or touch a position. Use **Pause entries** or **Stop strategy** for that.
After a strategy update that changes its version, turn Auto mode on again yourself.

`GET /api/nifty-algo/auto-mode` returns the switch, its revision and today's status as
codes. `POST /api/nifty-algo/auto-mode` takes `enabled` and `revision`. Automatic starts
and stops are recorded in `nifty_algo_event` with the source `auto`.

## Controls and recovery

`POST /api/nifty-algo/strategy/start` checks revision, runner lease, data
readiness, configuration identity, reconciliation and persistent controls.
Pause/Stop/Kill disable entries; the attached protective monitor keeps running.
`POST /api/nifty-algo/positions/<token>/close` requests an owned paper exit;
it never reports a successful closure before a confirmed simulated fill.

The native scheduler must already be initialized. Its normal application
startup restores monitors for existing feature users, including paused or
killed users with exposure. A new process waits for a prior lease to expire,
reconciles durable state, warms indicators, and skips old signals. No generic
Python strategy upload is required. Stopping the whole application suspends
paper protection until recovery; shutdown itself does not flatten exposure.

Python strategy recovery and NIFTY recovery have separate failure boundaries.
A recoverable Python strategy error does not block NIFTY when the shared scheduler
is running. A failed owner attachment leaves its positions and ledger intact and
does not prevent other owners from recovering. Status and Start report failed
restoration as unavailable; successful attachment still begins unready until
reconciliation and fresh data qualify it. Repeated restoration reuses named jobs.
While Auto mode is on, a monitor that failed to attach is tried again every minute.

## Private files and backups

Runtime PDFs live in `db/nifty_reports/`; uploaded calendars live in
`db/nifty_calendar/`. Git excludes both roots, and the Docker build context already
excludes all `db/` content. Ignore rules do not protect files copied elsewhere or
files force-added to Git. No tracked artifact was found under either root during
the compliance review; existing files and records were retained.

The shipped `docker-compose.yaml` mounts `openalgo_db` at `/app/db`, preserving
both default directories across container replacement. Volume deletion, a new
Compose project name or an unmounted installation does not preserve them. The
application and both optional workers must use the same working directory and
storage mount. The default paths are relative to that directory, independent of
`DATABASE_URL`; moving the database alone does not relocate these files. Custom
constructor paths outside the mount have no deployment persistence guarantee.

Back up a consistent main database, both private directories, research archives,
and the protected `.env` containing matching `API_KEY_PEPPER` and `FERNET_SALT`.
Stop all writers or use a coordinated SQLite backup/snapshot; copying only a live
WAL-mode `.db` file can omit committed WAL data. A database-only backup cannot
restore report PDFs or calendar blobs. The supplied volume is persistence, not
a scheduled or off-host backup. No automatic complete-backup guarantee is made.
Keep backups private and verify restoration without using production credentials.
Report ownership, path confinement and SHA-256 verification remain mandatory.

## Market-data checks

A full expiry scope may exceed the broker's subscription quota. The runner
reports `FULL_PCR_SCOPE_EXCEEDS_NATIVE_SUBSCRIPTION_QUOTA` rather than treating
a partial window as PCR. Protective contract subscriptions take priority.
Missing OI/volume, unknown master freshness, skewed timestamps, failed
subscription acknowledgments and missing authentication all block entries.

Existing legacy exposure without recorded entry strength retains explicit
unavailable target/confidence fields and receives emergency protection.
Review and close it before resuming entries. Do not invent historical entry
strength or reset peak/stop state by editing current configuration.

Monitor orders, exposure, rejection events and the journal. Pending/expired
exits remain exposure until actual simulated fills occur. Back up the main
feature ledger and configuration history together. Database reads are bounded,
but durable records are retained; archival and retention remain operator work
before prolonged use. See TESTING.md and READINESS_REPORT.md for evidence and
real-market prerequisites. Linux worker rehearsal remains required.

Broker protocol reference: [Angel SmartAPI documentation](https://smartapi.angelone.in/docs/MarketData). The documented 1,000-subscription session quota is a capacity gate, not evidence that this installation has complete-expiry entitlement.

Legacy exposure with a recorded favorable peak retains that level as a conservative protective floor and requests a review exit. Missing entry confidence remains explicitly unavailable. Reconciliation never silently repairs inconsistent balances or invents fills.
