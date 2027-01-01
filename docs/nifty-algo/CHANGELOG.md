# NIFTY ALGO changelog

## Discord messages — 2027-01-01 (unreleased)

Trading behaviour, the strategy version, saved events, channel routing, retries, rate
limits and category preferences are unchanged. No schema change.

### Changed

- `services/nifty_algo/discord_messages.py` renders every message and command reply: a
  plain title, short lines and a footer with "Sandbox" (or "Research only, no trade
  placed") and the IST time. It performs no I/O. Codes use `report_labels.py`.
- The projection allowlist gains `contract`, `total`, `net`, `exit_reason`, `source`,
  `auto_mode_held`, `reason`, `reasons` and `report_kind`. They are looked up from the
  recorded order and trade. `total` is the recorded price times the recorded quantity.
- `/status` and `/health` describe new entries as on, open from a time, closed for today or
  blocked with a reason. A monitor that only waits for the next candle counts as on. The
  readiness rule, the API and the page are unchanged.
- `/month` no longer returns the configured profit target.

### Added

- Warnings for `auto_mode` turned off by OpenAlgo and for `auto_start_refused` because of
  `KILL_SWITCH`, `DAILY_LOCKOUT` or `SAFETY_INTERLOCK`. The same cause is told once until
  the strategy starts.
- The final delivery status `EXPIRED`.

### Fixed

- Enabling Discord moves every checkpoint to the newest record, so history is not sent.
- A queued message about an event more than one hour old is expired, not sent. Critical
  alerts, reports, open incidents and a manual "Send again" are exempt.
- Report messages are sent with their PDF. The report's own kind replaced the message
  kind in the envelope, so the worker never attached the file.

## Auto mode — 2026-12-31 (unreleased)

The server can start entries and stop the strategy by itself on each trading day. Off
by default. The strategy version, `version_id` values, entry and exit rules, limits and
the 30-second freshness rule are unchanged.

### Added

- An Auto mode switch per user, in its own table `nifty_algo_auto_mode`: on or off, a
  revision, the last change, and when it last started, stopped or was refused. It is
  not part of the strategy configuration.
- **Start.** From 09:15 IST until `entry_before` on a day `nifty_session` reports as
  TRADING, an assessment that leaves the runner ready sends the existing start action.
  Every start check is decided there, under the ledger lock. A refusal is tried again
  at the next assessment and recorded as `auto_start_refused` only when its reasons
  change. Entries start at most once a day.
- **Stop.** From `entry_before`, with no open position and no pending order, a running
  strategy is stopped through the existing stop action, once a day. It stops at that
  time even when the one entry of the day was used earlier. A paused or killed strategy
  is left as it is.
- **Same-day block.** A user pause, stop, saved settings, a kill switch or a safety
  incident at or after 09:15 blocks an automatic start until the next trading day. The
  daily loss lock refuses it through the existing start check. Auto mode clears none of
  them, and its own stop does not count as a user stop.
- A strategy version change turns the switch off with the reason
  `STRATEGY_VERSION_CHANGED`. Any trading mode other than PAPER makes it do nothing.
- `GET` and `POST /api/nifty-algo/auto-mode`, session-checked and CSRF-protected. The
  POST takes `enabled` and `revision`, and answers 409 `REVISION_CONFLICT` when the
  switch has changed since it was read.
- `nifty_algo_event` rows for control actions carry a `source`: `auto` or `user`.

### Monitoring after a restart

- Startup already attaches every user's monitor, and a broker login needs no attachment:
  the attached monitor uses the new session at its next assessment. A monitor that failed
  to attach at startup stayed off until someone chose Connect monitor. While Auto mode is
  on, it is now tried again every minute through `attach_runner`.

### Upgrade

- `upgrade/migrate_nifty_auto_mode.py` adds the table and is safe to run again. No saved
  setting changes.

## 0.11.0 — 2026-12-31 (unreleased)

Strategy 3.7.0. The put-call ratio counts the strikes near the money, and the planned
loss may be set higher. Both are paper-trading hypotheses. Neither has been shown to be
profitable.

### Changed

- The put-call ratio of the entry rule counts the ATM strike and `pcr_strike_window`
  strikes on each side of it, on the same expiry as before. The setting is a whole
  number from 2 to 20. The default of 4 makes 9 strikes.
- Reason: far strikes can outweigh the ones traded. On 31 December 2026 the whole chain
  gave 0.66 at 13:00. At 14:01, 2 strikes each side gave 1.35 and 5 gave 1.21. That is
  one day and two different times, not evidence that the new ratio predicts better.
- The NIFTY index quote is requested in the same call as the option chain, and ATM
  follows the existing `atm_reference` rule. The strikes stay fixed for that reading
  and are chosen again at the next one.
- Every strike in the window needs a CE and a PE with a valid quote. A reading fails,
  and is retried as before, with one of these reasons: `PCR_INDEX_PRICE_UNAVAILABLE`,
  `PCR_ATM_UNAVAILABLE`, `PCR_NEAR_STRIKE_MISSING`, `PCR_CONTRACT_MISSING`,
  `PCR_CONTRACT_ERROR` or `PCR_CALL_TOTAL_ZERO`. It never falls back to the whole chain
  or to fewer strikes.
- The strikes are consecutive 50-point steps. A gap in the list near the money fails
  the reading; it is not bridged with a strike farther out.
- The whole chain is still fetched. Each reading stores both ratios, both sets of call
  and put totals, the index price, the ATM strike and the strikes used. The whole-chain
  ratio is information only, and is stored as unavailable when a far quote failed.
- The page says how many strikes a reading covers and shows both ratios.
- The strength score keeps its formula and uses the ratio of the entry rule.
- `max_planned_loss` may be set from 0 to 1150 (was 900). The default stays 400 and
  `monthly_loss_limit` stays at most 10000. With the 8% stop, one lot of 65 fits up to
  an ask of about 204.30 at 1150, against 157.40 at 900.
- The PCR levels, the 10-minute schedule, every other entry rule, exits, lot rules, the
  daily loss lock, one trade a day and sandbox-only execution are unchanged.

### Upgrade

- A saved 3.6.0 configuration moves to 3.7.0 once no position is open and no order is
  pending. It keeps every value, including raised loss limits and the MACD limit, and
  gains `pcr_strike_window` 4. Entries are paused until you start them again. Older
  versions migrate as before, with the same addition. There is no database migration.
- 3.6.0 keeps its ceilings of 900 and 10000, and 3.1.0 to 3.5.0 keep 400 and 2000.
  Stored records of older versions keep the whole-chain ratio, their identity and
  their decisions, and do not gain the new setting.
- A reading is used only by the version and window it was taken for. After the upgrade,
  or after changing the window, a new reading is taken before an entry can be allowed.
- Recordings made for 3.6.0 cannot supply the put-call ratio of a 3.7.0 study.

### Not verified

- No reading has been taken from a real broker session with the index quote in the same
  request. The broker's reply states no time for the index price or the open interest.

## 0.10.0 — 2026-12-30 (unreleased)

Strategy 3.6.0. The age limit of the MACD crossover changes, and two loss limits may be
set higher. The new rule is a paper-trading hypothesis and has not been shown to be
profitable.

### Changed

- A MACD crossover has no maximum age by default. The latest crossover direction,
  the histogram side and, when its switch is on, the zero-line side must still match
  the SuperTrend direction.
- `crossover_freshness` may be null, the new default, meaning no limit. A whole
  number from 0 to 20 is a maximum age; the crossover candle is age 0. In Settings,
  leave "Oldest MACD crossover (candles)" empty for no limit.
- Reason: to collect paper trades faster. On 56 past days a limit of 5 candles gave
  exactly the same signals as the limit of 2, on 15 days. Without a limit there was a
  signal on 36 days. This counts signals, not results.
- Every other entry rule, the 10-minute put-call ratio, exits, other risk limits, lot
  rules, one trade a day and sandbox-only execution are unchanged.
- `max_planned_loss` may be set from 0 to 900 (was 400) and `monthly_loss_limit` from
  0 to 10000 (was 2000). The defaults stay 400 and 2000. The owner accepts a planned
  loss of up to 900 a trade in paper trading only.
- Reason: with the 8% stop, one lot of 65 fits a planned loss of 400 only up to an ask
  of about 63.65, and ATM options usually cost more. At 900 it fits up to about 157.40.
  A dearer option is still refused with `PLANNED_LOSS_LIMIT`, when the order is planned
  and again when it is filled.
- The same limit allows more lots of a cheaper option, within the unchanged lot rules.
- The strength method is unchanged. A crossover 3 or more candles old earns no
  recency points, so such an entry scores up to 10 points lower than a fresh one
  and may be allowed fewer lots.

### Upgrade

- A saved 3.5.0, 3.4.0 or older configuration moves to 3.6.0 once no position is
  open and no order is pending. A saved limit of 2 or more is removed; a stricter 0
  or 1 is kept. A 3.5.0 or 3.4.0 record keeps every other setting, including the
  zero-line switch. Entries are paused until you start them again. There is no
  database migration.
- Stored records of older versions keep their own limit, identity and decisions,
  and refuse a null limit.
- No saved loss limit is changed. Enter the new values on the Settings page. A saved
  3.6.0 record at 400 and 2000 keeps its identity.
- Versions 3.1.0 to 3.5.0 keep their ceilings of 400 and 2000. Moving an older record
  to 3.6.0 never brings in more than 400 and 2000.
- A monthly lock already in force stays until the next month, whatever the new limit.
- To keep the earlier rule, set the limit to 2 after the upgrade. A limit saved in
  3.6.0 is not changed again.

## 0.9.0 — 2026-12-29 (unreleased)

Strategy 3.5.0. Only the timing of the put-call ratio changes.

### Changed

- Take the put-call ratio every 10 minutes from 09:30 to 14:40 IST, on trading
  days, instead of once an hour.
- A reading is used until 10 minutes after the next one is due, never on another
  day. The 14:40 reading is used until the entry window closes.
- PCR levels, the contracts covered, the checks, the retry timing, entry and exit
  rules, risk limits and sandbox-only execution are unchanged.

### Upgrade

- A saved 3.4.0 configuration moves to 3.5.0 with every setting kept, once no
  position is open and no order is pending. Entries are paused until you start
  them again. There is no database migration.
- Stored 3.4.0 records keep their hourly readings and 15-minute allowance.
- The broker is asked for the whole expiry 32 times a day instead of 6. This has
  not been tried against a real broker session.

## 0.8.0 — 2026-12-25 (unreleased)

Strategy 3.4.0. The 3.4.0 PCR levels, the MACD zero line and the candle and volume
confirmation come from a secondary summary of the video. They are not verified
from the footage.

### Feature

- Take the put-call ratio at 09:30, 10:30, 11:30, 12:30, 13:30 and 14:30 IST
  with one request for the whole expiry. Before, one option without a fresh
  price made PCR unavailable and blocked every entry. A reading is used only
  when every contract is returned; a failed one is tried again after 20 seconds
  three times, then once a minute.
- A PCR from 1.0 to below 1.5 is now neutral: it blocks neither CE nor PE and
  earns no strength points. Below 1.0 still blocks CE, and 1.5 and above blocks PE.
- Require the MACD line on the trade's side of zero, and a close beyond the
  previous candle's high or low. Both existed as options and are now on by default.
- Add a volume rule: the latest closed 5-minute futures candle needs more volume
  than the average of the 20 before it. `volume_confirmation` switches it and
  `volume_lookback` sets its length.
- Show the PCR, when it was taken, when the next one is due and, when there is
  none, why and what to do, on the Overview and Signals sections.
- NIFTY Algo now looks like the rest of OpenAlgo. It uses the shared cards, tables,
  tabs and theme in light and dark; its own dark palette and side menu are gone.
  The sections are Overview, Signals, Positions, Performance, Research, Reports,
  Settings, Risk, Calendar and Setup, and old links still open the right one.
- Codes, record ids, hashes and raw data are no longer shown. Every reason and
  status is a sentence, amounts are grouped in lakh, profit and loss is signed, and
  times are IST. Unavailable, not set, pending and invalid values are never shown
  as zero. The exact profit or loss stays in its tooltip.
- The PDF reports and their email are redrawn as one set: headline figures first,
  right-aligned amounts, a total under the trades, table headers repeated on every
  page and page numbers. Sums are worked out before rounding to the paisa.

### Fix

- Accept an expiry in which some strikes list only a CE or only a PE. Every
  scheduled reading of such an expiry failed with `MASTER_UNIVERSE_INVALID`, so PCR
  stayed unavailable and entries stayed blocked. PCR is still total put OI over
  total call OI of every listed contract. The reading's log line now gives the
  number of unpaired strikes. Strategies up to 3.3.0 still require pairs.

### Upgrade notes

- The screens and reports show the same stored values as before. No calculation,
  order rule, API or table changed. Reports already made keep their old layout.
- Settings that are fractions are now entered as percentages: 8 for a stop loss that
  is stored as 0.08. What is stored is unchanged.
- Research times are entered in IST. They were entered in UTC before.
- Report files show amounts to the paisa. The data download keeps full precision.
- A saved 3.3.0 configuration moves to 3.4.0 once no position is open and no order
  is pending. The zero-line, candle and volume rules are switched on, every other
  setting is kept, and entries stay paused until you start them.
- Entries need more agreement than before, so expect fewer signals from the new
  gates and more from the neutral PCR band. 3.4.0 results are not comparable
  with 3.3.0 results.
- There is no PCR before the 09:30 reading completes. Shadow entries wait for it
  too. The primary entry window still starts at 10:30.
- `pcr_max_age` and `pcr_max_skew_seconds` affect only 3.3.0 and earlier.
- Recordings made before 3.4.0 hold no scheduled reading, so replaying one with
  3.4.0 rules shows PCR as unavailable.
- Exits, risk limits, sizing, charges and the entry window are unchanged. There is
  still no live order path, and no database migration to run.
- Not verified: a full expiry against a real Angel session, its duration and rate
  limits, and how often Angel leaves out OI, which is then reported as zero.

## 0.7.0 — 2026-11-25 (unreleased)

### Fix

- Add strategy 3.3.0 with approved SuperTrend 20/2 defaults, historical default
  loading, exposure-aware migration and explicit consent for ambiguous 10/3.
- Add structured length/factor settings and research factor overrides. Record
  effective configuration with each new decision and indicator diagnostic.
- Preserve historical 10/3 parity and add independent 20/2 regressions.
- Activate the owner-approved version-pinned confidence method for 3.3.0,
  retaining historical v1 scoring, configuration identities and protection.
- Add durable bounded candle-publication retries, shared session completeness
  and calendar disagreement locks without blocking fresh protective PAPER sells.
- Preserve exchange quote/trade/receipt timestamp meanings through Angel's native
  cache, reject untyped depth freshness and record bounded allowlisted evidence.
- Filter report event queries and add an additive index. Retire source patchers
  without deleting historical code. No destructive retention is enabled.
- A day on which the approved and native calendars disagree is now recorded by
  the report scanner as an unknown session and rechecked, instead of being
  skipped. A protective PAPER sell is blocked only by a valid native window that
  excludes the time, never by an unreadable or disagreeing calendar.
- Record the reviewed concurrency guard on the assessment retry counter and add
  concurrent-claim, restart and retry-expiry regression tests. No behavior change.
- Saving a configuration of the same strategy version stays allowed while a
  position is held; a strategy-version change waits until no order is pending
  and no position is open.
- Upgrade notes: 3.2.0 configurations with omitted indicator keys become 3.3.0
  with SuperTrend 20/2 and entries paused. A stored explicit 10/3 stays 3.2.0
  and paused until reviewed on the settings page. 3.3.0 replays are not
  comparable with 3.2.0 replays. Charge inputs below the published floors refuse
  a new 3.3.0 entry.

## 0.6.0 — 2026-11-24 (unreleased)

### Feature

- Complete typed native analysis/execution recording, isolated deterministic
  financial A/B/C replay, immutable multi-session definitions and verified
  explicit recording archive/restore. Unsupported evidence continues to refuse P&L.
- Add authoritative PAPER versus independent Shadow comparisons, non-additive
  mirrors, recorded fill quality, protection coverage and approval-only research
  suggestions with existing ledger drilldowns and private exports.
- Add durable notification heartbeats, provider-bucket scheduling, bounded
  trailing/research digests, definite-dead-letter operator replay and deferred
  ephemeral report commands with verified owned PDF attachments.
- Apply the owner-approved OI cap within the existing volume contribution.
  All five selector weights and risk/strategy parameters remain unchanged.

### Fix

- Admit a MACD crossover only from the latest three completed 5-minute
  candles (ages 0, 1 and 2), as the strategy text says. Strategy 3.1.0
  compared `cross_age <= 3` and also admitted age 3. Strategy version is now
  3.2.0. A saved configuration migrates once, its window lowered to at most
  2, and the strategy is left paused until the trader starts it again.
  Stored 3.1.0 records still replay with their own rule but can no longer
  decide a new entry, and a configuration with a window above 2 is refused.
  Signals that relied on an age-3 crossover no longer qualify, and MACD
  recency scores up to 1.67 points lower at ages 1 and 2, which can size an
  entry one lot smaller. No new entry is permitted. See
  [MACD_THREE_CANDLE_WINDOW_2026-11.md](MACD_THREE_CANDLE_WINDOW_2026-11.md).
- Feed fresh source OI to PAPER selection. The PAPER depth reader dropped OI,
  so the approved OI-capped volume term was always zero there while replay
  used it, and the two could pick different contracts from the same snapshot.
  Both now read OI through one parser, only from the contract's own identified
  source record; missing or malformed OI stays missing, never zero. Weights
  (30/25/15/20/10) are unchanged. PAPER contract choice can differ from before.
- Use one ATM rule everywhere: the listed strike nearest to fresh spot, the
  lower one at the midpoint, and only while listed strikes bracket spot.
  Admission, the locked admission write, the fill and replay recompute it from
  today's verified master instead of reusing the selection label. A nearest
  strike on the far side of spot is no longer refused as OTM at admission; a
  contract the underlying moves away from is still refused (`OTM_PROHIBITED`),
  and without a verified master nothing is admitted or filled. More entries
  can now be admitted than before; none is OTM at the price used.
- A missing broker minute in an earlier session no longer blocks every signal
  for up to nine days. Only the continuous suffix after the latest gap is
  evaluated, never a repaired series, and the warm-up and every other gate
  apply to it unchanged. A gap in the session being evaluated still refuses.
- Refuse a current session whose first completed 5-minute candle does not start
  at the open (`SESSION_VWAP_INCOMPLETE`). A dropped opening bucket previously
  passed and started that session's VWAP late.

- Correct pytest application/SDK namespace separation while retaining packaged
  and legacy test helpers. Preserve all Python and operating-system CI cells.
- Bound Discord SQLite lock retries cooperatively, isolate runner restoration
  failures, rotate both encrypted Discord columns with their correct keys, and
  exclude private runtime files from ordinary staging and image builds.
- Register direct NIFTY page access, sanitize failure logs and trader messages,
  limit public interactions, and keep spot-cache failures from delaying exits.
  These are unreleased corrections; strategy and Live gates are unchanged.
- See [the compliance record](COMPLIANCE_REMEDIATION.md) for current verification,
  intentional terminology exceptions and the deferred database recommendation.

- Refuse future or corrupt replay evidence, unsupported identities, unobserved
  protection periods and unsafe split boundaries. Preserve unknown financial
  metrics and delivery outcomes instead of substituting zero or retrying blindly.
- Keep notification health reads on one released DB session; isolate provider
  and research work from trading protection. Extend offline regression and CI
  coverage. External feeds, delivery, deployment and forward PAPER remain
  acceptance requirements; no live-readiness claim is made.

## 0.5.0 — 2026-11-23 (unreleased)

### Fix

- Revalidate runner readiness age in status responses and report actual health
  through Discord, including paused/unavailable state, persisted monthly and
  cooldown holds, kill/daily locks and unreconciled accounts without writes.
- Validate every fallback contract against signal side and current metadata;
  allow liquid fallback candidates and recheck quote/price at locked admission.
- Require exit-side depth for the entire selected quantity at BUY fill.
- Persist idempotent critical incidents for unavailable held-position bids while
  retaining protective exit attempts. Include profit-lock transitions, existing
  control events and data warnings in sanitized Discord projections.
- Add corrective regression coverage and replace obsolete v2 risk/window text
  in strategy assumptions. Current verification is recorded separately from
  historical test evidence.

### Feature

- Added risk-approved Decimal weighted contract/quantity proposals, configurable
  weights, explicit missing-Delta coverage and stored scoring explanations.
- Extended owned realized analytics with trade inspection, sampled excursion
  and bounded stop-history evidence, post-exit sampling through effective close,
  and additional performance dimensions without another P&L ledger.
- Added immutable quote-coverage inspection results and receipt-time replay
  controls. Incomplete execution data continues to refuse financial backtests.
- Added a dedicated Discord REST bot, encrypted configuration, signed authorized
  monitoring commands, durable attempts/reminders, independent Gmail fallback
  and a management panel. Delivery uses a separate optional process.
- Added feature architecture, setup, testing and readiness documentation. Live
  transport, full-fidelity execution replay and remaining operational acceptance
  are explicitly unfinished; this version is not a production-readiness claim.

## 0.4.0 — 2026-11-21

### Paper-trading system (Phases 0–7, `feat/nifty-paper-trading-system`)

- Rupee-gated risk: 0–3 lot sizing under a ₹400 planned-loss ceiling and ₹350 minimum modeled net reward; exactly one primary BUY per session (`390abafdd`).
- Profit lock: ₹400 modeled-net activation, ₹350 tick-aligned floor, early-booking discretionary exit (`5bc72b279`).
- Approved NSE calendar import (DRAFT/APPROVED/REJECTED PDF review) and ATM/ITM-only contract selection (`3b0549fe3`).
- Next-session loss cooldown and monthly loss/profit entry locks, latched and restart-safe (`a7da8467a`).
- Hypothetical shadow positions, primary mirrors (non-additive), and bounded research observations (`0271954dc`).
- Paper/Live trading mode with masked broker readiness; Live hard-blocked by a no-transport stub reporting `LIVE_NOT_READY` (`2b5f44a65`), plus workspace panels for locks, calendar, shadow/research and mode (`c47b8462b`).
- Daily, milestone and month-end PDF reports with bounded, idempotent SMTP delivery and resend (`4ff43de2c`).
- Deliberate deviation: `virtual_capital` is ₹20,000, not the spec's ₹2,000 (user-approved; `monthly_loss_limit` stays ₹2,000). See `PAPER_SYSTEM_DESIGN.md` §5.
- Phase 7 prevents automatic resend after a lost SMTP acknowledgement or an
  expired delivery claim. SMTP acceptance remains successful if `QUIT` fails.
  Skipped deliveries and expired-claim recovery record transactional audit events;
  missing SMTP configuration cannot clear an unresolved delivery claim.
- Phase 7 verification: 283 NIFTY backend + 28 neighboring email + 26 workspace
  tests passed; Linux runtime gate 1,456 passed/3 skipped; Ruff, TypeScript and
  production build passed. Earlier Windows email CLI timeout, unsupported installed
  Node and broader frontend failures are recorded in `TESTING.md`.
  Live mode remains blocked pending independent broker verification.

## 0.3.0 — 2026-11-19

### Fix

- Replaced legacy 15% stop/30% target/percentage trail settings with immutable v2 migration, an 8% maximum filled-premium stop, a 1.5-premium-point trail and deterministic 10–15% targets.
- Removed execution receipt-time fallback, hardcoded ticks, invented depth quantity and non-atomic distinct admission. Added final fill validation, durable reservation, monotonic protection, retry/recovery and proportional entry-fee accounting.

- Added fill/cash/quantity reconciliation, confirmed-fill exit coverage, conservative legacy-peak recovery, risk-admission events, and full-ledger performance aggregation.

### Feature

- Added explainable five-indicator research strength, full dated native PCR integration, source-preserving cache fields and named native scheduler jobs for isolated paper automation.
- Exposed readiness-gated controls, indicator contributions, protection, exit state and journal context in the existing workspace/API. Added signed-session Socket.IO subscriptions and reconnect/listener cleanup.
- Added deterministic offline lifecycle, concurrency, migration and failure regressions. Real-market and Linux worker evidence remain pending.

## 0.2.0 — 2026-11-19

### Paper execution (Phase 6)

- Added an isolated per-user paper ledger (accounts, orders, positions, trades, funds) in `database/nifty_algo_db.py`, kept separate from the shared Sandbox account.
- Implemented `services/nifty_algo/paper_executor.py`: fills only against observed bid/ask depth with configured latency and TTL expiry, deterministic charge schedule, and day-boundary accounting; the generic `submit` boundary stays closed (`PaperExecutionUnavailable`).
- Order admission is idempotent by `intent_id` — durable duplicates return the persisted order before risk re-evaluation; entry checks run through the shared `services/risk` manager; uncovered sells are refused.
- Recovery/reconciliation restores account state from durable rows, expires dead intents and re-marks the reconciled flag; daily rollover resets realized-day counters.
- Wired `/orders`, `/positions`, `/trades` and `/performance` endpoints to the real account; lazy expiry accepts an explicit `as_of` timestamp for deterministic reads.
- 15 dedicated executor tests pass; the full NIFTY suite is 78 green.

## 0.1.0 — 2026-11-19

### Documentation

- Inventoried 98 legacy tracked files and mapped reuse into the existing OpenAlgo fork.
- Audited mutable Analyzer routing, native per-run dispatch, fill assumptions and shared paper-account behavior.
- Established the feature design, safety boundary and phase acceptance tracker.
